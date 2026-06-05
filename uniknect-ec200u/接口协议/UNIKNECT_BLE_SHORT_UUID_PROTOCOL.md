# UniKnect BLE Short UUID Protocol

## 版本说明
本文档描述当前 UniKnect 设备端实际实现的 BLE 发送协议。

该版本不是原始 A7Z `200helmet` 文档中的 128-bit UUID 协议。由于当前 UniKnect MicroPython 固件的 `quectel.BLE` 接口不支持字符串形式的 128-bit UUID，本版本改用整数型短 UUID。

## BLE 角色
UniKnect / EC200U 作为 BLE Peripheral / GATT Server。

手机、电脑或 A7Z 作为 BLE Central / GATT Client。

## 广播信息
设备广播名：

```text
200helmet
```

## GATT 服务
当前使用短 UUID：

```text
Service UUID:        0xFFE0
Characteristic UUID: 0xFFE1
Descriptor UUID:     0x2902
```

特征属性：

```text
Read + Notify
```

中心设备必须连接后订阅 `0xFFE1` 的 Notify，UniKnect 才会持续发送数据。

## 数据格式
每条 BLE 数据是一行 UTF-8 文本。

字段之间使用分号 `;` 分隔。

每条数据以换行符 `\n` 结束。

格式：

```text
KEY:value;KEY:value;...\n
```

## 当前发送字段
当前 `helmet_ble.py` 发送字段如下：

```text
HR:{bpm};SPD:{speed_int};SPD_KMH:{speed_float};LAT:{latitude};LON:{longitude};SAT:{satellites};DUR:{seconds};BT:1;ANT:0;GPS:{gps};RADAR_OK:0\n
```

示例：

```text
HR:72;SPD:18;SPD_KMH:18.0;LAT:24.50050;LON:118.64000;SAT:9;DUR:123;BT:1;ANT:0;GPS:1;RADAR_OK:0
```

## 字段说明
| 字段 | 类型 | 来源 / 含义 |
|---|---|---|
| `HR` | int | 心率 BPM，来自 `main.py` 的 `heart_bpm` |
| `SPD` | int | 整数速度 km/h，由 `speed_kmh` 四舍五入得到 |
| `SPD_KMH` | float | 一位小数速度 km/h，来自 GNSS `speed_kmh` |
| `LAT` | float | 纬度，保留 5 位小数 |
| `LON` | float | 经度，保留 5 位小数 |
| `SAT` | int | GNSS 卫星数 |
| `DUR` | int | 设备开机后的秒数，来自 `utime.ticks_ms() // 1000` |
| `BT` | bool | 当前固定为 `1` |
| `ANT` | bool | 当前固定为 `0` |
| `GPS` | bool | 当 `SAT >= 4` 且经纬度非 0 时为 `1`，否则为 `0` |
| `RADAR_OK` | bool | 当前固定为 `0` |

## 当前不发送字段
以下字段已按当前需求删除：

```text
HDG
BAT
```

原因：

- `HDG` 罗盘航向当前设备端没有可靠真北航向数据。
- `BAT` 电池电量当前设备端没有电池百分比数据。
- 当前需求明确不需要通过 BLE 发送这两个字段。

## 发送频率
最大 Notify 频率：

```text
5 Hz
```

也就是最多每 200 ms 发送一次。

如果中心设备没有连接或没有订阅 Notify，则不发送。

## 发送条件
UniKnect 只有在以下条件同时满足时才发送：

1. `helmet_ble.start()` 初始化成功。
2. 中心设备已连接。
3. 中心设备已订阅 `0xFFE1` Notify。
4. 当前没有处于 `audio_busy` 状态。

## 与原始 A7Z 协议的差异
原始 A7Z 文档要求：

```text
Service UUID:        4fafc201-1fb5-459e-8fcc-c5c9c331914b
Characteristic UUID: beb5483e-36e1-4688-b7f5-ea07361b26a8
```

当前 UniKnect 实现使用：

```text
Service UUID:        0xFFE0
Characteristic UUID: 0xFFE1
```

原始 A7Z 文档将 `HDG` 和 `BAT` 列为必需字段。

当前 UniKnect 实现不发送：

```text
HDG
BAT
```

因此 A7Z 端如果要接收当前 UniKnect 数据，需要临时兼容：

- 设备名 `200helmet`
- Service `0xFFE0`
- Characteristic `0xFFE1`
- 缺省 `HDG`
- 缺省 `BAT`

## nRF Connect 测试方式
1. 运行 UniKnect 主程序。
2. 手机打开 nRF Connect。
3. 扫描并连接 `200helmet`。
4. 找到服务 `0xFFE0`。
5. 找到特征 `0xFFE1`。
6. 订阅 Notify。

订阅成功后，UniKnect 串口应出现：

```text
[HELMET-BLE] connected ...
[HELMET-BLE] notify enabled
[HELMET-BLE] notify tx#1 HR:...
```

## 当前设备端相关文件
```text
main.py
helmet_ble.py
```

独立 BLE 测试脚本：

```text
ec200u_200helmet_ble_notify.py
```

主程序运行时不依赖该测试脚本。
