#!/bin/bash
# Oracle Cloud (Ubuntu) sunucusunda botu 7/24 calisan bir servis olarak kurar.
# Kullanim: bash kurulum.sh
set -e
cd "$(dirname "$0")"
sudo apt-get update -y
sudo apt-get install -y python3 python3-requests
sudo timedatectl set-timezone Europe/Istanbul

sudo tee /etc/systemd/system/forexbot.service > /dev/null <<EOF
[Unit]
Description=Forex haber Telegram botu
After=network-online.target

[Service]
WorkingDirectory=$(pwd)
ExecStart=/usr/bin/python3 $(pwd)/bot.py
Restart=always
RestartSec=10
User=$(whoami)

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now forexbot
echo "Kuruldu. Durum: sudo systemctl status forexbot"
