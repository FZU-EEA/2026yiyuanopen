# -*- coding: utf-8 -*-
# device_cell_report.py
#
# QuecPython device-side cell-tower (LBS) position reporter for EC800M-CN-LE.
#
# WHY THIS EXISTS
#   The EC800M-CN-LE has NO GNSS (only the -GA variant does) and Quectel's
#   one-shot QuecLocator (cellLocator.getLocation) does NOT list EC800M in its
#   supported-model table. So the only viable self-locating path on this module
#   is to read the raw serving/neighbour cells via net.getCellInfo() and let the
#   SERVER turn {mcc,mnc,lac/tac,cid} into lat/lon (see server_cell_resolver.py).
#
# QUECPYTHON COMPATIBILITY (enforced)
#   - No f-strings, no walrus, no type annotations, no `typing`/`threading`.
#   - Uses ujson / utime / usocket / _thread only.
#   - Every net/IO path has a timeout, retry/backoff, and exception boundary.
#
# CRITICAL EC800M QUIRK (authoritative, from QuecPython net.* docs):
#   For EC100Y/EC600S/EC600N/EC600E/EC800E/EC200A/EC600M/EC800M series, the MCC
#   returned by net.getCellInfo()/getServingMcc() is HEXADECIMAL. e.g. the raw
#   value 0x460 == decimal 1120, and "460" is the real MCC (China Mobile/Unicom).
#   We therefore format MCC as hex digits and parse them back as decimal. MNC is
#   already plain decimal. See _mcc_hex_to_dec() below.
#
# INTEGRATION (where this hooks into the existing /usr device app)
#   The shipped app is code/xz/deploy/{main.py,protocol.py}. The device connects
#   over WebSocket (usr.protocol.WebSocketClient) and the FIRST message it sends
#   is hello() (protocol.py ~line 229). The cheapest, no-extra-round-trip way to
#   deliver position is to PIGGYBACK a "location" block onto that hello JSON:
#
#       payload = build_cell_payload()              # this module
#       hello_msg["location"] = payload             # add to existing hello dict
#
#   The server's handleHelloMessage() already stores unknown hello fields onto
#   `conn`; server_cell_resolver.py reads conn.cell_location from there. A pure
#   HTTP POST fallback (report_via_http) is also provided for apps that prefer an
#   out-of-band uplink (e.g. a /lbs endpoint) instead of touching the WS hello.
#
#   See positioning/README.md for the full data-flow diagram.

import utime
import ujson

try:
    import net
except ImportError:
    net = None

try:
    import modem
except ImportError:
    modem = None

try:
    import usocket
except ImportError:
    usocket = None

try:
    import request as qpy_request  # QuecPython HTTP client (optional)
except ImportError:
    qpy_request = None


# ---- tunables ---------------------------------------------------------------
CELLINFO_RETRY = 3            # getCellInfo blocks 3-5s; retry a few times
CELLINFO_BACKOFF_MS = 1500    # backoff between getCellInfo attempts
MAX_NEIGHBORS = 2             # serving cell + up to N neighbours in payload
HTTP_TIMEOUT_S = 15
HTTP_RETRY = 3
HTTP_BACKOFF_MS = 2000

# LTE tuple layout from net.getCellInfo() (3rd list element):
#   (flag, cid, mcc, mnc, pci, tac, earfcn, rssi, rsrq, sinr)
LTE_FLAG = 0
LTE_CID = 1
LTE_MCC = 2
LTE_MNC = 3
LTE_PCI = 4
LTE_TAC = 5
LTE_EARFCN = 6
LTE_RSSI = 7     # NOTE: most modules report RSRP here, not true RSSI
LTE_RSRQ = 8
LTE_SINR = 9


def _log(msg):
    try:
        print("[LBS] " + msg)
    except Exception:
        pass


def _mcc_hex_to_dec(raw_mcc):
    # EC800M returns MCC as a hex value. raw_mcc may arrive as int (e.g. 0x460
    # == 1120) or as a string. We render its hex digits and read them as the
    # decimal MCC. 0x460 -> "460" -> 460. Returns int or None.
    if raw_mcc is None:
        return None
    try:
        if isinstance(raw_mcc, int):
            # "%x" gives the hex digits, which ARE the human MCC ("460")
            hexdigits = "%x" % raw_mcc
            return int(hexdigits, 10)
        s = str(raw_mcc).strip().lower()
        if s.startswith("0x"):
            s = s[2:]
        # If it already looks like a plain 3-digit MCC, accept it; otherwise
        # treat the characters as the hex rendering whose digits are the MCC.
        return int(s, 10)
    except Exception:
        return None


def _to_int(val):
    try:
        return int(val)
    except Exception:
        return None


def _serving_helpers():
    # Best-effort cross-check using the dedicated serving-* helpers. These can
    # fill gaps if the serving tuple in getCellInfo() is incomplete. All may
    # return -1 on failure, which we coerce to None.
    out = {"cid": None, "mcc": None, "mnc": None, "lac": None}
    if net is None:
        return out
    try:
        ci = net.getServingCi()
        if ci is not None and ci != -1:
            out["cid"] = _to_int(ci)
    except Exception:
        pass
    try:
        mcc = net.getServingMcc()
        if mcc is not None and mcc != -1:
            out["mcc"] = _mcc_hex_to_dec(mcc)
    except Exception:
        pass
    try:
        mnc = net.getServingMnc()
        if mnc is not None and mnc != -1:
            out["mnc"] = _to_int(mnc)
    except Exception:
        pass
    try:
        lac = net.getServingLac()
        if lac is not None and lac != -1:
            out["lac"] = _to_int(lac)
    except Exception:
        pass
    return out


def _read_cellinfo():
    # Returns the raw 3-tuple-of-lists (gsm, umts, lte) or None.
    # getCellInfo() blocks 3-5s and returns -1 on failure; retry with backoff.
    if net is None:
        _log("net module unavailable")
        return None
    attempt = 0
    while attempt < CELLINFO_RETRY:
        attempt += 1
        try:
            info = net.getCellInfo()
            if info and info != -1:
                return info
            _log("getCellInfo empty/failed attempt " + str(attempt))
        except Exception as e:
            _log("getCellInfo exc attempt " + str(attempt) + ": " + repr(e))
        utime.sleep_ms(CELLINFO_BACKOFF_MS)
    return None


def _parse_lte_cell(tup, is_serving):
    # Convert one LTE tuple into a normalized dict. TAC is the LTE equivalent of
    # LAC for OpenCelliD lookups, so we expose it as both "tac" and "lac".
    try:
        mcc = _mcc_hex_to_dec(tup[LTE_MCC])
        mnc = _to_int(tup[LTE_MNC])
        cid = _to_int(tup[LTE_CID])
        tac = _to_int(tup[LTE_TAC])
        cell = {
            "radio": "LTE",
            "serving": bool(is_serving),
            "mcc": mcc,
            "mnc": mnc,
            "cid": cid,
            "tac": tac,
            "lac": tac,          # alias: OpenCelliD "area" column == TAC for LTE
            "pci": _to_int(tup[LTE_PCI]),
            "earfcn": _to_int(tup[LTE_EARFCN]),
            "rsrp": _to_int(tup[LTE_RSSI]),   # field is RSRP on EC800M
            "rsrq": _to_int(tup[LTE_RSRQ]),
            "sinr": _to_int(tup[LTE_SINR]),
        }
        return cell
    except Exception as e:
        _log("parse lte err: " + repr(e))
        return None


def _device_id():
    if modem is None:
        return "unknown"
    try:
        imei = modem.getDevImei()
        if imei:
            return str(imei)
    except Exception:
        pass
    return "unknown"


def build_cell_payload():
    # Build the ujson-serializable LBS payload:
    #   {
    #     "v": 1, "type": "cell", "ts": <ms>, "device_id": "<imei>",
    #     "radio": "LTE",
    #     "serving": {mcc,mnc,lac,tac,cid,rsrp,...},   # flag==0 cell
    #     "neighbors": [ {mcc,mnc,cid,pci,rsrp,...}, ... ]   # up to MAX_NEIGHBORS
    #   }
    # Returns None if no usable serving cell could be read.
    info = _read_cellinfo()
    serving = None
    neighbors = []

    if info is not None:
        # info == (gsm_list, umts_list, lte_list); we prioritize LTE.
        lte_list = None
        try:
            lte_list = info[2]
        except Exception:
            lte_list = None
        if lte_list:
            for tup in lte_list:
                try:
                    flag = tup[LTE_FLAG]
                except Exception:
                    continue
                is_serving = (flag == 0)
                cell = _parse_lte_cell(tup, is_serving)
                if cell is None:
                    continue
                if is_serving and serving is None:
                    serving = cell
                elif len(neighbors) < MAX_NEIGHBORS:
                    neighbors.append(cell)

    # Fallback / gap-fill from the dedicated serving-* helpers.
    helpers = _serving_helpers()
    if serving is None and helpers["cid"] is not None and helpers["mcc"] is not None:
        serving = {
            "radio": "LTE",
            "serving": True,
            "mcc": helpers["mcc"],
            "mnc": helpers["mnc"],
            "cid": helpers["cid"],
            "tac": helpers["lac"],
            "lac": helpers["lac"],
            "pci": None,
            "earfcn": None,
            "rsrp": None,
            "rsrq": None,
            "sinr": None,
        }
    elif serving is not None:
        # gap-fill any missing serving fields from helpers
        if serving.get("mcc") is None:
            serving["mcc"] = helpers["mcc"]
        if serving.get("mnc") is None:
            serving["mnc"] = helpers["mnc"]
        if serving.get("cid") is None:
            serving["cid"] = helpers["cid"]
        if serving.get("lac") is None:
            serving["lac"] = helpers["lac"]
            serving["tac"] = helpers["lac"]

    if serving is None or serving.get("mcc") is None or serving.get("cid") is None:
        _log("no usable serving cell; cannot build payload")
        return None

    payload = {
        "v": 1,
        "type": "cell",
        "ts": utime.ticks_ms(),
        "device_id": _device_id(),
        "radio": "LTE",
        "serving": serving,
        "neighbors": neighbors,
    }
    return payload


# ---------------------------------------------------------------------------
# Delivery option A (RECOMMENDED, simplest): attach to the existing WS hello.
# ---------------------------------------------------------------------------
def attach_to_hello(hello_dict):
    # Mutates and returns the hello dict that usr.protocol.WebSocketClient.hello()
    # already sends, adding a "location" block. No extra round-trip, no new
    # socket. In code/xz/deploy/protocol.py WebSocketClient.hello(), change:
    #
    #     req = JsonMessage({ ... existing hello ... })
    #     attach_to_hello(req.kwargs)        # <-- add this one line
    #     self.send(req.to_bytes())
    #
    # Server-side handleHelloMessage() stashes msg_json["location"] onto conn
    # (see README for the 3-line server patch); get_weather reads it first.
    try:
        payload = build_cell_payload()
        if payload is not None:
            hello_dict["location"] = payload
    except Exception as e:
        _log("attach_to_hello err: " + repr(e))
    return hello_dict


# ---------------------------------------------------------------------------
# Delivery option B (fallback): out-of-band HTTP POST to a server /lbs endpoint.
# ---------------------------------------------------------------------------
def report_via_http(url, extra=None):
    # POST the cell payload as JSON to `url`. Returns True on a 2xx response.
    # Uses QuecPython's `request` module if available, else a minimal usocket
    # POST. Retries with backoff. `extra` merges extra keys (e.g. a shared
    # token) into the JSON body.
    payload = build_cell_payload()
    if payload is None:
        return False
    if extra:
        try:
            for k in extra:
                payload[k] = extra[k]
        except Exception:
            pass
    body = ujson.dumps(payload)

    attempt = 0
    while attempt < HTTP_RETRY:
        attempt += 1
        try:
            if qpy_request is not None:
                resp = qpy_request.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    data=body,
                )
                code = getattr(resp, "status_code", None)
                try:
                    resp.close()
                except Exception:
                    pass
                if code is not None and 200 <= code < 300:
                    _log("http post ok " + str(code))
                    return True
                _log("http post bad status " + str(code))
            else:
                ok = _raw_http_post(url, body)
                if ok:
                    return True
        except Exception as e:
            _log("http post exc attempt " + str(attempt) + ": " + repr(e))
        utime.sleep_ms(HTTP_BACKOFF_MS)
    return False


def _raw_http_post(url, body):
    # Minimal HTTP/1.1 POST over usocket for firmware without `request`.
    # Only supports plain http:// (LBS uplink to an internal endpoint).
    if usocket is None:
        return False
    try:
        scheme_sep = url.find("://")
        rest = url[scheme_sep + 3:] if scheme_sep != -1 else url
        slash = rest.find("/")
        hostport = rest[:slash] if slash != -1 else rest
        path = rest[slash:] if slash != -1 else "/"
        colon = hostport.find(":")
        if colon != -1:
            host = hostport[:colon]
            port = int(hostport[colon + 1:])
        else:
            host = hostport
            port = 80

        ai = usocket.getaddrinfo(host, port)
        addr = ai[0][-1]
        s = usocket.socket(usocket.AF_INET, usocket.SOCK_STREAM)
        try:
            s.settimeout(HTTP_TIMEOUT_S)
        except Exception:
            pass
        s.connect(addr)
        req = (
            "POST " + path + " HTTP/1.1\r\n"
            "Host: " + host + "\r\n"
            "Content-Type: application/json\r\n"
            "Content-Length: " + str(len(body)) + "\r\n"
            "Connection: close\r\n\r\n"
        )
        s.send(req.encode("utf-8"))
        s.send(body.encode("utf-8") if hasattr(body, "encode") else body)
        resp = b""
        while True:
            try:
                chunk = s.recv(256)
            except Exception:
                break
            if not chunk:
                break
            resp += chunk
            if len(resp) > 256:
                break
        s.close()
        first = resp.split(b"\r\n")[0] if resp else b""
        ok = (b" 200 " in first) or (b" 201 " in first) or (b" 204 " in first)
        _log("raw http resp: " + str(first))
        return ok
    except Exception as e:
        _log("raw http post err: " + repr(e))
        return False


# ---- standalone smoke test (run on-device REPL) -----------------------------
if __name__ == "__main__":
    p = build_cell_payload()
    if p is None:
        _log("no payload (no signal / no serving cell)")
    else:
        _log("payload: " + ujson.dumps(p))
