#!/bin/bash
set -e
ROOTFS=/mnt/backup/ysara/qsm368zp-ubuntu/ubuntu-rootfs

echo "=== [$(date)] Setting up Ubuntu rootfs ==="

# Mount virtual filesystems for chroot
mount --bind /proc $ROOTFS/proc
mount --bind /sys $ROOTFS/sys
mount --bind /dev $ROOTFS/dev
mount --bind /dev/pts $ROOTFS/dev/pts
cp /etc/resolv.conf $ROOTFS/etc/resolv.conf

# Run setup inside chroot
chroot $ROOTFS /bin/bash -c '
set -e
export DEBIAN_FRONTEND=noninteractive
export LANG=C.UTF-8

echo "=== Installing essential packages ==="
apt-get update -qq

apt-get install -y --no-install-recommends \
    systemd systemd-sysv \
    udev \
    dbus \
    kmod \
    sudo \
    openssh-server \
    network-manager \
    iproute2 iputils-ping net-tools \
    wpasupplicant \
    bluez \
    alsa-utils \
    vim nano \
    htop less \
    wget curl \
    ca-certificates \
    locales \
    console-setup \
    usbutils pciutils i2c-tools \
    rsyslog logrotate \
    parted e2fsprogs dosfstools \
    bash-completion \
    apt-utils

echo "=== Configuring locale ==="
echo "en_US.UTF-8 UTF-8" > /etc/locale.gen
locale-gen
update-locale LANG=en_US.UTF-8

echo "=== Configuring hostname ==="
echo "qsm368zp" > /etc/hostname
echo "127.0.0.1   localhost" > /etc/hosts
echo "127.0.1.1   qsm368zp" >> /etc/hosts

echo "=== Creating user ==="
if ! id -u quectel > /dev/null 2>&1; then
    useradd -m -s /bin/bash -G sudo,dialout,audio,video,plugdev,netdev quectel
    echo "quectel:quectel" | chpasswd
fi
echo "root:root" | chpasswd

echo "=== Configuring serial console ==="
systemctl enable serial-getty@ttyFIQ0.service 2>/dev/null || true
systemctl enable serial-getty@ttyS2.service 2>/dev/null || true

echo "=== Configuring SSH ==="
systemctl enable ssh
sed -i "s/#PermitRootLogin.*/PermitRootLogin yes/" /etc/ssh/sshd_config

echo "=== Configuring fstab ==="
cat > /etc/fstab << FSTAB
/dev/root       /           ext4    defaults,noatime    0      1
/dev/mmcblk0p10 /oem        ext4    defaults,noatime    0      2
/dev/mmcblk0p11 /userdata   ext4    defaults,noatime    0      2
tmpfs           /tmp        tmpfs   defaults,nosuid     0      0
FSTAB

mkdir -p /oem /userdata

echo "=== Configuring NetworkManager ==="
mkdir -p /etc/NetworkManager/conf.d
cat > /etc/NetworkManager/conf.d/10-globally-managed-devices.conf << NM
[keyfile]
unmanaged-devices=none
NM

echo "=== Enabling essential services ==="
systemctl enable NetworkManager 2>/dev/null || true
systemctl enable systemd-resolved 2>/dev/null || true

echo "=== Cleaning apt cache ==="
apt-get clean
rm -rf /var/lib/apt/lists/*

echo "=== Ubuntu rootfs setup complete ==="
'

# Cleanup mounts
echo "=== Cleaning up mounts ==="
umount $ROOTFS/dev/pts 2>/dev/null || true
umount $ROOTFS/dev 2>/dev/null || true
umount $ROOTFS/proc 2>/dev/null || true
umount $ROOTFS/sys 2>/dev/null || true
rm -f $ROOTFS/etc/resolv.conf
echo "nameserver 8.8.8.8" > $ROOTFS/etc/resolv.conf

echo "=== [$(date)] Setup complete ==="
du -sh $ROOTFS
