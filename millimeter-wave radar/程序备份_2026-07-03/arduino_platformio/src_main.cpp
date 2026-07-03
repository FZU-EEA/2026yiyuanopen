/*
 * E54-24LD12D 毫米波雷达 <-> ESP32-S3-N16R8  USB 透传桥 (PlatformIO 版)
 * ------------------------------------------------------------
 * 作用: 把雷达 256000bps UART 数据原样转发到 USB(电脑),
 *       同时把电脑发来的命令原样转给雷达(二次开发/配参用)。
 *
 * 接线:
 *   雷达 VCC -> ESP32 5V
 *   雷达 GND -> ESP32 GND
 *   雷达 TX  -> ESP32 GPIO18 (RADAR_RX_PIN)   ★5V供电时注意电平, 见文档
 *   雷达 RX  -> ESP32 GPIO17 (RADAR_TX_PIN)
 */
#include <Arduino.h>

#define RADAR_RX_PIN 18   // ESP32 接收脚  <- 雷达 TX
#define RADAR_TX_PIN 17   // ESP32 发送脚  -> 雷达 RX
#define RADAR_BAUD   256000

HardwareSerial Radar(1);  // 用 UART1 接雷达

void setup() {
  Serial.begin(115200);   // USB CDC: 原生 USB 下波特率仅占位, 按 USB 全速跑
  Radar.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
}

void loop() {
  // 雷达 -> 电脑
  while (Radar.available()) {
    Serial.write(Radar.read());
  }
  // 电脑 -> 雷达
  while (Serial.available()) {
    Radar.write(Serial.read());
  }
}
