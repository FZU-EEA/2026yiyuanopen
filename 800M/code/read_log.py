try:
    f = open("/usr/boot.log")
    d = f.read()
    f.close()
    print("---LOG BEGIN---")
    print(d)
    print("---LOG END---")
except Exception as e:
    print("log err:", repr(e))
