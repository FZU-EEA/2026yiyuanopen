"""EC800M 语音助手 - 开机自启入口 main.py

QuecPython 开机会自动执行 /usr/main.py。
关键：必须用 _thread 启动后台线程，否则 main.py 返回后全局变量会被 GC，
导致 ExtInt 回调失效。
"""

import utime
import _thread

LOG = "/usr/boot.log"


def log(msg):
    try:
        f = open(LOG, "a")
        f.write("[{}] {}\n".format(utime.time(), msg))
        f.close()
    except:
        pass
    print("[MAIN]", msg)


try:
    open(LOG, "w").write("")
except:
    pass

log("main.py start")


def _worker():
    """后台工作线程：等硬件稳定 -> 等网络 -> 启动语音助手"""
    log("worker thread start, sleep 3s for hw settle")
    utime.sleep(3)

    try:
        import sim
        log("wait SIM")
        for _ in range(30):
            if sim.getStatus() == 1:
                break
            utime.sleep(1)
        log("SIM ready")

        import checkNet
        log("wait network")
        for _ in range(60):
            if checkNet.waitNetworkReady(5) == (3, 1):
                break
            utime.sleep(2)
        log("network ready")

        log("import ec800m_client")
        from usr import ec800m_client

        log("calling app_simple()")
        ec800m_client.app_simple()
        log("app_simple() returned (unexpected)")
    except Exception as e:
        log("FATAL: " + str(e))


_thread.start_new_thread(_worker, ())
log("main.py returns, worker thread launched")
