# 基站定位 (Cell-Tower / LBS Positioning) — EC800M-CN-LE

让没有 GNSS 的 EC800M-CN-LE 设备把自身大致位置（城市级）喂给服务端语音助手，
用于 `get_weather` 的"本地天气"查询。**纯本地交付，不改线上服务器。**

---

## 1. 为什么不用卫星 / 一键云定位（权威事实）

| 方案 | 结论 | 依据 |
|------|------|------|
| **GNSS（`quecgnss`）** | ❌ 不可用 | EC800M-CN-**LE** 无 GNSS 硬件。`quecgnss` 仅支持 EC200U.../`EC800MCNGA`/`EC800GCNGA` 等 **-GA** 带 GNSS 版本。 |
| **QuecLocator 一键云定位（`cellLocator.getLocation()`）** | ❌ 不可用 | stub 支持型号表只有 EC600S/EC600N/EC800N/EC200U/EC600U/EG912U/EG915U，**不含 EC800M**；且需 16 位 token。 |
| **`net.getCellInfo()` 原始小区 + 服务端解析** | ✅ 采用 | QuecPython 通用 net.* 接口，所有蜂窝模块都支持。本方案即基于此。 |

---

## 2. 架构与数据流

```
┌──────────────────────────── 设备端 (QuecPython, EC800M-CN-LE) ───────────────────────────┐
│                                                                                          │
│  net.getCellInfo()            device_cell_report.py                                       │
│  ┌───────────────┐  原始LTE   ┌──────────────────────────────┐                            │
│  │ (gsm,umts,lte)│──元组────► │ build_cell_payload()          │                            │
│  └───────────────┘            │  · flag==0 取服务小区          │                            │
│  net.getServingMcc/Mnc/       │  · MCC 十六进制 → 十进制 (★坑)  │                            │
│      Lac/Ci()  ── 补洞 ──────► │  · +1~2 个邻区                 │                            │
│                               │  · 组 ujson payload            │                            │
│                               └──────────────┬───────────────┘                            │
│                                              │                                            │
│              选项A(推荐): attach_to_hello()   │   选项B(备用): report_via_http()             │
│              把 "location" 块塞进已有 WS hello │   单独 HTTP POST 到 /lbs                      │
└──────────────────────────────────────────────┼────────────────────────────────────────────┘
                                               │  WSS  (usr.protocol.WebSocketClient.hello)
                                               ▼
┌──────────────────────────── 服务端 (xiaozhi-server, CPython) ───────────────────────────┐
│                                                                                          │
│  handleHelloMessage(conn, msg_json)                                                       │
│    conn.cell_location = msg_json.get("location")      ← 3 行补丁(见 §5)                     │
│                                                                                          │
│  get_weather._resolve_location(conn, ...)                                                 │
│    ┌─────────────────────────────────────────────────────────────────────┐               │
│    │ server_cell_resolver.resolve_location_for_weather(conn)               │               │
│    │   serving = conn.cell_location["serving"]                             │               │
│    │   resolve_cell(serving) ──► (lat, lon, acc)                           │               │
│    │        ├─ lookup_local()  本地 OpenCelliD SQLite  ★主                  │               │
│    │        └─ lookup_online() OpenCelliD/Unwired API (token)  备用          │               │
│    │   reverse_geocode_city(lat,lon) ──► "厦门市"                           │               │
│    │   缓存 CacheType.LOCATION["cell_<device>"]                             │               │
│    └─────────────────────────────────┬───────────────────────────────────┘               │
│                                       │ city 字符串                                        │
│              命中 → 用基站城市          │   未命中 → 回落到原 IP 逻辑(get_ip_info)              │
│                                       ▼                                                   │
│                          wttr.in/{city}?format=j1  ──► 天气文本 ──► LLM                      │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

**数据流一句话**：设备 `net.getCellInfo()` → MCC(hex→dec)+MNC+TAC+CID 的 ujson →
随 WS `hello` 上行 → 服务端 resolver 查本地 OpenCelliD → (lat,lon) → 反查城市 → 喂 wttr.in。

---

## 3. payload 格式（设备 → 服务端）

`device_cell_report.build_cell_payload()` 产出：

```json
{
  "v": 1,
  "type": "cell",
  "ts": 123456789,
  "device_id": "<IMEI>",
  "radio": "LTE",
  "serving": {
    "radio": "LTE", "serving": true,
    "mcc": 460, "mnc": 0,
    "cid": 187055887, "tac": 12880, "lac": 12880,
    "pci": 123, "earfcn": 1850,
    "rsrp": -85, "rsrq": -10, "sinr": 12
  },
  "neighbors": [
    { "radio": "LTE", "serving": false, "mcc": 460, "mnc": 0,
      "cid": 187055888, "pci": 200, "rsrp": -98 }
  ]
}
```

> **★ EC800M 的 MCC 十六进制坑**：`net.getCellInfo()`/`getServingMcc()` 在
> EC100Y/EC600S/EC600N/EC600E/EC800E/EC200A/**EC600M/EC800M** 系列上返回的 MCC 是
> 十六进制。原始 `0x460`（十进制 1120）的十六进制数字 `460` 才是真正的 MCC（中国 460）。
> 设备端 `_mcc_hex_to_dec()` 已处理：`"%x" % 0x460` → `"460"` → `int("460")` → `460`。
> MNC 本身就是十进制，不用转。LTE 的 **TAC 等同于 OpenCelliD 的 area 列**（GSM/UMTS 用 LAC）。

精度提示字段 `rsrp`（EC800M 的 LTE 元组里第 8 位名义是 RSSI，实际承载 RSRP）仅作信号强度记录，
当前 resolver 用 OpenCelliD 的 `range` 列做精度，不做多基站加权三角定位（见 §6 可扩展）。

---

## 4. 接入设备 app（选项 A，推荐，改动最小）

现有设备 app：`code/xz/deploy/main.py` + `code/xz/deploy/protocol.py`。
设备连上 WSS 后第一条消息是 `WebSocketClient.hello()`（protocol.py ~229 行）。
把本模块产出的 `location` 块塞进这条已有 hello，**零额外 round-trip、零新 socket**：

```python
# code/xz/deploy/protocol.py 的 WebSocketClient.hello() 里：
from usr.device_cell_report import attach_to_hello   # 把本文件 push 到 /usr

def hello(self):
    req = JsonMessage({ ... 现有 hello 内容 ... })
    attach_to_hello(req.kwargs)        # ← 只加这一行：注入 "location"
    try:
        with self.__resp_helper:
            self.send(req.to_bytes())
            ...
```

部署：把 `device_cell_report.py` push 到设备 `/usr/`（与现有 `protocol.py` 同目录，
import 名 `usr.device_cell_report`）。`getCellInfo()` 会阻塞 3–5s，hello 发送前调用一次即可，
后续不必每次刷新（小区变化慢）。

**选项 B（备用）**：若不想动 hello，调用
`report_via_http("http://<srv>:<port>/lbs")` 单独上报到一个新建的 `/lbs` HTTP 端点
（该端点需服务端另加，不在本次"不改线上"范围内；选项 A 不需要新端点）。

---

## 5. 接入 `get_weather`（服务端，约 10 行补丁）

> 以下是**给出的接入方式说明**，本交付不直接改线上服务器文件。

**(a) hello 处理器存下设备上报的小区**（`core/handle/helloHandle.py`，`handleHelloMessage` 内）：

```python
    location = msg_json.get("location")
    if location:
        conn.cell_location = location        # 给 resolver 读取
```

**(b) `get_weather._resolve_location()` 优先用基站城市**（`plugins_func/functions/get_weather.py`）：

```python
def _resolve_location(conn, location, default_location):
    from core.utils.cache.manager import cache_manager, CacheType
    if location:
        return location
    # —— 新增：先试基站定位 ——
    try:
        from plugins_func.functions import server_cell_resolver as lbs
        city = lbs.resolve_location_for_weather(conn, conn.config)
        if city:
            return city
    except Exception:
        pass
    # —— 原有 IP 逻辑保持不变（基站未命中时回落）——
    client_ip = getattr(conn, "client_ip", None)
    if client_ip:
        ...
    return default_location
```

`resolve_location_for_weather()` 返回的可以是城市名（如 `"厦门市"`），也可能是
`"lat,lon"` 字符串——**wttr.in 两者都接受**，所以下游 `wttr.in/{location}?format=j1` 不用改。
结果会缓存进已存在的 `CacheType.LOCATION`（键 `cell_<device_id>`），避免每轮对话重复查库/反查。

**(c) 配置**（`config.yaml` → `plugins.cell_locator`，全部可选）：

```yaml
plugins:
  cell_locator:
    db_path: /path/to/positioning/cells.sqlite   # 本地 OpenCelliD DB（主）
    online_fallback: opencellid                  # 或 unwired，不填则不用在线
    opencellid_token: "<free-token>"             # 在线 fallback 才需要
    reverse_geocode: true                        # false 则直接用 lat,lon 喂 wttr.in
```

把 `server_cell_resolver.py` 放到服务端能 import 的位置
（建议 `plugins_func/functions/` 旁，或加进 `PYTHONPATH`）。

---

## 6. 获取并加载 OpenCelliD dump（主数据源，查询时免 key）

Mozilla Location Service 已关停。推荐**自建 OpenCelliD CSV dump 本地查**：

1. **注册**免费账号：<https://opencellid.org/> → 拿到 API key（仅下载用，本地查询不需要）。
2. **下载** dump（整库或按 MCC=460 的中国子集，体积小很多）：
   ```bash
   # 单国（中国 MCC=460），推荐：
   curl -o cell_towers.csv.gz \
     "https://opencellid.org/ocid/downloads?token=<KEY>&type=mcc&file=460.csv.gz"
   gunzip cell_towers.csv.gz
   ```
   整库则 `type=full&file=cell_towers.csv.gz`（数 GB，按需）。
3. **建库**（一次性，建好后查询完全离线、免 key）：
   ```bash
   cd positioning
   python -c "import server_cell_resolver as r; \
              r.build_sqlite_from_csv('cell_towers.csv', 'cells.sqlite', radio_filter=('LTE','UMTS','GSM'))"
   ```
   生成 `cells.sqlite`（带 `(mcc,mnc,area,cell)` 复合索引）。`db_path` 指向它即可。
4. **自检**：
   ```bash
   python server_cell_resolver.py 460 0 12880 187055887
   # -> resolve_cell -> (lat, lon, range)  ；带 reverse_geocode 时再打印城市
   ```

**在线 fallback（可选）**：本地库未命中时，配置 `online_fallback` + `opencellid_token`
走 OpenCelliD `cell/get` 或 Unwired Labs `process.php`（均免费 token）。token 走 config，
不硬编码。

---

## 7. 精度预期

| 场景 | 单基站精度 | 够不够 |
|------|-----------|--------|
| 市区（基站密集） | ~200 m – 1 km | ✅ 足够定位到**城市**，喂天气没问题 |
| 郊区/乡镇 | ~1 – 3 km | ✅ 仍够到城市级 |
| 农村/高速 | 数 km+ | ⚠️ 可能落到邻县，天气仍大致可用 |

- **够用于**：城市级天气查询（本方案目标）。
- **不够用于**：导航 / 街道级定位。需要街道级请上 GNSS（换 -GA 机型）。
- 当前 resolver 用 OpenCelliD `range` 作 accuracy（floor 300m）。如需提升，可扩展
  `resolve_cell` 用 serving + neighbors 多基站按 RSRP 加权求质心（payload 已带邻区与 rsrp）。

---

## 8. 文件清单

| 文件 | 端 | 作用 |
|------|----|----|
| `device_cell_report.py` | 设备 (QuecPython) | 读 `getCellInfo()` → MCC hex→dec → ujson payload → 注入 hello / HTTP 上报 |
| `server_cell_resolver.py` | 服务端 (CPython) | OpenCelliD SQLite 主查 + 在线 API 备用 + 反查城市 + get_weather 接入 helper |
| `README.md` | — | 本文档 |
| `cells.sqlite` | 服务端 | 由 §6 第 3 步生成（不入库，按需构建） |
