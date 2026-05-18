"""Pull all /usr files off the device via REPL into backup_usr/.

Reuses the skill's repl_send_lines helper for the PowerShell-based serial bridge.
Reads every file in chunk-sized windows, hex-encodes on device, parses locally.
"""

import os
import re
import sys
import time
from pathlib import Path

SKILL = Path(r"C:/Users/Neko/.claude/skills/quecpython-dev-skill/scripts")
sys.path.insert(0, str(SKILL))
from qpy_device_fs_cli import repl_send_lines  # type: ignore

PORT = "COM21"
BAUD = 115200
REMOTE_DIR = "/usr"
BACKUP = Path(r"E:/2026socchina/800M/code/backup_usr")
BACKUP.mkdir(parents=True, exist_ok=True)

# One-window chunk size (bytes). Keep small so each REPL round-trip fits.
WINDOW = 2048
HEX_LINE = 256   # bytes per printed hex line inside the window


def list_usr():
    code = (
        "def _qls(p):\n"
        " out=[]\n"
        " for e in uos.ilistdir(p):\n"
        "  out.append({'n':e[0],'t':e[1],'s':e[3]})\n"
        " return out\n"
    )
    lines = [
        "import uos,ujson",
        "_code=%r" % code,
        "exec(_code)",
        "print('::LS_BEGIN::'+ujson.dumps(_qls('%s'))+'::LS_END::')" % REMOTE_DIR,
    ]
    raw = repl_send_lines(PORT, BAUD, lines, timeout=20, line_delay_ms=50, settle_ms=1500)
    m = re.search(r"::LS_BEGIN::(\[.*?\])::LS_END::", raw, re.S)
    if not m:
        raise RuntimeError("ls failed: %s" % raw[-500:])
    import json
    body = m.group(1).replace("<CR><LF>", "").replace("<CR>", "").replace("<LF>", "")
    entries = json.loads(body)
    return [(e["n"], e["s"]) for e in entries if e["t"] != 16384]


def pull_window(remote_path, offset, length):
    code = (
        "def _qpull(p,o,n,hx):\n"
        " f=open(p,'rb')\n"
        " f.seek(o)\n"
        " b=f.read(n)\n"
        " f.close()\n"
        " for i in range(0,len(b),hx):\n"
        "  print('::H::'+ubinascii.hexlify(b[i:i+hx]).decode())\n"
        " print('::E::%d' % len(b))\n"
    )
    lines = [
        "import ubinascii",
        "_code=%r" % code,
        "exec(_code)",
        "_qpull('%s',%d,%d,%d)" % (remote_path, offset, length, HEX_LINE),
    ]
    timeout = 20 + length // 1024
    raw = repl_send_lines(PORT, BAUD, lines, timeout=timeout, line_delay_ms=40, settle_ms=1500)
    hexes = re.findall(r"::H::([0-9a-f]+)", raw)
    m = re.search(r"::E::(\d+)", raw)
    if not m:
        raise RuntimeError("pull window failed: %s" % raw[-400:])
    data = b"".join(bytes.fromhex(h) for h in hexes)
    claimed = int(m.group(1))
    if len(data) != claimed:
        raise RuntimeError("window size mismatch: got %d parsed vs %d claimed" % (len(data), claimed))
    return data


def pull_file(name, size):
    remote = REMOTE_DIR + "/" + name
    local = BACKUP / name
    print("  %-40s  %7d B" % (name, size), end=" ")
    if size == 0:
        local.write_bytes(b"")
        print("ok (empty)")
        return
    buf = bytearray()
    offset = 0
    while offset < size:
        need = min(WINDOW, size - offset)
        for attempt in range(3):
            try:
                chunk = pull_window(remote, offset, need)
                break
            except Exception as e:
                if attempt == 2:
                    raise
                print("\n   retry %d: %r" % (attempt + 1, e))
                time.sleep(0.8)
        buf.extend(chunk)
        offset += len(chunk)
        if len(chunk) < need:
            break
    if len(buf) != size:
        print("size mismatch: got %d expected %d" % (len(buf), size))
    local.write_bytes(bytes(buf))
    print("ok")


def main():
    print("listing %s ..." % REMOTE_DIR)
    files = list_usr()
    files.sort()
    total = sum(s for _, s in files)
    print("files:", len(files), "total:", total, "bytes")
    print("backup dir:", BACKUP)
    print()
    for name, size in files:
        pull_file(name, size)
    print()
    print("done.")


if __name__ == "__main__":
    main()
