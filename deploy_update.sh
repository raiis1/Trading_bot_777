#!/bin/bash
set -e
BASE="/home/aliza6746/Trading_bot_777"
TS=$(date +%Y%m%d_%H%M%S)
mkdir -p "$BASE/backups/db_$TS"
cp -f "$BASE/data/apex_v15.db" "$BASE/backups/db_$TS/" 2>/dev/null || true
cp -f "$BASE/data/apex_pro_stats.db" "$BASE/backups/db_$TS/" 2>/dev/null || true

pkill -f "Trading_bot_777/main.py" || true
pkill -f "Trading_bot_777/tg_relay_bot.py" || true
sleep 2
bash /home/aliza6746/start_bots.sh

cd "$BASE"
if [ -n "$(git status --porcelain)" ]; then
    git add -A
    git commit -m "Daily APEX-DNA update $TS" || true
    git push || true
fi
echo "DONE: Bots restarted + DB backed up + Git synced."
