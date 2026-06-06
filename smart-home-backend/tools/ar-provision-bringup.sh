#!/bin/bash
# Phase 9 — minimal BLE side-channel bringup for the AR glasses.
#
# This sets the adapter name to qsm368_home and enables LE undirected
# advertising so the eyewear's wifi_provision scanner can confirm the
# gateway is reachable over BLE when WiFi is down (or hasn't been
# provisioned yet).
#
# Real GATT-backed SSID/PSK delivery is future work; this version only
# proves the discovery channel.  The Rust binding on the eyewear (see
# ar-hud-slint/src/wifi_provision.rs) treats a successful name match as
# "fallback link available" and surfaces that in the UI panel header.
#
# Keep this script as Bash (not Python) so the gateway's tight 211 MB
# rootfs doesn't have to ship a peripheral framework just for the
# heartbeat case.

set -e

LOG_PREFIX="[ar-provision]"

log() { echo "$LOG_PREFIX $*"; }

# Hard-reset the adapter so a stale `leadv` from a previous run doesn't
# fight our config attempt.
hciconfig hci0 down 2>/dev/null || true
hciconfig hci0 up

# GAP name — what `bluetoothctl scan on` / bluer DeviceAdded surfaces.
hciconfig hci0 name 'qsm368_home' || log "WARN hciconfig name failed"

# Use bluetoothctl (D-Bus advertising API) instead of `hciconfig leadv`
# — BlueZ 5.50+ ignores the legacy hciconfig path when bluetoothd is
# running, so the eyewear's bluer-based scanner only sees the device
# if we register an advertisement through the Advertising1 interface.
#
# `system-alias` sets the GAP name reported in scan responses without
# persisting across reboots; `advertise on` enables the default LE
# advertisement (a connectable ADV_IND broadcast).
bluetoothctl <<'EOF' || log "WARN bluetoothctl setup non-zero"
power on
discoverable on
pairable on
system-alias qsm368_home
menu advertise
name qsm368_home
uuids 5c8e7a00-9b21-4c3e-9a10-9d6f5b3a0000
discoverable on
back
advertise on
EOF

log "advertising as 'qsm368_home' on $(hciconfig hci0 | head -1)"

# Heartbeat loop. Re-assert advertising every 60 s so a transient
# BlueZ restart doesn't take us off the air. Sleep is forgiving so a
# SIGTERM from systemd takes effect within ~1 s of the next wake.
while true; do
    sleep 60
    if ! hciconfig hci0 | grep -q 'UP'; then
        log "adapter went down — re-arming"
        hciconfig hci0 up
    fi
    bluetoothctl <<'EOF' >/dev/null 2>&1 || true
advertise on
EOF
done
