#!/bin/bash
set -u
DUR="${1:-1200}"
LOG="/tmp/thermal_$(date +%s).csv"
echo "ts,cpul,cpub,cpul_idle,cpub_idle,gpu,npu,ddr,skin,freq_l_khz,freq_b_khz,load1,load5" > "$LOG"

PIDS=()
for i in $(seq 1 8); do
  sha256sum /dev/zero > /dev/null &
  PIDS+=($!)
done

cleanup(){ kill ${PIDS[@]} 2>/dev/null; }
trap cleanup INT TERM EXIT

START=$(date +%s)
END=$((START + DUR))
while [ "$(date +%s)" -lt "$END" ]; do
  TS=$(date +%s.%N)
  read CPUL  < /sys/class/thermal/thermal_zone0/temp
  read CPUB  < /sys/class/thermal/thermal_zone1/temp
  read CPULI < /sys/class/thermal/thermal_zone2/temp
  read CPUBI < /sys/class/thermal/thermal_zone3/temp
  read GPU   < /sys/class/thermal/thermal_zone4/temp
  read NPU   < /sys/class/thermal/thermal_zone5/temp
  read DDR   < /sys/class/thermal/thermal_zone6/temp
  read SKIN  < /sys/class/thermal/thermal_zone7/temp
  FREQL=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null || echo 0)
  FREQB=$(cat /sys/devices/system/cpu/cpu4/cpufreq/scaling_cur_freq 2>/dev/null || echo 0)
  read L1 L5 _ < /proc/loadavg
  echo "$TS,$CPUL,$CPUB,$CPULI,$CPUBI,$GPU,$NPU,$DDR,$SKIN,$FREQL,$FREQB,$L1,$L5" >> "$LOG"
  sleep 1
done

cleanup
trap - INT TERM EXIT
echo "DONE $LOG"
