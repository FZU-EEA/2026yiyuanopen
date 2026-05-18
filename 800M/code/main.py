"""Boot entry. Writes boot.log using ticks_ms (no RTC dependency)."""

import utime
import _thread

LOG = "/usr/boot.log"
T0 = utime.ticks_ms()


def log(msg):
    try:
        dt = utime.ticks_diff(utime.ticks_ms(), T0)
        f = open(LOG, "a")
        f.write("[+{}ms] {}\n".format(dt, msg))
        f.close()
    except Exception as e:
        try:
            print("[LOGFAIL]", repr(e), msg)
        except:
            pass
    try:
        print("[MAIN]", msg)
    except:
        pass


try:
    f = open(LOG, "w")
    f.close()
except:
    pass

log("main.py start")


def _worker():
    log("worker start, 5s hw settle")
    utime.sleep(5)
    try:
        log("import voice_app")
        from usr import voice_app
        log("voice_app.run()")
        voice_app.run()
        log("voice_app.run() returned (unexpected)")
    except Exception as e:
        log("FATAL: " + repr(e))


_thread.start_new_thread(_worker, ())
log("main.py returns, worker launched")
