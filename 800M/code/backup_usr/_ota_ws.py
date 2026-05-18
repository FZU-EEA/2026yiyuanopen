import request,uos;r=request.get("https://www.u25204.nyat.app:33879/ota/ws_client.py");print("st=",r.status_code);f2=open("/usr/ec800m_ws_client.py","wb");t=0
for c in r.content:t+=f2.write(c)
f2.close();print("ok=",t)