#!/usr/bin/env bash
# Install mediamtx on the server assuming the binary tarball is already
# placed at /root/mediamtx.tar.gz and /root/mediamtx.yml was scp'd here.
set -euo pipefail

cd /root

echo "[1/4] extracting"
tar -xzf mediamtx.tar.gz
install -m0755 mediamtx /usr/local/bin/mediamtx

echo "[2/4] installing config"
install -m0644 /root/mediamtx.yml /etc/mediamtx.yml

echo "[3/4] systemd unit"
cat >/etc/systemd/system/mediamtx.service <<'UNIT'
[Unit]
Description=mediamtx streaming server
After=network-online.target
Wants=network-online.target

[Service]
ExecStart=/usr/local/bin/mediamtx /etc/mediamtx.yml
Restart=on-failure
RestartSec=2
User=root
LimitNOFILE=65535

[Install]
WantedBy=multi-user.target
UNIT

echo "[4/4] firewall + start"
for p in 1935 8554 8888 8889; do
  iptables -C INPUT -p tcp --dport "$p" -j ACCEPT 2>/dev/null || \
    iptables -I INPUT -p tcp --dport "$p" -j ACCEPT
done
iptables -C INPUT -p udp --dport 8189 -j ACCEPT 2>/dev/null || \
  iptables -I INPUT -p udp --dport 8189 -j ACCEPT

if command -v ufw >/dev/null 2>&1 && ufw status | grep -q "Status: active"; then
  ufw allow 1935/tcp ; ufw allow 8554/tcp ; ufw allow 8888/tcp ; ufw allow 8889/tcp ; ufw allow 8189/udp
fi

systemctl daemon-reload
systemctl enable --now mediamtx
sleep 1
systemctl --no-pager --full status mediamtx | head -15
echo
echo "=== ports ==="
ss -ltnp | grep -E '1935|8554|8888|8889' || true
