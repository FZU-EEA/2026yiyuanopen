#!/bin/bash
set -e
cd /home/quectel/sdk

# Seed dl cache if needed
DL_CACHE="/tmp/dl.tar.gz"
if [ -f "$DL_CACHE" ] && [ ! -d "buildroot/dl/dl" ]; then
    echo "[$(date)] Seeding dl cache..."
    mkdir -p buildroot/dl
    tar xzf "$DL_CACHE" -C buildroot/dl/ --strip-components=1 2>/dev/null || \
        tar xzf "$DL_CACHE" -C buildroot/dl/ || true
fi

# Source build environment
export RK_ROOTFS_SYSTEM=buildroot
source build-quec.sh 2>&1 | tail -5

# Build u-boot with max parallelism
echo "[$(date)] Building u-boot..."
export MAKE_JOBS=40
./build.sh uboot 2>&1 | tail -20
echo "[$(date)] u-boot done"

# Build kernel with max parallelism
echo "[$(date)] Building kernel..."
export MAKE_JOBS=40
./build.sh kernel 2>&1 | tail -20
echo "[$(date)] kernel done"

# Copy outputs
echo "[$(date)] Copying outputs..."
mkdir -p /output
cp -v u-boot/uboot.img /output/ 2>/dev/null || true
cp -v kernel/boot.img /output/ 2>/dev/null || true
find kernel -name "*.dtb" -path "*rk3568*" | head -5
ls -lh /output/

echo "[$(date)] BUILD COMPLETE"
