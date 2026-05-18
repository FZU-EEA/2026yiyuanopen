"""xiaozhiAI 完全复刻 — Audio Core Board 适配版.

Differences vs reference src/main.py (xiaozhiAI):
- removed: 6 LEDs (only one LED on GPIO29 for chat-active indicator)
- removed: 3 ExtInt buttons (no buttons on Audio Core Board)
- removed: ChargeManager (no charge GPIO)
- removed: USB-disconnect gating (Audio Core Board is USB-powered)
- removed: PowerKey
- adapted: AudioManager(pa_number=33) for board's GPIO33 PA
- otherwise verbatim chat flow including gain_set(3,9) inside utils.py
"""

import _thread
import utime
import sim
import checkNet
from machine import Pin
from usr.protocol import WebSocketClient
from usr.utils import AudioManager, name as WAKEWORD_NAME
from usr.threading import Thread, Event


LED_GPIO_NUM = 29
LOG = "/usr/boot.log"
T0 = utime.ticks_ms()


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

        self.audio_manager = AudioManager(channel=0, volume=11, pa_number=33)
        self.audio_manager.set_kws_cb(self.on_keyword_spotting)
        self.audio_manager.set_vad_cb(self.on_voice_activity_detection)

        self.__protocol = WebSocketClient()
        self.__protocol.set_callback(
            audio_message_handler=self.on_audio_message,
            json_message_handler=self.on_json_message,
        )

        self.__working_thread = None
        self.__record_thread = None
        self.__record_thread_stop_event = Event()
        self.__voice_activity_event = Event()
        self.__keyword_spotting_event = Event()
        # echo feedback gate: Audio Core Board has mic+speaker < 5cm, so
        # speaker output bleeds into mic, triggers VAD, which causes abort()
        # to cut the AI mid-sentence. Skip abort while server_speaking is on
        # plus a short post-TTS grace.
        self.__server_speaking_until = 0

    def __record_thread_handler(self):
        log("record thread enter")
        while not self.__record_thread_stop_event.is_set():
            self.audio_manager.opus_read()
            utime.sleep_ms(5)
        log("record thread exit")

    def start_kws(self):
        self.audio_manager.start_kws()
        self.__record_thread_stop_event.clear()
        self.__record_thread = Thread(target=self.__record_thread_handler)
        self.__record_thread.start(stack_size=64)

    def stop_kws(self):
        self.__record_thread_stop_event.set()
        if self.__record_thread is not None:
            self.__record_thread.join()
        # also halt OVKWS engine so codec is fully released to chat duplex.
        # xiaozhiAI commented this out for AI dev board (separated mic+spk),
        # but on Audio Core Board the codec needs full release for clean
        # second-wake reliability after chat exit.
        try:
            self.audio_manager.stop_kws()
        except Exception as e:
            log("ovkws stop err: " + repr(e))

    def start_vad(self):
        self.audio_manager.start_vad()

    def stop_vad(self):
        self.audio_manager.stop_vad()

    def __working_thread_handler(self):
        t = Thread(target=self.__chat_process)
        t.start(stack_size=64)
        self.__keyword_spotting_event.wait()
        self.stop_kws()
        t.join()

    def __chat_process(self):
        self.__protocol.connect_flag = True
        self.led.write(1)
        self.start_vad()
        try:
            with self.__protocol:
                self.__protocol.hello()
                self.__protocol.wakeword_detected(WAKEWORD_NAME)
                is_listen_flag = False
                buffer = []
                while True:
                    data = self.audio_manager.opus_read()
                    buffer.append(data)
                    if len(buffer) > 7:
                        buffer.pop(0)
                    server_speaking = utime.ticks_diff(self.__server_speaking_until, utime.ticks_ms()) > 0
                    user_speaking = self.__voice_activity_event.is_set() and not server_speaking
                    if user_speaking:
                        if not is_listen_flag:
                            self.__protocol.abort()
                            self.__protocol.listen("start")
                            is_listen_flag = True
                            for frame in buffer[:6]:
                                self.__protocol.send(frame)
                        self.__protocol.send(data)
                    else:
                        if is_listen_flag:
                            self.__protocol.listen("stop")
                            is_listen_flag = False
                    if not self.__protocol.is_state_ok or self.__protocol.connect_flag is False:
                        log("chat: connection dropped")
                        break
                    utime.sleep_ms(5)
        except Exception as e:
            log("chat exc: " + repr(e))
        finally:
            self.led.write(0)
            self.__working_thread = None
            self.stop_vad()
            self.start_kws()

    def on_keyword_spotting(self, state):
        log("kws state={}".format(state))
        if state[0] == 0:
            if state[1] != 0:
                if self.__working_thread is not None and self.__working_thread.is_running():
                    return
                self.__working_thread = Thread(target=self.__working_thread_handler)
                self.__working_thread.start()
                self.__keyword_spotting_event.set()
            else:
                self.__keyword_spotting_event.clear()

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
            log("json type={}".format(mtype))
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
        self.start_kws()
        log("kws started, application ready")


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
