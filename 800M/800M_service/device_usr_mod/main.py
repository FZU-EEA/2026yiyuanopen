"""xiaozhiAI 完全复刻 — Audio Core Board 适配版（服务端唤醒 · VAD 门控流式）.

唤醒架构: 服务端唤醒 + 设备端 VAD 门控.
- 设备本地能量 VAD (audio.Record.vad_start) 只判断"有没有声音"，不做唤醒词识别。
- 只在 VAD 判定有声音(含 800ms 尾音)时，才把 opus 帧流式上传服务器；静音时不发。
  这样上行 TX 占空比大幅下降，避开"24/7 持续发射→模块掉电/调制解调器故障复位"。
- 服务器从上传的音频里用 ASR 识别"小远小远"完成唤醒(server_side_wake 门控)。
- 不使用 OVKWS，彻底绕开近场 codec 二次唤醒钝化。
- 静音期每 ~20s 发一个极小 keepalive(re-listen)，防蜂窝 NAT 掐断空闲 TCP(非持续发射)。

VAD(self.rec) 与 opus(self.pcm/self.opus) 同在 channel 0 共存，沿用原版 KWS+opus 已验证的并存方式。
"""

import _thread
import utime
import gc
import sim
import checkNet
from machine import Pin
from usr.protocol import WebSocketClient
from usr.utils import AudioManager, name as WAKEWORD_NAME
from usr.threading import Thread, Event


LED_GPIO_NUM = 29
LOG = "/usr/boot.log"
T0 = utime.ticks_ms()
# 有声音后再多流 800ms 尾音，避免把"小远小远"尾字截掉
VOICE_TAIL_MS = 800
# 静音期 NAT keepalive 间隔(极小包，仅防空闲 TCP 被运营商掐断)
KEEPALIVE_MS = 20000


def log(msg):
    try:
        dt = utime.ticks_diff(utime.ticks_ms(), T0)
        f = open(LOG, "a")
        f.write("[+{}ms][main] {}\n".format(dt, msg))
        f.close()
    except:
        pass
    try:
        print("[XZ]", msg)
    except:
        pass


class Application(object):

    def __init__(self):
        self.led = Pin(getattr(Pin, "GPIO{}".format(LED_GPIO_NUM)),
                       Pin.OUT, Pin.PULL_DISABLE, 0)

        # boot playback volume: 7/11 ≈ 64%
        self.audio_manager = AudioManager(channel=0, volume=7, pa_number=33)
        self.audio_manager.set_kws_cb(self.on_keyword_spotting)
        self.audio_manager.set_vad_cb(self.on_voice_activity_detection)

        self.__protocol = WebSocketClient()
        self.__protocol.set_callback(
            audio_message_handler=self.on_audio_message,
            json_message_handler=self.on_json_message,
        )

        self.__voice_activity_event = Event()
        # echo feedback gate: Audio Core Board has mic+speaker < 5cm, so
        # speaker output bleeds into mic. Skip sending while our own TTS plays
        # plus a short post-TTS grace, so the speaker output does not bleed into
        # the mic and trip the server-side VAD / waste uplink.
        self.__server_speaking_until = 0
        # 流式窗口: VAD 有声音时刷新到 now+VOICE_TAIL_MS；窗口内才上传
        self.__stream_until = 0
        self.__stream_thread = None

    def __chat_process(self):
        self.__protocol.connect_flag = True
        self.led.write(0)
        last_ka = utime.ticks_ms()
        _fc = 0
        try:
            with self.__protocol:
                self.__protocol.hello()
                # 一个常驻 auto-listen 会话；服务端 VAD 负责切句，设备不发 listen("stop")
                self.__protocol.listen("start", mode="auto")
                while True:
                    # 始终读取以排空 codec 采集缓冲(即使不上传)；同款于原版 record 线程
                    data = self.audio_manager.opus_read()
                    now = utime.ticks_ms()
                    server_speaking = utime.ticks_diff(self.__server_speaking_until, now) > 0
                    if self.__voice_activity_event.is_set():
                        self.__stream_until = utime.ticks_add(now, VOICE_TAIL_MS)
                    streaming = utime.ticks_diff(self.__stream_until, now) > 0

                    if streaming and not server_speaking:
                        # VAD 门控: 只在有声音(含尾音)时上传，静音不发→省持续 TX
                        self.__protocol.send(data)
                        self.led.write(1)
                    else:
                        self.led.write(0)
                        # 静音期: 仅周期性极小 keepalive 防 NAT 掐断(非持续发射)
                        if utime.ticks_diff(now, last_ka) > KEEPALIVE_MS:
                            try:
                                self.__protocol.listen("start", mode="auto")
                            except Exception:
                                pass
                            last_ka = now

                    if self.__protocol.connect_flag is False:
                        log("chat: connection dropped")
                        break
                    # 周期 GC: opus 帧/json 是即弃垃圾，长时间流式防堆耗尽
                    _fc += 1
                    if _fc % 200 == 0:
                        gc.collect()
                    utime.sleep_ms(10)
        except Exception as e:
            log("chat exc: " + repr(e))
        finally:
            self.led.write(0)

    def on_keyword_spotting(self, state):
        # server-side wake: OVKWS 未启用，此回调不会触发，保留以兼容 set_kws_cb
        pass

    def on_voice_activity_detection(self, state):
        if state == 1:
            self.__voice_activity_event.set()
        else:
            self.__voice_activity_event.clear()

    def on_audio_message(self, raw):
        self.audio_manager.opus_write(raw)

    def on_json_message(self, msg):
        try:
            mtype = msg["type"]
            if mtype == "tts":
                state = None
                try:
                    state = msg["state"]
                except Exception:
                    pass
                if state == "start":
                    self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), 3600000)
                elif state == "stop":
                    # 300ms grace after server says TTS done — covers codec
                    # buffer drain and a brief physical echo tail
                    self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), 300)
        except Exception:
            pass

    def run(self):
        self.audio_manager.open_opus()
        log("opus duplex opened")
        # 本地能量 VAD 门控(只判断有没有声音)；与 opus 读取共存于 channel 0
        self.audio_manager.start_vad()
        log("VAD-gated server-wake: stream only on voice")
        # 关键(本轮真凶): opus 编码栈开销大，流式循环必须跑在带足够栈的
        # usr.threading.Thread 里。直接在 _boot_worker 的原始 _thread(默认栈~8KB)
        # 里跑 opus 会栈溢出→模块每~3s 硬复位重启(表现为 COM 反复断开)。
        # 原版正是把 opus 的 record/chat 循环都放在 Thread(stack_size=64) 里才稳。
        self.__stream_thread = Thread(target=self.__stream_loop)
        self.__stream_thread.start(stack_size=128)

    def __stream_loop(self):
        # 常驻连接 + 断线重连(静音时几乎不发，仅周期 keepalive)
        log("stream thread up (stack=128)")
        while True:
            try:
                self.__chat_process()
            except Exception as e:
                log("stream loop exc: " + repr(e))
            log("conn dropped, reconnect in 3s")
            utime.sleep(3)


def _wait_network(retry=40):
    for i in range(retry):
        try:
            if sim.getStatus() != 1:
                log("sim not ready ({}/{})".format(i + 1, retry))
            else:
                code = checkNet.waitNetworkReady(10)
                if code == (3, 1):
                    log("net ready")
                    return True
                log("net code={} ({}/{})".format(code, i + 1, retry))
        except Exception as e:
            log("net err: " + repr(e))
        utime.sleep(2)
    return False


def _boot_worker():
    log("boot worker enter, 5s settle")
    utime.sleep(5)
    if not _wait_network():
        log("FATAL: network timeout")
        return
    try:
        app = Application()
        log("Application ready, run()")
        app.run()
    except Exception as e:
        log("boot exc: " + repr(e))


try:
    f = open(LOG, "w"); f.close()
except:
    pass

log("main.py start")
_thread.start_new_thread(_boot_worker, ())
log("main.py worker launched")
