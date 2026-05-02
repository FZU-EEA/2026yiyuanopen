#!/bin/bash
# Install Quectel-specific and RK platform components into Ubuntu rootfs
set -e

SDK=/home/eea/qsm368zp/sdk/rk3568_linux_r60_v1.3.2_qsm368zp-QSM368ZP_rl
ROOTFS=/mnt/backup/ysara/qsm368zp-ubuntu/ubuntu-rootfs
OUTPUT=/mnt/backup/ysara/qsm368zp-ubuntu/output

echo "=== [$(date)] Installing Quectel & RK platform components ==="

# -------------------------------------------------------
# 1. Kernel modules from build output
# -------------------------------------------------------
echo "--- Installing kernel modules ---"
KERNEL_MODULES_DIR=$(find $SDK/kernel -maxdepth 3 -type d -name "lib" -path "*/install/*" 2>/dev/null | head -1)
if [ -n "$KERNEL_MODULES_DIR" ]; then
    cp -a $KERNEL_MODULES_DIR/modules $ROOTFS/lib/
    echo "Kernel modules installed from $KERNEL_MODULES_DIR"
else
    # Try alternative location
    if [ -d "$SDK/kernel/output" ]; then
        find $SDK/kernel/output -name "*.ko" -exec cp {} $ROOTFS/lib/modules/ \; 2>/dev/null
    fi
    echo "WARNING: Kernel modules location not found, may need manual install"
fi

# -------------------------------------------------------
# 2. Mali GPU library (bifrost-g52 for RK3568)
# -------------------------------------------------------
echo "--- Installing Mali GPU library ---"
MALI_LIB="$SDK/external/libmali/lib/aarch64-linux-gnu/libmali-bifrost-g52-g2p0-gbm.so"
if [ -f "$MALI_LIB" ]; then
    cp "$MALI_LIB" $ROOTFS/usr/lib/aarch64-linux-gnu/libmali.so
    # Create symlinks for GL/EGL/GLES
    cd $ROOTFS/usr/lib/aarch64-linux-gnu
    ln -sf libmali.so libEGL.so.1
    ln -sf libmali.so libGLESv2.so.2
    ln -sf libmali.so libgbm.so.1
    ln -sf libmali.so libOpenCL.so.1
    cd -
    echo "Mali GPU library installed"
fi
# Mali firmware
if [ -d "$SDK/external/libmali/firmware" ]; then
    mkdir -p $ROOTFS/lib/firmware
    cp -a $SDK/external/libmali/firmware/* $ROOTFS/lib/firmware/ 2>/dev/null || true
    echo "Mali firmware installed"
fi

# -------------------------------------------------------
# 3. RKNPU2 runtime library
# -------------------------------------------------------
echo "--- Installing RKNPU2 runtime ---"
RKNPU_LIB="$SDK/external/rknpu2/runtime/RK356X/Linux/librknn_api/aarch64/librknnrt.so"
if [ -f "$RKNPU_LIB" ]; then
    cp "$RKNPU_LIB" $ROOTFS/usr/lib/aarch64-linux-gnu/
    ldconfig -r $ROOTFS 2>/dev/null || true
    echo "RKNPU2 runtime installed"
fi
# RKNPU2 headers
if [ -d "$SDK/external/rknpu2/runtime/RK356X/Linux/librknn_api/include" ]; then
    mkdir -p $ROOTFS/usr/include/rknn
    cp $SDK/external/rknpu2/runtime/RK356X/Linux/librknn_api/include/*.h $ROOTFS/usr/include/rknn/ 2>/dev/null || true
fi

# -------------------------------------------------------
# 4. Wi-Fi / BT firmware (FC6XE / QCA6490)
# -------------------------------------------------------
echo "--- Installing Wi-Fi/BT firmware ---"
mkdir -p $ROOTFS/lib/firmware/qca

# WLAN firmware
WLAN_FW_DIR="$SDK/external/quectel-core/fc6xe/WLAN_firmware"
if [ -d "$WLAN_FW_DIR" ]; then
    find "$WLAN_FW_DIR" -type f \( -name "*.bin" -o -name "*.b??" -o -name "bdwlan*" -o -name "amss*" \) | while read f; do
        cp "$f" $ROOTFS/lib/firmware/qca/ 2>/dev/null || true
    done
    echo "WLAN firmware installed"
fi

# WLAN.HSP firmware
WLAN_HSP="$SDK/external/quectel-core/fc6xe/WLAN.HSP.1.1"
if [ -d "$WLAN_HSP" ]; then
    find "$WLAN_HSP" -type f | while read f; do
        cp "$f" $ROOTFS/lib/firmware/qca/ 2>/dev/null || true
    done
    echo "WLAN HSP firmware installed"
fi

# BT firmware
BT_FW_DIR="$SDK/external/quectel-core/fc6xe/bt_firmware"
if [ -d "$BT_FW_DIR" ]; then
    find "$BT_FW_DIR" -type f \( -name "*.bin" -o -name "*.tlv" \) | while read f; do
        cp "$f" $ROOTFS/lib/firmware/qca/ 2>/dev/null || true
    done
    echo "BT firmware installed"
fi
BT_HSP="$SDK/external/quectel-core/fc6xe/BTFW.HSP.2.1.0"
if [ -d "$BT_HSP" ]; then
    find "$BT_HSP" -type f \( -name "*.bin" -o -name "*.tlv" \) | while read f; do
        cp "$f" $ROOTFS/lib/firmware/qca/ 2>/dev/null || true
    done
    echo "BT HSP firmware installed"
fi

# -------------------------------------------------------
# 5. Quectel modem udev rules + quectel-CM
# -------------------------------------------------------
echo "--- Installing Quectel modem support ---"
QCM_DIR="$SDK/external/quectel-app/qcm"
if [ -d "$QCM_DIR" ]; then
    cp "$QCM_DIR/77-quectel-modems.rules" $ROOTFS/etc/udev/rules.d/ 2>/dev/null || true
    # quectel-CM binary will be built separately
    echo "Quectel modem udev rules installed"
fi

# -------------------------------------------------------
# 6. ALSA / Audio configuration
# -------------------------------------------------------
echo "--- Installing ALSA config ---"
if [ -d "$SDK/external/alsa-config/alsa" ]; then
    mkdir -p $ROOTFS/etc/alsa
    cp -a $SDK/external/alsa-config/alsa/* $ROOTFS/etc/alsa/ 2>/dev/null || true
    # Also copy to standard location
    mkdir -p $ROOTFS/usr/share/alsa
    cp -a $SDK/external/alsa-config/alsa/* $ROOTFS/usr/share/alsa/ 2>/dev/null || true
    echo "ALSA config installed"
fi

# -------------------------------------------------------
# 7. RK scripts (mount helpers, etc.)
# -------------------------------------------------------
echo "--- Installing RK scripts ---"
if [ -d "$SDK/external/rkscript" ]; then
    mkdir -p $ROOTFS/usr/local/bin
    for s in $(find $SDK/external/rkscript -maxdepth 1 -name "*.sh" -type f); do
        cp "$s" $ROOTFS/usr/local/bin/
    done
    echo "RK scripts installed"
fi

# -------------------------------------------------------
# 8. libqlmisc prebuilt
# -------------------------------------------------------
echo "--- Installing libqlmisc ---"
QLMISC="$SDK/external/quectel-core/libqlmisc/usr"
if [ -d "$QLMISC" ]; then
    cp -a $QLMISC/* $ROOTFS/usr/ 2>/dev/null || true
    echo "libqlmisc installed"
fi

# -------------------------------------------------------
# 9. RK multimedia: rkwifibt binaries
# -------------------------------------------------------
echo "--- Installing rkwifibt ---"
if [ -d "$SDK/external/rkwifibt/bin/arm64" ]; then
    cp $SDK/external/rkwifibt/bin/arm64/* $ROOTFS/usr/bin/ 2>/dev/null || true
fi
if [ -d "$SDK/external/rkwifibt/firmware" ]; then
    cp -a $SDK/external/rkwifibt/firmware/* $ROOTFS/lib/firmware/ 2>/dev/null || true
fi
echo "rkwifibt installed"

# -------------------------------------------------------
# 10. Run ldconfig
# -------------------------------------------------------
echo "--- Running ldconfig ---"
ldconfig -r $ROOTFS 2>/dev/null || true

echo "=== [$(date)] All components installed ==="
du -sh $ROOTFS
ls -la $ROOTFS/usr/lib/aarch64-linux-gnu/libmali* 2>/dev/null || true
ls -la $ROOTFS/usr/lib/aarch64-linux-gnu/librknnrt* 2>/dev/null || true
ls -la $ROOTFS/lib/firmware/qca/ 2>/dev/null | head -10
ls -la $ROOTFS/etc/udev/rules.d/77-quectel* 2>/dev/null || true
