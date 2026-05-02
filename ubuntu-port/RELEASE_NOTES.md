# Release: `qsm368zp-ubuntu-2026.04.10`

完整可烧录的 QSM368ZP-WF Ubuntu 22.04 镜像集合。

## 资产清单

| 文件 | 大小 | sha256 |
|------|------|--------|
| `rootfs.img.zst` | 204 MiB | `01752f28a9f6f4e5a389228bf172fbd13a128f08833d60327776347e9effbdce` |
| `SHA256SUMS` | <1 KiB | ─ |

> 解压：`zstd -d rootfs.img.zst -o rootfs.img` → 输出 `rootfs.img` 2.80 GiB，  
> sha256 应为 `f38b351970aae5b793c9680850803a889da9c5e4d664d7a578b1b5081cd7761f`

仓库 `images/` 里的小文件（loader / uboot / boot / misc / parameter / 8821cs.ko）按 master 分支当前 HEAD 取即可，校验值见 `images/SHA256SUMS`。

## 内核 + 根文件系统组合

- 内核：Linux 4.19.232（Quectel BSP，`rk3568_linux_r60_v1.3.2`）
- DTS patch：DSI1 disabled（详见仓库 `docs/KNOWN_ISSUES.md`）
- rootfs：Ubuntu 22.04.4 LTS arm64
  - debootstrap 自 mirrors.aliyun.com/ubuntu-ports
  - 含 systemd-networkd + NetworkManager + openssh-server + python3-pip
  - 含 Mali G52 用户态、RKNN 1.6.0、ffmpeg、ModemManager
  - 自定义服务：`gt911-touch.service`（用户态触摸轮询）

## 烧录步骤摘要

详见仓库 [`docs/RESTORE_GUIDE.md`](../blob/darken_neko/ubuntu-port/docs/RESTORE_GUIDE.md)。

## 已知不修

按 [`docs/KNOWN_ISSUES.md`](../blob/darken_neko/ubuntu-port/docs/KNOWN_ISSUES.md)。
