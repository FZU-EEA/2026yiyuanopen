#!/bin/bash
# deploy-board.sh — install the FastAPI backend ON the RK3568 board itself,
# so the board is self-contained and the Raspberry Pi is no longer needed.
#
# The board runs Ubuntu 22.04 (root account) and has no python3.10-venv
# package, so dependencies are installed system-wide with pip3. Backend +
# Slint UI both live on the board and talk over 127.0.0.1:8765.
#
# Usage from project root:
#   BOARD_HOST=<ip> bash backend/deploy-board.sh
#   BOARD_HOST=192.168.x.x BOARD_PORT=22 BOARD_USER=root BOARD_PASS=root \
#       bash backend/deploy-board.sh
#
# Idempotent. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"

BOARD_HOST="${BOARD_HOST:?set BOARD_HOST to the RK3568 board IP/hostname}"
BOARD_PORT="${BOARD_PORT:-22}"
BOARD_USER="${BOARD_USER:-root}"
BOARD_PASS="${BOARD_PASS:-root}"
REMOTE_DIR="${REMOTE_DIR:-/opt/smart-home-backend}"
STATE_DIR="${STATE_DIR:-/var/lib/smart-home-backend}"

SSH="sshpass -p $BOARD_PASS ssh -p $BOARD_PORT -o StrictHostKeyChecking=no"
TGT="$BOARD_USER@$BOARD_HOST"

c=$'\033[1;36m'; r=$'\033[0m'
step() { printf '\n%s>>> %s%s\n' "$c" "$*" "$r"; }

step "1/4 ssh check ($TGT:$BOARD_PORT)"
$SSH "$TGT" true

step "2/4 rsync backend sources to $TGT:$REMOTE_DIR"
$SSH "$TGT" "mkdir -p $REMOTE_DIR $STATE_DIR"
sshpass -p "$BOARD_PASS" rsync -az --delete \
  -e "ssh -p $BOARD_PORT -o StrictHostKeyChecking=no" \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.venv' --exclude 'venv' \
  smart_home_backend requirements.txt smart-home-backend.service \
  "$TGT:$REMOTE_DIR/"

step "3/4 install python deps (system-wide pip3) + systemd unit"
$SSH "$TGT" bash <<REMOTE
set -e
pip3 install --no-cache-dir -q fastapi uvicorn websockets pydantic
cp "$REMOTE_DIR/smart-home-backend.service" /etc/systemd/system/smart-home-backend.service
touch /var/log/smart-home-backend.log
systemctl daemon-reload
systemctl enable smart-home-backend.service
REMOTE

step "4/4 restart + verify"
$SSH "$TGT" "systemctl restart smart-home-backend && sleep 3 && systemctl is-active smart-home-backend && curl -s http://127.0.0.1:8765/api/health"

echo
echo "${c}backend deployed ON the board — Raspberry Pi no longer needed.${r}"
echo "  the Slint UI's BACKEND_URL already points at http://127.0.0.1:8765"
echo "  log:  ssh -p $BOARD_PORT $TGT 'tail -f /var/log/smart-home-backend.log'"
