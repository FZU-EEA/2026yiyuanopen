# sweet_home 固件联网:蓝牙配网 + 自动连 114 云端 MQTT

给这些本地设备(LED / 舵机 / 门 / OLED)加了两件事,**本地按键控制原样保留**,联网是叠加的:

1. **蓝牙配网**:第一次上电没存 WiFi 时,设备自动开 BLE 广播(名字=`<类型>-<芯片ID后6位>`,如 `Door-1A2B3C`),
   用安卓 App「设置 → 蓝牙配网 → 设备直连配网 · ESP32」扫到它、填 WiFi 名/密码写进去,存 flash,以后开机直接连。
2. **自动连 114 云端 MQTT**(`114.66.31.212`,user `dslamp`),订阅命令、上报状态。

## 两个共用模块(放在 firmware 根,各设备 `import` 即可)

- `netprov.py` — `ensure_wifi(name)`(BLE配网/连WiFi)+ `connect_mqtt(id)`(连114)+ `wifi_kick()`(非阻塞重连)。
- `netmqtt.py` — `Net(kind, on_cmd)`:`start()` 连接+订阅,`tick()` 放进主循环收命令/上报/断线自愈(不阻塞按键),`publish(state)` 上报。

**刷板**:把 `netprov.py`、`netmqtt.py` 和对应设备的 `main.py`(door 还要 `door_logic.py`,oled 还要 `ssd1306.py`)一起拷进设备。
需要 `umqtt.simple`(MicroPython:`import mip; mip.install("umqtt.simple")` 或固件自带)。

## MQTT 主题与命令

主题:`sweet_home/<类型>/<ID>/cmd`(下发命令)、`sweet_home/<类型>/<ID>/state`(状态上报,retain)。

| 设备 kind | 命令(往 cmd 发) | 状态(state) |
|---|---|---|
| `led`   | `on` / `off` | `on` / `off` |
| `servo` | `forward` / `reverse` / `stop` / `auto`(交回本地) | `forward`/`reverse`/`stop` |
| `door`  | `open` / `close` | `open` / `close` |
| `oled`  | `on` / `off` / `vol+` / `vol-` / `vol:<0-N>` / `video` / `stop` | `on vol<N>` / `off` |

本地按键随时可用,且**本地一动就优先**(servo 会自动收回云端覆盖)。想重新配网:`netprov.clear()` 后重启(或清掉 flash 里的 `netcfg.json`)。
