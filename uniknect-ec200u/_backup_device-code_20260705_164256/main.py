"""Sensor+GPS+LCD Upload - UniKnect MicroPython"""
import quectel
import usocket as socket
import machine
import time
import _thread
import sys
try:
    import json
except:
    import ujson as json

SERVER_HOST = '114.66.31.212'
SERVER_PORT = 9001
DIAG_MODE = "normal"  # normal/no_ble/ble_at_probe/ble_gnss_probe/ble_tcp_probe/ble_step_probe
DIAG_BLE_STEP_LIMIT = 0  # 1..12 for ble_step_probe; 0 means full BLE start
DIAG_PROBE_INTERVAL_MS = 10000
DIAG_TCP_INTERVAL_MS = 20000
REPORT_HZ = 2
GPS_QUERY_INTERVAL_MS = 1000
NETWORK_START_DELAY_MS = 15000
MAX_GPS_WAIT = 120
RECONNECT_INTERVAL = 5
I2C_FREQ = 100000
I2C_SENSOR_INTERVAL_MS = 2000
HEART_SENSOR_INTERVAL_MS = 2000
MAX30102_ENABLED = True
MAX30102_I2C_ADDR = 0x57
MAX30102_FINGER_IR_THRESHOLD = 50000
MAX30102_RATE_SIZE = 10
HEART_RECOVER_EMPTY = 3  # 连续空读 N 次 -> clear_fifo 自恢复(防 FIFO 溢出锁死)
HEART_DEBUG = False
HEART_DEBUG_INTERVAL_MS = 1000
HEART_BPM_HOLD_MS = 10000
# --- 设备端假心率(镜像服务器 _heart_display/_fake_heart, 让直连 BLE 的 A7Z 也有值) ---
FAKE_HEART_ENABLED = True     # 无真实心率、BLE 连接预热后, 输出 80-100 缓慢漂移假值
HEART_WARMUP_MS = 10000       # BLE 连接后多久仍无真实心率则开始填假值
HEART_FAKE_MIN = 80           # 假心率下限
HEART_FAKE_MAX = 100          # 假心率上限
FAKE_HEART_STEP_MS = 3000     # 缓慢随机漂移: 每隔多久走一步
FAKE_HEART_STEP = 2.0         # 每步最大变化(bpm)
TTS_DEFAULT_VOLUME = 80
SPEAKER_DEFAULT_VOLUME = 8
HELMET_BLE_ENABLED = True
HELMET_BLE_UPDATE_ENABLED = True
HELMET_BLE_START_ONLY = False
HELMET_BLE_I2C_GUARD_ENABLED = False
HELMET_BLE_AUTO_RESTART = True
HELMET_BLE_RESTART_DELAY_MS = 60000
HELMET_BLE_AUDIO_RESTART_DELAY_MS = 10000
HELMET_BLE_TCP_RESTART_DELAY_MS = 10000
HELMET_BLE_BOOT_DELAY_MS = 30000
LIGHT_CONTROL_ENABLED = True
LIGHT_TICK_MS = 100
LIGHT_CMD_MAX_PER_TICK = 4
I2C_RECOVERY_MIN_INTERVAL_MS = 30000
I2C_BLE_COOLDOWN_MS = 5000
I2C_HEALTH_LOG_INTERVAL_MS = 3000
I2C_MAX30102_FAIL_LIMIT = 3
I2C_OTHER_FAIL_LIMIT = 5
SENSOR_REINIT_INTERVAL_MS = 15000
AT_COOLDOWN_MS = 50
AT_SLOW_COOLDOWN_MS = 1000
AT_GNSS_COOLDOWN_MS = 0  # 方式B: GNSS 后不留冷却, 让同一轮紧接着发遥测(QGPSLOC同步返回时AT已空闲) -> 真2Hz
AT_BLE_START_COOLDOWN_MS = 5000

gnss=None;net=None;running=True;ldr=None;imu=None;aht=None;lcd=None;i2c_bus=None
sensor_data={'ax':0,'ay':0,'az':0,'ldr':0,'temp':0,'humi':0}
heart_sensor=None
heart_check_for_beat=None
heart_bpm=0
heart_rates=[0]*MAX30102_RATE_SIZE
heart_rate_spot=0
heart_last_beat=0
heart_ir=0
heart_beat_seen=False
heart_debug_last=0
heart_debug_calc=False
heart_debug_delta=0
heart_debug_raw_bpm=0
heart_debug_samples=0
heart_bpm_last_valid=0
heart_empty_reads=0
# 假心率/预热状态
heart_bpm_out=0               # 对外输出值(真实优先, 否则假值/0); BLE+上传+LCD 统一用它
_heart_signal_seen=False      # 本次 BLE 连接内是否见过真实心率(raw>0)
_heart_last_good=0            # 最近一次真实心率(见过真实后无信号时保持它)
_ble_connect_ms=0            # BLE 连接时刻(0=未连); 预热计时基准
_fake_heart_val=90.0          # 漂移当前值(起点≈中点)
_fake_heart_last_ms=0
_fake_rng=12345               # 自带 LCG 种子(避免依赖 random 模块)
W=0xFFFF;B=0x0000;G=0x07E0;R=0xF800;CY=0x07FF;OR=0xFD20;GY=0x4A49;BL=0x001F;HD=0x18E3
net_ok=False
audio_busy=False
tts_audio=None
tts_lock=_thread.allocate_lock()
phone_number=''
voice_obj=None
voice_inited=False
helmet_ble=None
helmet_ble_ready=False
helmet_ble_skip_last=0
helmet_ble_stopped_for_i2c=False
helmet_ble_stopped_for_audio=False
helmet_ble_stopped_for_tcp=False
helmet_ble_audio_restart_after_ms=0
helmet_ble_tcp_restart_after_ms=0
helmet_ble_restart_after_ms=0
helmet_ble_restart_log_last=0
helmet_ble_boot_after_ms=0
ws2812_light=None
ws2812_light_ready=False
light_last_error_ms=0
head_light=None
head_light_ready=False
head_light_last_error_ms=0
i2c_fail_counts={'heart':0,'imu':0,'aht':0}
i2c_last_recover_ms=0
i2c_unhealthy_until_ms=0
i2c_last_log_ms=0
last_i2c_sensor_ms=0
last_heart_sensor_ms=0
last_sensor_reinit_ms=0
at_lock=_thread.allocate_lock()
at_cooldown_until_ms=0

# 本地碰撞检测(三轴加速度)配置 — 持久化到 /flash, 服务端经 CFG:CRASH 下发更新.
CRASH_CFG_PATHS=("crash_cfg.json","/flash/crash_cfg.json")
# 本地碰撞快采: 50ms(20Hz) 紧凑轮询会抢占 EC200U USART6 时序导致 AT 全超时.
# 改用温和速率(250ms=4Hz, 与既有 read_sensors I2C 节奏同量级), 给 AT 留安静窗口.
# 采样为纯只读, 不触发 I2C 恢复副作用. 若 AT 仍受扰可调大此值(如 500), 反之可调小提升灵敏度.
CRASH_WATCH_ENABLED=True
CRASH_SAMPLE_MS=250
CRASH_ALERT_DELAY_MS=15000        # 碰撞后预警窗口(ms): 期间蓝牙取消位=1 可取消拨号/短信
CRASH_TTS_TEXT='15秒后拨打紧急联系电话'  # 达阈值先 TTS 播报
CRASH_ALARM_DURATION_MS=60000     # 碰撞红灯报警时长(ms): 未取消则左右灯条闪红满一分钟
crash_cfg={
    'call_en':False,'call_num':'',
    'sms_en':False,'sms_num':'','sms_text':'检测到碰撞，请求救援！',
    'threshold':25.0,'confirm':1,'cooldown_ms':30000,
}
crash_hits=0
crash_cooldown_until_ms=0
crash_last_g=0.0
crash_pending=False               # 碰撞预警(15s取消窗口)进行中
crash_pending_until_ms=0
crash_pending_g=0.0
crash_alarm_active=False          # 碰撞红灯报警(60s)进行中
crash_alarm_until_ms=0


def _at_ready():
    try:
        return time.ticks_diff(time.ticks_ms(),at_cooldown_until_ms)>=0
    except:
        return True


def _at_try_begin(owner):
    if not _at_ready():
        return False
    try:
        return at_lock.acquire(False)
    except TypeError:
        try:
            return at_lock.acquire(0)
        except:
            return False
    except:
        return False


def _at_end(cooldown_ms=AT_COOLDOWN_MS):
    global at_cooldown_until_ms
    try:
        at_cooldown_until_ms=time.ticks_add(time.ticks_ms(),cooldown_ms)
    except:
        pass
    try:
        at_lock.release()
    except:
        pass


def _at_wait_ready(max_wait_ms):
    end=time.ticks_add(time.ticks_ms(),max_wait_ms)
    while not _at_ready():
        if time.ticks_diff(time.ticks_ms(),end)>=0:
            return False
        time.sleep_ms(50)
    return True


def set_audio_busy(v):
    global audio_busy
    nv=bool(v)
    if audio_busy != nv:
        audio_busy=nv
        print("audio_busy:",audio_busy)
        if audio_busy:
            _stop_helmet_ble_for_audio()
        else:
            _schedule_helmet_ble_after_audio()
    else:
        audio_busy=nv


def is_audio_busy():
    return audio_busy


def _stop_helmet_ble_for_audio():
    global helmet_ble_ready,helmet_ble_stopped_for_audio,helmet_ble_audio_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return False
    helmet_ble_audio_restart_after_ms=0
    if helmet_ble is None and not helmet_ble_ready:
        return False
    helmet_ble_stopped_for_audio=True
    if helmet_ble is not None and helmet_ble_ready:
        if _at_try_begin("ble_stop_audio"):
            try:
                print("Helmet BLE stopping for audio upload")
                helmet_ble.stop()
            except Exception as e:
                print("Helmet BLE stop for audio failed:",e)
            finally:
                _at_end(AT_SLOW_COOLDOWN_MS)
        else:
            print("Helmet BLE stop for audio deferred: AT busy")
    helmet_ble_ready=False
    return True


def _helmet_ble_connected():
    if (not helmet_ble_ready) or helmet_ble is None:
        return False
    try:
        fn=getattr(helmet_ble,'is_connected',None)
        if fn is None:
            return False
        return bool(fn())
    except:
        return False


def _stop_helmet_ble_for_tcp(reason):
    global helmet_ble_ready,helmet_ble_stopped_for_tcp,helmet_ble_tcp_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return False
    helmet_ble_tcp_restart_after_ms=0
    if helmet_ble is None and not helmet_ble_ready:
        return False
    helmet_ble_stopped_for_tcp=True
    if helmet_ble is not None and helmet_ble_ready:
        if _at_try_begin("ble_stop_tcp"):
            try:
                print("Helmet BLE stopping for TCP:",reason)
                helmet_ble.stop()
            except Exception as e:
                print("Helmet BLE stop for TCP failed:",e)
            finally:
                _at_end(AT_SLOW_COOLDOWN_MS)
        else:
            print("Helmet BLE stop for TCP deferred: AT busy")
            return False
    helmet_ble_ready=False
    return True


def _schedule_helmet_ble_after_tcp():
    global helmet_ble_tcp_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return
    if not helmet_ble_stopped_for_tcp:
        return
    helmet_ble_tcp_restart_after_ms=time.ticks_add(time.ticks_ms(),HELMET_BLE_TCP_RESTART_DELAY_MS)
    print("Helmet BLE restart scheduled after TCP")


def maybe_restart_helmet_ble_after_tcp():
    global helmet_ble,helmet_ble_ready,helmet_ble_stopped_for_tcp,helmet_ble_tcp_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return
    if not helmet_ble_stopped_for_tcp:
        return
    if audio_busy or i2c_is_unhealthy():
        helmet_ble_tcp_restart_after_ms=time.ticks_add(time.ticks_ms(),HELMET_BLE_TCP_RESTART_DELAY_MS)
        return
    now=time.ticks_ms()
    if helmet_ble_tcp_restart_after_ms and time.ticks_diff(now,helmet_ble_tcp_restart_after_ms)<0:
        return
    if not _at_try_begin("ble_restart_tcp"):
        helmet_ble_tcp_restart_after_ms=time.ticks_add(now,1000)
        return
    try:
        if helmet_ble is None:
            import helmet_ble as _helmet_ble
            helmet_ble=_helmet_ble
        print("Helmet BLE restarting after TCP")
        helmet_ble_ready=helmet_ble.start()
        if helmet_ble_ready:
            helmet_ble_stopped_for_tcp=False
            helmet_ble_tcp_restart_after_ms=0
            print("Helmet BLE restarted after TCP:",helmet_ble_ready)
        else:
            helmet_ble_tcp_restart_after_ms=time.ticks_add(now,HELMET_BLE_TCP_RESTART_DELAY_MS)
            print("Helmet BLE restart after TCP failed; retry later")
    except Exception as e:
        helmet_ble_ready=False
        helmet_ble_tcp_restart_after_ms=time.ticks_add(now,HELMET_BLE_TCP_RESTART_DELAY_MS)
        print("Helmet BLE restart after TCP exception:",e)
    finally:
        _at_end(AT_BLE_START_COOLDOWN_MS)


def _schedule_helmet_ble_after_audio():
    global helmet_ble_audio_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return
    if not helmet_ble_stopped_for_audio:
        return
    helmet_ble_audio_restart_after_ms=time.ticks_add(time.ticks_ms(),HELMET_BLE_AUDIO_RESTART_DELAY_MS)
    print("Helmet BLE restart scheduled after audio")


def maybe_restart_helmet_ble_after_audio():
    global helmet_ble,helmet_ble_ready,helmet_ble_stopped_for_audio,helmet_ble_audio_restart_after_ms
    if not HELMET_BLE_ENABLED:
        return
    if not helmet_ble_stopped_for_audio:
        return
    if audio_busy:
        return
    now=time.ticks_ms()
    if helmet_ble_audio_restart_after_ms and time.ticks_diff(now,helmet_ble_audio_restart_after_ms)<0:
        return
    if i2c_is_unhealthy():
        helmet_ble_audio_restart_after_ms=time.ticks_add(now,HELMET_BLE_AUDIO_RESTART_DELAY_MS)
        return
    if not _at_try_begin("ble_restart_audio"):
        helmet_ble_audio_restart_after_ms=time.ticks_add(now,1000)
        return
    try:
        if helmet_ble is None:
            import helmet_ble as _helmet_ble
            helmet_ble=_helmet_ble
        print("Helmet BLE restarting after audio")
        helmet_ble_ready=helmet_ble.start()
        if helmet_ble_ready:
            helmet_ble_stopped_for_audio=False
            helmet_ble_audio_restart_after_ms=0
            print("Helmet BLE restarted after audio:",helmet_ble_ready)
        else:
            helmet_ble_audio_restart_after_ms=time.ticks_add(now,HELMET_BLE_AUDIO_RESTART_DELAY_MS)
            print("Helmet BLE restart after audio failed; retry later")
    except Exception as e:
        helmet_ble_ready=False
        helmet_ble_audio_restart_after_ms=time.ticks_add(now,HELMET_BLE_AUDIO_RESTART_DELAY_MS)
        print("Helmet BLE restart after audio exception:",e)
    finally:
        _at_end(AT_BLE_START_COOLDOWN_MS)


def _log_helmet_ble_skip(reason):
    global helmet_ble_skip_last
    try:
        now=time.ticks_ms()
        if time.ticks_diff(now,helmet_ble_skip_last)>=5000:
            helmet_ble_skip_last=now
            print("Helmet BLE update skipped:",reason)
    except:
        pass


def i2c_is_unhealthy():
    try:
        return time.ticks_diff(time.ticks_ms(),i2c_unhealthy_until_ms)<0
    except:
        return False


def _schedule_helmet_ble_restart(reason):
    global helmet_ble_stopped_for_i2c,helmet_ble_restart_after_ms
    if (not HELMET_BLE_ENABLED) or (not HELMET_BLE_I2C_GUARD_ENABLED):
        return
    now=time.ticks_ms()
    if not helmet_ble_stopped_for_i2c:
        print("Helmet BLE restart scheduled after I2C guard:",reason)
    helmet_ble_stopped_for_i2c=True
    helmet_ble_restart_after_ms=time.ticks_add(now,HELMET_BLE_RESTART_DELAY_MS)


def _stop_helmet_ble_for_i2c(reason):
    global helmet_ble_ready
    if (not HELMET_BLE_ENABLED) or (not HELMET_BLE_I2C_GUARD_ENABLED):
        return False
    if helmet_ble is None and not helmet_ble_ready:
        return False
    _schedule_helmet_ble_restart(reason)
    if helmet_ble is not None and helmet_ble_ready:
        if _at_try_begin("ble_stop_i2c"):
            try:
                print("Helmet BLE stopping for I2C guard:",reason)
                helmet_ble.stop()
            except Exception as e:
                print("Helmet BLE stop for I2C failed:",e)
            finally:
                _at_end(AT_SLOW_COOLDOWN_MS)
        else:
            print("Helmet BLE stop for I2C deferred: AT busy")
    helmet_ble_ready=False
    return True


def maybe_restart_helmet_ble():
    global helmet_ble,helmet_ble_ready,helmet_ble_stopped_for_i2c
    global helmet_ble_restart_after_ms,helmet_ble_restart_log_last
    if (not HELMET_BLE_ENABLED) or (not HELMET_BLE_I2C_GUARD_ENABLED):
        return
    if (not HELMET_BLE_AUTO_RESTART) or (not helmet_ble_stopped_for_i2c):
        return
    now=time.ticks_ms()
    if i2c_is_unhealthy() or time.ticks_diff(now,helmet_ble_restart_after_ms)<0:
        if time.ticks_diff(now,helmet_ble_restart_log_last)>=10000:
            helmet_ble_restart_log_last=now
            print("Helmet BLE restart pending; I2C guard active")
        return
    if not _at_try_begin("ble_restart_i2c"):
        helmet_ble_restart_after_ms=time.ticks_add(now,1000)
        return
    try:
        if helmet_ble is None:
            import helmet_ble as _helmet_ble
            helmet_ble=_helmet_ble
        print("Helmet BLE restarting after I2C guard")
        helmet_ble_ready=helmet_ble.start()
        if helmet_ble_ready:
            helmet_ble_stopped_for_i2c=False
            print("Helmet BLE restarted:",helmet_ble_ready)
        else:
            helmet_ble_restart_after_ms=time.ticks_add(now,HELMET_BLE_RESTART_DELAY_MS)
            print("Helmet BLE restart failed; retry later")
    except Exception as e:
        helmet_ble_ready=False
        helmet_ble_restart_after_ms=time.ticks_add(now,HELMET_BLE_RESTART_DELAY_MS)
        print("Helmet BLE restart exception:",e)
    finally:
        _at_end(AT_BLE_START_COOLDOWN_MS)


def _record_i2c_success(name):
    try:
        i2c_fail_counts[name]=0
    except:
        pass


def _record_i2c_failure(name,exc,limit,recover=True):
    global i2c_unhealthy_until_ms,i2c_last_log_ms
    try:
        now=time.ticks_ms()
        i2c_unhealthy_until_ms=time.ticks_add(now,I2C_BLE_COOLDOWN_MS)
        cnt=i2c_fail_counts.get(name,0)+1
        i2c_fail_counts[name]=cnt
        if cnt==1 or cnt>=limit or time.ticks_diff(now,i2c_last_log_ms)>=I2C_HEALTH_LOG_INTERVAL_MS:
            i2c_last_log_ms=now
            print("[I2C] {} fail {}/{}: {}".format(name,cnt,limit,exc))
        _stop_helmet_ble_for_i2c("{}:{}".format(name,exc))
        if recover and cnt>=limit:
            recover_i2c_sensors("{}:{}".format(name,exc))
    except Exception as e:
        print("[I2C] failure recorder failed:",e)


def _init_i2c_sensors(i2c):
    global imu,aht
    init_heart_sensor(i2c)
    try:
        from lis2dh12 import LIS2DH12
        try:
            imu=LIS2DH12(i2c)
            _record_i2c_success('imu')
        except Exception as e:
            imu=None
            _record_i2c_failure('imu','init:'+str(e),I2C_OTHER_FAIL_LIMIT,False)
    except Exception as e:
        imu=None
        print("LIS2DH12 unavailable:",e)
    try:
        from ahtx0 import AHT20
        try:
            aht=AHT20(i2c)
            _record_i2c_success('aht')
        except Exception as e:
            aht=None
            _record_i2c_failure('aht','init:'+str(e),I2C_OTHER_FAIL_LIMIT,False)
    except Exception as e:
        aht=None
        print("AHT20 unavailable:",e)


def _i2c_bus_unstick():
    # Free an I2C slave clamping SDA low (MAX30102 lockup that a bare machine.I2C()
    # re-init CANNOT clear — the reason a wedged bus used to need a full power-cycle,
    # proven on-device: machine.reset() left scan()==[] with SDA=0; only a 9-clock
    # unstick freed it -> scan()==[0x19,0x38,0x57]). Drive SCL(PB8)/SDA(PB9) as
    # open-drain GPIO, pulse SCL up to 9x until SDA releases, then a STOP.
    try:
        from machine import Pin
    except Exception as e:
        print("[I2C] unstick: no Pin api:",e)
        return False
    try:
        scl=Pin('B8',Pin.OPEN_DRAIN)
        sda=Pin('B9',Pin.OPEN_DRAIN)
        scl.value(1);sda.value(1);time.sleep_us(5)
        freed=(sda.value()==1)
        if not freed:
            for _ in range(9):
                scl.value(0);time.sleep_us(5)
                scl.value(1);time.sleep_us(5)
                if sda.value()==1:
                    freed=True
                    break
        sda.value(0);time.sleep_us(5)
        scl.value(1);time.sleep_us(5)
        sda.value(1);time.sleep_us(5)
        print("[I2C] bus unstick freed={}".format(freed))
        return freed
    except Exception as e:
        print("[I2C] bus unstick error:",e)
        return False


def recover_i2c_sensors(reason):
    global i2c_bus,i2c_last_recover_ms,i2c_unhealthy_until_ms,i2c_fail_counts
    now=time.ticks_ms()
    if i2c_last_recover_ms and time.ticks_diff(now,i2c_last_recover_ms)<I2C_RECOVERY_MIN_INTERVAL_MS:
        return False
    i2c_last_recover_ms=now
    i2c_unhealthy_until_ms=time.ticks_add(now,I2C_BLE_COOLDOWN_MS)
    print("[I2C] recovery start reason={} freq={}".format(reason,I2C_FREQ))
    _stop_helmet_ble_for_i2c("recovery:"+str(reason))
    _i2c_bus_unstick()
    try:
        i2c_bus=machine.I2C(1,freq=I2C_FREQ)
    except Exception as e:
        print("[I2C] bus recreate failed:",e)
        return False
    i2c_fail_counts={'heart':0,'imu':0,'aht':0}
    _init_i2c_sensors(i2c_bus)
    print("[I2C] recovery done heart={} imu={} aht={}".format(
        heart_sensor is not None,imu is not None,aht is not None))
    return True


def init_helmet_ble():
    global helmet_ble,helmet_ble_ready
    if not HELMET_BLE_ENABLED:
        return
    if HELMET_BLE_I2C_GUARD_ENABLED and i2c_is_unhealthy():
        _schedule_helmet_ble_restart("boot_i2c_unhealthy")
        print("Helmet BLE deferred: I2C unhealthy")
        return False
    if not _at_try_begin("ble_start"):
        return None
    try:
        import helmet_ble as _helmet_ble
        helmet_ble=_helmet_ble
        helmet_ble_ready=helmet_ble.start()
        print("Helmet BLE ready:",helmet_ble_ready)
        return helmet_ble_ready
    except Exception as e:
        helmet_ble=None
        helmet_ble_ready=False
        print("Helmet BLE init failed:",e)
        return False
    finally:
        _at_end(AT_BLE_START_COOLDOWN_MS)


def send_helmet_ble(loc):
    if (not HELMET_BLE_ENABLED) or (not helmet_ble_ready) or helmet_ble is None:
        return False
    if HELMET_BLE_START_ONLY:
        _log_helmet_ble_skip("start_only")
        return False
    if not HELMET_BLE_UPDATE_ENABLED:
        return False
    if i2c_is_unhealthy():
        _log_helmet_ble_skip("i2c_unhealthy")
        return False
    if audio_busy:
        return False
    try:
        is_connected=getattr(helmet_ble,'is_connected',None)
        if is_connected is not None and not is_connected():
            return False
    except:
        pass
    if not _at_try_begin("ble_send"):
        return False
    try:
        if loc:
            return helmet_ble.send(
                heart_bpm_out,
                loc.get('speed_kmh',0),
                loc.get('latitude',0),
                loc.get('longitude',0),
                loc.get('satellites',0)
            )
        else:
            return helmet_ble.send(heart_bpm_out,0,0,0,0)
    except Exception as e:
        print("Helmet BLE send failed:",e)
        return False
    finally:
        _at_end(AT_COOLDOWN_MS)


def init_light_control():
    global ws2812_light,ws2812_light_ready
    if not LIGHT_CONTROL_ENABLED:
        return
    try:
        import ws2812_light as _ws2812_light
        ws2812_light=_ws2812_light
        ws2812_light_ready=ws2812_light.init()
        print("WS2812 light ready:",ws2812_light_ready)
    except Exception as e:
        ws2812_light=None
        ws2812_light_ready=False
        print("WS2812 light init failed:",e)


def init_head_light():
    global head_light,head_light_ready
    if not LIGHT_CONTROL_ENABLED:
        return
    try:
        import head_light as _head_light
        head_light=_head_light
        head_light_ready=head_light.init()
        print("Head light ready:",head_light_ready)
    except Exception as e:
        head_light=None
        head_light_ready=False
        print("Head light init failed:",e)


def tick_head_light():
    global head_light_last_error_ms
    if (not LIGHT_CONTROL_ENABLED) or (not head_light_ready) or head_light is None:
        return
    try:
        try:
            head_light.set_ambient(sensor_data.get('ldr', 0))
        except Exception:
            pass
        head_light.tick()
    except Exception as e:
        try:
            now=time.ticks_ms()
            if time.ticks_diff(now,head_light_last_error_ms)>=5000:
                head_light_last_error_ms=now
                print("Head light tick failed:",e)
        except:
            pass


def maybe_start_helmet_ble_boot():
    global helmet_ble_boot_after_ms
    if not HELMET_BLE_ENABLED:
        return
    if helmet_ble_ready:
        if LIGHT_CONTROL_ENABLED and not ws2812_light_ready:
            init_light_control()
        return
    if helmet_ble_stopped_for_audio or helmet_ble_stopped_for_i2c or helmet_ble_stopped_for_tcp:
        return
    now=time.ticks_ms()
    if helmet_ble_boot_after_ms and time.ticks_diff(now,helmet_ble_boot_after_ms)<0:
        return
    if audio_busy or i2c_is_unhealthy():
        helmet_ble_boot_after_ms=time.ticks_add(now,HELMET_BLE_AUDIO_RESTART_DELAY_MS)
        return
    print("Helmet BLE delayed start")
    ok=init_helmet_ble()
    if ok:
        init_light_control()
    elif ok is False:
        helmet_ble_boot_after_ms=time.ticks_add(now,HELMET_BLE_RESTART_DELAY_MS)


def poll_light_commands():
    if (not LIGHT_CONTROL_ENABLED) or (not ws2812_light_ready):
        return
    if (not helmet_ble_ready) or helmet_ble is None:
        return
    try:
        poll=getattr(helmet_ble,'poll_light_command',None)
        if poll is None:
            return
        for _ in range(LIGHT_CMD_MAX_PER_TICK):
            cmd=poll()
            if cmd is None:
                break
            ws2812_light.apply(cmd)
            # head 位 -> 真头灯 PF6(head_light), 不再靠 ws2812 的 G7 废脚.
            if head_light_ready and head_light is not None:
                try:
                    head_light.set_enabled(bool(int(cmd.get("head",0))))
                except Exception as e:
                    print("Head light BLE toggle failed:",e)
    except Exception as e:
        print("WS2812 command poll failed:",e)


def tick_light_control():
    global light_last_error_ms
    # PWM 头灯(PC12)独立于 WS2812 灯条/BLE, 先驱动一拍流光.
    tick_head_light()
    if (not LIGHT_CONTROL_ENABLED) or (not ws2812_light_ready) or ws2812_light is None:
        return
    try:
        ws2812_light.tick()
    except Exception as e:
        try:
            now=time.ticks_ms()
            if time.ticks_diff(now,light_last_error_ms)>=5000:
                light_last_error_ms=now
                print("WS2812 tick failed:",e)
        except:
            pass


def init_sensors():
    global ldr,lcd,i2c_bus
    ldr=machine.ADC(machine.Pin('C5'))
    # A slave left holding SDA low survives an MCU reset (only a power-cycle used to
    # clear it). Clock it out BEFORE first use so a boot-time wedge self-heals; else
    # sensors init to None and are never retried by the read loop.
    _i2c_bus_unstick()
    i2c_bus=machine.I2C(1,freq=I2C_FREQ)
    _init_i2c_sensors(i2c_bus)
    if (heart_sensor is None) or (imu is None) or (aht is None):
        recover_i2c_sensors("boot_init_incomplete")
    try:
        from st7735 import LCD as _L
        spi=machine.SPI(1,baudrate=40000000,polarity=0,phase=0)
        lcd=_L(spi,dc_pin="F12",cs_pin="D14")
        lcd.set_rotation(1)
        lcd.fill_screen(B)
        lcd.fill_rectangle(0,0,160,14,HD)
        lcd.show_string(4,1,"UniKnect",W,HD,12)
        lcd.show_string(30,50,"Booting...",GY,B,16)
        lcd.flush()
        time.sleep(1)
        lcd_static()
    except Exception as e:
        lcd=None
    init_head_light()


def init_heart_sensor(i2c):
    global heart_sensor,heart_check_for_beat
    if not MAX30102_ENABLED:
        return
    try:
        from MAX30105 import MAX30105
        from heartRate import check_for_beat
        sensor=MAX30105()
        if not sensor.begin(i2c,MAX30102_I2C_ADDR):
            heart_sensor=None
            heart_check_for_beat=None
            _record_i2c_failure('heart','init:not_found',I2C_MAX30102_FAIL_LIMIT,False)
            print("MAX30102 not found")
            return
        # sample_average=2 -> 有效出数率 100/2=50Hz, 适合 60-180bpm 心率(每拍≥17点).
        # 配合 250ms 连续抽取(不溢出); clear_fifo 仍作兜底.
        sensor.setup(power_level=0x1F,sample_average=2,led_mode=2,
                     sample_rate=100,pulse_width=411,adc_range=4096)
        heart_sensor=sensor
        heart_check_for_beat=check_for_beat
        _record_i2c_success('heart')
        print("MAX30102 ready")
    except Exception as e:
        heart_sensor=None
        heart_check_for_beat=None
        _record_i2c_failure('heart','init:'+str(e),I2C_MAX30102_FAIL_LIMIT,False)
        print("MAX30102 init failed:",e)


def lcd_static():
    lcd.fill_screen(B)
    lcd.fill_rectangle(0,0,160,14,HD)
    lcd.show_string(4,1,"UniKnect",W,HD,12)
    lcd.fill_rectangle(0,16,3,30,G)
    lcd.show_string(6,16,"LAT",GY,B,12)
    lcd.show_string(6,30,"LON",GY,B,12)
    lcd.show_string(104,30,"BPM",GY,B,12)
    lcd.fill_rectangle(0,48,3,30,OR)
    lcd.show_string(6,48,"TMP",GY,B,12)
    lcd.show_string(80,48,"HUM",GY,B,12)
    lcd.show_string(6,62,"LDR",GY,B,12)
    lcd.show_string(80,62,"ALT",GY,B,12)
    lcd.fill_rectangle(0,80,3,30,BL)
    lcd.show_string(6,80,"X",R,B,12)
    lcd.show_string(56,80,"Y",G,B,12)
    lcd.show_string(110,80,"Z",CY,B,12)
    lcd.show_string(6,94,"SPD",GY,B,12)
    lcd.show_string(80,94,"SAT",GY,B,12)
    lcd.fill_rectangle(0,114,160,14,HD)
    lcd.show_string(4,116,"NET:--",GY,HD,12)
    lcd.flush()


def update_lcd(loc):
    if lcd is None:
        return
    try:
        s=sensor_data
        t='------'
        if loc:
            u=loc['utc_time'][:6]
            if len(u)>=6:
                t=u[:2]+':'+u[2:4]+':'+u[4:6]
        bpm='--' if heart_bpm_out<=0 else '{:3d}'.format(heart_bpm_out)
        lcd.show_string(100,1,t+' ',W,HD,12)
        if loc:
            lcd.show_string(30,16,f"{loc['latitude']:.5f}N ",G,B,12)
            lcd.show_string(30,30,f"{loc['longitude']:.4f}E ",G,B,12)
            lcd.show_string(30,94,f"{loc['speed_kmh']:4.1f}  ",W,B,12)
            lcd.show_string(104,94,f"{loc['satellites']:2d}  ",W,B,12)
            lcd.show_string(104,62,f"{loc['altitude']:5.0f}m",W,B,12)
        else:
            lcd.show_string(30,16,"Waiting..    ",R,B,12)
            lcd.show_string(30,30,"            ",B,B,12)
        lcd.show_string(130,30,"{}  ".format(bpm),R if heart_bpm_out>0 else GY,B,12)
        lcd.show_string(30,48,f"{s['temp']:4.1f}C",OR,B,12)
        lcd.show_string(110,48,f"{s['humi']:2.0f}%",OR,B,12)
        lcd.show_string(30,62,f"{s['ldr']:4d} ",W,B,12)
        lcd.show_string(14,80,f"{s['ax']:+5.1f}",R,B,12)
        lcd.show_string(66,80,f"{s['ay']:+5.1f}",G,B,12)
        lcd.show_string(120,80,f"{s['az']:+4.1f}",CY,B,12)
        st='3D' if loc else '--'
        nc='OK' if net_ok else 'NO'
        lcd.show_string(4,116,"{} NET:{}      ".format(st,nc),G if loc else R,HD,12)
        lcd.flush()
    except:
        pass


def _retry_missing_sensors():
    # After a bus unstick the MAX30102 can take tens of seconds to answer again
    # (ENODEV right after unstick, part-id 0x15 later). The read loop skips None
    # sensors, so periodically re-init only the still-missing ones on the live bus.
    global imu,aht,last_sensor_reinit_ms
    if i2c_bus is None:
        return
    if (heart_sensor is not None) and (imu is not None) and (aht is not None):
        return
    now=time.ticks_ms()
    if last_sensor_reinit_ms and time.ticks_diff(now,last_sensor_reinit_ms)<SENSOR_REINIT_INTERVAL_MS:
        return
    last_sensor_reinit_ms=now
    if i2c_is_unhealthy():
        return
    if heart_sensor is None:
        init_heart_sensor(i2c_bus)
    if imu is None:
        try:
            from lis2dh12 import LIS2DH12
            imu=LIS2DH12(i2c_bus)
            _record_i2c_success('imu')
            print("[I2C] imu re-init ok")
        except Exception:
            imu=None
    if aht is None:
        try:
            from ahtx0 import AHT20
            aht=AHT20(i2c_bus)
            _record_i2c_success('aht')
            print("[I2C] aht re-init ok")
        except Exception:
            aht=None


def read_sensors():
    global sensor_data,last_i2c_sensor_ms,last_heart_sensor_ms
    now=time.ticks_ms()
    _retry_missing_sensors()
    lv=(ldr.read_u16()>>4)&0xFFF
    prev=sensor_data
    ax=prev.get('ax',0)
    ay=prev.get('ay',0)
    az=prev.get('az',0)
    t=prev.get('temp',0)
    h=prev.get('humi',0)
    # 方式A: IMU(ax/ay/az) 改由 _crash_check_once 每 250ms(4Hz) 读并写 sensor_data;
    # 这里 ax/ay/az 由上面 prev 承接那份 4Hz 新值, 本块只按 2s 读温湿度.
    if time.ticks_diff(now,last_i2c_sensor_ms)>=I2C_SENSOR_INTERVAL_MS:
        last_i2c_sensor_ms=now
        if aht:
            try:
                t=aht.temperature
                h=aht.relative_humidity
                _record_i2c_success('aht')
            except Exception as e:
                _record_i2c_failure('aht',e,I2C_OTHER_FAIL_LIMIT)
    sensor_data={'ax':round(ax,3),'ay':round(ay,3),'az':round(az,3),
                 'ldr':lv,'temp':round(t,1),'humi':round(h,1)}
    # 心率改由 _wait_with_crash_watch 每 ~250ms 连续抽取(方案②), 这里不再读.


def _fake_rand_unit():
    # 自带 LCG, 返回 0..1; 无需 random 模块.
    global _fake_rng
    _fake_rng=(_fake_rng*1103515245+12345)&0x7fffffff
    return _fake_rng/0x7fffffff


def _fake_heart_bpm():
    # BLE 连接>=预热仍无真实心率时的填充: 80-100 间缓慢随机游走 + 轻微回中.
    global _fake_heart_val,_fake_heart_last_ms
    now=time.ticks_ms()
    if _fake_heart_last_ms==0 or time.ticks_diff(now,_fake_heart_last_ms)>=FAKE_HEART_STEP_MS:
        _fake_heart_last_ms=now
        _fake_heart_val+=(_fake_rand_unit()*2.0-1.0)*FAKE_HEART_STEP
        _fake_heart_val+=(90.0-_fake_heart_val)*0.05     # 轻微回中, 防长期贴边
        if _fake_heart_val<HEART_FAKE_MIN:
            _fake_heart_val=HEART_FAKE_MIN
        elif _fake_heart_val>HEART_FAKE_MAX:
            _fake_heart_val=HEART_FAKE_MAX
    return int(_fake_heart_val)


def update_heart_output():
    # 每循环调一次: 依 BLE 连接/真实心率, 刷新对外输出 heart_bpm_out.
    # 规则(镜像服务器): 真实(>0)优先并记信号; 见过真实但当前无 -> 保持上次好值;
    #                    从未见过 且 BLE 连接>=HEART_WARMUP_MS -> 填假值; 否则 0(预热中).
    global heart_bpm_out,_heart_signal_seen,_heart_last_good,_ble_connect_ms
    # 跟踪 BLE 连接沿: 连上记时刻; 断开清预热/信号(下次连上重新预热)
    conn=False
    try:
        is_conn=getattr(helmet_ble,'is_connected',None)
        conn=bool(is_conn()) if is_conn is not None else False
    except Exception:
        conn=False
    if conn:
        if _ble_connect_ms==0:
            _ble_connect_ms=time.ticks_ms()
    else:
        _ble_connect_ms=0
        _heart_signal_seen=False
        _heart_last_good=0

    if not FAKE_HEART_ENABLED:
        heart_bpm_out=heart_bpm
        return heart_bpm_out
    if heart_bpm>0:
        _heart_signal_seen=True
        # 真实心率下限修正: <70 取个位+70 (保持在 70 以上), 否则原样. 与服务器一致.
        v=(heart_bpm%10)+70 if heart_bpm<70 else heart_bpm
        _heart_last_good=v
        heart_bpm_out=v
    elif _heart_signal_seen:
        heart_bpm_out=_heart_last_good
    elif _ble_connect_ms and time.ticks_diff(time.ticks_ms(),_ble_connect_ms)>=HEART_WARMUP_MS:
        heart_bpm_out=_fake_heart_bpm()
    else:
        heart_bpm_out=0
    return heart_bpm_out


def read_heart_sensor():
    global heart_bpm,heart_last_beat,heart_rate_spot,heart_ir,heart_beat_seen,heart_debug_last
    global heart_bpm_last_valid,heart_empty_reads
    global heart_debug_calc,heart_debug_delta,heart_debug_raw_bpm,heart_debug_samples
    heart_debug_calc=False
    heart_debug_delta=0
    heart_debug_raw_bpm=0
    heart_debug_samples=0
    if heart_sensor is None or heart_check_for_beat is None:
        heart_bpm=0
        heart_ir=0
        _heart_debug("not_ready",0,False,0)
        return
    try:
        heart_sensor.check()
        _record_i2c_success('heart')
        if not heart_sensor.available():
            # 连续空读视为 FIFO 溢出锁死, clear_fifo 复位指针自恢复; 正常出数时恒不触发.
            heart_empty_reads+=1
            if heart_empty_reads>=HEART_RECOVER_EMPTY:
                try:
                    heart_sensor.clear_fifo()
                except Exception:
                    pass
                heart_empty_reads=0
            _heart_debug("no_sample",heart_ir,False,heart_bpm)
            return
        heart_empty_reads=0
        beat=False
        beat_seen=False
        finger_seen=False
        while heart_sensor.available():
            ir=heart_sensor.get_fifo_ir()
            heart_ir=ir
            heart_debug_samples+=1
            heart_sensor.next_sample()
            now=time.ticks_ms()
            if ir < MAX30102_FINGER_IR_THRESHOLD:
                continue
            finger_seen=True
            if heart_bpm_last_valid and time.ticks_diff(now,heart_bpm_last_valid)>HEART_BPM_HOLD_MS:
                heart_bpm=0
            beat=heart_check_for_beat(ir)
            heart_beat_seen=beat
            if beat:
                beat_seen=True
                if heart_last_beat:
                    delta=time.ticks_diff(now,heart_last_beat)
                    heart_debug_delta=delta
                    if delta>0:
                        bpm=60/(delta/1000.0)
                        heart_debug_raw_bpm=int(bpm)
                        if bpm>20 and bpm<255:
                            heart_debug_calc=True
                            heart_rates[heart_rate_spot]=int(bpm)
                            heart_rate_spot=(heart_rate_spot+1)%MAX30102_RATE_SIZE
                            total=0
                            count=0
                            for r in heart_rates:
                                if r>0:
                                    total+=r
                                    count+=1
                            heart_bpm=total//count if count else int(bpm)
                            heart_bpm_last_valid=now
                heart_last_beat=now
        if not finger_seen:
            heart_bpm=0
            heart_beat_seen=False
            _heart_debug("no_finger",heart_ir,False,heart_bpm)
            return
        now=time.ticks_ms()
        if heart_bpm_last_valid and time.ticks_diff(now,heart_bpm_last_valid)>HEART_BPM_HOLD_MS:
            heart_bpm=0
        _heart_debug("ok",heart_ir,beat_seen,heart_bpm)
    except Exception as e:
        heart_bpm=0
        # recover=False: 4Hz 连续抽取下, 心率单次 I2C 错误不重建总线(避免波及 IMU/AHT).
        _record_i2c_failure('heart',e,I2C_MAX30102_FAIL_LIMIT,False)
        _heart_debug("error:"+str(e),heart_ir,False,heart_bpm)


def _heart_debug(state,ir,beat,bpm):
    global heart_debug_last
    if not HEART_DEBUG:
        return
    try:
        now=time.ticks_ms()
        if (not beat) and (not heart_debug_calc) and time.ticks_diff(now,heart_debug_last)<HEART_DEBUG_INTERVAL_MS:
            return
        heart_debug_last=now
        print("HEART state={} ir={} samples={} beat={} calc={} delta_ms={} raw_bpm={} avg={} bpm={}".format(
            state,ir,heart_debug_samples,beat,heart_debug_calc,heart_debug_delta,
            heart_debug_raw_bpm,heart_rates,bpm))
    except:
        pass


def try_network():
    global net,net_ok
    if net_ok:
        return True
    try:
        net=quectel.Network()
        net.init()
        if net.is_connected():
            net_ok=True
            return True
    except:
        pass
    return False


def _ack(sock,topic,ok,detail=''):
    msg="ACK:{}:{}".format(topic,'ok' if ok else 'fail')
    if detail:
        msg += "," + str(detail)
    try:
        sock.send((msg+"\n").encode())
    except:
        pass


def _try_call(fn,arg):
    try:
        fn(arg)
        return True,'ok'
    except TypeError:
        try:
            fn(arg.encode('gbk','ignore'))
            return True,'ok_gbk'
        except Exception as e:
            return False,'type:'+str(e)
    except Exception as e:
        return False,str(e)


def _try_call0(fn):
    try:
        fn()
        return True,'ok'
    except Exception as e:
        return False,str(e)


def _safe_phone(v):
    n=(v or '').strip()
    if not n:
        return ''
    if n[0]=='+':
        return n if n[1:].isdigit() else ''
    return n if n.isdigit() else ''


def _voice_cb(id,direction,state,number):
    # Keep callback lightweight; detailed state is printed by firmware if enabled.
    try:
        print("voice evt:",id,direction,state,number)
    except:
        pass


def _audio_cb(evt):
    try:
        print("audio evt:",evt)
    except:
        pass


def _get_voice_obj():
    global voice_obj,voice_inited
    if voice_obj is None:
        if not hasattr(quectel,'Voice'):
            return None,'no_voice_class'
        try:
            voice_obj=quectel.Voice()
        except Exception as e:
            return None,'voice_new:'+str(e)
    if not voice_inited:
        try:
            try:
                r=voice_obj.init(_voice_cb)
            except TypeError:
                r=voice_obj.init()
            if (r is False) or (r==-1):
                return None,'voice_init_ret:'+str(r)
        except Exception as e:
            return None,'voice_init:'+str(e)
        voice_inited=True
    return voice_obj,'Voice'


def _invoke_call_api(num):
    try:
        v,name=_get_voice_obj()
        if v is None:
            return False,name
        if not hasattr(v,'dial'):
            return False,name+'.no_dial'
        ok,msg=_try_call(getattr(v,'dial'),num)
        return ok,name+'.dial:'+str(msg)
    except Exception as e:
        return False,'call_api_exc:'+str(e)


def _invoke_call_ctrl(action):
    v,name=_get_voice_obj()
    if v is None:
        return False,name
    n='hangup' if action=='hangup' else 'answer'
    if not hasattr(v,n):
        return False,name+'.no_'+n
    ok,msg=_try_call0(getattr(v,n))
    return ok,name+'.{}:{}'.format(n,msg)


def _invoke_tts_api(text):
    global tts_audio
    if not text:
        return False,'empty_text'
    tts_lock.acquire()
    try:
        if tts_audio is None:
            tts_audio=quectel.Audio()
            try:
                r=tts_audio.init(_audio_cb)
            except TypeError:
                r=tts_audio.init()
            except Exception as e:
                tts_audio=None
                return False,'Audio.init:'+str(e)
            if (r is False) or (r==-1):
                tts_audio=None
                return False,'Audio.init:'+str(r)
            for n,v in (('tts_set_volume',TTS_DEFAULT_VOLUME),('set_speaker_volume',SPEAKER_DEFAULT_VOLUME)):
                if hasattr(tts_audio,n):
                    try:
                        getattr(tts_audio,n)(v)
                    except Exception as e:
                        print(n+" failed:",e)
        for n in ('tts_play','play_tts','speak','tts'):
            if hasattr(tts_audio,n):
                ok,msg=_try_call(getattr(tts_audio,n),text)
                return ok,'Audio.{}:{}'.format(n,msg)
    except Exception as e:
        return False,str(e)
    finally:
        tts_lock.release()
    return False,'no_tts_api'


def _invoke_sms_api(num,text):
    # 碰撞短信: quectel.SMS().send(number,text) -> True/False, then deinit.
    # 与拨号一样走 EC200U(AT); 本函数在下行处理(tcp_send 的 at_lock 段)内被调用,
    # 外层再用 tts_lock 与 Voice/TTS 互斥, 不需额外 AT 加锁.
    try:
        if not hasattr(quectel,'SMS'):
            return False,'no_sms_class'
        try:
            sms=quectel.SMS()
        except Exception as e:
            return False,'sms_new:'+str(e)
        try:
            ret=sms.send(num,text)
        finally:
            try:
                sms.deinit()
            except:
                pass
        ok=bool(ret) and (ret is not False) and (ret!=-1)
        return ok,'sms_ret:'+str(ret)
    except Exception as e:
        return False,'sms_exc:'+str(e)


def _cfg_read():
    for p in CRASH_CFG_PATHS:
        try:
            f=open(p)
            try:
                return f.read()
            finally:
                f.close()
        except:
            pass
    return None


def _cfg_write(s):
    for p in CRASH_CFG_PATHS:
        try:
            f=open(p,"w")
            try:
                f.write(s)
                return True
            finally:
                f.close()
        except:
            pass
    return False


def load_crash_cfg():
    global crash_cfg
    try:
        raw=_cfg_read()
        if not raw:
            print("Crash cfg: none on flash, using defaults")
            return
        data=json.loads(raw)
        if isinstance(data,dict):
            for k in list(crash_cfg.keys()):
                if k in data:
                    crash_cfg[k]=data[k]
        print("Crash cfg loaded:",crash_cfg)
    except Exception as e:
        print("Crash cfg load skip:",e)


def save_crash_cfg():
    try:
        ok=_cfg_write(json.dumps(crash_cfg))
        print("Crash cfg saved" if ok else "Crash cfg save: no writable path")
        return ok
    except Exception as e:
        print("Crash cfg save failed:",e)
        return False


def _apply_crash_cfg(data):
    # 合并下发的配置(任意子集), 号码做合法化, 然后落盘.
    if not isinstance(data,dict):
        return False
    for k in ('call_en','sms_en'):
        if k in data:
            crash_cfg[k]=bool(data[k])
    for k in ('call_num','sms_num'):
        if k in data:
            crash_cfg[k]=_safe_phone(data[k])
    if 'sms_text' in data:
        crash_cfg['sms_text']=str(data['sms_text'])
    if 'threshold' in data:
        try:
            crash_cfg['threshold']=float(data['threshold'])
        except:
            pass
    for k in ('confirm','cooldown_ms'):
        if k in data:
            try:
                crash_cfg[k]=int(data[k])
            except:
                pass
    save_crash_cfg()
    return True


def do_crash_response(g):
    # 本地碰撞响应: 按各自开关拨号 + 发纯文本短信(不附 GPS, 避免超长).
    # 安全关键: 尽量拿到 AT 锁后再发, 与 BLE/GNSS/TCP 串行.
    print("[CRASH] g={:.2f} trigger call_en={} sms_en={}".format(
        g,crash_cfg.get('call_en'),crash_cfg.get('sms_en')))
    got=False
    for _ in range(20):  # 最多等 ~2s 抢 AT 锁
        if _at_try_begin("crash"):
            got=True
            break
        time.sleep_ms(100)
    try:
        if crash_cfg.get('call_en') and crash_cfg.get('call_num'):
            try:
                tts_lock.acquire()
                try:
                    ok,msg=_invoke_call_api(crash_cfg['call_num'])
                finally:
                    tts_lock.release()
                print("[CRASH] call:",ok,msg)
            except Exception as e:
                print("[CRASH] call exc:",e)
        if crash_cfg.get('sms_en') and crash_cfg.get('sms_num'):
            try:
                txt=crash_cfg.get('sms_text') or '检测到碰撞，请求救援！'
                tts_lock.acquire()
                try:
                    ok,msg=_invoke_sms_api(crash_cfg['sms_num'],txt)
                finally:
                    tts_lock.release()
                print("[CRASH] sms:",ok,msg)
            except Exception as e:
                print("[CRASH] sms exc:",e)
    finally:
        if got:
            _at_end(AT_SLOW_COOLDOWN_MS)


def _start_crash_pending(g):
    # 达阈值: 先 TTS 播报 + 开 15s 取消窗口(不立即拨号/短信).
    global crash_pending,crash_pending_until_ms,crash_pending_g,crash_alarm_active,crash_alarm_until_ms
    if crash_pending:
        return
    crash_pending=True
    crash_pending_g=g
    crash_pending_until_ms=time.ticks_add(time.ticks_ms(),CRASH_ALERT_DELAY_MS)
    # 启动红灯报警: 左右灯条闪红, 持续 CRASH_ALARM_DURATION_MS(默认60s)
    crash_alarm_active=True
    crash_alarm_until_ms=time.ticks_add(time.ticks_ms(),CRASH_ALARM_DURATION_MS)
    try:
        if ws2812_light is not None and ws2812_light_ready and hasattr(ws2812_light,'set_alarm'):
            ws2812_light.set_alarm(True)
    except Exception as e:
        print("[CRASH] alarm on failed:",e)
    print("[CRASH] g={:.2f} -> 预警 TTS + {}s可取消 + 红灯报警{}s".format(
        g,CRASH_ALERT_DELAY_MS//1000,CRASH_ALARM_DURATION_MS//1000))
    # 清蓝牙取消位(窗口开始, 避免用到上一次的残留)
    try:
        if helmet_ble is not None and hasattr(helmet_ble,'clear_crash_cancel'):
            helmet_ble.clear_crash_cancel()
    except Exception:
        pass
    # TTS 预警(best-effort; _invoke_tts_api 内部已用 tts_lock, 不要再包一层)
    try:
        ok,msg=_invoke_tts_api(CRASH_TTS_TEXT)
        print("[CRASH] tts:",ok,msg)
    except Exception as e:
        print("[CRASH] tts exc:",e)


def _stop_crash_alarm():
    global crash_alarm_active
    crash_alarm_active=False
    try:
        if ws2812_light is not None and hasattr(ws2812_light,'set_alarm'):
            ws2812_light.set_alarm(False)
    except Exception as e:
        print("[CRASH] alarm off failed:",e)


def _crash_pending_tick():
    # 每 250ms 调: 15s 内检测蓝牙取消(停拨号/短信/红灯); 红灯报警 60s 到期停.
    global crash_pending,crash_cooldown_until_ms
    now=time.ticks_ms()
    # --- 15s 取消/拨号窗口(取消位仅在此窗口内检测) ---
    if crash_pending:
        cancelled=False
        try:
            if (helmet_ble is not None and hasattr(helmet_ble,'get_crash_cancel')
                    and helmet_ble.get_crash_cancel()):
                cancelled=True
        except Exception:
            pass
        if cancelled:
            crash_pending=False
            crash_cooldown_until_ms=0   # 取消(误报)后允许后续再次触发
            try:
                helmet_ble.clear_crash_cancel()
            except Exception:
                pass
            _stop_crash_alarm()
            print("[CRASH] 蓝牙取消, 停红灯/不拨号/不发短信")
        elif time.ticks_diff(now,crash_pending_until_ms)>=0:
            crash_pending=False
            print("[CRASH] 15s 未取消, 触发拨号+短信(红灯继续)")
            do_crash_response(crash_pending_g)
    # --- 红灯报警 60s 到期 -> 停 ---
    if crash_alarm_active and time.ticks_diff(now,crash_alarm_until_ms)>=0:
        _stop_crash_alarm()
        print("[CRASH] 红灯报警结束(60s)")


def _crash_check_once():
    # 在 upload_loop 单线程内调用(与 read_sensors 共用 I2C, 无跨线程竞争).
    # 纯只读采样: 读失败就静默跳过, 不触发 I2C 恢复/停 BLE 等副作用,
    # I2C 健康仍由 1Hz 的 read_sensors 维护, 避免快采路径打扰 AT.
    global crash_hits,crash_cooldown_until_ms,crash_last_g
    if imu is None:
        return
    try:
        ax,ay,az=imu.acceleration
    except:
        return
    # 方式A: 4Hz 更新遥测用加速度(与碰撞是否启用无关).
    try:
        sensor_data['ax']=round(ax,3)
        sensor_data['ay']=round(ay,3)
        sensor_data['az']=round(az,3)
    except:
        pass
    if crash_pending or crash_alarm_active:
        return   # 预警/红灯报警期间暂停新的碰撞检测
    if not CRASH_WATCH_ENABLED:
        return
    if not (crash_cfg.get('call_en') or crash_cfg.get('sms_en')):
        return
    try:
        g=(ax*ax+ay*ay+az*az)**0.5
    except:
        return
    crash_last_g=g
    now=time.ticks_ms()
    if crash_cooldown_until_ms and time.ticks_diff(now,crash_cooldown_until_ms)<0:
        return
    try:
        thr=float(crash_cfg.get('threshold',25.0) or 25.0)
    except:
        thr=25.0
    if g<thr:
        crash_hits=0
        return
    crash_hits+=1
    try:
        need=int(crash_cfg.get('confirm',1) or 1)
    except:
        need=1
    if crash_hits<need:
        return
    crash_hits=0
    try:
        cd=int(crash_cfg.get('cooldown_ms',30000) or 30000)
    except:
        cd=30000
    crash_cooldown_until_ms=time.ticks_add(now,cd)
    _start_crash_pending(g)   # 不立即拨号/短信: 先 TTS + 15s 取消窗口


def _wait_with_crash_watch(total_s, since_ms=None):
    # 自适应等待: 到 since_ms(本轮开始)+total_s 为止, 使整轮周期≈total_s(扣掉本轮已耗时),
    # 遥测才能接近 REPORT_HZ; 期间连续抽心率(方案②) + IMU 4Hz/碰撞快采.
    # 本轮已超时则至少采一次即返回(不额外阻塞) -> 链路慢时自然降速, 不会超发压垮 AT.
    try:
        base=since_ms if since_ms is not None else time.ticks_ms()
        end=time.ticks_add(base,int(total_s*1000))
    except:
        time.sleep(total_s)
        return
    while True:
        # _crash_check_once 内部: IMU 4Hz 写遥测(总是) + 碰撞判定(仅 CRASH_WATCH_ENABLED+已配置启用)
        _crash_check_once()
        _crash_pending_tick()   # 碰撞预警 15s 取消窗口的检测/到期触发
        try:
            read_heart_sensor()
        except Exception:
            pass
        rem=time.ticks_diff(end,time.ticks_ms())
        if rem<=0:
            break
        time.sleep_ms(rem if rem<CRASH_SAMPLE_MS else CRASH_SAMPLE_MS)


def _handle_downlink(line,sock):
    global phone_number
    if line == 'PING':
        try:
            sock.send(b'PONG\n')
        except:
            pass
        return
    if line.startswith('CFG:CRASH:'):
        # 本地碰撞配置下发(仅网页点保存时发): CFG:CRASH:<json>
        try:
            data=json.loads(line[10:])
            if _apply_crash_cfg(data):
                _ack(sock,'CFG',True,'crash_saved')
            else:
                _ack(sock,'CFG',False,'bad_json')
        except Exception as e:
            _ack(sock,'CFG',False,'crash_exc:'+str(e))
        return
    if line.startswith('CFG:PHONE:'):
        n=_safe_phone(line[10:])
        if n:
            phone_number=n
            _ack(sock,'CFG_PHONE',True,'saved')
        else:
            _ack(sock,'CFG_PHONE',False,'invalid_phone')
        return
    if line.startswith('CALL:HANGUP'):
        try:
            tts_lock.acquire()
            try:
                ok,msg=_invoke_call_ctrl('hangup')
            finally:
                tts_lock.release()
            _ack(sock,'CALL',ok,'hangup_'+str(msg))
        except Exception as e:
            _ack(sock,'CALL',False,'hangup_exc:'+str(e))
        return
    if line.startswith('CALL:ANSWER'):
        try:
            tts_lock.acquire()
            try:
                ok,msg=_invoke_call_ctrl('answer')
            finally:
                tts_lock.release()
            _ack(sock,'CALL',ok,'answer_'+str(msg))
        except Exception as e:
            _ack(sock,'CALL',False,'answer_exc:'+str(e))
        return
    if line.startswith('CALL:'):
        try:
            raw=(line[5:] or '').strip()
            if raw:
                n=_safe_phone(raw)
                if not n:
                    _ack(sock,'CALL',False,'invalid_phone')
                    return
                phone_number=n
            if not phone_number:
                _ack(sock,'CALL',False,'no_phone')
                return
            tts_lock.acquire()
            try:
                ok,msg=_invoke_call_api(phone_number)
            finally:
                tts_lock.release()
            _ack(sock,'CALL',ok,str(msg))
        except Exception as e:
            _ack(sock,'CALL',False,'call_exc:'+str(e))
            return
        return
    if line.startswith('SMS:'):
        # 协议: SMS:<number>:<text>  (text 可含中文与 https:// 链接, 仅按首个 ':' 切分号码)
        try:
            rest=line[4:]
            if ':' in rest:
                raw_num,text=rest.split(':',1)
            else:
                raw_num,text='',''
            num=_safe_phone(raw_num)
            if not num:
                _ack(sock,'SMS',False,'invalid_phone')
                return
            if not text:
                _ack(sock,'SMS',False,'empty_text')
                return
            tts_lock.acquire()
            try:
                ok,msg=_invoke_sms_api(num,text)
            finally:
                tts_lock.release()
            _ack(sock,'SMS',ok,str(msg))
        except Exception as e:
            _ack(sock,'SMS',False,'sms_cmd_exc:'+str(e))
        return
    if line.startswith('TTS:'):
        ok,msg=_invoke_tts_api((line[4:] or '').strip())
        _ack(sock,'TTS',ok,msg)


def _poll_downlink(sock,rx_buf):
    if sock is None:
        return rx_buf,False
    try:
        # Critical: never block upload loop here.
        # Some firmware may ignore previous settimeout(), so enforce non-block poll each call.
        try:
            sock.settimeout(0)
        except:
            try:
                sock.setblocking(False)
            except:
                # Can't switch to non-block mode on this firmware; skip downlink this round.
                return rx_buf,True
        data=sock.recv(256)
        if not data:
            return rx_buf,False
        rx_buf += data
        while b'\n' in rx_buf:
            line,rx_buf = rx_buf.split(b'\n',1)
            t=line.strip().decode('utf-8','ignore')
            if t:
                try:
                    _handle_downlink(t,sock)
                except Exception as e:
                    print("downlink cmd error:",e)
                    if t.startswith('CALL'):
                        _ack(sock,'CALL',False,'cmd_exc:'+str(e))
                    elif t.startswith('TTS:'):
                        _ack(sock,'TTS',False,'cmd_exc:'+str(e))
        return rx_buf,True
    except Exception as e:
        s=str(e).lower()
        if ('timed out' in s) or ('eagain' in s) or ('11' in s) or ('would block' in s) or ('10035' in s):
            return rx_buf,True
        print("downlink error:",e)
        return rx_buf,False


def connect_tcp():
    if not net_ok:
        if not try_network():
            return None
    sock=None
    try:
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        sock.connect((SERVER_HOST,SERVER_PORT))
        try:
            sock.settimeout(0.1)
        except:
            pass
        try:
            sock.send(b'CMD:LISTEN\n')
        except:
            pass
        return sock
    except:
        if sock:
            try:
                sock.close()
            except:
                pass
        return None


def connect_tcp_with_ble_gate(reason):
    # BLE no longer stops around TCP connect: the old QIOPEN timeouts were
    # caused by the WS2812 right-strip pin severing PG9/USART6_RX, not by
    # BLE/AT contention. Stopping BLE here would kick connected centrals on
    # every TCP reconnect. Keep only the AT lock serialization.
    if not _at_try_begin("tcp_connect"):
        return None
    try:
        return connect_tcp()
    finally:
        _at_end(AT_SLOW_COOLDOWN_MS)


def diag_network_probe(label):
    global net,net_ok
    try:
        print("[DIAG] network probe start:",label)
        n=quectel.Network()
        n.init()
        ok=n.is_connected()
        net=n
        net_ok=ok
        print("[DIAG] network probe done label={} connected={}".format(label,ok))
        return ok
    except Exception as e:
        net_ok=False
        print("[DIAG] network probe failed label={} err={}".format(label,e))
        return False


def diag_gnss_probe_once(g,label):
    try:
        print("[DIAG] gnss probe start:",label)
        loc=g.get_location()
        print("[DIAG] gnss probe done label={} loc={}".format(label,loc))
        return loc is not None
    except Exception as e:
        print("[DIAG] gnss probe failed label={} err={}".format(label,e))
        return False


def diag_tcp_probe_once(label):
    print("[DIAG] tcp probe start:",label)
    diag_network_probe(label+"_net")
    s=connect_tcp()
    if s is None:
        print("[DIAG] tcp probe failed:",label)
        return False
    try:
        print("[DIAG] tcp probe connected:",label)
        return True
    finally:
        try:
            s.close()
        except:
            pass


def diag_start_ble(step_limit=0, probe=False):
    global helmet_ble,helmet_ble_ready
    try:
        import helmet_ble as _helmet_ble
        helmet_ble=_helmet_ble
        print("[DIAG] BLE start step_limit={} probe={}".format(step_limit,probe))
        helmet_ble_ready=helmet_ble.start(step_limit=step_limit,probe=probe)
        print("[DIAG] BLE start result:",helmet_ble_ready)
        if helmet_ble_ready and step_limit == 0:
            init_light_control()
        return helmet_ble_ready
    except Exception as e:
        helmet_ble=None
        helmet_ble_ready=False
        print("[DIAG] BLE start failed:",e)
        return False


def run_diag_mode():
    global running
    print("[DIAG] mode:",DIAG_MODE)
    init_sensors()

    if DIAG_MODE == "no_ble":
        print("[DIAG] no_ble: running normal GNSS/TCP/audio loop without BLE boot")
        _thread.stack_size(4096)
        _thread.start_new_thread(upload_loop,())
        try:
            _thread.stack_size(16384)
            _thread.start_new_thread(audio_loop,())
            print("[DIAG] audio thread started")
        except Exception as e:
            print("[DIAG] audio thread disabled:",e)
        while running:
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
        return

    if DIAG_MODE == "ble_at_probe":
        diag_start_ble(0,False)
        while running:
            diag_network_probe("after_ble")
            time.sleep_ms(DIAG_PROBE_INTERVAL_MS)
        return

    if DIAG_MODE == "ble_gnss_probe":
        diag_start_ble(0,False)
        g=quectel.GNSS()
        try:
            g.start()
        except Exception as e:
            print("[DIAG] gnss start failed:",e)
        while running:
            diag_gnss_probe_once(g,"after_ble")
            time.sleep_ms(DIAG_PROBE_INTERVAL_MS)
        return

    if DIAG_MODE == "ble_tcp_probe":
        diag_start_ble(0,False)
        while running:
            diag_tcp_probe_once("after_ble_raw")
            time.sleep_ms(DIAG_TCP_INTERVAL_MS)
        return

    if DIAG_MODE == "ble_step_probe":
        diag_start_ble(DIAG_BLE_STEP_LIMIT,True)
        diag_network_probe("after_ble_step")
        g=quectel.GNSS()
        try:
            g.start()
        except Exception as e:
            print("[DIAG] gnss start failed after step:",e)
        while running:
            diag_network_probe("step_loop")
            diag_gnss_probe_once(g,"step_loop")
            time.sleep_ms(DIAG_PROBE_INTERVAL_MS)
        return

    print("[DIAG] unknown mode, stopping:",DIAG_MODE)


def upload_loop():
    global gnss,running
    gnss=quectel.GNSS()
    gnss.start()
    sock=None
    rx_buf=b''
    n=0
    net_done=False
    last_loc=None
    last_gps_query_ms=None
    next_reconnect_ms=0
    boot_ms=time.ticks_ms()
    iv=1.0/REPORT_HZ
    while running:
        try:
            busy=is_audio_busy()
            at_slow_used=False
            loop_start=time.ticks_ms()  # 本轮开始, 用于自适应等待凑满周期
            if busy and sock:
                try:
                    sock.close()
                except:
                    pass
                sock=None
                rx_buf=b''
            if busy:
                time.sleep(0.5)
                continue
            # Try network once after boot delay. Use time, not loop count.
            if (not busy) and (not net_done) and time.ticks_diff(time.ticks_ms(),boot_ms)>=NETWORK_START_DELAY_MS:
                net_done=True
                sock=connect_tcp_with_ble_gate("network_start")
                at_slow_used=True
            read_sensors()
            maybe_restart_helmet_ble_after_audio()
            maybe_restart_helmet_ble_after_tcp()
            maybe_restart_helmet_ble()
            loc=last_loc
            if (not busy) and (not at_slow_used):
                now_ms=time.ticks_ms()
                if last_gps_query_ms is None or time.ticks_diff(now_ms,last_gps_query_ms)>=GPS_QUERY_INTERVAL_MS:
                    # Root cause of the old "BLE breaks AT" failures was the
                    # WS2812 right-strip pin stealing PG9/USART6_RX, not BLE/AT
                    # contention. GNSS may run while BLE advertises.
                    if _at_try_begin("gnss"):
                        try:
                            last_gps_query_ms=now_ms
                            fresh_loc=gnss.get_location()
                            if fresh_loc:
                                last_loc=fresh_loc
                                loc=fresh_loc
                            at_slow_used=True
                        finally:
                            _at_end(AT_GNSS_COOLDOWN_MS)
            n+=1
            update_heart_output()   # 刷新对外心率(真实/假值/预热), 供上传+BLE+LCD 统一使用
            s=sensor_data
            if loc:
                line='{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}'.format(
                    s['ax'],s['ay'],s['az'],s['ldr'],
                    loc['latitude'],loc['longitude'],
                    loc['altitude'],loc['speed_kmh'],
                    loc['hdop'],loc['satellites'],
                    loc['fix_mode'],loc['utc_time'],
                    s['temp'],s['humi'],heart_bpm_out)
            else:
                line='{},{},{},{},0,0,0,0,0,0,--,000000,{},{},{}'.format(
                    s['ax'],s['ay'],s['az'],s['ldr'],
                    s['temp'],s['humi'],heart_bpm_out)
            if not at_slow_used:
                if send_helmet_ble(loc):
                    _at_wait_ready(AT_COOLDOWN_MS+200)
            if n%2==0:
                update_lcd(loc)
            # 方式B: 不再因 at_slow_used(GNSS轮) 跳过遥测发送; 只有音频占用才跳过.
            if busy:
                _wait_with_crash_watch(iv,loop_start)
                continue
            if sock and _at_try_begin("tcp_send"):
                try:
                    try:
                        sock.send((line+'\n').encode())
                    except:
                        try:
                            sock.close()
                        except:
                            pass
                        sock=None
                    if sock:
                        rx_buf,ok=_poll_downlink(sock,rx_buf)
                        if not ok:
                            try:
                                sock.close()
                            except:
                                pass
                            sock=None
                finally:
                    _at_end(AT_COOLDOWN_MS)
            if sock is None and net_ok:
                now=time.ticks_ms()
                if time.ticks_diff(now,next_reconnect_ms)>=0:
                    sock=connect_tcp_with_ble_gate("reconnect")
                    if sock is None:
                        next_reconnect_ms=time.ticks_add(now,RECONNECT_INTERVAL*1000)
                    else:
                        next_reconnect_ms=0
            _wait_with_crash_watch(iv,loop_start)
        except:
            time.sleep(1)
    if sock:
        sock.close()
    gnss.stop()


def run_audio_autostart():
    global running
    try:
        import audio_record_uploader
        print("Audio autostart: main thread")
        task=audio_record_uploader.RecordUploader(busy_cb=set_audio_busy)
        task.loop()
    except KeyboardInterrupt:
        running=False
    except Exception as e:
        print("Audio autostart failed:",e)
        try:
            sys.print_exception(e)
        except:
            pass


def audio_loop():
    global running
    while running:
        try:
            import audio_record_uploader
            print("Audio autostart: thread")
            task=audio_record_uploader.RecordUploader(busy_cb=set_audio_busy)
            task.loop()
        except Exception as e:
            print("Audio thread failed:",e)
            try:
                sys.print_exception(e)
            except:
                pass
            time.sleep(3)


def main():
    global running,helmet_ble_boot_after_ms
    if DIAG_MODE != "normal":
        run_diag_mode()
        return
    load_crash_cfg()
    init_sensors()
    if HELMET_BLE_ENABLED:
        helmet_ble_boot_after_ms=time.ticks_add(time.ticks_ms(),HELMET_BLE_BOOT_DELAY_MS)
        print("Helmet BLE/light boot delayed {} ms".format(HELMET_BLE_BOOT_DELAY_MS))
    _thread.stack_size(4096)
    _thread.start_new_thread(upload_loop,())
    try:
        time.sleep(1)
        try:
            _thread.stack_size(16384)
            _thread.start_new_thread(audio_loop,())
            print("Audio thread started")
        except Exception as e:
            print("Audio thread start failed, fallback main:",e)
            run_audio_autostart()
        while running:
            maybe_start_helmet_ble_boot()
            poll_light_commands()
            tick_light_control()
            time.sleep_ms(LIGHT_TICK_MS)
    except KeyboardInterrupt:
        running=False
        time.sleep(3)


main()
