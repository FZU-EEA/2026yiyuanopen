# FCM360W Device Information

## Basic Info
- **Model**: FCM360W (Quectel WiFi+BLE module, Eswin ECR6600F chip)
- **Firmware (OCPU)**: FCM360WAAR02A01M04_OCPU_QPY
- **Firmware (CLI)**: FCM360WAAR11A02_CC.bin (SDK: ECR6600F_v2.1.64_yiyuan)
- **QuecPython**: v1.12 (Wed_Jun_5_2024_4:11:04_PM)
- **Release**: 1.13.0
- **QPY Version**: V0001
- **Manufacturer**: Quectel
- **SN**: P1N25AA0Y00192508

## MAC Addresses
- STA: 00:9c:17:26:50:d0
- AP:  00:9c:17:26:50:d1
- BLE: 00:9c:17:26:48:59

## Serial Ports (CH342 dual-port)
- COM88: Port A - CLI standalone console (AT-like commands)
- COM89: Port B - QuecPython REPL (raw REPL mode, single-session limitation)

## Available QuecPython Modules
```
app_fota          pm                ucollections      uhashlib
app_fota_updater  usocket           example           usys
app_fota_mount    misc              utime             umqtt
app_fota_download ymodem            urandom           SecureData
sys_bus           modem             ubinascii         queue
__main__          file_crc32        _boot_WIFI        request
binascii          time              ujson             network
ble               ql_fs             micropython       uio
fota              machine           _thread           uos
checksum          osTimer           sys               ure
checkNet          backup_restore    uarray
gc                utils             uerrno
log               builtins          ustruct
```

## machine Module
Submodules: ExtInt, I2C, Pin, RTC, SPI, SoftReset, Timer, UART, WDT

### Pin
- Constants: IN=0, OUT=1, PULL_PU=1, PULL_PD=2, PULL_DISABLE=0, BLINK_ON=1, BLINK_OFF=0
- Methods: init, value, off, on, write, read, set_dir, get_dir, blink

### ExtInt (External Interrupt)
- Constants: GPIO0, IRQ_FALLING, IRQ_RISING, IRQ_RISING_FALLING, PULL_DISABLE, PULL_PD, PULL_PU
- Methods: count_reset, disable, enable, line, read_count, read_level

### I2C
- Constants: I2C0, STANDARD_MODE, FAST_MODE, ENHANCED_FAST_MODE
- Methods: read, write, close

### SPI
- Constants: SPI0
- Methods: read, write, write_read, close

### UART
- Constants: UART0, UART2, REPL_UART
- Methods: any, close, read, readinto, readline, write, init, readOnce, set_callback, writeOnce

### Timer
- Constants: Timer0, Timer1, Timer2, Timer3, ONE_SHOT, PERIODIC
- Methods: start, stop

### RTC
- Methods: datetime, enable_alarm, init, register_callback, set_alarm

### WDT
- Methods: feed, stop

## GPIO Pin Map (0-19)
| GPIO | dir | val | Status |
|------|-----|-----|--------|
| GPIO0  | -2  | -2  | Special (possibly reserved) |
| GPIO1  | -1  | -1  | Unavailable/Muxed |
| GPIO2  | -1  | -1  | Unavailable/Muxed |
| GPIO3  | -1  | -1  | Unavailable/Muxed |
| GPIO4  | -1  | -1  | Unavailable/Muxed |
| GPIO5  | -1  | -1  | Unavailable/Muxed |
| GPIO6  | 1   | 0   | Output, Low |
| GPIO7  | 1   | 0   | Output, Low |
| GPIO8  | 1   | 0   | Output, Low |
| GPIO9  | 1   | 0   | Output, Low |
| GPIO10 | 1   | 0   | Output, Low |
| GPIO11 | -1  | -1  | Unavailable/Muxed |
| GPIO12 | 1   | 0   | Output, Low |
| GPIO13 | 1   | 0   | Output, Low |
| GPIO14 | 1   | 0   | Output, Low |
| GPIO15 | 1   | 0   | Output, Low |
| GPIO16 | 1   | 0   | Output, Low |
| GPIO17 | -1  | -1  | Unavailable/Muxed |
| GPIO18 | -1  | -1  | Unavailable/Muxed |
| GPIO19 | 1   | 0   | Output, Low |

Note: dir=-1/val=-1 means the pin is muxed for other functions (UART/SPI/I2C/WiFi/BLE)

## modem Module
- getDevModel() → FCM360W
- getDevFwVersion() → FCM360WAAR02A01M04_OCPU_QPY
- getDevMAC() → 00:9c:17:26:50:d0
- getDevProductId() → Quectel
- getDevSN() → P1N25AA0Y00192508

## misc Module
### ADC
- Constants: ADC0, ADC1, ADC2
- Methods: open, read, close

### PWM
- Constants: PWM0~PWM5, ABOVE_10US, ABOVE_1US, ABOVE_BELOW_US, ABOVE_MS
- Methods: open, close

### PWM_V2 (available)

### Power
- Methods: getVbatt, powerDown, powerDownReason, powerOnReason, powerRestart

### Other
- replEnable, replUpdatePassswd

## network Module
- Modes: AP_MODE, AP_STA_MODE, NONE_MODE, STA_MODE
- Wait: NO_WAIT, WAIT_FOREVER
- Class: WLAN

## ble Module (Full BLE support)
### Server (GATT Server)
- serverInit, serverRelease, gattStart, gattStop
- addService, addChara, addCharaValue, addCharaDesc, addOrClearService
- changeCharaValue, sendNotification, sendIndication

### Client (GATT Client)
- clientInit, clientRelease, connect, disconnect, cancelConnect
- discoverAllService, discoverAllChara, discoverAllCharaDesc, discoverAllIncludes, discoverByUUID
- readCharaByHandle, readCharaByUUID, readCharaDesc, readMultiChara
- writeChara, writeCharaDesc, writeCharaNoRsp
- exchangeMtu

### Advertising
- advStart, advStop, setAdvData, setAdvParam, setAdvRspData
- setLocalName, getPublicAddr, getStatus

### Scanning
- scanStart, scanStop, setScanFilter, setScanParam

### iBeacon
- readIbeaconCfg, setIbeaconData, writeIbeaconCfg

## CLI Commands (COM88)
WiFi: sta, softap, ql_wifi_sta, ql_wifi_scan, ql_wifi_stop, wifistate
Network: ifconfig, ping, iperf, sntp, telnet
HTTP: ql_httpserver
BLE: ble, ble_switch_mode, bch, hci, rx_dump
Sniffer: sniffer_start/stop, recv_mgmt_start/stop
System: reboot, log, wdt, read, write, efuse
NV: anvg/anvs/anvd, cnvg/cnvs/cnvd, dnvg/dnvs/dnvd
Factory: adc, mac, btmac, sn, scan, set_mac, set_sn
Power: ql_set_sleep_mode
WPA: wpa, wpb

## Filesystem
- /usr/system_config.json (15 bytes): `{"replFlag": 0}`
- /bak/ (empty backup directory)

## FOTA (Firmware Over The Air)
- fota: write, flush, verify, httpDownload
- app_fota: AppFotaPkgMount, app_fota_download, app_fota_updater
- backup_restore: bak_update, bak_file, _check, _checkError

## Known Limitations
- COM89 raw REPL only works once per USB enumeration (need replug for new session)
- QuecPython REPL requires raw REPL mode (Ctrl+A) to interact programmatically
