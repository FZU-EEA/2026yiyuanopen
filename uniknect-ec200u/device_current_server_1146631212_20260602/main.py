"""Sensor+GPS+LCD Upload - UniKnect MicroPython"""
import quectel
import usocket as socket
import machine
import time
import _thread
import sys

SERVER_HOST = '114.66.31.212'
SERVER_PORT = 9001
REPORT_HZ = 10
MAX_GPS_WAIT = 120
RECONNECT_INTERVAL = 5
MAX30102_ENABLED = True
MAX30102_I2C_ADDR = 0x57
MAX30102_FINGER_IR_THRESHOLD = 50000
MAX30102_RATE_SIZE = 10
HEART_DEBUG = True
HEART_DEBUG_INTERVAL_MS = 1000
HEART_BPM_HOLD_MS = 10000
TTS_DEFAULT_VOLUME = 80
SPEAKER_DEFAULT_VOLUME = 8

gnss=None;net=None;running=True;ldr=None;imu=None;aht=None;lcd=None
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
W=0xFFFF;B=0x0000;G=0x07E0;R=0xF800;CY=0x07FF;OR=0xFD20;GY=0x4A49;BL=0x001F;HD=0x18E3
net_ok=False
audio_busy=False
tts_audio=None
tts_lock=_thread.allocate_lock()
phone_number=''
voice_obj=None
voice_inited=False


def set_audio_busy(v):
    global audio_busy
    nv=bool(v)
    if audio_busy != nv:
        audio_busy=nv
        print("audio_busy:",audio_busy)
    else:
        audio_busy=nv


def is_audio_busy():
    return audio_busy


def init_sensors():
    global ldr,imu,aht,lcd
    ldr=machine.ADC(machine.Pin('C5'))
    i2c=machine.I2C(1,freq=400000)
    init_heart_sensor(i2c)
    try:
        from lis2dh12 import LIS2DH12
        imu=LIS2DH12(i2c)
    except:
        imu=None
    try:
        from ahtx0 import AHT20
        aht=AHT20(i2c)
    except:
        aht=None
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
            print("MAX30102 not found")
            return
        sensor.setup(power_level=0x1F,sample_average=4,led_mode=2,
                     sample_rate=100,pulse_width=411,adc_range=4096)
        heart_sensor=sensor
        heart_check_for_beat=check_for_beat
        print("MAX30102 ready")
    except Exception as e:
        heart_sensor=None
        heart_check_for_beat=None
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
        bpm='--' if heart_bpm<=0 else '{:3d}'.format(heart_bpm)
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
        lcd.show_string(130,30,"{}  ".format(bpm),R if heart_bpm>0 else GY,B,12)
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


def read_sensors():
    global sensor_data
    lv=(ldr.read_u16()>>4)&0xFFF
    ax,ay,az=0,0,0
    if imu:
        try:
            ax,ay,az=imu.acceleration
        except:
            pass
    t,h=0,0
    if aht:
        try:
            t=aht.temperature
            h=aht.relative_humidity
        except:
            pass
    sensor_data={'ax':round(ax,3),'ay':round(ay,3),'az':round(az,3),
                 'ldr':lv,'temp':round(t,1),'humi':round(h,1)}
    read_heart_sensor()


def read_heart_sensor():
    global heart_bpm,heart_last_beat,heart_rate_spot,heart_ir,heart_beat_seen,heart_debug_last
    global heart_bpm_last_valid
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
        if not heart_sensor.available():
            _heart_debug("no_sample",heart_ir,False,heart_bpm)
            return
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


def _handle_downlink(line,sock):
    global phone_number
    if line == 'PING':
        try:
            sock.send(b'PONG\n')
        except:
            pass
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


def upload_loop():
    global gnss,running
    gnss=quectel.GNSS()
    gnss.start()
    sock=None
    rx_buf=b''
    n=0
    net_done=False
    last_loc=None
    next_reconnect_ms=0
    iv=1.0/REPORT_HZ
    while running:
        try:
            busy=is_audio_busy()
            if busy and sock:
                try:
                    sock.close()
                except:
                    pass
                sock=None
                rx_buf=b''
            # Try network once after 30s of running
            if (not busy) and (not net_done) and n>150:
                net_done=True
                try_network()
                sock=connect_tcp()
            read_sensors()
            loc=last_loc if busy else None
            if not busy:
                loc=gnss.get_location()
                if loc:
                    last_loc=loc
            n+=1
            s=sensor_data
            if loc:
                line='{},{},{},{},{},{},{},{},{},{},{},{},{},{},{}'.format(
                    s['ax'],s['ay'],s['az'],s['ldr'],
                    loc['latitude'],loc['longitude'],
                    loc['altitude'],loc['speed_kmh'],
                    loc['hdop'],loc['satellites'],
                    loc['fix_mode'],loc['utc_time'],
                    s['temp'],s['humi'],heart_bpm)
            else:
                line='{},{},{},{},0,0,0,0,0,0,--,000000,{},{},{}'.format(
                    s['ax'],s['ay'],s['az'],s['ldr'],
                    s['temp'],s['humi'],heart_bpm)
            if n%2==0:
                update_lcd(loc)
            if busy:
                time.sleep(iv)
                continue
            if sock:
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
            if sock is None and net_ok:
                now=time.ticks_ms()
                if time.ticks_diff(now,next_reconnect_ms)>=0:
                    sock=connect_tcp()
                    if sock is None:
                        next_reconnect_ms=time.ticks_add(now,RECONNECT_INTERVAL*1000)
                    else:
                        next_reconnect_ms=0
            time.sleep(iv)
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
    global running
    init_sensors()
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
            time.sleep(1)
    except KeyboardInterrupt:
        running=False
        time.sleep(3)


main()
