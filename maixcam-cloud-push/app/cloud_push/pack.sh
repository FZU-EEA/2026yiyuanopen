#!/usr/bin/env bash
# MaixVision-equivalent packager.
#
# Produces:
#   dist/release_info_v<ver>.yaml
#   dist/cloud_push_v<ver>.zip
#
# The .zip is what you feed to MaixCam's App Store → Install from file,
# or drop into /maixapp/apps/app_store/data/ and scan.

set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
cd "$HERE"

# ---- read metadata from app.yaml (minimal: id + version) ----
APP_ID=$(awk -F': *' '/^id:/{print $2; exit}' app.yaml)
VERSION=$(awk -F': *' '/^version:/{print $2; exit}' app.yaml)
AUTHOR=$(awk -F': *' '/^author:/{print $2; exit}' app.yaml)
NAME=$(awk -F': *' '/^name:/{print $2; exit}' app.yaml)

if [[ -z "${APP_ID:-}" || -z "${VERSION:-}" ]]; then
  echo "app.yaml must define id and version" >&2
  exit 1
fi

echo "packing $APP_ID v$VERSION"

OUT_DIR="dist"
mkdir -p "$OUT_DIR"

ZIP_NAME="${APP_ID}_v${VERSION}.zip"
ZIP_PATH="$OUT_DIR/$ZIP_NAME"
RELEASE_YAML="$OUT_DIR/release_info_v${VERSION}.yaml"

# ---- build zip: app folder with excludes ----
rm -f "$ZIP_PATH"
# use a temp workdir so the zip has a top-level <app_id>/ prefix like app_store expects
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/$APP_ID"

# copy everything except excluded dirs/files
rsync -a \
  --exclude='dist' \
  --exclude='build' \
  --exclude='__pycache__' \
  --exclude='.git' \
  --exclude='.gitignore' \
  --exclude='pack.sh' \
  ./ "$TMP/$APP_ID/"

( cd "$TMP" && zip -qr "$HERE/$ZIP_PATH" "$APP_ID" )

SIZE=$(stat --printf='%s' "$ZIP_PATH" 2>/dev/null || stat -f '%z' "$ZIP_PATH")

# ---- release_info yaml ----
cat > "$RELEASE_YAML" <<EOF
id: $APP_ID
name: $NAME
version: $VERSION
author: $AUTHOR
date: $(date -u +%Y-%m-%dT%H:%M:%SZ)
file: $ZIP_NAME
size: $SIZE
EOF

echo
echo "=== done ==="
ls -la "$OUT_DIR/"
echo
echo "Install options:"
echo "  1) MaixVision IDE → 'Install' → pick $ZIP_PATH"
echo "  2) Copy to device and unzip into /maixapp/apps/:"
echo "     scp $ZIP_PATH root@<maixcam-ip>:/tmp/"
echo "     ssh  root@<maixcam-ip> 'cd /maixapp/apps && unzip -o /tmp/$ZIP_NAME && chown -R 1000:1000 $APP_ID'"
