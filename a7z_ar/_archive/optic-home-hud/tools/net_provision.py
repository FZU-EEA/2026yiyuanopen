"""Wi-Fi scan / connect / status helpers, wrapping nmcli.

All functions are sync (blocking subprocess). Callers should run on
a worker thread when called from D-Bus / GLib main loop context.
"""
from __future__ import annotations
import re
import subprocess
import json
import os
import pathlib
from typing import Iterator

NMCLI = "nmcli"
MQTT_CONF = "/etc/optic-mqtt.conf"

def scan_wifi() -> Iterator[dict]:
    """Yield {ssid, rssi, sec, current} per visible AP. Filters empty SSIDs."""
    try:
        out = subprocess.check_output(
            [NMCLI, "-t", "-e", "yes", "-f", "SSID,SIGNAL,SECURITY,IN-USE",
             "dev", "wifi", "list", "--rescan", "yes"],
            text=True, stderr=subprocess.DEVNULL,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        return
    for line in out.splitlines():
        parts = re.split(r"(?<!\\):", line, maxsplit=3)
        if len(parts) < 4:
            continue
        ssid, sig, sec, inuse = (p.replace("\\:", ":") for p in parts)
        if not ssid:
            continue
        try:
            rssi = int(sig) - 100
        except ValueError:
            rssi = -100
        yield {
            "ssid": ssid,
            "rssi": rssi,
            "sec": sec or "open",
            "current": inuse == "*",
        }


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
    try:
        ip_out = subprocess.check_output(
            [NMCLI, "-g", "IP4.ADDRESS", "dev", "show", "wlan0"], text=True,
        ).strip()
        ip = ip_out.split("/")[0] if ip_out else ""
    except subprocess.CalledProcessError:
        ip = ""
    yield {"state": "connected", "ssid": ssid, "ip": ip}


def write_mqtt_conf(broker: str, port: int, user: str | None = None, password: str | None = None) -> None:
    cfg = {"broker": f"{broker}:{port}", "client_id": "a7z-optic"}
    if user is not None:
        cfg["username"] = user
    if password is not None:
        cfg["password"] = password
    tmp = MQTT_CONF + ".tmp"
    pathlib.Path(tmp).write_text(json.dumps(cfg, indent=2))
    os.rename(tmp, MQTT_CONF)
    r = subprocess.run(["systemctl", "restart", "optic-mqtt"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"optic-mqtt restart failed: {r.stderr.strip()}")
