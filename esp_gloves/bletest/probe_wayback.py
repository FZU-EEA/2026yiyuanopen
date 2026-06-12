# -*- coding: utf-8 -*-
import requests

H = {'User-Agent': 'Mozilla/5.0'}

# 1) CH343SER item detail for URL pattern
EP = 'https://developer.quectel.com/wp-admin/admin-ajax.php'
payload = {
    'action': 'get_download_list', 'category': '', 'product_category': '',
    'develop_category': '', 'keywords': 'CH343', 'page': '1', 'page_num': '10',
    'orderby': 'date', 'order': 'desc',
}
r = requests.post(EP, data=payload, timeout=40, headers=H)
for it in (r.json().get('data') or {}).get('data') or []:
    print('TITLE:', it.get('title'))
    for k in sorted(it.keys()):
        v = str(it.get(k))
        if len(v) > 160:
            v = v[:160] + '...'
        print('   %s = %s' % (k, v))

# 2) wayback CDX search for FCM360W files
for q in [
    'python.quectel.com*fcm360*',
    'developer.quectel.com*fcm360*',
    'images.quectel.com*fcm360*',
]:
    try:
        cr = requests.get(
            'http://web.archive.org/cdx/search/cdx',
            params={'url': q, 'matchType': 'domain' if q.startswith('python') else 'prefix',
                    'output': 'json', 'limit': '50', 'collapse': 'urlkey'},
            timeout=60, headers=H)
        print('=== CDX %s -> %s ===' % (q, cr.status_code))
        print(cr.text[:2000])
    except Exception as e:
        print(q, 'ERR', repr(e))
