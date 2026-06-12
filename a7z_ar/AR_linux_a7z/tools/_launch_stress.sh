#!/bin/bash
# Run inside WSL. Uploads run_stress.sh and launches 20min stress test on A7Z.
set -u
HOST="${HOST:-radxa@192.168.3.203}"
PASS="${PASS:-radxa}"
DUR="${DUR:-1200}"
SCRIPT=/mnt/e/2026socgit/a7z_ar/AR_linux_a7z/tools/run_stress.sh

sshpass -p "$PASS" scp -o StrictHostKeyChecking=no "$SCRIPT" "$HOST:/tmp/run_stress.sh"
sshpass -p "$PASS" ssh  -o StrictHostKeyChecking=no "$HOST" "
  chmod +x /tmp/run_stress.sh
  pkill -f sha256sum 2>/dev/null || true
  pkill -f run_stress.sh 2>/dev/null || true
  sleep 1
  nohup /tmp/run_stress.sh $DUR > /tmp/stress.out 2>&1 &
  echo PID=\$!
  sleep 3
  echo --- csv ---
  ls -la /tmp/thermal_*.csv | tail -1
  echo --- load workers ---
  pgrep -af sha256sum | head -10
  echo --- temp now ---
  for z in /sys/class/thermal/thermal_zone*; do
    echo \"\$(cat \$z/type): \$(cat \$z/temp)\"
  done
"
