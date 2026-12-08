#!/usr/bin/env bash
set -e
mkdir -p data logs

# Prevent Android from sleeping on Termux
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true

# Start Tor SOCKS5 proxy (127.0.0.1:9050) if installed and not running
if command -v tor >/dev/null 2>&1; then
  if ! pgrep -x tor >/dev/null 2>&1; then
    echo "🧅 Starting Tor proxy..."
    nohup tor > logs/tor.log 2>&1 &
    sleep 5
  fi
fi

# Start Standalone Relay Bot if placed in the same directory
if [ -f "./tg_relay_bot.py" ] && ! pgrep -f "tg_relay_bot.py" >/dev/null 2>&1; then
  echo "📡 Starting Standalone Telegram Relay Bot..."
  nohup python3 tg_relay_bot.py > logs/relay.log 2>&1 &
  sleep 2
fi

# Start APEX-DNA v15.0 Engine
echo "🧬 Starting APEX-DNA v15.0 Trading Engine..."
python3 main.py
