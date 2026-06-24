#!/bin/sh
for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > $g; done
for d in dmc fdab0000.npu; do echo performance > /sys/class/devfreq/$d/governor 2>/dev/null; done
