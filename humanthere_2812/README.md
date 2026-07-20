# humanthere_2812 — 雷达跟随光斑灯条(ESP32-S3 / MicroPython)

在贴墙 WS2812 灯条上渲染一个跟随人移动的高斯光斑:人沿走廊移动→光斑跟着移动;
人离灯条越近→光斑越窄越亮(聚光),越远→越宽越暗(泛光)。位置来自毫米波雷达
(E54-24LD12D),经 MQTT `radar/+/frame`(`$M,x,y,v...`)送到 S3。

## 数据源(与后端一致)
和 `smart-home-backend/drivers/radar_mmwave.py` 消费**同一个**雷达源:
云端中继 broker `114.66.31.212:1883`,topic `radar/+/frame`。MQTT 只有原始帧、
无稳定 id,S3 侧 `tracker.py` 自己做就近匹配(照后端 `_associate` 思路)。

## 一键配网(netprov)
`firmware/netprov.py` = 和雷达桥/台灯同一套 BLE 配网:首次开机开 BLE 等 App 配网,
配过自动连;broker/凭据内置 114。`main.py` 启动即 `netprov.ensure_wifi()`。

## 结构
- `firmware/` — 设备端 MicroPython:`main.py`(雷达模式)/`ble_main.py`(蓝牙触屏模拟模式)
  + `geometry/tracker/renderer/led_out/mqtt_source/netprov` + `config.py`(全部可调参数)
- `tools/` — `radar_monitor_server.py`(网页实时预览,复用固件同一套 tracker/renderer)、
  `deploy_com71.sh`(mpremote 烧录)、`fake_radar_pub.py`、LED 自检脚本等
- `tests/test_pure.py` — 纯逻辑 CPython 单测(geometry/tracker/renderer)

## 烧录
`bash tools/deploy_com71.sh COM71`(把 `firmware/*.py` 推进 S3 并复位)

## 标定
开 `tools/radar_monitor_server.py`(或部署版 `/radarmon/`)对着真人走位,调 `config.py`:
左右反→`CAL.SX` 取负;远近反→`SY/OY`;覆盖范围→`Y_SPAN`/`PY_MAX`。
