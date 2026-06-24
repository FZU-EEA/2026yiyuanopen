#!/bin/bash
# Install + enable systemd autostart for the LiDAR edge pipeline (run as root on the board).
cat > /etc/systemd/system/lidar-4g.service <<'EOF'
[Unit]
Description=LiDAR edge 4G uplink (EC200A usb1)
After=network.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash /home/cat/lidar-4g-up.sh
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/lidar-edge.service <<'EOF'
[Unit]
Description=LiDAR edge detection + upload + recording
After=lidar-4g.service
Wants=lidar-4g.service
[Service]
User=cat
WorkingDirectory=/home/cat
ExecStart=/usr/bin/python3 -u /home/cat/edge_sender.py 114.66.31.212
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/lidar-tunnel.service <<'EOF'
[Unit]
Description=LiDAR reverse SSH tunnel (board:22 -> server:9022)
After=lidar-4g.service
Wants=lidar-4g.service
[Service]
User=cat
ExecStart=/usr/bin/sshpass -p tkpfFTSA7218 ssh -o StrictHostKeyChecking=no -o ServerAliveInterval=20 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes -N -R 9022:localhost:22 root@114.66.31.212
Restart=always
RestartSec=8
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable lidar-4g.service lidar-edge.service lidar-tunnel.service 2>&1 | tail -1
echo AUTOSTART_ENABLED
