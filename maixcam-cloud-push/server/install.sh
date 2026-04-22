#!/usr/bin/env bash
# Install mediamtx on the cloud server (run as root on 121.205.88.239).
#
# Usage:  sudo bash install.sh

set -euo pipefail

MEDIAMTX_VERSION="${MEDIAMTX_VERSION:-1.9.3}"
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64)  DIST="linux_amd64" ;;
  aarch64) DIST="linux_arm64v8" ;;
  armv7l)  DIST="linux_armv7" ;;
  *) echo "unsupported arch: $ARCH" >&2; exit 1 ;;
esac

TARBALL="mediamtx_v${MEDIAMTX_VERSION}_${DIST}.tar.gz"
URL="https://github.com/bluenviron/mediamtx/releases/download/v${MEDIAMTX_VERSION}/${TARBALL}"

TMPDIR="$(mktemp -d)"
trap 'rm -rf "$TMPDIR"' EXIT

echo "[1/5] downloading $URL"
curl -fL "$URL" -o "$TMPDIR/$TARBALL"

echo "[2/5] extracting"
tar -xzf "$TMPDIR/$TARBALL" -C "$TMPDIR"
install -m0755 "$TMPDIR/mediamtx" /usr/local/bin/mediamtx

echo "[3/5] writing config"
install -m0644 "$(dirname "$0")/mediamtx.yml" /etc/mediamtx.yml

echo "[4/5] writing systemd unit"
cat >/etc/systemd/system/mediamtx.service <<'UNIT'
[Unit]
Description=mediamtx streaming server
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/local/bin/mediamtx /etc/mediamtx.yml
Restart=on-failure
RestartSec=2
User=root
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
UNIT

echo "[5/5] opening firewall (iptables + ufw if present) and starting service"

# iptables (IPv4) — ignored if rules already exist
for p in 1935 8554 8888 8889; do
  iptables -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null || \
    iptables -I INPUT -p tcp --dport "$p" -j ACCEPT
done
# UDP for RTSP/WebRTC (8000-8210 typical WebRTC ICE range; mediamtx uses 8189 by default)
iptables -C INPUT -p udp --dport 8189 -j ACCEPT 2>/dev/null || \
  iptables -I INPUT -p udp --dport 8189 -j ACCEPT

# ufw (if present)
if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 1935/tcp
  ufw allow 8554/tcp
  ufw allow 8888/tcp
  ufw allow 8889/tcp
  ufw allow 8189/udp
fi

systemctl daemon-reload
systemctl enable --now mediamtx

sleep 1
systemctl --no-pager --full status mediamtx | head -20

echo
echo "=== ready ==="
echo "ingest (RTMP): rtmp://121.205.88.239:1935/live/maixcam"
echo "playback URLs:"
echo "  RTMP  rtmp://121.205.88.239:1935/live/maixcam"
echo "  RTSP  rtsp://121.205.88.239:8554/live/maixcam"
echo "  HLS   http://121.205.88.239:8888/live/maixcam/index.m3u8"
echo "  WebRTC http://121.205.88.239:8889/live/maixcam  (open in browser)"
