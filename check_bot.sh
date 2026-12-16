#!/bin/bash
echo "============================================"
echo "  APEX-DNA RAM & EXPERT-17 LIVE DASHBOARD"
echo "============================================"
free -m | awk 'NR==1 || NR==2 {print}'
echo ""
echo "--- Bot Process RAM (MB) ---"
ps -eo pid,rss,cmd --sort=-rss | grep -E "Trading_bot_777/(main|tg_relay_bot)\.py|reactions_bot\.py" | grep -v grep | awk '{printf "PID %-6s | %6.1f MB | %s %s\n", $1, $2/1024, $3, $4}'
echo ""
echo "--- Database Sizes ---"
du -sh /home/aliza6746/Trading_bot_777/data/*.db* 2>/dev/null
echo ""
echo "--- Expert 17 + Spread Guard Stats ---"
/home/aliza6746/Trading_bot_777/.venv/bin/python -c '
import sqlite3, os
db = "/home/aliza6746/Trading_bot_777/data/apex_v15.db"
if not os.path.exists(db):
    print("DB not found")
else:
    c = sqlite3.connect(db, timeout=3)
    try:
        rows = c.execute("SELECT applied, COUNT(*) FROM ai_judge_log GROUP BY applied").fetchall()
        print("Summary:", dict(rows) if rows else "No decisions logged yet")
        last = c.execute("SELECT ts_baghdad, provider, side, orig_score, final_score, applied, latency_ms, reason FROM ai_judge_log ORDER BY id DESC LIMIT 8").fetchall()
        for r in last:
            print(f"  {r[0]} | {r[1][:18]:18s} | {r[2]:4s} | {r[3]:.0f}->{r[4]:.0f} | {r[5]:16s} | {r[6]}ms | {r[7][:40]}")
    except Exception as e:
        print("Info:", e)
    c.close()
'
