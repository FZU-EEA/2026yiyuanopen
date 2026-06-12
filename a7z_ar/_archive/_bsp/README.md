# _bsp — external BSP source mirror (read-only)

Cloned from Radxa upstream for **reference / patch authoring**. Do NOT
commit any of these directories into a project repo — they are owned by
Radxa, not by us.

| Directory | Origin |
|---|---|
| `allwinner-bsp/`    | https://github.com/radxa/allwinner-bsp   branch `cubie-aiot-v1.4.6` |
| `allwinner-device/` | https://github.com/radxa/allwinner-device branch `device-a733-v1.4.6` |
| `kernel/` (pending) | https://github.com/radxa/kernel branch `allwinner-aiot-linux-5.15` |

## Files we care about right now

- `allwinner-bsp/drivers/usb/typec/mux/sunxi-phy-switcher.c` — Bug 5 gating: `sunxi_phy_mux_set()` requires `DP_STATUS_HPD_STATE` from partner to keep DP source mode (the BSP bug causing our flicker).
- `allwinner-bsp/drivers/usb/typec/tcpm/tcpci_et7304.c` — ET7304 TCPC driver; debounce path may bypass DP altmode forwarding.
- `allwinner-device/configs/cubie_a7s/linux-5.15/board.dts` — A7S reference DTS (closest analog to our A7Z) showing intended TYPEC_DP wiring.

## How to refresh

```
cd E:/2026socgit/a7z_ar/_archive/_bsp
git -C allwinner-bsp    fetch --depth 1 origin cubie-aiot-v1.4.6 && git -C allwinner-bsp    reset --hard FETCH_HEAD
git -C allwinner-device fetch --depth 1 origin device-a733-v1.4.6 && git -C allwinner-device reset --hard FETCH_HEAD
```
