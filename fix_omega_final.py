#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import ast
import hashlib
import os
import py_compile
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HOME_DIR = Path("/home/aliza6746")
BASE_DIR = HOME_DIR / "Trading_bot_777"
BACKUP_DIR = BASE_DIR / "backups" / f"omega_final_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
PROTECTED_FILE = BASE_DIR / "apex_channels_reports.py"
GUARD_FILE = BASE_DIR / "omega_weekend_guard.py"

WATCHDOG_MARKERS = (
    "OMEGA Watchdog",
    "إعادة تشغيل محرك التداول",
)

UNRELATED_MARKERS = (
    "poll_triggered_alerts",
    "vip_subs",
    "MemAvailable",
    "تنظيف الكاش",
    "build_period_report",
    "private_report_log",
    "sync_engine_log",
)

OMEGA_GUARD_CODE = r'''#!/usr/bin/env python3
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
'''


def sha256_file(path: Path) -> str:
    if not path.exists():
        return "MISSING"
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_file(path: Path, backed_up: dict):
    if path in backed_up:
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = path.name if path.parent == BASE_DIR else f"{path.parent.name}__{path.name}"
    dst = BACKUP_DIR / safe_name
    shutil.copy2(path, dst)
    backed_up[path] = dst


def build_parent_map(tree):
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    return parent


def slice_source(lines, node):
    return "".join(lines[node.lineno - 1 : node.end_lineno])


def get_indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" "))]


def kill_all_bot_processes():
    my_pid = os.getpid()
    parent_pid = os.getppid()
    my_uid = os.getuid()
    targets = []
    proc_root = Path("/proc")
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid in (my_pid, parent_pid):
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
            if "fix_omega_final.py" in joined:
                continue
            basenames = [os.path.basename(p) for p in parts]
            try:
                cwd = os.readlink(str(entry / "cwd"))
            except Exception:
                cwd = ""
            is_bot = any(
                b in ("main.py", "tg_relay_bot.py", "reactions_bot.py", "omega_watchdog.py", "watchdog.py", "watchdog.sh")
                for b in basenames
            ) or (
                "python" in basenames[0].lower() and ("Trading_bot_777" in joined or "Trading_bot_777" in cwd or "trading_ai" in joined)
            ) or (
                "watchdog" in joined.lower() and ("Trading_bot_777" in joined or "home/aliza6746" in joined)
            )
            if is_bot:
                targets.append((pid, f"{joined[:120]} [cwd={cwd}]"))
        except Exception:
            continue

    if not targets:
        print("  [PROC] لا توجد عمليات بوت قديمة شغالة.")
        return

    for pid, info in targets:
        print(f"  [SIGTERM] PID={pid} | {info}")
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass

    deadline = time.time() + 5.0
    while time.time() < deadline:
        if not any(Path(f"/proc/{pid}").exists() for pid, _ in targets):
            break
        time.sleep(0.3)

    for pid, info in targets:
        if Path(f"/proc/{pid}").exists():
            print(f"  [SIGKILL] PID={pid} | {info}")
            try:
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass


def discover_files():
    py_files = []
    sh_files = []
    skip_dirs = {"backups", ".venv", "venv", "__pycache__", ".git", "data", "logs", ".cache", ".local", ".config", "node_modules"}
    roots = [BASE_DIR]
    for extra in (HOME_DIR / "trading_ai", Path("/mnt"), Path("/media")):
        if extra.exists():
            roots.append(extra)

    seen = set()
    for root_dir in roots:
        for root, dirs, files in os.walk(root_dir):
            dirs[:] = [d for d in dirs if d not in skip_dirs and not d.startswith(".")]
            for fname in sorted(files):
                p = Path(root) / fname
                if p in seen:
                    continue
                seen.add(p)
                if fname in ("apex_channels_reports.py", "omega_weekend_guard.py", "fix_omega_final.py"):
                    continue
                if fname.startswith("upgrade_apex_"):
                    continue
                if fname.endswith(".py"):
                    py_files.append(p)
                elif fname.endswith(".sh"):
                    sh_files.append(p)

    for p in sorted(HOME_DIR.glob("*.py")):
        if p not in seen and p.name != "fix_omega_final.py" and not p.name.startswith("upgrade_apex_"):
            py_files.append(p)
    for p in sorted(HOME_DIR.glob("*.sh")):
        if p not in seen:
            sh_files.append(p)

    return py_files, sh_files


def make_tick_snippet(indent: str, in_while: bool = False) -> str:
    if in_while:
        return (
            f"{indent}import sys as _owg_sys, time as _owg_t\n"
            f"{indent}if '/home/aliza6746/Trading_bot_777' not in _owg_sys.path:\n"
            f"{indent}    _owg_sys.path.insert(0, '/home/aliza6746/Trading_bot_777')\n"
            f"{indent}while True:\n"
            f"{indent}    try:\n"
            f"{indent}        import omega_weekend_guard as _owg\n"
            f"{indent}        _owg.omega_watchdog_tick()\n"
            f"{indent}    except Exception as _owg_e:\n"
            f"{indent}        print(f'[OMEGA_WATCHDOG_ERR] {{_owg_e}}', flush=True)\n"
            f"{indent}    _owg_t.sleep(60)\n"
        )
    return (
        f"{indent}try:\n"
        f"{indent}    import sys as _owg_sys\n"
        f"{indent}    if '/home/aliza6746/Trading_bot_777' not in _owg_sys.path:\n"
        f"{indent}        _owg_sys.path.insert(0, '/home/aliza6746/Trading_bot_777')\n"
        f"{indent}    import omega_weekend_guard as _owg\n"
        f"{indent}    _owg.omega_watchdog_tick()\n"
        f"{indent}except Exception as _owg_e:\n"
        f"{indent}    print(f'[OMEGA_WATCHDOG_ERR] {{_owg_e}}', flush=True)\n"
    )


def patch_watchdog_py(path: Path, backed_up: dict) -> bool:
    try:
        src = path.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False
    if not any(m in src for m in WATCHDOG_MARKERS):
        return False

    print(f"  [FOUND] OMEGA Watchdog القديم موجود داخل: {path}")
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    parent_map = build_parent_map(tree)

    def has_unrelated(node) -> bool:
        seg = slice_source(lines, node)
        return any(m in seg for m in UNRELATED_MARKERS)

    match_nodes = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            if any(m in n.value for m in WATCHDOG_MARKERS):
                match_nodes.append(n)

    if not match_nodes:
        return False

    replacements = []
    for mnode in match_nodes:
        ancestors = []
        cur = mnode
        while cur in parent_map:
            cur = parent_map[cur]
            ancestors.append(cur)

        enclosing_fn = next(
            (a for a in ancestors if isinstance(a, (ast.FunctionDef, ast.AsyncFunctionDef))),
            None,
        )
        if enclosing_fn is not None and not has_unrelated(enclosing_fn):
            fn_l = enclosing_fn.name.lower()
            if any(k in fn_l for k in ("watchdog", "omega", "guard", "monitor", "watch")):
                has_while = any(isinstance(sub, ast.While) for sub in ast.walk(enclosing_fn))
                body_first = enclosing_fn.body[0]
                indent = get_indent(lines[body_first.lineno - 1])
                replacements.append((body_first.lineno, enclosing_fn.end_lineno, make_tick_snippet(indent, has_while)))
                continue

        chosen = None
        for anc in ancestors:
            if isinstance(anc, (ast.FunctionDef, ast.AsyncFunctionDef, ast.While)):
                break
            if isinstance(anc, (ast.Try, ast.If)) and not has_unrelated(anc):
                chosen = anc

        if chosen is None:
            for anc in ancestors:
                if isinstance(anc, (ast.FunctionDef, ast.AsyncFunctionDef, ast.While)):
                    break
                if isinstance(anc, ast.If):
                    chosen = anc
                    break

        if chosen is None:
            for anc in ancestors:
                if isinstance(anc, ast.stmt):
                    chosen = anc
                    break

        if chosen is None:
            continue

        start_ln = chosen.lineno
        end_ln = chosen.end_lineno
        p = parent_map.get(chosen)
        is_elif = isinstance(chosen, ast.If) and isinstance(p, ast.If) and p.orelse and p.orelse[0] is chosen

        if is_elif:
            body_first = chosen.body[0]
            indent = get_indent(lines[body_first.lineno - 1])
            start_ln = body_first.lineno
            end_ln = chosen.body[-1].end_lineno
        else:
            indent = get_indent(lines[start_ln - 1])
            block_list = None
            for attr in ("body", "orelse", "finalbody"):
                lst = getattr(p, attr, None)
                if isinstance(lst, list) and chosen in lst:
                    block_list = lst
                    break
            if block_list is not None:
                idx = block_list.index(chosen)
                j = idx - 1
                while j >= 0:
                    prev_stmt = block_list[j]
                    prev_src = slice_source(lines, prev_stmt)
                    if not has_unrelated(prev_stmt) and (
                        "main.py" in prev_src or "pgrep" in prev_src or "Popen" in prev_src
                    ):
                        start_ln = prev_stmt.lineno
                        j -= 1
                    else:
                        break

        replacements.append((start_ln, end_ln, make_tick_snippet(indent, False)))

    if not replacements:
        return False

    replacements.sort(key=lambda r: (r[0], -r[1]))
    merged = []
    for r in replacements:
        if merged and r[0] >= merged[-1][0] and r[1] <= merged[-1][1]:
            continue
        merged.append(r)

    backup_file(path, backed_up)
    new_lines = list(lines)
    for start_ln, end_ln, rep in sorted(merged, key=lambda r: r[0], reverse=True):
        new_lines[start_ln - 1 : end_ln] = [rep]

    new_text = "".join(new_lines)
    path.write_text(new_text, encoding="utf-8")
    print(f"  [PATCHED] {path} ({len(merged)} كتلة تم استبدالها)")
    return True


def patch_main_py(backed_up: dict) -> bool:
    main_path = BASE_DIR / "main.py"
    if not main_path.exists():
        return False
    src = main_path.read_text(encoding="utf-8", errors="ignore")
    if "should_main_exit_for_weekend" in src:
        print("  [OK] main.py يحتوي مسبقاً على حارس الإيقاف وقت العطلة.")
        return False

    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    insertions = []

    def build_guard(indent: str) -> str:
        return (
            f"{indent}try:\n"
            f"{indent}    import omega_weekend_guard as _owg\n"
            f"{indent}    if _owg.should_main_exit_for_weekend():\n"
            f"{indent}        print(_owg.weekend_status_banner(), flush=True)\n"
            f"{indent}        raise SystemExit(0)\n"
            f"{indent}except SystemExit:\n"
            f"{indent}    raise\n"
            f"{indent}except Exception as _owg_e:\n"
            f"{indent}    print(f'[OMEGA_WEEKEND_WARN] {{_owg_e}}', flush=True)\n"
        )

    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "run_engine":
            target_stmt = node.body[0]
            if (
                isinstance(target_stmt, ast.Expr)
                and isinstance(target_stmt.value, ast.Constant)
                and isinstance(target_stmt.value.value, str)
                and len(node.body) > 1
            ):
                target_stmt = node.body[1]
            indent = get_indent(lines[target_stmt.lineno - 1])
            insertions.append((target_stmt.lineno - 1, build_guard(indent)))
        elif isinstance(node, ast.If) and "__main__" in slice_source(lines, node):
            target_stmt = node.body[0]
            indent = get_indent(lines[target_stmt.lineno - 1])
            insertions.append((target_stmt.lineno - 1, build_guard(indent)))

    if not insertions:
        return False

    backup_file(main_path, backed_up)
    new_lines = list(lines)
    for idx, snippet in sorted(insertions, key=lambda x: x[0], reverse=True):
        new_lines.insert(idx, snippet)
    main_path.write_text("".join(new_lines), encoding="utf-8")
    print("  [PATCHED] main.py ✅")
    return True


def inspect_extras(sh_files):
    print("[4/6] فحص سكربتات .sh و cron...")
    for p in sh_files:
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
            hits = [
                f"L{i+1}: {ln.strip()}"
                for i, ln in enumerate(txt.splitlines())
                if any(k in ln for k in ("OMEGA Watchdog", "إعادة تشغيل محرك التداول", "watchdog", "while true"))
            ]
            if hits:
                print(f"  [SH] {p}:")
                for h in hits[:5]:
                    print(f"     {h}")
        except Exception:
            pass
    try:
        cr = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
        if cr.returncode == 0 and cr.stdout.strip():
            for ln in cr.stdout.splitlines():
                if ln.strip() and not ln.strip().startswith("#"):
                    print(f"  [CRON] {ln.strip()}")
        else:
            print("  [CRON] لا توجد مهام cron.")
    except Exception:
        print("  [CRON] غير متاح.")


def rollback(backed_up: dict):
    print("!!! حدث خطأ — جارٍ استرجاع النسخة الاحتياطية...")
    for orig, bkp in backed_up.items():
        if bkp.exists():
            shutil.copy2(bkp, orig)
            print(f"  [RESTORED] {orig}")


def main():
    print("=" * 64)
    print("APEX-DNA OMEGA Watchdog Final Fix (Paste-Safe + Deep Clean)")
    print("=" * 64)

    before_hash = sha256_file(PROTECTED_FILE)
    print(f"[1/6] بصمة apex_channels_reports.py قبل التعديل: {before_hash[:16]}...")

    print("[2/6] إيقاف كل عمليات البوت القديمة والمعلقة...")
    kill_all_bot_processes()

    backed_up = {}
    modified_py = []

    try:
        if GUARD_FILE.exists():
            backup_file(GUARD_FILE, backed_up)
        GUARD_FILE.write_text(OMEGA_GUARD_CODE.lstrip("\n"), encoding="utf-8")
        modified_py.append(GUARD_FILE)

        print("[3/6] البحث عن OMEGA Watchdog وتحديثه بكل ملفات البوت...")
        py_files, sh_files = discover_files()
        patched_count = 0
        for pyf in py_files:
            if patch_watchdog_py(pyf, backed_up):
                modified_py.append(pyf)
                patched_count += 1
        if patched_count == 0:
            print("  [INFO] لم يُعثر على نص OMEGA Watchdog قديم في أي ملف .py.")

        if patch_main_py(backed_up):
            modified_py.append(BASE_DIR / "main.py")

        inspect_extras(sh_files)

        print("[5/6] فحص سلامة الكود بـ py_compile...")
        for f in modified_py:
            py_compile.compile(str(f), doraise=True)
            print(f"  [OK] {f.name}")

        after_hash = sha256_file(PROTECTED_FILE)
        assert before_hash == after_hash, "تغير ملف apex_channels_reports.py!"
        print(f"[6/6] سلامة apex_channels_reports.py: متطابق 100% ✅ ({after_hash[:16]}...)")

        sys.path.insert(0, str(BASE_DIR))
        import omega_weekend_guard as owg
        closed, cid, reason, reopen_bg = owg.get_market_closure_info()
        print("-" * 64)
        print(f"حالة السوق الآن: {'مغلق (عطلة)' if closed else 'مفتوح'}")
        if closed:
            print(f"معرف العطلة: {cid} | السبب: {reason}")
            print(f"العودة التلقائية: {reopen_bg}")
        print(f"النسخة الاحتياطية: {BACKUP_DIR}")
        print("=" * 64)

    except Exception as e:
        print(f"[ERROR] {e}")
        rollback(backed_up)
        sys.exit(1)


if __name__ == "__main__":
    main()
