# -*- coding: utf-8 -*-
import re
import requests

H = {'User-Agent': 'Mozilla/5.0'}

for url in [
    'https://developer.quectel.com/?s=FCM360W',
    'https://www.quectel.com/download-zone/?searched=FCM360W',
    'https://www.quectel.com/download_zone/?keyword=FCM360W',
]:
    try:
        r = requests.get(url, timeout=40, headers=H)
        html = r.text
        print('===', url, r.status_code, 'len', len(html), '===')
        hits = sorted(set(re.findall(r'href=["\']([^"\']*[Ff][Cc][Mm]360[^"\']*)["\']', html)))
        for h in hits[:15]:
            print('  link:', h)
        files = sorted(set(re.findall(r'(https?://[^"\']+\.(?:zip|bin|rar|7z))', html)))
        for f in files[:15]:
            print('  file:', f)
        if not hits and not files:
            n = html.upper().count('FCM360')
            print('  FCM360 text occurrences:', n)
    except Exception as e:
        print(url, 'ERR', repr(e))
