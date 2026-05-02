#!/bin/bash
# Pack Ubuntu rootfs into ext4 image for flashing
set -e

ROOTFS=/mnt/backup/ysara/qsm368zp-ubuntu/ubuntu-rootfs
OUTPUT=/mnt/backup/ysara/qsm368zp-ubuntu/output
IMG=$OUTPUT/rootfs.img

# rootfs partition size from parameter.txt: 0x00c00000 sectors * 512 = 6GB
# Use 5.5GB to leave some headroom
IMG_SIZE_MB=5632

echo "=== [$(date)] Packing Ubuntu rootfs ==="
echo "rootfs dir: $ROOTFS"
echo "output image: $IMG (${IMG_SIZE_MB}MB)"

# Get actual rootfs size
ACTUAL_MB=$(sudo du -sm $ROOTFS | awk '{print $1}')
echo "Actual rootfs size: ${ACTUAL_MB}MB"

if [ "$ACTUAL_MB" -gt "$IMG_SIZE_MB" ]; then
    echo "ERROR: rootfs (${ACTUAL_MB}MB) exceeds partition size (${IMG_SIZE_MB}MB)!"
    exit 1
fi

# Create empty ext4 image
echo "Creating ext4 image..."
dd if=/dev/zero of=$IMG bs=1M count=0 seek=$IMG_SIZE_MB status=progress
mkfs.ext4 -F -L rootfs -b 4096 -m 1 $IMG

# Mount and copy
echo "Mounting and copying rootfs..."
MOUNT_DIR=$(mktemp -d)
mount -o loop $IMG $MOUNT_DIR
rsync -a --info=progress2 $ROOTFS/ $MOUNT_DIR/

# Fix ownership - rootfs root should be uid 0
chown -R 0:0 $MOUNT_DIR 2>/dev/null || true

# Sync and unmount
sync
umount $MOUNT_DIR
rmdir $MOUNT_DIR

# Shrink to minimum + margin
echo "Shrinking image..."
e2fsck -f -y $IMG || true
resize2fs -M $IMG

echo "=== [$(date)] rootfs.img created ==="
ls -lh $IMG
