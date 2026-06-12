# -*- coding: utf-8 -*-
import re
import requests

H = {'User-Agent': 'Mozilla/5.0'}
r = requests.get('https://developer.quectel.com/modules-cat/fcm360w-series', timeout=40, headers=H)
html = r.text
print('status', r.status_code, 'len', len(html))

acts = sorted(set(re.findall(r"action\s*[:=]\s*['\"]([a-z_]{4,40})['\"]", html)))
print('actions:', acts)

# any inline JSON with slugs / ids
for pat in [r"(cat_id|cid|term_id|cat)\s*[:=]\s*['\"]?(\d{1,6})", r"slug['\"]?\s*[:=]\s*['\"]([a-z0-9\-_]+)"]:
    hits = sorted(set(re.findall(pat, html)))
    print(pat[:25], '->', hits[:25])

# urls in scripts
urls = sorted(set(re.findall(r"url\s*[:=]\s*['\"]([^'\"]+)['\"]", html)))
print('urls:', urls[:25])
