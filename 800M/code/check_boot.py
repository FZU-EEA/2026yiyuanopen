import uos
print("---/usr listing---")
for e in uos.ilistdir("/usr"):
    print(" ", e[0], "sz=", e[3])
print("---system_config.json---")
try:
    f = open("/usr/system_config.json")
    print(f.read())
    f.close()
except Exception as e:
    print("sys cfg err:", repr(e))
print("---main.py head---")
try:
    f = open("/usr/main.py")
    print(f.read()[:400])
    f.close()
except Exception as e:
    print("main.py err:", repr(e))
