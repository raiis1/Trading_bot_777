#!/usr/bin/env bash
# APEX-DNA OMEGA v38.0 — 24/7 Lightweight Process & Heartbeat Watchdog
BOT_DIR="$HOME/Trading_bot_777"
DATA_DIR="$BOT_DIR/data"
LOG_DIR="$BOT_DIR/logs"
PID_FILE="$DATA_DIR/omega_watchdog.pid"
STATUS_FILE="$DATA_DIR/omega_watchdog_status.json"
HB_FILE="$DATA_DIR/omega_heartbeat.json"
WD_LOG="$LOG_DIR/watchdog.log"
PY_BIN="$BOT_DIR/.venv/bin/python"

mkdir -p "$DATA_DIR" "$LOG_DIR"

# Single-instance PID guard
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        exit 0
    fi
fi
echo $$ > "$PID_FILE"

# Load Telegram credentials safely from .env
TG_TOKEN=""
OWNER_CHAT=""
if [ -f "$BOT_DIR/.env" ]; then
    TG_TOKEN=$(grep -E '^(TG_BOT_TOKEN|BOT_TOKEN|TELEGRAM_BOT_TOKEN|RELAY_BOT_TOKEN)=' "$BOT_DIR/.env" | head -n1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" | tr -d '\r')
    OWNER_CHAT=$(grep -E '^(OWNER_ID|ADMIN_ID|TG_OWNER_ID)=' "$BOT_DIR/.env" | head -n1 | cut -d'=' -f2- | tr -d '"' | tr -d "'" | tr -d '\r')
fi
[ -z "$OWNER_CHAT" ] && OWNER_CHAT="5773122107"

RESTARTS=0
RELAY_FAILS=0
LAST_EVENT="startup_ok"

notify_owner() {
    local msg="$1"
    [ -z "$TG_TOKEN" ] && return 0
    curl -s --max-time 12 --socks5-hostname 127.0.0.1:9050 \
        -X POST "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" \
        -d "chat_id=${OWNER_CHAT}" \
        -d "parse_mode=HTML" \
        --data-urlencode "text=🐕 <b>OMEGA Watchdog:</b> ${msg}" >/dev/null 2>&1 || true
}

rotate_log() {
    local f="$1"
    if [ -f "$f" ]; then
        local sz
        sz=$(wc -c < "$f" 2>/dev/null || echo 0)
        if [ "$sz" -gt 2097152 ]; then
            tail -n 1200 "$f" > "${f}.tmp" && mv "${f}.tmp" "$f"
        fi
    fi
}

while true; do
    TOR_OK=1
    MAIN_OK=1
    RELAY_OK=1

    # 1) Check Tor
    if ! pgrep -x tor >/dev/null 2>&1; then
        TOR_OK=0
        tor --RunAsDaemon 1 >/dev/null 2>&1 || true
        sleep 2
        if pgrep -x tor >/dev/null 2>&1; then
            TOR_OK=1
            RESTARTS=$((RESTARTS + 1))
            LAST_EVENT="tor_restarted"
            echo "[$(date '+%F %T')] Restarted tor" >> "$WD_LOG"
        fi
    fi

    # 2) Check main.py alive + heartbeat freshness (restart if frozen > 360s)
    if ! pgrep -f "Trading_bot_777/main.py" >/dev/null 2>&1; then
        MAIN_OK=0
    elif [ -f "$HB_FILE" ]; then
        HB_AGE=$("$PY_BIN" -c 'import json,time,sys; d=json.load(open(sys.argv[1])); print(int(time.time()-float(d.get("ts",0))))' "$HB_FILE" 2>/dev/null || echo 0)
        if [ "$HB_AGE" -gt 360 ]; then
            echo "[$(date '+%F %T')] main.py heartbeat stale (${HB_AGE}s) -> restarting" >> "$WD_LOG"
            pkill -f "Trading_bot_777/main.py" >/dev/null 2>&1 || true
            sleep 2
            MAIN_OK=0
        fi
    fi

    if [ "$MAIN_OK" -eq 0 ]; then
        cd "$BOT_DIR" && nohup "$PY_BIN" -u "$BOT_DIR/main.py" >> "$LOG_DIR/engine.log" 2>&1 &
        RESTARTS=$((RESTARTS + 1))
        LAST_EVENT="main_restarted"
        echo "[$(date '+%F %T')] Auto-restarted main.py" >> "$WD_LOG"
        notify_owner "تمت إعادة تشغيل محرك التداول (<code>main.py</code>) تلقائياً بنجاح ✅"
        MAIN_OK=1
    fi

    # 3) Check tg_relay_bot.py alive + HTTP /health probe
    if ! pgrep -f "Trading_bot_777/tg_relay_bot.py" >/dev/null 2>&1; then
        RELAY_OK=0
    else
        if curl -fsS --max-time 4 http://127.0.0.1:8787/health >/dev/null 2>&1; then
            RELAY_FAILS=0
        else
            RELAY_FAILS=$((RELAY_FAILS + 1))
            if [ "$RELAY_FAILS" -ge 3 ]; then
                pkill -f "Trading_bot_777/tg_relay_bot.py" >/dev/null 2>&1 || true
                sleep 2
                RELAY_OK=0
                RELAY_FAILS=0
            fi
        fi
    fi

    if [ "$RELAY_OK" -eq 0 ]; then
        cd "$BOT_DIR" && nohup "$PY_BIN" -u "$BOT_DIR/tg_relay_bot.py" >> "$LOG_DIR/relay.log" 2>&1 &
        RESTARTS=$((RESTARTS + 1))
        LAST_EVENT="relay_restarted"
        echo "[$(date '+%F %T')] Auto-restarted tg_relay_bot.py" >> "$WD_LOG"
        sleep 3
        notify_owner "تمت إعادة تشغيل بوت الواجهة (<code>tg_relay_bot.py</code>) تلقائياً بنجاح ✅"
        RELAY_OK=1
    fi

    # 4) Check companion Reactions_bot if installed
    if [ -f "$HOME/Reactions_bot/reactions_bot.py" ]; then
        if ! pgrep -f "Reactions_bot/reactions_bot.py" >/dev/null 2>&1; then
            nohup python3 -u "$HOME/Reactions_bot/reactions_bot.py" >> "$HOME/Reactions_bot/reactions.log" 2>&1 &
            RESTARTS=$((RESTARTS + 1))
            LAST_EVENT="reactions_restarted"
            echo "[$(date '+%F %T')] Auto-restarted reactions_bot.py" >> "$WD_LOG"
        fi
    fi

    # 5) Rotate logs > 2MB & write live watchdog telemetry
    rotate_log "$LOG_DIR/engine.log"
    rotate_log "$LOG_DIR/relay.log"
    rotate_log "$WD_LOG"

    NOW_TS=$(date +%s)
    printf '{"ts":%s,"restarts":%s,"last_event":"%s","tor_ok":%s,"main_ok":%s,"relay_ok":%s}\n' \
        "$NOW_TS" "$RESTARTS" "$LAST_EVENT" "$TOR_OK" "$MAIN_OK" "$RELAY_OK" > "${STATUS_FILE}.tmp" \
        && mv "${STATUS_FILE}.tmp" "$STATUS_FILE"

    sleep 60
done
