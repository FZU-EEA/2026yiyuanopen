#!/bin/bash
# Phase H E2E: stop smart-home, run binary with Summon mock + Bearer token,
# fullscreen, summon grid, scrot baseline, curl gateway demo endpoints,
# scrot after device_added, scrot after device_removed. Restore service.
set +e
echo radxa | sudo -S systemctl stop smart-home.service ar-hud.service 2>/dev/null
sleep 1
pkill -f /opt/smart_home_slint/smart_home 2>/dev/null
sleep 1

export DISPLAY=:0
export XAUTHORITY=/var/run/lightdm/root/:0
export SLINT_BACKEND=winit
export SLINT_SCALE_FACTOR=1.0
export WINIT_X11_SCALE_FACTOR=1.0
export BACKEND_URL=http://192.168.3.200:8765
export BACKEND_TOKEN="$(echo radxa | sudo -S cat /etc/smart-home-client/env 2>/dev/null | grep BACKEND_TOKEN | cut -d= -f2)"
export GESTURE_AUTO_DEMO=1
export RUST_LOG=info

GW_TOKEN="$BACKEND_TOKEN"
GW_URL="http://192.168.3.200:8765"

rm -f /tmp/smarthome.log
nohup /opt/smart_home_slint/smart_home > /tmp/smarthome.log 2>&1 &
PID=$!
echo "started pid=$PID"
sleep 8

WID=$(wmctrl -l 2>/dev/null | grep -iE 'smart[ _]home|智能家居' | head -1 | awk '{print $1}')
if [ -n "$WID" ]; then
    wmctrl -i -r "$WID" -b add,maximized_vert,maximized_horz 2>&1
    wmctrl -i -r "$WID" -b add,fullscreen 2>&1
    echo "wmctrl fullscreen wid=$WID"
fi
# Mock auto-demo fires Summon at t=12s post-launch. We slept 8 + 6 = 14s
# so the grid should be conjured. The 5s idle window starts ticking from
# t=12; we have until ~t=17 before fade. Schedule tight.
sleep 5     # total elapsed ~13s — just past Summon
scrot -o /home/radxa/shot1-baseline.png
echo "baseline shot t=~13s size=$(stat -c %s /home/radxa/shot1-baseline.png)"

# Add immediately so we beat the 5s idle (we're at t=~13.5s after scrot;
# idle expires at t=17).
ADD_RESP=$(curl -s -X POST -H "Authorization: Bearer $GW_TOKEN" "$GW_URL/api/ar/_demo/device_added")
echo "ADD_RESP=$ADD_RESP"
DEV_ID=$(echo "$ADD_RESP" | sed -E 's/.*"device_id":"([^"]+)".*/\1/')
echo "DEV_ID=$DEV_ID"
sleep 2     # let UI ingest the device_added frame; we're at t=~15.5s
scrot -o /home/radxa/shot2-after-add.png
echo "after-add shot size=$(stat -c %s /home/radxa/shot2-after-add.png)"

# Next mock Summon comes at t=24s — wait it out so grid is back. Idle
# faded ~t=17, gap to t=24 covers our wait.
sleep 11    # t=~26.5s — grid re-summoned at 24
scrot -o /home/radxa/shot2b-resummon-confirms-add.png
echo "re-summon shot size=$(stat -c %s /home/radxa/shot2b-resummon-confirms-add.png)"

curl -s -X POST -H "Authorization: Bearer $GW_TOKEN" "$GW_URL/api/ar/_demo/device_removed/$DEV_ID"
echo ""
sleep 2
scrot -o /home/radxa/shot3-after-remove.png
echo "after-remove shot size=$(stat -c %s /home/radxa/shot3-after-remove.png)"

echo '--- ws/dynamic frames ---'
grep -iE 'deviceadded|deviceremoved|devicechanged|inventory|device_added|device_removed|dynamic' /tmp/smarthome.log | head -25

kill "$PID" 2>/dev/null
sleep 2
echo radxa | sudo -S systemctl start smart-home.service 2>&1 | head -2
echo "done"
