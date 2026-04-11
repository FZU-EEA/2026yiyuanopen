#!/bin/bash
# deploy.sh — build the Flutter UI on the build server and push it
# to the RK3568 target in one command.
#
# Usage from project root:
#   bash tools/deploy.sh            # build release, don't restart
#   bash tools/deploy.sh --run      # build release + restart flutter-pi
#   bash tools/deploy.sh --debug    # build debug (JIT, for iteration)
#   bash tools/deploy.sh --run --debug
#
# Env overrides (if you need a different host):
#   BUILD_HOST=build413  BUILD_PROJECT=/mnt/backup/ysara/flutter-env/smart_home
#   TARGET_HOST=qsm368   TARGET_DIR=/opt/smart_home
#
# Expects ssh keys set up for both hosts — see README.md.

set -euo pipefail
cd "$(dirname "$0")/.."
PROJECT_ROOT="$(pwd)"

MODE="release"
AUTO_RUN=0
for arg in "$@"; do
  case "$arg" in
    --debug) MODE="debug" ;;
    --release) MODE="release" ;;
    --run) AUTO_RUN=1 ;;
    *) echo "unknown arg: $arg"; exit 2 ;;
  esac
done

BUILD_HOST="${BUILD_HOST:-build413}"
BUILD_PROJECT="${BUILD_PROJECT:-/mnt/backup/ysara/flutter-env/smart_home}"
TARGET_HOST="${TARGET_HOST:-qsm368}"
TARGET_DIR="${TARGET_DIR:-/opt/smart_home}"
LOCAL_CACHE="${LOCAL_CACHE:-$PROJECT_ROOT/.deploy-cache}"

# flutter + flutterpi_tool live in non-standard paths on build413.
FLPI_PATH='$HOME/.pub-cache/bin:/mnt/backup/ysara/flutter-env/flutter/bin:$PATH'

c_cyan=$'\033[1;36m'
c_yellow=$'\033[1;33m'
c_red=$'\033[1;31m'
c_reset=$'\033[0m'
step() { printf '\n%s>>> %s%s\n' "$c_cyan" "$*" "$c_reset"; }
warn() { printf '%s!!  %s%s\n' "$c_yellow" "$*" "$c_reset"; }
fail() { printf '%s!!  %s%s\n' "$c_red"    "$*" "$c_reset"; exit 1; }

# ---------------------------------------------------------------------
step "1/5 check ssh reachability"
ssh -o BatchMode=yes -o ConnectTimeout=5 "$BUILD_HOST"  true || fail "cannot ssh to $BUILD_HOST"
ssh -o BatchMode=yes -o ConnectTimeout=5 "$TARGET_HOST" true || fail "cannot ssh to $TARGET_HOST"

# ---------------------------------------------------------------------
step "2/5 sync lib/ to $BUILD_HOST"
rsync -az --delete "$PROJECT_ROOT/lib/" "$BUILD_HOST:$BUILD_PROJECT/lib/"

# pubspec.yaml is optional — only sync if we keep one locally
if [ -f "$PROJECT_ROOT/pubspec.yaml" ]; then
  rsync -az "$PROJECT_ROOT/pubspec.yaml" "$BUILD_HOST:$BUILD_PROJECT/pubspec.yaml"
fi

# Ensure NotoSansCJK is on the build server. The .ttc is ~19 MB so we
# don't ship it from this repo — the system package fonts-noto-cjk on
# Ubuntu provides it at a stable path. Idempotent: only copies if the
# project doesn't already have its own copy.
ssh "$BUILD_HOST" bash -s <<REMOTE
mkdir -p $BUILD_PROJECT/fonts
if [ ! -f $BUILD_PROJECT/fonts/NotoSansCJK-Regular.ttc ]; then
  if [ -f /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc ]; then
    cp /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc $BUILD_PROJECT/fonts/
    echo "  installed NotoSansCJK-Regular.ttc into Flutter project"
  else
    echo "  WARN: NotoSansCJK-Regular.ttc not found on build server. Run: sudo apt install -y fonts-noto-cjk"
  fi
fi
REMOTE

# ---------------------------------------------------------------------
step "3/5 build --$MODE on $BUILD_HOST (via proxychains4)"
# flutterpi_tool occasionally re-verifies its engine artifact by running
# `git ls-remote` against github.com — wrap the whole thing in proxychains4
# so that call always has a working route, even on a cold cache.
ssh "$BUILD_HOST" bash <<REMOTE
set -e
cd $BUILD_PROJECT
export PATH=$FLPI_PATH
proxychains4 -q flutterpi_tool build --$MODE --arch arm64 --cpu generic
REMOTE

# ---------------------------------------------------------------------
step "4/5 pull bundle then push to $TARGET_HOST"
mkdir -p "$LOCAL_CACHE"
rsync -az --delete \
  --exclude flutter-pi \
  "$BUILD_HOST:$BUILD_PROJECT/build/flutter-pi/aarch64-generic/" \
  "$LOCAL_CACHE/"

# Target may not have rsync, use tar-over-ssh
tar czf - -C "$LOCAL_CACHE" . | ssh "$TARGET_HOST" "mkdir -p $TARGET_DIR && cd $TARGET_DIR && tar xzf -"
ssh "$TARGET_HOST" "ls -lh $TARGET_DIR/app.so $TARGET_DIR/libflutter_engine.so 2>/dev/null | awk '{print \"   \" \$9, \$5}'"

# ---------------------------------------------------------------------
if [ "$AUTO_RUN" = 1 ]; then
  step "5/5 restart flutter-pi on $TARGET_HOST"
  ssh "$TARGET_HOST" bash <<'REMOTE'
set -e
# Stop only flutter-pi. gt911-touch must be RUNNING because it
# provides the uinput device that flutter-pi reads via evdev.
systemctl stop smart-home.service 2>/dev/null || true
pkill -9 flutter-pi 2>/dev/null || true
sleep 1

# --- Touch input setup ---
# Architecture: kernel Goodix-TS owns the chip (it manages GPIO, reset,
# scanning). Our gt911-touch.service runs gt911-poll.py which is an
# *evdev relay* — it reads landscape events from /dev/input/event1
# (the kernel goodix-ts), rotates them to portrait coordinates, and
# republishes via uinput as 'gt911-poll-touch'. It also EVIOCGRAB's
# event1 so flutter-pi only sees the relay's portrait device.
#
# DO NOT unbind kernel Goodix-TS — earlier attempts to do that leaked
# GPIO 42 (the GT911 RESET pin) and wedged the chip until reboot.
systemctl restart gt911-touch 2>/dev/null || systemctl start gt911-touch 2>/dev/null || true
# Wait briefly for the relay's uinput device to appear.
for i in 1 2 3 4 5; do
  if grep -q gt911-poll-touch /proc/bus/input/devices 2>/dev/null; then break; fi
  sleep 0.2
done
if ! grep -q gt911-poll-touch /proc/bus/input/devices 2>/dev/null; then
  echo "   WARN: gt911-poll-touch uinput device not present, touch will not work"
fi

cd /opt/smart_home
if [ ! -x ./flutter-pi ] && [ -x /usr/local/bin/flutter-pi ]; then
  ln -sf /usr/local/bin/flutter-pi ./flutter-pi
fi
nohup ./flutter-pi --release --pixelformat RGB565 --drm-fd 3 -o landscape_left /opt/smart_home/ 3</dev/dri/card0 >/tmp/fpi.log 2>&1 &
PID=$!
echo "   flutter-pi PID=$PID"
sleep 2
if kill -0 $PID 2>/dev/null; then
  echo "   alive, tail /tmp/fpi.log to watch it"
  exit 0
else
  echo "   DIED -- log:"
  cat /tmp/fpi.log
  exit 1
fi
REMOTE
else
  step "5/5 skipped --run (pass --run to auto-restart)"
fi

printf '\n%sdeploy done%s\n' "$c_cyan" "$c_reset"
