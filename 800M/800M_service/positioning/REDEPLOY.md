# 基站定位 — 重部署顺序

服务器炸了，在按主 `../DEPLOY.md` 重建好 xiaozhi-server 后，再做这几步把基站定位接回去：

1. **建中国小区库**（需 OpenCelliD token；已有 `cells.sqlite` 可直接用，跳过本步）：
   ```bash
   cd positioning
   python build_china_cells.py <OPENCELLID_TOKEN>   # 下 MCC=460 → cells.sqlite (~9MB, 13.9万条)
   ```

2. **打服务端补丁**（部署 resolver + hello 存小区 + get_weather 先基站后回落 IP，幂等+自动备份+冒烟）：
   ```bash
   python apply_server_patch.py
   ```
   改的文件：`plugins_func/functions/server_cell_resolver.py`(新增)、`core/handle/helloHandle.py`、`plugins_func/functions/get_weather.py`。
   参考已打好补丁的版本：`get_weather.py`(本目录上级 plugins_func/) 和 `helloHandle.patched.py`(本目录)。

3. **传库 + 配 cell_locator + 重启 + 端到端冒烟**：
   ```bash
   python apply_celldb_config.py
   ```
   会上传 `cells.sqlite`、往 `data/.config.yaml` 追加 `plugins.cell_locator`(db_path + reverse_geocode:false + online_fallback:opencellid + token)、重启、用真实样本小区跑端到端。

## 配置说明（`data/.config.yaml` → `plugins.cell_locator`）
- `db_path`: 本地 OpenCelliD SQLite（主，查询免 key）
- `reverse_geocode: false`: 不调 Nominatim（国内连不上），直接拿 `lat,lon` 喂 wttr.in（wttr.in 接受坐标）
- `online_fallback: opencellid` + `opencellid_token`: 本地库 miss 时查在线（实测国内可达 ~0.85s），再 miss 回落 IP

## 端到端验证（已通过 2026-06-25，模拟设备上报）
小区 `{mcc:460,mnc:0,lac:26740,cid:189308163}` → `(27.9984,120.5267)` → wttr.in → 真实天气文本。

## 还差的一步（需硬件）
设备端 `device_cell_report.py` 推到板子 `/usr/` 并接进 `protocol.py` 的 hello（见 README §4）。
**前提：板子插能上网的 SIM 并注册**（否则 `net.getCellInfo()` 无小区）。
