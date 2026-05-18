import request, uos
r = request.get("https://www.u25204.nyat.app:33879/ota/client.py")
print("status=", r.status_code)
f = open("/usr/ec800m_client.py", "wb")
total = 0
for chunk in r.content:
    n = f.write(chunk)
    if n:
        total += n
f.close()
print("total=", total, "size=", uos.stat("/usr/ec800m_client.py")[6])
