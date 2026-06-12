"""Pick a long, contiguous road from fetched OSM data and emit it as
Rust WAYPOINTS literal so the GPS sim walks on a REAL road."""
import json, math
src = json.load(open(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\xiamen_zhongshan.json", encoding="utf-8"))
roads = src["roads"]
print(f"loaded {len(roads)} roads")

def length_m(pts):
    out = 0.0
    for i in range(len(pts)-1):
        a, b = pts[i], pts[i+1]
        dlat = math.radians(b[0]-a[0])
        dlon = math.radians(b[1]-a[1])
        clat = math.cos(math.radians(a[0]))
        out += math.hypot(dlat*6371000, dlon*6371000*clat)
    return out

# rank by length, prefer something ~600-1500m so the demo loop is reasonable
ranked = sorted(
    ((length_m(w), i, w) for i, w in enumerate(roads) if len(w) >= 4),
    key=lambda t: -t[0],
)
print("top 8 roads by length:")
for L, i, w in ranked[:8]:
    print(f"  #{i:3d} L={L:>6.0f}m pts={len(w)} mid={w[len(w)//2]}")

# pick the longest in 500-2000m window (long enough to feel like a route)
pick = next((t for t in ranked if 500 <= t[0] <= 2000), ranked[0])
L, idx, pts = pick
print(f"\npicked road #{idx} length={L:.0f}m, {len(pts)} points")

# emit Rust literal
print("\n--- waypoints for src/gps_sim.rs ---")
print("const WAYPOINTS: &[(f64, f64)] = &[")
# sample down to ~10 points if too long
if len(pts) > 12:
    step = max(1, len(pts) // 10)
    pts = pts[::step] + [pts[-1]]
for p in pts:
    print(f"    ({p[0]:.4f}, {p[1]:.4f}),")
print("];")

# also write JSON route so vector_map sees it pre-projected
src["route"] = [list(p) for p in pts]
json.dump(src, open(r"E:\2026socgit\a7z_ar\ar-hud-slint\assets\map\xiamen_zhongshan.json", "w", encoding="utf-8"),
          ensure_ascii=False)
print(f"\nupdated route in JSON ({len(pts)} pts)")
