#!/bin/bash
# Sync glove firmware edits into the WSL tree and build the allinone image.
set -e
B=~/ecr6600/Boards/ecr6600/standalone
S=/mnt/e/2026socchina/fcm360/ecr6600_sdk/ecr6600-master/Boards/ecr6600/standalone

cp "$S/app/src/glove_app.c" "$B/app/src/"
cp "$S/main.c" "$B/"
cp "$S/Make.defs" "$B/"
cp "$S/defconfig" "$B/"
rm -rf "$B/generated"
echo "=== synced, building ==="

cd ~/ecr6600
set +e
make BOARD_DIR="$HOME/ecr6600/Boards/ecr6600/standalone" \
     APP_NAME=standalone \
     GCC_PATH="$HOME/ecr6600/tool/nds32le-elf-mculib-v3s/bin/" \
     all > ~/build.log 2>&1
rc=$?
echo "BUILD_EXIT=$rc"
tail -40 ~/build.log
echo "=== bins ==="
ls -la ~/ecr6600/build/standalone/*.bin 2>/dev/null | tail -6
exit $rc
