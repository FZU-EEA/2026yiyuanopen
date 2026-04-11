#!/bin/bash
# touch-rotation-tuner.sh — try a specific touch rotation combo and reload.
#
# Usage:
#   bash tools/touch-rotation-tuner.sh <SWAP_AXES> <MIRROR_X> <MIRROR_Y>
#
#   bash tools/touch-rotation-tuner.sh True  True  False    # default
#   bash tools/touch-rotation-tuner.sh True  False True
#   bash tools/touch-rotation-tuner.sh True  False False
#   bash tools/touch-rotation-tuner.sh True  True  True
#   bash tools/touch-rotation-tuner.sh False True  False    # axes not swapped
#   ...
#
# After each call, tap the same screen corner and tell which combo
# matches. Then bake the winner into target-files/usr-local-bin/gt911-poll.py.
set -euo pipefail
cd "$(dirname "$0")/.."
TARGET_HOST="${TARGET_HOST:-qsm368}"

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <SWAP_AXES> <MIRROR_X> <MIRROR_Y>"
  echo "  values are True or False"
  exit 2
fi

SWAP="$1"
MX="$2"
MY="$3"

# Patch the live file on target with sed (simple search/replace)
ssh "$TARGET_HOST" bash <<REMOTE
sed -i 's/^SWAP_AXES = .*/SWAP_AXES = $SWAP      # tuner/' /usr/local/bin/gt911-poll.py
sed -i 's/^MIRROR_X  = .*/MIRROR_X  = $MX      # tuner/' /usr/local/bin/gt911-poll.py
sed -i 's/^MIRROR_Y  = .*/MIRROR_Y  = $MY     # tuner/' /usr/local/bin/gt911-poll.py
grep -E '^(SWAP_AXES|MIRROR_X|MIRROR_Y) ' /usr/local/bin/gt911-poll.py
systemctl restart gt911-touch
sleep 1
journalctl -u gt911-touch -n 4 --no-pager | tail -4
REMOTE
echo
echo "now tap the screen and observe."
