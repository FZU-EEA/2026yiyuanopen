# netprov — ESP32(MicroPython)可插拔网络模块

把"连 WiFi + 连 114 云端 MQTT"抽成一个模块,几行插进现有固件;WiFi 凭据不写死,
第一次自动开 BLE 等安卓 App(设备直连配网)写入,存 flash,以后开机自连。

- `netprov.py` — 模块。`ensure_wifi(name=...)`(BLE配网/存储凭据)+ `connect_mqtt(id)`(连114)。
- `main-radar-example.py` — 毫米波雷达固件用它的示例(对比原 radar-esp32-main.py 只多 1 import + 2 行)。

BLE 配网协议(和 App `EspProvBle.kt` 对齐):服务 `6e401100…`,写特征 `6e401101…`(写 `ssid\npassword`),
通知特征 `6e401102…`(回 `WAIT/CONNECTING/OK <ip>/FAIL`)。App 端:设置→蓝牙配网→"设备直连配网 · ESP32"。
