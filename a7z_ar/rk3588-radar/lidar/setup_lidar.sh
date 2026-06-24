#!/bin/bash
# Make the direct-LiDAR live pipeline persistent (run as root on the board).
cat > /etc/systemd/system/lidar-eth1.service <<'EOF'
[Unit]
Description=Bring up eth1 for direct LiDAR (VLP-16 6699)
After=network.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/bin/bash /home/cat/lidar-eth1-up.sh
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/lidar-edge.service <<'EOF'
[Unit]
Description=LiDAR edge detection + upload + recording (live)
After=lidar-eth1.service network-online.target
Wants=lidar-eth1.service
[Service]
User=cat
WorkingDirectory=/home/cat
ExecStart=/usr/bin/python3 -u /home/cat/edge_sender.py 114.66.31.212 live
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable lidar-eth1.service lidar-edge.service 2>&1 | tail -1
echo LIDAR_AUTOSTART_SET
