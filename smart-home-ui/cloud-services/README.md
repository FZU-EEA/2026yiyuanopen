# Cloud-side services (106.126.2.127)

Services that bridge the LAN-only Pi5 smart-home-backend to the
public cloud server, so the board can be controlled from any
browser over the internet.

```
Browser → 106.126.2.127:5000/control (HTML)
   ↓ POST /api/board/cmd {method, path, body}
Cloud upload_server.py (command queue + state cache)
   ↑ GET /api/board/pending (long-poll ~25s)
Pi5 cloud-bridge.service (systemd)
   ↓ HTTP → 127.0.0.1:8765
Pi5 smart-home-backend (FastAPI)
   ↕ WebSocket
qsm368 flutter-pi UI (in-sync in real time)
```

## Files

| File | Where it runs | Purpose |
|---|---|---|
| `cloud_bridge.py` | Pi5 (`/opt/smart-home-backend/`) | Long-polls cloud for commands, forwards to local backend, pushes state every 5s |
| `board_bridge_patch.py` | Cloud (`/opt/uniknect/pi/`) | Flask routes appended to `upload_server.py` before `if __name__` |
| `control.html` | Cloud (`/opt/uniknect/pi/templates/`) | Single-page web UI for device/scene control + sensor readout |
| `cloud-bridge.service` | Pi5 (`/etc/systemd/system/`) | systemd unit for cloud_bridge.py |

## Deployment

### On Pi5 (192.168.6.187)

```bash
sudo cp cloud_bridge.py /opt/smart-home-backend/
sudo cp cloud-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now cloud-bridge.service
```

### On cloud server (106.126.2.127)

```bash
# Append the bridge patch to upload_server.py
python3 -c "
with open('/opt/uniknect/pi/upload_server.py') as f: main = f.read()
with open('/path/to/board_bridge_patch.py') as f: patch = f.read()
idx = main.rindex('if __name__ == ')
open('/opt/uniknect/pi/upload_server.py', 'w').write(
    main[:idx] + patch + '\n\n\n' + main[idx:])
"
cp control.html /opt/uniknect/pi/templates/
# Restart upload_server
pkill -f upload_server.py
cd /opt/uniknect/pi && nohup python3 upload_server.py > /tmp/upload_server.log 2>&1 &
```

## API endpoints added to upload_server.py

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/board/state` | Returns latest state snapshot + `online` flag |
| `POST` | `/api/board/state` | Pi5 pushes state (used by bridge) |
| `POST` | `/api/board/cmd` | Browser enqueues a command, waits up to 12s for result |
| `GET` | `/api/board/pending` | Pi5 long-polls (up to 25s) for next command |
| `POST` | `/api/board/result/<id>` | Pi5 posts command result |
| `GET` | `/control` | Web UI |

## Command format

Browser → Cloud:
```json
POST /api/board/cmd
{
  "method": "POST",
  "path": "/api/devices/living.main_light/toggle",
  "body": null
}
```

Cloud → Browser (after bridge executes):
```json
{
  "ok": true,
  "cmd_id": "abc123...",
  "status": 200,
  "data": { "device": { "id": "living.main_light", "on": true, ... } }
}
```

## Resilience

- Bridge auto-reconnects on long-poll timeout (normal)
- `_board_last_seen` tracks last bridge contact; `online` flag flips false after 10s of silence
- Command queue has no TTL — stale commands will eventually drain when bridge reconnects
- Bridge pushes state every 5s regardless of activity so state stays fresh

## Security

Currently no auth. For production, add:
- API token header `X-Board-Token` on `/api/board/*`
- HTTPS (already available via `auto_https=auto` in frpc, or add nginx)
- Rate limiting on `/api/board/cmd`
