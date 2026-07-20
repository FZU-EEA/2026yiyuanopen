# humanthere_2812 配置 —— 全部可调参数集中在此
# 参考 spec: docs/superpowers/specs/2026-07-03-humanthere-2812-design.md

# ---- 灯条 ----
LED_PIN     = 2            # WS2812 数据脚 = GPIO2。普通 ESP32-S3:接排针标"2"的脚,任意空闲GPIO均可
#   (避开 strapping 脚 GPIO0/3/45/46、USB 19/20、flash/PSRAM 26-37、板载RGB 48)。
#   XIAO ESP32-S3 则接 D1 焊盘(=GPIO2);别用 D8/D9=GPIO7/8(板载SD卡SPI脚有上拉)。
LED_COUNT   = 249          # 实测:4m×60/m=240 + 另接9颗 = 249(总长≈4.15m)
COLOR_ORDER = "RGB"        # 台架若红显绿→改 "GRB"(DSLamp 面板曾是 GRB)
PITCH       = 1.0 / 60     # 米/灯
FPS         = 30
MASTER      = 1.0          # 主亮度上限(控总电流);实测0.5+GAMMA2.6会把"远"渲染成RGB(2,3,7)近乎全黑,调亮
GAMMA       = 1.8          # 从2.6降到1.8,避免暗色区间被压得肉眼不可见;满3m+电流预算需重新核实
MIN_BRIGHTNESS = 0.3       # 保底亮度:只要有光斑,峰值channel不低于此比例(led_out.apply_floor 强制)

# ---- 光斑 ----
SIGMA_MIN   = 1.5          # 近:窄(单位=灯)
SIGMA_MAX   = 9.0          # 远:宽(原18.0,泛光范围缩小50%,全距离连续插值生效)
AMP_NEAR    = 1.0
AMP_FAR     = 0.5
PY_MAX      = 5.0          # 远近归一化用(米);实测雷达 |x| 常在 3.7~4.2,先按此估,待实测远近对比校准
HUE_NEAR    = 0.0          # 近=红(0度)
HUE_FAR     = 240.0        # 远=蓝(240度);近远之间线性扫色相,途经橙黄绿青=幻彩过渡(不是RGB直接插值)
SAT         = 1.0         # 饱和度(色相扫描时保持满饱和度,靠 AMP_NEAR/AMP_FAR 控制近亮远暗)
MULTI       = True         # 支持多目标同屏(各自独立光斑,亮度叠加);False=只亮最近一个
MAX_TARGETS = 3

# ---- 几何标定 ----
# 简化方案(不做走位标定,详见 spec §6):居中不做走位标定,超范围靠 renderer 边缘泛光兜底。
# 实测确认的雷达轴语义(不是最初以为的方向):
#   x = 深度距离,数值越大离雷达越远(实测持续为负,geometry.to_corridor 内部取绝对值)
#   y = 左右侧偏,决定灯条上的具体位置
# 映到灯条:  px = OX + SX*y  (沿灯条位置,m)
#            py = OY + SY*|x| (远近/聚焦距离,m) ← OY=0,SY=1,越大越泛光
# 超出灯条物理范围(px<0 或 px>灯长)→ renderer 夹到边缘+按最远处理(边缘泛光),不是裁掉不显示
#
# ⚠️ 标定改版:之前用"y=4为中点,居中+大量夹边"的方案,实测发现真实活动区域集中在
# y 较小的一段(观测到 0.2~3.15 都有),用"居中"会把 y<1.925 整段全部压扁到同一个
# 边缘点,导致多个目标即使 y 差 0.4+ 米也会渲染成同一个位置——分辨率浪费在了没人去的
# 那一头。改成**整段线性映射到整条灯条**:y=0 → 灯条左端,y=4 → 灯条右端(4米覆盖
# 实测活动范围,按需调整这个 4)。
# OX/SX 解法:y=0→px=0, y=Y_SPAN→px=灯长  →  OX=0, SX=灯长/Y_SPAN
# 若发现光斑左右反了→ SX 取负(同时 OX 要重新按上式解,变成 OX=灯长, SX=-灯长/Y_SPAN)
_STRIP_LEN = LED_COUNT * PITCH         # 灯条物理长度(米)= 实际灯数×每灯间距。改 LED_COUNT 会自动跟着变
# 两点标定(2026-07-21 实测):人站灯条两端记录雷达 y(沿灯条=平行轴)
Y_START = 1.08     # 起点(灯0)处雷达 y
Y_END   = 5.06     # 终点(最后一颗灯)处雷达 y
# px(沿灯条位置)← y:  y=Y_START->px=0, y=Y_END->px=_STRIP_LEN
# 若发现光斑左右反了(你往起点走它往终点跑)→ 把 Y_START 和 Y_END 的值对调即可
_SX = _STRIP_LEN / (Y_END - Y_START)
CAL = {"OX": -_SX * Y_START, "SX": _SX, "OY": 0.0, "SY": 1.0}   # py(远近)← |x|(深度轴)

# ---- 跟踪 / 平滑 / 行为 ----
GATE       = 1.2           # m,就近匹配门限(同后端 radar_mmwave.GATE)
ONE_EURO   = {"min_cutoff": 1.0, "beta": 0.02, "dcutoff": 1.0}
FADE_IN    = 0.12          # 每帧 alpha 增量(出现淡入)
FADE_OUT   = 0.08          # 每帧 alpha 减量(消失淡出)
TARGET_TIMEOUT = 600       # ms,单目标多久没匹配开始淡出(对齐后端 HOLD=0.6s)
FEED_STALE = 1500          # ms,整条 MQTT 多久没有效帧就当无人(渲染层面:无人渐隐)
MQTT_WATCHDOG_MS = 60000   # ms,放宽:已有 ping 探活,这里当兜底(没数据别狂重连)
MQTT_PING_MS     = 15000   # ms,纯订阅方主动发 PINGREQ 的间隔(必须 < keepalive=30s)

# ---- 网络 ----
# 注:接了 netprov 一键配网后,WiFi 由 App 配网存 flash;下面两行仅作 netprov 未配网时的参考,实际不再直接使用
WIFI_SSID = "nekoray"     # (netprov 接入后此项不再直接生效)
WIFI_PASS = "12345678"
MQTT_HOST = "114.66.31.212"      # 生产云端 relay broker(实测 radar/1765A4/frame 真实数据在这, ~20Hz)
MQTT_PORT = 1883
MQTT_USER = "dslamp"
MQTT_PASS = "Relay-DsLamp-2026"
MQTT_TOPIC = "radar/+/frame"    # 上游 radar/<id>/frame 通配订阅
MQTT_CLIENT_ID = "humanthere-s3"   # 必须全局唯一,别跟后端 radar-mmwave-*/dslamp 撞

# ---- 蓝牙触屏控制(独立模式,见 ble_main.py:完全不碰 WiFi/MQTT,只用触屏模拟人的位置)----
BLE_NAME = "humanthere2812"
BLE_STALE_MS = 800         # ms,超过这么久没收到蓝牙触摸消息 → 当无人(交给 tracker 正常淡出)
