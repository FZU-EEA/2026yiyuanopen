# English LCD Variant Verification

This directory contains the English-LCD variant produced from the saved 101-block HTML configuration. The generated program was not edited directly.

## HTML-only change

- Restored `manual_complex_light_audio_final_04/easy_api_main_builder_configured.html` in the browser.
- Changed `record_lcd_message` to `Recording...` through its block input.
- Changed `play_lcd_message` to `Playing audio` through its block input.
- Downloaded both `main.py` and the configured HTML using the builder buttons.
- Reopened the downloaded HTML and verified that all 101 blocks and the exact generated code were restored.

The Chinese TTS phrase remains unchanged because it is spoken and is not rendered by the LCD.

## Artifacts

- `easy_api_main_builder_configured.html`: restorable block configuration.
- `main.py`: browser-generated board program.
- `browser_action_log.json`: browser interaction evidence.
- `configured_builder.png`: configured workspace screenshot.
- `configured_restore_verification.json`: restore and code-match result.
- `board_smoke.log`: upload verification and 15-second board smoke log.

`main.py` is 4989 bytes. SHA-256:

```text
0ecceefde98aa745268639bad977a26d5da5b03d93d80845c422d2d197e2b116
```

## Verification

- Board byte count and SHA-256 matched the browser download.
- BLE server, audio initialization, sensors and periodic UART/BLE send ran without unexpected exceptions.
- Direct LCD checks returned `True` for both `Recording...` and `Playing audio`.
- The temporary LCD state expired normally.
- COM43 continued output before, during and after an incoming `UART_LCD_TEST` message.

Physical LEFT/RIGHT and UP/DOWN button presses and the visible LCD result still require manual observation.
