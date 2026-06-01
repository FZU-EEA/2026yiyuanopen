#!/bin/bash
# Phase D verify: stop service, run binary with mock-gesture auto demo,
# fullscreen the winit window, capture 2 screenshots (grid + after-
# mock-select detail page), restore service.
set +e

echo radxa | sudo -S systemctl stop smart-home.service ar-hud.service 2>/dev/null
sleep 1
pkill -f /opt/smart_home_slint/smart_home 2>/dev/null
pkill -f smart_home_slint 2>/dev/null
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
echo "BACKEND_TOKEN_len=${#BACKEND_TOKEN}"

rm -f /tmp/smarthome.log
nohup /opt/smart_home_slint/smart_home > /tmp/smarthome.log 2>&1 &
PID=$!
echo "started pid=$PID"
sleep 6

# Try fullscreen via EWMH. Match window by title fragments seen earlier.
fullscreen() {
    if command -v wmctrl >/dev/null 2>&1; then
        WID=$(wmctrl -l 2>/dev/null | grep -iE 'smart[ _]home|智能家居' | head -1 | awk '{print $1}')
        if [ -n "$WID" ]; then
            wmctrl -i -r "$WID" -b add,maximized_vert,maximized_horz 2>&1
            wmctrl -i -r "$WID" -b add,fullscreen 2>&1
            echo "wmctrl fullscreen wid=$WID"
            return 0
        fi
    fi
    if command -v xdotool >/dev/null 2>&1; then
        WID=$(xdotool search --name 'Smart Home' 2>/dev/null | head -1)
        [ -z "$WID" ] && WID=$(xdotool search --name '智能家居' 2>/dev/null | head -1)
        if [ -n "$WID" ]; then
            xdotool windowsize "$WID" 1920 1080 2>&1
            xdotool windowmove "$WID" 0 0 2>&1
            xdotool key --window "$WID" F11 2>&1
            echo "xdotool fullscreen wid=$WID"
            return 0
        fi
    fi
    echo "no wmctrl/xdotool — fullscreen skipped"
    return 1
}

fullscreen
sleep 4
# Capture #1 — grid (should be < t=9 before first Select triggers)
scrot -o /home/radxa/shot-grid.png
echo "grid shot rc=$? size=$(stat -c %s /home/radxa/shot-grid.png 2>/dev/null)"

# Wait for mock to reach Select (step 2 at t=9s; we've slept 6+4=10 already)
sleep 6
scrot -o /home/radxa/shot-detail.png
echo "detail shot rc=$? size=$(stat -c %s /home/radxa/shot-detail.png 2>/dev/null)"

# Wait through Back (step 6 at t=21s)
sleep 9
scrot -o /home/radxa/shot-after.png
echo "after shot rc=$? size=$(stat -c %s /home/radxa/shot-after.png 2>/dev/null)"

echo "--- log tail ---"
tail -30 /tmp/smarthome.log | grep -E 'INFO|WARN|ERROR|gesture' | head -20

kill "$PID" 2>/dev/null
sleep 2
echo radxa | sudo -S systemctl start smart-home.service 2>&1 | head -2
echo "done"
