"""OPTIC HUD BLE peripheral + localhost SSE bridge.

Architecture:
  Phone (Web Bluetooth / Chrome Android, or nRF Connect on iOS)
        ▼ BLE Write to /service/cmd_char (1 byte)
  This script (runs as root on A7Z):
        ├─ BlueZ D-Bus GATT app registered with hci0
        ├─ LE Advertisement registered as "OPTIC HUD"
        └─ On Write -> publish JSON to internal CommandBus
                       ▼
  Local SSE server bound to 127.0.0.1:8088
        ▼
  rotator.html (in chromium kiosk on the same host)
        EventSource('http://127.0.0.1:8088/events')

Stdlib + python3-dbus + python3-gi only (no external pip deps).

Command bytes:
  0x00 prev    0x01 next    0x02 pause   0x03 resume
  0x10 jump 1  0x11 jump 2  0x12 jump 3  0x13 jump 4  0x14 jump 5
  0x20 nav up  0x21 nav dn  0x22 nav lt  0x23 nav rt  0x24 select  0x25 back

Run:  sudo python3 optic_ble.py
"""
from __future__ import annotations
import json, threading, sys, signal, socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue, Empty

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

import net_provision
from status_bus import STATUS

# -----------------------------------------------------------------------------
# UUIDs
# -----------------------------------------------------------------------------
SVC_UUID  = "12345678-1234-5678-1234-56789abcdef0"
CMD_UUID  = "12345678-1234-5678-1234-56789abcdef1"
WIFI_SCAN_UUID   = "12345678-1234-5678-1234-56789abcdef2"
WIFI_CONFIG_UUID = "12345678-1234-5678-1234-56789abcdef3"
STATUS_UUID      = "12345678-1234-5678-1234-56789abcdef4"
ADAPTER   = "/org/bluez/hci0"
DEVICE_NAME = "OPTIC HUD"

# -----------------------------------------------------------------------------
# Byte -> command mapping
# -----------------------------------------------------------------------------
CMD_TABLE = {
    0x00: {"action": "prev"},
    0x01: {"action": "next"},
    0x02: {"action": "pause"},
    0x03: {"action": "resume"},
    0x10: {"action": "jump", "idx": 0},  # MAIN
    0x11: {"action": "jump", "idx": 1},  # SCENE
    0x12: {"action": "jump", "idx": 2},  # DEVICE
    0x13: {"action": "jump", "idx": 3},  # OVERVIEW
    0x14: {"action": "jump", "idx": 4},  # BATHROOM
    # D-pad navigation (Phase 6 extension)
    0x20: {"action": "nav", "dir": "up"},
    0x21: {"action": "nav", "dir": "down"},
    0x22: {"action": "nav", "dir": "left"},
    0x23: {"action": "nav", "dir": "right"},
    0x24: {"action": "select"},
    0x25: {"action": "back"},
}

# -----------------------------------------------------------------------------
# CommandBus (BLE callback thread -> SSE worker threads)
# -----------------------------------------------------------------------------
class CommandBus:
    def __init__(self):
        self._lock = threading.Lock()
        self._subs: list[Queue] = []

    def subscribe(self) -> Queue:
        q: Queue = Queue()
        with self._lock:
            self._subs.append(q)
        return q

    def unsubscribe(self, q: Queue) -> None:
        with self._lock:
            try: self._subs.remove(q)
            except ValueError: pass

    def publish(self, msg: dict) -> int:
        with self._lock:
            for q in self._subs: q.put(msg)
            return len(self._subs)

BUS = CommandBus()

# -----------------------------------------------------------------------------
# Localhost SSE bridge (only binds 127.0.0.1; never exposed to LAN)
# -----------------------------------------------------------------------------
class SseHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        sys.stderr.write(f"[sse {self.address_string()}] {fmt % args}\n")

    def do_GET(self):
        if self.path == "/healthz":
            self.send_response(200); self.send_header("Content-Type","text/plain")
            self.end_headers(); self.wfile.write(b"ok"); return
        if self.path != "/events":
            self.send_error(404); return
        self.send_response(200)
        self.send_header("Content-Type","text/event-stream")
        self.send_header("Cache-Control","no-store")
        self.send_header("Connection","keep-alive")
        self.send_header("Access-Control-Allow-Origin","*")
        self.send_header("X-Accel-Buffering","no")
        self.end_headers()
        q = BUS.subscribe()
        try:
            self.wfile.write(b'data: {"action":"hello"}\n\n'); self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(f"data: {json.dumps(msg)}\n\n".encode())
                    self.wfile.flush()
                except Empty:
                    self.wfile.write(b": keepalive\n\n"); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            BUS.unsubscribe(q)

def start_sse():
    srv = ThreadingHTTPServer(("127.0.0.1", 8088), SseHandler)
    t = threading.Thread(target=srv.serve_forever, name="sse", daemon=True)
    t.start()
    print("[+] SSE bridge on http://127.0.0.1:8088/events", flush=True)
    return srv

# -----------------------------------------------------------------------------
# BlueZ GATT — adapted from upstream bluez/test/example-gatt-server pattern
# -----------------------------------------------------------------------------
BLUEZ_SVC      = "org.bluez"
DBUS_OM_IFACE  = "org.freedesktop.DBus.ObjectManager"
DBUS_PROP_IFACE= "org.freedesktop.DBus.Properties"
GATT_MGR_IFACE = "org.bluez.GattManager1"
LE_AD_MGR_IFACE= "org.bluez.LEAdvertisingManager1"
LE_AD_IFACE    = "org.bluez.LEAdvertisement1"
GATT_SVC_IFACE = "org.bluez.GattService1"
GATT_CHR_IFACE = "org.bluez.GattCharacteristic1"

class Application(dbus.service.Object):
    PATH = "/io/optic/app"
    def __init__(self, bus):
        self.services = []
        dbus.service.Object.__init__(self, bus, self.PATH)
    def add_service(self, svc): self.services.append(svc)
    def get_path(self): return dbus.ObjectPath(self.PATH)
    @dbus.service.method(DBUS_OM_IFACE, out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        out = {}
        for svc in self.services:
            out[svc.get_path()] = svc.get_properties()
            for chr_ in svc.chrs:
                out[chr_.get_path()] = chr_.get_properties()
        return out

class Service(dbus.service.Object):
    def __init__(self, bus, index, uuid, primary):
        self.path = f"/io/optic/app/service{index}"
        self.uuid = uuid; self.primary = primary; self.chrs = []
        dbus.service.Object.__init__(self, bus, self.path)
    def add_chr(self, c): self.chrs.append(c)
    def get_path(self): return dbus.ObjectPath(self.path)
    def get_properties(self):
        return {GATT_SVC_IFACE: {
            "UUID": self.uuid,
            "Primary": self.primary,
            "Characteristics": dbus.Array([c.get_path() for c in self.chrs], signature="o"),
        }}
    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != GATT_SVC_IFACE: raise Exception("unknown iface")
        return self.get_properties()[GATT_SVC_IFACE]

class CmdCharacteristic(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = CMD_UUID
        self.flags = ["write", "write-without-response"]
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
        # value is dbus.Array of dbus.Byte
        raw = bytes(int(b) for b in value)
        if not raw:
            print("[!] empty write"); return
        b0 = raw[0]
        msg = CMD_TABLE.get(b0)
        if msg is None:
            print(f"[!] unknown byte 0x{b0:02x}"); return
        n = BUS.publish(msg)
        print(f"[ble] 0x{b0:02x} -> {msg}  delivered_to={n}", flush=True)

class WifiScanChar(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = WIFI_SCAN_UUID
        self.flags = ["write", "notify"]
        self.service = service
        self.bus = bus
        self.notifying = False
        self._scanning = False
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
        # any write triggers a background scan
        if self._scanning:
            return  # already scanning, ignore re-trigger
        self._scanning = True
        threading.Thread(target=self._do_scan, daemon=True).start()

    @dbus.service.method(GATT_CHR_IFACE, in_signature="a{sv}")
    def StartNotify(self, options): self.notifying = True

    @dbus.service.method(GATT_CHR_IFACE)
    def StopNotify(self): self.notifying = False

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated): pass

    def _notify(self, payload_bytes: bytes):
        if not self.notifying:
            return
        self.PropertiesChanged(
            GATT_CHR_IFACE,
            {"Value": dbus.Array([dbus.Byte(b) for b in payload_bytes], signature="y")},
            [],
        )

    def _do_scan(self):
        try:
            count = 0
            for entry in net_provision.scan_wifi():
                self._notify(json.dumps(entry).encode())
                count += 1
            self._notify(json.dumps({"done": True, "count": count}).encode())
        finally:
            self._scanning = False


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
            STATUS.update({"wifi": {"state": "failed",
                "error": {"code": "bad_json", "msg": str(e)}}})
            return
        if not cfg.get("ssid"):
            STATUS.update({"wifi": {"state": "failed",
                "error": {"code": "empty_ssid", "msg": "ssid is empty"}}})
            return
        threading.Thread(target=self._apply, args=(cfg,), daemon=True).start()

    def _apply(self, cfg):
        for progress in net_provision.apply_wifi(cfg["ssid"], cfg.get("psk", "")):
            STATUS.update({"wifi": progress})
            if progress.get("state") == "failed":
                return
        # wifi connected — validate mqtt params then write conf
        host = cfg.get("mqtt_host", "")
        if not host:
            STATUS.update({"mqtt": {"state": "failed",
                "error": {"code": "empty_host", "msg": "mqtt_host is required"}}})
            return
        try:
            port = int(cfg.get("mqtt_port", 1883))
            if not (1 <= port <= 65535):
                raise ValueError(f"port {port} out of range")
        except ValueError as e:
            STATUS.update({"mqtt": {"state": "failed",
                "error": {"code": "bad_port", "msg": str(e)}}})
            return
        STATUS.update({"mqtt": {"state": "connecting",
            "broker": f"{host}:{port}"}})
        try:
            net_provision.write_mqtt_conf(
                host,
                port,
                cfg.get("mqtt_user"),
                cfg.get("mqtt_pass"),
            )
        except RuntimeError as e:
            # optic-mqtt service may not exist yet — expected during early deployment
            STATUS.update({"mqtt": {"state": "failed",
                "error": {"code": "restart_failed", "msg": str(e)}}})
        except Exception as e:
            STATUS.update({"mqtt": {"state": "failed",
                "error": {"code": "conf_write", "msg": str(e)}}})


class StatusChar(dbus.service.Object):
    def __init__(self, bus, index, service):
        self.path = f"{service.path}/char{index}"
        self.uuid = STATUS_UUID
        self.flags = ["read", "notify"]
        self.service = service
        self.notifying = False
        dbus.service.Object.__init__(self, bus, self.path)
        # subscribe to STATUS changes — called from worker threads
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
        return [dbus.Byte(b) for b in payload[:512]]

    @dbus.service.method(GATT_CHR_IFACE, in_signature="a{sv}")
    def StartNotify(self, options):
        self.notifying = True
        # push current snapshot immediately on subscribe
        self._push(STATUS.snapshot())

    @dbus.service.method(GATT_CHR_IFACE)
    def StopNotify(self): self.notifying = False

    @dbus.service.signal(DBUS_PROP_IFACE, signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated): pass

    def _on_status_change(self, snap):
        if self.notifying:
            self._push(snap)

    def _push(self, snap):
        payload = json.dumps(snap).encode("utf-8")[:512]
        self.PropertiesChanged(
            GATT_CHR_IFACE,
            {"Value": dbus.Array([dbus.Byte(b) for b in payload], signature="y")},
            [],
        )


class Advertisement(dbus.service.Object):
    PATH = "/io/optic/adv0"
    def __init__(self, bus, adv_mgr=None):
        self.bus = bus
        self._adv_mgr = adv_mgr
        dbus.service.Object.__init__(self, bus, self.PATH)
    def get_path(self): return dbus.ObjectPath(self.PATH)
    def get_properties(self):
        # Keep adv payload <= 31 bytes:
        #   3 (flags) + 18 (128-bit UUID) + (1+1+name) = ~30 with 9-char name.
        # tx-power dropped: it eats 3 more bytes and pushes us over.
        return {LE_AD_IFACE: {
            "Type": "peripheral",
            "LocalName": DEVICE_NAME,
            "ServiceUUIDs": dbus.Array([SVC_UUID], signature="s"),
            # Fast advertise so phone scanners catch us quickly:
            "MinInterval": dbus.UInt32(100),   # ms
            "MaxInterval": dbus.UInt32(150),   # ms
        }}
    @dbus.service.method(DBUS_PROP_IFACE, in_signature="s", out_signature="a{sv}")
    def GetAll(self, interface):
        if interface != LE_AD_IFACE: raise Exception("unknown iface")
        return self.get_properties()[LE_AD_IFACE]
    @dbus.service.method(LE_AD_IFACE, in_signature="", out_signature="")
    def Release(self):
        print("[adv] released by BlueZ; scheduling re-register", flush=True)
        if self._adv_mgr is not None:
            GLib.timeout_add(500, self._re_register)
    def _re_register(self):
        try:
            self._adv_mgr.RegisterAdvertisement(
                self.get_path(), {},
                reply_handler=lambda: print("[adv] re-registered after Release", flush=True),
                error_handler=lambda e: print(f"[adv] re-register fail: {e}", flush=True),
            )
        except Exception as e:
            print(f"[adv] re-register exception: {e}", flush=True)
        return False  # one-shot: don't repeat

# -----------------------------------------------------------------------------
# MQTT status file watcher
# -----------------------------------------------------------------------------
def watch_mqtt_status_file():
    """Background watcher: polls /run/optic-mqtt-status.json every 2s.
    When content changes, push delta to STATUS bus (which the BLE
    StatusChar fans out via Notify). File is written by mqtt_bridge.py
    (separate process, plan ① scope). If file doesn't exist, this
    watcher silently waits — non-fatal.
    """
    import time, pathlib, json
    path = pathlib.Path("/run/optic-mqtt-status.json")
    last = None
    while True:
        try:
            data = path.read_text()
            if data != last:
                try:
                    payload = json.loads(data)
                    STATUS.update(payload)
                    last = data
                except json.JSONDecodeError:
                    pass  # partial write, retry next tick
        except FileNotFoundError:
            pass  # mqtt_bridge not running yet
        except Exception as e:
            print(f"[mqtt-watch] error: {e}", file=sys.stderr)
        time.sleep(2)


# -----------------------------------------------------------------------------
# main
# -----------------------------------------------------------------------------
def main():
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()

    # ensure adapter powered + discoverable
    adapter = dbus.Interface(bus.get_object(BLUEZ_SVC, ADAPTER), DBUS_PROP_IFACE)
    adapter.Set("org.bluez.Adapter1", "Powered", dbus.Boolean(True))
    adapter.Set("org.bluez.Adapter1", "Alias", DEVICE_NAME)

    # build GATT tree
    app = Application(bus)
    svc = Service(bus, 0, SVC_UUID, True)
    chr_ = CmdCharacteristic(bus, 0, svc)
    svc.add_chr(chr_)
    wifi_scan = WifiScanChar(bus, 1, svc); svc.add_chr(wifi_scan)
    wifi_cfg  = WifiConfigChar(bus, 2, svc); svc.add_chr(wifi_cfg)
    status_ch = StatusChar(bus, 3, svc); svc.add_chr(status_ch)
    app.add_service(svc)
    STATUS.update({"host": socket.gethostname(), "fw": "optic-ble 0.4"})

    # register GATT app
    gm = dbus.Interface(bus.get_object(BLUEZ_SVC, ADAPTER), GATT_MGR_IFACE)
    gm.RegisterApplication(app.get_path(), {},
        reply_handler=lambda: print("[gatt] application registered", flush=True),
        error_handler=lambda e: (print(f"[gatt] register fail: {e}", flush=True), sys.exit(2)))

    # register advertisement
    am = dbus.Interface(bus.get_object(BLUEZ_SVC, ADAPTER), LE_AD_MGR_IFACE)
    adv = Advertisement(bus, adv_mgr=am)
    am.RegisterAdvertisement(adv.get_path(), {},
        reply_handler=lambda: print("[adv] advertising as 'OPTIC HUD'", flush=True),
        error_handler=lambda e: (print(f"[adv] register fail: {e}", flush=True), sys.exit(2)))

    # localhost SSE
    start_sse()

    # MQTT status file watcher (reads /run/optic-mqtt-status.json written by mqtt_bridge.py)
    threading.Thread(target=watch_mqtt_status_file, name="mqtt-status-watch", daemon=True).start()

    loop = GLib.MainLoop()
    signal.signal(signal.SIGTERM, lambda *_: loop.quit())
    signal.signal(signal.SIGINT,  lambda *_: loop.quit())
    print(f"[+] ready: adapter={ADAPTER}  svc={SVC_UUID}  chr={CMD_UUID}", flush=True)
    try:
        loop.run()
    finally:
        try: am.UnregisterAdvertisement(adv.get_path())
        except Exception: pass
        try: gm.UnregisterApplication(app.get_path())
        except Exception: pass
        print("[+] bye")

if __name__ == "__main__":
    main()
