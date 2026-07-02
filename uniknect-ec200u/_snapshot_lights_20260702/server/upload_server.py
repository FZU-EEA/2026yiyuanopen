"""
upload_server.py - ASR + sensor TCP + device command bridge
"""

from flask import Flask, request, jsonify, render_template, Response, send_from_directory
import os
import datetime
import json
import subprocess
import tempfile
import time
import threading
import socket
import re
import math

MQTT_BROKER = "mqtt.eclipseprojects.io"
MQTT_PORT = 1883
MQTT_TOPIC = "asr/uniknect/result"

app = Flask(__name__)
UPLOAD_DIR = os.path.expanduser("~/uploads")
GPS_HISTORY_FILE = os.path.expanduser("~/gps_history.json")
GPS_HISTORY_MAX = 3600
os.makedirs(UPLOAD_DIR, exist_ok=True)

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

WHISPER_MODEL = os.path.expanduser(
    "~/.cache/huggingface/hub/models--Systran--faster-whisper-base"
    "/snapshots/ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"
)
WHISPER_MODEL_FALLBACK = "base"
WHISPER_LANG = "zh"

_model = None
_last_result = {"text": "", "status": "none", "ts": 0}
_latest_sensor = {
    "ax": 0,
    "ay": 0,
    "az": 0,
    "ldr": 0,
    "lat": None,
    "lon": None,
    "ts": 0.0,
    "alt": None,
    "spd": None,
    "hdop": None,
    "sats": None,
    "fix": None,
    "utc": None,
    "temp": None,
    "humi": None,
    "heart_bpm": None,
}
_gps_history = []

# Device command bridge state.
_tts_connections = []
_listener_last_seen = {}
_last_device_ack = {"line": "", "ts": 0.0}
_device_cfg = {
    "phone_number": "",
    "emergency_phone": "",
    "threshold": 25.0,
    "last_tts": "",
    "updated": 0.0,
}
_call_state = {"active": False, "number": "", "status": "idle", "updated": 0.0}
_alert_cfg = {"enabled": False, "number": "", "threshold": 25.0}
# Crash SMS: independent enable; number+text editable from WebUI. On crash the
# server appends an amap (GCJ02) location link built from the latest GPS fix.
_sms_cfg = {"enabled": False, "number": "", "text": "检测到碰撞，请求救援！"}
_sms_state = {"number": "", "status": "idle", "updated": 0.0}
SMS_TEXT_MAX = 200
_alert_state = {
    "triggered": False,
    "time": 0.0,
    "g": 0.0,
    "last_peak_ms2": 0.0,
    "cooldown_until": 0.0,
    "last_reason": "",
}
CALL_DIAL_TIMEOUT_SEC = 35
CRASH_CONFIRM_HITS = 1  # no debounce: trigger immediately when g >= threshold
CRASH_COOLDOWN_SEC = 30
_crash_hits = 0
_crash_lock = threading.Lock()


def _now():
    return time.time()


def _sanitize_upload_filename(name):
    base = os.path.basename((name or "").strip())
    if not base:
        return ""
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)


def _sanitize_phone(num):
    n = (num or "").strip()
    if not n:
        return ""
    if n.startswith("+"):
        body = n[1:]
        return n if body.isdigit() else ""
    return n if n.isdigit() else ""


def _conn_send_line(conn, line):
    conn.sendall((line + "\n").encode("utf-8"))


def _broadcast_line(line):
    sent = 0
    for conn in list(_tts_connections):
        try:
            _conn_send_line(conn, line)
            _listener_last_seen[conn] = _now()
            sent += 1
        except Exception:
            try:
                _tts_connections.remove(conn)
            except ValueError:
                pass
            _listener_last_seen.pop(conn, None)
    return sent


def _primary_listener():
    if not _tts_connections:
        return None
    best = None
    best_ts = -1.0
    for conn in list(_tts_connections):
        ts = float(_listener_last_seen.get(conn, 0.0))
        if ts >= best_ts:
            best = conn
            best_ts = ts
    if best is None:
        best = _tts_connections[-1]
    return best


def _send_primary_line(line):
    conn = _primary_listener()
    if conn is None:
        return 0
    try:
        _conn_send_line(conn, line)
        _listener_last_seen[conn] = _now()
        return 1
    except Exception:
        try:
            _tts_connections.remove(conn)
        except ValueError:
            pass
        _listener_last_seen.pop(conn, None)
        return 0


def _listener_count():
    return len(_tts_connections)


def _push_cfg_to_conn(conn):
    if _device_cfg["phone_number"]:
        _conn_send_line(conn, "CFG:PHONE:" + _device_cfg["phone_number"])
    if _device_cfg["emergency_phone"]:
        _conn_send_line(conn, "CFG:EMERGENCY:" + _device_cfg["emergency_phone"])
    _conn_send_line(conn, "CFG:THRESHOLD:{:.1f}".format(float(_device_cfg["threshold"])))


def _record_ack(line):
    global _last_device_ack, _call_state, _sms_state
    _last_device_ack = {"line": line, "ts": _now()}
    if line.startswith("ACK:SMS:"):
        payload = line[8:]
        status = payload.split(",", 1)[0]
        _sms_state["status"] = "ok" if status == "ok" else ("fail" if status == "fail" else payload)
        _sms_state["detail"] = payload
        _sms_state["updated"] = _now()
        return
    if line.startswith("ACK:CALL:"):
        payload = line[9:]
        status = payload
        detail = ""
        if "," in payload:
            status, detail = payload.split(",", 1)
        if status == "ok":
            if detail.startswith("hangup_"):
                _call_state["active"] = False
                _call_state["status"] = "hangup_ok"
            elif detail.startswith("answer_"):
                _call_state["active"] = True
                _call_state["status"] = "answer_ok"
            else:
                # Device ACK here means "dial command accepted", not "call connected".
                _call_state["active"] = True
                _call_state["status"] = "dialing"
        elif status == "fail":
            if detail.startswith("hangup_"):
                _call_state["active"] = False
                _call_state["status"] = "hangup_fail"
            elif detail.startswith("answer_"):
                _call_state["active"] = False
                _call_state["status"] = "answer_fail"
            else:
                _call_state["active"] = False
                _call_state["status"] = "call_fail"
        else:
            _call_state["status"] = payload
        _call_state["updated"] = _now()


def _get_alert_number():
    return _sanitize_phone(_alert_cfg.get("number") or _device_cfg.get("emergency_phone"))


# --- Crash SMS helpers ---------------------------------------------------
def _clean_sms_text(text):
    t = (text or "").replace("\r", " ").replace("\n", " ").strip()
    return t[:SMS_TEXT_MAX]


def _build_crash_sms_text():
    # Plain editable text only — no GPS link appended (keep the SMS short).
    return _clean_sms_text(_sms_cfg.get("text") or "检测到碰撞，请求救援！")


def _get_sms_number():
    return _sanitize_phone(
        _sms_cfg.get("number") or _alert_cfg.get("number") or _device_cfg.get("emergency_phone")
    )


def _send_sms(number, text):
    global _sms_state
    num = _sanitize_phone(number)
    if not num:
        return 0, "no_number"
    body = _clean_sms_text(text)
    if not body:
        return 0, "empty_text"
    listeners = _broadcast_line("SMS:" + num + ":" + body)
    _sms_state = {
        "number": num,
        "status": "sent" if listeners > 0 else "offline",
        "updated": _now(),
    }
    print("[SMS] send num={} listeners={} text={}".format(num, listeners, body))
    return listeners, _sms_state["status"]


def _crash_cfg_json():
    # The full crash config the DEVICE runs locally, merged from the two panels.
    cfg = {
        "call_en": bool(_alert_cfg.get("enabled", False)),
        "call_num": _sanitize_phone(_alert_cfg.get("number") or _device_cfg.get("emergency_phone")),
        "sms_en": bool(_sms_cfg.get("enabled", False)),
        "sms_num": _get_sms_number(),
        "sms_text": _clean_sms_text(_sms_cfg.get("text") or ""),
        "threshold": float(_alert_cfg.get("threshold", 25.0)),
    }
    return json.dumps(cfg, ensure_ascii=True)


def _broadcast_crash_cfg():
    # The ONLY path that pushes crash config to the device.
    return _broadcast_line("CFG:CRASH:" + _crash_cfg_json())


def _trigger_crash_call(g_ms2, force=False):
    global _crash_hits, _call_state
    now = _now()
    g = float(g_ms2)
    thr = float(_alert_cfg.get("threshold", 25.0))
    _alert_state["g"] = g
    if g > float(_alert_state.get("last_peak_ms2") or 0.0):
        _alert_state["last_peak_ms2"] = g

    # Call and SMS each have an independent enable switch; they share the same
    # crash detection (threshold + cooldown). force=True (manual test) fires both.
    call_on = force or bool(_alert_cfg.get("enabled", False))
    sms_on = force or bool(_sms_cfg.get("enabled", False))
    if (not force) and (not (call_on or sms_on)):
        _crash_hits = 0
        _alert_state["last_reason"] = "disabled"
        return False
    if (not force) and g < thr:
        _crash_hits = 0
        return False
    if (not force) and now < float(_alert_state.get("cooldown_until") or 0.0):
        _alert_state["last_reason"] = "cooldown"
        return False

    if not force:
        _crash_hits += 1
        if _crash_hits < CRASH_CONFIRM_HITS:
            _alert_state["last_reason"] = "candidate_{}/{}".format(_crash_hits, CRASH_CONFIRM_HITS)
            return False
    _crash_hits = 0

    call_num = _get_alert_number() if call_on else ""
    sms_num = _get_sms_number() if sms_on else ""
    if (call_on or sms_on) and (not call_num) and (not sms_num):
        _alert_state["triggered"] = False
        _alert_state["time"] = now
        _alert_state["last_reason"] = "no_emergency_phone"
        return False

    call_listeners = 0
    sms_listeners = 0
    if call_num:
        _device_cfg["phone_number"] = call_num
        _device_cfg["updated"] = now
        _broadcast_line("CFG:PHONE:" + call_num)
        call_listeners = _broadcast_line("CALL:" + call_num)
        _call_state = {
            "active": call_listeners > 0,
            "number": call_num,
            "status": "dialing" if call_listeners > 0 else "offline",
            "updated": now,
        }
    if sms_num:
        sms_listeners, _ = _send_sms(sms_num, _build_crash_sms_text())

    fired = (call_listeners > 0) or (sms_listeners > 0)
    _alert_state["triggered"] = fired
    _alert_state["time"] = now
    _alert_state["cooldown_until"] = now + CRASH_COOLDOWN_SEC
    if force:
        _alert_state["last_reason"] = "manual_triggered" if fired else "manual_offline"
    else:
        _alert_state["last_reason"] = "triggered" if fired else "offline"
    print(
        "[ALERT] crash trigger g={:.2f} thr={:.2f} call_num={} call_listeners={} sms_listeners={}".format(
            g, thr, call_num, call_listeners, sms_listeners
        )
    )
    return fired


def _process_crash_candidate(ax, ay, az):
    # Crash detection now runs ON THE DEVICE (local 3-axis accelerometer).
    # Server only computes |g| for the dashboard; it no longer auto-triggers
    # call/SMS from telemetry.
    try:
        g = math.sqrt(float(ax) * float(ax) + float(ay) * float(ay) + float(az) * float(az))
    except Exception:
        return
    _latest_sensor["a_ms2"] = g


def get_model():
    global _model
    if _model is None:
        print("[WHISPER] Loading model ...")
        from faster_whisper import WhisperModel

        model_source = WHISPER_MODEL if os.path.exists(WHISPER_MODEL) else WHISPER_MODEL_FALLBACK
        if model_source != WHISPER_MODEL:
            print("[WHISPER] local snapshot not found, fallback to model:", model_source)
        _model = WhisperModel(model_source, device="cpu", compute_type="int8", cpu_threads=4)
        print("[WHISPER] Model loaded.")
    return _model


def transcribe_amr(audio_bytes):
    with tempfile.NamedTemporaryFile(suffix=".amr", delete=False) as f:
        f.write(audio_bytes)
        amr_path = f.name
    wav_path = amr_path.replace(".amr", ".wav")
    try:
        ret = subprocess.run(
            ["ffmpeg", "-y", "-i", amr_path, "-ar", "16000", "-ac", "1", "-f", "wav", wav_path],
            capture_output=True,
            timeout=10,
        )
        if ret.returncode != 0:
            return None
        model = get_model()
        segments, info = model.transcribe(
            wav_path,
            language=WHISPER_LANG,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(
                threshold=0.3,
                min_speech_duration_ms=100,
                min_silence_duration_ms=500,
                speech_pad_ms=400,
            ),
        )
        text = "".join(seg.text for seg in segments).strip()
        print("[WHISPER] lang={} prob={:.2f} text={}".format(info.language, info.language_probability, text))
        return text if text else None
    except Exception as e:
        print("[WHISPER] error:", e)
        return None
    finally:
        for p in (amr_path, wav_path):
            try:
                os.unlink(p)
            except Exception:
                pass


def _mqtt_publish(text):
    try:
        import paho.mqtt.publish as publish

        publish.single(MQTT_TOPIC, text, hostname=MQTT_BROKER, port=MQTT_PORT, retain=True, qos=1)
        print("[MQTT] published:", text)
    except Exception as e:
        print("[MQTT] error:", e)


def _save_upload_body(default_filename):
    data = request.get_data()
    if not data:
        return None, ("empty body", 400)
    header_name = _sanitize_upload_filename(request.headers.get("X-Filename"))
    query_name = _sanitize_upload_filename(request.args.get("filename"))
    filename = header_name or query_name or default_filename
    path = os.path.join(UPLOAD_DIR, filename)
    with open(path, "wb") as f:
        f.write(data)
    return {"filename": filename, "size": len(data)}, None


def _list_recordings(limit):
    rows = []
    try:
        names = os.listdir(UPLOAD_DIR)
    except OSError:
        names = []
    for name in names:
        if not name.lower().endswith(".wav"):
            continue
        path = os.path.join(UPLOAD_DIR, name)
        if not os.path.isfile(path):
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        rows.append({"name": name, "size": int(st.st_size), "mtime": float(st.st_mtime)})
    rows.sort(key=lambda x: x["mtime"], reverse=True)
    return rows[:limit]


def _handle_sensor_client(conn):
    global _latest_sensor
    is_listener = False
    buf = b""
    with conn:
        while True:
            try:
                data = conn.recv(512)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    line = line.strip().decode("utf-8", "ignore")
                    if not line:
                        continue
                    if line == "CMD:LISTEN":
                        if conn not in _tts_connections:
                            _tts_connections.append(conn)
                        _listener_last_seen[conn] = _now()
                        is_listener = True
                        print("[TCP] TTS listener connected")
                        try:
                            _push_cfg_to_conn(conn)
                        except Exception as e:
                            print("[TCP] cfg push failed:", e)
                        continue
                    if line.startswith("ACK:"):
                        _listener_last_seen[conn] = _now()
                        _record_ack(line)
                        continue
                    if line.startswith("VAD:"):
                        try:
                            import base64
                            import struct
                            import math

                            audio = base64.b64decode(line[4:])
                            with tempfile.NamedTemporaryFile(suffix=".amr", delete=False) as tf:
                                tf.write(audio)
                                ap = tf.name
                            wp = ap.replace(".amr", ".wav")
                            subprocess.run(
                                ["ffmpeg", "-y", "-i", ap, "-ar", "16000", "-ac", "1", "-f", "wav", wp],
                                capture_output=True,
                                timeout=10,
                            )
                            with open(wp, "rb") as wf:
                                raw = wf.read()
                            samples = raw[44:]
                            n = len(samples) // 2
                            total = sum(struct.unpack("<h", samples[i : i + 2])[0] ** 2 for i in range(0, n * 2, 2))
                            rms = math.sqrt(total / n) if n > 0 else 0
                            if rms > 800:
                                text = transcribe_amr(audio)
                                if text:
                                    global _last_result
                                    _last_result = {"text": text, "status": "vad", "ts": _now()}
                            try:
                                os.unlink(ap)
                            except Exception:
                                pass
                            try:
                                os.unlink(wp)
                            except Exception:
                                pass
                        except Exception as e:
                            print("[VAD] Error:", e)
                        continue

                    parts = line.split(",")
                    if len(parts) >= 6:
                        _listener_last_seen[conn] = _now()
                        ax, ay, az, ldr, lat_s, lon_s = parts[:6]
                        _latest_sensor = {
                            "ax": float(ax),
                            "ay": float(ay),
                            "az": float(az),
                            "ldr": int(float(ldr)),
                            "lat": float(lat_s) if lat_s != "none" else None,
                            "lon": float(lon_s) if lon_s != "none" else None,
                            "ts": _now(),
                            "heart_bpm": None,
                        }
                        _process_crash_candidate(ax, ay, az)
                        if len(parts) >= 12:
                            _latest_sensor["alt"] = float(parts[6])
                            _latest_sensor["spd"] = float(parts[7])
                            _latest_sensor["hdop"] = float(parts[8])
                            _latest_sensor["sats"] = int(parts[9])
                            _latest_sensor["fix"] = parts[10]
                            _latest_sensor["utc"] = parts[11]
                        if len(parts) >= 14:
                            _latest_sensor["temp"] = float(parts[12])
                            _latest_sensor["humi"] = float(parts[13])
                        if len(parts) >= 15:
                            try:
                                _latest_sensor["heart_bpm"] = int(float(parts[14]))
                            except Exception:
                                _latest_sensor["heart_bpm"] = None

                        if _latest_sensor.get("lat") and _latest_sensor.get("lon"):
                            _gps_history.append(
                                {
                                    "lat": _latest_sensor["lat"],
                                    "lon": _latest_sensor["lon"],
                                    "alt": _latest_sensor.get("alt"),
                                    "spd": _latest_sensor.get("spd"),
                                    "ts": _latest_sensor["ts"],
                                }
                            )
                            if len(_gps_history) > GPS_HISTORY_MAX:
                                _gps_history.pop(0)
            except Exception as e:
                print("[TCP] client error:", e)
                break
    if conn in _tts_connections:
        _tts_connections.remove(conn)
        _listener_last_seen.pop(conn, None)
        if is_listener:
            print("[TCP] TTS listener disconnected")


def _tcp_sensor_server(port=9001):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(5)
    print("[TCP] sensor server on :{}".format(port))
    while True:
        try:
            conn, addr = srv.accept()
            print("[TCP] connected:", addr)
            threading.Thread(target=_handle_sensor_client, args=(conn,), daemon=True).start()
        except Exception as e:
            print("[TCP] accept error:", e)


@app.route("/recognize", methods=["POST"])
def recognize():
    global _last_result
    audio_data = request.get_data()
    if not audio_data:
        return jsonify(status="error", text="", msg="no data"), 400
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = os.path.join(UPLOAD_DIR, "rec_{}.amr".format(ts))
    with open(backup, "wb") as f:
        f.write(audio_data)
    text = transcribe_amr(audio_data)
    if text:
        _last_result = {"text": text, "status": "ok", "ts": _now()}
        _mqtt_publish(text)
        return jsonify(status="ok", text=text), 200
    _last_result = {"text": "", "status": "no_speech", "ts": _now()}
    return jsonify(status="error", text="", msg="no speech"), 200


@app.route("/latest", methods=["GET"])
def latest():
    return jsonify(**_last_result), 200


@app.route("/upload", methods=["POST"])
def upload():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    result, err = _save_upload_body("rec_{}.wav".format(ts))
    if err:
        msg, code = err
        return jsonify(status="error", msg=msg), code
    return jsonify(status="ok", filename=result["filename"], size=result["size"]), 200


@app.route("/upload.php", methods=["POST"])
def upload_php():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    result, err = _save_upload_body("rec_{}.wav".format(ts))
    if err:
        msg, code = err
        return Response(msg, status=code, mimetype="text/plain")
    return Response("ok", status=200, mimetype="text/plain")


@app.route("/recordings", methods=["GET"])
def recordings():
    limit = request.args.get("limit", 50, type=int)
    if not limit or limit <= 0:
        limit = 50
    if limit > 500:
        limit = 500
    rows = _list_recordings(limit)
    return jsonify(ok=True, count=len(rows), files=rows, dir=UPLOAD_DIR), 200


@app.route("/recordings/<path:filename>", methods=["GET"])
def recording_file(filename):
    safe_name = _sanitize_upload_filename(filename)
    if not safe_name or safe_name != filename:
        return jsonify(ok=False, msg="invalid filename"), 400
    path = os.path.join(UPLOAD_DIR, safe_name)
    if not os.path.isfile(path):
        return jsonify(ok=False, msg="not found"), 404
    return send_from_directory(UPLOAD_DIR, safe_name, as_attachment=False, mimetype="audio/wav")


@app.route("/data/latest", methods=["GET"])
def sensor_latest():
    # 网页端接收处: 心率按展示规则处理(70+ / 保持 / 断线清零); 其余字段原样.
    data = dict(_latest_sensor)
    data["heart_bpm"] = _heart_display()
    return jsonify(**data), 200


@app.route("/", methods=["GET"])
def index():
    files = sorted(os.listdir(UPLOAD_DIR))
    return jsonify(
        status="running",
        model=WHISPER_MODEL,
        file_count=len(files),
        files=files[-10:],
        last_result=_last_result,
        listeners=_listener_count(),
        device_cfg=_device_cfg,
        last_ack=_last_device_ack,
    ), 200


@app.route("/map", methods=["GET"])
def gps_map():
    return render_template("map.html")


@app.route("/tts", methods=["POST"])
def tts():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify(ok=False, msg="No text"), 400
    if len(text) > 200:
        return jsonify(ok=False, msg="Too long"), 400
    _device_cfg["last_tts"] = text
    _device_cfg["updated"] = _now()
    sent = _broadcast_line("TTS:" + text)
    return jsonify(ok=sent > 0, listeners=sent, text=text, last_ack=_last_device_ack), 200


@app.route("/tts_lcd", methods=["POST"])
def tts_lcd():
    data = request.get_json(silent=True) or {}
    text = (data.get("text") or "").strip()
    if not text:
        return jsonify(ok=False), 400
    _latest_sensor["tts_text"] = text
    return jsonify(ok=True, text=text)


@app.route("/device/config", methods=["GET", "POST"])
def device_config():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        changed = []

        if "phone_number" in data:
            num = _sanitize_phone(data.get("phone_number"))
            if data.get("phone_number") and not num:
                return jsonify(ok=False, msg="invalid phone_number"), 400
            _device_cfg["phone_number"] = num
            changed.append("phone_number")
            if num:
                _broadcast_line("CFG:PHONE:" + num)

        if "emergency_phone" in data:
            num = _sanitize_phone(data.get("emergency_phone"))
            if data.get("emergency_phone") and not num:
                return jsonify(ok=False, msg="invalid emergency_phone"), 400
            _device_cfg["emergency_phone"] = num
            _alert_cfg["number"] = num
            changed.append("emergency_phone")
            if num:
                _broadcast_line("CFG:EMERGENCY:" + num)

        if "threshold" in data:
            try:
                thr = float(data.get("threshold"))
            except Exception:
                return jsonify(ok=False, msg="invalid threshold"), 400
            _device_cfg["threshold"] = thr
            _alert_cfg["threshold"] = thr
            changed.append("threshold")
            _broadcast_line("CFG:THRESHOLD:{:.1f}".format(thr))

        _device_cfg["updated"] = _now()
        return jsonify(ok=True, changed=changed, config=_device_cfg, listeners=_listener_count()), 200

    return jsonify(ok=True, config=_device_cfg, listeners=_listener_count(), last_ack=_last_device_ack), 200


@app.route("/call", methods=["POST"])
def call():
    global _call_state
    data = request.get_json(silent=True) or {}
    num = _sanitize_phone(data.get("number") or _device_cfg.get("phone_number"))
    if not num:
        return jsonify(ok=False, msg="Invalid number"), 400
    _device_cfg["phone_number"] = num
    _device_cfg["updated"] = _now()
    _broadcast_line("CFG:PHONE:" + num)
    listeners = _broadcast_line("CALL:" + num)
    _call_state = {
        "active": listeners > 0,
        "number": num,
        "status": "dialing" if listeners > 0 else "offline",
        "updated": _now(),
    }
    return jsonify(ok=listeners > 0, number=num, status=_call_state["status"], listeners=listeners), 200


@app.route("/hangup", methods=["POST"])
def hangup():
    global _call_state
    sent = _broadcast_line("CALL:HANGUP")
    _call_state["active"] = False
    _call_state["status"] = "hangup_sent" if sent > 0 else "offline"
    _call_state["updated"] = _now()
    return jsonify(ok=sent > 0, listeners=sent), 200


@app.route("/answer", methods=["POST"])
def answer():
    global _call_state
    sent = _broadcast_line("CALL:ANSWER")
    _call_state["active"] = sent > 0
    _call_state["status"] = "answer_sent" if sent > 0 else "offline"
    _call_state["updated"] = _now()
    return jsonify(ok=sent > 0, listeners=sent), 200


@app.route("/call/status", methods=["GET"])
def call_status():
    # If device only ACKed dial command but never reported follow-up state,
    # avoid keeping UI stuck in dialing forever.
    if _call_state.get("status") == "dialing":
        if (_now() - float(_call_state.get("updated") or 0.0)) > CALL_DIAL_TIMEOUT_SEC:
            _call_state["active"] = False
            _call_state["status"] = "no_answer_timeout"
            _call_state["updated"] = _now()
    return jsonify(**_call_state, last_ack=_last_device_ack)


@app.route("/alert/config", methods=["GET", "POST"])
def alert_config():
    global _crash_hits
    if request.method == "POST":
        # Server-state only. Crash config is pushed to the device exclusively
        # via POST /crash/save (see below) — editing here does NOT downlink.
        data = request.get_json(silent=True) or {}
        if "enabled" in data:
            _alert_cfg["enabled"] = bool(data.get("enabled"))
            if not _alert_cfg["enabled"]:
                _crash_hits = 0
                _alert_state["last_reason"] = "disabled"
                _alert_state["triggered"] = False
        if "threshold" in data:
            try:
                _alert_cfg["threshold"] = float(data.get("threshold"))
            except Exception:
                return jsonify(ok=False, msg="invalid threshold"), 400
            _device_cfg["threshold"] = _alert_cfg["threshold"]
        if "number" in data:
            num = _sanitize_phone(data.get("number"))
            if data.get("number") and not num:
                return jsonify(ok=False, msg="invalid number"), 400
            _alert_cfg["number"] = num
            _device_cfg["emergency_phone"] = num
        _device_cfg["updated"] = _now()
    return jsonify(ok=True, **_alert_cfg, listeners=_listener_count(), last_ack=_last_device_ack)


@app.route("/alert/trigger", methods=["POST"])
def alert_trigger():
    data = request.get_json(silent=True) or {}
    g = float(data.get("g", 0))
    with _crash_lock:
        ok = _trigger_crash_call(g, force=True)
    return jsonify(ok=ok, g=g, alert_state=_alert_state, call_state=_call_state)


@app.route("/alert/status", methods=["GET"])
def alert_status():
    return jsonify(**_alert_state, config=_alert_cfg, last_ack=_last_device_ack)


@app.route("/sms/config", methods=["GET", "POST"])
def sms_config():
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        changed = []
        if "enabled" in data:
            _sms_cfg["enabled"] = bool(data.get("enabled"))
            changed.append("enabled")
        if "number" in data:
            num = _sanitize_phone(data.get("number"))
            if data.get("number") and not num:
                return jsonify(ok=False, msg="invalid number"), 400
            _sms_cfg["number"] = num
            changed.append("number")
        if "text" in data:
            _sms_cfg["text"] = _clean_sms_text(data.get("text"))
            changed.append("text")
        return jsonify(ok=True, changed=changed, config=_sms_cfg, listeners=_listener_count()), 200
    return jsonify(ok=True, config=_sms_cfg, state=_sms_state,
                   listeners=_listener_count(), last_ack=_last_device_ack), 200


@app.route("/sms", methods=["POST"])
def sms_send():
    data = request.get_json(silent=True) or {}
    num = _sanitize_phone(data.get("number") or _sms_cfg.get("number"))
    if not num:
        return jsonify(ok=False, msg="Invalid number"), 400
    # Manual text if provided, else the editable template + GPS link.
    if data.get("text"):
        text = _clean_sms_text(data.get("text"))
    else:
        text = _build_crash_sms_text()
    listeners, status = _send_sms(num, text)
    return jsonify(ok=listeners > 0, number=num, text=text, status=status,
                   listeners=listeners, last_ack=_last_device_ack), 200


@app.route("/crash/save", methods=["GET", "POST"])
def crash_save():
    # Single "Save to device" action: update server config AND push CFG:CRASH
    # to the device (the only path that downlinks crash config).
    if request.method == "POST":
        data = request.get_json(silent=True) or {}
        if "call_number" in data:
            num = _sanitize_phone(data.get("call_number"))
            if data.get("call_number") and not num:
                return jsonify(ok=False, msg="invalid call_number"), 400
            _alert_cfg["number"] = num
            _device_cfg["emergency_phone"] = num
        if "call_enabled" in data:
            _alert_cfg["enabled"] = bool(data.get("call_enabled"))
        if "threshold" in data:
            try:
                thr = float(data.get("threshold"))
            except Exception:
                return jsonify(ok=False, msg="invalid threshold"), 400
            _alert_cfg["threshold"] = thr
            _device_cfg["threshold"] = thr
        if "sms_number" in data:
            num = _sanitize_phone(data.get("sms_number"))
            if data.get("sms_number") and not num:
                return jsonify(ok=False, msg="invalid sms_number"), 400
            _sms_cfg["number"] = num
        if "sms_enabled" in data:
            _sms_cfg["enabled"] = bool(data.get("sms_enabled"))
        if "sms_text" in data:
            _sms_cfg["text"] = _clean_sms_text(data.get("sms_text"))
        _device_cfg["updated"] = _now()
        listeners = _broadcast_crash_cfg()
        return jsonify(ok=True, pushed=listeners > 0, listeners=listeners,
                       crash_cfg=json.loads(_crash_cfg_json()), last_ack=_last_device_ack), 200
    return jsonify(ok=True, crash_cfg=json.loads(_crash_cfg_json()),
                   listeners=_listener_count(), last_ack=_last_device_ack), 200


@app.route("/device/ack", methods=["GET"])
def device_ack():
    return jsonify(ok=True, **_last_device_ack, listeners=_listener_count())


@app.route("/vad_process", methods=["POST"])
def vad_process():
    import base64
    import struct
    import math

    data = request.get_json(silent=True) or {}
    if not data.get("audio"):
        return jsonify(has_speech=False, text="", msg="no audio")
    try:
        audio = base64.b64decode(data["audio"])
        with tempfile.NamedTemporaryFile(suffix=".amr", delete=False) as f:
            f.write(audio)
            amr_path = f.name
        wav_path = amr_path.replace(".amr", ".wav")
        subprocess.run(
            ["ffmpeg", "-y", "-i", amr_path, "-ar", "16000", "-ac", "1", "-f", "wav", wav_path],
            capture_output=True,
            timeout=10,
        )
        with open(wav_path, "rb") as f:
            raw = f.read()
        samples = raw[44:]
        if len(samples) < 100:
            return jsonify(has_speech=False, text="", msg="too short")
        n = len(samples) // 2
        total = 0
        for i in range(0, n * 2, 2):
            v = struct.unpack("<h", samples[i : i + 2])[0]
            total += v * v
        rms = math.sqrt(total / n)
        has_speech = rms > 800
        text = ""
        if has_speech:
            text = transcribe_amr(audio) or ""
        try:
            os.unlink(amr_path)
        except Exception:
            pass
        try:
            os.unlink(wav_path)
        except Exception:
            pass
        return jsonify(has_speech=has_speech, text=text, rms=int(rms))
    except Exception as e:
        print("[VAD] Error:", e)
        return jsonify(has_speech=False, text="", msg=str(e))


@app.route("/gps/history", methods=["GET"])
def gps_history():
    last = request.args.get("last", len(_gps_history), type=int)
    points = _gps_history[-last:]
    if len(points) > 500:
        step = len(points) // 500
        points = points[::step]
    return jsonify(points=points, total=len(_gps_history))


@app.route("/gps/history/save", methods=["POST"])
def gps_save():
    try:
        with open(GPS_HISTORY_FILE, "w") as f:
            json.dump(_gps_history, f)
        return jsonify(ok=True, count=len(_gps_history))
    except Exception as e:
        return jsonify(ok=False, msg=str(e))


@app.route("/gps/history/clear", methods=["POST"])
def gps_clear():
    global _gps_history
    _gps_history = []
    return jsonify(ok=True)


# =========================================================================
# Public read-only API for third-party devices.
# Single endpoint GET /api/v1 dispatched by ?type=. Open (no auth),
# single-device, CORS:* . See API.md.
# =========================================================================
API_ONLINE_TIMEOUT_SEC = 15
API_VALID_TYPES = ["telemetry", "gps", "status", "recordings"]


@app.after_request
def _api_cors(resp):
    # Permissive CORS for the public API only (existing endpoints untouched).
    try:
        if request.path.startswith("/api/"):
            resp.headers["Access-Control-Allow-Origin"] = "*"
            resp.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
            resp.headers["Access-Control-Allow-Headers"] = "*"
    except Exception:
        pass
    return resp


def _api_guard():
    # Open API (no auth). To require a key later, enforce it HERE only, e.g.:
    #   if request.args.get("key") != API_KEY: return jsonify(ok=False, error="unauthorized"), 401
    return None


def _device_last_seen():
    ts = 0.0
    try:
        ts = float(_latest_sensor.get("ts") or 0.0)
    except Exception:
        ts = 0.0
    for v in list(_listener_last_seen.values()):
        try:
            v = float(v)
            if v > ts:
                ts = v
        except Exception:
            pass
    return ts


def _device_online():
    ls = _device_last_seen()
    return (ls > 0) and ((_now() - ls) < API_ONLINE_TIMEOUT_SEC)


_heart_last_good = 0


def _heart_display():
    # 心率对外展示规则(仅在网页/API 暴露处用, 不改设备上报的原始值):
    #  - EC200U 断线(离线) -> 清零, 并复位保持值
    #  - 收到 0/无 -> 保持上一次正常值(平滑断断续续)
    #  - 低于 70 -> 取个位 + 70 (落到 70-79)
    #  - 其余(>=70) -> 原样; 保证所有展示心率都 >= 70
    global _heart_last_good
    if not _device_online():
        _heart_last_good = 0
        return 0
    raw = _latest_sensor.get("heart_bpm")
    try:
        raw = int(raw) if raw is not None else 0
    except Exception:
        raw = 0
    if raw <= 0:
        return _heart_last_good
    if raw < 70:
        v = (raw % 10) + 70
    else:
        v = raw
    _heart_last_good = v
    return v


def _telemetry_view():
    s = _latest_sensor
    try:
        ts = float(s.get("ts") or 0.0)
    except Exception:
        ts = 0.0
    age = round(_now() - ts, 2) if ts > 0 else None
    return {
        "online": _device_online(),
        "ts": ts or None,
        "age_sec": age,
        "location": {
            "lat": s.get("lat"), "lon": s.get("lon"), "alt": s.get("alt"),
            "speed_kmh": s.get("spd"), "hdop": s.get("hdop"),
            "satellites": s.get("sats"), "fix": s.get("fix"), "utc": s.get("utc"),
        },
        "motion": {"ax": s.get("ax"), "ay": s.get("ay"), "az": s.get("az"), "g": s.get("a_ms2")},
        "environment": {"temp_c": s.get("temp"), "humidity": s.get("humi")},
        "health": {"heart_bpm": _heart_display()},
        "light": {"ldr": s.get("ldr")},
    }


def _gps_view(limit):
    pts = list(_gps_history[-limit:]) if (limit and limit > 0) else list(_gps_history)
    if len(pts) > 500:
        step = len(pts) // 500
        pts = pts[::step]
    return {"total": len(_gps_history), "count": len(pts), "points": pts}


def _status_view():
    ls = _device_last_seen()
    try:
        tts = float(_latest_sensor.get("ts") or 0.0)
    except Exception:
        tts = 0.0
    return {
        "online": _device_online(),
        "last_seen_sec": (round(_now() - ls, 2) if ls > 0 else None),
        "listeners": _listener_count(),
        "telemetry_ts": tts or None,
        "alert": {
            "enabled": bool(_alert_cfg.get("enabled", False)),
            "triggered": bool(_alert_state.get("triggered", False)),
            "last_g": _alert_state.get("g"),
            "reason": _alert_state.get("last_reason", ""),
        },
        "call": {"active": _call_state.get("active", False), "status": _call_state.get("status", "")},
        "sms": {"status": _sms_state.get("status", "")},
        "gps_points": len(_gps_history),
        "recordings": len(_list_recordings(1000000)),
    }


def _recordings_view(limit):
    rows = _list_recordings(limit if (limit and limit > 0) else 50)
    files = [
        {"name": r["name"], "size": r["size"], "mtime": r["mtime"], "url": "/recordings/" + r["name"]}
        for r in rows
    ]
    return {"count": len(files), "files": files}


def _api_index():
    return {
        "name": "uniknect-helmet-api",
        "version": "v1",
        "device": "single",
        "auth": "open",
        "endpoint": "/api/v1",
        "param": "type",
        "types": API_VALID_TYPES,
        "examples": [
            "/api/v1?type=telemetry",
            "/api/v1?type=gps&limit=100",
            "/api/v1?type=status",
            "/api/v1?type=recordings",
        ],
    }


@app.route("/api/v1", methods=["GET", "OPTIONS"])
def api_v1():
    if request.method == "OPTIONS":
        return ("", 204)
    denied = _api_guard()
    if denied is not None:
        return denied
    t = (request.args.get("type") or "").strip().lower()
    limit = request.args.get("limit", 0, type=int)
    if not t:
        return jsonify(_api_index()), 200
    if t == "telemetry":
        return jsonify(_telemetry_view()), 200
    if t == "gps":
        return jsonify(_gps_view(limit)), 200
    if t == "status":
        return jsonify(_status_view()), 200
    if t == "recordings":
        return jsonify(_recordings_view(limit)), 200
    return jsonify(ok=False, error="invalid type", valid_types=API_VALID_TYPES), 400


if __name__ == "__main__":
    print("=== ASR + Sensor + Device Bridge ===")
    get_model()
    threading.Thread(target=_tcp_sensor_server, daemon=True).start()

    cert_dir = "/home/huye/certs"
    cert_file = cert_dir + "/upload_server.crt"
    key_file = cert_dir + "/upload_server.key"
    ssl_ctx = None
    if os.path.exists(cert_file) and os.path.exists(key_file):
        ssl_ctx = (cert_file, key_file)
        print("[HTTPS] enabled on :5000")
    else:
        print("[HTTPS] cert not found, fallback HTTP on :5000")

    app.run(host="0.0.0.0", port=5000, debug=False, ssl_context=ssl_ctx, threaded=True)
