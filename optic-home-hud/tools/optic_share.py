"""OPTIC HUD static-file LAN share over HTTPS.

Reason for HTTPS: navigator.bluetooth (Web Bluetooth) requires a secure
context. Plain http:// from a LAN IP is NOT a secure context per W3C spec,
so phones can't use the BLE remote unless the page is served over HTTPS,
localhost, or file://. We pick HTTPS with a self-signed cert generated on
first run.

Browser will warn "Not Secure"; tap Advanced -> Proceed to continue.

Files served: /usr/share/optic-hud/ (remote.html, screens, etc.)
Port: 8443
"""
from __future__ import annotations
import os, ssl, subprocess, sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = "/usr/share/optic-hud"
PORT = 8443
CERT = "/usr/share/optic-hud/optic-share.pem"

def ensure_cert() -> None:
    if os.path.isfile(CERT) and os.path.getsize(CERT) > 0:
        return
    print(f"[*] generating self-signed cert -> {CERT}")
    subprocess.check_call([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-days", "3650",
        "-keyout", CERT, "-out", CERT,
        "-subj", "/CN=optic-hud",
        "-addext", "subjectAltName=DNS:optic-hud,DNS:radxa-cubie-a7z,IP:192.168.3.203",
    ])
    os.chmod(CERT, 0o644)

def main() -> None:
    os.chdir(ROOT)
    ensure_cert()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT)
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), SimpleHTTPRequestHandler)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    print(f"[+] OPTIC share HTTPS on https://0.0.0.0:{PORT}  root={ROOT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()

if __name__ == "__main__":
    main()
