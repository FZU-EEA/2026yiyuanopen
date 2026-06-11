"""
Button-triggered audio recorder + uploader for UniKnect.

Flow:
1) Press C13 once -> record 5 seconds to SD:rec_XX.wav
2) Auto stop recording
3) Upload WAV file to HTTP server
4) Keep at most 10 rotating names (rec_00.wav ~ rec_09.wav)
"""

import time
import sys
import machine
import usocket as socket
try:
    import ussl
except Exception:
    ussl = None
try:
    import tls
except Exception:
    tls = None
import quectel
from quectel import File


# =========================
# User Config
# =========================
UPLOAD_URL = "http://114.66.31.212:5000/upload"  # 新服务器当前以 HTTP :5000 启动
UPLOAD_CONNECT_HOST = "114.66.31.212"            # 仅连接目标IP，避免设备DNS解析失败
UPLOAD_HOST_HEADER = "114.66.31.212"             # 直连新服务器
TLS_VERIFY_SERVER_CERT = False                     # False: 跑通优先；True: 需配置CA证书
TLS_CA_CERT_PATH = None                            # 例如 "/flash/http_ca.pem"
BUTTON_PIN = "C13"
BUTTON_PULL = "DOWN"                              # UP / DOWN / NONE
BUTTON_ACTIVE_LEVEL = None                        # None: 按下=电平偏离空闲态
DEBOUNCE_MS = 60
POLL_MS = 20
RECORD_SECONDS = 5
AUDIO_SETTLE_MS = 1000

MAX_RECORDS = 10
FILE_PREFIX = "SD:rec_"
FILE_EXT = ".wav"
INDEX_FILE = "SD:rec_index.txt"

NETWORK_RETRY = 20
NETWORK_RETRY_INTERVAL_S = 1
NETWORK_PREWARM_RETRY = 3                         # 启动预热网络重试次数
UPLOAD_CHUNK = 512                                # Smaller chunks reduce EC200U TCP/AT burst pressure.
UPLOAD_PROGRESS_STEP = 4096
UPLOAD_CHUNK_DELAY_MS = 100
UPLOAD_FINISH_WAIT_S = 2
UPLOAD_RESPONSE_TIMEOUT_S = 30


# =========================
# Utilities
# =========================
def _open_file(path, mode):
    """Prefer built-in open; fallback to quectel.File.open when needed."""
    try:
        return open(path, mode)
    except Exception:
        # File.open uses text-like modes in this firmware.
        fm = "r" if "r" in mode else "w"
        return File.open(path, fm)


def _to_int(s, default=0):
    try:
        return int(s)
    except Exception:
        return default


def load_next_index():
    # Some firmware prints low-level AT errors when opening a missing SD file.
    # Start from 0 at boot to keep startup logs clean; ring advance still works.
    return 0


def save_next_index(idx):
    try:
        f = _open_file(INDEX_FILE, "w")
        data = str(idx % MAX_RECORDS)
        if "b" in getattr(f, "mode", ""):
            f.write(data.encode())
        else:
            f.write(data)
        f.close()
    except Exception as e:
        print("save index failed:", e)


def slot_file(slot):
    return "{}{:02d}{}".format(FILE_PREFIX, slot % MAX_RECORDS, FILE_EXT)


def safe_remove(path):
    try:
        File.remove(path)
    except Exception:
        pass


def parse_http_url(url):
    """
    Return (host, port, path, use_tls), supports http:// and https://
    """
    use_tls = False
    if url.startswith("https://"):
        use_tls = True
        u = url[8:]
        default_port = 443
    elif url.startswith("http://"):
        u = url[7:]
        default_port = 80
    else:
        raise ValueError("Only http:// or https:// is supported in this script")
    slash = u.find("/")
    host_port = u if slash == -1 else u[:slash]
    path = "/" if slash == -1 else u[slash:]
    if ":" in host_port:
        host, p = host_port.rsplit(":", 1)
        port = int(p)
    else:
        host, port = host_port, default_port
    return host, port, path, use_tls


def file_size(path):
    f = _open_file(path, "rb")
    try:
        f.seek(0, File.SEEK_END)
        size = f.tell()
        f.seek(0, File.SEEK_SET)
        return size
    finally:
        f.close()


def ensure_network(retry=None, interval_s=None):
    if retry is None:
        retry = NETWORK_RETRY
    if interval_s is None:
        interval_s = NETWORK_RETRY_INTERVAL_S

    net = quectel.Network()
    try:
        net.init()
    except Exception as e:
        print("net.init failed:", e)
    # Query USIM/attach on demand.
    for i in range(retry):
        try:
            if net.is_connected():
                return net
            net.query_usim()
            net.attach()
            if net.is_connected():
                return net
        except Exception:
            pass
        time.sleep(interval_s)
    raise OSError("Network not connected")


def audio_event_cb(evt):
    # Keep callback to match official audio.py init style.
    print("audio event:", evt)


def send_all(sock, data):
    sent_total = 0
    n = len(data)
    while sent_total < n:
        sent = sock.send(data[sent_total:])
        if sent is None:
            sent = n - sent_total
        if sent <= 0:
            raise OSError("socket send failed")
        sent_total += sent


def _looks_like_ipv4(host):
    parts = host.split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if not p.isdigit():
            return False
        n = int(p)
        if n < 0 or n > 255:
            return False
    return True


def _new_tcp_socket(connect_host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(20)
    s.connect((connect_host, port))
    return s


def resolve_connect_host(host, port):
    if UPLOAD_CONNECT_HOST:
        return UPLOAD_CONNECT_HOST, "override"
    if _looks_like_ipv4(host):
        return host, "ipv4"
    try:
        info = socket.getaddrinfo(host, port)
        if info and len(info[0]) >= 5:
            ip = info[0][4][0]
            if ip and ip != "0.0.0.0":
                return ip, "dns"
            print("dns returned invalid ip:", ip)
    except Exception as e:
        print("dns resolve failed:", e)
    # Fallback to raw host; some stacks can still resolve internally.
    return host, "raw"


def _tls_wrap_with_tls_module(sock, tls_host, with_sni):
    # Prefer SSLContext so we can control verify_mode.
    if hasattr(tls, "SSLContext"):
        ctx = tls.SSLContext(tls.PROTOCOL_TLS_CLIENT)

        if TLS_VERIFY_SERVER_CERT:
            if hasattr(tls, "CERT_REQUIRED"):
                try:
                    ctx.verify_mode = tls.CERT_REQUIRED
                except Exception:
                    pass
            if TLS_CA_CERT_PATH:
                try:
                    f = _open_file(TLS_CA_CERT_PATH, "rb")
                    try:
                        ca = f.read()
                    finally:
                        f.close()
                    if isinstance(ca, str):
                        ca = ca.encode()
                    if hasattr(ctx, "load_verify_locations"):
                        ctx.load_verify_locations(ca)
                except Exception as e:
                    print("load CA failed:", e)
        else:
            if hasattr(tls, "CERT_NONE"):
                try:
                    ctx.verify_mode = tls.CERT_NONE
                except Exception:
                    pass
            if hasattr(ctx, "check_hostname"):
                try:
                    ctx.check_hostname = False
                except Exception:
                    pass

        if with_sni:
            return ctx.wrap_socket(sock, server_hostname=tls_host)
        return ctx.wrap_socket(sock)

    # Fallback when SSLContext is unavailable.
    if hasattr(tls, "wrap_socket"):
        if with_sni:
            try:
                return tls.wrap_socket(sock, server_hostname=tls_host)
            except TypeError:
                pass
        return tls.wrap_socket(sock)
    raise TypeError("tls module has no usable wrap_socket")


def open_upload_socket(connect_host, tls_host, port, use_tls):
    if not use_tls:
        return _new_tcp_socket(connect_host, port), "plain"

    attempts = []
    if ussl is not None:
        attempts.append(("ussl+sni", lambda s: ussl.wrap_socket(s, server_hostname=tls_host)))
        attempts.append(("ussl", lambda s: ussl.wrap_socket(s)))
    if tls is not None:
        attempts.append(("tls+sni", lambda s: _tls_wrap_with_tls_module(s, tls_host, True)))

    if not attempts:
        raise ImportError("no TLS module available (ussl/tls)")

    errors = []
    for mode, wrapper in attempts:
        s = None
        try:
            s = _new_tcp_socket(connect_host, port)
            return wrapper(s), mode
        except Exception as e:
            errors.append("{}={}".format(mode, e))
            try:
                if s is not None:
                    s.close()
            except Exception:
                pass

    raise OSError("TLS wrap failed: {}".format("; ".join(errors)))


def http_upload_file(url, path):
    """
    Streaming upload (HTTP/HTTPS):
    POST raw WAV bytes with Content-Type: audio/wav
    """
    host, port, req_path, use_tls = parse_http_url(url)
    connect_host, connect_from = resolve_connect_host(host, port)
    host_header = UPLOAD_HOST_HEADER or host
    size = file_size(path)
    fname = path.split(":")[-1]
    print("upload begin:", fname, "size=", size)
    print("upload target:", "connect={}".format(connect_host), "via={}".format(connect_from), "host={}".format(host_header))

    req_head = (
        "POST {} HTTP/1.1\r\n"
        "Host: {}:{}\r\n"
        "Connection: close\r\n"
        "Content-Type: audio/wav\r\n"
        "X-Filename: {}\r\n"
        "Content-Length: {}\r\n"
        "\r\n"
    ).format(req_path, host_header, port, fname, size)

    s = None
    try:
        s, mode = open_upload_socket(connect_host, host_header, port, use_tls)
        print("upload socket:", connect_host, port, mode)
        send_all(s, req_head.encode())

        f = _open_file(path, "rb")
        sent = 0
        next_progress = UPLOAD_PROGRESS_STEP
        try:
            while True:
                chunk = f.read(UPLOAD_CHUNK)
                if not chunk:
                    if sent < size:
                        raise OSError("file read ended early {}/{}".format(sent, size))
                    break
                if isinstance(chunk, str):
                    chunk = chunk.encode()
                send_all(s, chunk)
                sent += len(chunk)
                if UPLOAD_CHUNK_DELAY_MS:
                    time.sleep_ms(UPLOAD_CHUNK_DELAY_MS)
                if sent >= next_progress or sent >= size:
                    print("upload progress:", sent, "/", size)
                    next_progress += UPLOAD_PROGRESS_STEP
        finally:
            f.close()

        if sent != size:
            raise OSError("upload incomplete {}/{}".format(sent, size))

        if UPLOAD_FINISH_WAIT_S:
            time.sleep(UPLOAD_FINISH_WAIT_S)

        # Read only status line for faster completion perception.
        try:
            s.settimeout(UPLOAD_RESPONSE_TIMEOUT_S)
        except Exception:
            pass
        resp = b""
        try:
            while True:
                buf = s.recv(128)
                if not buf:
                    break
                resp += buf
                if b"\r\n" in resp:
                    break
        except OSError as e:
            print("upload response read failed after body sent:", e)
            return True
        try:
            txt = resp.decode("utf-8", "ignore")
        except Exception:
            try:
                txt = resp.decode()
            except Exception:
                txt = str(resp)
        first = txt.split("\r\n", 1)[0] if txt else ""
        print("upload response:", first)
        if not first:
            return False
        return (" 200 " in first) or first.endswith(" 200")
    finally:
        try:
            if s is not None:
                s.close()
        except Exception:
            pass


# =========================
# Main Task
# =========================
class RecordUploader(object):
    def __init__(self, busy_cb=None):
        self.audio = quectel.Audio()
        self.recording = False
        self.busy = False
        self.busy_cb = busy_cb
        self.current_file = None
        self.next_idx = load_next_index()
        self.net = None

        self.btn = self._init_button_pin()
        self.idle_level = self.btn.value()
        self.last_level = self.idle_level
        self.last_change_ms = time.ticks_ms()
        print(
            "Button init:",
            BUTTON_PIN,
            "idle_level={}".format(self.idle_level),
            "pull={}".format(BUTTON_PULL),
            "active={}".format(BUTTON_ACTIVE_LEVEL),
        )

    def _set_external_busy(self, busy):
        if self.busy_cb is None:
            return
        try:
            self.busy_cb(busy)
        except Exception as e:
            print("audio busy callback failed:", e)

    def _init_button_pin(self):
        pull = None
        mode = (BUTTON_PULL or "NONE").upper()
        if mode == "UP":
            pull = getattr(machine.Pin, "PULL_UP", None)
        elif mode == "DOWN":
            pull = getattr(machine.Pin, "PULL_DOWN", None)

        if pull is not None:
            try:
                return machine.Pin(BUTTON_PIN, machine.Pin.IN, pull)
            except Exception as e:
                print("button pull setup failed:", e)
        return machine.Pin(BUTTON_PIN, machine.Pin.IN)

    def is_pressed(self, lv=None):
        if lv is None:
            lv = self.btn.value()
        if BUTTON_ACTIVE_LEVEL in (0, 1):
            return lv == BUTTON_ACTIVE_LEVEL
        return lv != self.idle_level

    def init_audio(self):
        try:
            ok = self.audio.init(audio_event_cb)
        except TypeError:
            ok = self.audio.init()
        print("Audio init:", ok)
        if not ok:
            raise OSError("Audio init failed")
        self.prewarm_network()

    def prewarm_network(self):
        if self.net is not None:
            return
        try:
            self.net = ensure_network(retry=NETWORK_PREWARM_RETRY, interval_s=NETWORK_RETRY_INTERVAL_S)
            print("Network prewarm: ok")
        except Exception as e:
            # Keep non-blocking behavior for recording flow.
            print("Network prewarm: skip", e)

    def choose_next_file(self):
        f = slot_file(self.next_idx)
        # Reuse name: remove old file first.
        safe_remove(f)
        self.current_file = f
        return f

    def start_record(self):
        if self.recording:
            return
        f = self.choose_next_file()
        print("record start:", f)
        self.audio.record_start(f)
        self.recording = True

    def stop_record(self):
        if not self.recording:
            return
        self.audio.record_stop()
        self.recording = False
        print("record stop:", self.current_file)
        if AUDIO_SETTLE_MS:
            time.sleep_ms(AUDIO_SETTLE_MS)

        # Move ring index forward and persist immediately.
        self.next_idx = (self.next_idx + 1) % MAX_RECORDS
        save_next_index(self.next_idx)

        # Upload after save.
        try:
            if self.net is None:
                self.net = ensure_network()
            ok = http_upload_file(UPLOAD_URL, self.current_file)
            print("upload ok:", ok)
        except Exception as e:
            self.net = None
            print("upload failed:", type(e).__name__, e)
            try:
                sys.print_exception(e)
            except Exception:
                pass

    def record_5s_then_upload(self):
        if self.busy:
            print("busy: ignore button press")
            return

        self.busy = True
        self._set_external_busy(True)
        try:
            self.start_record()
            time.sleep(RECORD_SECONDS)
            self.stop_record()
        except Exception as e:
            print("record/upload failed:", e)
            # Recover record state if stop/upload path throws.
            if self.recording:
                try:
                    self.audio.record_stop()
                except Exception:
                    pass
                self.recording = False
        finally:
            self._set_external_busy(False)
            self.busy = False

    def loop(self):
        self.init_audio()
        print("Ready. Press C13 once to record {}s and upload.".format(RECORD_SECONDS))
        while True:
            now = time.ticks_ms()
            lv = self.btn.value()
            if lv != self.last_level:
                # debounce edge
                if time.ticks_diff(now, self.last_change_ms) >= DEBOUNCE_MS:
                    self.last_change_ms = now
                    prev = self.last_level
                    self.last_level = lv
                    print("button level:", prev, "->", lv)
                    if self.is_pressed(lv):
                        print("button press detected")
                        self.record_5s_then_upload()
            time.sleep_ms(POLL_MS)


def main():
    task = RecordUploader()
    task.loop()


if __name__ == "__main__":
    main()
