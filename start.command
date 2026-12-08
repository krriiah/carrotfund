#!/bin/bash
# Double-click this file to set up (first time) and start the Carrot bot.
cd "$(dirname "$0")" || exit 1
echo "Carrot Exchange bot launcher"

# 1. Python
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c "import sys; sys.exit(sys.version_info < (3, 10))" 2>/dev/null; then
  echo "You need Python 3.10 or newer. Opening the download page — install it, then double-click this file again."
  open "https://www.python.org/downloads/macos/"
  read -n 1 -s -r -p "Press any key to close."
  exit 1
fi

# 2. Private Python environment + libraries (first run only)
if [ ! -d ".venv" ]; then
  echo "First run: installing what the bot needs (about a minute)…"
  python3 -m venv .venv || { echo "Couldn't create the environment."; read -n 1 -s -r; exit 1; }
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -r requirements.txt || { echo "Install failed — check your internet."; read -n 1 -s -r; exit 1; }
fi

# 3. Settings
if [ ! -f ".env" ]; then
  cp .env.example .env
  echo
  echo "Opening your settings in TextEdit. Paste in the bot token and the three IDs,"
  echo "save (⌘S), then double-click start.command again."
  open -e .env
  read -n 1 -s -r -p "Press any key to close."
  exit 0
fi
if grep -q "paste-bot-token-here\|=000000000000000000" .env; then
  echo "Your settings still have placeholders. Opening them — fill them in, save, and run this again."
  open -e .env
  read -n 1 -s -r -p "Press any key to close."
  exit 0
fi

# 4. Check, then run
.venv/bin/python test_parsers.py || { read -n 1 -s -r -p "Parser test failed. Press any key."; exit 1; }
echo "Starting the bot. Leave this window open — closing it (or sleeping the Mac) stops the bot."
.venv/bin/python bot.py
echo
read -n 1 -s -r -p "Bot stopped. Press any key to close."
