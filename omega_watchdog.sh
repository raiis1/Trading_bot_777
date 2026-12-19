#!/usr/bin/env bash
set -u
BASE_DIR="/home/aliza6746/Trading_bot_777"
DATA_DIR="$BASE_DIR/data"
LOG_DIR="$BASE_DIR/logs"
PID_FILE="$DATA_DIR/omega_watchdog.pid"
WD_LOG="$LOG_DIR/watchdog.log"
PY_BIN="$BASE_DIR/.venv/bin/python"
[ -x "$PY_BIN" ] || PY_BIN="/usr/bin/python3"
mkdir -p "$DATA_DIR" "$LOG_DIR"
if [ -f "$PID_FILE" ]; then
    OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"
    if [ -n "$OLD_PID" ] && [ "$OLD_PID" != "$$" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        kill "$OLD_PID" 2>/dev/null || true
        sleep 1
    fi
fi
echo "$$" > "$PID_FILE"
trap 'rm -f "$PID_FILE"' EXIT
while true; do
    "$PY_BIN" "$BASE_DIR/omega_weekend_guard.py" --tick >> "$WD_LOG" 2>&1 || true
    sleep 60
done
