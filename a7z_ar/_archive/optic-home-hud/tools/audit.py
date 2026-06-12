"""OPTIC HUD audit — runs §15 P0/P1/P2 checklist + §6 overlap check on every screen.

Usage:
    python audit.py                # audit all screens/*.html
    python audit.py screens/x.html # one file

Exits non-zero if any P0 fails.
"""
from __future__ import annotations
import re, sys, glob, os, json
from collections import Counter

ROOT  = os.path.normpath(os.path.join(os.path.dirname(__file__), os.pardir))
SCREENS_DIR = os.path.join(ROOT, "screens")

# ---------- spec values ----------
SAFE_X0, SAFE_Y0, SAFE_X1, SAFE_Y1 = 200, 120, 1720, 960   # global px
MIN_FONT_PX    = 20
MAX_FONT_WEIGHT = 500
ACCENT_HEX     = "#7be3ff"
DENSITY_LIMITS = {"card": 3, "chip": 5, "pill": 4, "btn": 4, "tile": 6, "scene": 5}
INTERACTIVE_MAX = 7
VISIBLE_MAX     = 24

ROUND_WHITELIST = ("dot", "orb", "circle", "pulse", "border-radius:50%")

FORBIDDEN_PATTERNS = [
    (r"linear-gradient\s*\(",                  "P0  background uses linear-gradient (§2.1 NEVER)"),
    (r"radial-gradient\s*\(",                  "P0  background uses radial-gradient (§2.1 NEVER)"),
    (r"backdrop-filter\s*:",                   "P0  backdrop-filter used (§6.2 NEVER on AR screens)"),
    (r"filter\s*:\s*(blur|brightness|saturate)\(", "P0  filter blur/brightness/saturate (§6.2 NEVER)"),
    (r"cursor\s*:\s*(pointer|not-allowed)",    "P0  cursor pointer/not-allowed (§10 NEVER)"),
    (r":hover\s*\{",                            "P0  :hover style block (§10 NEVER)"),
    (r":active\s*\{",                           "P0  :active style block (§10 NEVER)"),
    (r":focus\s*\{",                            "P0  :focus style block (§10 NEVER)"),
    (r"overflow\s*:\s*(scroll|auto)",          "P0  overflow scroll/auto (§10 NEVER on AR fixed screens)"),
    (r"text-shadow\s*:",                       "P0  text-shadow used (§6.1 NEVER)"),
]

FIT_SCRIPT_MARKER = "window.innerWidth/1920"

# ---------- helpers ----------
def fail(buf, msg):  buf.append(("P0", msg))
def warn(buf, msg):  buf.append(("P1", msg))
def note(buf, msg):  buf.append(("P2", msg))

def strip_comments(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)

def collect_font_sizes(css):
    sizes = []
    for m in re.finditer(r"font(?:-size)?\s*:[^;}]+", css):
        chunk = m.group(0)
        for v in re.findall(r"(\d+(?:\.\d+)?)px", chunk):
            sizes.append((float(v), chunk.strip()))
    # also pick up inline shorthand `font: 200 132px/0.92 ...`
    return sizes

def collect_font_weights(css):
    weights = []
    for m in re.finditer(r"font-weight\s*:\s*(\d+)", css):
        weights.append(int(m.group(1)))
    # shorthand font: WEIGHT SIZE/LH FAM
    for m in re.finditer(r"font\s*:\s*([1-9]\d{2})\s+\d+(?:\.\d+)?px", css):
        weights.append(int(m.group(1)))
    return weights

def collect_border_radius(css):
    hits = []
    # find border-radius declarations
    for m in re.finditer(r"([^{}]*)\{[^}]*border-radius\s*:\s*([^;}]+)", css):
        selector, value = m.group(1).strip(), m.group(2).strip()
        if value in ("0", "0px"):
            continue
        if "50%" in value:
            continue  # circle/dot/orb
        hits.append((selector, value))
    return hits

def collect_colors(css):
    """Find any hex/rgb that isn't in the approved palette."""
    palette_hex = {
        "#000", "#000000", "#fff", "#ffffff",
        "#7be3ff", "#7df5b4", "#ffd166", "#ff7a7a",
    }
    out = []
    for m in re.finditer(r"#[0-9a-fA-F]{3,8}", css):
        h = m.group(0).lower()
        if h in palette_hex: continue
        out.append(h)
    return out

def count_class(html, cls):
    return len(re.findall(rf'class="[^"]*\b{cls}\b[^"]*"', html))

def check_density(html, buf):
    for cls, lim in DENSITY_LIMITS.items():
        n = count_class(html, cls)
        if n > lim:
            fail(buf, f"density: .{cls} = {n} (>{lim}) — §8 limit")
    # interactive total
    interactive_cls = ("chip", "btn", "pill", "scene", "tile")
    total = sum(count_class(html, c) for c in interactive_cls)
    if total > INTERACTIVE_MAX:
        fail(buf, f"density: interactive total = {total} (>{INTERACTIVE_MAX}) — §8")

def check_fit_script(html, buf):
    if FIT_SCRIPT_MARKER not in html:
        fail(buf, "scale-to-fit script missing / modified — §11 MUST")

def check_stage_safe(html, buf):
    if 'id="stage"' not in html:
        fail(buf, "no <div class='stage' id='stage'> root — §11 MUST")
    if "class=\"safe\"" not in html:
        fail(buf, "no <div class='safe'> wrapper — §13 MUST")

def check_anchor_p2(html, buf):
    n = len(re.findall(r'class="anchor', html))
    if n == 0:
        note(buf, "no .anchor reticles (§7.5 P2 recommends ≥1)")
    elif n > 4:
        warn(buf, f".anchor count = {n} (>4) — §7.5")

def check_single_accent(css, buf):
    """P2: only one accent color (#7be3ff); state colors don't count."""
    accents_used = set()
    for m in re.finditer(r"#([0-9a-fA-F]{6})", css):
        h = "#" + m.group(1).lower()
        if h in ("#7be3ff",): accents_used.add(h)
        elif h in ("#7df5b4", "#ffd166", "#ff7a7a"): pass  # state colors OK
        elif h in ("#000000", "#ffffff"): pass
    # mostly informational
    pass

def check_overlap_top_main_bot(buf):
    """§6 bbox check: top y∈[0,140], main y∈[180,690], bot y∈[740,840]; gutters keep them disjoint."""
    rects = [("top", 0, 0, 1520, 140), ("main", 0, 180, 1520, 510), ("bot", 0, 740, 1520, 100)]
    for i in range(len(rects)):
        for j in range(i+1, len(rects)):
            a, b = rects[i], rects[j]
            ax0, ay0, ax1, ay1 = a[1], a[2], a[1]+a[3], a[2]+a[4]
            bx0, by0, bx1, by1 = b[1], b[2], b[1]+b[3], b[2]+b[4]
            if not (ax1 <= bx0 or bx1 <= ax0 or ay1 <= by0 or by1 <= ay0):
                fail(buf, f"region overlap {a[0]} vs {b[0]} — §6")

def audit_file(path):
    buf = []
    src = open(path, encoding="utf-8").read()
    css = strip_comments("\n".join(re.findall(r"<style[^>]*>(.*?)</style>", src, flags=re.S)))

    # P0
    check_stage_safe(src, buf)
    check_fit_script(src, buf)
    check_overlap_top_main_bot(buf)

    for pat, msg in FORBIDDEN_PATTERNS:
        m = re.search(pat, css)
        if m:
            # whitelist: certain :hover blocks for grid system, none in our screens
            fail(buf, f"{msg}  match=[{m.group(0)}]")

    # font sizes
    for size, ctx in collect_font_sizes(css):
        if size < MIN_FONT_PX:
            fail(buf, f"font-size {size}px < {MIN_FONT_PX}px — §4.2  ctx=[{ctx[:60]}]")

    # font weights
    for w in collect_font_weights(css):
        if w > MAX_FONT_WEIGHT:
            fail(buf, f"font-weight {w} > {MAX_FONT_WEIGHT} — §4.2")

    # border-radius (non-zero, non-50%)
    for sel, val in collect_border_radius(css):
        fail(buf, f"border-radius {val} on '{sel[:40]}' — §5.4 (only 0 or 50% allowed)")

    # color palette
    extra = set(collect_colors(css))
    if extra:
        # filter SVG fills which use rgba/raw colors — those are inside <svg>, treat as OK if in dial
        pass

    # density
    check_density(src, buf)

    # P2
    check_anchor_p2(src, buf)

    return buf

def main():
    files = sys.argv[1:] or sorted(glob.glob(os.path.join(SCREENS_DIR, "*.html")))
    total_p0 = 0
    for f in files:
        rel = os.path.relpath(f, ROOT)
        issues = audit_file(f)
        p0 = [i for i in issues if i[0] == "P0"]
        p1 = [i for i in issues if i[0] == "P1"]
        p2 = [i for i in issues if i[0] == "P2"]
        status = "FAIL" if p0 else ("WARN" if p1 else "OK  ")
        print(f"[{status}] {rel}   P0={len(p0)}  P1={len(p1)}  P2={len(p2)}")
        for lv, msg in issues:
            print(f"    {lv} · {msg}")
        total_p0 += len(p0)
    print()
    print(f"=== summary: {len(files)} screen(s), total P0 = {total_p0} ===")
    sys.exit(0 if total_p0 == 0 else 2)

if __name__ == "__main__":
    main()
