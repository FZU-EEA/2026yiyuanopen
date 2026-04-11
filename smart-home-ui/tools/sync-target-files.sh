#!/bin/bash
# sync-target-files.sh — push project-managed system files (poll script,
# udev rules, etc.) to the target board.
#
# Anything under target-files/ in the project mirrors the target's
# absolute filesystem layout. Example:
#   target-files/usr-local-bin/gt911-poll.py  ->  /usr/local/bin/gt911-poll.py
#
# This script is idempotent. It also restarts gt911-touch.service so
# that the patched script becomes the running version.
set -euo pipefail
cd "$(dirname "$0")/.."
TARGET_HOST="${TARGET_HOST:-qsm368}"

if [ ! -d target-files ]; then
  echo "no target-files/ directory, nothing to push"
  exit 0
fi

# Map target-files/usr-local-bin/* -> /usr/local/bin/*
push_dir() {
  local src="$1" dst="$2"
  if [ -d "$src" ]; then
    for f in "$src"/*; do
      [ -e "$f" ] || continue
      echo "  push $(basename "$f") -> $dst/"
      scp -q "$f" "$TARGET_HOST:$dst/$(basename "$f")"
      # Preserve executable bit for scripts
      if [ -x "$f" ] || file -b "$f" | grep -q "script"; then
        ssh "$TARGET_HOST" "chmod +x $dst/$(basename "$f")"
      fi
    done
  fi
}

push_dir target-files/usr-local-bin /usr/local/bin

echo "  restart gt911-touch"
ssh "$TARGET_HOST" 'systemctl restart gt911-touch && systemctl is-active gt911-touch'
