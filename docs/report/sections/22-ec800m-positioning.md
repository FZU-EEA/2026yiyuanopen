# EC800M 定位 (基站/OpenCelliD/高德IP)

## 1. 概述

本子系统为「2026 移远科技·智能骑行头盔」融合平面中 **4G 语音助手(小智服务端线)** 提供**城市级地理定位能力**。目标设备是 **EC800M-CN-LE**——一块**没有 GNSS 硬件**的蜂窝模组，因此无法用卫星或厂商一键云定位来自我定位。本子系统用「**设备读原始基站小区 → 服务端把 {MCC,MNC,LAC/TAC,CID} 解析为经纬度 → 反查城市**」的方式，把设备大致位置(城市级)喂给语音助手，主要服务于 `get_weather` 插件的「本地天气」查询(没有明确城市时用当前基站城市)。

在系统中的位置：
- **所属平面**：4G 语音助手服务端(小智 xiaozhi-esp32-server，CPython)+ 设备端(QuecPython 固件)。
- **交付原则**：**纯本地/增量交付，不改线上核心逻辑**；服务端接入是「先基站、后回落 IP」的**附加式补丁**，基站未命中时完全回落到原有 IP 定位逻辑，不影响既有行为。
- **生产机**：`114.66.31.212`(darken_neko / `800m_service`)，与语音线、免 key 插件同机部署。

三条候选定位路径的权威结论(README §1)：

| 方案 | 结论 | 依据 |
|------|------|------|
| GNSS(`quecgnss`) | 不可用 | EC800M-CN-**LE** 无 GNSS 硬件；`quecgnss` 仅支持 `EC800MCNGA`/`EC800GCNGA` 等 **-GA** 带 GNSS 版本(及 EC200U 等) |
| QuecLocator 一键云定位(`cellLocator.getLocation()`) | 不可用 | stub 支持型号表只有 EC600S/EC600N/EC800N/EC200U/EC600U/EG912U/EG915U，**不含 EC800M**；且需 16 位 token |
| `net.getCellInfo()` 原始小区 + 服务端解析 | **采用** | QuecPython 通用 `net.*` 接口，所有蜂窝模块都支持 |

## 2. 硬件与平台

| 项 | 值 |
|----|----|
| 设备模组 | 移远 **EC800M-CN-LE**(LTE Cat.1，无 GNSS) |
| 设备运行时 | **QuecPython**(MicroPython 派生；无 f-string/walrus/type annotation/`typing`/`threading`) |
| 设备可用模块 | `net`、`modem`、`utime`、`ujson`、`usocket`、`request`(可选 HTTP 客户端) |
| 服务端 | CPython(小智 xiaozhi-esp32-server)，生产机 `114.66.31.212` |
| 服务端依赖 | `sqlite3`(标准库)、`requests`(在线 fallback / 逆地理)、`csv`、`math`、`json`、`logging` |
| 上行链路 | WSS(设备 `usr.protocol.WebSocketClient.hello()`)；备用 HTTP POST |

**LTE 小区元组字段布局**(设备端 `net.getCellInfo()` 返回值第 3 个列表元素，即 LTE 列表中每条元组)：

| 下标 | 常量 | 含义 | 备注 |
|------|------|------|------|
| 0 | `LTE_FLAG` | 服务/邻区标志 | `flag==0` 为服务小区 |
| 1 | `LTE_CID` | Cell ID | |
| 2 | `LTE_MCC` | MCC | **十六进制，需转十进制**(见 §7) |
| 3 | `LTE_MNC` | MNC | 已是十进制 |
| 4 | `LTE_PCI` | 物理小区 ID | |
| 5 | `LTE_TAC` | TAC | LTE 下等价于 OpenCelliD 的 `area`(GSM/UMTS 用 LAC) |
| 6 | `LTE_EARFCN` | EARFCN | |
| 7 | `LTE_RSSI` | 名义 RSSI | **实际承载 RSRP**(EC800M) |
| 8 | `LTE_RSRQ` | RSRQ | |
| 9 | `LTE_SINR` | SINR | |

> 注：本子系统无 GPIO/USART/I2C 直连传感器——定位数据完全来自蜂窝网络软件接口，无引脚级接线。

## 3. 软件架构与关键模块

**设备端** `device_cell_report.py`(QuecPython)：
- `_read_cellinfo()`：调 `net.getCellInfo()`(阻塞 3–5s，失败返回 -1)，带 `CELLINFO_RETRY=3` 次重试、`CELLINFO_BACKOFF_MS=1500` 退避。
- `_mcc_hex_to_dec(raw_mcc)`：**MCC 十六进制→十进制转换**(核心坑修复)。`int` 走 `"%x" % raw_mcc` 取十六进制数字串再 `int(...,10)`；字符串去 `0x` 前缀后同理。`0x460`(十进制 1120)→`"460"`→`460`。
- `_serving_helpers()`：用 `net.getServingCi()/getServingMcc()/getServingMnc()/getServingLac()` 补洞，返回 -1 归一为 `None`；MCC 同样过 hex→dec。
- `_parse_lte_cell(tup, is_serving)`：把一条 LTE 元组归一化为 dict，**同时暴露 `tac` 和 `lac`(二者相等)** 以适配 OpenCelliD 的 `area` 列。
- `build_cell_payload()`：主入口。优先 LTE；`flag==0` 取服务小区，最多 `MAX_NEIGHBORS=2` 个邻区；服务小区缺字段时用 `_serving_helpers()` 补齐；无可用服务小区(MCC/CID 缺)返回 `None`；`device_id` 取 `modem.getDevImei()`。
- `attach_to_hello(hello_dict)`(**选项 A，推荐**)：把 `build_cell_payload()` 产物塞进已有 WS hello 的 `"location"` 键，零额外往返、零新 socket。
- `report_via_http(url, extra)` / `_raw_http_post(url, body)`(**选项 B，备用**)：优先用 `request` 模块 POST，否则退化为 `usocket` 手写 HTTP/1.1 POST(仅 `http://`)，带 `HTTP_RETRY=3`/`HTTP_BACKOFF_MS=2000`/`HTTP_TIMEOUT_S=15`。

**服务端** `server_cell_resolver.py`(CPython)：
- `build_sqlite_from_csv(csv_path, db_path, radio_filter)`：把 OpenCelliD CSV dump 建成本地 SQLite，5 万条批量 `executemany`，建 `(mcc,mnc,area,cell)` 复合索引。可用 `radio_filter=("LTE","UMTS","GSM")` 缩库。
- `_csv_index_map(header)`：容忍 CSV 有/无表头，无表头则按 OpenCelliD 标准列序解析。
- `_get_db(db_path)`：进程内缓存 SQLite 连接(`check_same_thread=False`)。
- `lookup_local(...)`：**主查**，`(mcc,mnc,area,cell)` 精确匹配，`accuracy = max(range, 300)`(range 偏乐观，兜底 300m)。
- `lookup_online(...)`：**在线 fallback**，支持 `opencellid`(GET `cell/get`)和 `unwired`(POST `process.php`)，需 token。
- `resolve_cell(serving, config)`：给一个服务小区 dict → `(lat,lon,acc)`；先本地库后在线；`area` 取 `lac` 缺则取 `tac`。
- `reverse_geocode_city(...)`：Nominatim 逆地理(zh-CN)；`reverse_geocode=False` 时直接返 `None`(让上层用 `lat,lon` 喂 wttr.in)。
- `amap_reverse_city(lat,lon,key)` / `amap_ip_location(ip,key)`：**高德逆地理 / 高德 IP 定位**(替代国内连不上的 Nominatim；基础 Web 服务 key 即可)。
- `resolve_location_for_weather(conn, config)`：**对外总入口**。顺序：①设备上报基站→坐标→(高德或 Nominatim)城市；②基站未命中→高德 IP 定位(设备蜂窝 IP)。结果按 `device_id` 缓存到 `CacheType.LOCATION`(键 `cell_<device_id>`)。返回城市名 / `"lat,lon"` / `None`(交回原 IP 逻辑)。

## 4. 关键文件清单

| 路径(相对 `800M/800M_service/positioning/`) | 作用 |
|------|------|
| `device_cell_report.py` | 设备端(QuecPython)：读 `getCellInfo()` → MCC hex→dec → ujson payload → 注入 hello / HTTP 上报 |
| `server_cell_resolver.py` | 服务端(CPython)：OpenCelliD SQLite 主查 + 在线 API 备用 + 高德/Nominatim 反查城市 + get_weather 接入 helper；带 CLI 自检 |
| `build_china_cells.py` | 用 OpenCelliD token 下载中国(MCC=460)库并建 `cells.sqlite`(下载→gunzip→建库→自检) |
| `apply_server_patch.py` | 通过 SSH/SFTP 部署 resolver + 打 `helloHandle.py`/`get_weather.py` 补丁(幂等 sentinel + `.bak.predeploy` 备份 + py_compile + smoke + 重启) |
| `apply_celldb_config.py` | 上传 `cells.sqlite` + 往 `data/.config.yaml` 追加 `plugins.cell_locator` + 端到端冒烟 + 重启 |
| `helloHandle.patched.py` | 已打好补丁的 `handleHelloMessage`(存 `conn.cell_location`)参考版 |
| `cells.sqlite` | 本地 OpenCelliD 库(138,948 行；~9MB) |
| `460.csv` / `460.csv.gz` | OpenCelliD 中国子集原始 dump(194,484 行原始 CSV / gz ~3MB) |
| `README.md` | 设计与接入完整说明(含数据流图) |
| `REDEPLOY.md` | 服务器炸后的重部署顺序(3 步脚本) |
| `apply_huoshan_tts.py` / `huoshan_double_stream.patched.py` | 同目录 TTS 相关(非定位子系统) |

## 5. 协议与数据格式

**设备 → 服务端 payload**(`build_cell_payload()` 产出，随 WS hello 的 `location` 键上行)：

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

**OpenCelliD CSV 列序**(标准 dump，本地 `460.csv` **无表头**，直接数据行)：
```
radio, mcc, net(=mnc), area(=lac/tac), cell(=cid), unit, lon, lat, range, samples, changeable, created, updated, averageSignal
```
样例行：`GSM,460,0,26427,10143,0,120.6947,30.6373,1192,21,1,1459703150,1754672769,0`

**本地 SQLite 表结构**：
```sql
CREATE TABLE cells ( mcc INTEGER, mnc INTEGER, area INTEGER, cell INTEGER,
                     lon REAL, lat REAL, range INTEGER, radio TEXT);
CREATE INDEX idx_cell ON cells (mcc, mnc, area, cell);
```

**在线 API 请求**：
- OpenCelliD GET `https://opencellid.org/cell/get`，参数 `key, mcc, mnc, lac, cellid, format=json`。
- Unwired POST `https://us1.unwiredlabs.com/v2/process.php`，body `{token, radio:"lte", mcc, mnc, cells:[{lac,cid}], address:0}`。
- 高德逆地理 `https://restapi.amap.com/v3/geocode/regeo`(`key, location="lon,lat"`)。
- 高德 IP 定位 `https://restapi.amap.com/v3/ip`(`key, ip`)。
- OpenCelliD dump 下载 `https://opencellid.org/ocid/downloads`(`token, type=mcc, file=460.csv.gz`)。
- 天气下游 `wttr.in/{location}?format=j1`(location 可为城市名或 `lat,lon`)。

**CLI 自检**：`python server_cell_resolver.py <mcc> <mnc> <lac/tac> <cid>`，例 `... 460 0 12880 187055887`。

**服务端配置**(`data/.config.yaml` → `plugins.cell_locator`)：
```yaml
plugins:
  cell_locator:
    db_path: <SRV>/plugins_func/functions/cells.sqlite
    reverse_geocode: false          # 不调 Nominatim(国内连不上)，直接 lat,lon 喂 wttr.in
    online_fallback: opencellid
    opencellid_token: pk.622858167b57341e9233a1c117aade6e
    # amap_key: <可选，启用高德逆地理/IP 定位>
```

## 6. 数据流与工作流程

1. 设备连上 WSS，准备发首条 `WebSocketClient.hello()`。
2. `attach_to_hello()` 调 `build_cell_payload()`：`net.getCellInfo()`(重试/退避)取 LTE 服务小区+邻区，`_serving_helpers()` 补洞，**MCC hex→dec**，组 ujson，塞进 hello 的 `location` 键。
3. hello 上行到服务端。`handleHelloMessage()` 把 `msg_json["location"]` 存到 `conn.cell_location`。
4. 用户问天气且无明确城市 → `get_weather._resolve_location()` 先调 `resolve_location_for_weather(conn, config)`。
5. resolver 取 `serving` → `resolve_cell()`：本地 `cells.sqlite` 精确查 → miss 则在线 OpenCelliD/Unwired → 得 `(lat,lon,acc)`。
6. 反查城市：有 `amap_key` 走高德逆地理；否则 Nominatim；`reverse_geocode=false` 时直接用 `"lat,lon"`。
7. 基站全程 miss → 高德 IP 定位(设备蜂窝 IP)兜底 → 仍无 → 返 `None` 回落原 IP 逻辑。
8. 结果按 `device_id` 缓存(`CacheType.LOCATION` 键 `cell_<id>`) → 城市/坐标喂 `wttr.in/{loc}?format=j1` → 天气文本 → LLM。

```mermaid
flowchart TD
    A["设备 net.getCellInfo()"] --> B["build_cell_payload: MCC hex to dec + 邻区"]
    B --> C["attach_to_hello: location 块注入 WS hello"]
    C --> D["服务端 handleHelloMessage: 存 conn.cell_location"]
    D --> E["get_weather resolve_location_for_weather"]
    E --> F["resolve_cell: 本地 cells.sqlite 精确查"]
    F -->|命中| H["坐标 lat,lon,acc"]
    F -->|未命中| G["在线 OpenCelliD / Unwired"]
    G -->|命中| H
    G -->|未命中| I["高德 IP 定位 兜底"]
    H --> J["反查城市: 高德 regeo / Nominatim / 直接 lat,lon"]
    I --> K
    J --> K["城市或坐标 缓存 CacheType.LOCATION"]
    K --> L["wttr.in format=j1 -> 天气文本 -> LLM"]
    I -->|仍无| M["返回 None -> 回落原 IP 逻辑"]
```

## 7. 关键技术与攻坚

- **MCC 十六进制坑(核心)**：问题——EC800M 城市定位全错。根因——EC100Y/EC600S/EC600N/EC600E/EC800E/EC200A/**EC600M/EC800M** 系列的 `net.getCellInfo()`/`getServingMcc()` 返回的 **MCC 是十六进制**：原始 `0x460`(十进制 1120)的十六进制数字 `460` 才是真 MCC(中国 460)；直接当十进制用会查不到库。解决——`_mcc_hex_to_dec()` 用 `"%x" % raw` 取十六进制数字串再 `int(...,10)`。MNC 本身十进制不转。

- **EC800M 无自定位路径**：问题——想一键拿坐标。根因——LE 版无 GNSS；QuecLocator 型号表不含 EC800M。解决——退到通用 `net.getCellInfo()`，把解析下沉到服务端。

- **LTE 用 TAC 而非 LAC**：问题——OpenCelliD 只有 `area` 列。根因——LTE 的 area 语义是 TAC，GSM/UMTS 才是 LAC。解决——payload 同时给 `tac` 和 `lac`(相等)，resolver `area=lac or tac`。

- **`getCellInfo()` 阻塞且易失败**：根因——该调用阻塞 3–5s、失败返 -1。解决——3 次重试 + 1.5s 退避；hello 前只调一次(小区变化慢，不必每轮刷新)。

- **Mozilla Location Service 关停 / 查询要 key**：解决——自建 OpenCelliD dump 本地 SQLite，**查询完全离线免 key**，token 只在下载库时用。

- **国内连不上 Nominatim**：问题——逆地理超时。解决——`reverse_geocode:false` 直接把 `lat,lon` 喂 wttr.in(其接受坐标)；或配 `amap_key` 走高德逆地理。**实测在线 OpenCelliD 国内可达 ~0.85s**。

- **不能改线上核心**：解决——附加式补丁：`helloHandle` 3 行存小区、`get_weather` 先基站后回落 IP；补丁脚本幂等(sentinel 检测)、自动 `.bak.predeploy` 备份、py_compile + smoke 后才重启。

- **OpenCelliD range 偏乐观**：解决——`accuracy = max(range, 300)` 兜底 300m。精度预期：市区 ~200m–1km、郊区 ~1–3km、农村/高速数 km+，**够城市级天气、不够街道级导航**。

## 8. 部署 / 运行 / 状态

**重部署顺序**(`REDEPLOY.md`，服务器重建 xiaozhi-server 后)：
1. `python build_china_cells.py <OPENCELLID_TOKEN>` —— 下 MCC=460 → `cells.sqlite`(~9MB，13.9 万条；已有库可跳过)。
2. `python apply_server_patch.py` —— 部署 resolver + 打 `helloHandle.py`/`get_weather.py` 补丁(幂等 + 备份 + 冒烟)。
3. `python apply_celldb_config.py` —— 传库 + 配 `cell_locator` + 重启 + 端到端冒烟。

**部署目标**：生产机 `114.66.31.212`(root)，服务根 `/root/darken_neko/800m_service/xiaozhi-esp32-server/main/xiaozhi-server`；`cells.sqlite` 与 resolver 放 `plugins_func/functions/`；配置写 `data/.config.yaml`。补丁经 `systemctl restart xiaozhi` 生效并扫 `journalctl` 报错。

**已验证**(2026-06-25，模拟设备上报)：小区 `{mcc:460,mnc:0,lac:26740,cid:189308163}` → `(27.9984,120.5267)` → wttr.in → 真实天气文本，端到端通过。

**尚缺(需硬件)**：把 `device_cell_report.py` 推到板子 `/usr/` 并接进 `protocol.py` 的 hello(README §4)。**前提：板子插能上网的 SIM 并注册**，否则 `net.getCellInfo()` 无小区。

**库现状**：本地 `460.csv` 194,484 行原始记录；`cells.sqlite` 经 `radio_filter=(LTE,UMTS,GSM)` 后 **138,948 行**，带 `(mcc,mnc,area,cell)` 复合索引。默认城市回落为泉州。
