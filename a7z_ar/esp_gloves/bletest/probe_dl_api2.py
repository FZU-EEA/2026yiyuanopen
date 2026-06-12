# -*- coding: utf-8 -*-
import requests

H = {'User-Agent': 'Mozilla/5.0'}
r = requests.get('https://developer.quectel.com/resource-download?cid=15&keyword=FCM360W', timeout=30, headers=H)
html = r.text
i = html.find('get_download_list')
while i != -1:
    print('--- occurrence at', i, '---')
    print(html[max(0, i - 700):i + 900])
    print()
    i = html.find('get_download_list', i + 1)
