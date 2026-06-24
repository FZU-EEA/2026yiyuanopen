# -*- coding: utf-8 -*-
"""PC-as-bridge: COM89 *judged* frame stream -> COM88 'ble notify' (DUMB FORWARD).

The glove-to-A7Z link is ALWAYS Bluetooth (BLE notify, handle 19). This bridge is
NOT a data wire -- it only stands in, during dev, for the tiny on-glove UART2->UART0
loopback that lets the QuecPython program reach the chip's CLI BLE radio (QuecPython's
own BLE API is broken on the FCM360W). The A7Z never sees a wire; it sees pure BLE.

Judgment now lives ON the glove (glove_fw_judged.py): the glove emits ready-made
"F,<hex>,<bits>" frames (per-finger bend booleans + raw IMU, FLAG_CALIBRATED set).
This bridge forwards the hex UNCHANGED -- no normalization, no calibration here.
"""
import os
import re
import time

import serial

HERE = os.path.dirname(os.path.abspath(__file__))
# on-device judged streamer (prints "F,<80-hex>,<bits>"); injected over the REPL
PAYLOAD = os.path.join(HERE, '..', 'glove_fw_judged.py')
NOTIFY_HANDLE = 19
ADV_CMD = b'ble start_adv 1 0x30 0x30 7\r\n'

PORTS = {}   # open serial handles, force-closed by main() between sessions


def cli_cmd(cli, cmd, wait=2.0, token=b'OK'):
    cli.reset_input_buffer()
    cli.write(cmd.encode() + b'\r\n')
    end = time.time() + wait
    buf = b''
    while time.time() < end:
        n = cli.in_waiting
        if n:
            buf += cli.read(n)
            if token in buf or b'ERROR' in buf:
                break
        else:
            time.sleep(0.02)
    ok = token in buf
    print('[CLI] %-35s -> %s' % (cmd, 'OK' if ok else 'FAIL'))
    return ok


def cli_init(cli):
    cli_cmd(cli, 'ble_switch_mode ecr_ble_cmd')
    cli_cmd(cli, 'ble init 0')
    cli_cmd(cli, 'ble start_adv 1 0x30 0x30 7', token=b'adv activity success')


def repl_alive(repl):
    for attempt in range(4):
        repl.reset_input_buffer()
        repl.write(b'\x03')          # interrupt any running stream payload
        time.sleep(0.4)
        repl.write(b'\r\n')
        acc = b''
        t0 = time.time()
        while time.time() - t0 < 1.2:
            n = repl.in_waiting
            if n:
                acc += repl.read(n)
                if b'>>>' in acc:
                    return True
            else:
                time.sleep(0.05)
        print('[BRIDGE] REPL busy, retry interrupt (%d)' % attempt)
    return False


def main():
    while True:
        try:
            run_session()
        except serial.SerialException as e:
            print('[BRIDGE] serial lost (%s) -> reopen in 5 s' % e)
        except RuntimeError as e:
            print('[BRIDGE] session failed (%s) -> retry in 5 s' % e)
        except Exception as e:
            print('[BRIDGE] unexpected exc (%r) -> restart in 5 s' % e)
        for k in list(PORTS):
            try:
                PORTS.pop(k).close()
            except Exception:
                pass
        time.sleep(5)


def run_session():
    # ---- COM88: CLI bring-up ----
    cli = serial.Serial('COM88', 115200, timeout=0.05)
    PORTS['cli'] = cli
    cli_init(cli)

    # ---- COM89: REPL liveness, self-heal via module reboot if deaf ----
    repl = serial.Serial('COM89', 115200, timeout=0.05)
    PORTS['repl'] = repl
    for cycle in range(3):
        if repl_alive(repl):
            break
        print('[BRIDGE] REPL deaf -> rebooting module via CLI (cycle %d)' % cycle)
        cli.write(b'reboot\r\n')
        time.sleep(10)
        cli.reset_input_buffer()
        cli_init(cli)
    else:
        cli.close()
        repl.close()
        raise RuntimeError('COM89 REPL not responding even after reboots')
    repl.write(b'\x05')
    time.sleep(0.4)
    repl.read(repl.in_waiting or 1)
    p = open(PAYLOAD, 'rb').read().replace(b'\r\n', b'\n')
    for i in range(0, len(p), 128):
        repl.write(p[i:i + 128])
        time.sleep(0.02)
        if repl.in_waiting:
            repl.read(repl.in_waiting)
    repl.write(b'\x04')
    print('[BRIDGE] sensor payload injected, streaming...')

    conn = -1
    subscribed = False
    line_buf = b''
    cli_buf = b''
    frame_n = 0
    sent_n = 0
    last_bits = ''
    t_stat = time.time()

    while True:
        # ---- CLI events ----
        n = cli.in_waiting
        if n:
            cli_buf += cli.read(n)
            while b'\n' in cli_buf:
                idx = cli_buf.find(b'\n')
                line = cli_buf[:idx]
                cli_buf = cli_buf[idx + 1:]
                if b'Connect Success, conn_handle =' in line:
                    m = re.search(rb'= (0x[0-9a-fA-F]+|\d+)', line)
                    conn = int(m.group(1), 0) if m else 1
                    print('[BRIDGE] BLE connected, conn =', conn)
                elif b'Disconnect_Reason' in line:
                    print('[BRIDGE] BLE disconnected, re-adv')
                    conn = -1
                    subscribed = False
                    cli.write(ADV_CMD)
                elif b'Char handle:0x14' in line:
                    subscribed = True
                    print('[BRIDGE] central subscribed -> forwarding frames')

        # ---- judged frame lines: "F,<hex>,<bits>" -> forward hex unchanged ----
        n = repl.in_waiting
        if n:
            line_buf += repl.read(n)
        while b'\n' in line_buf:
            idx = line_buf.find(b'\n')
            line = line_buf[:idx].strip()
            line_buf = line_buf[idx + 1:]
            if not line.startswith(b'F,'):
                continue
            parts = line.split(b',')
            if len(parts) < 2 or not parts[1]:
                continue
            hex_frame = parts[1].strip()
            last_bits = parts[2].decode('ascii', 'replace') if len(parts) > 2 else ''
            frame_n += 1
            if conn >= 0 and subscribed:
                cli.write(b'ble notify %d %d ' % (conn, NOTIFY_HANDLE)
                          + hex_frame + b'\r\n')
                sent_n += 1

        if time.time() - t_stat >= 5.0:
            print('[BRIDGE] judged %.1f/s  notify %.1f/s  conn=%d sub=%d  bits=%s'
                  % (frame_n / 5.0, sent_n / 5.0, conn, subscribed, last_bits))
            frame_n = 0
            sent_n = 0
            t_stat = time.time()
        time.sleep(0.002)


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('[BRIDGE] stopped')
