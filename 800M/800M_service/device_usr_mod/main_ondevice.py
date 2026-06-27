"""本机唤醒版 (on-device OVKWS wake) — 二次唤醒稳定方案.

核心修法: OVKWS 全程不 stop/start。
- 之前"二次唤醒钝化"很可能不是硬件，而是每次对话进/出都 stop_kws()/start_kws()，
  把 codec 在 "OVKWS 捕获" 与 "opus 双工" 之间反复切换，切换把 codec 卡死 → 第二次
  OVKWS 听不见。本版让 OVKWS 从开机起一直运行、永不停。
- 对话时只"交接 opus 捕获的排空权": 空闲由 record-drain 线程排空 opus_read；唤醒后停掉
  drain、由 __chat_process 独占 opus_read+上传；对话结束(断线)再起回 drain。OVKWS 不动。
- 省流量: 空闲只本地 OVKWS 监听、不连服务器/不流式；听到"小远小远"才连服务器对话，
  对话完断开回到本地监听。
- 栈修复沿用: __chat_process(opus 编码)跑在 Thread(stack_size=128)。
- 防自激: 自己 TTS 播放期间忽略 OVKWS 触发(mic+spk<5cm 无 AEC)。

详细 kws 日志: 每次 OVKWS 回调都记 state，便于一轮测试看清每次唤醒有没有响。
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
WAKEWORD_TEXT = "小远小远"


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
        self.audio_manager = AudioManager(channel=0, volume=7, pa_number=33)
        self.audio_manager.set_kws_cb(self.on_keyword_spotting)
        self.audio_manager.set_vad_cb(self.on_voice_activity_detection)

        self.__protocol = WebSocketClient()
        self.__protocol.set_callback(
            audio_message_handler=self.on_audio_message,
            json_message_handler=self.on_json_message,
        )

        self.__record_thread = None
        self.__record_stop = Event()
        self.__chat_thread = None
        self.__in_chat = False
        self.__server_speaking_until = 0
        self.__wake_count = 0

    # ---- idle: 排空 opus 捕获缓冲，OVKWS 在旁监听 ----
    def __record_drain(self):
        log("record-drain enter (idle, OVKWS listening)")
        while not self.__record_stop.is_set():
            self.audio_manager.opus_read()
            utime.sleep_ms(5)
        log("record-drain exit")

    def start_record_drain(self):
        self.__record_stop.clear()
        self.__record_thread = Thread(target=self.__record_drain)
        self.__record_thread.start(stack_size=64)

    def stop_record_drain(self):
        self.__record_stop.set()
        if self.__record_thread is not None:
            self.__record_thread.join()
            self.__record_thread = None

    def on_keyword_spotting(self, state):
        log("kws state={} (in_chat={}, wake#{})".format(state, self.__in_chat, self.__wake_count))
        if state[0] == 0 and state[1] != 0:
            if self.__in_chat:
                log("kws: already in chat, ignore")
                return
            now = utime.ticks_ms()
            if utime.ticks_diff(self.__server_speaking_until, now) > 0:
                log("kws: TTS playing, ignore (echo)")
                return
            self.__wake_count += 1
            log("kws WAKE #{} -> start chat".format(self.__wake_count))
            self.__in_chat = True
            self.__chat_thread = Thread(target=self.__chat_session)
            self.__chat_thread.start(stack_size=128)

    def __chat_session(self):
        # 交接 opus 排空权: 停 idle drain，由 __chat_process 独占 opus_read。OVKWS 不动。
        self.stop_record_drain()
        try:
            self.__chat_process()
        except Exception as e:
            log("chat session exc: " + repr(e))
        finally:
            self.__in_chat = False
            self.led.write(0)
            # 关键修复(二次触发真凶): 清掉 TTS 回声门控。否则若对话在 TTS 播放中结束
            # (尤其说"再见"→服务器播告别 TTS 后立即关连接，stop 消息没到连接就断了)，
            # __server_speaking_until 卡在远未来 -> 之后 OVKWS 唤醒全被
            # "TTS playing, ignore" 拦掉(可长达数十分钟)，二次触发失灵。
            self.__server_speaking_until = 0
            # OVKWS 全程未停 -> 直接恢复 idle drain，等下一次唤醒
            self.start_record_drain()
            log("chat ended -> back to OVKWS idle (kws never stopped)")

    def __chat_process(self):
        self.__protocol.connect_flag = True
        self.led.write(1)
        _fc = 0
        try:
            with self.__protocol:
                self.__protocol.hello()
                # 本机判定: 告诉服务器"我被本地唤醒了"，服务器走正常欢迎/对话流程
                self.__protocol.wakeword_detected(WAKEWORD_TEXT)
                self.__protocol.listen("start", mode="auto")
                while True:
                    data = self.audio_manager.opus_read()
                    now = utime.ticks_ms()
                    server_speaking = utime.ticks_diff(self.__server_speaking_until, now) > 0
                    if not server_speaking:
                        self.__protocol.send(data)
                    if self.__protocol.connect_flag is False:
                        log("chat: connection dropped")
                        break
                    _fc += 1
                    if _fc % 200 == 0:
                        gc.collect()
                    utime.sleep_ms(10)
        except Exception as e:
            log("chat exc: " + repr(e))
        finally:
            self.led.write(0)

    def on_voice_activity_detection(self, state):
        pass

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
                    # 30s 兜底(够长覆盖一句 TTS，又不会因漏 stop 哑掉一小时)；
                    # 正常由下面的 stop 提前清。对话结束 finally 还会再清零。
                    self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), 30000)
                elif state == "stop":
                    self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), 300)
        except Exception:
            pass

    def run(self):
        self.audio_manager.open_opus()
        log("opus duplex opened")
        # OVKWS 一次性启动，全程不停 (关键: 避免 stop/start 的 codec 模式切换钝化)
        self.audio_manager.start_kws()
        log("OVKWS started (continuous, NEVER stopped)")
        self.start_record_drain()
        log("on-device wake ready; say wake word to connect")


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

log("main.py start (on-device wake)")
_thread.start_new_thread(_boot_worker, ())
log("main.py worker launched")
