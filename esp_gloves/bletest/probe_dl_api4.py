# -*- coding: utf-8 -*-
import re
import requests

H = {'User-Agent': 'Mozilla/5.0'}

# step 1: module catalog page -> find product detail links / ids
r = requests.get('https://developer.quectel.com/modules-cat/fcm360w-series', timeout=30, headers=H)
html = r.text
print('catalog status', r.status_code, 'len', len(html))
for m in re.finditer(r'FCM360W', html):
    seg = html[max(0, m.start() - 250):m.start() + 250]
    seg = re.sub(r'\s+', ' ', seg)
    print('---', seg[:480])

links = sorted(set(re.findall(r'href=["\']([^"\']*(?:fcm360|module)[^"\']*)["\']', html, re.I)))
print('links:', links[:20])
ids = sorted(set(re.findall(r'(?:pid|product_id|term_id|post_id)["\'=: ]+(\d{1,6})', html)))
print('ids:', ids[:30])
