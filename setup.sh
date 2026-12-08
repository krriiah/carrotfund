#!/bin/bash
# Run on the Google Cloud VM:  bash ~/carrot-bot/setup.sh
set -e
cd "$(dirname "$0")"
echo "Setting up the Carrot Exchange bot..."

sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv nano >/dev/null
[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

[ -f .env ] || cp .env.example .env
if grep -q "paste-bot-token-here\|=000000000000000000" .env; then
  echo
  echo "Next: fill in your settings. Run:   nano ~/carrot-bot/.env"
  echo "Paste the token and IDs (right-click or Ctrl+V), then Ctrl+O, Enter, Ctrl+X to save and exit."
  echo "Then run this again:                bash ~/carrot-bot/setup.sh"
  exit 0
fi

.venv/bin/python test_parsers.py

sudo tee /etc/systemd/system/carrotbot.service >/dev/null <<UNIT
[Unit]
Description=Carrot Exchange bot
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$PWD
Environment=PYTHONUNBUFFERED=1
ExecStart=$PWD/.venv/bin/python bot.py
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
UNIT

sudo systemctl daemon-reload
sudo systemctl enable carrotbot >/dev/null 2>&1
sudo systemctl restart carrotbot
sleep 5
sudo systemctl --no-pager --lines=5 status carrotbot || true
echo
echo "Bot is running as a service and restarts automatically after crashes or reboots."
echo "Watch its log:   sudo journalctl -u carrotbot -f      (Ctrl+C to stop watching)"
echo "After editing .env:  sudo systemctl restart carrotbot"
