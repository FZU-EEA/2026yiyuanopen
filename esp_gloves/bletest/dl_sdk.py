# -*- coding: utf-8 -*-
import sys
import requests

H = {'User-Agent': 'Mozilla/5.0'}
TARGET = r'E:\2026socchina\fcm360\ecr6600_sdk.zip'
GH = 'https://github.com/NonPIayerCharacter/ecr6600/archive/refs/heads/main.zip'
GH2 = 'https://github.com/NonPIayerCharacter/ecr6600/archive/refs/heads/master.zip'

mirrors = [
    'https://ghproxy.net/',
    'https://mirror.ghproxy.com/',
    'https://gh-proxy.com/',
    'https://ghfast.top/',
    '',  # direct as last resort
]

for gh in (GH, GH2):
    for m in mirrors:
        url = m + gh
        try:
            print('try:', url[:90])
            r = requests.get(url, timeout=180, headers=H, stream=True)
            if r.status_code != 200:
                print('  status', r.status_code)
                continue
            n = 0
            with open(TARGET, 'wb') as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
                    n += len(chunk)
            if n < 10000:
                print('  too small (%d), skip' % n)
                continue
            print('SAVED', n, 'bytes from', url[:90])
            sys.exit(0)
        except Exception as e:
            print('  ERR', repr(e)[:120])
print('ALL FAILED')
sys.exit(1)
