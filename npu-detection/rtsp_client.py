#!/usr/bin/env python3
"""独立进程: 拉 MaixCam RTSP(TCP交错) -> 解包 H264 -> Annex-B 写 stdout。
与主识别进程分离, 消除 GIL 争用。"""
import socket, struct, time, sys, os
import sys
HOST = sys.argv[1] if len(sys.argv)>1 else "192.168.3.161"
PORT = 8554
URL = f"rtsp://{HOST}:{PORT}/live"
SC = b"\x00\x00\x00\x01"
out = sys.stdout.buffer
s = socket.socket(); s.settimeout(8); s.connect((HOST, PORT)); cseq = [0]
def cmd(t):
    cseq[0] += 1; s.sendall(t.format(c=cseq[0]).encode()); time.sleep(0.3)
    try: return s.recv(2048).decode("utf-8", "replace")
    except: return ""
cmd(f"DESCRIBE {URL} RTSP/1.0\r\nCSeq: {{c}}\r\nAccept: application/sdp\r\n\r\n")
sr = cmd(f"SETUP {URL}/track0 RTSP/1.0\r\nCSeq: {{c}}\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\n\r\n")
sess = ""
for ln in sr.split("\r\n"):
    if ln.lower().startswith("session:"): sess = ln.split(":",1)[1].split(";")[0].strip()
cmd(f"PLAY {URL} RTSP/1.0\r\nCSeq: {{c}}\r\nSession: {sess}\r\n\r\n")
buf = b""; fu = b""; pending = []
def need(n):
    global buf
    while len(buf) < n:
        try: d = s.recv(65536)
        except: return False
        if not d: return False
        buf += d
    return True
try:
    while True:
        if not need(4): break
        if buf[0] != 0x24:
            i = buf.find(b"\r\n\r\n"); buf = buf[i+4:] if i >= 0 else b""; continue
        ln = struct.unpack(">H", buf[2:4])[0]; ch = buf[1]
        if not need(4+ln): break
        pkt = buf[4:4+ln]; buf = buf[4+ln:]
        if ch != 0 or len(pkt) < 13: continue
        pl = pkt[12:]
        if not pl: continue
        nt = pl[0] & 0x1F
        if 1 <= nt <= 23:
            pending.append(SC + pl)
        elif nt == 28:
            f = pl[1]
            if f & 0x80: fu = bytes([(pl[0] & 0xE0) | (f & 0x1F)]) + pl[2:]
            else: fu += pl[2:]
            if f & 0x40 and fu: pending.append(SC + fu); fu = b""
        elif nt == 24:
            p = pl[1:]
            while len(p) >= 2:
                sz = struct.unpack(">H", p[:2])[0]; p = p[2:]
                if len(p) < sz: break
                pending.append(SC + p[:sz]); p = p[sz:]
        # 批量写(减少 syscall), RTP marker 位(帧尾)时 flush
        marker = (pkt[1] & 0x80) != 0
        if marker and pending:
            out.write(b"".join(pending)); out.flush(); pending = []
except (BrokenPipeError, KeyboardInterrupt):
    pass
finally:
    s.close()
