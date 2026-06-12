# -*- coding: UTF-8 -*-
# wifi_ap.py - debug WiFi AP for FCM360W (QuecPython v1.12)
# API confirmed against the official fcm360w_demo (network.WLAN / AP_MODE).
# Use for bench debugging only (e.g. telnet/log access); the glove product
# path is BLE-only -- keep the AP off in production to save power/RF slots.

import network
import modem


def start_ap(ssid_prefix='glove-dbg', password='12345678'):
    """Bring up the AP. SSID gets a MAC suffix so two gloves don't collide.
    Returns the nic object (nic.ifconfig() for the address)."""
    nic = network.WLAN(network.AP_MODE)
    suffix = modem.getDevMAC().replace(':', '')[-4:]
    ssid = ssid_prefix + '-' + suffix
    nic.mode(network.AP_MODE)
    nic.config(ap_ssid=ssid, ap_password=password)
    nic.active(True)
    print('[ap] ssid=%s pwd=%s ifconfig=%s' % (ssid, password, str(nic.ifconfig())))
    return nic


def stop_ap(nic):
    try:
        nic.disconnect()
        print('[ap] stopped')
    except Exception as e:
        print('[ap] stop exc:', e)
