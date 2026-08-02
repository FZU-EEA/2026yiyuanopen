"""UART/TTL/RS232/RS485 回环示例。"""

import config
from lib.kit.serial_tests import UartPort, Rs485Port

uart = UartPort(config.UART_ID, config.UART_BAUDRATE, config.UART_TIMEOUT_MS)
ok, detail = uart.loopback(b"QUECTEL-TTL")
print("[UART_TTL] ok={} {}".format(ok, detail))

if config.FEATURES.get("rs485") and config.RS485_DIRECTION_PIN:
    rs485 = Rs485Port(
        config.UART_ID,
        config.UART_BAUDRATE,
        config.UART_TIMEOUT_MS,
        config.RS485_DIRECTION_PIN,
    )
    ok, detail = rs485.loopback(b"QUECTEL-RS485")
    print("[RS485] ok={} {}".format(ok, detail))
else:
    print("[RS485] skipped: enable rs485 and set RS485_DIRECTION_PIN")
