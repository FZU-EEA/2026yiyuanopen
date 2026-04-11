"""FastAPI app entrypoint.

Run for development:
    uvicorn smart_home_backend.main:app --host 0.0.0.0 --port 8000 --reload

Run in production (systemd):
    /opt/smart-home-backend/venv/bin/uvicorn \
        smart_home_backend.main:app --host 0.0.0.0 --port 8000
"""
from __future__ import annotations

import os
from pathlib import Path

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .models import (
    ActivityEvent,
    CreateTimerRequest,
    CreateTodoRequest,
    FamilyMember,
    MusicCommandRequest,
    NowPlaying,
    SetAutomationEnabledRequest,
    SetFamilyPresenceRequest,
    SetSecurityModeRequest,
    SetTodoDoneRequest,
    SetValueRequest,
    Snapshot,
    Telemetry,
    Timer,
    Todo,
)
from .state import StateStore


# State persistence path is configurable so tests can use /tmp.
PERSIST_PATH = Path(os.environ.get(
    "SMART_HOME_STATE",
    "/var/lib/smart-home-backend/state.json",
))
PERSIST_PATH.parent.mkdir(parents=True, exist_ok=True)

store = StateStore(PERSIST_PATH)
store.load()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Start the background telemetry simulator that drifts sensor
    # readings on a tick and broadcasts telemetry_update frames.
    store.start_simulator()
    try:
        yield
    finally:
        await store.stop_simulator()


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
