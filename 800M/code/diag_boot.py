import uos
print("--CFG--", open("/usr/system_config.json").read())
print("--LS /usr--")
for e in uos.ilistdir("/usr"):
    print(" ", e[0], e[3])
print("--LOG_HEAD--")
print(open("/usr/boot.log").read()[:1000])
print("--LOG_TAIL--")
print(open("/usr/boot.log").read()[-800:])
print("--END--")
