# -*- coding: utf-8 -*-
import re
import requests

H = {'User-Agent': 'Mozilla/5.0'}
r = requests.get('https://developer.quectel.com/resource-download?cid=15&keyword=FCM360W', timeout=30, headers=H)
html = r.text
print('status', r.status_code, 'len', len(html))
acts = sorted(set(re.findall(r'action["\'\s:=]+([a-z_]{6,40})', html)))
print('actions:', acts[:50])
ajax = sorted(set(re.findall(r'(admin-ajax\.php[^"\']*)', html)))
print('ajax:', ajax[:10])
apis = sorted(set(re.findall(r'(/wp-json/[^"\'\)\s]+)', html)))
print('wpjson:', apis[:20])
scripts = sorted(set(re.findall(r'src=["\']([^"\']+\.js[^"\']*)', html)))
for s in scripts:
    if any(k in s.lower() for k in ('download', 'resource', 'app', 'main', 'chunk')):
        print('js:', s)
