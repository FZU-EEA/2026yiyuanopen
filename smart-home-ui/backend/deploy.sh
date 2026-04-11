#!/bin/bash
# deploy.sh — push the FastAPI backend to the Raspberry Pi and (re)start it.
#
# Usage from project root:
#   bash backend/deploy.sh             # rsync + restart
#   bash backend/deploy.sh --service   # also (re)install systemd unit
#   bash backend/deploy.sh --bootstrap # first-time install (creates venv, deps, service)
#
# Idempotent. Safe to re-run.
set -euo pipefail
cd "$(dirname "$0")"
HERE="$(pwd)"

PI_HOST="${PI_HOST:-pi5}"
REMOTE_DIR="${REMOTE_DIR:-/opt/smart-home-backend}"
STATE_DIR="${STATE_DIR:-/var/lib/smart-home-backend}"

# Sudo password for the Pi user. NEVER hardcode this in the script —
# pass via env var, or put it in `.env` next to this script (which is
# gitignored). The bootstrap and systemd-install steps need sudo to
# create /opt/smart-home-backend and copy the unit file.
if [ -z "${SUDO_PASS:-}" ] && [ -f "$HERE/.env" ]; then
  # shellcheck disable=SC1091
  . "$HERE/.env"
fi
if [ -z "${SUDO_PASS:-}" ]; then
  echo "ERROR: SUDO_PASS not set."
  echo "  Either:  SUDO_PASS=xxx bash backend/deploy.sh ..."
  echo "  Or:      echo 'SUDO_PASS=xxx' > backend/.env  (gitignored)"
  exit 2
fi

DO_SERVICE=0
DO_BOOTSTRAP=0
for arg in "$@"; do
  case "$arg" in
    --service)   DO_SERVICE=1 ;;
    --bootstrap) DO_BOOTSTRAP=1; DO_SERVICE=1 ;;
    *) echo "unknown arg: $arg"; exit 2 ;;
  esac
done

c=$'\033[1;36m'; r=$'\033[0m'
step() { printf '\n%s>>> %s%s\n' "$c" "$*" "$r"; }

step "1/4 ssh check"
ssh -o BatchMode=yes -o ConnectTimeout=5 "$PI_HOST" true || { echo "no ssh to $PI_HOST"; exit 1; }

if [ "$DO_BOOTSTRAP" = 1 ]; then
  step "bootstrap: create $REMOTE_DIR + $STATE_DIR + venv"
  ssh "$PI_HOST" bash <<REMOTE
set -e
echo "$SUDO_PASS" | sudo -S mkdir -p "$REMOTE_DIR" "$STATE_DIR"
echo "$SUDO_PASS" | sudo -S chown -R \$USER:\$USER "$REMOTE_DIR" "$STATE_DIR"
if [ ! -d "$REMOTE_DIR/venv" ]; then
  python3 -m venv "$REMOTE_DIR/venv"
fi
"$REMOTE_DIR/venv/bin/pip" install --upgrade pip wheel
REMOTE
fi

step "2/4 rsync sources to $PI_HOST:$REMOTE_DIR"
rsync -az --delete \
  --exclude '__pycache__' --exclude '*.pyc' --exclude '.venv' --exclude 'venv' \
  smart_home_backend requirements.txt smart-home-backend.service \
  "$PI_HOST:$REMOTE_DIR/"

step "3/4 install / update python deps in venv"
ssh "$PI_HOST" "$REMOTE_DIR/venv/bin/pip install -q -r $REMOTE_DIR/requirements.txt"

if [ "$DO_SERVICE" = 1 ]; then
  step "install systemd unit"
  ssh "$PI_HOST" bash <<REMOTE
echo "$SUDO_PASS" | sudo -S cp $REMOTE_DIR/smart-home-backend.service /etc/systemd/system/smart-home-backend.service
echo "$SUDO_PASS" | sudo -S touch /var/log/smart-home-backend.log
echo "$SUDO_PASS" | sudo -S chown huye:huye /var/log/smart-home-backend.log
echo "$SUDO_PASS" | sudo -S systemctl daemon-reload
echo "$SUDO_PASS" | sudo -S systemctl enable smart-home-backend.service
REMOTE
fi

step "4/4 restart service"
ssh "$PI_HOST" "echo $SUDO_PASS | sudo -S systemctl restart smart-home-backend && sleep 1 && systemctl is-active smart-home-backend"

echo
echo "${c}backend deployed.${r}"
echo "  test: curl -s http://192.168.6.187:8765/api/health"
echo "  log:  ssh $PI_HOST 'tail -f /var/log/smart-home-backend.log'"
