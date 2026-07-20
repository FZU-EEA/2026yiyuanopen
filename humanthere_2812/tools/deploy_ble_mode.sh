#!/usr/bin/env bash
# 切换到独立蓝牙触屏模式 —— 把 ble_main.py 部署为设备上的 :main.py(完全不碰 WiFi/MQTT)。
# 切回雷达模式:重新跑 bash tools/deploy_com71.sh 即可(它会把 firmware/main.py 重新拷回 :main.py)。
# 用法: bash tools/deploy_ble_mode.sh [COM口]
set -e
PORT="${1:-COM71}"
cd "$(dirname "$0")/.."

echo "== 切换到蓝牙触屏模式,部署到 $PORT =="
for f in config.py geometry.py tracker.py renderer.py led_out.py ble_source.py; do
  echo "  cp $f"
  mpremote connect "$PORT" fs cp "firmware/$f" ":$f"
done
echo "  cp ble_main.py -> :main.py"
mpremote connect "$PORT" fs cp "firmware/ble_main.py" ":main.py"

echo "== 复位运行 =="
mpremote connect "$PORT" reset
echo "done. 打开 tools/touch_control.html 连接蓝牙 \"humanthere2812\""
echo "看日志: mpremote connect $PORT repl   (Ctrl-] 退出)"
echo "切回雷达模式: bash tools/deploy_com71.sh"
