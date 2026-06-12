# -*- coding: utf-8 -*-
import json
import requests

H = {'User-Agent': 'Mozilla/5.0'}
PROXIES = {'http': 'http://10.24.79.1:5555', 'https': 'http://10.24.79.1:5555'}

# 1) full download_content of CH343SER for file URL pattern
EP = 'https://developer.quectel.com/wp-admin/admin-ajax.php'
payload = {
    'action': 'get_download_list', 'category': '', 'product_category': '',
    'develop_category': '', 'keywords': 'CH343', 'page': '1', 'page_num': '5',
    'orderby': 'date', 'order': 'desc',
}
r = requests.post(EP, data=payload, timeout=40, headers=H)
for it in (r.json().get('data') or {}).get('data') or []:
    print(json.dumps(it.get('download_content'), ensure_ascii=False, default=str)[:1500])

# 2) wayback CDX via proxy
for q, mt in [
    ('quectel.com', 'domain'),
]:
    try:
        cr = requests.get(
            'http://web.archive.org/cdx/search/cdx',
            params={'url': q, 'matchType': mt, 'output': 'json', 'limit': '80',
                    'collapse': 'urlkey', 'filter': 'urlkey:.*fcm360.*'},
            timeout=90, headers=H, proxies=PROXIES)
        print('=== CDX %s -> %s ===' % (q, cr.status_code))
        print(cr.text[:4000])
    except Exception as e:
        print(q, 'ERR', repr(e))
