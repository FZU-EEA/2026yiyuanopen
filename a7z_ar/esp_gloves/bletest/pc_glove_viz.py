# -*- coding: utf-8 -*-
"""PC glove visualizer: receive BLE notify frames (spec 21/22), show hand
orientation (complementary filter on raw IMU) + 5 finger bend bars.

Usage:
  python pc_glove_viz.py               # GUI (matplotlib 3D hand + bars)
  python pc_glove_viz.py --headless 20 # decode-only self test for N seconds
"""
import asyncio
import binascii
import math
import struct
import sys
import threading
import time

from bleak import BleakScanner, BleakClient

TARGET_MAC = '00:9C:17:26:48:59'
TARGET_NAMES = ('glove_L', 'glove_R', 'FCM360W', 'FCM360W_CLI')

state = {
    'bend': [0, 0, 0, 0, 0],
    'acc': (0, 0, 1000),       # mg
    'gyr': (0, 0, 0),          # 0.01 dps
    'rpy': [0.0, 0.0, 0.0],    # roll, pitch, yaw (rad)
    'seq': -1,
    'lost': 0,
    'frames': 0,
    'fps': 0.0,
    'connected': False,
    'last_t': None,
}


def crc8(d):
    c = 0
    for x in d:
        c ^= x
        for _ in range(8):
            c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


_cal = [[None, None] for _ in range(5)]
# divider polarity: True = raw value DROPS when the finger bends
_INVERT = [True, True, True, True, True]


def _norm(i, raw):
    """Per-finger auto min/max calibration: device ships raw values."""
    c = _cal[i]
    if raw <= 0:
        return 0
    if c[0] is None or raw < c[0]:
        c[0] = raw
    if c[1] is None or raw > c[1]:
        c[1] = raw
    span = max(c[1] - c[0], 30)
    v = max(0, min(1000, (raw - c[0]) * 1000 // span))
    return 1000 - v if _INVERT[i] else v


def decode(data):
    """Binary frame (C firmware) or hex ASCII (CLI bridge) -> fields."""
    if data[:1] == b'\xab':
        raw = data                                   # native binary framing
    else:
        try:
            raw = binascii.unhexlify(data)
        except Exception:
            return False
    if len(raw) < 4 or raw[0] != 0xAB or raw[-1] != 0x5A:
        return False
    ln = raw[1]
    if len(raw) != ln + 4 or crc8(raw[1:2 + ln]) != raw[2 + ln]:
        return False
    p = raw[2:2 + ln]
    if ln < 24:
        return False
    hdr, seq, gesture, flags = p[0], p[1], p[2], p[3]
    bend = struct.unpack('<5H', p[4:14])
    if ln >= 36:
        acc = struct.unpack('<3h', p[24:30])
        gyr = struct.unpack('<3h', p[30:36])
    else:
        acc, gyr = state['acc'], (0, 0, 0)

    if state['seq'] >= 0:
        gap = (seq - state['seq'] - 1) & 0xFF
        if gap:
            state['lost'] += gap
    state['seq'] = seq
    state['bend'] = [_norm(i, v) for i, v in enumerate(bend)]
    state['acc'] = acc
    state['gyr'] = gyr
    state['frames'] += 1
    _fuse()
    return True


_gyro_bias = {'n': 0, 'sum': [0, 0, 0], 'bias': [0.0, 0.0, 0.0]}


def _fuse():
    """Complementary filter: accel fixes roll/pitch, gyro integrates all.
    First 40 frames assumed stationary -> gyro bias estimate."""
    now = time.time()
    dt = 0.0 if state['last_t'] is None else min(now - state['last_t'], 0.2)
    state['last_t'] = now
    gb = _gyro_bias
    if gb['n'] < 40:
        for i in range(3):
            gb['sum'][i] += state['gyr'][i]
        gb['n'] += 1
        if gb['n'] == 40:
            gb['bias'] = [s / 40.0 for s in gb['sum']]
            print('[VIZ] gyro bias (0.01dps):', ['%.0f' % b for b in gb['bias']])
        return
    ax, ay, az = state['acc']
    gx, gy, gz = [(v - b) / 100.0 * math.pi / 180.0
                  for v, b in zip(state['gyr'], gb['bias'])]  # rad/s
    r, p, y = state['rpy']
    r += gx * dt
    p += gy * dt
    y += gz * dt
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    if 300 < norm < 1700:  # accel trustworthy (near 1 g)
        acc_r = math.atan2(ay, az)
        acc_p = math.atan2(-ax, math.sqrt(ay * ay + az * az))
        a = 0.98
        r = a * r + (1 - a) * acc_r
        p = a * p + (1 - a) * acc_p
    state['rpy'] = [r, p, y]


def on_notify(_h, data):
    decode(bytes(data))


async def ble_task():
    while True:
        found = {'addr': None}
        ev = asyncio.Event()

        def det(d, ad):
            name = ad.local_name or d.name or ''
            if d.address.upper() == TARGET_MAC or name in TARGET_NAMES:
                if found['addr'] is None:
                    found['addr'] = d.address
                    ev.set()

        sc = BleakScanner(detection_callback=det)
        await sc.start()
        try:
            await asyncio.wait_for(ev.wait(), timeout=20.0)
        except asyncio.TimeoutError:
            pass
        await sc.stop()
        if not found['addr']:
            print('[VIZ] glove not found, rescanning...')
            continue
        try:
            tmp = BleakClient(found['addr'])
            await tmp.unpair()
        except Exception:
            pass
        try:
            async with BleakClient(found['addr'], timeout=15.0,
                                   winrt=dict(use_cached_services=False)) as c:
                subs = 0
                for s in c.services:
                    for ch in s.characteristics:
                        u = str(ch.uuid)
                        if ('2a2f' in u or '9d6f5b3a0002' in u) and (
                                'notify' in ch.properties or 'indicate' in ch.properties):
                            try:
                                await c.start_notify(ch, on_notify)
                                subs += 1
                            except Exception:
                                pass
                print('[VIZ] connected, subscriptions:', subs)
                state['connected'] = True
                t0 = time.time()
                n0 = state['frames']
                while c.is_connected:
                    await asyncio.sleep(1.0)
                    n1 = state['frames']
                    state['fps'] = (n1 - n0) / (time.time() - t0)
                    t0, n0 = time.time(), n1
        except Exception as e:
            print('[VIZ] link exc:', repr(e))
        state['connected'] = False
        print('[VIZ] disconnected, reconnecting...')
        await asyncio.sleep(1.0)


def start_ble_thread():
    th = threading.Thread(target=lambda: asyncio.run(ble_task()), daemon=True)
    th.start()


# ----------------------------- GUI -----------------------------

def run_gui():
    import numpy as np
    import matplotlib.pyplot as plt
    from matplotlib.animation import FuncAnimation
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    fig = plt.figure('FCM360W Glove Live', figsize=(11, 6))
    try:
        import matplotlib
        mgr = plt.get_current_fig_manager()
        bk = matplotlib.get_backend().lower()
        if 'tk' in bk:
            mgr.window.wm_geometry('+80+60')       # pin on-screen
        elif 'qt' in bk:
            mgr.window.move(80, 60)
    except Exception:
        pass
    ax3 = fig.add_subplot(1, 2, 1, projection='3d')
    axb = fig.add_subplot(1, 2, 2)

    # static axes set up ONCE (no cla() per frame -- that was the render lag)
    ax3.set_xlim(-8, 14)
    ax3.set_ylim(-11, 11)
    ax3.set_zlim(-11, 11)

    fingers_y = (-3, -1, 1, 3)          # index..pinky bases on palm edge
    bars = axb.bar(['thumb', 'index', 'middle', 'ring', 'pinky'],
                   [0] * 5, color='#3a7bd5')
    axb.set_ylim(0, 1000)
    axb.set_title('Bend (0=straight, 1000=flexed)')
    txt = axb.text(0.02, 0.95, '', transform=axb.transAxes, va='top',
                   family='monospace')

    palm0 = np.array([[0, -4, 0], [8, -4, 0], [8, 4, 0], [0, 4, 0]], dtype=float)
    palm_art = Poly3DCollection([palm0], alpha=0.45,
                                facecolor='#cda077', edgecolor='k')
    ax3.add_collection3d(palm_art)
    finger_arts = []
    for color in ('#d54', '#3a7bd5', '#3a7bd5', '#3a7bd5', '#3a7bd5'):
        ln, = ax3.plot([0], [0], [0], '-o', color=color,
                       linewidth=4, markersize=4)
        finger_arts.append(ln)
    title = ax3.set_title('')

    # display smoothing: render eases toward the latest sample (masks the
    # ~12 Hz / round-robin stair-steps without adding much latency)
    disp = {'bend': [0.0] * 5, 'rpy': [0.0, 0.0, 0.0]}
    ALPHA = 0.85       # minimal smoothing: latency matters more than polish

    def rot_matrix(r, p, y):
        cr, sr = math.cos(r), math.sin(r)
        cp, sp = math.cos(p), math.sin(p)
        cy, sy = math.cos(y), math.sin(y)
        Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
        Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
        Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
        return Rz @ Ry @ Rx

    def finger_pts(base, direction, bend):
        d = np.array(direction, dtype=float)
        d /= np.linalg.norm(d)
        phi = bend / 1000.0 * math.radians(100)
        pts = [np.array(base, dtype=float)]
        for seg_len, ang in ((3.0, phi * 0.5), (2.5, phi)):
            dirc = d * math.cos(ang) + np.array([0, 0, -1.0]) * math.sin(ang)
            pts.append(pts[-1] + dirc * seg_len)
        return np.array(pts)

    bases = [((3, -4, 0), (0.55, -0.84, 0))] + [
        ((8, fy, 0), (1, 0, 0)) for fy in fingers_y]

    def draw(_):
        for i in range(5):
            disp['bend'][i] += ALPHA * (state['bend'][i] - disp['bend'][i])
        for i in range(3):
            disp['rpy'][i] += ALPHA * (state['rpy'][i] - disp['rpy'][i])

        R = rot_matrix(*disp['rpy'])
        palm_art.set_verts([palm0 @ R.T])
        for ln, (base, dirv), b in zip(finger_arts, bases, disp['bend']):
            q = finger_pts(base, dirv, b) @ R.T
            ln.set_data_3d(q[:, 0], q[:, 1], q[:, 2])
        title.set_text('hand pose  (roll %.0f  pitch %.0f  yaw %.0f deg)'
                       % tuple(math.degrees(v) for v in disp['rpy']))
        for bar, v in zip(bars, disp['bend']):
            bar.set_height(v)
        txt.set_text('link : %s\nfps  : %5.1f\nseq  : %d  lost %d\nacc  : %s mg'
                     % ('UP' if state['connected'] else 'down', state['fps'],
                        state['seq'], state['lost'], str(state['acc'])))
        return [palm_art, title, txt] + finger_arts + list(bars)

    _anim = FuncAnimation(fig, draw, interval=33, cache_frame_data=False)
    plt.tight_layout()
    plt.show()


# --------------------------- headless ---------------------------

def run_headless(seconds):
    t_end = time.time() + seconds
    while time.time() < t_end:
        time.sleep(1.0)
        r, p, y = [math.degrees(v) for v in state['rpy']]
        print('[VIZ] fps=%5.1f frames=%d lost=%d bend0=%4d acc=%s rpy=(%.0f,%.0f,%.0f)'
              % (state['fps'], state['frames'], state['lost'],
                 state['bend'][0], str(state['acc']), r, p, y), flush=True)
    print('[VIZ] headless done: frames=%d lost=%d' %
          (state['frames'], state['lost']))


if __name__ == '__main__':
    start_ble_thread()
    if '--headless' in sys.argv:
        i = sys.argv.index('--headless')
        dur = float(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 20.0
        run_headless(dur)
    else:
        run_gui()
