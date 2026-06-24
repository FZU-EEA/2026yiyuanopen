#!/bin/bash
# Auto uplink selector: prefer wired(eth0) > wifi(wlan0) > 4G(usb1), by ACTUAL internet
# reachability (not just carrier). Implemented by toggling usb1's default-route metric:
#   - a higher-priority link reaches the server -> usb1 metric 700 (4G is fallback, eth0=100/wlan0=600 win)
#   - nothing else works                        -> usb1 metric 50  (4G wins, even over a plugged-but-dead eth0=100)
# When the chosen uplink changes, restart the edge services so their TCP moves onto it.
SRV=114.66.31.212
up(){ [ "$(cat /sys/class/net/$1/operstate 2>/dev/null)" = up ]; }
net(){ up "$1" && [ "$(curl -s -m5 --interface "$1" -o /dev/null -w '%{http_code}' http://$SRV:8095/ 2>/dev/null)" = 200 ]; }
last=""   # unknown at start; first iteration reconciles the edge services onto the chosen uplink
while true; do
  if   net eth0;  then tgt=eth0;  m=700
  elif net wlan0; then tgt=wlan0; m=700
  else                 tgt=usb1;  m=50
  fi
  GW=$(ip route show default 2>/dev/null | awk '/dev usb1/{for(i=1;i<=NF;i++)if($i=="via")print $(i+1)}' | head -1)
  ip route del default dev usb1 2>/dev/null; ip route del default dev usb1 2>/dev/null
  if [ -n "$GW" ]; then ip route replace default via "$GW" dev usb1 metric $m 2>/dev/null
  else ip route replace default dev usb1 metric $m 2>/dev/null; fi
  if [ "$tgt" != "$last" ]; then
    logger "net-watch: uplink ${last:-init} -> $tgt"
    systemctl restart lidar-edge lidar-tunnel
    last="$tgt"
  fi
  sleep 10
done
