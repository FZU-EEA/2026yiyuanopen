# FCM360W EVB 引脚功能对照表

> 板型：FCM360X EVB V1.3 / QTMF0129DP
> 更新：2026-03-28

---

## J1 排针（左侧，1-12）

| 序号 | 标注 | GPIO | 默认功能 | 复用功能 | 备注 |
|-----|------|------|---------|---------|------|
| 1 | **3V3** | — | 3.3V 电源输出 | — | 最大取用电流注意散热 |
| 2 | **RXD0** | GPIO5 | UART0 RX | 通用 GPIO 输入 | 连接 CH342-B (COM89) |
| 3 | **TXD0** | GPIO6 | UART0 TX | 通用 GPIO 输出 | 连接 CH342-B (COM89) |
| 4 | **GND** | — | 地 | — | — |
| 5 | **CEN** | — | 模块使能（高有效） | — | 拉低关闭模块 |
| 6 | **GPIO22** | GPIO22 | 通用 GPIO | UART1_RTS | — |
| 7 | **GPIO21** | GPIO21 | 通用 GPIO | SDIO_CMD / UART0_RXD(备) / I2C_SDA(备) / I2S_TXD | — |
| 8 | **GPIO16** | GPIO16 | 通用 GPIO | UART1_CTS / PWM | — |
| 9 | **GPIO4** | GPIO4 | 通用 GPIO | UART0_RTS / PWM0 / SPI_CS2 / ADC0 | 兼 ADC 输入 |
| 10 | **GPIO14** | GPIO14 | 通用 GPIO | PWM | — |
| 11 | **GPIO15** | GPIO15 | 通用 GPIO | PWM | — |
| 12 | **GPIO20** | GPIO20 | 通用 GPIO | PWM | — |

---

## J2 排针（右侧，1-12）

| 序号 | 标注 | GPIO | 默认功能 | 复用功能 | 备注 |
|-----|------|------|---------|---------|------|
| 1 | **GPIO25** | GPIO25 | 通用 GPIO | PWM3 / SDIO_DATA3 / **I2C_SDA(备)** | 可作备用 I2C SDA |
| 2 | **GPIO24** | GPIO24 | 通用 GPIO | SDIO_DATA2 / PWM | — |
| 3 | **GPIO23** | GPIO23 | 通用 GPIO | UART1_RTS / PWM | — |
| 4 | **RXD2** | GPIO17 | UART2 RX | WAKEUP / SPI_WP / PWM5 / I2S_TX_WS | 唤醒引脚 |
| 5 | **TXD2** | GPIO13 | UART2 TX | SDIO_CLK / **I2C_SCL(备)** / I2S_RXD | 可作备用 I2C SCL |
| 6 | **GPIO1** | GPIO1 | 通用 GPIO | **SPI_CS0** / UART1_RXD / PWM1 / I2S_RXD | SPI 片选 |
| 7 | **GPIO0** | GPIO0 | 通用 GPIO | **SPI_CLK** / UART2_TXD(备) / PWM0 / I2S_TX_SCK / TCK | SPI 时钟 |
| 8 | **GPIO3** | GPIO3 | 通用 GPIO | **SPI_MISO** / UART0_CTS / PWM3 / **I2C_SDA** | ⚠ SPI/I2C 共用 |
| 9 | **GPIO2** | GPIO2 | 通用 GPIO | **SPI_MOSI** / UART1_TXD / PWM2 / **I2C_SCL** | ⚠ SPI/I2C 共用 |
| 10 | **RESET** | — | 模块复位（低有效） | — | 接按键可手动复位 |
| 11 | **BOOT** | — | Boot 模式选择 | — | 拉低进入下载模式 |
| 12 | **GND** | — | 地 | — | — |

---

## J3 UART SW（正面两排针）

| 引脚 | 信号 | GPIO | 说明 |
|-----|------|------|------|
| 1 | MAIN_TXD | GPIO6 | UART0 TX（与 J1-3 同一信号） |
| 2 | MAIN_RXD | GPIO5 | UART0 RX（与 J1-2 同一信号） |

> J3 是 UART0 的并联引出，CH342 始终连接，无需跳线帽。
> 可同时接逻辑分析仪或外部 MCU 监听/接管 UART0。

---

## 接口汇总

### UART

| 接口 | TX | RX | 连接 |
|------|----|----|------|
| UART0 | J1-3 / J3-1 (GPIO6) | J1-2 / J3-2 (GPIO5) | → CH342-B → COM89（QuecPython REPL） |
| UART2 | J2-5 (GPIO13) | J2-4 (GPIO17) | 空闲，可接外部设备 |
| UART1 | GPIO2 (J2-9) | GPIO1 (J2-6) | 需软件配置复用 |

### SPI0（GPIO0/1/2/3 复用，与 I2C 互斥）

| 信号 | 引脚 |
|------|------|
| CLK | J2-7 (GPIO0) |
| CS0 | J2-6 (GPIO1) |
| MOSI | J2-9 (GPIO2) |
| MISO | J2-8 (GPIO3) |

### I2C0（主路，与 SPI 互斥）

| 信号 | 引脚 |
|------|------|
| SCL | J2-9 (GPIO2) |
| SDA | J2-8 (GPIO3) |

### I2C0（备用路，可与 SPI 共存）

| 信号 | 引脚 |
|------|------|
| SCL | J2-5 (GPIO13) |
| SDA | J2-1 (GPIO25) 或 J2-3 (GPIO23) |

### ADC

| 通道 | 引脚 | 量程 |
|------|------|------|
| ADC0 | J1-9 (GPIO4) | 0~3.3V |
| ADC1 | 未引出 | — |
| ADC2 | 未引出 | — |

### PWM（6路，引脚可通过软件复用配置）

| 通道 | 可用引脚 |
|------|---------|
| PWM0 | GPIO0 (J2-7) 或 GPIO4 (J1-9) |
| PWM1 | GPIO1 (J2-6) |
| PWM2 | GPIO2 (J2-9) |
| PWM3 | GPIO3 (J2-8) 或 GPIO25 (J2-1) |
| PWM4 | GPIO14 (J1-10) 或 GPIO15 (J1-11) |
| PWM5 | GPIO17 (J2-4) |

### 纯 GPIO（无特殊复用冲突，可直接使用）

| GPIO | 引脚位置 |
|------|---------|
| GPIO14 | J1-10 |
| GPIO15 | J1-11 |
| GPIO16 | J1-8 |
| GPIO20 | J1-12 |
| GPIO21 | J1-7 |
| GPIO22 | J1-6 |
| GPIO23 | J2-3 |
| GPIO24 | J2-2 |
| GPIO25 | J2-1 |

---

## 注意事项

1. **GPIO2/GPIO3**：SPI0 和 I2C0 主路共用，二者不可同时启用
2. **I2C 备用路**（GPIO13+GPIO25）：可与 SPI 同时使用
3. **GPIO4**：既是 UART0_RTS 也是 ADC0，使用时注意模式
4. **GPIO0**：测试时显示 dir=-2（特殊状态），使用前先 `Pin(0, Pin.OUT)` 初始化
5. **I2C 需要外接上拉电阻**：推荐 4.7kΩ 接 3V3
6. **BOOT 引脚**：正常运行时悬空或接高，拉低重启进入下载模式
