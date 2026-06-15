#!/bin/bash
# Guided glove calibration launcher (run as root on the A7Z):
#   sudo /usr/local/bin/glove-calib.sh
# Takes over the screen + radio, walks the wearer through open/fist/level poses,
# writes /etc/ar-glove/calib.json, then restores the ring UI + glove hub.
set -u

# Match smart-home's display/render env (broken A7Z GL -> software renderer).
export DISPLAY="${DISPLAY:-:0}"
export XAUTHORITY="${XAUTHORITY:-/var/run/lightdm/root/:0}"
export SLINT_BACKEND=winit-software
export SLINT_FULLSCREEN=1
export SLINT_SCALE_FACTOR=1.0
export WINIT_X11_SCALE_FACTOR=1.0
export RUST_LOG="${RUST_LOG:-info}"

echo "[glove-calib] stopping ring UI + glove hub for a clean calibration screen"
systemctl stop smart-home ar-glove 2>/dev/null

# glove_calib claims hci0 (stops bluetooth/ar-mode-switcher + btmgmt central),
# runs the guided UI to completion, writes calib.json, then exits.
/usr/local/bin/glove_calib
rc=$?
echo "[glove-calib] finished (rc=$rc); restoring ring UI + glove hub"

# ar-glove re-claims the radio (its own btmgmt setup) and hot-loads the new calib.
systemctl start smart-home
systemctl start ar-glove
exit $rc
