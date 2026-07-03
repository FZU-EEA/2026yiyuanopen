/*
 * E54-24LD12D 雷达 <-> ESP32-WROOM-32D  USB 透传桥 (Arduino)
 * ------------------------------------------------------------
 * 用 UART2 接雷达, UART0(板载USB-UART芯片) 与电脑通信。
 *
 * 接线:
 *   雷达 5V   -> ESP32 5V / VIN
 *   雷达 GND  -> ESP32 GND
 *   雷达 TXD  -> ESP32 GPIO16 (RX2)   ★接 TXD, 不是 DEBUG/DP/DM
 *   雷达 RXD  -> ESP32 GPIO17 (TX2)
 *
 * Arduino IDE:
 *   开发板选 "ESP32 Dev Module"; 波特率与电脑侧脚本都用 256000。
 *   烧录用板载 USB 口即可。
 */
#define RADAR_RX_PIN 16   // ESP32 收 <- 雷达 TXD
#define RADAR_TX_PIN 17   // ESP32 发 -> 雷达 RXD
#define RADAR_BAUD   256000

void setup() {
  Serial.begin(RADAR_BAUD);                 // UART0 -> 板载USB芯片 -> 电脑
  Serial2.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
}

void loop() {
  while (Serial2.available()) Serial.write(Serial2.read());   // 雷达 -> 电脑
  while (Serial.available())  Serial2.write(Serial.read());   // 电脑 -> 雷达
}
