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
        try: rssi = int(sig) - 100
        except ValueError: rssi = -100
        yield {
            "ssid": ssid,
            "rssi": rssi,
            "sec": sec or "open",
            "current": inuse == "*",
        }
