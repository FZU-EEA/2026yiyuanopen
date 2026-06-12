"""Fetch vector road network from OpenStreetMap (via Overpass API) and emit
a compact GeoJSON-like JSON for the ar-hud-slint vector map layer.

Uses the Clash proxy at 127.0.0.1:7890 (matches user's local egress).

Output schema (consumed by `src/vector_map.rs`):
    {
      "bbox":  [lat_min, lon_min, lat_max, lon_max],
      "roads":       [[[lat, lon], ...], ...],
      "water_edges": [[[lat, lon], ...], ...],
      "route":       [[lat, lon], ...]
    }

Then SFTPs the JSON to the board at /usr/share/ar-hud/roads.json (sudo write).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import requests
import paramiko

# Clash proxy
PROXIES = {
    "http":  "http://127.0.0.1:7890",
    "https": "http://127.0.0.1:7890",
}

# Match GPS sim WAYPOINTS in src/gps_sim.rs (厦门中山路一带).
WAYPOINTS = [
    (24.4519, 118.0820),
    (24.4515, 118.0840),
    (24.4510, 118.0855),
    (24.4505, 118.0870),
    (24.4498, 118.0888),
    (24.4485, 118.0905),
    (24.4475, 118.0920),
    (24.4470, 118.0938),
]

# ~0.5 km in lat ≈ 0.0045°, in lon at lat 24° ≈ 0.0049°.
MARGIN_LAT = 0.0050
MARGIN_LON = 0.0055

OUT_PATH = Path(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\xiamen_zhongshan.json")
REMOTE_PATH = "/usr/share/ar-hud/roads.json"

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "ar-hud/1.0 (radxa-cubie-a7z; vector-prefetch)"

HOST = "192.168.3.203"
USER = "radxa"
PASS = "radxa"


def compute_bbox():
    lats = [p[0] for p in WAYPOINTS]
    lons = [p[1] for p in WAYPOINTS]
    return (
        min(lats) - MARGIN_LAT,
        min(lons) - MARGIN_LON,
        max(lats) + MARGIN_LAT,
        max(lons) + MARGIN_LON,
    )


def build_query(bbox):
    lat_min, lon_min, lat_max, lon_max = bbox
    bbox_str = f"{lat_min:.6f},{lon_min:.6f},{lat_max:.6f},{lon_max:.6f}"
    return f"""
[out:json][timeout:60];
(
  way["highway"]({bbox_str});
  way["natural"="coastline"]({bbox_str});
  way["natural"="water"]({bbox_str});
  relation["natural"="water"]({bbox_str});
);
out geom;
""".strip()


def fetch_overpass(query: str) -> dict:
    print(f"[*] POST {OVERPASS_URL}")
    print(f"    query bytes: {len(query)}")
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
    }
    resp = requests.post(
        OVERPASS_URL,
        data={"data": query},
        headers=headers,
        proxies=PROXIES,
        timeout=90,
    )
    print(f"    status: {resp.status_code}, body: {len(resp.content)} bytes")
    resp.raise_for_status()
    return resp.json()


def classify(elements):
    roads = []
    water_edges = []
    for el in elements:
        if el.get("type") != "way":
            # `out geom;` on a relation flattens to its constituent ways, but
            # we also receive the relation header itself — skip non-way nodes.
            continue
        geom = el.get("geometry")
        if not geom:
            continue
        pts = [[round(p["lat"], 6), round(p["lon"], 6)] for p in geom]
        if len(pts) < 2:
            continue
        tags = el.get("tags", {})
        if "highway" in tags:
            roads.append(pts)
        elif tags.get("natural") in ("coastline", "water"):
            water_edges.append(pts)
    return roads, water_edges


def write_local(payload: dict, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))
    size = out_path.stat().st_size
    print(f"[+] wrote {out_path}  ({size:,} bytes)")
    return size


def push_to_board(local_path: Path):
    print(f"[*] connecting to {HOST} for SFTP push")
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    client.connect(HOST, username=USER, password=PASS)

    tmp = "/tmp/roads.json.new"
    print(f"[1/2] uploading -> {tmp}")
    sftp = client.open_sftp()
    sftp.put(str(local_path), tmp)
    sftp.close()

    print(f"[2/2] sudo install -> {REMOTE_PATH}")
    cmd = (
        f"echo {PASS} | sudo -S mkdir -p /usr/share/ar-hud && "
        f"echo {PASS} | sudo -S install -m 644 {tmp} {REMOTE_PATH} && "
        f"ls -l {REMOTE_PATH}"
    )
    stdin, stdout, stderr = client.exec_command(cmd)
    out = stdout.read().decode()
    err = stderr.read().decode()
    rc = stdout.channel.recv_exit_status()
    if out.strip():
        print(out.rstrip())
    if err.strip():
        print(f"  [stderr] {err.rstrip()}")
    client.close()
    if rc != 0:
        raise SystemExit(f"sudo install failed (rc={rc})")


def main():
    bbox = compute_bbox()
    print(f"[*] bbox lat[{bbox[0]:.6f},{bbox[2]:.6f}] lon[{bbox[1]:.6f},{bbox[3]:.6f}]")

    query = build_query(bbox)
    t0 = time.time()
    data = fetch_overpass(query)
    elapsed = time.time() - t0

    elements = data.get("elements", [])
    print(f"[*] overpass returned {len(elements)} elements in {elapsed:.1f}s")

    roads, water_edges = classify(elements)
    print(f"    roads: {len(roads)} ways, water_edges: {len(water_edges)} ways")

    if len(roads) == 0:
        raise SystemExit("ERROR: zero roads returned — check bbox / overpass health")

    payload = {
        "bbox": list(bbox),
        "roads": roads,
        "water_edges": water_edges,
        "route": [list(p) for p in WAYPOINTS],
    }
    write_local(payload, OUT_PATH)

    if "--no-push" not in sys.argv:
        push_to_board(OUT_PATH)
    else:
        print("[*] --no-push set, skipping SFTP")

    print("[done]")


if __name__ == "__main__":
    main()
