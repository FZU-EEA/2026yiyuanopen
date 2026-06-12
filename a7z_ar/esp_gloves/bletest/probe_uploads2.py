# -*- coding: utf-8 -*-
import requests

H = {'User-Agent': 'Mozilla/5.0'}
hosts = ['https://developer.quectel.com']
names = [
    'QPY_OCPU_BETA0002_FCM360W_FW.zip',
    'QPY_OCPU_BETA0003_FCM360W_FW.zip',
    'QPY_OCPU_V0001_FCM360W_FW.zip',
    'QPY_OCPU_V0002_FCM360W_FW.zip',
    'FCM360WAAR02A01M04_OCPU_QPY.zip',
    'FCM360WAAR02A01M05_OCPU_QPY.zip',
    'FCM360WAAR02A02M04_OCPU_QPY.zip',
    'QPY_OCPU_FCM360W_FW.zip',
    'EswinFlashTool.zip',
    'FCM360W_EswinFlashTool.zip',
]
months = ['2024/%02d' % m for m in range(4, 13)] + ['2025/%02d' % m for m in range(1, 13)] + ['2026/%02d' % m for m in range(1, 7)]

found = []
sess = requests.Session()
for host in hosts:
    for ym in months:
        for name in names:
            url = '%s/wp-content/uploads/%s/%s' % (host, ym, name)
            try:
                r = sess.head(url, timeout=10, headers=H, allow_redirects=False)
                if r.status_code == 200:
                    print('HIT', r.headers.get('Content-Length'), url)
                    found.append(url)
            except Exception:
                pass
print('done, hits:', len(found))
