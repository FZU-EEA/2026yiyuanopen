#!/usr/bin/env bash
# ============================================================
# Cloud setup for the smart-home WebUI — Debian 12 (bookworm).
# Project lives in a named directory under the home folder:
#     /root/smarthome-webui/{site,deploy}
# Run as root on the cloud host. Idempotent.
#
#   bash /root/smarthome-webui/deploy/setup-cloud.sh "<board_pubkey>" <user> <pass>
# ============================================================
set -euo pipefail

BOARD_PUBKEY="${1:?need board ed25519 pubkey as arg 1}"
AUTH_USER="${2:-admin}"
AUTH_PASS="${3:?need basic-auth password as arg 3}"
TUNNEL_USER="shtunnel"
PROJ="/root/smarthome-webui"
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "==> [1/6] apt install nginx + apache2-utils"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
command -v nginx    >/dev/null || apt-get install -y -qq nginx
command -v htpasswd >/dev/null || apt-get install -y -qq apache2-utils
nginx -v

echo "==> [2/6] tunnel user '$TUNNEL_USER' + authorize board key"
id "$TUNNEL_USER" >/dev/null 2>&1 || useradd -m -s /bin/bash "$TUNNEL_USER"
install -d -m 700 -o "$TUNNEL_USER" -g "$TUNNEL_USER" "/home/$TUNNEL_USER/.ssh"
AK="/home/$TUNNEL_USER/.ssh/authorized_keys"; touch "$AK"
grep -qF "$BOARD_PUBKEY" "$AK" || echo "$BOARD_PUBKEY" >> "$AK"
chown "$TUNNEL_USER:$TUNNEL_USER" "$AK"; chmod 600 "$AK"

echo "==> [3/6] web root perms (nginx serves from $PROJ/site under /root)"
install -d "$PROJ/site"
# allow the www-data worker to traverse /root into the project (no listing)
chmod o+x /root "$PROJ"
chmod -R o+rX "$PROJ/site"

echo "==> [4/6] basic-auth file"
htpasswd -bc /etc/nginx/.htpasswd "$AUTH_USER" "$AUTH_PASS"

echo "==> [5/6] nginx site"
cp "$HERE/nginx-smarthome.conf" /etc/nginx/sites-available/smarthome.conf
ln -sf /etc/nginx/sites-available/smarthome.conf /etc/nginx/sites-enabled/smarthome.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t

echo "==> [6/6] restart nginx"
systemctl enable nginx >/dev/null 2>&1 || true
systemctl restart nginx
systemctl --no-pager --full status nginx | head -3 || true

echo
echo "DONE. site root = $PROJ/site   (port 8080, auth $AUTH_USER/$AUTH_PASS)"
echo "Tunnel user = $TUNNEL_USER  (board reverse-tunnels into 127.0.0.1:18765/18090)"
