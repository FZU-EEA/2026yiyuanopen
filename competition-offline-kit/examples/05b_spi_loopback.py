"""SPI MOSI/MISO 杜邦线回环示例。

只在确认不会与 LCD 或其他 SPI 从设备冲突时启用。
"""

import config
from lib.kit.io_tests import SpiLoopback

if not config.FEATURES.get("spi_loopback"):
    print("[SPI_LOOPBACK] disabled; set FEATURES['spi_loopback']=True after wiring MOSI to MISO")
else:
    ok, detail = SpiLoopback(config.SPI_ID, config.SPI_LOOPBACK_BAUDRATE).run()
    print("[SPI_LOOPBACK] ok={} {}".format(ok, detail))
