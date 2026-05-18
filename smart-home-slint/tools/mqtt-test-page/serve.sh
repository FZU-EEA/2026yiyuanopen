#!/usr/bin/env bash
# Serve the DSLamp MQTT test page from WSL2 so a Windows browser can open it.
#
# WSL2 auto-forwards localhost to Windows, so once this is running you open
#   http://localhost:8099
# in a Windows browser. The page itself talks MQTT-over-WebSocket to
# ws://localhost:9001 (the Mosquitto websockets listener).
#
# Usage:  ./serve.sh [port]
set -euo pipefail

PORT="${1:-8099}"
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==============================================="
echo " DSLamp MQTT 测试页"
echo " 目录   : $DIR"
echo " 地址   : http://localhost:${PORT}"
echo " MQTT   : ws://localhost:9001  (Mosquitto websockets)"
echo "==============================================="
echo "在 Windows 浏览器打开:  http://localhost:${PORT}"
echo "按 Ctrl+C 停止服务。"
echo

cd "$DIR"
exec python3 -m http.server "$PORT" --bind 0.0.0.0
