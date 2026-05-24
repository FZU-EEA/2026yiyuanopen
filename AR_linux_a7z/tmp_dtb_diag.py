import paramiko

host = "192.168.3.203"
user = "radxa"
passwd = "radxa"

DTB = "/usr/lib/linux-image-5.15.147-16-a733/allwinner/sun60i-a733-cubie-a7z.dtb"
DTS = "/tmp/board.dts"

client = paramiko.SSHClient()
client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
client.connect(host, username=user, password=passwd, timeout=15)

def run(cmd, sudo=False):
    if sudo:
        cmd = "echo radxa | sudo -S bash -c '" + cmd.replace("'", "'\\''") + "'"
    stdin, stdout, stderr = client.exec_command(cmd, timeout=120)
    out = stdout.read().decode(errors="replace")
    err = stderr.read().decode(errors="replace")
    return out, err

# Step 1: decompile DTB to DTS
out, err = run(f"dtc -I dtb -O dts -o {DTS} {DTB}", sudo=True)
print("=== DECOMPILE ===")
print(out[:500] if out else "(no stdout)")
print(err[:500] if err else "(no stderr)")

# Step 2a: extract edp0@5720000 node
sed_edp = r"""python3 -c "
import sys
txt = open('/tmp/board.dts').read()
# find node
import re
m = re.search(r'edp0@5720000\s*\{', txt)
if not m:
    print('NOT FOUND edp0@5720000')
    sys.exit(1)
start = m.start()
depth = 0
i = start
while i < len(txt):
    if txt[i] == '{': depth += 1
    elif txt[i] == '}':
        depth -= 1
        if depth == 0:
            print(txt[start:i+2])
            break
    i += 1
" """
out, err = run(sed_edp)
print("\n=== edp0@5720000 ===")
print(out)
print(err[:200] if err else "")

# Step 2b: phy_switcher@10
sed_phy = r"""python3 -c "
import sys
txt = open('/tmp/board.dts').read()
import re
m = re.search(r'phy_switcher@10\s*\{', txt)
if not m:
    print('NOT FOUND phy_switcher@10')
    sys.exit(1)
start = m.start()
depth = 0
i = start
while i < len(txt):
    if txt[i] == '{': depth += 1
    elif txt[i] == '}':
        depth -= 1
        if depth == 0:
            print(txt[start:i+2])
            break
    i += 1
" """
out, err = run(sed_phy)
print("\n=== phy_switcher@10 ===")
print(out)
print(err[:200] if err else "")

# Step 2c: serdes@6c00000
sed_serdes = r"""python3 -c "
import sys
txt = open('/tmp/board.dts').read()
import re
m = re.search(r'serdes@6c00000\s*\{', txt)
if not m:
    print('NOT FOUND serdes@6c00000')
    sys.exit(1)
start = m.start()
depth = 0
i = start
while i < len(txt):
    if txt[i] == '{': depth += 1
    elif txt[i] == '}':
        depth -= 1
        if depth == 0:
            print(txt[start:i+2])
            break
    i += 1
" """
out, err = run(sed_serdes)
print("\n=== serdes@6c00000 ===")
print(out)
print(err[:200] if err else "")

# Step 2d: xhci2-controller@6a00000
sed_xhci = r"""python3 -c "
import sys
txt = open('/tmp/board.dts').read()
import re
m = re.search(r'xhci2.controller@6a00000\s*\{', txt)
if not m:
    print('NOT FOUND xhci2-controller@6a00000')
    sys.exit(1)
start = m.start()
depth = 0
i = start
while i < len(txt):
    if txt[i] == '{': depth += 1
    elif txt[i] == '}':
        depth -= 1
        if depth == 0:
            print(txt[start:i+2])
            break
    i += 1
" """
out, err = run(sed_xhci)
print("\n=== xhci2-controller@6a00000 ===")
print(out)
print(err[:200] if err else "")

# Step 2e: aliases block - lines with edp_in, combophy0/1, phy_switcher, usbc2
sed_aliases = r"""python3 -c "
txt = open('/tmp/board.dts').read()
import re
m = re.search(r'aliases\s*\{', txt)
if not m:
    print('NOT FOUND aliases')
else:
    start = m.start()
    depth = 0
    i = start
    while i < len(txt):
        if txt[i] == '{': depth += 1
        elif txt[i] == '}':
            depth -= 1
            if depth == 0:
                block = txt[start:i+2]
                for line in block.splitlines():
                    if any(k in line for k in ['edp_in','combophy0','combophy1','phy_switcher','usbc2']):
                        print(line)
                break
        i += 1
" """
out, err = run(sed_aliases)
print("\n=== aliases (filtered) ===")
print(out)
print(err[:200] if err else "")

# Step 3: fdtget VDO check
ALTMODE = "/soc@3000000/twi@7084000/et7304@4e/connector/altmodes/altmode@0"
out, err = run(f"fdtget -t i {DTB} '{ALTMODE}' vdo")
print("\n=== fdtget VDO ===")
print(out)
print(err[:300] if err else "")

client.close()
print("\n=== DONE ===")
