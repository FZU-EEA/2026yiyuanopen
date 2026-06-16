"""Install freshly-built ar-ble-hub binary to /usr/local/bin and restart ar-glove,
then observe self-healing helmet rescan + glove regression. stop->cp->start avoids
ETXTBSY on the running executable. Output written ascii-safe."""
import paramiko, time

def ssh():
    for a in range(3):
        try:
            c = paramiko.SSHClient(); c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            c.connect("192.168.3.203", username="radxa", password="radxa",
                      timeout=15, allow_agent=False, look_for_keys=False)
            return c
        except Exception as e:
            print("retry", a, e); time.sleep(2)
    raise SystemExit("ssh failed")

c = ssh()
SRC = "/home/radxa/ar-ble-hub/target/release/ar-ble-hub"
DST = "/usr/local/bin/ar-ble-hub"
cmd = ("echo radxa | sudo -S bash -c '"
       "systemctl stop ar-glove; "
       "cp %s %s; "
       "chmod +x %s; "
       "systemctl start ar-glove; "
       "echo INSTALLED' 2>&1" % (SRC, DST, DST))
i, o, e = c.exec_command(cmd, get_pty=True, timeout=60)
print(o.read().decode("ascii", "replace"))
print("[installed; waiting 30s for prescan + glove connect + first rescan cycle]", flush=True)
time.sleep(30)

# focused log: glove stream + helmet self-healing markers
sftp = c.open_sftp()
sftp.open("/tmp/_ilog.sh", "w").write(
    "sed 's/\\x1b\\[[0-9;]*m//g' /var/log/ar-glove.log "
    "| grep -aiE 'glove L2CAP ATT connected|glove frame stream alive|glove yielding|"
    "cooperative rescan|requested cooperative|re-discovered|still not advertising|"
    "helmet pre-scan|helmet link|btmgmt find done' "
    "| tail -22\n")
sftp.close()
i, o, e = c.exec_command("echo radxa | sudo -S bash /tmp/_ilog.sh", get_pty=True, timeout=30)
print("=== ar-glove self-healing log (tail) ===")
print(o.read().decode("utf-8", "replace"))

# service + bluetooth sanity
i, o, e = c.exec_command(
    "systemctl is-active ar-glove smart-home bluetooth; "
    "echo '---'; systemctl is-active ar-glove", get_pty=False, timeout=20)
print("=== is-active (ar-glove / smart-home / bluetooth) ===")
print(o.read().decode("ascii", "replace"))
c.close()
