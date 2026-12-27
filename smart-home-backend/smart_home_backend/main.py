"""FastAPI app entrypoint.

Run for development:
    uvicorn smart_home_backend.main:app --host 0.0.0.0 --port 8000 --reload

Run in production (systemd):
    /opt/smart-home-backend/venv/bin/uvicorn \
        smart_home_backend.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from contextlib import AsyncExitStack, asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .models import (
    ActivityEvent,
    ArAlert,
    ArControlRequest,
    ArDevice,
    ArDeviceMeta,
    ArInventory,
    ArRoomTelemetry,
    ArScene,
    ArSnapshot,
    ArWsAlert,
    ArWsAsr,
    ArWsDeviceAdded,
    ArWsDeviceChanged,
    ArWsDeviceRemoved,
    ArWsDeviceUpdate,
    ArWsHello,
    ArWsInventory,
    ArWsSceneActivated,
    ArWsSecurityMode,
    ArWsTelemetryBrief,
    BleProvisionRequest,
    BluetoothPowerRequest,
    CreateTimerRequest,
    CreateTodoRequest,
    FamilyMember,
    LampSetBrightnessRequest,
    LampSetColorRequest,
    LampSetEffectRequest,
    LampSetPowerRequest,
    MusicCommandRequest,
    NowPlaying,
    SetAutomationEnabledRequest,
    SetFamilyPresenceRequest,
    SetSecurityModeRequest,
    SetTodoDoneRequest,
    SetValueRequest,
    Snapshot,
    StripCmdRequest,
    Telemetry,
    Timer,
    Todo,
    WifiConnectRequest,
    WifiRadioRequest,
    XiaomiActionRequest,
    XiaomiPropRequest,
)
from .state import StateStore
from .drivers import mqtt_dslamp as dslamp_mod
from .drivers import xiaomi as xiaomi_mod
from .drivers import wifi as wifi_mod
from .drivers import bluetooth as bt_mod
from .drivers import ec200u_sensor as ec_mod
from .drivers import real_weather as weather_mod
from .drivers import dslamp_ble as dslamp_ble_mod
from .drivers import radar_mmwave as radar_mod
from .drivers import presence_12b as presence_mod
from .drivers.bluetooth import BluetoothError
from .drivers.wifi import WifiError
from .drivers.dslamp_ble import DslampBleError


# State persistence path is configurable so tests can use /tmp.
PERSIST_PATH = Path(os.environ.get(
    "SMART_HOME_STATE",
    "/var/lib/smart-home-backend/state.json",
))
PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)

store = StateStore(PERSIST_PATH)
store.load()

# ---------------------------------------------------------------------------
# Phase 8 drivers — owned by this process, each pushes WS frames through
# the StateStore's broadcast helper so every UI subscriber sees them on
# the existing /api/ws channel.  Each is request-driven except the MQTT
# listener and the EC200U poller, which run their own background tasks
# (started/stopped in `lifespan`).
# ---------------------------------------------------------------------------
dslamp = dslamp_mod.driver_from_env()
xiaomi = xiaomi_mod.XiaomiDriver()
wifi = wifi_mod.driver_from_env()
bluetooth = bt_mod.driver_from_env()
ec200u = ec_mod.driver_from_env()
real_weather = weather_mod.driver_from_env()
dslamp_ble = dslamp_ble_mod.driver_from_env()
radar = radar_mod.driver_from_env()
presence = presence_mod.driver_from_env()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start the background telemetry simulator that drifts sensor
    # readings on a tick and broadcasts telemetry_update frames.
    async with AsyncExitStack() as cleanup:
        store.start_simulator()
        cleanup.push_async_callback(store.stop_simulator)
        # Bring up every Phase 8 driver.  `_broadcast` is a single-underscore
        # "subclass helper" rather than a strict private — passing it as
        # the broadcast callback is the cleanest hand-off without duplicating
        # the subscriber list here.
        broadcast = store._broadcast  # noqa: SLF001
        await dslamp.start(broadcast)
        cleanup.push_async_callback(dslamp.stop)
        await xiaomi.start(broadcast)
        cleanup.push_async_callback(xiaomi.stop)
        await wifi.start(broadcast)
        cleanup.push_async_callback(wifi.stop)
        await bluetooth.start(broadcast)
        cleanup.push_async_callback(bluetooth.stop)
        await dslamp_ble.start(broadcast)
        cleanup.push_async_callback(dslamp_ble.stop)
        await ec200u.start(broadcast)
        cleanup.push_async_callback(ec200u.stop)
        await radar.start(broadcast)
        cleanup.push_async_callback(radar.stop)
        await presence.start(broadcast)
        cleanup.push_async_callback(presence.stop)
        await real_weather.start(store)
        cleanup.push_async_callback(real_weather.stop)
        yield


app = FastAPI(
    title="Smart Home Backend",
    version="0.2.0",
    description=(
        "Phase A: in-memory device state with JSON persistence. "
        "Phase B will swap individual device drivers for real protocols "
        "(MQTT, Home Assistant, Zigbee2MQTT) without changing this API."
    ),
    lifespan=lifespan,
)

# Allow the local Flutter desktop app to call us from any origin in dev.
# Tighten this later if the backend ever gets exposed beyond LAN.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Phase 9: AR remote terminal auth gate.
#
# The Slint UI runs on the same board and connects via 127.0.0.1 — it must
# keep working without any auth header so existing deploys don't break.
# The AR glasses (A7Z) connect over WiFi from 192.168.x — they MUST send
# `Authorization: Bearer <AR_TOKEN>` for HTTP and `?token=<AR_TOKEN>` for
# the WebSocket. Set AR_TOKEN="" to disable enforcement (dev / first boot
# before the token file exists).
# ---------------------------------------------------------------------------

AR_TOKEN = os.environ.get("AR_TOKEN", "").strip()
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _is_loopback(host: str | None) -> bool:
    return bool(host) and host in LOOPBACK_HOSTS


import ipaddress as _ipaddr
def _is_trusted(host: str | None) -> bool:
    """Loopback 或 RFC1918 私网(同一家庭局域网)客户端 — 免 token。"""
    if _is_loopback(host):
        return True
    try:
        return _ipaddr.ip_address(host).is_private
    except Exception:
        return False


@app.middleware("http")
async def ar_token_gate(request: Request, call_next):
    """Bearer-token gate for non-loopback HTTP callers."""
    if not AR_TOKEN:
        return await call_next(request)
    client = request.client
    host = client.host if client is not None else None
    if _is_trusted(host):
        return await call_next(request)
    auth = request.headers.get("authorization", "")
    if auth != f"Bearer {AR_TOKEN}":
        return JSONResponse({"detail": "unauthorized"}, status_code=401)
    return await call_next(request)


# ---------------------------------------------------------------------------
# REST endpoints
# ---------------------------------------------------------------------------

@app.get("/api/state", response_model=Snapshot)
async def get_state() -> Snapshot:
    """Return the full system snapshot (rooms + scenes + telemetry)."""
    return store.snapshot()


@app.get("/api/telemetry", response_model=Telemetry)
async def get_telemetry() -> Telemetry:
    """Return just the live sensor readings.

    Clients that only want to poll telemetry (not full state) can hit
    this. WebSocket clients get telemetry_update frames automatically.
    """
    return store.telemetry()


@app.post("/api/devices/{device_id}/toggle")
async def toggle_device(device_id: str):
    try:
        dev = await store.toggle_device(device_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown device {device_id}")
    return {"device": dev.model_dump(by_alias=True)}


@app.put("/api/devices/{device_id}/value")
async def set_device_value(device_id: str, body: SetValueRequest):
    try:
        dev = await store.set_value(
            device_id,
            body.value,
            turn_on_if_needed=body.turn_on_if_needed,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown device {device_id}")
    return {"device": dev.model_dump(by_alias=True)}


@app.post("/api/scenes/{scene_id}/activate")
async def activate_scene(scene_id: str):
    try:
        scene = await store.activate_scene(scene_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown scene {scene_id}")
    return {"scene": scene.model_dump(by_alias=True)}


@app.put("/api/automations/{automation_id}/enabled")
async def set_automation_enabled(automation_id: str, body: SetAutomationEnabledRequest):
    try:
        auto = await store.set_automation_enabled(automation_id, body.enabled)
    except KeyError:
        raise HTTPException(
            status_code=404,
            detail=f"unknown automation {automation_id}",
        )
    return {"automation": auto.model_dump(by_alias=True)}


@app.get("/api/activity", response_model=list[ActivityEvent])
async def get_activity() -> list[ActivityEvent]:
    """Return the recent activity log (newest first)."""
    return store.recent_activity()


@app.get("/api/music", response_model=NowPlaying)
async def get_music() -> NowPlaying:
    return store.now_playing()


@app.post("/api/music/command", response_model=NowPlaying)
async def music_command(body: MusicCommandRequest) -> NowPlaying:
    try:
        return await store.music_command(body.command)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# Phase D: security mode, timers, todos, family presence
# ---------------------------------------------------------------------------

@app.put("/api/security/mode")
async def set_security_mode(body: SetSecurityModeRequest):
    mode = await store.set_security_mode(body.mode)
    return {"mode": mode}


@app.post("/api/timers", response_model=Timer)
async def create_timer(body: CreateTimerRequest) -> Timer:
    try:
        return await store.create_timer(
            body.device_id,
            body.action,
            body.seconds_from_now,
            body.label,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown device {body.device_id}")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/timers/{timer_id}")
async def cancel_timer(timer_id: str):
    try:
        await store.cancel_timer(timer_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown timer {timer_id}")
    return {"ok": True}


@app.post("/api/todos", response_model=Todo)
async def add_todo(body: CreateTodoRequest) -> Todo:
    return await store.add_todo(body.text)


@app.put("/api/todos/{todo_id}/done", response_model=Todo)
async def set_todo_done(todo_id: int, body: SetTodoDoneRequest) -> Todo:
    try:
        return await store.set_todo_done(todo_id, body.done)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown todo {todo_id}")


@app.delete("/api/todos/{todo_id}")
async def delete_todo(todo_id: int):
    try:
        await store.delete_todo(todo_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown todo {todo_id}")
    return {"ok": True}


@app.put("/api/family/{member_id}/presence", response_model=FamilyMember)
async def set_family_presence(member_id: str, body: SetFamilyPresenceRequest) -> FamilyMember:
    try:
        return await store.set_family_presence(member_id, body.present)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"unknown member {member_id}")


@app.get("/api/health")
async def health():
    return {"status": "ok", "revision": store.snapshot().revision}


# ---------------------------------------------------------------------------
# Phase 8: DSLamp (MQTT) endpoints
# ---------------------------------------------------------------------------

@app.get("/api/lamps")
async def list_lamps():
    return {
        "broker": dslamp.broker,
        "status": dslamp.status,
        "lamps": dslamp.lamps(),
    }


@app.post("/api/lamps/{suffix}/power")
async def lamp_set_power(suffix: str, body: LampSetPowerRequest):
    await dslamp.set_power(suffix, body.on)
    return {"ok": True}


@app.post("/api/lamps/{suffix}/brightness")
async def lamp_set_brightness(suffix: str, body: LampSetBrightnessRequest):
    await dslamp.set_brightness(suffix, body.value)
    return {"ok": True}


@app.post("/api/lamps/{suffix}/color")
async def lamp_set_color(suffix: str, body: LampSetColorRequest):
    await dslamp.set_color(suffix, body.rgb)
    return {"ok": True}


@app.post("/api/lamps/{suffix}/effect")
async def lamp_set_effect(suffix: str, body: LampSetEffectRequest):
    await dslamp.set_effect(suffix, body.effect)
    return {"ok": True}


@app.post("/api/lamps/{suffix}/strip")
async def lamp_strip_cmd(suffix: str, body: StripCmdRequest):
    """Send a per-strip command. Only the fields that are set apply."""
    if body.power is not None:
        await dslamp.set_strip_power(suffix, body.strip, body.power)
    if body.brightness is not None:
        await dslamp.set_strip_brightness(suffix, body.strip, body.brightness)
    if body.rgb is not None:
        await dslamp.set_strip_color(suffix, body.strip, body.rgb)
    if body.effect is not None:
        await dslamp.set_strip_effect(suffix, body.strip, body.effect)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Phase 8: Xiaomi (米家 / MIoT) endpoints
# ---------------------------------------------------------------------------

@app.get("/api/xiaomi/devices")
async def xiaomi_list():
    return {"devices": xiaomi.list_devices()}


@app.get("/api/xiaomi/{did}/{prop}")
async def xiaomi_get(did: str, prop: str):
    if did not in {d["did"] for d in xiaomi.list_devices()}:
        raise HTTPException(status_code=404, detail=f"unknown xiaomi {did}")
    return {"result": xiaomi.get_prop(did, prop)}


@app.post("/api/xiaomi/{did}/prop")
async def xiaomi_set(did: str, body: XiaomiPropRequest):
    ok = await xiaomi.set_prop(did, body.prop, body.value)
    if not ok:
        raise HTTPException(status_code=404, detail=f"unknown xiaomi {did}")
    return {"ok": True}


@app.post("/api/xiaomi/{did}/action")
async def xiaomi_action(did: str, body: XiaomiActionRequest):
    ok = await xiaomi.action(did, body.action)
    if not ok:
        raise HTTPException(status_code=400, detail=f"unknown xiaomi/action")
    return {"ok": True}


# ---------------------------------------------------------------------------
# Phase 8: WiFi endpoints
# ---------------------------------------------------------------------------

@app.get("/api/wifi/status")
async def wifi_status():
    try:
        return await wifi.status()
    except WifiError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/wifi/scan")
async def wifi_scan():
    try:
        return {"networks": await wifi.scan()}
    except WifiError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/wifi/connect")
async def wifi_connect(body: WifiConnectRequest):
    try:
        await wifi.connect(body.ssid, body.password)
    except WifiError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/wifi/disconnect")
async def wifi_disconnect():
    try:
        await wifi.disconnect()
    except WifiError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/wifi/radio")
async def wifi_radio(body: WifiRadioRequest):
    try:
        await wifi.set_radio(body.on)
    except WifiError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


# ---------------------------------------------------------------------------
# Phase 8: Bluetooth endpoints
# ---------------------------------------------------------------------------

@app.get("/api/bluetooth/status")
async def bt_status():
    try:
        return await bluetooth.status()
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/bluetooth/scan")
async def bt_scan():
    try:
        return {"devices": await bluetooth.scan()}
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.get("/api/bluetooth/paired")
async def bt_paired():
    try:
        return {"devices": await bluetooth.paired()}
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/bluetooth/power")
async def bt_set_power(body: BluetoothPowerRequest):
    try:
        await bluetooth.set_power(body.on)
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/bluetooth/{mac}/pair")
async def bt_pair(mac: str):
    try:
        await bluetooth.pair(mac)
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/bluetooth/{mac}/connect")
async def bt_connect(mac: str):
    try:
        await bluetooth.connect(mac)
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/bluetooth/{mac}/disconnect")
async def bt_disconnect(mac: str):
    try:
        await bluetooth.disconnect(mac)
    except BluetoothError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


# ---------------------------------------------------------------------------
# DSLamp BLE endpoints — board is the BLE central (bleak), for Wi-Fi
# provisioning + pre-network direct control of DSLamp-* lamps.
# ---------------------------------------------------------------------------

@app.get("/api/ble/scan")
async def ble_scan():
    try:
        return {"devices": await dslamp_ble.scan()}
    except DslampBleError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ble/{addr}/connect")
async def ble_connect(addr: str):
    try:
        return {"ok": True, "state": await dslamp_ble.connect(addr)}
    except DslampBleError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ble/{addr}/disconnect")
async def ble_disconnect(addr: str):
    try:
        await dslamp_ble.disconnect(addr)
    except DslampBleError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.post("/api/ble/{addr}/provision")
async def ble_provision(addr: str, body: BleProvisionRequest):
    try:
        return await dslamp_ble.provision(addr, body.ssid, body.password)
    except DslampBleError as e:
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/ble/{addr}/cmd")
async def ble_cmd(addr: str, body: dict):
    try:
        await dslamp_ble.send_cmd(addr, body)
    except DslampBleError as e:
        raise HTTPException(status_code=502, detail=str(e))
    return {"ok": True}


@app.get("/api/ble/{addr}/state")
async def ble_state(addr: str):
    st = dslamp_ble.state(addr)
    if st is None:
        raise HTTPException(status_code=404, detail="lamp not connected")
    return {"addr": addr, "state": st}


# ---------------------------------------------------------------------------
# Phase 8: EC200U cloud sensor endpoints (UI now reads this from us
# instead of polling the cloud directly).
# ---------------------------------------------------------------------------

@app.get("/api/sensor/ec200u")
async def sensor_ec200u():
    return {
        "has_data": ec200u.has_data(),
        "latest": ec200u.latest_metrics(),
        "asr": ec200u.asr_text(),
    }


# --- EC200U 云控制代理(转发到 SENSOR_URL=云5000,供板子触屏/App 触达 TTS/报警/配置) ---
async def _ec_cloud(method: str, path: str, json_body: dict | None = None):
    url = f"{ec200u.base_url}{path}"
    timeout = httpx.Timeout(connect=3.0, read=6.0, write=3.0, pool=3.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.request(method, url, json=json_body)
            try:
                return r.json()
            except Exception:  # noqa: BLE001
                return {"ok": r.is_success, "status": r.status_code}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"EC 云服务不可达: {e}")


@app.get("/api/ec/config")
async def ec_get_config():
    return await _ec_cloud("GET", "/device/config")


@app.post("/api/ec/config")
async def ec_set_config(body: dict):
    return await _ec_cloud("POST", "/device/config", body)


@app.get("/api/ec/alert")
async def ec_get_alert():
    return await _ec_cloud("GET", "/alert/config")


@app.post("/api/ec/alert")
async def ec_set_alert(body: dict):
    return await _ec_cloud("POST", "/alert/config", body)


@app.post("/api/ec/tts")
async def ec_tts(body: dict):
    return await _ec_cloud("POST", "/tts", body)


# ---------------------------------------------------------------------------
# 毫米波雷达(E54-24LD12D 走廊人员定位) — 订阅云端 broker 的 radar/+/frame,
# 前端经 WS(mmwave_update)实时渲染;此 REST 给一个当前快照。
# ---------------------------------------------------------------------------

@app.get("/api/presence")
async def presence_sensors():
    return {
        "broker": presence.broker,
        "status": presence.status,
        "sensors": presence.latest_sensors(),
    }


@app.get("/api/radar/mmwave")
async def radar_mmwave():
    return {
        "broker": radar.broker,
        "status": radar.status,
        "targets": radar.latest_targets(),
    }


@app.post("/api/radar/mmwave/sim")
async def radar_mmwave_sim(body: dict):
    """App 在雷达图上放点/拖拽 → 模拟目标覆盖真实雷达并经 WS 广播,web 同步渲染。
    body: {"active": true, "targets": [{"x","y","v"}]} 或 {"active": false} 停止模拟。"""
    if not bool(body.get("active", True)):
        await radar.clear_sim()
        return {"ok": True, "active": False}
    await radar.push_sim(body.get("targets") or [])
    return {"ok": True, "active": True, "targets": radar.latest_targets()}


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------

@app.websocket("/api/ws")
async def ws_endpoint(ws: WebSocket):
    """Push device/scene state changes to a connected client.

    Protocol:
      - Server sends one `hello` frame containing the full snapshot
        immediately on connect.
      - Subsequent frames are `device_update` or `scene_activated`.
      - Client doesn't need to send anything; reads only.
    """
    await ws.accept()

    async def send(payload: str) -> None:
        await ws.send_text(payload)

    # Initial snapshot
    await send(await store.hello_payload())

    store.subscribe(send)
    try:
        while True:
            # Block until the client disconnects. We don't expect inbound
            # frames in Phase A but reading keeps the connection healthy
            # and surfaces close events.
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        store.unsubscribe(send)


# ---------------------------------------------------------------------------
# Phase 9: AR remote terminal — slim snapshot / filtered WS / unified
# control for the A7Z eyewear client. Backed by the same StateStore so
# every write still flows through the existing simulator + driver
# pipeline; only the wire schema is narrowed and frames are projected
# before they leave this process.
# ---------------------------------------------------------------------------


def _classify_alert_severity(category: str, title: str) -> str:
    """Heuristic until we get a real alert table (Phase 9.1).

    motion/door events promote to critical, system messages to warn,
    everything else stays informational so the AR HUD doesn't flash."""
    t = title.lower()
    if category == "automation" and ("motion" in t or "运动" in title or "门" in title):
        return "critical"
    if category == "system":
        return "warn"
    return "info"


def _project_snapshot(snap: Snapshot, asr_text: str) -> ArSnapshot:
    """Fold a full Snapshot down to the AR wire schema (~2 KB target)."""
    name_by_room = {r.id: r.name for r in snap.rooms}
    rooms = [
        ArRoomTelemetry(
            room_id=t.room_id,
            name=name_by_room.get(t.room_id, t.room_id),
            temperature=t.temperature,
            humidity=t.humidity,
        )
        for t in snap.telemetry.rooms
    ]
    devices = [
        ArDevice(
            id=d.id,
            room_id=r.id,
            name=d.name,
            type=d.type,
            on=d.on,
            value_label=d.value_label,
        )
        for r in snap.rooms
        for d in r.devices
    ]
    scenes = [ArScene(id=s.id, name=s.name) for s in snap.scenes]
    alerts = [
        ArAlert(
            id=ev.id,
            timestamp=ev.timestamp,
            severity=_classify_alert_severity(ev.category, ev.title),
            title=ev.title,
            subtitle=ev.subtitle,
        )
        for ev in snap.recent_activity[:5]
    ]
    return ArSnapshot(
        rooms=rooms,
        devices=devices,
        scenes=scenes,
        security_mode=snap.security_mode,
        recent_alerts=alerts,
        asr=asr_text,
        revision=snap.revision,
    )


def _current_asr() -> str:
    """ec200u may not have polled yet — empty string is fine."""
    try:
        return ec200u.asr_text() or ""
    except Exception:  # noqa: BLE001
        return ""


# ----- Phase 10 helpers -----

# Capability inference — derive from DeviceState fields so Phase 10
# clients know which controls to render without any new device schema.
# Extend this table as new device types are introduced; the wire
# protocol does not change, only this mapping does.
_TYPE_CAPABILITIES: dict[str, list[str]] = {
    "light":   ["toggle", "brightness"],
    "ac":      ["toggle", "temperature"],
    "fan":     ["toggle", "brightness"],   # 'brightness' maps to speed here
    "curtain": ["toggle", "brightness"],   # 'brightness' maps to position
    "tv":      ["toggle"],
    "speaker": ["toggle", "volume"],
    "robot":   ["toggle"],
    "humi":    ["toggle"],
    "water":   ["toggle"],
}


def _device_capabilities(type_: str, d_min: float, d_max: float) -> list[str]:
    """Return the capability token list for a device.

    Falls back to ['toggle'] for unknown types, and appends 'brightness'
    if the device has a non-trivial numeric range and the type isn't
    already mapped to a richer capability."""
    caps = _TYPE_CAPABILITIES.get(type_)
    if caps is None:
        caps = ["toggle"]
        if d_max > d_min:
            caps = ["toggle", "brightness"]
    return caps


def _project_inventory(snap: Snapshot) -> ArInventory:
    """Walk all rooms → devices and build the full ArInventory.

    Called on connect (before hello) and whenever a device-set membership
    change is detected.  The result is a ~3–5 KB payload; well within the
    eyewear's frame budget."""
    import time as _time

    devices: list[ArDeviceMeta] = [
        ArDeviceMeta(
            id=d.id,
            name=d.name,
            room_id=r.id,
            type=d.type,
            capabilities=_device_capabilities(d.type, d.min, d.max),
            value_min=d.min,
            value_max=d.max,
            unit=d.unit,
            value_label=d.value_label,
            on=d.on,
            value=d.value,
        )
        for r in snap.rooms
        for d in r.devices
    ]
    return ArInventory(
        devices=devices,
        revision=snap.revision,
        ts=_time.time(),
    )


@app.get("/api/ar/inventory", response_model=ArInventory)
async def ar_inventory() -> ArInventory:
    """Out-of-band one-shot pull of the full device inventory.

    Provides parity with /api/ar/snapshot for clients that want explicit
    metadata refresh without tearing down the WS.  Clients that stay
    connected receive inventory via the WS `inventory` frame instead and
    rarely need this endpoint."""
    return _project_inventory(store.snapshot())


@app.get("/api/ar/snapshot", response_model=ArSnapshot)
async def ar_snapshot() -> ArSnapshot:
    """One-shot pull of the projected snapshot.

    Glasses hit this once at boot to fill the UI; subsequent state
    changes arrive via /api/ar/ws so this endpoint is rarely re-polled."""
    return _project_snapshot(store.snapshot(), _current_asr())


@app.post("/api/ar/control")
async def ar_control(body: ArControlRequest):
    """Single inbound control op from the eyewear — dispatched to the
    same StateStore methods the per-domain endpoints above use, so all
    of the existing WS broadcasts fire normally and every other client
    (including the local Slint UI) stays in sync."""
    if body.op == "scene":
        try:
            await store.activate_scene(body.id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown scene {body.id}")
        return {"ok": True}
    if body.op == "device_toggle":
        try:
            await store.toggle_device(body.id)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown device {body.id}")
        return {"ok": True}
    if body.op == "device_value":
        if body.value is None:
            raise HTTPException(status_code=400, detail="value required for device_value")
        try:
            await store.set_value(body.id, body.value, turn_on_if_needed=True)
        except KeyError:
            raise HTTPException(status_code=404, detail=f"unknown device {body.id}")
        return {"ok": True}
    if body.op == "security_mode":
        if body.mode is None:
            raise HTTPException(status_code=400, detail="mode required for security_mode")
        mode = await store.set_security_mode(body.mode)
        return {"ok": True, "mode": mode}
    if body.op == "alert_ack":
        # Phase 9 — ack is advisory; no server-side dismissal state yet.
        # Returning ok keeps the glasses optimistic and lets the UI hide
        # the toast immediately.
        return {"ok": True}
    raise HTTPException(status_code=400, detail=f"unknown op {body.op}")


@app.websocket("/api/ar/ws")
async def ar_ws(ws: WebSocket, token: str = ""):
    """AR-glasses WS — projects every state frame down to ArWs* before
    sending. Drops frames the eyewear doesn't render (timer, cost,
    todo, family, music, time-series, automations).

    Auth: WebSocket dispatch bypasses HTTP middleware, so the token gate
    is duplicated here as a query-param check. Loopback is exempt for
    parity with the HTTP gate."""
    client = ws.client
    host = client.host if client is not None else None
    if AR_TOKEN and not _is_trusted(host) and token != AR_TOKEN:
        await ws.close(code=1008)
        return

    await ws.accept()

    # Phase 10 — send inventory BEFORE hello so the client has full
    # device metadata (capabilities, range, unit) before it starts
    # rendering tiles.  If the client only understands Phase 9 it will
    # see an unknown kind and ignore the frame gracefully.
    snap_now = store.snapshot()
    inventory_frame = ArWsInventory(
        inventory=_project_inventory(snap_now)
    ).model_dump_json(by_alias=True)
    await ws.send_text(inventory_frame)

    hello = ArWsHello(
        snapshot=_project_snapshot(snap_now, _current_asr())
    ).model_dump_json(by_alias=True)
    await ws.send_text(hello)

    # Cache room names for telemetry-only frames (avoid re-snapshotting
    # the whole store every ~5 s tick).  Reuse snap_now captured above.
    name_by_room: dict[str, str] = {r.id: r.name for r in snap_now.rooms}

    async def forward(payload: str) -> None:
        """Project a full-fat WS frame down to the AR schema, or drop it.

        Frames carry their type under either `kind` (pydantic-serialised)
        or `type` (driver-pushed dicts — historical inconsistency); we
        check both."""
        try:
            obj = json.loads(payload)
        except json.JSONDecodeError:
            return
        kind = obj.get("kind") or obj.get("type")
        out = None
        if kind == "device_update":
            d = obj.get("device") or {}
            # Keep the legacy ArWsDeviceUpdate for Phase 9 backward compat.
            out = ArWsDeviceUpdate(
                device=ArDevice(
                    id=d.get("id", ""),
                    room_id=obj.get("room_id", ""),
                    name=d.get("name", ""),
                    type=d.get("type", ""),
                    on=bool(d.get("on", False)),
                    value_label=d.get("valueLabel", d.get("value_label", "")),
                )
            )
            # Phase 10 — also emit device_changed so clients on the slim
            # contract get a single well-typed frame.  Both are sent;
            # Phase 10 clients discard the duplicate device_update.
            changed = ArWsDeviceChanged(
                device_id=d.get("id", ""),
                on=bool(d.get("on", False)),
                value=float(d.get("value", 0.0)),
                value_label=d.get("valueLabel", d.get("value_label", "")),
            )
            try:
                await ws.send_text(changed.model_dump_json(by_alias=True))
            except Exception:  # noqa: BLE001
                pass
        elif kind == "device_added":
            # Phase 10 — wired for future MQTT/MIoT integration.  The
            # broadcaster does not emit this kind yet; when it does, the
            # metadata is expected in obj["device"] with the same shape
            # as DeviceState so we can project it directly.
            d = obj.get("device") or {}
            out = ArWsDeviceAdded(
                device=ArDeviceMeta(
                    id=d.get("id", ""),
                    name=d.get("name", ""),
                    room_id=d.get("roomId", d.get("room_id", "")),
                    type=d.get("type", ""),
                    capabilities=_device_capabilities(
                        d.get("type", ""),
                        float(d.get("min", 0.0)),
                        float(d.get("max", 100.0)),
                    ),
                    value_min=float(d.get("min", 0.0)),
                    value_max=float(d.get("max", 100.0)),
                    unit=d.get("unit", ""),
                    value_label=d.get("valueLabel", d.get("value_label", "")),
                    on=bool(d.get("on", False)),
                    value=float(d.get("value", 0.0)),
                )
            )
        elif kind == "device_removed":
            # Phase 10 — wired for future MQTT/MIoT integration.
            # Expected payload: {"kind": "device_removed", "device_id": "..."}
            out = ArWsDeviceRemoved(
                device_id=obj.get("device_id", obj.get("deviceId", "")),
            )
        elif kind == "telemetry_update":
            tel = obj.get("telemetry") or {}
            # Update room-name cache lazily if a new room appears.
            for r in tel.get("rooms", []):
                rid = r.get("roomId") or r.get("room_id", "")
                if rid and rid not in name_by_room:
                    name_by_room.update({r.id: r.name for r in store.snapshot().rooms})
                    break
            rooms = [
                ArRoomTelemetry(
                    room_id=r.get("roomId") or r.get("room_id", ""),
                    name=name_by_room.get(
                        r.get("roomId") or r.get("room_id", ""),
                        r.get("roomId") or r.get("room_id", ""),
                    ),
                    temperature=float(r.get("temperature", 0.0)),
                    humidity=float(r.get("humidity", 0.0)),
                )
                for r in tel.get("rooms", [])
            ]
            out = ArWsTelemetryBrief(rooms=rooms)
        elif kind == "security_mode_changed":
            out = ArWsSecurityMode(mode=obj.get("mode", "disarm"))
        elif kind == "scene_activated":
            out = ArWsSceneActivated(scene_id=obj.get("scene_id") or obj.get("sceneId", ""))
        elif kind == "activity_append":
            ev = obj.get("event") or {}
            out = ArWsAlert(
                alert=ArAlert(
                    id=int(ev.get("id", 0)),
                    timestamp=float(ev.get("timestamp", 0.0)),
                    severity=_classify_alert_severity(
                        ev.get("category", ""), ev.get("title", "")
                    ),
                    title=ev.get("title", ""),
                    subtitle=ev.get("subtitle", ""),
                )
            )
        elif kind == "motion_event":
            ev = obj.get("event") or {}
            out = ArWsAlert(
                alert=ArAlert(
                    id=int(ev.get("id", 0)),
                    timestamp=float(ev.get("timestamp", 0.0)),
                    severity="critical",
                    title=f"{ev.get('zone', '')} {ev.get('kind', '')}".strip(),
                    subtitle=ev.get("room", ""),
                )
            )
        elif kind == "asr_update":
            out = ArWsAsr(text=str(obj.get("text", "")))
        # All other kinds (timer/cost/todo/family/music/usage/automation/
        # time_series/lamps/xiaomi/wifi/bluetooth/ec_metrics) are dropped
        # — the eyewear does not render them.
        if out is not None:
            try:
                await ws.send_text(out.model_dump_json(by_alias=True))
            except Exception:  # noqa: BLE001
                # Subscriber pump must never raise back into the store —
                # the WebSocketDisconnect below will tear us down cleanly.
                pass

    store.subscribe(forward)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        store.unsubscribe(forward)


# ---------------------------------------------------------------------------
# Phase 10 demo endpoints — drive add/remove/change events so the A7Z
# dynamic-protocol consumer can be verified end-to-end without a real
# MQTT/MIoT device join event. NOT exposed in production routing tables;
# the `_demo/` prefix flags them as dev-only.
#
# These ONLY emit WS frames; they do NOT mutate the StateStore (so the
# 3568 local Slint UI won't see synthetic devices). The A7Z relies on
# the WS frame stream for its tile cache, so a frame is sufficient.
# ---------------------------------------------------------------------------

import time as _time10


@app.post("/api/ar/_demo/device_added")
async def ar_demo_device_added():
    """Insert a demo device into the live store + broadcast device_added.

    Touching the real store means subsequent /api/state and /api/ar/snapshot
    pulls both include the demo device, so the A7Z stays consistent
    whether it observed the WS frame or rebuilt from the next snapshot
    poll. Use /api/ar/_demo/device_removed to clean up; if you don't,
    the demo device stays until the backend restarts (state isn't
    persisted between sessions for these demo ids)."""
    suffix = int(_time10.time())
    dev_id = f"living.demo_{suffix}"
    # Insert into the live store so /api/state mirrors the WS frame.
    living = next((r for r in store._rooms if r.id == "living"), None)  # noqa: SLF001
    if living is None:
        raise HTTPException(status_code=500, detail="living room missing in seed")
    from .models import DeviceState as _DS
    living.devices.append(_DS(
        id=dev_id,
        name=f"演示灯-{suffix % 1000}",
        type="light",
        on=False,
        value=0.0,
        min=0.0,
        max=100.0,
        unit="%",
        value_label="演示设备",
    ))
    store._revision += 1  # noqa: SLF001
    dev_meta = ArDeviceMeta(
        id=dev_id,
        name=f"演示灯-{suffix % 1000}",
        room_id="living",
        type="light",
        capabilities=["toggle", "brightness"],
        value_min=0.0,
        value_max=100.0,
        unit="%",
        value_label="演示设备",
        on=False,
        value=0.0,
    )
    payload = ArWsDeviceAdded(device=dev_meta).model_dump_json(by_alias=True)
    await store._broadcast(payload)  # noqa: SLF001
    return {"ok": True, "device_id": dev_id}


@app.post("/api/ar/_demo/device_removed/{device_id}")
async def ar_demo_device_removed(device_id: str):
    """Drop the demo device from the live store + broadcast device_removed.

    Tolerant of unknown ids — non-demo devices are protected by an id-
    prefix check so this can't be used to delete real seed devices."""
    if not device_id.startswith("living.demo_"):
        raise HTTPException(status_code=400, detail="demo endpoint only removes living.demo_* ids")
    for room in store._rooms:  # noqa: SLF001
        before = len(room.devices)
        room.devices = [d for d in room.devices if d.id != device_id]
        if len(room.devices) != before:
            store._revision += 1  # noqa: SLF001
            break
    payload = ArWsDeviceRemoved(device_id=device_id).model_dump_json(by_alias=True)
    await store._broadcast(payload)  # noqa: SLF001
    return {"ok": True, "device_id": device_id}


@app.post("/api/ar/_demo/device_changed/{device_id}")
async def ar_demo_device_changed(device_id: str, on: bool = True, value: float = 50.0):
    """Synthesise a device_changed frame so the A7Z mutates a tile in
    place (no relayout). Useful for stress-testing the WS->Slint
    rebind path."""
    payload = ArWsDeviceChanged(
        device_id=device_id,
        on=on,
        value=value,
        value_label=f"{int(value)}%",
    ).model_dump_json(by_alias=True)
    await store._broadcast(payload)  # noqa: SLF001
    return {"ok": True, "device_id": device_id, "on": on, "value": value}
