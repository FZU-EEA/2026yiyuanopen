#!/usr/bin/env python3
"""cloud_bridge.py — bridges Pi5 smart-home-backend to cloud server.

- Long-polls cloud /api/board/pending for commands
- Forwards command to local 127.0.0.1:8765 backend
- POSTs result back to /api/board/result/{id}
- Periodically pushes local state snapshot to /api/board/state

Runs as systemd service. Single-process, no external deps beyond
stdlib + requests.
"""
import json
import os
import sys
import time
import threading
import traceback

import requests

CLOUD_BASE = os.environ.get("CLOUD_BASE", "http://106.126.2.127:5000")
LOCAL_BASE = os.environ.get("LOCAL_BASE", "http://127.0.0.1:8765")
STATE_PUSH_INTERVAL = int(os.environ.get("STATE_PUSH_INTERVAL", "5"))

_sess = requests.Session()


def push_state_loop():
    """Periodically grab local /api/state and push to cloud."""
    while True:
        try:
            r = _sess.get(f"{LOCAL_BASE}/api/state", timeout=5)
            if r.status_code == 200:
                state = r.json()
                # Also include latest scenes / weather if available
                try:
                    r2 = _sess.get(f"{LOCAL_BASE}/api/scenes", timeout=3)
                    if r2.status_code == 200:
                        state["scenes"] = r2.json().get("scenes", [])
                except Exception:
                    pass
                _sess.post(f"{CLOUD_BASE}/api/board/state",
                           json=state, timeout=5)
        except Exception as e:
            print(f"[state] {e}", flush=True)
        time.sleep(STATE_PUSH_INTERVAL)


def execute_cmd(cmd):
    """Run command against local backend, return result dict."""
    method = cmd.get("method", "GET").upper()
    path = cmd.get("path", "/")
    body = cmd.get("body")
    params = cmd.get("params")
    url = f"{LOCAL_BASE}{path}"
    try:
        r = _sess.request(method, url, json=body, params=params, timeout=8)
        # Try JSON body, fallback to text
        try:
            data = r.json()
        except Exception:
            data = r.text
        return {"status": r.status_code, "data": data}
    except Exception as e:
        return {"status": 599, "error": str(e)}


def pull_cmd_loop():
    """Long-poll cloud for commands, execute, post result."""
    while True:
        try:
            r = _sess.get(f"{CLOUD_BASE}/api/board/pending", timeout=30)
            if r.status_code == 204:
                continue
            if r.status_code != 200:
                print(f"[pull] status={r.status_code}", flush=True)
                time.sleep(2)
                continue
            cmd = r.json()
            cmd_id = cmd.get("id")
            print(f"[cmd] {cmd_id} {cmd.get('method')} {cmd.get('path')}",
                  flush=True)
            result = execute_cmd(cmd)
            print(f"[cmd] {cmd_id} → {result.get('status')}", flush=True)
            _sess.post(f"{CLOUD_BASE}/api/board/result/{cmd_id}",
                       json=result, timeout=5)
        except requests.exceptions.Timeout:
            # Long-poll timeout is normal
            pass
        except Exception as e:
            print(f"[pull] err: {e}", flush=True)
            time.sleep(3)


def main():
    print(f"[bridge] cloud={CLOUD_BASE} local={LOCAL_BASE}", flush=True)
    t1 = threading.Thread(target=push_state_loop, daemon=True)
    t2 = threading.Thread(target=pull_cmd_loop, daemon=True)
    t1.start()
    t2.start()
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
