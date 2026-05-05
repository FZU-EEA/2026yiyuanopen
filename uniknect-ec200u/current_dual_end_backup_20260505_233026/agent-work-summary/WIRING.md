# WIRING

## 本轮接线目标
只接 1 个 MAX30102 心率模块到 UniKnect STM32F413ZH / NUCLEO-144 I2C1 总线。

## 接线表

| MAX30102 模块 | UniKnect / STM32 侧 |
| --- | --- |
| VIN / VCC | 3.3V |
| GND | GND |
| SDA | I2C1_SDA = PB9 = D14 |
| SCL | I2C1_SCL = PB8 = D15 |
| INT | 本轮不使用，可悬空 |

## 依据
用户提供的 `UniKnect/stm32f413zh/um1974-stm32-nucleo144-boards-mb1137-stmicroelectronics.pdf` 中，NUCLEO-144 / MB1137 连接表显示：
- `D14` 对应 `I2C_A_SDA PB9 I2C1_SDA`
- `D15` 对应 `I2C_A_SCL PB8 I2C1_SCL`

## 注意事项
- 优先用 3.3V 供电，避免 5V 模块上拉把 I2C 拉到 5V。
- 如果 MAX30102 模块自带上拉，和板上上拉并联后仍应保持 I2C 波形稳定；不稳定时先把 I2C 降到 100 kHz。
- 本轮设备代码复用现有 `machine.I2C(1, freq=400000)`，因为原项目已经用 I2C1 连接 LIS2DH12/AHT20。

## 后续需要改引脚时怎么规划
1. 先确认新引脚在 STM32F413ZH 上支持 I2C SDA/SCL 复用，且没有被 LCD、GNSS、EC200U、按键或现有传感器占用。
2. 如果仍使用硬件 I2C1，只改集中初始化位置，不改 TCP CSV 协议、服务端或网页。
3. 如果改到另一路硬件 I2C，先创建新 `machine.I2C(id, ...)` 并只让 MAX30102 使用该总线。
4. 修改后先运行 I2C scan，确认能看到地址 `0x57`。
5. 再读 MAX30102 Part ID，最后验证 BPM 上报和 `/map` 显示。
