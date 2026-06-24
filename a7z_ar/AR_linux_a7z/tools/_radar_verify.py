"""One-off: confirm new files present, then cargo test + cargo build on board."""
import sys, time
import paramiko

HOST, USER, PASS = "192.168.3.203", "radxa", "radxa"
ROOT = "/home/radxa/ar-hud-slint"

def ssh():
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(HOST, username=USER, password=PASS, timeout=20,
              allow_agent=False, look_for_keys=False)
    return c

def run(c, cmd, timeout=2400, tail=None):
    # NB: no shell pipe — capture cargo's REAL exit status via the channel.
    print(f"\n$ {cmd}", flush=True)
    chan = c.get_transport().open_session()
    chan.set_combine_stderr(True)
    chan.exec_command(cmd)
    t0 = time.time()
    buf = []
    while True:
        if chan.recv_ready():
            buf.append(chan.recv(65536).decode("utf-8", "replace"))
        elif chan.exit_status_ready():
            while chan.recv_ready():
                buf.append(chan.recv(65536).decode("utf-8", "replace"))
            break
        elif time.time() - t0 > timeout:
            print(f"\n[TIMEOUT {timeout}s]"); chan.close(); return -1
        else:
            time.sleep(0.2)
    rc = chan.recv_exit_status()
    out = "".join(buf)
    if tail:
        out = "\n".join(out.splitlines()[-tail:])
    print(out, flush=True)
    print(f"[rc={rc} elapsed={time.time()-t0:.1f}s]", flush=True)
    return rc

c = ssh()
run(c, f"ls -la {ROOT}/src/radar_udp.rs {ROOT}/ui/components/omni-threat-ring.slint")
rc_test = run(c, f"source $HOME/.cargo/env && cd {ROOT} && cargo test", tail=140)
rc_build = run(c, f"source $HOME/.cargo/env && cd {ROOT} && cargo build --release", tail=40)
print(f"\n=== SUMMARY: cargo test rc={rc_test}, cargo build --release rc={rc_build} ===")
c.close()
