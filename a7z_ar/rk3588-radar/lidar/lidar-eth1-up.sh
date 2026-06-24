#!/bin/bash
# Bring up eth1 for the directly-connected VLP-16 LiDAR (broadcasts UDP 6699).
# No IP needed for a 255.255.255.255 broadcast; take eth1 from NetworkManager and
# disable rp_filter so the kernel doesn't drop the broadcast as "arriving on the wrong interface"
# (eth0 and the LiDAR share 192.168.3.0/24).
nmcli dev set eth1 managed no 2>/dev/null
ip link set eth1 up
sysctl -w net.ipv4.conf.all.rp_filter=0 >/dev/null 2>&1
sysctl -w net.ipv4.conf.eth1.rp_filter=0 >/dev/null 2>&1
sysctl -w net.ipv4.conf.default.rp_filter=0 >/dev/null 2>&1
sysctl -w net.core.rmem_max=33554432 >/dev/null 2>&1   # allow the 16MB UDP rx buffer (lossless LiDAR capture)
echo "eth1 up: carrier=$(cat /sys/class/net/eth1/carrier 2>/dev/null) rp_filter_all=$(cat /proc/sys/net/ipv4/conf/all/rp_filter)"
