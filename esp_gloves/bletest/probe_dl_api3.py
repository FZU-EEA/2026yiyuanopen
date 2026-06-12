# -*- coding: utf-8 -*-
import json
import re
import requests

H = {'User-Agent': 'Mozilla/5.0'}
r = requests.get('https://developer.quectel.com/resource-download?cid=15&keyword=FCM360W', timeout=30, headers=H)
html = r.text
# find FCM360 mentions in embedded JSON (product categories)
for m in re.finditer(r'FCM360', html):
    seg = html[max(0, m.start() - 300):m.start() + 200]
    print('--- at', m.start(), '---')
    print(seg)
    print()
