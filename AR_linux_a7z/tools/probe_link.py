"""Probe gateway board (qsm368zp 192.168.3.200) and AR board (a7z 192.168.3.203).

Reports backend process state, listen ports, existing API endpoints, systemd unit health,
ar-hud binary timestamp, BLE adapter info. Read-only — no changes.

Usage: python probe_link.py [gw|ar|all]   (default: all)
"""
import json
import sys
import socket
import paramiko

GW = dict(host="192.168.3.200", user="root", password="root", label="gateway-qsm368zp")
AR = dict(host="192.168.3.203", user="radxa", password="radxa", label="ar-radxa-a7z")


def ssh_run(c, cmd, timeout=20):
    stdin, stdout, stderr = c.exec_command(cmd, timeout=timeout, get_pty=False)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    rc = stdout.channel.recv_exit_status()
    return rc, out, err


def connect(target):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(target["host"], username=target["user"], password=target["password"],
              timeout=15, allow_agent=False, look_for_keys=False)
    return c


def report(target, sections):
    print(f"\n=========== {target['label']} ({target['host']}) ===========\n")
    for title, cmd in sections:
        print(f"--- {title} ---")
        print(f"$ {cmd}")
        try:
            rc, out, err = ssh_run(C, cmd, timeout=30)
            if out.strip():
                print(out.rstrip())
            if err.strip():
                print(f"[stderr] {err.rstrip()}")
            print(f"[rc={rc}]\n")
        except Exception as e:
            print(f"[EXC] {e}\n")


def probe_gateway():
    global C
    print(f"[*] connecting {GW['host']}")
    C = connect(GW)
    sections = [
        ("uname / distro", "uname -a; cat /etc/os-release 2>/dev/null | head -4"),
        ("listening tcp ports", "ss -tlnp 2>/dev/null | head -30 || netstat -tlnp 2>/dev/null | head -30"),
        ("python processes (backend candidate)", "ps -ef | grep -Ei 'python|uvicorn|fastapi|smart' | grep -v grep | head -20"),
        ("systemd services smart/backend", "systemctl list-units --type=service --no-pager 2>/dev/null | grep -Ei 'smart|backend|fast|api|bri' | head -10"),
        ("port 8765 reachable from itself", "curl -s -o /dev/null -w 'rc=%{http_code} size=%{size_download} time=%{time_total}\\n' http://127.0.0.1:8765/api/state || echo 'curl failed'"),
        ("port 8765 from LAN (0.0.0.0?)", "ss -tlnp 2>/dev/null | grep 8765 || echo 'no 8765 listener'"),
        ("api state head", "curl -s http://127.0.0.1:8765/api/state 2>/dev/null | head -c 400 || echo 'no state'"),
        ("api state size", "curl -s http://127.0.0.1:8765/api/state 2>/dev/null | wc -c"),
        ("check for /api/ar/*", "for ep in snapshot ws control; do echo \"== /api/ar/$ep ==\"; curl -s -o /dev/null -w 'rc=%{http_code}\\n' http://127.0.0.1:8765/api/ar/$ep; done"),
        ("/api/ws upgrade attempt", "curl -s -i -N -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' http://127.0.0.1:8765/api/ws 2>&1 | head -10 &"),
        ("ble adapter", "bluetoothctl --version; hciconfig -a 2>/dev/null | head -15 || echo 'no hciconfig'"),
        ("nmcli", "nmcli -t -f DEVICE,STATE,CONNECTION dev 2>/dev/null | head -10 || echo 'no nmcli'"),
        ("backend src path candidates", "ls -la /opt/smart_home_slint 2>/dev/null | head; ls -la /opt 2>/dev/null | head; find / -maxdepth 5 -name 'main.py' -path '*backend*' 2>/dev/null | head -5; find / -maxdepth 6 -name 'main.py' -path '*fastapi*' 2>/dev/null | head -5"),
        ("disk free", "df -h / 2>/dev/null | head -3"),
    ]
    report(GW, sections)
    C.close()


def probe_ar():
    global C
    print(f"[*] connecting {AR['host']}")
    C = connect(AR)
    sections = [
        ("uname / distro", "uname -a; cat /etc/os-release 2>/dev/null | head -4"),
        ("ar-hud binary", "ls -la /usr/local/bin/ar-hud 2>/dev/null; file /usr/local/bin/ar-hud 2>/dev/null | head -3"),
        ("ar-hud.service status", "systemctl status ar-hud.service --no-pager 2>/dev/null | head -20"),
        ("ar-hud.service unit file", "cat /etc/systemd/system/ar-hud.service 2>/dev/null"),
        ("listening tcp ports", "ss -tlnp 2>/dev/null | head -15"),
        ("running gateway link?", "ps -ef | grep -Ei 'ar-hud|gateway' | grep -v grep | head -10"),
        ("ble adapter", "bluetoothctl --version 2>/dev/null; hciconfig -a 2>/dev/null | head -15"),
        ("nmcli wifi", "nmcli -t -f DEVICE,STATE,CONNECTION dev 2>/dev/null; nmcli -t -f SSID,SIGNAL,IN-USE dev wifi 2>/dev/null | head -8"),
        ("test ping to gateway 192.168.3.200", "ping -c 2 -W 1 192.168.3.200"),
        ("test http to gateway 8765 from AR", "curl -s -o /dev/null -w 'rc=%{http_code} size=%{size_download} time=%{time_total}\\n' http://192.168.3.200:8765/api/state --max-time 4 || echo 'gw 8765 unreachable from AR'"),
        ("disk free", "df -h / 2>/dev/null | head -3"),
    ]
    report(AR, sections)
    C.close()


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    if which in ("gw", "all"):
        try:
            probe_gateway()
        except Exception as e:
            print(f"[GW EXC] {e}")
    if which in ("ar", "all"):
        try:
            probe_ar()
        except Exception as e:
            print(f"[AR EXC] {e}")
