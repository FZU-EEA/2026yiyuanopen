# OPTIC BLE 配网 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A7Z 上扩展现有 OPTIC HUD BLE GATT service，加 3 个 characteristic (`wifi_scan` / `wifi_config` / `status`)，让手机通过 BLE 写入 Wi-Fi + MQTT 配置并实时看进度。

**Architecture:** 复用既有 `tools/optic_ble.py` 的 D-Bus GATT app，新增 3 个 Characteristic 子类；后端 Wi-Fi 操作走 `nmcli`，MQTT 配置写 `/etc/optic-mqtt.conf` 触发 `systemctl restart optic-mqtt`；状态通过新的 `STATUS bus` 单例驱动 Notify。

**Tech Stack:** python3-dbus + python3-gi (GLib) · nmcli (NetworkManager) · subprocess + threading · 既有 BlueZ 5.55 + AIC8800

**Spec:** [2026-05-26-optic-ble-provisioning-design.md](../specs/2026-05-26-optic-ble-provisioning-design.md)

**Depends on plan:** [2026-05-26-optic-mqtt-sync-protocol.md](./2026-05-26-optic-mqtt-sync-protocol.md) 至少做完 Phase 3（mqtt_bridge.py + optic-mqtt.service 存在）

---

## File Structure

**新增（A7Z）**
- `tools/net_provision.py` — Wi-Fi scan / apply nmcli 操作封装，无 BLE 依赖
- `tools/status_bus.py` — 全局 status 单例 + Notify dispatcher

**修改（A7Z）**
- `tools/optic_ble.py` — 加 `WifiScanChar` / `WifiConfigChar` / `StatusChar` 3 个 Characteristic 子类，注册到既有 Service
- `remote.html` — 加 "配网" 区（连后看状态 + 触发扫描 + 输 PSK + 看 progress）

**新增测试**
- `tools/tests/test_net_provision.py` — mock subprocess 测 nmcli wrapping

---

## Assumptions to Verify (Task 0)

- A7Z 上 NetworkManager 跑着（`systemctl is-active NetworkManager` = active）— 若不是，需切到 wpa_supplicant 改用 wpa_cli
- 当前 wlan0 已配 Wi-Fi (radxa 命名)，重新配网会断 SSH —— 因此联调要么从 console 直连，要么 BLE 测完立刻 nmcli connect 回原 Wi-Fi
- A7Z `python3 -c "import dbus"` works (已知 Task 0 of plan ① 已验)
- Web Bluetooth Long Write 在你目标手机上支持 (Chrome Android 已知支持)

---

## Phase 1 · net_provision.py（无 BLE 依赖，可独立测）

### Task 1.1 · 验 NetworkManager + nmcli 可用

**Files:** （只是探测）

- [ ] **Step 1: 探**

Run on A7Z:
```bash
systemctl is-active NetworkManager
nmcli -v
nmcli dev status | head -5
nmcli -t -f SSID,SIGNAL,SECURITY dev wifi list --rescan yes | head -5
```

Expected: active, 看到 SSID 列表。若 NM 没跑，需 `sudo systemctl enable --now NetworkManager` 并把现有 wpa_supplicant 配迁过（不在本 plan 范围，提醒 user）。

### Task 1.2 · 写 scan_wifi() + test

**Files:**
- Create: `optic-home-hud/tools/net_provision.py`
- Create: `optic-home-hud/tools/tests/test_net_provision.py`

- [ ] **Step 1: 写 failing test**

Create `optic-home-hud/tools/tests/test_net_provision.py`:
```python
import subprocess
from unittest.mock import patch, MagicMock
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import net_provision

def test_scan_wifi_parses_nmcli():
    mock_out = "HomeWifi:75:WPA2:*\nNeighbor:42:WPA2:\nOpenAP:60::\n:30:WPA2:\n"  # last 行空 SSID 应被过滤
    with patch("subprocess.check_output", return_value=mock_out):
        results = list(net_provision.scan_wifi())
    assert len(results) == 3
    assert results[0] == {"ssid": "HomeWifi", "rssi": -25, "sec": "WPA2", "current": True}
    assert results[1] == {"ssid": "Neighbor", "rssi": -58, "sec": "WPA2", "current": False}
    assert results[2] == {"ssid": "OpenAP", "rssi": -40, "sec": "open", "current": False}

def test_scan_wifi_handles_subprocess_error():
    with patch("subprocess.check_output", side_effect=subprocess.CalledProcessError(1, "nmcli")):
        results = list(net_provision.scan_wifi())
    assert results == []
```

- [ ] **Step 2: 跑 test 验失败**

```bash
cd /e/2026socgit/a7z_ar/_archive/optic-home-hud
python3 -m pytest tools/tests/test_net_provision.py -v
```

Expected: FAIL "No module named net_provision"

- [ ] **Step 3: 实现 scan_wifi**

Create `optic-home-hud/tools/net_provision.py`:
```python
"""Wi-Fi scan / connect / status helpers, wrapping nmcli.

All functions are sync (blocking subprocess). Callers should run on
a worker thread when called from D-Bus / GLib main loop context.
"""
from __future__ import annotations
import subprocess
import json
import pathlib
from typing import Iterator

NMCLI = "nmcli"
MQTT_CONF = "/etc/optic-mqtt.conf"

def scan_wifi() -> Iterator[dict]:
    """Yield {ssid, rssi, sec, current} per visible AP. Filters empty SSIDs."""
    try:
        out = subprocess.check_output(
            [NMCLI, "-t", "-f", "SSID,SIGNAL,SECURITY,IN-USE",
             "dev", "wifi", "list", "--rescan", "yes"],
            text=True, stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return
    for line in out.splitlines():
        parts = line.split(":", 3)
        if len(parts) < 4:
            continue
        ssid, sig, sec, inuse = parts
        if not ssid:
            continue
        try: rssi = int(sig) - 100   # nmcli 0-100 → dBm 近似
        except ValueError: rssi = -100
        yield {
            "ssid": ssid,
            "rssi": rssi,
            "sec": sec or "open",
            "current": inuse == "*",
        }
```

- [ ] **Step 4: 跑 test 验通**

```bash
python3 -m pytest tools/tests/test_net_provision.py -v
```

Expected: 2 PASS

- [ ] **Step 5: Commit**

```bash
git add optic-home-hud/tools/net_provision.py optic-home-hud/tools/tests/test_net_provision.py
git commit -m "optic-home-hud: net_provision.scan_wifi() with nmcli wrapper + tests"
```

### Task 1.3 · 写 apply_wifi() + test

**Files:**
- Modify: `optic-home-hud/tools/net_provision.py`
- Modify: `optic-home-hud/tools/tests/test_net_provision.py`

- [ ] **Step 1: 写 failing test**

Append to `tools/tests/test_net_provision.py`:
```python
def test_apply_wifi_success():
    nmcli_responses = [
        # nmcli dev wifi connect ... → 0
        MagicMock(returncode=0, stdout="", stderr=""),
        # nmcli -g IP4.ADDRESS dev show wlan0 → "192.168.3.203/24"
    ]
    with patch("subprocess.run", side_effect=nmcli_responses) as m_run, \
         patch("subprocess.check_output", return_value="192.168.3.203/24\n"):
        progress = list(net_provision.apply_wifi("HomeWifi", "secret"))
    assert progress[0] == {"state": "connecting", "ssid": "HomeWifi"}
    assert progress[-1]["state"] == "connected"
    assert progress[-1]["ip"] == "192.168.3.203"

def test_apply_wifi_auth_failed():
    err = subprocess.CalledProcessError(4, "nmcli", stderr="Error: Secrets were required")
    err.stderr = "Error: Secrets were required, but not provided"
    with patch("subprocess.run", side_effect=err):
        progress = list(net_provision.apply_wifi("HomeWifi", "wrong"))
    assert progress[-1]["state"] == "failed"
    assert progress[-1]["error"]["code"] == "auth_failed"
```

- [ ] **Step 2: 跑 test 验失败**

```bash
python3 -m pytest tools/tests/test_net_provision.py::test_apply_wifi_success -v
```

Expected: FAIL "apply_wifi not found"

- [ ] **Step 3: 实现 apply_wifi**

Append to `net_provision.py`:
```python
def apply_wifi(ssid: str, psk: str, timeout_s: int = 30) -> Iterator[dict]:
    """Yield progress dicts: connecting -> connected | failed."""
    yield {"state": "connecting", "ssid": ssid}
    try:
        subprocess.run(
            [NMCLI, "dev", "wifi", "connect", ssid, "password", psk, "ifname", "wlan0"],
            check=True, capture_output=True, text=True, timeout=timeout_s,
        )
    except subprocess.CalledProcessError as e:
        msg = (e.stderr or "").strip()
        code = "auth_failed" if "Secrets" in msg else "nmcli_error"
        yield {"state": "failed", "error": {"code": code, "msg": msg or str(e)}}
        return
    except subprocess.TimeoutExpired:
        yield {"state": "failed", "error": {"code": "timeout", "msg": f"{timeout_s}s no link"}}
        return
    # success: read IP
    try:
        ip_out = subprocess.check_output(
            [NMCLI, "-g", "IP4.ADDRESS", "dev", "show", "wlan0"], text=True,
        ).strip()
        ip = ip_out.split("/")[0] if ip_out else ""
    except subprocess.CalledProcessError:
        ip = ""
    yield {"state": "connected", "ssid": ssid, "ip": ip}
```

- [ ] **Step 4: 跑 test 验通**

```bash
python3 -m pytest tools/tests/test_net_provision.py -v
```

Expected: 4 PASS

- [ ] **Step 5: Commit**

```bash
git add optic-home-hud/tools/net_provision.py optic-home-hud/tools/tests/test_net_provision.py
git commit -m "optic-home-hud: net_provision.apply_wifi() with progress + error mapping"
```

### Task 1.4 · 写 write_mqtt_conf() + test

**Files:**
- Modify: `optic-home-hud/tools/net_provision.py`
- Modify: `optic-home-hud/tools/tests/test_net_provision.py`

- [ ] **Step 1: 写 failing test**

Append to test file:
```python
import json, tempfile
def test_write_mqtt_conf_writes_json(tmp_path):
    target = tmp_path / "conf.json"
    with patch.object(net_provision, "MQTT_CONF", str(target)), \
         patch("subprocess.run", return_value=MagicMock(returncode=0)):
        net_provision.write_mqtt_conf("192.168.3.200", 1883)
    data = json.loads(target.read_text())
    assert data["broker"] == "192.168.3.200:1883"
    assert data["client_id"] == "a7z-optic"

def test_write_mqtt_conf_with_auth(tmp_path):
    target = tmp_path / "conf.json"
    with patch.object(net_provision, "MQTT_CONF", str(target)), \
         patch("subprocess.run", return_value=MagicMock(returncode=0)):
        net_provision.write_mqtt_conf("h", 1883, user="u", password="p")
    data = json.loads(target.read_text())
    assert data["username"] == "u"
    assert data["password"] == "p"
```

- [ ] **Step 2: 跑 test 验失败 + 实现**

In `net_provision.py`:
```python
def write_mqtt_conf(broker: str, port: int, user: str | None = None, password: str | None = None) -> None:
    cfg = {"broker": f"{broker}:{port}", "client_id": "a7z-optic"}
    if user:
        cfg["username"] = user
    if password:
        cfg["password"] = password
    pathlib.Path(MQTT_CONF).write_text(json.dumps(cfg, indent=2))
    subprocess.run(["systemctl", "restart", "optic-mqtt"], check=False)
```

- [ ] **Step 3: 跑 test**

```bash
python3 -m pytest tools/tests/test_net_provision.py -v
```

Expected: 6 PASS

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/tools/net_provision.py optic-home-hud/tools/tests/test_net_provision.py
git commit -m "optic-home-hud: net_provision.write_mqtt_conf() + restart optic-mqtt"
```

### Task 1.5 · 在板子上手测 scan + apply（不通过 BLE）

**Files:** （手测）

- [ ] **Step 1: 拷脚本到板子**

```bash
scp /e/2026socgit/a7z_ar/_archive/optic-home-hud/tools/net_provision.py radxa@192.168.3.203:/tmp/
```

- [ ] **Step 2: 跑 scan**

```bash
ssh radxa@192.168.3.203 "sudo python3 -c '
import sys; sys.path.insert(0,\"/tmp\")
import net_provision
for x in net_provision.scan_wifi(): print(x)' | head -5"
```

Expected: 几条 ssid/rssi/sec/current dict

- [ ] **Step 3: （可选）不 apply 真实 Wi-Fi，避免断网；只验函数本身没语法问题**

```bash
ssh radxa@192.168.3.203 "sudo python3 -c '
import sys; sys.path.insert(0,\"/tmp\")
import net_provision
print(net_provision.MQTT_CONF)'"
```

Expected: `/etc/optic-mqtt.conf`

---

## Phase 2 · status_bus.py

### Task 2.1 · 写 StatusBus 单例

**Files:**
- Create: `optic-home-hud/tools/status_bus.py`
- Create: `optic-home-hud/tools/tests/test_status_bus.py`

- [ ] **Step 1: 写 failing test**

Create `tools/tests/test_status_bus.py`:
```python
import sys, pathlib, time
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
from status_bus import StatusBus

def test_status_bus_merge_and_subscribe():
    b = StatusBus()
    received = []
    b.subscribe(lambda d: received.append(dict(d)))
    b.update({"wifi": {"state": "connecting"}})
    b.update({"wifi": {"state": "connected", "ssid": "X"}})
    b.update({"mqtt": {"state": "connecting"}})
    assert received[0] == {"wifi": {"state": "connecting"}}
    assert received[1] == {"wifi": {"state": "connected", "ssid": "X"}}
    assert received[2] == {"wifi": {"state": "connected", "ssid": "X"}, "mqtt": {"state": "connecting"}}

def test_status_bus_snapshot():
    b = StatusBus()
    b.update({"wifi": {"state": "connected"}})
    snap = b.snapshot()
    assert snap == {"wifi": {"state": "connected"}}
    snap["wifi"]["state"] = "modified"   # 外部改不应影响内部
    assert b.snapshot()["wifi"]["state"] == "connected"
```

- [ ] **Step 2: 实现**

Create `tools/status_bus.py`:
```python
"""Global status singleton for OPTIC BLE provisioning.

Holds the canonical {wifi, mqtt, host, fw, ...} dict, merging
partial updates from various sources (net_provision, mqtt_bridge,
hostname watcher). Subscribers receive deepcopy on each update.

Thread-safe; intended to be called from worker threads as well as
the GLib main loop.
"""
from __future__ import annotations
import copy, threading
from typing import Callable

class StatusBus:
    def __init__(self):
        self._lock = threading.Lock()
        self._state: dict = {}
        self._subs: list[Callable[[dict], None]] = []

    def update(self, partial: dict) -> None:
        with self._lock:
            for k, v in partial.items():
                if isinstance(v, dict) and isinstance(self._state.get(k), dict):
                    self._state[k] = {**self._state[k], **v}
                else:
                    self._state[k] = v
            snap = copy.deepcopy(self._state)
        for cb in list(self._subs):
            try: cb(snap)
            except Exception: pass

    def subscribe(self, cb: Callable[[dict], None]) -> None:
        with self._lock:
            self._subs.append(cb)

    def snapshot(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._state)

# Module-level singleton instance for ease of import
STATUS = StatusBus()
```

- [ ] **Step 3: 跑 test**

```bash
cd /e/2026socgit/a7z_ar/_archive/optic-home-hud
python3 -m pytest tools/tests/test_status_bus.py -v
```

Expected: 2 PASS

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/tools/status_bus.py optic-home-hud/tools/tests/test_status_bus.py
git commit -m "optic-home-hud: StatusBus singleton for provision/runtime status"
```

---

## Phase 3 · optic_ble.py 加 3 个 Characteristic

### Task 3.1 · WifiScanChar 实现

**Files:**
- Modify: `optic-home-hud/tools/optic_ble.py`

- [ ] **Step 1: import 新模块**

In `optic_ble.py` 顶部 imports：
```python
import net_provision
from status_bus import STATUS
import threading, json
```

- [ ] **Step 2: 新增 UUID 常量**

In `optic_ble.py` 头部常量区：
```python
WIFI_SCAN_UUID   = "12345678-1234-5678-1234-56789abcdef2"
WIFI_CONFIG_UUID = "12345678-1234-5678-1234-56789abcdef3"
STATUS_UUID      = "12345678-1234-5678-1234-56789abcdef4"
```

- [ ] **Step 3: 加 WifiScanChar 类**

After existing `CmdCharacteristic` class:
```python
class WifiScanChar(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = WIFI_SCAN_UUID
        self.flags = ["write", "notify"]
        self.service = service
        self.bus = bus
        self.notifying = False
        dbus.service.Object.__init__(self, bus, self.path)

    def get_path(self): return dbus.ObjectPath(self.path)
    def get_properties(self):
        return {GATT_CHR_IFACE: {
            "Service": self.service.get_path(),
            "UUID": self.uuid,
            "Flags": dbus.Array(self.flags, signature="s"),
        }}

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_CHR_IFACE: raise Exception("unknown iface")
        return self.get_properties()[GATT_CHR_IFACE]

    @dbus.service.method(GATT_CHR_IFACE, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        # 任何 write 触发 scan
        threading.Thread(target=self._do_scan, daemon=True).start()

    @dbus.service.method(GATT_CHR_IFACE, in_signature="a{sv}")
    def StartNotify(self, options): self.notifying = True
    @dbus.service.method(GATT_CHR_IFACE)
    def StopNotify(self): self.notifying = False

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated): pass

    def _notify(self, payload_bytes: bytes):
        if not self.notifying: return
        self.PropertiesChanged(GATT_CHR_IFACE,
            {"Value": dbus.Array([dbus.Byte(b) for b in payload_bytes], signature="y")},
            [])

    def _do_scan(self):
        count = 0
        for entry in net_provision.scan_wifi():
            self._notify(json.dumps(entry).encode())
            count += 1
        self._notify(json.dumps({"done": True, "count": count}).encode())
```

- [ ] **Step 4: 在 Service 注册**

In `main()` of optic_ble.py，找到 `svc.add_chr(chr_)` 那行，append:
```python
wifi_scan = WifiScanChar(bus, 1, svc); svc.add_chr(wifi_scan)
```

- [ ] **Step 5: 推到板子 + 验**

```bash
D:/anaconda3/python.exe E:/2026socgit/a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py 2>&1 | tail -3
```

Run on phone (nRF Connect):
- Scan → connect OPTIC HUD
- 找到 service 12345678-...def0
- 找到新 characteristic 12345678-...def2
- Enable notifications
- Write 0x01
- 收到 N 条 SSID notify + 1 条 {"done":true,"count":N}

- [ ] **Step 6: Commit**

```bash
git add optic-home-hud/tools/optic_ble.py
git commit -m "optic-home-hud: BLE wifi_scan characteristic + Notify SSID list"
```

### Task 3.2 · WifiConfigChar 实现

**Files:**
- Modify: `optic-home-hud/tools/optic_ble.py`

- [ ] **Step 1: 加类**

After WifiScanChar:
```python
class WifiConfigChar(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = WIFI_CONFIG_UUID
        self.flags = ["write"]
        self.service = service
        dbus.service.Object.__init__(self, bus, self.path)

    def get_path(self): return dbus.ObjectPath(self.path)
    def get_properties(self):
        return {GATT_CHR_IFACE: {
            "Service": self.service.get_path(),
            "UUID": self.uuid,
            "Flags": dbus.Array(self.flags, signature="s"),
        }}

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_CHR_IFACE: raise Exception("unknown iface")
        return self.get_properties()[GATT_CHR_IFACE]

    @dbus.service.method(GATT_CHR_IFACE, in_signature="aya{sv}")
    def WriteValue(self, value, options):
        raw = bytes(int(b) for b in value)
        try:
            cfg = json.loads(raw.decode("utf-8"))
        except Exception as e:
            STATUS.update({"wifi": {"state": "failed", "error": {"code": "bad_json", "msg": str(e)}}})
            return
        if not cfg.get("ssid"):
            STATUS.update({"wifi": {"state": "failed", "error": {"code": "empty_ssid", "msg": "ssid is empty"}}})
            return
        threading.Thread(target=self._apply, args=(cfg,), daemon=True).start()

    def _apply(self, cfg):
        for progress in net_provision.apply_wifi(cfg["ssid"], cfg.get("psk", "")):
            STATUS.update({"wifi": progress})
            if progress.get("state") == "failed":
                return
        # write mqtt conf + restart optic-mqtt
        STATUS.update({"mqtt": {"state": "connecting",
            "broker": f"{cfg.get('mqtt_host','')}:{cfg.get('mqtt_port',1883)}"}})
        try:
            net_provision.write_mqtt_conf(
                cfg.get("mqtt_host", ""), int(cfg.get("mqtt_port", 1883)),
                cfg.get("mqtt_user"), cfg.get("mqtt_pass"),
            )
        except Exception as e:
            STATUS.update({"mqtt": {"state": "failed", "error": {"code": "conf_write", "msg": str(e)}}})
            return
        # mqtt_bridge 的实际 connect 状态会通过 STATUS 单独 update（Task 4.1）
```

- [ ] **Step 2: 注册**

After wifi_scan add 之后：
```python
wifi_cfg = WifiConfigChar(bus, 2, svc); svc.add_chr(wifi_cfg)
```

- [ ] **Step 3: 推 + nRF Connect 测**

Deploy then phone nRF Connect:
- Write to char def3: `{"ssid":"HomeWifi","psk":"...","mqtt_host":"192.168.3.200","mqtt_port":1883}` (as bytes)

注意：这一步会让 A7Z 真的 nmcli connect，可能切到别的 Wi-Fi 导致 SSH 断！测前确保 console 备用或 写回原 SSID 计划。

如果想保护 SSH，先用一个**和当前 Wi-Fi 一样**的 SSID/PSK 来测，确保 nmcli connect 是 no-op。

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/tools/optic_ble.py
git commit -m "optic-home-hud: BLE wifi_config characteristic + nmcli apply + STATUS updates"
```

### Task 3.3 · StatusChar 实现

**Files:**
- Modify: `optic-home-hud/tools/optic_ble.py`

- [ ] **Step 1: 加类**

```python
class StatusChar(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = STATUS_UUID
        self.flags = ["read", "notify"]
        self.service = service
        self.notifying = False
        dbus.service.Object.__init__(self, bus, self.path)
        # 订阅 STATUS 变化
        STATUS.subscribe(self._on_status_change)

    def get_path(self): return dbus.ObjectPath(self.path)
    def get_properties(self):
        return {GATT_CHR_IFACE: {
            "Service": self.service.get_path(),
            "UUID": self.uuid,
            "Flags": dbus.Array(self.flags, signature="s"),
        }}

    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_CHR_IFACE: raise Exception("unknown iface")
        return self.get_properties()[GATT_CHR_IFACE]

    @dbus.service.method(GATT_CHR_IFACE, in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, options):
        payload = json.dumps(STATUS.snapshot()).encode("utf-8")
        return [dbus.Byte(b) for b in payload[:512]]   # 截 512

    @dbus.service.method(GATT_CHR_IFACE, in_signature="a{sv}")
    def StartNotify(self, options):
        self.notifying = True
        # 主动发一次当前 snapshot
        self._push(STATUS.snapshot())
    @dbus.service.method(GATT_CHR_IFACE)
    def StopNotify(self): self.notifying = False

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated): pass

    def _on_status_change(self, snap):
        if self.notifying:
            # GLib 主线程安全：dbus emit 必须在 mainloop 内，但 dbus-python 一般可在 worker 中调
            self._push(snap)

    def _push(self, snap):
        payload = json.dumps(snap).encode("utf-8")[:512]
        self.PropertiesChanged(GATT_CHR_IFACE,
            {"Value": dbus.Array([dbus.Byte(b) for b in payload], signature="y")},
            [])
```

- [ ] **Step 2: 注册**

```python
status_ch = StatusChar(bus, 3, svc); svc.add_chr(status_ch)
```

- [ ] **Step 3: 推 + nRF Connect 测**

Deploy. Phone:
- Enable notifications on char def4
- Trigger Write to def2 (scan) — 期间应见 def4 status notify 更新（如果有 wifi/mqtt 状态变化）
- 或先 Write 一个真实 wifi_config，看 def4 上是否出 connecting → connected 进展

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/tools/optic_ble.py
git commit -m "optic-home-hud: BLE status characteristic (Read+Notify) wired to StatusBus"
```

---

## Phase 4 · mqtt_bridge 反馈到 STATUS

### Task 4.1 · mqtt_bridge.py 把 MQTT 连接状态写回 STATUS

**Files:**
- Modify: `optic-home-hud/tools/mqtt_bridge.py`

- [ ] **Step 1: import + 写入**

In `mqtt_bridge.py` 顶部 imports add:
```python
from status_bus import STATUS
```

In `on_connect`:
```python
def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        STATUS.update({"mqtt": {"state": "connected", "broker": userdata.get("broker", "")}})
        ...
    else:
        STATUS.update({"mqtt": {"state": "failed", "error": {"code": "refused", "msg": f"rc={rc}"}}})
        ...
```

In `on_disconnect`:
```python
def on_disconnect(client, userdata, rc, properties=None):
    STATUS.update({"mqtt": {"state": "disconnected", "error": {"code": "lost", "msg": f"rc={rc}"}}})
    ...
```

In `main()` when constructing client, set userdata:
```python
c = mqtt.Client(..., userdata={"broker": broker})
```

- [ ] **Step 2: Cross-process 注意**

`mqtt_bridge.py` 和 `optic_ble.py` 是两个进程。`STATUS` 是每进程的单例 — `mqtt_bridge` 的 STATUS update 不会自动到 `optic_ble` 的 STATUS。

**MVP 解决方案**：通过 unix socket 桥。但太复杂。

**MVP 退化方案**：mqtt_bridge 的 STATUS 写到 `/run/optic-mqtt-status.json` (atomic write)，optic_ble.py 每 2s 读一次，diff 检测变化后 STATUS.update。

写 `/run/optic-mqtt-status.json`：
```python
import os, tempfile
def write_status_file(state: dict):
    tmp = "/run/optic-mqtt-status.json.tmp"
    pathlib.Path(tmp).write_text(json.dumps(state))
    os.rename(tmp, "/run/optic-mqtt-status.json")

def on_connect(client, userdata, flags, rc, properties=None):
    ... # existing
    write_status_file({"mqtt": {"state": "connected" if rc == 0 else "failed", "broker": userdata.get("broker","")}})
```

In `optic_ble.py` startup add background watcher：
```python
def watch_mqtt_status_file():
    last = None
    while True:
        try:
            data = pathlib.Path("/run/optic-mqtt-status.json").read_text()
            if data != last:
                STATUS.update(json.loads(data))
                last = data
        except FileNotFoundError: pass
        time.sleep(2)

threading.Thread(target=watch_mqtt_status_file, daemon=True).start()
```

- [ ] **Step 3: Deploy + 验**

```bash
D:/anaconda3/python.exe E:/2026socgit/a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py 2>&1 | tail -5
```

phone nRF Connect 上看 def4 status notify — 在 mqtt bridge connect 后是否能看到 `{"mqtt":{"state":"connected"}}`

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/tools/mqtt_bridge.py optic-home-hud/tools/optic_ble.py
git commit -m "optic-home-hud: mqtt_bridge writes status to /run for optic_ble watcher"
```

---

## Phase 5 · remote.html 加配网 UI

### Task 5.1 · remote.html 加新 "配网" 区

**Files:**
- Modify: `optic-home-hud/remote.html`

- [ ] **Step 1: 加 UI**

In `remote.html` body 顶部加：
```html
<details id="prov-panel" style="margin: 8px 0; border: 1px solid var(--line); padding: 10px;">
  <summary style="cursor: pointer; font-size: 14px; letter-spacing: 0.2em;">配网</summary>
  <div style="margin-top: 12px; display: flex; flex-direction: column; gap: 10px;">
    <button id="btn-scan" class="connect">扫描 Wi-Fi</button>
    <select id="ssid-list" style="background:#000;color:#fff;border:1px solid var(--line);padding:10px;font-family:inherit;">
      <option>未扫描</option>
    </select>
    <input id="psk" type="password" placeholder="Wi-Fi 密码"
           style="background:#000;color:#fff;border:1px solid var(--line);padding:10px;font-family:inherit;font-size:14px;" />
    <input id="mqtt-host" placeholder="MQTT broker host" value="192.168.3.200"
           style="background:#000;color:#fff;border:1px solid var(--line);padding:10px;font-family:inherit;font-size:14px;" />
    <button id="btn-apply" class="connect" style="background: rgba(125,245,180,0.1); border-color: var(--ok); color: var(--ok);">应用配网</button>
    <pre id="prov-status" style="background:rgba(0,0,0,0.5);padding:8px;font-size:11px;color:var(--fg-dim);min-height:60px;white-space:pre-wrap"></pre>
  </div>
</details>
```

- [ ] **Step 2: 加 JS handler**

In `<script>` 已有 connect/send 之后 add：
```js
const SCAN_CHR = '12345678-1234-5678-1234-56789abcdef2';
const CFG_CHR  = '12345678-1234-5678-1234-56789abcdef3';
const STAT_CHR = '12345678-1234-5678-1234-56789abcdef4';

async function bleProvisionScan() {
  if (!chr) { log('未连接','err'); return; }
  const svc = chr.service;
  const scanCh = await svc.getCharacteristic(SCAN_CHR);
  await scanCh.startNotifications();
  scanCh.addEventListener('characteristicvaluechanged', e => {
    try {
      const txt = new TextDecoder().decode(e.target.value);
      const j = JSON.parse(txt);
      if (j.done) { log('扫描完成 ' + j.count, 'ok'); return; }
      const sel = document.getElementById('ssid-list');
      if (sel.querySelector('option').textContent === '未扫描') sel.innerHTML = '';
      const opt = document.createElement('option');
      opt.value = j.ssid;
      opt.textContent = `${j.ssid}  (${j.rssi}dBm ${j.sec})${j.current ? ' ★' : ''}`;
      sel.appendChild(opt);
    } catch (err) { console.error(err); }
  });
  await scanCh.writeValueWithoutResponse(new Uint8Array([0x01]));
  log('扫描中...');
}

async function bleProvisionApply() {
  if (!chr) { log('未连接','err'); return; }
  const svc = chr.service;
  const cfgCh = await svc.getCharacteristic(CFG_CHR);
  const statCh = await svc.getCharacteristic(STAT_CHR);
  await statCh.startNotifications();
  const out = document.getElementById('prov-status');
  out.textContent = '';
  statCh.addEventListener('characteristicvaluechanged', e => {
    const txt = new TextDecoder().decode(e.target.value);
    out.textContent = (out.textContent + '\n' + txt).slice(-2000);
  });
  const payload = {
    ssid: document.getElementById('ssid-list').value,
    psk: document.getElementById('psk').value,
    mqtt_host: document.getElementById('mqtt-host').value,
    mqtt_port: 1883,
  };
  await cfgCh.writeValue(new TextEncoder().encode(JSON.stringify(payload)));
  log('已发送配置，看 status...', 'ok');
}

document.getElementById('btn-scan').addEventListener('click', bleProvisionScan);
document.getElementById('btn-apply').addEventListener('click', bleProvisionApply);
```

- [ ] **Step 3: Deploy + 验**

```bash
D:/anaconda3/python.exe E:/2026socgit/a7z_ar/_archive/optic-home-hud/tools/deploy_a7z.py 2>&1 | tail -3
```

手机访问 `https://192.168.3.203:8443/remote.html`，连 OPTIC HUD，展开"配网"，点扫描 → 看 select 填充。点应用 → 看 status pre 流出 progress JSON。

- [ ] **Step 4: Commit**

```bash
git add optic-home-hud/remote.html
git commit -m "optic-home-hud: remote.html adds BLE provisioning UI (scan/config/status)"
```

---

## Self-Review

Spec coverage:
- §3 GATT Service Extension (3 chars) → Task 3.1 + 3.2 + 3.3 ✓
- §4.1 wifi_scan → Task 3.1 ✓
- §4.2 wifi_config → Task 3.2 ✓
- §4.3 status → Task 3.3 + 4.1（mqtt 状态反馈） ✓
- §5 State Machine → 通过 STATUS bus 的 wifi.state 字段隐式实现，无显式 enum class（设计中是描述性的，实现接受）
- §6 net_provision.py + status_bus.py → Phase 1 + Phase 2 ✓
- §7 Persistence (`/etc/NetworkManager/...`, `/etc/optic-mqtt.conf`) → Task 1.4 + nmcli connect 内置 ✓
- §8 Error cases → 各 task error path 覆盖
- §9 Security (BLE 无 pairing) → 不做，对应 spec MVP ✓
- §10 Testing → Phase 1/2 unit tests + Phase 3/5 instrumented 手测 ✓
- §11/12 Open/Future → 不在 plan

No placeholders。Type consistency: STATUS / STATUS bus / scan_wifi / apply_wifi / write_mqtt_conf 命名贯穿一致。

---

## 预计耗时

- Phase 1: ~1.5 hour（3 函数 + 6 unit test）
- Phase 2: ~30 min
- Phase 3: ~2.5 hour（3 GATT char + dbus boilerplate + 真机调）
- Phase 4: ~1 hour（cross-process 状态桥）
- Phase 5: ~1 hour（remote.html UI）

总 ~6.5 hour。
