#!/bin/bash
# Stage 1 smoke: start fresh ar-hud bound to gateway, screenshot, kill.
# Intentionally bash (not sh) for set -o pipefail.
set +e
echo radxa | sudo -S systemctl stop ar-hud.service 2>/dev/null
pkill -f /target/release/ar-hud 2>/dev/null
sleep 1
cd /home/radxa/ar-hud-slint || exit 1
rm -f /tmp/arhud.log
export DISPLAY=:0
export XAUTHORITY=/var/run/lightdm/root/:0
export SLINT_BACKEND=winit
export GATEWAY_URL=http://192.168.3.200:8765
export GATEWAY_TOKEN="$(grep AR_TOKEN /etc/smart-home-backend.env 2>/dev/null | cut -d= -f2)"
if [ -z "$GATEWAY_TOKEN" ]; then
  # Fallback for runs from the A7Z side (env file lives on the gateway):
  # the caller injects it via $1 or a fixed string for the smoke loop.
  export GATEWAY_TOKEN="${1:-}"
fi
export RUST_LOG=info,gateway_client=info,ctl_bridge=info,ctl_input=info
# Stage 3 — drive a control loop without a keyboard. Override to 0 in
# the calling env to silence the toggle stream.
export CTL_AUTO_DEMO="${CTL_AUTO_DEMO:-1}"
echo "GATEWAY_URL=$GATEWAY_URL GATEWAY_TOKEN_len=${#GATEWAY_TOKEN} CTL_AUTO_DEMO=$CTL_AUTO_DEMO"
nohup ./target/release/ar-hud --demo > /tmp/arhud.log 2>&1 &
PID=$!
echo "started pid=$PID"
# 35 s covers the BLE scan window (30 s) plus a few ctl ticks so the
# screenshot catches both device state flips and the BLE discovery
# result (Found or Timeout).
sleep 35
scrot -o /home/radxa/shot.png 2>&1
echo "scrot rc=$?"
kill "$PID" 2>/dev/null
sleep 1
echo '--- wifi_provision events ---'
grep wifi_provision /tmp/arhud.log
echo '--- ctl/ws events ---'
grep -E 'ctl|gateway_client' /tmp/arhud.log | tail -25
echo '--- shot ---'
ls -la /home/radxa/shot.png
