"""xiaozhi V1 boot entry — adapted for EC800M Audio Core Board.

Differences vs reference solution-xiaozhiAI:
- No 6 LEDs / 3 buttons / charge GPIO / USB-disconnect gating (those don't exist
  on Audio Core Board). Single LED on GPIO29 indicates chat-active.
- No PWRKEY/Battery — board is USB-powered, must boot whether USB is plugged
  or not.
- Logs to /usr/boot.log via ticks_ms (RTC may be unset early in boot).

Boot sequence:
1. wait 5s for hardware settle (matches voice_app.py habit)
2. wait_network_ready → SIM ready + LTE attached + IP assigned
3. AudioManager → Opus duplex PCM open → start KWS
4. KWS triggers → connect WSS → loop opus_read/write with VAD-driven listen
"""

import _thread
import utime
import sim
import checkNet
from machine import Pin
from usr.protocol import WebSocketClient
from usr.utils import AudioManager, name as WAKEWORD_NAME
from usr.threading import Thread, Event


LOG = "/usr/boot.log"
T0 = utime.ticks_ms()
LED_GPIO_NUM = 29
IDLE_TIMEOUT_MS = 30000  # exit chat if neither user nor server speaks for 30s
POST_TTS_GUARD_MS = 300   # keep server_speaking gate ON this long after tts.stop
                          # to dodge speaker-to-mic echo triggering false VAD.
                          # too long swallows user's actual command opening words
VAD_HANGOVER_MS = 800     # after VAD reports silence, keep listen open + keep
                          # sending frames for this long so a natural pause
                          # mid-sentence doesn't truncate the utterance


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


class XZApp(object):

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
        # gate VAD-driven abort while server is speaking. Audio Core Board
        # has no hardware echo cancellation; without this gate the speaker
        # output bounces into the mic, triggers VAD, and the abort()
        # interrupts every TTS sentence mid-word. server_speaking_until is
        # an absolute deadline (ticks_ms) so the gate can extend past tts.stop
        # while the speaker drains its buffer and physical echo dies down.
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
        log("kws + record-pump started")

    def stop_kws(self):
        self.__record_thread_stop_event.set()
        if self.__record_thread is not None:
            self.__record_thread.join()
        # also halt the OVKWS engine so it stops draining codec ADC during chat.
        # xiaozhiAI commented this out for their AI dev board, but on Audio
        # Core Board the contention causes Opus playback hiccups.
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
        log("chat: vad started, connecting wss")
        try:
            with self.__protocol:
                self.__protocol.hello()
                self.__protocol.wakeword_detected(WAKEWORD_NAME)
                log("chat: wss hello + wakeword sent")
                is_listen_flag = False
                buffer = []
                last_activity_ms = utime.ticks_ms()
                last_voice_ms = 0
                while True:
                    data = self.audio_manager.opus_read()
                    buffer.append(data)
                    if len(buffer) > 7:
                        buffer.pop(0)
                    server_speaking = utime.ticks_diff(self.__server_speaking_until, utime.ticks_ms()) > 0
                    vad_now = self.__voice_activity_event.is_set() and not server_speaking
                    if vad_now or server_speaking:
                        last_activity_ms = utime.ticks_ms()
                    if vad_now:
                        last_voice_ms = utime.ticks_ms()
                        if not is_listen_flag:
                            self.__protocol.abort()
                            # manual mode: server won't auto-chunk on its own
                            # SileroVAD; ASR runs on the full window between
                            # our explicit listen=start and listen=stop
                            self.__protocol.listen("start", mode="manual")
                            is_listen_flag = True
                            log("chat: listen START (manual)")
                            for frame in buffer[:6]:
                                self.__protocol.send(frame)
                        self.__protocol.send(data)
                    elif is_listen_flag:
                        # in hangover window: keep listen open + keep sending so
                        # short silences mid-sentence don't truncate the utterance
                        self.__protocol.send(data)
                        if utime.ticks_diff(utime.ticks_ms(), last_voice_ms) > VAD_HANGOVER_MS:
                            self.__protocol.listen("stop")
                            is_listen_flag = False
                            log("chat: listen STOP (hangover {}ms elapsed)".format(VAD_HANGOVER_MS))
                    if utime.ticks_diff(utime.ticks_ms(), last_activity_ms) > IDLE_TIMEOUT_MS:
                        log("chat: idle {}ms, exit to kws standby".format(IDLE_TIMEOUT_MS))
                        break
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
            log("chat: exit, kws restarted")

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
        log("vad state={}".format(state))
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
            handler = getattr(self, "handle_{}_message".format(mtype), None)
            if handler is not None:
                handler(msg)
        except Exception as e:
            log("json exc: " + repr(e))

    def handle_tts_message(self, msg):
        try:
            state = msg["state"]
        except Exception:
            return
        if state == "start":
            self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), 3600000)
            log("tts: server speaking ON")
        elif state == "stop":
            self.__server_speaking_until = utime.ticks_add(utime.ticks_ms(), POST_TTS_GUARD_MS)
            log("tts: server speaking OFF (+{}ms guard)".format(POST_TTS_GUARD_MS))

    def handle_stt_message(self, msg):
        pass

    def handle_llm_message(self, msg):
        pass

    def handle_iot_message(self, msg):
        pass

    def handle_error_message(self, msg):
        log("server error: " + str(msg))

    def handle_mcp_message(self, msg):
        log("mcp recv (ignored)")

    def run(self):
        self.audio_manager.open_opus()
        log("opus duplex opened")
        self.start_kws()


def _wait_network(retry=40):
    for i in range(retry):
        try:
            ssta = sim.getStatus()
            if ssta != 1:
                log("sim status={} ({}/{})".format(ssta, i + 1, retry))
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
        log("FATAL: network timeout, abort")
        return
    try:
        app = XZApp()
        log("XZApp ready, run()")
        app.run()
        log("XZApp.run() returned (unexpected)")
    except Exception as e:
        log("boot exc: " + repr(e))


try:
    f = open(LOG, "w")
    f.close()
except:
    pass

log("main.py start")
_thread.start_new_thread(_boot_worker, ())
log("main.py worker launched")
