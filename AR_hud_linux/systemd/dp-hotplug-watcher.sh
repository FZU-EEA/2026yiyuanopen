#!/usr/bin/env bash
# DP-1 hotplug watcher for Cubie A7Z.
#
# The Allwinner A733 BSP's USB-C → DP-Alt path doesn't reliably assert HPD
# even when a DP monitor is plugged in. The kernel-side `card0-DP-1/status`
# therefore can't be trusted as a hotplug signal. What we CAN see is the
# Type-C partner attachment (the et7304 TCPC detects the cable and the
# kernel creates `/sys/class/typec/port0/port0-partner`).
#
# This script polls partner presence + DP-altmode-active + DRM connector
# status and, on a transition into the "DP-attached" state, runs an action
# (default: restart ar-hud.service). It mirrors the behaviour a typical
# desktop's udev+display-manager combo provides for free.

set -u

PARTNER=/sys/class/typec/port0/port0-partner
ALTMODE=/sys/class/typec/port0/port0-partner/port0-partner.0/active
STATUS=/sys/class/drm/card0-DP-1/status

ON_ATTACH="${ON_ATTACH:-systemctl restart ar-hud.service}"
ON_DETACH="${ON_DETACH:-}"
POLL_INTERVAL="${POLL_INTERVAL:-1}"
LOG_TAG="dp-hotplug"

log() { logger -t "$LOG_TAG" -- "$*"; echo "[$LOG_TAG] $*"; }

read_state() {
    local partner=no altmode=no status=disconnected
    [[ -d "$PARTNER" ]] && partner=yes
    [[ "$(cat "$ALTMODE" 2>/dev/null)" == "yes" ]] && altmode=yes
    status="$(cat "$STATUS" 2>/dev/null || echo disconnected)"
    echo "${partner}|${altmode}|${status}"
}

# Consider the display "attached" when:
#   (a) Type-C partner is present AND DP altmode entered, OR
#   (b) DRM connector reports connected (covers cases where BSP HPD does work)
is_attached() {
    local state="$1"
    local partner altmode status
    IFS='|' read -r partner altmode status <<<"$state"
    [[ "$partner" == "yes" && "$altmode" == "yes" ]] && return 0
    [[ "$status" == "connected" ]] && return 0
    return 1
}

trap 'log "stopping"; exit 0' INT TERM

log "started; polling every ${POLL_INTERVAL}s"
prev_attached=""
prev_state=""
while true; do
    state="$(read_state)"
    if is_attached "$state"; then now=attached; else now=detached; fi
    if [[ "$state" != "$prev_state" ]]; then
        log "state: $prev_state -> $state ($now)"
        prev_state="$state"
    fi
    if [[ "$now" != "$prev_attached" ]]; then
        log "transition: ${prev_attached:-init} -> $now"
        case "$now" in
            attached)
                log "executing ON_ATTACH: $ON_ATTACH"
                bash -c "$ON_ATTACH" || log "ON_ATTACH command failed: $?"
                ;;
            detached)
                if [[ -n "$ON_DETACH" ]]; then
                    log "executing ON_DETACH: $ON_DETACH"
                    bash -c "$ON_DETACH" || log "ON_DETACH command failed: $?"
                fi
                ;;
        esac
        prev_attached="$now"
    fi
    sleep "$POLL_INTERVAL"
done
