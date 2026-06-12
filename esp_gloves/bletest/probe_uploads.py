# -*- coding: utf-8 -*-
import requests

H = {'User-Agent': 'Mozilla/5.0'}
hosts = ['https://python.quectel.com', 'https://developer.quectel.com']
names = [
    'QPY_OCPU_FCM360W_FW.zip',
    'QPY_OCPU_FCM360W_FW_V0001.zip',
    'QPY_OCPU_FCM360W_FW_V0002.zip',
    'FCM360WAAR02A01M04_OCPU_QPY.zip',
    'QPY_OCPU_BETA0001_FCM360W_FW.zip',
]
months = ['2024/%02d' % m for m in range(4, 13)] + ['2025/%02d' % m for m in range(1, 7)]

found = []
sess = requests.Session()
for host in hosts:
    for ym in months:
        for name in names:
            url = '%s/wp-content/uploads/%s/%s' % (host, ym, name)
            try:
                r = sess.head(url, timeout=12, headers=H, allow_redirects=False)
                if r.status_code == 200:
                    print('HIT', r.headers.get('Content-Length'), url)
                    found.append(url)
            except Exception:
                pass
print('done, hits:', len(found))
