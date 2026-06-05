# A7Z BLE Subscribe Mode Interface

Status: current UniKnect/EC200U implementation, 2026-06-05

This document describes the BLE interface currently exposed by the UniKnect device for the A7Z helmet/HUD side. It intentionally documents the working short-UUID subscribe mode, not the original full `200helmet` 128-bit UUID protocol.

## 1. Scope

UniKnect acts as a BLE Peripheral / GATT Server.

A7Z acts as a BLE Central / GATT Client.

The link is used for one-way telemetry from UniKnect to A7Z through BLE Notify.

There is no required BLE write command from A7Z to UniKnect except the standard CCCD subscribe write.

## 2. Pairing And Security

Pairing/bonding is not supported in the current deployment.

Tested module firmware:

```text
EC200UCNAAR03A15M08
```

The firmware rejects the SMP pairing command:

```text
AT+QBTLESMPCFG=?
+CME ERROR: invalid command line
```

Therefore A7Z must connect without requiring pairing.

Use a normal unpaired BLE GATT connection.

## 3. Advertising

| Item | Value |
| --- | --- |
| GAP name | `200helmet` |
| Role | Peripheral |
| Connectable | Yes |
| Pairing | None |
| Bonding | None |

A7Z should scan for the exact advertised name:

```text
200helmet
```

## 4. GATT Layout

The current UniKnect `quectel.BLE` wrapper accepts short integer UUIDs only. The original A7Z 128-bit UUIDs are not used in this working mode.

| Role | UUID | Type | Properties |
| --- | --- | --- | --- |
| Primary service | `0xFFE0` | 16-bit UUID | Primary service |
| Telemetry characteristic | `0xFFE1` | 16-bit UUID | Read + Notify |
| CCCD descriptor | `0x2902` | 16-bit UUID | Read + Write |

Characteristic value maximum length:

```text
244 bytes
```

Current Notify payload limit in firmware:

```text
180 bytes
```

## 5. Subscribe Mode

The EC200U side now uses subscription-assumed mode:

- On BLE connection, UniKnect marks Notify as enabled internally.
- CCCD initial value is set to `0100`.
- UniKnect starts attempting Notify after connection.
- If A7Z writes CCCD `0000`, UniKnect disables Notify.
- If A7Z writes CCCD `0100`, UniKnect confirms Notify enabled.

A7Z should still perform the standard BLE subscribe action after every connection:

```text
write CCCD 0x2902 with bytes: 0x01 0x00
```

In hex-string logs this appears as:

```text
0100
```

To unsubscribe:

```text
write CCCD 0x2902 with bytes: 0x00 0x00
```

In hex-string logs this appears as:

```text
0000
```

Important: subscription is client-owned in BLE. The EC200U subscription-assumed behavior reduces manual operation, but A7Z should still auto-subscribe on each reconnect for standards-compliant behavior.

## 6. A7Z Connection Flow

Recommended A7Z client flow:

1. Scan for BLE device name `200helmet`.
2. Connect to the device.
3. Discover primary service `0xFFE0`.
4. Discover characteristic `0xFFE1`.
5. Enable Notify by writing `0x01 0x00` to CCCD `0x2902`.
6. Start parsing Notify payloads from characteristic `0xFFE1`.
7. On disconnect, repeat from step 1.

Do not depend on bonding to remember CCCD state. Subscribe again after every reconnect.

## 7. Telemetry Payload

Encoding:

```text
UTF-8 / ASCII text
```

Frame delimiter:

```text
one BLE Notify packet = one complete frame
```

There is no trailing newline in the current implementation.

Reason: EC200U sends Notify through an AT command with quoted string payload. Literal CR/LF inside the payload can break `AT+QBTGATSNOD`, so the firmware strips `\r` and `\n`.

Field format:

```text
KEY:value;KEY:value;KEY:value
```

Current frame schema:

```text
HR:{bpm};SPD:{speed_int};SPD_KMH:{speed_float};LAT:{latitude};LON:{longitude};SAT:{satellites};DUR:{seconds};BT:1;ANT:0;GPS:{gps};RADAR_OK:0
```

Example:

```text
HR:72;SPD:18;SPD_KMH:18.4;LAT:24.50050;LON:118.64000;SAT:9;DUR:538;BT:1;ANT:0;GPS:1;RADAR_OK:0
```

No `HDG` field is sent.

No `BAT` field is sent.

Unknown keys should be ignored by A7Z.

Missing keys should keep previous value or fall back to zero/default on the A7Z side.

## 8. Field Definitions

| Key | Type | Unit / Values | Meaning |
| --- | --- | --- | --- |
| `HR` | int | bpm | Heart rate |
| `SPD` | int | km/h | Rounded integer speed |
| `SPD_KMH` | float | km/h | Speed with one decimal |
| `LAT` | float | degrees | WGS84 latitude |
| `LON` | float | degrees | WGS84 longitude |
| `SAT` | int | count | GNSS satellite count |
| `DUR` | int | seconds | Seconds since UniKnect BLE module start |
| `BT` | int | `1` | Placeholder, always phone/BT present |
| `ANT` | int | `0` | Placeholder, no ANT strap integration |
| `GPS` | int | `0` or `1` | `1` when GPS fix is considered valid |
| `RADAR_OK` | int | `0` | Placeholder, no radar integration |

GPS validity rule on UniKnect:

```text
GPS = 1 when SAT >= 4 and LAT != 0.0 and LON != 0.0
```

## 9. Update Rate

UniKnect limits BLE Notify sending to:

```text
SEND_INTERVAL_MS = 200
```

Maximum BLE telemetry rate:

```text
5 Hz
```

The actual rate can be lower when:

- A7Z is disconnected.
- Audio recording/upload is busy.
- Sensor/GNSS/network logic is blocking.
- EC200U Notify command fails.

## 10. Error Handling Requirements For A7Z

A7Z should:

- Auto-reconnect when disconnected.
- Re-subscribe after every reconnect.
- Parse one Notify packet as one frame.
- Ignore malformed `KEY:value` pairs.
- Ignore unknown keys.
- Accept frames without trailing newline.
- Accept short UUID service `0xFFE0` and characteristic `0xFFE1`.
- Not require BLE pairing or bonding.

## 11. nRF Connect Manual Test

1. Scan for `200helmet`.
2. Connect.
3. Open service `0xFFE0`.
4. Open characteristic `0xFFE1`.
5. Enable Notify.
6. Expected UniKnect log:

```text
[HELMET-BLE] descriptor uuid=65505 desc_uuid=10498 value=0100
[HELMET-BLE] notify enabled
```

7. Expected Notify payload:

```text
HR:0;SPD:0;SPD_KMH:0.0;LAT:0.00000;LON:0.00000;SAT:0;DUR:...;BT:1;ANT:0;GPS:0;RADAR_OK:0
```

If nRF does not manually enable Notify, the EC200U may still attempt Notify because of subscription-assumed mode, but the standards-compliant test is still to enable Notify.
