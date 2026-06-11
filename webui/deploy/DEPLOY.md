# Smart-Home WebUI — Deployment Runbook

Public, real-time web console for the smart-home control board. It is just
another client of the board's existing FastAPI backend, so the on-board
Slint UI, the backend, and this WebUI all stay mirror-synced through the
backend's `/api/ws` broadcast.

## Architecture

```
 Browser (public internet)
        │  http://114.66.31.212:8080   (HTTP Basic Auth)
        ▼
 ┌─────────────────────────── cloud 114.66.31.212 (Debian 9) ──────────────┐
 │  nginx :8080                                                             │
 │   ├── /            → static SPA in /var/www/smarthome                    │
 │   ├── /api/  + /api/ws  → 127.0.0.1:18765  ┐                             │
 │   └── /cam/  (MJPEG)    → 127.0.0.1:18090  ┘ reverse-tunnel loopback     │
 └──────────────────────────────────▲──────────────────────────────────────┘
                                     │  ssh -R (board dials OUT to cloud)
 ┌───────────────────────────────────┴─────── board 192.168.3.200 (LAN) ────┐
 │  board-tunnel.service: ssh -R 18765:127.0.0.1:8765 -R 18090:127.0.0.1:8090│
 │  FastAPI backend  :8765  (uvicorn smart_home_backend.main:app)           │
 │  camera MJPEG     :8090  (cam-mjpeg.service — see Camera note)           │
 │  Slint touch UI   (smart-home.service)  ← same backend, same WS          │
 └──────────────────────────────────────────────────────────────────────────┘
```

Why a reverse tunnel: the board is LAN-only (no public IP) but can dial out;
the cloud has the public IP. The board opens the tunnel, nginx bridges the
public side to it. Because the tunnel's final hop is `board→127.0.0.1:8765`,
the backend sees every request as **loopback**, so its `AR_TOKEN` gate is
bypassed and no app-level token is needed. That also means the public site is
otherwise unauthenticated, so **nginx HTTP Basic Auth gates the whole site**.

## Access

- URL: `http://114.66.31.212:8080/`
- Basic auth: `admin` / `<BASIC_AUTH_PASSWORD>`  (change: see below)
- Port 8080 (NOT 80 — the ISP hijacks inbound port 80 without ICP filing).

## Cloud setup (once)

```bash
# on the cloud, as root, with nginx-smarthome.conf next to the script:
bash setup-cloud.sh "<board_ed25519_pubkey>" admin <password>
# installs nginx+apache2-utils (Debian 9 → archive.debian.org), creates the
# 'shtunnel' user with the board key, writes /etc/nginx/.htpasswd, installs
# and enables the site. Idempotent.
```
Cloud sshd must have `PubkeyAuthentication yes` and `AllowTcpForwarding yes`.

## Board tunnel (once)

```bash
# on the board, as root:
ssh-keygen -t ed25519 -N '' -f /root/.ssh/tunnel_key      # if not present
cat /root/.ssh/tunnel_key.pub                              # → cloud setup arg
# install the unit, then:
systemctl daemon-reload
systemctl enable --now board-tunnel.service
```

## Push UI updates

```bash
# from a machine that can reach the cloud:
scp -r index.html css js root@114.66.31.212:/var/www/smarthome/
ssh root@114.66.31.212 'chmod -R a+rX /var/www/smarthome'
# no nginx reload needed for static files.
```

## Change / disable Basic Auth

```bash
htpasswd /etc/nginx/.htpasswd admin            # change password
# to disable: comment out the two auth_basic lines in the site config, reload.
systemctl reload nginx
```

## Verify

```bash
curl -u admin:PASS http://114.66.31.212:8080/api/health      # → {"status":"ok",...}
# WS upgrade should return 101; the SPA shows a green connection dot.
```

## Camera note

`/cam/` is wired and proxied, but the board's `cam-mjpeg.service` currently
fails to capture: `/dev/video0` is a YUY2 UVC camera and v4l2 buffer
allocation fails on this RK3568 (pre-existing, independent of the WebUI —
the board's own doorbell view hit the same issue). The WebUI camera tab
degrades gracefully (shows "摄像头离线" + retry) and will display live video
automatically the moment `:8090` serves frames. To revisit on the board:
resolve the v4l2 allocation/format issue (the cam server hardcodes
`io-mode=4`/`NV12`; the device negotiates `YUY2`), then
`systemctl enable --now cam-mjpeg.service`.

## Responsive layout

The SPA is responsive: **< 900px** → mobile (top bar + bottom tab bar); **≥ 900px**
→ desktop web layout (left sidebar nav + full-width multi-column content). Driven
by the media queries in `css/style.css` and the nav built in `js/app.js`.

## Optional: single-file bundle (robustness on a flaky link)

The page loads 4 ES-module files. On a saturated/flaky link an occasional module
fetch can fail, leaving a blank app (fix: refresh). To collapse to one request,
build and reference the bundle:

```bash
cd webui && npx esbuild js/app.js --bundle --format=iife --minify --outfile=js/app.bundle.js
# then in index.html replace the module script with:
#   <script src="js/app.bundle.js" defer></script>
# deploy index.html + js/app.bundle.js
```

`js/app.bundle.js` is already built in the repo; it just isn't deployed/referenced
by default.

## ⚠ Cloud SSH is under heavy brute-force

`/var/log/auth.log` shows constant SSH login attempts from many IPs, which
saturates sshd and makes large SCP/SFTP transfers drop mid-stream (deploys were
done via small chunked writes as a workaround). Recommend hardening: key-only
auth (`PasswordAuthentication no`), a non-standard SSH port, and/or fail2ban.

## Troubleshooting

- Connection dot red / `/api` 502: board tunnel down → `systemctl status
  board-tunnel.service` on the board; check it can reach cloud:22.
- 301 to another IP: you hit port 80 (ISP-hijacked) — use `:8080`.
- WS won't connect but REST works: ensure the browser authenticated first
  (it caches Basic-Auth creds and replays them on the WS handshake).
