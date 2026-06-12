#!/usr/bin/env bash
# deploy.sh — 把跨编二进制 + mbtiles 推到板子并重启服务
set -e

BOARD=192.168.3.203
USER=radxa
PASS=radxa
BIN=target/aarch64-unknown-linux-gnu/release/ar-hud
MBTILES=assets/map/jinjing.mbtiles  # planetiler-generated, OpenMapTiles schema, bbox 118.58,24.44,118.70,24.56

# 检查二进制存在
if [ ! -f "$BIN" ]; then
  echo "错误：$BIN 不存在，请先跑 cargo build --release --target aarch64-unknown-linux-gnu"
  exit 1
fi

echo "=== 推二进制 ==="
sshpass -p "$PASS" scp -o StrictHostKeyChecking=no "$BIN" ${USER}@${BOARD}:/tmp/ar-hud-new

echo "=== 推 mbtiles ==="
sshpass -p "$PASS" scp -o StrictHostKeyChecking=no "$MBTILES" ${USER}@${BOARD}:/tmp/jinjing.mbtiles

echo "=== 安装到板子 ==="
sshpass -p "$PASS" ssh -o StrictHostKeyChecking=no ${USER}@${BOARD} "
  set -e
  sudo systemctl stop ar-hud 2>/dev/null || true
  sudo install -m 755 /tmp/ar-hud-new /usr/local/bin/ar-hud
  sudo install -m 644 /tmp/jinjing.mbtiles /usr/share/ar-hud/jinjing.mbtiles
  echo '安装完成'
  ls -lh /usr/local/bin/ar-hud /usr/share/ar-hud/jinjing.mbtiles
"

echo "=== 重启服务 ==="
sshpass -p "$PASS" ssh -o StrictHostKeyChecking=no ${USER}@${BOARD} "
  sudo systemctl restart ar-hud
  sleep 2
  systemctl is-active ar-hud && echo '服务已启动' || echo '服务启动失败'
"

echo "=== 部署完成 ==="
