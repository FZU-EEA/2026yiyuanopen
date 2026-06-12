"""Decode mixed-encoding PowerShell log."""
import sys

path = sys.argv[1]
out = sys.argv[2] if len(sys.argv) > 2 else path + ".filtered.txt"

with open(path, "rb") as f:
    data = f.read()

# PowerShell *> writes UTF-16LE with BOM by default
candidates = ("utf-16-le", "utf-8")
best = None
best_score = -1
for enc in candidates:
    try:
        t = data.decode(enc, errors="replace")
    except Exception:
        continue
    score = sum(1 for ch in t if ch.isascii() and (ch.isalnum() or ch in " :.[]_-/"))
    if score > best_score:
        best_score = score
        best = (enc, t)

enc, text = best
lines = text.splitlines()
useful = [l for l in lines if "hdmi detect" not in l and l.strip()]

with open(out, "w", encoding="utf-8") as f:
    f.write(f"--- decoded as {enc}; non-HDMI lines: {len(useful)} ---\n")
    f.write("\n".join(useful))
print(f"decoded as {enc}; wrote {len(useful)} lines to {out}")
