# -*- coding: utf-8 -*-
import requests

EP = 'https://developer.quectel.com/wp-admin/admin-ajax.php'
H = {'User-Agent': 'Mozilla/5.0'}

def page(p, cat=''):
    payload = {
        'action': 'get_download_list', 'category': cat, 'product_category': '',
        'develop_category': '', 'keywords': '', 'page': str(p), 'page_num': '100',
        'orderby': 'date', 'order': 'desc',
    }
    r = requests.post(EP, data=payload, timeout=40, headers=H)
    return r.json().get('data') or {}

d1 = page(1)
total = int(d1.get('total_page') or 1)
print('total_page:', total, 'first rows:', len(d1.get('data') or []))
rows = list(d1.get('data') or [])
for p in range(2, min(total, 40) + 1):
    rows.extend(list(page(p).get('data') or []))
print('all rows:', len(rows))

hits = [it for it in rows if 'FCM360' in str(it.get('title', '')).upper() or 'FCM360' in str(it.get('description', '')).upper()]
print('FCM360 hits:', len(hits))
for it in hits:
    print('-', it.get('title'))
    for k in ('download_url', 'url', 'file', 'link', 'download_link', 'attachment'):
        if it.get(k):
            print('   ', k, '=', it.get(k))
    print('    keys:', sorted(it.keys()))
