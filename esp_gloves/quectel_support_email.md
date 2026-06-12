**To:** support@quectel.com
**From:** 3582873369@qq.com
**Subject:** FCM360W QuecPython Firmware Feature Request - WS2812/NeoPixel Support & GPIO/UART Limitations

---

Dear Quectel Support Team,

I am developing a product based on the **FCM360W module** (Firmware: FCM360WAAR02A01M04_OCPU_QPY, QuecPython v1.12) using the **FCM360X EVB V1.3** development board (QTMF0129DP).

During development, I encountered several limitations that significantly impact the usability of this module. I would like to report these issues and request firmware improvements.

---

## 1. WS2812 (NeoPixel) LED Support - Feature Request

**Problem:** There is no built-in WS2812/NeoPixel driver in the current QuecPython firmware. WS2812 requires precise single-wire timing (T0H ≈ 400ns, T1H ≈ 800ns), which cannot be achieved through Python-level `Pin.on()/off()` calls (each call takes approximately 5–15µs due to interpreter overhead).

**What I tried:**
- GPIO bit-bang with `Pin.on()/off()`, `Pin.write()`, `Pin.value()` — all too slow (~5µs per call vs 0.4µs required)
- `@micropython.native` decorator — not supported, raises `SyntaxError: invalid micropython decorator`
- UART2 at high baud rates (2.4Mbaud, 3.2Mbaud) for signal generation — returns `invalid baudrate`
- Fully unrolled code with cached function references — still too slow for WS2812 timing
- Tested on multiple GPIO pins (GPIO13, GPIO14, GPIO22) — same result on all pins

**Standard MicroPython** supports WS2812 through built-in C-level drivers (`neopixel` module, `machine.bitstream()`). QuecPython lacks these.

**Request:** Please add one or more of the following to the FCM360W QuecPython firmware:
- `neopixel` module (like standard MicroPython)
- `machine.bitstream()` function for precise GPIO timing
- Native WS2812/NeoPixel driver accessible from Python

---

## 2. GPIO Availability Issues

**Problem:** Only 11 out of 20+ GPIO pins are accessible via `machine.Pin()`. Many GPIOs labeled on the EVB board cannot be initialized.

| GPIO Range | Status |
|-----------|--------|
| GPIO 0–5 | `GPIO initialization failed` |
| GPIO 6–10 | ✅ Available |
| GPIO 11 | `GPIO initialization failed` |
| GPIO 12–16 | ✅ Available |
| GPIO 17–18 | `GPIO initialization failed` |
| GPIO 19 | ✅ Available |
| GPIO 20–29 | Crash / Not accessible |

**Notable issue:** GPIO20–25 are labeled on the EVB V1.3 board headers (J1/J2) but cannot be used in QuecPython at all — `Pin(20, Pin.OUT)` causes the interpreter to crash.

**Request:** Please expose GPIO20–25 through `machine.Pin()` or provide documentation on the correct QuecPython GPIO numbering for the FCM360W EVB.

---

## 3. I2C API - stopBit Parameter

**Problem:** The `I2C.read()` function only works correctly with `stopBit=1`. Using `stopBit=0` (which seems like the default/intuitive value) always returns `-1`, even when the device is properly connected.

```python
# This FAILS (ret=-1):
i2c.read(0x68, bytearray([0x75]), 1, buf, 1, 0)

# This WORKS (ret=0):
i2c.read(0x68, bytearray([0x75]), 1, buf, 1, 1)
```

This behavior is not documented and caused significant debugging time.

**Request:** Please clarify the `stopBit` parameter behavior in the API documentation, or fix the default behavior.

---

## 4. UART2 Baud Rate Limitations

**Problem:** UART2 only supports standard baud rates. All non-standard baud rates (800000, 1000000, 1200000, 1500000, 2000000, 2400000, 3000000, etc.) return `invalid baudrate`.

High baud rates are needed for protocols like WS2812 signal generation via UART TX.

**Request:** Please support higher/custom baud rates on UART2, or document the exact supported baud rate list.

---

## 5. REPL Single-Session Limitation

**Problem:** The QuecPython REPL on COM89 (CH342 Port B) only allows one raw REPL session per USB enumeration. After the first `Ctrl+A` raw REPL interaction completes, subsequent attempts to enter raw REPL receive no response. The USB cable must be physically unplugged and reconnected to restore functionality.

This severely impacts development workflow and automated testing.

**Request:** Please fix the raw REPL to allow multiple sessions without requiring USB re-enumeration.

---

## 6. Missing MicroPython Features

The following standard MicroPython features are not available on FCM360W QuecPython:

| Feature | Status |
|---------|--------|
| `@micropython.native` | Not supported |
| `@micropython.viper` | Not supported |
| `machine.bitstream()` | Not available |
| `machine.I2C_simulation` | Not available |
| `neopixel` module | Not available |

**Request:** Please consider adding these standard MicroPython features to improve compatibility.

---

## Environment

- **Module:** FCM360W
- **Firmware:** FCM360WAAR02A01M04_OCPU_QPY
- **QuecPython:** v1.12 (Wed_Jun_5_2024_4:11:04_PM)
- **Board:** FCM360X EVB V1.3 (QTMF0129DP)
- **SN:** P1N25AA0Y00192508
- **MAC:** 00:9c:17:26:50:d0

I would greatly appreciate any guidance on workarounds or a timeline for firmware updates addressing these issues. Thank you for your support.

Best regards,
Neko
3582873369@qq.com
