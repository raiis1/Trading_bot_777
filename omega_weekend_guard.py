#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# OMEGA Weekend & Anti-Spam Guard v3 for APEX-DNA (Trading_bot_777)

import os
import re
import sys
import time
import signal
import sqlite3
import subprocess
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None

import requests
from requests.adapters import HTTPAdapter

BASE_DIR = Path("/home/aliza6746/Trading_bot_777")
DB_PATH = BASE_DIR / "data" / "apex_pro_stats.db"
LOG_DIR = BASE_DIR / "logs"
WATCHDOG_LOG = LOG_DIR / "main_watchdog.log"
ENV_FILE = BASE_DIR / ".env"

MIN_TICK_INTERVAL_SEC = 50
CRASH_WINDOW_SEC = 600
MAX_CRASHES_IN_WINDOW = 3
CRASH_COOLDOWN_SEC = 900
RESTART_ALERT_MIN_GAP_SEC = 600
VERIFY_ALIVE_SEC = 4.0

_LAST_TICK_TS = 0.0
_CRASH_TIMESTAMPS = deque(maxlen=12)
_COOLDOWN_UNTIL = 0.0
_LAST_COOLDOWN_ALERT_TS = 0.0
_TG_SESSION = None
_ENV_CACHE = None


def _load_env():
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    env = dict(os.environ)
    if ENV_FILE.exists():
        try:
            for raw in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in env:
                    env[k] = v
        except Exception:
            pass
    _ENV_CACHE = env
    return env


def _get_session():
    global _TG_SESSION
    if _TG_SESSION is None:
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=1)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        _TG_SESSION = s
    return _TG_SESSION


def _get_owner_and_token():
    env = _load_env()
    token = ""
    for key in (
        "TELEGRAM_BOT_TOKEN",
        "TG_BOT_TOKEN",
        "BOT_TOKEN",
        "RELAY_BOT_TOKEN",
        "TELEGRAM_TOKEN",
        "TG_TOKEN",
        "TOKEN",
    ):
        if env.get(key):
            token = env[key].strip()
            break
    if not token:
        tok_re = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{20,}$")
        for k, v in env.items():
            if "TOKEN" in k.upper() and "REACT" not in k.upper() and tok_re.match(str(v).strip()):
                token = str(v).strip()
                break
    owner_id = env.get("OWNER_ID") or env.get("ADMIN_ID") or "5773122107"
    return token, str(owner_id).strip()


def send_owner_alert(text):
    token, owner_id = _get_owner_and_token()
    if not token or not owner_id:
        print(f"[OMEGA_GUARD_NO_TG] {text}", flush=True)
        return False

    env = _load_env()
    use_tor = str(env.get("USE_TOR", "0")).strip() in ("1", "true", "True", "yes")
    tor_proxy = env.get("TOR_PROXY", "socks5h://127.0.0.1:9050").strip()
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": owner_id,
        "text": text,
        "disable_web_page_preview": True,
    }

    proxy_attempts = []
    if use_tor:
        proxy_attempts.append({"http": tor_proxy, "https": tor_proxy})
        proxy_attempts.append(None)
    else:
        proxy_attempts.append(None)
        proxy_attempts.append({"http": tor_proxy, "https": tor_proxy})

    sess = _get_session()
    for proxies in proxy_attempts:
        try:
            r = sess.post(url, json=payload, timeout=15, proxies=proxies)
            if r.status_code == 200:
                return True
        except Exception:
            continue
    return False


def _db_conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS pro_settings (key TEXT PRIMARY KEY, value TEXT)"
    )
    return conn


def _get_setting(key, default=""):
    try:
        with _db_conn() as conn:
            row = conn.execute(
                "SELECT value FROM pro_settings WHERE key = ?", (key,)
            ).fetchone()
            return row[0] if row and row[0] is not None else default
    except Exception:
        return default


def _set_setting(key, value):
    try:
        with _db_conn() as conn:
            conn.execute(
                "INSERT INTO pro_settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)),
            )
            conn.commit()
    except Exception as e:
        print(f"[OMEGA_GUARD_DB_ERR] {e}", flush=True)


def _is_us_dst_utc(utc_dt):
    year = utc_dt.year
    mar1 = datetime(year, 3, 1, tzinfo=timezone.utc)
    mar_sun2 = mar1 + timedelta(days=(6 - mar1.weekday()) % 7 + 7)
    dst_start = mar_sun2.replace(hour=7, minute=0, second=0, microsecond=0)

    nov1 = datetime(year, 11, 1, tzinfo=timezone.utc)
    nov_sun1 = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    dst_end = nov_sun1.replace(hour=6, minute=0, second=0, microsecond=0)
    return dst_start <= utc_dt < dst_end


def get_ny_now():
    utc_now = datetime.now(timezone.utc)
    if ZoneInfo is not None:
        try:
            return utc_now.astimezone(ZoneInfo("America/New_York"))
        except Exception:
            pass
    offset_hours = -4 if _is_us_dst_utc(utc_now) else -5
    return utc_now.astimezone(timezone(timedelta(hours=offset_hours)))


def get_baghdad_now():
    return datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=3)))


def get_market_closure_info():
    env = _load_env()
    if str(env.get("FORCE_RUN_WEEKEND", "0")).strip() in ("1", "true", "True"):
        return False, "", "", ""
    if _get_setting("omega_weekend_bypass", "0") == "1":
        return False, "", "", ""

    ny_now = get_ny_now()
    wd = ny_now.weekday()
    mins = ny_now.hour * 60 + ny_now.minute

    if (ny_now.month == 12 and ny_now.day == 25) or (ny_now.month == 1 and ny_now.day == 1):
        reopen_ny = (ny_now + timedelta(days=1)).replace(hour=17, minute=55, second=0, microsecond=0)
        if ny_now.weekday() == 4:
            reopen_ny = (ny_now + timedelta(days=2)).replace(hour=17, minute=55, second=0, microsecond=0)
        reopen_bg = reopen_ny.astimezone(timezone(timedelta(hours=3)))
        cid = f"HOLIDAY_{ny_now.date().isoformat()}"
        return True, cid, "عطلة رسمية للسوق العالمي", reopen_bg.strftime("%Y-%m-%d %I:%M %p بتوقيت بغداد")

    is_closed = (
        (wd == 4 and mins >= 17 * 60 + 5)
        or (wd == 5)
        or (wd == 6 and mins < 17 * 60 + 55)
    )
    if not is_closed:
        return False, "", "", ""

    days_since_fri = (wd - 4) % 7
    fri_date = ny_now.date() - timedelta(days=days_since_fri)
    sun_date = fri_date + timedelta(days=2)
    reopen_ny = ny_now.replace(
        year=sun_date.year,
        month=sun_date.month,
        day=sun_date.day,
        hour=17,
        minute=55,
        second=0,
        microsecond=0,
    )
    reopen_bg = reopen_ny.astimezone(timezone(timedelta(hours=3)))
    cid = f"WEEKEND_{fri_date.isoformat()}"
    return True, cid, "العطلة الأسبوعية لسوق الذهب (السبت والأحد)", reopen_bg.strftime("%Y-%m-%d %I:%M %p بتوقيت بغداد")


def should_main_exit_for_weekend():
    closed, _, _, _ = get_market_closure_info()
    return closed


def weekend_status_banner():
    closed, cid, reason, reopen_str = get_market_closure_info()
    if closed:
        return (
            f"[OMEGA_WEEKEND] السوق مغلق حالياً ({reason} | {cid}). "
            f"تم إيقاف main.py تلقائياً لتوفير الرام حتى: {reopen_str}"
        )
    return "[OMEGA_WEEKEND] السوق مفتوح."


def get_main_pids():
    pids = []
    my_pid = os.getpid()
    my_uid = os.getuid()
    proc_root = Path("/proc")
    if not proc_root.exists():
        return pids
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == my_pid:
            continue
        try:
            if entry.stat().st_uid != my_uid:
                continue
            raw = (entry / "cmdline").read_bytes()
            if not raw:
                continue
            parts = [p.decode("utf-8", errors="ignore") for p in raw.split(b"\x00") if p]
            if not parts:
                continue
            joined = " ".join(parts)
            has_python = "python" in os.path.basename(parts[0]).lower()
            has_main = any(os.path.basename(p) == "main.py" for p in parts[1:])
            if not (has_python and has_main):
                continue
            belongs = "Trading_bot_777" in joined
            if not belongs:
                try:
                    cwd = os.readlink(str(entry / "cwd"))
                    belongs = "Trading_bot_777" in cwd
                except Exception:
                    belongs = True
            if belongs:
                pids.append(pid)
        except Exception:
            continue
    return pids


def stop_main_cleanly():
    pids = get_main_pids()
    if not pids:
        return 0
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if not get_main_pids():
            return len(pids)
        time.sleep(0.3)
    for pid in get_main_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
    return len(pids)


def _trim_log_if_huge(path_obj, max_bytes=262144):
    try:
        if path_obj.exists() and path_obj.stat().st_size > max_bytes:
            data = path_obj.read_bytes()[-65536:]
            path_obj.write_bytes(data)
    except Exception:
        pass


def _tail_watchdog_log(max_lines=8):
    try:
        if not WATCHDOG_LOG.exists():
            return "لا توجد تفاصيل خطأ في السجل."
        lines = WATCHDOG_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()
        tail = [ln.strip() for ln in lines[-max_lines:] if ln.strip()]
        return "\n".join(tail) if tail else "السجل فارغ."
    except Exception:
        return "تعذر قراءة السجل."


def start_main_verified():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _trim_log_if_huge(WATCHDOG_LOG)
    venv_py = BASE_DIR / ".venv" / "bin" / "python"
    py_bin = str(venv_py) if venv_py.exists() else sys.executable
    main_script = str(BASE_DIR / "main.py")

    try:
        log_fh = open(WATCHDOG_LOG, "a", encoding="utf-8")
        log_fh.write(
            f"\n--- [OMEGA_WATCHDOG LAUNCH {get_baghdad_now().strftime('%Y-%m-%d %H:%M:%S')}] ---\n"
        )
        log_fh.flush()
        proc = subprocess.Popen(
            [py_bin, "-u", main_script],
            cwd=str(BASE_DIR),
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        log_fh.close()
    except Exception as e:
        return False, f"فشل تشغيل العملية: {e}"

    time.sleep(VERIFY_ALIVE_SEC)
    if proc.poll() is None and get_main_pids():
        return True, ""
    return False, _tail_watchdog_log(8)


def omega_watchdog_tick(force=False):
    global _LAST_TICK_TS, _COOLDOWN_UNTIL, _LAST_COOLDOWN_ALERT_TS

    now = time.time()
    if not force and (now - _LAST_TICK_TS) < MIN_TICK_INTERVAL_SEC:
        return
    _LAST_TICK_TS = now

    is_closed, closure_id, reason_ar, reopen_bg = get_market_closure_info()
    running_pids = get_main_pids()

    if is_closed:
        stopped_count = 0
        if running_pids:
            stopped_count = stop_main_cleanly()

        last_sleep_id = _get_setting("omega_last_sleep_id", "")
        if last_sleep_id != closure_id:
            _set_setting("omega_last_sleep_id", closure_id)
            extra = "تم إيقاف محرك التداول (main.py) تلقائياً" if stopped_count else "محرك التداول (main.py) متوقف تلقائياً"
            msg = (
                f"🌙 OMEGA Watchdog — وضع العطلة التلقائي\n"
                f"• السبب: {reason_ar}\n"
                f"• الإجراء: {extra} لتوفير الرام، وتم تفعيل وضع السكون التام للحارس (بدون أي رسائل متكررة).\n"
                f"• موعد العودة التلقائية: {reopen_bg} ⏰"
            )
            send_owner_alert(msg)
        return

    last_sleep_id = _get_setting("omega_last_sleep_id", "")
    last_wake_id = _get_setting("omega_last_wake_id", "")
    waking_from_weekend = bool(last_sleep_id and last_wake_id != last_sleep_id)

    if running_pids:
        if waking_from_weekend:
            _set_setting("omega_last_wake_id", last_sleep_id)
        return

    if now < _COOLDOWN_UNTIL:
        return

    while _CRASH_TIMESTAMPS and (now - _CRASH_TIMESTAMPS[0]) > CRASH_WINDOW_SEC:
        _CRASH_TIMESTAMPS.popleft()

    if len(_CRASH_TIMESTAMPS) >= MAX_CRASHES_IN_WINDOW:
        _COOLDOWN_UNTIL = now + CRASH_COOLDOWN_SEC
        if (now - _LAST_COOLDOWN_ALERT_TS) > CRASH_COOLDOWN_SEC:
            _LAST_COOLDOWN_ALERT_TS = now
            err_tail = _tail_watchdog_log(8)
            send_owner_alert(
                "🚨 OMEGA Watchdog — توقف مؤقت لمنع التكرار:\n"
                "محرك التداول (main.py) تعطل 3 مرات متتالية خلال 10 دقائق.\n"
                "تم إيقاف محاولات إعادة التشغيل لمدة 15 دقيقة لتفادي الإزعاج.\n\n"
                f"آخر سطور السجل:\n{err_tail}"
            )
        return

    ok, err_detail = start_main_verified()
    if ok:
        if waking_from_weekend:
            _set_setting("omega_last_wake_id", last_sleep_id)
            send_owner_alert(
                "🔔 OMEGA Watchdog — افتتاح السوق الأسبوعي:\n"
                "تم تشغيل محرك التداول (main.py) تلقائياً بنجاح ✅"
            )
        else:
            _CRASH_TIMESTAMPS.append(now)
            try:
                last_alert_ts = float(_get_setting("omega_last_restart_alert_ts", "0") or "0")
            except Exception:
                last_alert_ts = 0.0
            if (now - last_alert_ts) >= RESTART_ALERT_MIN_GAP_SEC:
                _set_setting("omega_last_restart_alert_ts", str(int(now)))
                send_owner_alert(
                    "🐕 OMEGA Watchdog: تمت إعادة تشغيل محرك التداول (main.py) تلقائياً بنجاح ✅"
                )
    else:
        _CRASH_TIMESTAMPS.append(now)
        if len(_CRASH_TIMESTAMPS) >= MAX_CRASHES_IN_WINDOW:
            _COOLDOWN_UNTIL = now + CRASH_COOLDOWN_SEC
            _LAST_COOLDOWN_ALERT_TS = now
            send_owner_alert(
                "⚠️ OMEGA Watchdog — فشل تشغيل main.py بشكل متكرر:\n"
                "تم تفعيل تهدئة 15 دقيقة لمنع الإزعاج.\n\n"
                f"السبب من السجل:\n{err_detail}"
            )
