#!/bin/bash
# restart.sh — bounce flutter-pi on the target without rebuilding.
# Useful after manually editing files directly on the board.
set -euo pipefail
TARGET_HOST="${TARGET_HOST:-qsm368}"
ssh "$TARGET_HOST" bash <<'REMOTE'
systemctl restart smart-home.service 2>/dev/null && { echo "smart-home.service restarted"; exit 0; }
# fallback: no service installed yet, launch manually.
# gt911-touch must be RUNNING — it provides the uinput touch device.
systemctl restart gt911-touch 2>/dev/null || systemctl start gt911-touch 2>/dev/null || true
pkill -9 flutter-pi 2>/dev/null || true
sleep 1
cd /opt/smart_home
nohup ./flutter-pi --release --pixelformat RGB565 --drm-fd 3 -o landscape_left /opt/smart_home/ 3</dev/dri/card0 >/tmp/fpi.log 2>&1 &
echo "flutter-pi PID=$!"
REMOTE
