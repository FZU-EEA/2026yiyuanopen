# UniKnect Current Dual-End Backup

Backup time: 2026-05-05 23:30:26 Asia/Shanghai

This directory is a point-in-time backup of the current UniKnect device code and cloud server code after the single MAX30102 heart-rate integration.

## What This Backup Contains

```text
current_dual_end_backup_20260505_233026/
  README.md
  FILE_LIST.txt
  SHA256_IMPORTANT.txt
  device_current/
    boot.py
    main.py
    audio_record_uploader.py
    MAX30105.py
    heartRate.py
  server_current/
    upload_server.py
    upload_server_prod_entry.py
    cloud_bridge.py
    start_upload_server_prod.sh
    pip_freeze_asr_venv.txt
    certs/
      upload_server.crt
    templates/
      map.html
  agent-work-summary/
    WIRING.md
    TASK-010.md
    TASK-011.md
    TASK-014.md
    TASK-015.md
    TASK-016.md
    TASK-017.md
```

The private TLS key `upload_server.key` is intentionally not included in this backup to avoid spreading secrets. Runtime logs, `__pycache__`, and old `.py.s.bak*` files are also not included.

## Source Paths

Device source copied from:

```text
D:\code\quactel\UniKnect\full_backup_20260421_183736\device_current\deploy_4g_tts_20260415\device
```

Server source copied from:

```text
D:\code\quactel\UniKnect\full_backup_20260421_183736\server_12120588239
```

Live server target used during this work:

```text
https://121.205.88.239:5000/map
/home/uniknect_upload
```

## Current Version Summary

This version runs on the UniKnect STM32F413ZH MicroPython firmware with an EC200U cellular module and a MAX30102 heart-rate sensor.

The device reads:

- LIS2DH12 accelerometer
- LDR light sensor
- AHT20 temperature/humidity sensor
- GNSS data through EC200U/Quectel APIs
- MAX30102 heart-rate sensor over I2C

The device displays sensor data on the LCD, uploads CSV sensor packets to the cloud over TCP port `9001`, and listens for downlink commands for TTS and phone-call control. The server exposes the dashboard at `/map` on HTTPS port `5000`.

## Device Files

### `device_current/main.py`

Main MicroPython application.

Important constants:

```python
SERVER_HOST = '121.205.88.239'
SERVER_PORT = 9001
REPORT_HZ = 10
MAX30102_ENABLED = True
MAX30102_I2C_ADDR = 0x57
MAX30102_FINGER_IR_THRESHOLD = 50000
MAX30102_RATE_SIZE = 10
HEART_DEBUG = True
HEART_DEBUG_INTERVAL_MS = 1000
HEART_BPM_HOLD_MS = 10000
```

Main responsibilities:

- initialize sensors on I2C1
- initialize MAX30102
- initialize LCD
- read accelerometer, LDR, AHT20, GNSS, and heart rate
- display BPM on the LCD beside the LON row
- upload CSV sensor frames to the cloud
- receive downlink commands over the same TCP connection
- start audio upload / TTS helper logic

### `device_current/MAX30105.py`

MAX30102/MAX30105-compatible sensor driver.

Current setup in `main.py`:

```python
sensor.setup(
    power_level=0x1F,
    sample_average=4,
    led_mode=2,
    sample_rate=100,
    pulse_width=411,
    adc_range=4096,
)
```

`led_mode=2` means red + IR mode. BPM currently uses IR samples.

### `device_current/heartRate.py`

Beat detection logic adapted from the MAX3010x heart-rate algorithm style.

The current device code:

- reads all available FIFO samples each loop
- checks beat detection on IR values above `MAX30102_FINGER_IR_THRESHOLD`
- calculates raw BPM from beat-to-beat `delta_ms`
- accepts BPM only when `20 < bpm < 255`
- averages valid readings across `MAX30102_RATE_SIZE = 10`
- holds last valid BPM for up to `HEART_BPM_HOLD_MS = 10000`

### `device_current/audio_record_uploader.py`

Audio recording/upload helper. It uploads to:

```text
https://121.205.88.239:5000/upload
```

It also uses Quectel networking and sockets. During EC200U stability debugging, this file matters because it may compete with sensor upload code for EC200U/AT resources.

## Device Upload Protocol

The upload protocol is still line-based CSV over TCP port `9001`. The existing protocol was not reworked; the only intentional addition is the final `heart_bpm` field.

Current CSV field order:

```text
ax,ay,az,ldr,lat,lon,alt,spd,hdop,sats,fix,utc,temp,humi,heart_bpm
```

Example:

```text
-0.096,9.157,-3.391,1841,0,0,0,0,0,0,--,000000,25.7,50.5,67
```

Field meaning:

- `ax`, `ay`, `az`: accelerometer axes
- `ldr`: 12-bit light ADC value
- `lat`, `lon`: GNSS latitude and longitude, or `0,0` when no fix
- `alt`: altitude in meters
- `spd`: speed in km/h
- `hdop`: GNSS HDOP
- `sats`: satellite count
- `fix`: GNSS fix mode, or `--`
- `utc`: GNSS UTC time, or `000000`
- `temp`: AHT20 temperature in Celsius
- `humi`: AHT20 relative humidity
- `heart_bpm`: 10-valid-sample averaged BPM, or `0` when unavailable

## Heart-Rate LCD Behavior

LCD layout puts `BPM` on the same row as `LON`, at the right side of that row:

```text
LON ...        BPM  67
```

The BPM label is not on the `NET` bottom status row. This was changed because the user requested that BPM should not share a line with NET and later requested it near the original longitude row space.

When no BPM is available, LCD shows `--`.

## MAX30102 Wiring

For the current STM32F413ZH / Nucleo-144 style pin mapping:

```text
MAX30102 VIN/VCC -> 3.3V
MAX30102 GND     -> GND
MAX30102 SDA     -> PB9 / D14 / I2C1_SDA
MAX30102 SCL     -> PB8 / D15 / I2C1_SCL
MAX30102 INT     -> not connected
```

`PB9` and `D14` refer to the same board signal in this wiring context. They are not two separate electrical nets.

If the pins need to change later:

1. Confirm the new STM32 pins support I2C SDA/SCL alternate function.
2. Confirm they do not conflict with LCD, EC200U, GNSS, buttons, or existing sensors.
3. Update the I2C bus initialization in `main.py`.
4. Keep `MAX30102_I2C_ADDR = 0x57` unless the sensor board address is actually different.
5. Re-test `MAX30102 ready`, IR values, beat detection, LCD BPM, and server BPM.

## Server Files

### `server_current/upload_server.py`

Flask application plus TCP sensor server.

Main responsibilities:

- listens for device CSV uploads on TCP port `9001`
- parses latest sensor data into `_latest_sensor`
- accepts `heart_bpm` as CSV field index 14 when present
- serves `/data/latest`
- serves `/map`
- handles TTS, phone call, alert, recordings, ASR upload, and GPS history endpoints

Important HTTP routes:

```text
GET  /map
GET  /data/latest
POST /tts
POST /call
POST /hangup
POST /answer
GET  /call/status
GET  /alert/status
POST /alert/config
POST /alert/trigger
GET  /gps/history
POST /gps/history/clear
POST /upload
GET  /recordings
```

### `server_current/templates/map.html`

Dashboard page.

Current heart-rate UI:

- displays BPM in a `Heart Rate - MAX30102` section
- shows only BPM as the numeric heart-rate value
- draws a small red BPM history curve under the BPM value
- curve range is fixed from `0` to `200`
- heart chart canvas height is `56`
- chart code fixes the canvas growth problem by storing `dataset.baseHeight` and setting `style.height` on each redraw

The browser polls:

```text
GET /data/latest
```

every `200 ms`.

### `server_current/start_upload_server_prod.sh`

Production gunicorn start script.

Expected server base:

```text
/home/uniknect_upload
```

Gunicorn bind:

```text
0.0.0.0:5000
```

The script enables HTTPS if both files exist:

```text
/home/uniknect_upload/certs/upload_server.crt
/home/uniknect_upload/certs/upload_server.key
```

This backup includes only `upload_server.crt`, not the private key.

## Server Runtime

Live ports used by the current system:

```text
5000/tcp  Flask/Gunicorn web dashboard and API
9001/tcp  raw TCP sensor upload and downlink command bridge
```

Expected live dashboard:

```text
https://121.205.88.239:5000/map
```

The current server backup was verified during prior work with:

```text
port 5000 open
port 9001 open
online_height56_ok
```

## Known Current Behavior

Heart-rate calculation is working based on device logs seen during debugging:

```text
HEART state=ok ir=115947 samples=12 beat=True calc=True delta_ms=838 raw_bpm=71 avg=[35, 71, 71, 71, 70, 71, 71, 71, 71, 71] bpm=67
sendline: ...,25.7,50.5,67
```

The server parses the last CSV field as `heart_bpm` and the web page shows it under the heart-rate card.

## Known Risks

### EC200U blocking / apparent freeze

Logs showed timeouts such as:

```text
AT+QGPSLOC=2 timeout
AT+QISEND=0,60 timeout
```

The current `upload_loop()` is synchronous:

```text
read_sensors()
gnss.get_location()
sock.send(...)
_poll_downlink(...)
sleep(...)
```

Therefore, if `gnss.get_location()` or `sock.send()` blocks inside the EC200U/AT layer, the sensor/LCD/upload loop can stall.

### EC200U power instability

The user observed that failures happen during device flips, EC200U board sometimes shows only the power LED, and the PC dock makes USB connect/disconnect sounds. That is stronger evidence for motion-induced power interruption or voltage sag than for MAX30102 software failure.

Recommended hardware mitigation:

- use a stable independent 5V supply for EC200U with enough peak current margin
- use short, thicker power wires
- keep common ground
- add `470uF` to `1000uF` bulk capacitance near EC200U power input
- add local `0.1uF` ceramic decoupling
- avoid loose jumpers during motion tests
- consider wiring EC200U `PWRKEY`, `RESET_N`, or power enable to an STM32 GPIO for software-triggered hardware recovery

### Software reset limitation

If EC200U still responds to AT commands, a software restart command such as `AT+CFUN=1,1` may help. If the module is powered but not booted, not enumerated, or AT is unresponsive, pure software cannot recover it; STM32 must control `PWRKEY`, `RESET_N`, or the module power path.

## Backup / Edit Policy

For future `.py` edits in this project, create a same-directory backup before modifying:

```text
filename.py.s.bak_YYYYMMDD_HHMMSS
```

Examples:

```text
main.py.s.bak_20260505_203522
MAX30105.py.s.bak_20260505_200756
heartRate.py.s.bak_20260505_201623
```

## Restore Notes

Device side:

Copy the files under `device_current/` to the MicroPython device filesystem location used by the UniKnect deployment.

Server side:

Copy files under `server_current/` to:

```text
/home/uniknect_upload
```

Then ensure the server has:

```text
/home/uniknect_upload/certs/upload_server.key
```

because this backup intentionally excludes the private key.

Restart the production service using the existing deployment process for `start_upload_server_prod.sh`.

## Verification Checklist

After restoring this backup:

1. Device boot log prints `MAX30102 ready`.
2. Device heart debug prints `HEART state=ok ... bpm=<nonzero>` when finger placement is stable.
3. LCD shows BPM on the LON row right side, not on the NET line.
4. TCP upload lines contain 15 CSV fields and the final field is BPM.
5. Server `/data/latest` JSON contains `heart_bpm`.
6. `/map` shows the Heart Rate card with BPM and a small fixed-height curve.
7. Curve does not grow taller after running for several minutes.
8. Ports `5000` and `9001` are reachable on the server.

## Related Local Materials

EC200U manuals are available under:

```text
D:\code\quactel\EC200U-CN
```

Most relevant for current power/reset work:

```text
Quectel_EC200U系列_硬件设计手册_V1.5.pdf
Quectel_LTE_Standard(U)系列_AT命令手册_V1.1.pdf
Quectel_EC200U系列_LTE_Standard_模块产品规格书_V1.8.pdf
```

STM32 board material referenced during wiring work:

```text
D:\code\quactel\UniKnect\stm32f413zh\um1974-stm32-nucleo144-boards-mb1137-stmicroelectronics.pdf
```
