#!/bin/bash
# Build on 40-core build server (10.24.79.1:2424) instead of local.
# Syncs project, runs cargo build with max parallel jobs, fetches binary back.
set -euo pipefail

BUILD_HOST="${BUILD_HOST:-10.24.79.1}"
BUILD_PORT="${BUILD_PORT:-2424}"
BUILD_USER="${BUILD_USER:-eea}"
BUILD_PASS="${BUILD_PASS:-eea}"
REMOTE_DIR="${REMOTE_DIR:-/home/eea/smart_home_slint}"
MODE="${1:-check}"     # check | build | release | aarch64 | run
CARGO_JOBS="${CARGO_JOBS:-40}"

SSH="sshpass -p $BUILD_PASS ssh -p $BUILD_PORT -o StrictHostKeyChecking=no"
RSYNC_E="-e 'sshpass -p $BUILD_PASS ssh -p $BUILD_PORT -o StrictHostKeyChecking=no'"

cd "$(dirname "$0")/.."

echo "[1/3] rsync to $BUILD_USER@$BUILD_HOST:$REMOTE_DIR"
sshpass -p "$BUILD_PASS" rsync -az --delete \
  -e "ssh -p $BUILD_PORT -o StrictHostKeyChecking=no" \
  --exclude='target/' --exclude='.git/' --exclude='.cargo/' \
  ./ "$BUILD_USER@$BUILD_HOST:$REMOTE_DIR/"

echo "[2/3] cargo $MODE on 40 cores"
case "$MODE" in
  check)
    CMD="source ~/.cargo/env && cd $REMOTE_DIR && CARGO_BUILD_JOBS=$CARGO_JOBS cargo check -j $CARGO_JOBS 2>&1"
    ;;
  build)
    CMD="source ~/.cargo/env && cd $REMOTE_DIR && CARGO_BUILD_JOBS=$CARGO_JOBS cargo build -j $CARGO_JOBS 2>&1"
    ;;
  release)
    CMD="source ~/.cargo/env && cd $REMOTE_DIR && CARGO_BUILD_JOBS=$CARGO_JOBS cargo build --release -j $CARGO_JOBS 2>&1"
    ;;
  aarch64)
    CMD="source ~/.cargo/env && cd $REMOTE_DIR && rustup target add aarch64-unknown-linux-gnu 2>&1 | tail -2; CARGO_BUILD_JOBS=$CARGO_JOBS cargo build --release --target aarch64-unknown-linux-gnu -j $CARGO_JOBS 2>&1"
    ;;
  *)
    echo "unknown mode: $MODE" >&2; exit 1 ;;
esac

$SSH "$BUILD_USER@$BUILD_HOST" "$CMD" | tail -50

echo "[3/3] done"
