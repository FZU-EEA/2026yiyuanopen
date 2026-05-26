import threading
import upload_server as us


def _warmup_model():
    try:
        us.get_model()
    except Exception as e:
        print("[WHISPER] preload failed, continue without preload:", e)


if not getattr(us, "_prod_bootstrapped", False):
    us._prod_bootstrapped = True
    print("=== ASR + Sensor + Device Bridge (gunicorn) ===")
    threading.Thread(target=_warmup_model, daemon=True).start()
    threading.Thread(target=us._tcp_sensor_server, daemon=True).start()

app = us.app
