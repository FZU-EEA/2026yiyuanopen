#!/bin/bash
# tail-log.sh — stream flutter-pi's log from the target.
set -e
TARGET_HOST="${TARGET_HOST:-qsm368}"
exec ssh "$TARGET_HOST" 'tail -f /tmp/fpi.log'
