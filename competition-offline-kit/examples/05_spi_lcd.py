"""SPI 和 ST7735 LCD 示例。"""

import config
from lib.kit.display import CompetitionDisplay
from lib.kit.compat import sleep_ms

display = CompetitionDisplay(
    config.SPI_ID,
    config.SPI_BAUDRATE,
    config.LCD_DC_PIN,
    config.LCD_CS_PIN,
)
display.text(0, "Quectel Kit", display.lcd.CYAN)
display.text(1, "SPI LCD PASS", display.lcd.GREEN)
display.text(2, "baud {}".format(config.SPI_BAUDRATE))
sleep_ms(3000)

