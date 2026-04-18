"""EC800M 开机自启 - 带启动标记"""

import utime

# 第一步：立即写入启动标记，证明被执行
try:
    open("/usr/boot_mark.txt", "w").write(str(utime.time()) + "\n_main_py_started")
except:
    pass

import checkNet
import sim

print("=" * 40)
print("  EC800M Voice Assistant Boot")
print("=" * 40)

print("[BOOT] 等 SIM...")
for _ in range(30):
    if sim.getStatus() == 1:
        break
    utime.sleep(1)
print("[BOOT] SIM OK")

print("[BOOT] 等网络...")
for _ in range(60):
    if checkNet.waitNetworkReady(5) == (3, 1):
        break
    utime.sleep(2)
print("[BOOT] Network OK")

try:
    open("/usr/boot_mark.txt", "a").write("\n_network_ready")
except:
    pass

print("[BOOT] 启动按键模式")
from usr import ec800m_client
ec800m_client.app()
