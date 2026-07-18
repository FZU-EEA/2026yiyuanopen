from machine import Pin, SoftI2C
import time
import netmqtt   # BLE 配网 + 自动连 114 云端 MQTT(命令控制 + 状态上报)

from ssd1306 import SSD1306_I2C


# Confirm that GPIO8 and GPIO9 are exposed on the exact ESP32-S3 board.
OLED_SDA_PIN = 8
OLED_SCL_PIN = 9
OLED_WIDTH = 128
OLED_HEIGHT = 64
OLED_ADDRESSES = (0x3C, 0x3D)

OLED_ON_INPUT_PIN = 5
OLED_OFF_INPUT_PIN = 6
VOLUME_UP_INPUT_PIN = 4
VOLUME_DOWN_INPUT_PIN = 7
VIDEO_PLAY_INPUT_PIN = 10
VIDEO_STOP_INPUT_PIN = 11
DEBOUNCE_MS = 40
I2C_FREQUENCY_HZ = 400_000
VOLUME_SCREEN_MS = 2_000
VOLUME_MIN = 0
VOLUME_MAX = 10
INITIAL_VOLUME = 5
VIDEO_DURATION_MS = 10_000
VIDEO_FRAME_MS = 125
VIDEO_FRAME_COUNT = VIDEO_DURATION_MS // VIDEO_FRAME_MS

VIEW_OFF = 0
VIEW_HOME = 1
VIEW_VOLUME = 2
VIEW_VIDEO = 3

COMMAND_NONE = 0
COMMAND_ON = 1
COMMAND_OFF = 2
COMMAND_CONFLICT = 3
COMMAND_REARMED = 4

# Built-in 16x16 bitmaps avoid needing a separate Chinese font file.
GLYPH_YIN = (
    "0000001100000000",
    "0011111111111100",
    "0000011110000000",
    "0000001100000000",
    "0111111111111110",
    "0000000000000000",
    "0001111111111000",
    "0001100000011000",
    "0001100000011000",
    "0001111111111000",
    "0001100000011000",
    "0001100000011000",
    "0001111111111000",
    "0000000000000000",
    "0000000000000000",
    "0000000000000000",
)

GLYPH_LIANG = (
    "0001111111111000",
    "0001100000011000",
    "0001111111111000",
    "0001100000011000",
    "0001111111111000",
    "0000001100000000",
    "0111111111111110",
    "0000001100000000",
    "0001111111111000",
    "0001101100011000",
    "0001111111111000",
    "0000001100000000",
    "0111111111111110",
    "0000001100000000",
    "0111111111111110",
    "0000000000000000",
)

# Seven-segment bits are A, B, C, D, E, F, G from bit 0 to bit 6.
DIGIT_SEGMENTS = (0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F)


class DebouncedInput:
    def __init__(self, gpio, debounce_ms, now_ms):
        self.pin = Pin(gpio, Pin.IN, Pin.PULL_DOWN)
        self.debounce_ms = debounce_ms
        raw_high = self.pin.value() == 1
        self.stable_high = raw_high
        self.last_raw_high = raw_high
        self.raw_changed_at_ms = now_ms

    def update(self, now_ms):
        raw_high = self.pin.value() == 1
        rose = False

        if raw_high != self.last_raw_high:
            self.last_raw_high = raw_high
            self.raw_changed_at_ms = now_ms

        if (
            raw_high != self.stable_high
            and time.ticks_diff(now_ms, self.raw_changed_at_ms)
            >= self.debounce_ms
        ):
            self.stable_high = raw_high
            rose = self.stable_high

        return rose

    def is_high(self):
        return self.stable_high


class InputArbiter:
    def __init__(self):
        self.conflict_latched = False

    def update(self, on_high, off_high, on_rose, off_rose):
        if on_high and off_high:
            if not self.conflict_latched:
                self.conflict_latched = True
                return COMMAND_CONFLICT
            return COMMAND_NONE

        if self.conflict_latched:
            if not on_high and not off_high:
                self.conflict_latched = False
                return COMMAND_REARMED
            return COMMAND_NONE

        if on_rose:
            return COMMAND_ON
        if off_rose:
            return COMMAND_OFF
        return COMMAND_NONE


def find_oled_address(i2c, addresses=OLED_ADDRESSES):
    """Return the first supported SSD1306 address found on the I2C bus."""
    found = i2c.scan()
    for address in addresses:
        if address in found:
            return address
    raise OSError("SSD1306 not found at 0x3C or 0x3D; scan={}".format(found))


def draw_glyph(display, glyph, x, y):
    for row_index, row in enumerate(glyph):
        for column_index, pixel in enumerate(row):
            if pixel == "1":
                display.pixel(x + column_index, y + row_index, 1)


def draw_large_digit(display, digit, x, y):
    segments = DIGIT_SEGMENTS[digit]
    horizontal_width = 12
    vertical_height = 13
    thickness = 4

    if segments & 0x01:  # A
        display.fill_rect(x + 3, y, horizontal_width, thickness, 1)
    if segments & 0x02:  # B
        display.fill_rect(x + 14, y + 3, thickness, vertical_height, 1)
    if segments & 0x04:  # C
        display.fill_rect(x + 14, y + 17, thickness, vertical_height, 1)
    if segments & 0x08:  # D
        display.fill_rect(x + 3, y + 30, horizontal_width, thickness, 1)
    if segments & 0x10:  # E
        display.fill_rect(x, y + 17, thickness, vertical_height, 1)
    if segments & 0x20:  # F
        display.fill_rect(x, y + 3, thickness, vertical_height, 1)
    if segments & 0x40:  # G
        display.fill_rect(x + 3, y + 15, horizontal_width, thickness, 1)


def draw_large_number(display, value):
    digits = str(value)
    digit_width = 18
    digit_gap = 3
    total_width = len(digits) * digit_width + (len(digits) - 1) * digit_gap
    x = OLED_WIDTH - 4 - total_width

    for digit in digits:
        draw_large_digit(display, int(digit), x, 15)
        x += digit_width + digit_gap


def draw_filled_circle(display, center_x, center_y, radius, color):
    radius_squared = radius * radius
    for y_offset in range(-radius, radius + 1):
        half_width = 0
        while (
            (half_width + 1) * (half_width + 1)
            + y_offset * y_offset
            <= radius_squared
        ):
            half_width += 1
        display.hline(
            center_x - half_width,
            center_y + y_offset,
            half_width * 2 + 1,
            color,
        )


def draw_home_screen(display):
    """Draw a monochrome pixel-art moon over a flat night landscape."""
    display.fill(0)

    for x, y in (
        (8, 9),
        (18, 28),
        (27, 15),
        (43, 7),
        (51, 31),
        (67, 18),
        (75, 5),
        (117, 8),
        (123, 27),
    ):
        display.pixel(x, y, 1)

    # Three brighter stars break up the sky without crowding the small screen.
    for x, y in ((34, 27), (61, 10), (116, 34)):
        display.pixel(x, y, 1)
        display.pixel(x - 1, y, 1)
        display.pixel(x + 1, y, 1)
        display.pixel(x, y - 1, 1)
        display.pixel(x, y + 1, 1)

    # A white disk with an offset black disk produces a crisp crescent moon.
    draw_filled_circle(display, 98, 18, 12, 1)
    draw_filled_circle(display, 104, 13, 11, 0)

    # Flat foreground silhouette with sparse grass and inset shadow marks.
    for x, height in ((5, 3), (22, 2), (39, 4), (70, 3), (92, 2), (119, 4)):
        display.line(x, 50, x, 50 - height, 1)
        display.line(x, 50, x - 2, 49 - height, 1)
        display.line(x, 50, x + 2, 49 - height, 1)

    display.hline(0, 50, OLED_WIDTH, 1)
    display.fill_rect(0, 51, OLED_WIDTH, 13, 1)
    display.hline(8, 56, 18, 0)
    display.hline(74, 55, 27, 0)
    display.hline(43, 60, 15, 0)


def draw_video_frame(display, frame_index):
    """Draw one frame of a small character walking across a night field."""
    display.fill(0)

    for index, (x, y) in enumerate(
        ((9, 9), (25, 20), (42, 7), (61, 16), (78, 5), (94, 25), (120, 18))
    ):
        if (frame_index + index) % 3:
            display.pixel(x, y, 1)
        else:
            display.pixel(x, y - 1, 1)
            display.pixel(x - 1, y, 1)
            display.pixel(x, y, 1)
            display.pixel(x + 1, y, 1)
            display.pixel(x, y + 1, 1)

    draw_filled_circle(display, 109, 13, 8, 1)
    draw_filled_circle(display, 113, 9, 7, 0)

    display.hline(0, 53, OLED_WIDTH, 1)
    display.hline(0, 56, OLED_WIDTH, 1)
    for x in range(4, OLED_WIDTH, 16):
        display.pixel(x, 59, 1)

    travel_width = OLED_WIDTH - 10
    character_x = 2 + (frame_index * travel_width) // (VIDEO_FRAME_COUNT - 1)
    character_y = 41
    walking_phase = frame_index % 4

    display.fill_rect(character_x + 2, character_y, 4, 4, 1)
    display.fill_rect(character_x + 3, character_y + 4, 2, 6, 1)

    if walking_phase < 2:
        display.line(
            character_x + 3,
            character_y + 6,
            character_x,
            character_y + 8,
            1,
        )
        display.line(
            character_x + 4,
            character_y + 6,
            character_x + 7,
            character_y + 7,
            1,
        )
        display.line(
            character_x + 3,
            character_y + 9,
            character_x + 1,
            character_y + 12,
            1,
        )
        display.line(
            character_x + 4,
            character_y + 9,
            character_x + 6,
            character_y + 12,
            1,
        )
    else:
        display.line(
            character_x + 3,
            character_y + 6,
            character_x + 1,
            character_y + 7,
            1,
        )
        display.line(
            character_x + 4,
            character_y + 6,
            character_x + 6,
            character_y + 8,
            1,
        )
        display.line(
            character_x + 3,
            character_y + 9,
            character_x + 6,
            character_y + 12,
            1,
        )
        display.line(
            character_x + 4,
            character_y + 9,
            character_x + 2,
            character_y + 12,
            1,
        )


class OledDisplay:
    def __init__(self, sda_gpio, scl_gpio):
        self.i2c = SoftI2C(
            sda=Pin(sda_gpio),
            scl=Pin(scl_gpio),
            freq=I2C_FREQUENCY_HZ,
        )
        self.address = find_oled_address(self.i2c)
        self.display = SSD1306_I2C(
            OLED_WIDTH,
            OLED_HEIGHT,
            self.i2c,
            addr=self.address,
        )
        self.is_on = False
        self.view = VIEW_OFF
        self.volume = INITIAL_VOLUME
        self.volume_screen_started_ms = None
        self.video_started_ms = None
        self.video_frame_index = -1
        self.turn_off()
        print("SSD1306 ready at 0x{:02X}".format(self.address))

    def turn_on(self):
        self.is_on = True
        self.view = VIEW_HOME
        self.volume_screen_started_ms = None
        self.video_started_ms = None
        self.video_frame_index = -1
        self._show_home_screen()
        print("OLED HOME SCENE ON")

    def _show_home_screen(self):
        draw_home_screen(self.display)
        self.display.show()

    def turn_off(self):
        self.display.fill(0)
        self.display.show()
        self.is_on = False
        self.view = VIEW_OFF
        self.volume_screen_started_ms = None
        self.video_started_ms = None
        self.video_frame_index = -1
        print("OLED FULL OFF")

    def set_volume(self, volume, now_ms):
        new_volume = max(VOLUME_MIN, min(VOLUME_MAX, int(volume)))
        if new_volume == self.volume:
            return False

        self.volume = new_volume
        print("VOLUME {}".format(self.volume))

        if self.view in (VIEW_HOME, VIEW_VOLUME):
            self._show_volume_screen()
            self.view = VIEW_VOLUME
            self.volume_screen_started_ms = now_ms
        return True

    def adjust_volume(self, step, now_ms):
        return self.set_volume(self.volume + step, now_ms)

    def _show_volume_screen(self):
        self.display.fill(0)
        draw_glyph(self.display, GLYPH_YIN, 6, 24)
        draw_glyph(self.display, GLYPH_LIANG, 28, 24)
        draw_large_number(self.display, self.volume)
        self.display.show()

    def start_video(self, now_ms):
        if self.view != VIEW_HOME:
            return False

        self.view = VIEW_VIDEO
        self.video_started_ms = now_ms
        self.video_frame_index = 0
        self.volume_screen_started_ms = None
        self._show_video_frame(0)
        print("PIXEL VIDEO START")
        return True

    def stop_video(self, reason="manual"):
        if self.view != VIEW_VIDEO:
            return False

        self.view = VIEW_HOME
        self.video_started_ms = None
        self.video_frame_index = -1
        self._show_home_screen()
        print("PIXEL VIDEO STOP: {}".format(reason))
        return True

    def _show_video_frame(self, frame_index):
        draw_video_frame(self.display, frame_index)
        self.display.show()

    def update(self, now_ms):
        if self.view == VIEW_VIDEO:
            elapsed_ms = time.ticks_diff(now_ms, self.video_started_ms)
            if elapsed_ms >= VIDEO_DURATION_MS:
                self.stop_video("finished")
                return

            frame_index = elapsed_ms // VIDEO_FRAME_MS
            if frame_index != self.video_frame_index:
                self.video_frame_index = frame_index
                self._show_video_frame(frame_index)
            return

        if (
            self.view == VIEW_VOLUME
            and self.volume_screen_started_ms is not None
            and time.ticks_diff(now_ms, self.volume_screen_started_ms)
            >= VOLUME_SCREEN_MS
        ):
            self.view = VIEW_HOME
            self._show_home_screen()
            self.volume_screen_started_ms = None
            print("Volume screen timeout; OLED HOME SCENE restored")


def main():
    print("ESP32-S3 OLED full-screen controller starting")
    now_ms = time.ticks_ms()
    on_input = DebouncedInput(OLED_ON_INPUT_PIN, DEBOUNCE_MS, now_ms)
    off_input = DebouncedInput(OLED_OFF_INPUT_PIN, DEBOUNCE_MS, now_ms)
    volume_up_input = DebouncedInput(VOLUME_UP_INPUT_PIN, DEBOUNCE_MS, now_ms)
    volume_down_input = DebouncedInput(
        VOLUME_DOWN_INPUT_PIN, DEBOUNCE_MS, now_ms
    )
    video_play_input = DebouncedInput(VIDEO_PLAY_INPUT_PIN, DEBOUNCE_MS, now_ms)
    video_stop_input = DebouncedInput(VIDEO_STOP_INPUT_PIN, DEBOUNCE_MS, now_ms)
    oled = OledDisplay(OLED_SDA_PIN, OLED_SCL_PIN)
    power_arbiter = InputArbiter()
    volume_arbiter = InputArbiter()
    video_arbiter = InputArbiter()

    # ── 联网:后端(客厅·屏幕)ON/OFF 开关 + 裸数字=音量;也认 vol+/vol-/vol:/video/stop ──
    def on_cmd(c):
        t = time.ticks_ms(); u = c.strip().upper()
        if u == "ON": oled.turn_on()
        elif u == "OFF": oled.turn_off()
        elif u in ("VOL+", "VOLUME_UP"): oled.adjust_volume(1, t)
        elif u in ("VOL-", "VOLUME_DOWN"): oled.adjust_volume(-1, t)
        elif c.startswith("vol:"):
            try: oled.set_volume(int(c[4:]), t)
            except Exception: pass
        elif u == "VIDEO": oled.start_video(t)
        elif u in ("STOP", "VIDEO_STOP"): oled.stop_video("mqtt")
        else:
            try: oled.set_volume(int(c.strip()), t)   # 后端 tasmota 音量=裸数字
            except Exception: pass
    net = netmqtt.Net("oled", on_cmd, loc="living")
    net.start()
    _last_state = [None]
    def pub_state():
        s = "ON" if oled.is_on else "OFF"       # tasmota 状态解码只认 ON/OFF
        if s != _last_state[0]:
            _last_state[0] = s; net.publish(s)
    _last_vol = [None]
    def pub_vol():                              # 音量回传:变了就发 VOL:N,后端解析成 value(物理按键/远程/开机都同步)
        v = oled.volume
        if v != _last_vol[0]:
            _last_vol[0] = v; net.publish("VOL:%d" % v)
    pub_state()

    print("GPIO5: home; GPIO6: OFF; GPIO4/7: volume; GPIO10/11: video")

    while True:
        now_ms = time.ticks_ms()
        on_rose = on_input.update(now_ms)
        off_rose = off_input.update(now_ms)
        volume_up_rose = volume_up_input.update(now_ms)
        volume_down_rose = volume_down_input.update(now_ms)
        video_play_rose = video_play_input.update(now_ms)
        video_stop_rose = video_stop_input.update(now_ms)

        power_command = power_arbiter.update(
            on_input.is_high(),
            off_input.is_high(),
            on_rose,
            off_rose,
        )
        volume_command = volume_arbiter.update(
            volume_up_input.is_high(),
            volume_down_input.is_high(),
            volume_up_rose,
            volume_down_rose,
        )
        video_command = video_arbiter.update(
            video_play_input.is_high(),
            video_stop_input.is_high(),
            video_play_rose,
            video_stop_rose,
        )

        if power_command == COMMAND_ON:
            oled.turn_on()
        elif power_command == COMMAND_OFF:
            oled.turn_off()
        elif power_command == COMMAND_CONFLICT:
            print("INPUT CONFLICT: GPIO5 and GPIO6 are both HIGH")
        elif power_command == COMMAND_REARMED:
            print("Input conflict cleared; controls re-armed")

        if volume_command == COMMAND_ON:
            oled.adjust_volume(1, now_ms)
        elif volume_command == COMMAND_OFF:
            oled.adjust_volume(-1, now_ms)
        elif volume_command == COMMAND_CONFLICT:
            print("INPUT CONFLICT: GPIO4 and GPIO7 are both HIGH")
        elif volume_command == COMMAND_REARMED:
            print("Volume controls re-armed")

        if video_command == COMMAND_ON:
            if not oled.start_video(now_ms):
                print("Video start ignored; home screen is not active")
        elif video_command == COMMAND_OFF:
            oled.stop_video("GPIO11")
        elif video_command == COMMAND_CONFLICT:
            print("INPUT CONFLICT: GPIO10 and GPIO11 are both HIGH")
        elif video_command == COMMAND_REARMED:
            print("Video controls re-armed")

        oled.update(now_ms)

        net.tick()
        pub_state()
        pub_vol()
        time.sleep_ms(2)


if __name__ == "__main__":
    main()
