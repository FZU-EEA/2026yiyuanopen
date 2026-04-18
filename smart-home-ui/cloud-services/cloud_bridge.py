#!/usr/bin/env python3
"""cloud_bridge.py — Pi5 <-> cloud server bridge.

State flow (board -> web): subscribes to backend WebSocket for
instant push on any change; also pushes a full snapshot every
5 s as a safety net.

Command flow (web -> board): long-polls the cloud for queued
commands, executes them against 127.0.0.1:8765, posts results
back. Immediately triggers a state push after every command.
"""
import json
import os
import sys
import time
import threading
import traceback

import requests
import websocket  # websocket-client package

CLOUD_BASE = os.environ.get("CLOUD_BASE", "http://106.126.2.127:5000")
LOCAL_BASE = os.environ.get("LOCAL_BASE", "http://127.0.0.1:8765")
LOCAL_WS = os.environ.get("LOCAL_WS", "ws://127.0.0.1:8765/api/ws")
STATE_HEARTBEAT = int(os.environ.get("STATE_HEARTBEAT", "5"))

_sess = requests.Session()
_push_lock = threading.Lock()


def fetch_state():
    try:
        r = _sess.get(f"{LOCAL_BASE}/api/state", timeout=3)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"[state] fetch err: {e}", flush=True)
    return None


def push_state(state=None):
    """Thread-safe single-shot state push to cloud."""
    if state is None:
        state = fetch_state()
    if state is None:
        return False
    with _push_lock:
        try:
            _sess.post(f"{CLOUD_BASE}/api/board/state", json=state, timeout=5)
            return True
        except Exception as e:
            print(f"[push] err: {e}", flush=True)
            return False


def heartbeat_loop():
    """Periodic snapshot push — safety net in case WS drops silently."""
    while True:
        time.sleep(STATE_HEARTBEAT)
        push_state()


def ws_listen_loop():
    """Subscribe to backend WS; push state on every frame.

    Any change on the board (Flutter UI, automation, simulator) fires
    a WS frame. We don't care about the frame content — any signal
    means "state changed, push now". This gives ~50-100 ms board→web
    latency instead of the previous 1 s polling window.
    """
    while True:
        try:
            print(f"[ws] connecting {LOCAL_WS}", flush=True)
            ws = websocket.create_connection(LOCAL_WS, timeout=10)
            print("[ws] connected, pushing on every event", flush=True)
            push_state()  # initial snapshot
            while True:
                try:
                    ws.recv()  # block for next frame
                except websocket.WebSocketTimeoutException:
                    continue
                # Any frame received → push updated state
                push_state()
        except Exception as e:
            print(f"[ws] err: {e}", flush=True)
            time.sleep(2)


def execute_cmd(cmd):
    method = cmd.get("method", "GET").upper()
    path = cmd.get("path", "/")
    body = cmd.get("body")
    params = cmd.get("params")
    url = f"{LOCAL_BASE}{path}"
    try:
        r = _sess.request(method, url, json=body, params=params, timeout=8)
        try:
            data = r.json()
        except Exception:
            data = r.text
        return {"status": r.status_code, "data": data}
    except Exception as e:
        return {"status": 599, "error": str(e)}


def pull_cmd_loop():
    while True:
        try:
            r = _sess.get(f"{CLOUD_BASE}/api/board/pending", timeout=30)
            if r.status_code == 204:
                continue
            if r.status_code != 200:
                time.sleep(2)
                continue
            cmd = r.json()
            cmd_id = cmd.get("id")
            print(f"[cmd] {cmd_id} {cmd.get('method')} {cmd.get('path')}", flush=True)
            result = execute_cmd(cmd)
            print(f"[cmd] {cmd_id} → {result.get('status')}", flush=True)
            _sess.post(f"{CLOUD_BASE}/api/board/result/{cmd_id}", json=result, timeout=5)
            # Trigger an immediate state push too — WS event will also
            # fire, but this ensures no gap even if WS was reconnecting
            push_state()
        except requests.exceptions.Timeout:
            pass
        except Exception as e:
            print(f"[pull] err: {e}", flush=True)
            time.sleep(3)


def main():
    print(f"[bridge] cloud={CLOUD_BASE} local={LOCAL_BASE} ws={LOCAL_WS}", flush=True)
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    threading.Thread(target=ws_listen_loop, daemon=True).start()
    threading.Thread(target=pull_cmd_loop, daemon=True).start()
    while True:
        time.sleep(60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
