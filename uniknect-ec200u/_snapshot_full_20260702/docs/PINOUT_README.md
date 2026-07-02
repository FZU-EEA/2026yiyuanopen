# NUCLEO-F413ZH 引脚图 / 手册（本地存档）

底板 = NUCLEO-F413ZH（STM32F413ZHT6，MB1137）。下面是官方引脚图（ST 工程师 Jerome Coutant 制作、mbed 托管）+ ST 官方手册 UM1974。

## 文件清单

| 文件 | 内容 | 连接器位置 |
|---|---|---|
| `CN7_CN10_Zio_right.png` | **右侧 Zio 排针** | 上半=**CN7**（SPI/I2C/LCD：PA5/6/7、PB8/9、PD14、PF12）；下半=**CN10**（D0–D7、A6–A8、QSPI、TIM 扩展脚） |
| `CN8_CN9_Zio_left.png` | 左侧 Zio 排针 | CN8（电源）+ CN9 |
| `CN11_Morpho_left.png` | 左侧 Morpho（裸 STM32 脚） | CN11（含 PG7/PG8 头灯/左灯条等） |
| `CN12_Morpho_right.png` | 右侧 Morpho | CN12 |
| `pinout_legend.png` | 颜色/缩写图例 | — |
| `UM1974_Nucleo-144_MB1137.pdf` | ST 官方手册（CN7–CN10 文字对应表，权威） | 全部 |

来源：
- 图：https://os.mbed.com/platforms/ST-Nucleo-F413ZH/
- 手册：UM1974《STM32 Nucleo-144 boards (MB1137)》(Rev 7, farnell 镜像)

## 本项目相关（看图时对照）

- **CN10**（`CN7_CN10_Zio_right.png` 下半）：唯一被占用的是 **PG9/PG14 = D0/D1 = EC200U AT(USART6)，禁作 GPIO**；其余全空闲。**新 WS2812 灯条 DIN 已实测确认接在 CN10 某个空闲脚上**（具体脚未最终定，可用二分法继续）。
- **CN7**（同图上半）：项目的 LCD SPI（PA5/6/7 + CS=PD14 + DC=PF12）、I2C 传感器（SDA=PB9/SCL=PB8）都在这。
- **CN11 Morpho**：头灯 PG7、左灯条 PG8 在这一侧。
- 光敏 PC5、录音键 PC13 走板载/其它连接器。

项目级"功能↔引脚"汇总见上级目录 `PIN_MAP_F413_20260613.md`（已用代码+AT 实测核验）。

## CN10 完整对应（取自 UM1974 并核验：官方"PE2=CN10 pin25"对得上）

```
CN10  pin1在上端，左列=奇数 / 右列=偶数，向下递增
 1 AVDD              2 PF13 D7
 3 AGND              4 PE9  D6 (TIM1_CH1)
 5 GND               6 PE11 D5 (TIM1_CH2)
 7 PB1  A6           8 PF14 D4
 9 PC2  A7          10 PE13 D3 (TIM1_CH3)
11 PF4  A8          12 PF15 D2
13 PB6  D26 QSPI    14 PG14 D1  ★AT-TX (禁GPIO)
15 PB2  D27 QSPI    16 PG9  D0  ★AT-RX (禁GPIO)
17 GND              18 PE8  D42
19 PD13 D28 QSPI    20 PE7  D41
21 PD12 D29 QSPI    22 GND
23 PD11 D30 QSPI    24 PE10 D40
25 PE2  D31 QSPI    26 PE12 D39
27 GND              28 PE14 D38
29 PA0  D32 (TIM2)  30 PE15 D37
31 PB0  D33 (TIM3)  32 PB10 D36 (TIM2)
33 PE0  D34 (TIM4)  34 PB11 D35 (TIM2)
```
