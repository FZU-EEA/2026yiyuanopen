#!/usr/bin/env python3
"""Minimal fake Xiaomi (米家 / MIoT) bridge for local UI testing.

Stands in for the real bridge that src/xiaomi.rs talks to, so the 米家
tab can be exercised on a desktop dev build without any Xiaomi
hardware. Serves on :8088 (the default XIAOMI_BRIDGE_URL port):

    GET  /devices    -> the mock device list
    POST /prop/get   -> { "result": <value> }
    POST /prop/set   -> { "ok": true }   (also mutates in-memory state)
    POST /action     -> { "ok": true }   (logs the remote key)

Run:
    python3 tools/fake-xiaomi-bridge.py
    # then, in another shell:
    XIAOMI_BRIDGE_URL=http://127.0.0.1:8088 cargo run

Devices are keyed by `did`. The Redmi TV mock carries `remote: true`
so the 米家 card renders its inline TV-remote control.
"""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = 8088

# In-memory device table — `did` is the stable key.
DEVICES = {
    "lumi.light.001": {
        "did": "lumi.light.001",
        "name": "客厅吸顶灯",
        "type": "light",
        "on": True,
        "value": 80.0,
        "valueLabel": "亮度 80%",
        "remote": False,
    },
    "zhimi.fan.002": {
        "did": "zhimi.fan.002",
        "name": "卧室风扇",
        "type": "fan",
        "on": False,
        "value": 0.0,
        "valueLabel": "",
        "remote": False,
    },
    "xiaomi.tv.245": {
        # Mirrors the real Redmi TV at 192.168.6.245.
        "did": "xiaomi.tv.245",
        "name": "红米电视 (客厅)",
        "type": "tv",
        "on": True,
        "value": 25.0,
        "valueLabel": "音量 25%",
        "remote": True,
    },
    "chuangmi.plug.003": {
        "did": "chuangmi.plug.003",
        "name": "智能插座",
        "type": "plug",
        "on": True,
        "value": 0.0,
        "valueLabel": "12 W",
        "remote": False,
    },
}


class Handler(BaseHTTPRequestHandler):
    def _send(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self):
        if self.path.rstrip("/") == "/devices":
            self._send({"devices": list(DEVICES.values())})
        else:
            self._send({"error": "not found"}, code=404)

    def do_POST(self):
        path = self.path.rstrip("/")
        payload = self._read_json()
        did = payload.get("did", "")

        if path == "/prop/get":
            dev = DEVICES.get(did, {})
            prop = payload.get("prop", "")
            self._send({"result": dev.get(prop)})

        elif path == "/prop/set":
            dev = DEVICES.get(did)
            if dev is not None:
                prop = payload.get("prop", "")
                value = payload.get("value")
                if prop == "power":
                    dev["on"] = bool(value)
                elif prop == "value":
                    dev["value"] = float(value or 0)
                print(f"prop/set {did} {prop}={value}")
            self._send({"ok": dev is not None})

        elif path == "/action":
            print(f"action {did} key={payload.get('action')}")
            self._send({"ok": did in DEVICES})

        else:
            self._send({"error": "not found"}, code=404)

    def log_message(self, fmt, *args):
        # Quiet the default per-request access log.
        pass


def main():
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    print(f"fake xiaomi bridge listening on http://0.0.0.0:{PORT}")
    print(f"  {len(DEVICES)} mock device(s): {', '.join(DEVICES)}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nbridge stopped")
        server.server_close()


if __name__ == "__main__":
    main()
