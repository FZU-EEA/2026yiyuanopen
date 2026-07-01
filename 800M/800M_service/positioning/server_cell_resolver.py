"""server_cell_resolver.py — cell-tower -> (lat, lon, accuracy) resolver.

Server-side (CPython) companion to device_cell_report.py. Given a serving cell
{mcc, mnc, lac/tac, cid} it returns (lat, lon, accuracy_m) so the xiaozhi-server
weather plugin can locate an EC800M-CN-LE device that has no GNSS.

PRIMARY backend  : self-hosted OpenCelliD CSV dump, loaded into a local SQLite
                   DB (built once via build_sqlite_from_csv()). Fully offline /
                   no API key at query time. This is the recommended path.
FALLBACK backend : OpenCelliD / Unwired Labs online JSON API (needs a free
                   token, configured via the `config` dict). Used only when the
                   local DB misses the cell or is absent.

WHY NOT GNSS / QuecLocator:
  - EC800M-CN-LE has no GNSS hardware (only the -GA variant ships GNSS).
  - Quectel's QuecLocator (cellLocator.getLocation) does not list EC800M among
    its supported models. So device-side self-location is impossible; the cell
    list must be resolved server-side. See positioning/README.md.

INTEGRATION WITH get_weather.py:
  get_weather._resolve_location(conn, ...) currently resolves a city from the
  client IP via core.utils.util.get_ip_info + CacheType.IP_INFO cache. This
  module plugs in *ahead* of the IP path:

      from plugins_func.functions import server_cell_resolver as lbs
      # conn.cell_location was stashed from the device hello "location" block
      cell = (conn.cell_location or {}).get("serving")
      fix = lbs.resolve_cell(cell, conn.config)        # (lat, lon, acc) | None
      if fix:
          city = lbs.reverse_geocode_city(fix[0], fix[1], conn.config)
          if city:
              return city   # feeds wttr.in exactly like the IP-derived city

  A drop-in `resolve_location_for_weather(conn, config)` is provided that
  returns a city string ready to hand to wttr.in, or None to fall through to the
  existing IP logic. See README for the ~10-line get_weather.py patch.

This module has NO hard dependency on the xiaozhi-server package; it can be unit
-tested standalone. Network/DB calls are guarded with timeouts + exceptions.
"""

import os
import csv
import math
import json
import time
import sqlite3
import logging

try:
    import requests
except Exception:  # requests should exist on the server; degrade gracefully
    requests = None

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Configuration keys (read from conn.config["plugins"]["cell_locator"] or a
# plain dict). All optional; sensible defaults below.
#   db_path                  : path to the prebuilt SQLite cell DB
#   csv_path                 : path to a raw OpenCelliD CSV dump (for building)
#   online_fallback          : "opencellid" | "unwired" | None
#   opencellid_token         : free API token for unwired/opencellid online API
#   online_url               : override endpoint
#   reverse_geocode          : True/False (use online reverse geocoding for city)
# --------------------------------------------------------------------------
DEFAULT_DB_PATH = os.path.join(os.path.dirname(__file__), "cells.sqlite")
OPENCELLID_ONLINE_URL = "https://opencellid.org/cell/get"
UNWIRED_ONLINE_URL = "https://us1.unwiredlabs.com/v2/process.php"
AMAP_REGEO_URL = "https://restapi.amap.com/v3/geocode/regeo"
AMAP_IP_URL = "https://restapi.amap.com/v3/ip"
HTTP_TIMEOUT = 8

# In-process connection cache (SQLite handles are cheap but reuse helps).
_DB_CONN = None
_DB_PATH_USED = None


# ==========================================================================
# 1. Local OpenCelliD SQLite dump  (PRIMARY)
# ==========================================================================
def build_sqlite_from_csv(csv_path, db_path=DEFAULT_DB_PATH, radio_filter=None):
    """Build/refresh the local SQLite cell DB from an OpenCelliD CSV dump.

    OpenCelliD CSV columns (header order, standard dump):
        radio, mcc, net(=mnc), area(=lac/tac), cell(=cid), unit, lon, lat,
        range, samples, changeable, created, updated, averageSignal

    Run this ONCE (or whenever you refresh the dump):
        python -c "import server_cell_resolver as r; \\
                   r.build_sqlite_from_csv('cell_towers.csv')"

    radio_filter: optional iterable like ("LTE","UMTS","GSM") to shrink the DB.
    Returns the row count inserted.
    """
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("DROP TABLE IF EXISTS cells")
        cur.execute(
            "CREATE TABLE cells ("
            " mcc INTEGER, mnc INTEGER, area INTEGER, cell INTEGER,"
            " lon REAL, lat REAL, range INTEGER, radio TEXT)"
        )
        rows = 0
        radio_set = set(radio_filter) if radio_filter else None
        with open(csv_path, "r", newline="", encoding="utf-8") as fh:
            reader = csv.reader(fh)
            header = next(reader, None)
            # be tolerant of header presence / column naming
            idx = _csv_index_map(header)
            batch = []
            for row in reader:
                try:
                    radio = row[idx["radio"]]
                    if radio_set is not None and radio not in radio_set:
                        continue
                    rec = (
                        int(row[idx["mcc"]]),
                        int(row[idx["net"]]),
                        int(row[idx["area"]]),
                        int(row[idx["cell"]]),
                        float(row[idx["lon"]]),
                        float(row[idx["lat"]]),
                        int(float(row[idx["range"]] or 0)),
                        radio,
                    )
                except Exception:
                    continue
                batch.append(rec)
                if len(batch) >= 50000:
                    cur.executemany(
                        "INSERT INTO cells VALUES (?,?,?,?,?,?,?,?)", batch
                    )
                    rows += len(batch)
                    batch = []
            if batch:
                cur.executemany(
                    "INSERT INTO cells VALUES (?,?,?,?,?,?,?,?)", batch
                )
                rows += len(batch)
        cur.execute(
            "CREATE INDEX idx_cell ON cells (mcc, mnc, area, cell)"
        )
        conn.commit()
        logger.info("Built cell DB %s with %d rows", db_path, rows)
        return rows
    finally:
        conn.close()


def _csv_index_map(header):
    """Map OpenCelliD CSV columns to positions; fall back to standard order."""
    standard = ["radio", "mcc", "net", "area", "cell", "unit", "lon", "lat",
                "range", "samples", "changeable", "created", "updated",
                "averageSignal"]
    if header and "mcc" in [h.strip().lower() for h in header]:
        low = [h.strip().lower() for h in header]
        return {name: low.index(name) for name in
                ["radio", "mcc", "net", "area", "cell", "lon", "lat", "range"]
                if name in low}
    # No header (data row consumed) or unknown -> assume standard order.
    return {name: standard.index(name) for name in
            ["radio", "mcc", "net", "area", "cell", "lon", "lat", "range"]}


def _get_db(db_path):
    global _DB_CONN, _DB_PATH_USED
    if not db_path or not os.path.exists(db_path):
        return None
    if _DB_CONN is not None and _DB_PATH_USED == db_path:
        return _DB_CONN
    try:
        _DB_CONN = sqlite3.connect(db_path, check_same_thread=False)
        _DB_PATH_USED = db_path
        return _DB_CONN
    except Exception as e:
        logger.warning("cell DB open failed (%s): %s", db_path, e)
        return None


def lookup_local(mcc, mnc, area, cell, db_path=DEFAULT_DB_PATH):
    """Exact-match lookup in the local OpenCelliD SQLite DB.

    Returns (lat, lon, accuracy_m) or None. accuracy_m comes from the cell's
    `range` column (clamped to a sane floor) when present.
    """
    db = _get_db(db_path)
    if db is None:
        return None
    try:
        cur = db.cursor()
        cur.execute(
            "SELECT lat, lon, range FROM cells "
            "WHERE mcc=? AND mnc=? AND area=? AND cell=? LIMIT 1",
            (int(mcc), int(mnc), int(area), int(cell)),
        )
        row = cur.fetchone()
        if not row:
            return None
        lat, lon, rng = row[0], row[1], row[2]
        acc = max(int(rng or 0), 300)  # OpenCelliD range is optimistic; floor 300m
        return (float(lat), float(lon), float(acc))
    except Exception as e:
        logger.warning("local cell lookup error: %s", e)
        return None


# ==========================================================================
# 2. Online API fallback  (OpenCelliD / Unwired Labs)  — needs a free token
# ==========================================================================
def lookup_online(mcc, mnc, area, cell, config):
    """Resolve via an online API when the local DB misses. Returns tuple|None.

    config keys: online_fallback ("opencellid"|"unwired"), opencellid_token,
    online_url (optional override).
    """
    if requests is None:
        return None
    backend = (config or {}).get("online_fallback")
    token = (config or {}).get("opencellid_token")
    if not backend or not token:
        return None
    try:
        if backend == "unwired":
            url = (config or {}).get("online_url") or UNWIRED_ONLINE_URL
            body = {
                "token": token,
                "radio": "lte",
                "mcc": int(mcc),
                "mnc": int(mnc),
                "cells": [{"lac": int(area), "cid": int(cell)}],
                "address": 0,
            }
            r = requests.post(url, json=body, timeout=HTTP_TIMEOUT)
            d = r.json()
            if d.get("status") == "ok":
                return (float(d["lat"]), float(d["lon"]),
                        float(d.get("accuracy", 1000)))
            return None
        # default: opencellid GET endpoint
        url = (config or {}).get("online_url") or OPENCELLID_ONLINE_URL
        params = {
            "key": token,
            "mcc": int(mcc),
            "mnc": int(mnc),
            "lac": int(area),
            "cellid": int(cell),
            "format": "json",
        }
        r = requests.get(url, params=params, timeout=HTTP_TIMEOUT)
        d = r.json()
        if "lat" in d and "lon" in d:
            return (float(d["lat"]), float(d["lon"]),
                    float(d.get("range", 1000)))
        return None
    except Exception as e:
        logger.warning("online cell lookup error: %s", e)
        return None


# ==========================================================================
# 3. Public resolve entrypoints
# ==========================================================================
def _cfg(config):
    """Accept either a raw cell_locator dict or a full conn.config."""
    if not config:
        return {}
    if "plugins" in config and isinstance(config["plugins"], dict):
        return config["plugins"].get("cell_locator", {}) or {}
    return config


def resolve_cell(serving, config=None):
    """Resolve one serving-cell dict -> (lat, lon, accuracy_m) or None.

    `serving` is the dict produced by device_cell_report.build_cell_payload()
    under payload["serving"]: keys mcc, mnc, and (lac or tac), cid.
    Tries the local DB first, then the configured online fallback.
    """
    if not serving:
        return None
    cfg = _cfg(config)
    db_path = cfg.get("db_path", DEFAULT_DB_PATH)
    try:
        mcc = serving.get("mcc")
        mnc = serving.get("mnc")
        area = serving.get("lac")
        if area is None:
            area = serving.get("tac")
        cell = serving.get("cid")
    except AttributeError:
        return None
    if mcc is None or mnc is None or area is None or cell is None:
        logger.info("resolve_cell: incomplete cell %s", serving)
        return None

    fix = lookup_local(mcc, mnc, area, cell, db_path)
    if fix is not None:
        return fix
    return lookup_online(mcc, mnc, area, cell, cfg)


def reverse_geocode_city(lat, lon, config=None):
    """Best-effort lat/lon -> city name (Chinese) for the weather query.

    Default uses the free Nominatim (OpenStreetMap) reverse endpoint with a
    zh-CN Accept-Language so wttr.in gets a recognizable city. Returns a string
    or None. Disable by setting reverse_geocode=False (then the caller can pass
    "lat,lon" straight to wttr.in, which it also accepts).
    """
    cfg = _cfg(config)
    if cfg.get("reverse_geocode") is False or requests is None:
        return None
    try:
        url = "https://nominatim.openstreetmap.org/reverse"
        params = {"lat": lat, "lon": lon, "format": "json", "zoom": 10,
                  "accept-language": "zh-CN"}
        headers = {"User-Agent": "xiaozhi-cell-locator/1.0"}
        r = requests.get(url, params=params, headers=headers,
                         timeout=HTTP_TIMEOUT)
        d = r.json()
        addr = d.get("address", {}) or {}
        for k in ("city", "town", "county", "state", "municipality"):
            if addr.get(k):
                return addr[k]
        return None
    except Exception as e:
        logger.warning("reverse geocode error: %s", e)
        return None


def amap_reverse_city(lat, lon, key):
    """高德逆地理编码：坐标 -> 中文城市名（替代国内连不上的 Nominatim）。"""
    if not key or requests is None:
        return None
    try:
        r = requests.get(AMAP_REGEO_URL,
                         params={"key": key, "location": "%.6f,%.6f" % (lon, lat)},
                         timeout=HTTP_TIMEOUT).json()
        if r.get("status") == "1":
            a = (r.get("regeocode") or {}).get("addressComponent", {}) or {}
            for k in ("city", "district", "province"):
                v = a.get(k)
                if isinstance(v, str) and v:
                    return v
    except Exception as e:
        logger.warning("amap regeo error: %s", e)
    return None


def amap_ip_location(ip, key):
    """高德 IP 定位：设备蜂窝 IP -> 国内城市（免企业认证，基础 Web 服务 key 即可）。"""
    if not ip or not key or requests is None:
        return None
    try:
        r = requests.get(AMAP_IP_URL, params={"key": key, "ip": ip},
                         timeout=HTTP_TIMEOUT).json()
        if r.get("status") == "1":
            for k in ("city", "province"):
                v = r.get(k)
                if isinstance(v, str) and v:
                    return v
    except Exception as e:
        logger.warning("amap ip error: %s", e)
    return None


def resolve_location_for_weather(conn, config=None):
    """get_weather._resolve_location() 的替代定位入口。

    顺序：① 设备上报的基站小区(OpenCelliD)->坐标->高德逆地理城市；
          ② 基站未命中->高德 IP 定位(设备蜂窝 IP)->国内城市。
    返回城市名 / "lat,lon" / None(交回原 IP 逻辑)。结果按 device_id 缓存。
    """
    cfg = config if config is not None else getattr(conn, "config", {})
    ccfg = _cfg(cfg)
    amap_key = ccfg.get("amap_key")
    device_id = getattr(conn, "device_id", None)

    cached = _cache_get_location(device_id) if device_id else None
    if cached:
        return cached

    result = None
    cell_block = getattr(conn, "cell_location", None)
    serving = cell_block.get("serving") if isinstance(cell_block, dict) else None
    if serving:
        fix = resolve_cell(serving, cfg)
        if fix is not None:
            lat, lon, _acc = fix
            city = (amap_reverse_city(lat, lon, amap_key) if amap_key
                    else reverse_geocode_city(lat, lon, cfg))
            result = city if city else ("%.5f,%.5f" % (lat, lon))

    if result is None and amap_key:
        result = amap_ip_location(getattr(conn, "client_ip", None), amap_key)

    if result and device_id:
        _cache_set_location(device_id, result)
    return result


# ---- optional xiaozhi-server cache bridge (lazy, soft-fail) ---------------
def _cache_get_location(key):
    if key is None:
        return None
    try:
        from core.utils.cache.manager import cache_manager, CacheType
        return cache_manager.get(CacheType.LOCATION, "cell_" + str(key))
    except Exception:
        return None


def _cache_set_location(key, value):
    if key is None or value is None:
        return
    try:
        from core.utils.cache.manager import cache_manager, CacheType
        cache_manager.set(CacheType.LOCATION, "cell_" + str(key), value)
    except Exception:
        pass


# ==========================================================================
# CLI smoke test:  python server_cell_resolver.py 460 0 12880 187055887
# ==========================================================================
if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 5:
        _mcc, _mnc, _area, _cid = (int(sys.argv[1]), int(sys.argv[2]),
                                   int(sys.argv[3]), int(sys.argv[4]))
        serving_demo = {"mcc": _mcc, "mnc": _mnc, "lac": _area, "cid": _cid}
        res = resolve_cell(serving_demo, {"db_path": DEFAULT_DB_PATH})
        print("resolve_cell ->", res)
        if res:
            print("city ->", reverse_geocode_city(res[0], res[1], {}))
    else:
        print("usage: server_cell_resolver.py <mcc> <mnc> <lac/tac> <cid>")
        print("  (build DB first: build_sqlite_from_csv('cell_towers.csv'))")
