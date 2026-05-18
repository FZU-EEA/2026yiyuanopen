"""AudioManager + NetManager + helpers — adapted for EC800M Audio Core Board.

Key deltas vs reference solution-xiaozhiAI/src/utils.py:
- pa_number=33 (Audio Core Board PA on GPIO33; reference board was GPIO29)
- volume default 11 (Audio.setVolume range 0..11; reference was 7)
- removed `rec.gain_set(3,9)` — that call mutes the mic on EC800M-CN-LE
  (stub says supported only on EC600N/EC800N; verified empirically)
- start_kws keeps a single wakeword (`name`) — no decoy entries
"""

import sim
import net
import Opus
import audio
import utime
import dataCall
import checkNet
import sys_bus
from machine import Pin
from machine import ExtInt
import osTimer
from usr.threading import PriorityQueue, Thread
from usr.logging import getLogger


logger = getLogger(__name__)
volume = 11
name = '_xiao_yuan_xiao_yuan'


class AudioManager(object):

    def __init__(self, channel=0, volume=11, pa_number=33):
        # belt-and-suspenders: hold PA HIGH via raw Pin, in addition to
        # calling set_pa(). On BETA0820 set_pa() alone is insufficient to keep
        # the speaker amp powered through Opus stream playback.
        self._pa_pin = Pin(getattr(Pin, "GPIO{}".format(pa_number)),
                           Pin.OUT, Pin.PULL_DISABLE, 1)
        self.aud = audio.Audio(channel)
        self.aud.set_pa(pa_number)
        self.aud.setVolume(volume)
        self.aud.setCallback(self.audio_cb)
        self.rec = audio.Record(channel)
        # NOTE: do NOT call rec.gain_set on EC800M-CN-LE; mutes the mic.
        self.__skip = 0

    def setvolume_down(self):
        global volume
        volume -= 1
        if volume < 0:
            volume = 0
        self.aud.setVolume(volume)
        return volume

    def setvolume_up(self):
        global volume
        volume += 1
        if volume > 11:
            volume = 11
        self.aud.setVolume(volume)
        return volume

    def setvolume_close(self):
        global volume
        self.aud.setVolume(0)
        volume = 0
        return volume

    def setvolume(self, data):
        global volume
        self.aud.setVolume(data)
        volume = data
        return volume

    def audio_cb(self, event):
        pass

    def play(self, file):
        self.aud.play(0, 1, file)

    def stop(self):
        self.aud.stopAll()

    def open_opus(self):
        self.pcm = audio.Audio.PCM(0, 1, 16000, 2, 1, 15)
        self.opus = Opus(self.pcm, 0, 60000)

    def close_opus(self):
        self.opus.close()
        self.pcm.close()
        del self.opus
        del self.pcm

    def opus_read(self):
        return self.opus.read(60)

    def opus_write(self, data):
        return self.opus.write(data)

    def set_kws_cb(self, cb):
        self.rec.ovkws_set_callback(cb)

    def set_vad_cb(self, cb):
        def wrapper(state):
            if self.__skip != 2:
                self.__skip += 1
                return
            return cb(state)
        self._callable = wrapper
        self.rec.vad_set_callback(self._callable)

    def new_name(self, data):
        global name
        name = data
        return name

    def start_kws(self):
        # firmware ovkws_start mis-handles 1-element lists; pad with decoys.
        # Decoys are unlikely 4-syllable AABB phrases that won't false-trigger.
        self.rec.ovkws_start(["_xiao_tian_xiao_tian", name, "_jiang_gou_jiang_gou"], 0.6)

    def stop_kws(self):
        self.rec.ovkws_stop()

    def start_vad(self):
        self.__skip = 0
        self.rec.vad_start()

    def stop_vad(self):
        self.rec.vad_stop()


class NetManager(object):

    def __init__(self):
        dataCall.setCallback(self.__net_callback)

    def __net_callback(self, args):
        if args[1] == 0:
            sys_bus.publish("NET_STATE_CHANGE", dict(state="net_disconnect"))
            Thread(target=self.wait_network_ready).start()
        else:
            sys_bus.publish("NET_STATE_CHANGE", dict(state="net_connected"))

    @staticmethod
    def make_cfun():
        net.setModemFun(0, 0)
        utime.sleep_ms(200)
        net.setModemFun(1, 0)

    def wait_network_ready(self):
        while True:
            if sim.getStatus() != 1:
                logger.debug('no sim card.')
                sys_bus.publish("NET_STATE_CHANGE", dict(state="no_sim_card"))
            else:
                logger.debug('sim card ready.')
                sys_bus.publish("NET_STATE_CHANGE", dict(state="net_connecting"))
            code = checkNet.waitNetworkReady(10)
            if code == (3, 1):
                logger.info('network ready.')
                break
            else:
                if net.csqQueryPoll() < 18:
                    sys_bus.publish("NET_STATE_CHANGE", dict(state="no_signal"))
                logger.debug('make cfun.')
                self.make_cfun()


class _Task(object):

    def __init__(self, target, args=(), kwargs={}, priority=0, sync=True, title="anon"):
        self.__target = target
        self.args = args
        self.kwargs = kwargs
        self.priority = priority
        self.sync = sync
        self.title = title

    def __str__(self):
        return "<Task: {}>".format(self.title)

    def __lt__(self, other):
        return self.priority < other.priority

    def __gt__(self, other):
        return self.priority > other.priority

    def __eq__(self, other):
        return self.priority == other.priority

    def run(self):
        if self.sync:
            self.__target(*self.args, **self.kwargs)
        else:
            Thread(target=self.__target, args=self.args, kwargs=self.kwargs).start()


class TaskManager(object):

    def __init__(self):
        self.__q = PriorityQueue()
        self.__main_thread = Thread(target=self.__main_loop)

    def __main_loop(self):
        while True:
            task = self.__q.get()
            try:
                task.run()
            except Exception as e:
                logger.error("{} run failed, Exception details: {}".format(task, repr(e)))

    def run_forever(self):
        logger.info('task manager run forever.')
        self.__main_thread.start()

    def submit(self, func, args=(), kwargs={}, priority=0, title="anon"):
        self.__q.put(_Task(target=func, args=args, kwargs=kwargs, priority=priority, title=title))


class Button(object):
    """Kept for protocol-side imports; not used on Audio Core Board."""

    def __init__(self, gpio_number, delay=3000, long_press_callback=lambda: None, short_press_callback=lambda: None):
        self.key = ExtInt(getattr(ExtInt, "GPIO{}".format(gpio_number)), ExtInt.IRQ_RISING_FALLING, ExtInt.PULL_PU, self.__callback, 150)
        self.key.enable()
        self.delay = delay
        self.timer = osTimer()
        self.start_time = None
        self.end_time = None
        self.long_press_callback = long_press_callback
        self.short_press_callback = short_press_callback
        self.is_pressed = False

    def __callback(self, args):
        gpio_number, mode = args
        if not self.is_pressed:
            self.is_pressed = True
            self.start_time = utime.ticks_ms()
            self.timer.start(self.delay, 0, lambda args: self.long_press_callback())
        elif self.is_pressed:
            self.is_pressed = False
            self.timer.stop()
            self.end_time = utime.ticks_ms()
            duration = utime.ticks_diff(self.end_time, self.start_time)
            if duration < self.delay:
                self.short_press_callback()


class ChargeManager(object):
    """Stub kept for protocol-side imports; not wired on Audio Core Board."""

    def __init__(self, GPIOn=3):
        pass

    def enable_charge(self):
        pass

    def disable_charge(self):
        pass
