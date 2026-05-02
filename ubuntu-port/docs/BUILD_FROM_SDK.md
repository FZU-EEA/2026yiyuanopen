# 从原厂 SDK 重建到本仓库

用于：

- 升级内核 / U-Boot；
- 调整 DTS（如启用 DSI1、改 GPIO 复用）；
- 升级 Ubuntu 到 24.04；
- 应付安全更新。

跑下来约 **30 分钟**（编译服务器，i7+ 16 GB），不算 SDK 下载。

---

## 1. 编译服务器要求

- Ubuntu 22.04（**不能**用 24.04，移远 SDK 内嵌的 GCC 太老）
- ≥ 200 GB 可用磁盘
- ≥ 16 GB RAM（单 LTO 链接 kernel 占 ~5 GB）
- 内置 [移远 BSP `rk3568_linux_r60_v1.3.2`](https://developer.quectel.com/doc/files/QSM368ZP/rk3568_linux_r60_v1.3.2_qsm368zp-QSM368ZP_rl.zip)（6.3 GB）

我们现成的服务器：`ssh -p 2424 eea@10.24.79.1` （SDK 已解到 `/home/eea/qsm368zp/sdk/`）。

---

## 2. 一键脚本流程

本仓库 `scripts/` 目录下有 5 个脚本，按编号顺序跑：

```bash
cd /mnt/backup/ysara/qsm368zp-ubuntu        # 工作目录（编译服务器）
./scripts/setup-ubuntu.sh                    # 拉 jammy rootfs + qemu binfmt + chroot 装包
./scripts/build-uboot-kernel.sh              # 编 U-Boot + kernel + DTB → output/{uboot,boot}.img
./scripts/install-quectel-components.sh      # 把 SDK 里的 firmware/audio/media 二进制塞进 rootfs
./scripts/build-quectel-apps.sh              # 编自定义工具：gt911-fast, gpio-test, uart-test ...
./scripts/pack-rootfs.sh                     # 把 ubuntu-rootfs/ 打成 ext4 rootfs.img（2.8 GB）
```

成品落在 `output/`：

```
output/
├── parameter.txt        ← 来自 SDK，未改
├── rk356x_spl_loader_v1.16.112.bin   ← 来自 SDK
├── uboot.img            ← 我们编的
├── boot.img             ← 我们编的
├── misc.img             ← 来自 SDK
├── rootfs.img           ← 我们编的
└── 8821cs.ko            ← 来自 SDK
```

---

## 3. 关键改动点（逐脚本拆解）

### 3.1 setup-ubuntu.sh

```bash
debootstrap --arch=arm64 jammy ubuntu-rootfs/ http://mirrors.aliyun.com/ubuntu-ports
chroot ubuntu-rootfs/ apt install -y \
    systemd network-manager openssh-server \
    python3 python3-pip ...
```

阿里云的 ubuntu-ports 镜像比 archive.ubuntu.com 快 5×，且不卡 GFW。

### 3.2 build-uboot-kernel.sh

```bash
cd /home/eea/qsm368zp/sdk/rk3568_linux_r60_v1.3.2_qsm368zp-QSM368ZP_rl
source build-quec.sh
makeuboot                                    # → u-boot/uboot.img
makekernel                                   # → kernel/boot.img
cp u-boot/uboot.img    /mnt/backup/ysara/qsm368zp-ubuntu/output/
cp kernel/boot.img     /mnt/backup/ysara/qsm368zp-ubuntu/output/
```

**关键 patch**（已 apply 到 SDK，新机器要重新打）：

```diff
--- a/kernel/arch/arm64/boot/dts/rockchip/rk3568-qtl-evb-wf.dtsi
+++ b/kernel/arch/arm64/boot/dts/rockchip/rk3568-qtl-evb-wf.dtsi
 &dsi1 {
-    status = "okay";
+    status = "disabled";
 };
```

### 3.3 install-quectel-components.sh

把这些 SDK 资产塞到 rootfs：

```
buildroot/.../target/lib/firmware/   → ubuntu-rootfs/lib/firmware/
buildroot/.../target/usr/lib/dri/    → ubuntu-rootfs/usr/lib/dri/
buildroot/.../target/etc/asound.conf → ubuntu-rootfs/etc/
buildroot/.../target/lib/modules/4.19.232/ → ubuntu-rootfs/lib/modules/4.19.232/
```

注意 firmware/dri/audio 是闭源的，没有源码可重编。

### 3.4 build-quectel-apps.sh

```bash
cd src-pkg/gt911-fast
aarch64-linux-gnu-gcc -O2 -o gt911-fast gt911-fast.c -lpthread
cp gt911-fast ubuntu-rootfs/usr/local/bin/

cp src-pkg/gt911-touch.service ubuntu-rootfs/etc/systemd/system/
chroot ubuntu-rootfs/ systemctl enable gt911-touch.service
```

### 3.5 pack-rootfs.sh

```bash
SIZE_MB=$((6 * 1024))                        # 6 GiB（与 parameter.txt 中 rootfs size 一致）
dd if=/dev/zero of=output/rootfs.img bs=1M count=$SIZE_MB
mkfs.ext4 -F -L rootfs -U 614e0000-0000-4b53-8000-1d28000054a9 output/rootfs.img
mkdir -p /tmp/rootfs-mnt
mount -o loop output/rootfs.img /tmp/rootfs-mnt
rsync -a --delete ubuntu-rootfs/ /tmp/rootfs-mnt/
umount /tmp/rootfs-mnt
e2fsck -fy output/rootfs.img
resize2fs -M output/rootfs.img               # 紧凑化（可选，省下载体积）
```

> UUID **必须** 与 `parameter.txt` 中 `uuid:rootfs=` 字段一致，否则 U-Boot `bootargs` 找不到根挂载。

---

## 4. 修改示例：升级 Ubuntu 22.04 → 24.04

```bash
cd /mnt/backup/ysara/qsm368zp-ubuntu
mv ubuntu-rootfs ubuntu-rootfs.22-bak
sed -i 's/jammy/noble/' scripts/setup-ubuntu.sh
./scripts/setup-ubuntu.sh
./scripts/install-quectel-components.sh
./scripts/build-quectel-apps.sh
./scripts/pack-rootfs.sh
```

⚠️ noble 默认用 systemd-networkd 而非 NetworkManager；如果业务依赖 nmcli，需要在 setup 阶段额外装 `network-manager` 并 disable systemd-networkd。

---

## 5. 修改示例：启用 DSI1（如果你接了第二块屏）

1. 编辑 `kernel/arch/arm64/boot/dts/rockchip/rk3568-qtl-evb-wf.dtsi`：

   ```dts
   &dsi1 {
       status = "okay";
       panel@0 {
           compatible = "your,panel";
           ...
       };
   };
   ```

2. 重跑 `build-uboot-kernel.sh`
3. 烧 `output/boot.img` 即可，**不需要重打 rootfs**

---

## 6. 故障排查

| 错误 | 原因 |
|---|---|
| `arm-none-linux-gnueabihf-gcc: command not found` | SDK 工具链没 source；先 `source build-quec.sh` |
| `mkfs.ext4: invalid blocks count` | rootfs 大小算错；`SIZE_MB` 必须与 parameter.txt 中 rootfs size（扇区 × 0.5 KiB / 1024）一致 |
| `chroot: failed to run 'apt'` | qemu-aarch64 binfmt 没注册；`apt install qemu-user-static binfmt-support && update-binfmts --enable` |
| 板子烧完启动卡 LOGO | 多半 boot.img 和 rootfs UUID 对不上 |

更多见 [`KNOWN_ISSUES.md`](KNOWN_ISSUES.md)。
