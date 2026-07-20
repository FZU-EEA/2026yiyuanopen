#!/usr/bin/env bash
# 部署 humanthere_2812 固件到 ESP32-S3 (MicroPython) —— 默认 COM71
# 用法: bash tools/deploy_com71.sh [COM口]
set -e
PORT="${1:-COM71}"
cd "$(dirname "$0")/.."

echo "== 部署到 $PORT =="
for f in firmware/*.py; do
  b="$(basename "$f")"
  echo "  cp $b"
  mpremote connect "$PORT" fs cp "$f" ":$b"
done

echo "== 复位运行 =="
mpremote connect "$PORT" reset
echo "done. 看日志: mpremote connect $PORT repl   (Ctrl-] 退出)"
