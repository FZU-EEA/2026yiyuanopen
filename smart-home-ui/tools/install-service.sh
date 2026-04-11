#!/bin/bash
# install-service.sh — copy the systemd unit to the target and enable it.
# Idempotent. Run once to set up auto-start on boot.
set -euo pipefail
TARGET_HOST="${TARGET_HOST:-qsm368}"
cd "$(dirname "$0")"

scp smart-home.service "$TARGET_HOST:/etc/systemd/system/smart-home.service"
ssh "$TARGET_HOST" bash <<'REMOTE'
set -e
systemctl daemon-reload
systemctl enable smart-home.service
echo "   enabled. start it with: systemctl start smart-home.service"
echo "   status:                 systemctl status smart-home.service"
echo "   live log:               journalctl -u smart-home -f"
REMOTE
