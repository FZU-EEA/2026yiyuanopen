# 分区布局解读（parameter.txt）

`parameter.txt` 是 RK 烧录工具读的"分区表 + cmdline"清单。一字节都不能错，否则 boot 黑屏。本文件逐字段解读现有布局。

## 原始内容

```
FIRMWARE_VER: 1.0
MACHINE_MODEL: RK3568
MACHINE_ID: 007
MANUFACTURER: RK3568
MAGIC: 0x5041524B
ATAG: 0x00200800
MACHINE: 0xffffffff
CHECK_MASK: 0x80
PWR_HLD: 0,0,A,0,1
TYPE: GPT
CMDLINE: mtdparts=rk29xxnand:0x00002000@0x00004000(uboot),
         0x00002000@0x00006000(misc),
         0x00020000@0x00008000(boot),
         0x00020000@0x00028000(recovery),
         0x00010000@0x00048000(persist),
         0x00002000@0x00058000(nvdata1),
         0x00002000@0x0005a000(nvdata2),
         0x00010000@0x0005c000(backup),
         0x00c00000@0x0006c000(rootfs),
         0x00040000@0x00c6c000(oem),
         -@0x00cac000(userdata:grow)
uuid:rootfs=614e0000-0000-4b53-8000-1d28000054a9
```

## 字段详解

### 头部元信息

| 字段 | 值 | 含义 |
|---|---|---|
| `FIRMWARE_VER` | 1.0 | 固件版本号，自填 |
| `MACHINE_MODEL` | RK3568 | SoC 型号 |
| `MACHINE_ID` | 007 | 厂商内部代号 |
| `MANUFACTURER` | RK3568 | OEM 名 |
| `MAGIC` | 0x5041524B | "PARK" 魔数，RK 工具识别用 |
| `ATAG` | 0x00200800 | 旧式 ATAG 物理地址（DTB 时代基本不用） |
| `MACHINE` | 0xffffffff | machine ID（DT 用，全 F = 由 DTB 决定） |
| `CHECK_MASK` | 0x80 | 校验掩码，固定 |
| `PWR_HLD` | 0,0,A,0,1 | PWRKEY 长按行为：bank=0, group=0, pin=A, polarity=0, hold=1 s |
| `TYPE` | GPT | 分区表格式（GPT/MBR/parameter） |

### 分区表（CMDLINE 中的 mtdparts）

格式：`<size>@<offset>(<name>)`，单位均为 **512 B 扇区**。即 `0x00002000` = 8192 扇区 = **4 MiB**。

| 序号 | 名称 | 偏移 (扇区/字节) | 大小 (扇区/MiB) | 用途 |
|---|---|---|---|---|
| 0 | uboot | 0x4000 / 8 MiB | 0x2000 / 4 MiB | U-Boot proper |
| 1 | misc | 0x6000 / 12 MiB | 0x2000 / 4 MiB | 启动模式标记（normal/recovery） |
| 2 | boot | 0x8000 / 16 MiB | 0x20000 / 64 MiB | Linux kernel + DTB + initramfs |
| 3 | recovery | 0x28000 / 80 MiB | 0x20000 / 64 MiB | 恢复内核（**当前未编译，烧录可跳过**） |
| 4 | persist | 0x48000 / 144 MiB | 0x10000 / 32 MiB | WiFi/BT 校准、MAC、序列号；**只读挂载** |
| 5 | nvdata1 | 0x58000 / 176 MiB | 0x2000 / 4 MiB | 非易失数据 1 |
| 6 | nvdata2 | 0x5a000 / 180 MiB | 0x2000 / 4 MiB | 非易失数据 2 |
| 7 | backup | 0x5c000 / 184 MiB | 0x10000 / 32 MiB | 备份 |
| 8 | rootfs | 0x6c000 / 216 MiB | 0xc00000 / **6 GiB** | Ubuntu 22.04 根文件系统 (ext4) |
| 9 | oem | 0xc6c000 / 6.4 GiB | 0x40000 / 128 MiB | OEM 扩展数据 |
| 10 | userdata | 0xcac000 / 6.5 GiB | `-` (剩余全部) | 用户数据，**自动扩展到 eMMC 末尾** (`:grow`) |

### UUID

```
uuid:rootfs=614e0000-0000-4b53-8000-1d28000054a9
```

GPT 模式下给 rootfs 分区指定固定 GUID。U-Boot `bootargs` 用这个值生成 `root=PARTUUID=...`，避免在 mmcblk 编号变动时找不到根。

## 烧录顺序（RKDevTool）

1. **Loader** ← `rk356x_spl_loader_v1.16.112.bin`（不在 parameter，由工具自动用）
2. **parameter** ← `parameter.txt`
3. uboot ← `uboot.img`
4. misc ← `misc.img`
5. boot ← `boot.img`
6. ~~recovery~~ ← 跳过（未编译）
7. ~~persist~~ ← 跳过（保留板子原校准数据；如清空则 WiFi MAC 会变，需重写校准）
8. rootfs ← `rootfs.img`（解压自 `rootfs.img.zst`）
9. ~~oem~~ ← 跳过
10. ~~userdata~~ ← 跳过（首次启动会自动 grow 创建并挂载）

> 顺序参考。RKDevTool 烧录是各分区独立写入，互不依赖；只要勾选要写的、地址列对就行。

## 修改 / 扩容须知

- **改 rootfs 大小**：调整 `0x00c00000`（rootfs size）+ 后续所有偏移；`pack-rootfs.sh` 里的 `dd ... seek` 也要同步改
- **保留 persist**：升级时**不要勾**，避免抹掉 MAC/校准
- **userdata grow**：`:grow` 让首次开机的 `parted resizepart` 自动扩到底，不需要手算
