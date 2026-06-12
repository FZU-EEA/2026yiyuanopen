# Spec · OPTIC BLE 配网

**Date:** 2026-05-26 · **Status:** design · **Owner:** Neko
**Depends on:** [2026-05-26-optic-mqtt-sync-protocol-design.md](./2026-05-26-optic-mqtt-sync-protocol-design.md)

## 1. Purpose

让用户通过手机 BLE，向 A7Z 一次性写入：
- Wi-Fi SSID + PSK（让 A7Z 加入家庭 Wi-Fi）
- MQTT broker host + port（让 A7Z 连 qsm368 broker，开启 spec ① 的同步通路）

不依赖外部网络的 onboarding 流程，零键盘输入到 A7Z。

## 2. Scope

**In scope**
- 复用现有 `tools/optic_ble.py` GATT service，新增 3 个 characteristic
- A7Z 端 Wi-Fi scan / apply 用 NetworkManager (`nmcli`)
- MQTT 配置持久化到 `/etc/optic-mqtt.conf`
- 实时状态 Notify 给手机（Wi-Fi 连接进度 / MQTT 连接进度）
- 错误反馈（PSK 错、broker 不可达）

**Out of scope**
- BLE Pairing / Encryption（MVP 不做，家庭场景接受）
- 802.1X 企业 Wi-Fi（只支持开放/WPA2/WPA3-Personal）
- Wi-Fi 6E / 2.4GHz vs 5GHz 显式区分（nmcli 自动）
- 多用户 / ACL（任何能 BLE 到 A7Z 的手机都能配网）

## 3. GATT Service Extension

Service UUID 复用：`12345678-1234-5678-1234-56789abcdef0`

| Char UUID | Name | Flags | 用途 |
|---|---|---|---|
| `...def1` | `cmd` | Write-w/o-Response | 已有，HUD 遥控（不变） |
| `...def2` | `wifi_scan` | Write + Notify | 触发扫描，按行 Notify SSID |
| `...def3` | `wifi_config` | Write | 写入 SSID/PSK/broker config |
| `...def4` | `status` | Read + Notify | 当前 Wi-Fi/MQTT 状态 |

## 4. Characteristic Specs

### 4.1 `wifi_scan` (Write + Notify)

**Write**：任意 1 byte（约定 `0x01` 表示"开始扫描"，其它保留）

**A7Z 行为**：fork 一个 thread 执行 `nmcli -t -f SSID,SIGNAL,SECURITY,IN-USE dev wifi list --rescan yes`，按行解析，每个有效 SSID 通过 Notify 推一条 JSON：

```jsonc
{"ssid": "HomeWifi", "rssi": -52, "sec": "WPA2", "current": false}
```

扫完发：
```jsonc
{"done": true, "count": 7}
```

**Notify 包大小**：MTU 默认 23 bytes，扣 ATT header 后 payload 20 bytes。一条 JSON 可能超 20 bytes → 分包用 Notify 多次发，每条独立 JSON。手机端按行解析。

> **MTU 优化（未来）**：手机端可调 ATT MTU 到 512，但不强制。先不优化。

### 4.2 `wifi_config` (Write)

**Write payload**（JSON，UTF-8）：

```jsonc
{
  "ssid": "HomeWifi",
  "psk":  "the-password",
  "mqtt_host": "192.168.3.200",
  "mqtt_port": 1883,
  "mqtt_user": null,                 // 可选，MVP 通常 null
  "mqtt_pass": null
}
```

> **大 payload**：JSON 约 100-150 bytes，超过 MTU 23 → 必须先 negotiate MTU 512（Web Bluetooth 自动），或分包。Web Bluetooth `writeValue` 自动用 Write Long 分包，无需手机端处理。

**A7Z 行为**（按序）：
1. 解析 + 校验（SSID 非空、port 1-65535）
2. 写 `/etc/NetworkManager/system-connections/optic-wifi.nmconnection`（或更简单：调 `nmcli dev wifi connect <SSID> password <PSK> ifname wlan0`）
3. 等待 Wi-Fi 连接（最多 30s）→ 期间通过 `status` notify 推进度
4. 写 `/etc/optic-mqtt.conf`（JSON: `{"broker":"host:port","client_id":"a7z-optic"}`）
5. `systemctl restart optic-mqtt-bridge`
6. 等 MQTT bridge 报告 connected（最多 10s）→ 通过 `status` notify 推
7. 全成功 → status notify 最终 `{wifi.connected:true, mqtt.connected:true}`

**写入失败 / 校验失败**：
- 立即通过 `status` notify 推 `{"error":"validation","field":"ssid","msg":"empty"}`
- 不修改 `/etc/optic-mqtt.conf`

### 4.3 `status` (Read + Notify)

**Read 返回 / Notify 推送**（任意状态变化时主动 Notify）：

```jsonc
{
  "ts": 1748233200,
  "wifi": {
    "state": "connected",         // disconnected | scanning | connecting | connected | failed
    "ssid": "HomeWifi",
    "ip": "192.168.3.203",
    "rssi": -48,
    "error": null                 // 非 null 时含 {"code":"auth_failed","msg":"..."}
  },
  "mqtt": {
    "state": "connected",          // disconnected | connecting | connected | failed
    "broker": "192.168.3.200:1883",
    "client_id": "a7z-optic",
    "last_msg_ts": 1748233199,
    "error": null
  },
  "host": "radxa-cubie-a7z",
  "fw": "optic-ble 0.4"
}
```

**Notify 触发时机**：
- Wi-Fi state 变化（NetworkManager D-Bus event）
- MQTT bridge 报告状态（mqtt_bridge.py 通过 unix socket 或 file watch 通知 optic_ble.py）
- 每 30s 一次 keepalive（不变化也发，让手机知道服务还活着）

## 5. Provisioning State Machine

A7Z 端状态（内部 enum）：

```
IDLE ─[wifi_config Write]→ APPLYING_WIFI
APPLYING_WIFI ─[NM connected]→ APPLYING_MQTT
APPLYING_WIFI ─[NM auth_failed]→ FAILED_WIFI ─[wifi_config Write 重试]→ APPLYING_WIFI
APPLYING_MQTT ─[mqtt connected]→ READY
APPLYING_MQTT ─[mqtt refused]→ FAILED_MQTT ─[wifi_config Write 改 host]→ APPLYING_MQTT
READY ─[wifi_config Write 重新配网]→ APPLYING_WIFI
```

每次状态切换 → 推 status notify。

## 6. A7Z Implementation

### 6.1 文件改动

```
tools/
  optic_ble.py        EXTEND  +  3 个新 Characteristic 类
  mqtt_bridge.py      NEW     来自 spec ① ，单独跑 systemd
  net_provision.py    NEW     封装 nmcli 操作 + Wi-Fi 扫描
service/
  optic-ble.service             不变（依然跑 optic_ble.py，但模块多了 prov 部分）
  optic-mqtt.service  NEW     拉起 mqtt_bridge.py
```

### 6.2 关键函数（伪代码）

```python
# net_provision.py
def scan_wifi() -> Iterator[dict]:
    out = subprocess.check_output(["nmcli","-t","-f","SSID,SIGNAL,SECURITY,IN-USE","dev","wifi","list","--rescan","yes"], text=True)
    for line in out.splitlines():
        ssid, sig, sec, inuse = line.split(":", 3)
        if not ssid: continue
        yield {"ssid": ssid, "rssi": int(sig)-100, "sec": sec or "open", "current": inuse=="*"}

def apply_wifi(ssid, psk) -> Iterator[dict]:  # yields progress dicts
    yield {"state":"connecting","ssid":ssid}
    try:
        subprocess.check_call(["nmcli","dev","wifi","connect",ssid,"password",psk,"ifname","wlan0"], timeout=30)
        # poll until connected
        for _ in range(30):
            state = nm_active_state()
            if state == "ACTIVE":
                ip = subprocess.check_output(["nmcli","-g","IP4.ADDRESS","dev","show","wlan0"], text=True).strip()
                yield {"state":"connected","ssid":ssid,"ip":ip}
                return
            time.sleep(1)
        yield {"state":"failed","error":{"code":"timeout","msg":"30s no link"}}
    except subprocess.CalledProcessError as e:
        yield {"state":"failed","error":{"code":"nmcli_error","msg":str(e)}}

def write_mqtt_conf(broker, port, user=None, password=None):
    cfg = {"broker": f"{broker}:{port}", "client_id": "a7z-optic"}
    if user: cfg["username"] = user
    if password: cfg["password"] = password
    pathlib.Path("/etc/optic-mqtt.conf").write_text(json.dumps(cfg))
    subprocess.run(["systemctl","restart","optic-mqtt"], check=True)
```

### 6.3 BLE-side handlers（in optic_ble.py）

```python
class WifiScanChar(Characteristic):
    flags = ["write", "notify"]
    def WriteValue(self, value, options):
        threading.Thread(target=self._scan, daemon=True).start()
    def _scan(self):
        for entry in net_provision.scan_wifi():
            self._notify(json.dumps(entry).encode())
        self._notify(b'{"done":true}')

class WifiConfigChar(Characteristic):
    flags = ["write"]
    def WriteValue(self, value, options):
        try:
            cfg = json.loads(bytes(value))
        except json.JSONDecodeError:
            STATUS.publish({"error":{"code":"bad_json","msg":"..."}}); return
        # validate
        if not cfg.get("ssid"):
            STATUS.publish({"wifi":{"state":"failed","error":{"code":"empty_ssid","msg":"..."}}}); return
        # apply async
        threading.Thread(target=self._apply, args=(cfg,), daemon=True).start()
    def _apply(self, cfg):
        for progress in net_provision.apply_wifi(cfg["ssid"], cfg["psk"]):
            STATUS.publish({"wifi": progress})
            if progress.get("state") == "failed": return
        net_provision.write_mqtt_conf(cfg["mqtt_host"], cfg["mqtt_port"], cfg.get("mqtt_user"), cfg.get("mqtt_pass"))
        STATUS.publish({"mqtt": {"state":"connecting", "broker": f"{cfg['mqtt_host']}:{cfg['mqtt_port']}"}})
        # mqtt_bridge will report back via shared file → triggers STATUS.publish

class StatusChar(Characteristic):
    flags = ["read", "notify"]
    def ReadValue(self, options):
        return list(STATUS.snapshot_bytes())
    # notify dispatched by STATUS bus
```

### 6.4 优雅停机

- optic-ble.service stop 时：unregister advertisement + GATT app，正常 shutdown
- mqtt_bridge service stop 时：MQTT disconnect，LWT 触发 broker 自动 publish offline
- 整机断电：LWT 同样触发（broker keepalive timeout，约 90s）

## 7. Persistence

| 数据 | 位置 | 写时机 |
|---|---|---|
| Wi-Fi 凭据 | `/etc/NetworkManager/system-connections/optic-wifi.nmconnection` (root:root 600) | nmcli connect 自动 |
| MQTT 配置 | `/etc/optic-mqtt.conf` (root:root 644) | wifi_config 处理时 |
| BLE 状态 | 内存，不持久化 | runtime only |

重启后：NetworkManager 自动重连 Wi-Fi，mqtt_bridge 启动读 conf 自动连 broker。无需重新 BLE 配网。

## 8. Error Cases

| 场景 | 现象 | 状态字段 |
|---|---|---|
| PSK 错 | nmcli 退码非 0，包含 "Secrets" | `wifi.error.code = "auth_failed"` |
| SSID 找不到 | nmcli "No network with SSID" | `wifi.error.code = "ssid_not_found"` |
| nmcli timeout | 30s 没 ACTIVE | `wifi.error.code = "timeout"` |
| broker 拒连 | paho-mqtt CONNACK refused | `mqtt.error.code = "refused"` |
| broker host 解析失败 | gethostbyname fail | `mqtt.error.code = "dns_fail"` |
| broker reachable 但 auth 失败 | CONNACK code 5 | `mqtt.error.code = "auth_failed"` |

每个 error 包含 `{code, msg}`，msg 给人看，code 给手机端 if-else。

## 9. Security Posture

- **MVP**：BLE 无 pairing，characteristic 无 encryption。任何能扫到 OPTIC HUD 的手机能 write Wi-Fi 配置（含 PSK 明文）
- **风险**：邻居能 sniff BLE 拿到 PSK 一次（仅在配网期间）；之后能配走 A7Z 让它连邻居 Wi-Fi
- **缓解**（手段，非本 spec 实施）：
  - 物理按钮触发 "配网模式" 5 分钟，超时自动关 wifi_config Write 权限
  - 或要求 BLE Secure Connection (LESC) pairing
  - 或加 PIN 验证 characteristic
- **接受**：家庭场景且配网频率低，MVP 风险可控

## 10. Testing

**unit**
- `scan_wifi()` mock subprocess 返回固定输出 → 解析 JSON 正确
- `apply_wifi()` mock nmcli 各种退码 → progress dict 正确
- `WifiConfigChar.WriteValue` 喂坏 JSON → 走 error path

**integration（板上）**
- `optic-ble.service` 跑，手机 nRF Connect 触发 wifi_scan → 看 notify 流
- 手机 wifi_config 写有效凭据 → 看 status notify 完整 progression → 看 A7Z 实际加入 Wi-Fi
- 手机 wifi_config 写错 PSK → 看 status notify 报 auth_failed

**e2e**
- 全套流程：clean A7Z（无 Wi-Fi 配置） → BLE → 配 → 上线 → mqtt 连上 qsm368 → rotator 收到 snapshot 显示家居 state

## 11. Open Questions

- nmcli "connect timeout" 默认 90s，能否缩到 30s？（需测）
- Wi-Fi scan rescan 是否会临时断开当前 Wi-Fi 连接？（影响 SSH 调试）
- BLE Long Write 在某些 Android OEM 上是否可靠（华为/小米私有 ROM）？

## 12. Future Work

- BLE Pairing + Bonding，配网 char 改 `encrypt-write`
- 按钮触发 5 min 配网窗口（GPIO + LED 指示）
- 多 Wi-Fi profile（家 / 办公 / 户外）
- QR 配网（手机生成 QR，A7Z 摄像头扫，replace BLE 输入）
