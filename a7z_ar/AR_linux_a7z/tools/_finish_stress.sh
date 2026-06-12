#!/bin/bash
# Run inside WSL. Waits for stress test to finish, pulls CSV, generates plot.
set -u
HOST="${HOST:-radxa@192.168.3.203}"
PASS="${PASS:-radxa}"
WAIT="${WAIT:-1230}"   # 20m + 30s buffer
OUT_CSV=/mnt/e/2026socgit/a7z_ar/AR_linux_a7z/tools/thermal_load.csv
OUT_PNG=/mnt/e/2026socgit/a7z_ar/AR_linux_a7z/tools/thermal_load.png

echo "[finish] sleeping $WAIT s..."
sleep "$WAIT"

REMOTE_CSV=$(sshpass -p "$PASS" ssh -o StrictHostKeyChecking=no "$HOST" "ls -t /tmp/thermal_*.csv | head -1")
echo "[finish] remote csv = $REMOTE_CSV"

sshpass -p "$PASS" scp -o StrictHostKeyChecking=no "$HOST:$REMOTE_CSV" "$OUT_CSV"
LINES=$(wc -l < "$OUT_CSV")
echo "[finish] pulled $LINES lines -> $OUT_CSV"

sshpass -p "$PASS" ssh -o StrictHostKeyChecking=no "$HOST" "pgrep -af sha256sum | head -3; echo ---; pgrep -af run_stress | head -3" || true

python3 - <<PY
import csv
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "matplotlib", "--quiet"])
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

path = "$OUT_CSV"
rows = list(csv.DictReader(open(path)))
if not rows:
    print("[plot] empty csv")
    raise SystemExit(0)

t0 = float(rows[0]["ts"])
t  = [(float(r["ts"]) - t0) / 60.0 for r in rows]
def col(name, div=1000.0):
    return [float(r[name]) / div for r in rows]

cpul = col("cpul"); cpub = col("cpub")
gpu  = col("gpu");  npu  = col("npu")
ddr  = col("ddr");  skin = col("skin")
fb   = [float(r["freq_b_khz"])/1000.0 for r in rows]
fl   = [float(r["freq_l_khz"])/1000.0 for r in rows]
load = [float(r["load1"]) for r in rows]

fig, axes = plt.subplots(3, 1, figsize=(14, 10), sharex=True)

ax = axes[0]
ax.plot(t, cpub, label=f"CPU big (A76)  max={max(cpub):.1f}", color="#e94f4f")
ax.plot(t, cpul, label=f"CPU little (A55) max={max(cpul):.1f}", color="#ff8c42")
ax.plot(t, gpu,  label=f"GPU max={max(gpu):.1f}",  color="#3aa3ff")
ax.plot(t, npu,  label=f"NPU max={max(npu):.1f}",  color="#7bd87b")
ax.plot(t, ddr,  label=f"DDR max={max(ddr):.1f}",  color="#a67bd8")
ax.plot(t, skin, label=f"SKIN max={max(skin):.1f}", color="#888")
ax.set_ylabel("Temperature (°C)")
ax.set_title(f"A7Z 8-core stress (sha256sum) - {len(rows)}s, {len(rows)/60:.1f} min")
ax.grid(alpha=0.3); ax.legend(ncol=3, fontsize=9, loc="lower right")

ax = axes[1]
ax.plot(t, fb, label=f"CPU big freq (MHz) max={max(fb):.0f}", color="#e94f4f")
ax.plot(t, fl, label=f"CPU little freq (MHz) max={max(fl):.0f}", color="#ff8c42")
ax.set_ylabel("Frequency (MHz)")
ax.grid(alpha=0.3); ax.legend(loc="lower right")

ax = axes[2]
ax.plot(t, load, label=f"loadavg-1 max={max(load):.2f}", color="#444")
ax.axhline(8.0, ls="--", color="#aaa", alpha=0.6, label="8 cores")
ax.set_ylabel("Load avg (1 min)")
ax.set_xlabel("Elapsed (min)")
ax.grid(alpha=0.3); ax.legend(loc="lower right")

plt.tight_layout()
plt.savefig("$OUT_PNG", dpi=110)
print(f"[plot] saved -> $OUT_PNG")
print(f"[summary] duration={t[-1]:.2f} min  cpub_max={max(cpub):.1f}C  cpul_max={max(cpul):.1f}C  gpu_max={max(gpu):.1f}C  ddr_max={max(ddr):.1f}C  skin_max={max(skin):.1f}C  load_max={max(load):.2f}  freq_b_max={max(fb):.0f}MHz  freq_l_max={max(fl):.0f}MHz")
PY

echo "[finish] DONE"
