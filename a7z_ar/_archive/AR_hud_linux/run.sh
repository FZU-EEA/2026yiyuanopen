#!/usr/bin/env bash
# AR HUD Linux launcher.
#
# - On a desktop (X11/Wayland): runs windowed by default.
# - On the Radxa Cubie A7Z headless image: drives DP-1 directly via SDL kmsdrm.
#   Make sure `smart-home.service` is stopped first so this process can grab
#   DRM master on /dev/dri/card0.

set -euo pipefail
cd "$(dirname "$0")"

ARGS=("$@")
if [[ ${#ARGS[@]} -eq 0 ]]; then
    ARGS=(--demo --fullscreen)
fi

# Detect KMS-only environment (no DISPLAY, no WAYLAND_DISPLAY)
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]] && [[ -e /dev/dri/card0 ]]; then
    export SDL_VIDEODRIVER=kmsdrm
    export SDL_VIDEO_KMSDRM_DEVICE_INDEX=0
fi

exec python3 -m ar_hud_linux.main "${ARGS[@]}"
