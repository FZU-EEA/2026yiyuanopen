"""ST7735 LCD 的精简显示适配器。"""


class CompetitionDisplay:
    def __init__(self, spi_id=1, baudrate=10000000, dc_pin="F12", cs_pin="D14",
                 machine_module=None):
        if machine_module is None:
            import machine as machine_module
        from st7735 import LCD
        spi = machine_module.SPI(spi_id, baudrate=baudrate, polarity=0, phase=0)
        self.lcd = LCD(spi, dc_pin=dc_pin, cs_pin=cs_pin)
        self.lcd.set_rotation(3)
        self.clear()

    def clear(self):
        self.lcd.fill_screen(self.lcd.BLACK)
        self.lcd.flush()

    def text(self, row, value, color=None):
        if color is None:
            color = self.lcd.WHITE
        y = row * 18
        self.lcd.show_string(0, y, str(value)[:20], color, self.lcd.BLACK, 16)
        self.lcd.flush()

    def show_test(self, name, status, detail=""):
        color = self.lcd.GREEN if status == "PASS" else self.lcd.RED
        if status == "SKIP":
            color = self.lcd.YELLOW
        self.clear()
        self.text(0, name, self.lcd.CYAN)
        self.text(1, status, color)
        if detail:
            self.text(2, detail)

    def show_summary(self, counts):
        self.clear()
        self.text(0, "SUMMARY", self.lcd.CYAN)
        self.text(1, "PASS {}".format(counts["PASS"]), self.lcd.GREEN)
        self.text(2, "FAIL {}".format(counts["FAIL"]), self.lcd.RED)
        self.text(3, "SKIP {}".format(counts["SKIP"]), self.lcd.YELLOW)

