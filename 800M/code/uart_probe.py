from machine import UART
print("UART class:", UART)
print("attrs:", [a for a in dir(UART) if not a.startswith("_")])
for name in ("UART0","UART1","UART2","UART3"):
    if hasattr(UART, name):
        print(name, "=", getattr(UART, name))
    else:
        print(name, "MISSING")
try:
    u = UART(UART.UART2, 115200, 8, 0, 1, 0)
    print("UART2 open OK:", u)
    print("any():", u.any())
    u.write(b"UART-LIVE-OK\r\n")
    print("tx done")
    u.close()
    print("close OK")
except Exception as e:
    print("UART2 err:", repr(e))
