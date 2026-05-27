import os
ROOTS = ['C:/Program Files', 'C:/Program Files (x86)', 'C:/Users/Neko', 'E:/', 'D:/']
SKIP_SUB = ['windows', 'recycle', 'system volume', 'windowsapps', 'node_modules', '.git', '__pycache__']
hits = []
for root in ROOTS:
    if not os.path.isdir(root):
        continue
    for dp, dn, fn in os.walk(root):
        dl = dp.lower().replace('\\', '/')
        if any(s in dl for s in SKIP_SUB):
            dn.clear(); continue
        depth = dp[len(root):].count(os.sep)
        if depth > 5:
            dn.clear(); continue
        for n in fn:
            ln = n.lower()
            if ln.endswith('.exe') and ('nekoray' in ln or 'nekobox' in ln or 'sing-box' in ln):
                hits.append(os.path.join(dp, n))
        if len(hits) >= 50: break
    if len(hits) >= 50: break
for h in hits:
    print(h)
print('total:', len(hits))
