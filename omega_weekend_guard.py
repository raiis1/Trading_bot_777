#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import html, json, os, re, signal, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None
import requests
from requests.adapters import HTTPAdapter

BASE_DIR = Path("/home/aliza6746/Trading_bot_777")
DATA_DIR = BASE_DIR / "data"
LOG_DIR = BASE_DIR / "logs"
STATE_FILE = DATA_DIR / "omega_watchdog_state.json"
STATUS_FILE = DATA_DIR / "omega_watchdog_status.json"
MAIN_LOG = LOG_DIR / "main_watchdog.log"
RELAY_LOG = LOG_DIR / "relay.log"
WD_LOG = LOG_DIR / "watchdog.log"
ENV_FILE = BASE_DIR / ".env"

CRASH_WINDOW_SEC = 600
MAX_CRASHES = 3
COOLDOWN_SEC = 900
ALERT_MIN_GAP = 600
VERIFY_SEC = 4.0
_SESS = None
_ENV = None

def _env():
    global _ENV
    if _ENV is not None:
        return _ENV
    d = dict(os.environ)
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            ln = raw.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                d.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    _ENV = d
    return d

def _sess():
    global _SESS
    if _SESS is None:
        s = requests.Session()
        ad = HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=1)
        s.mount("https://", ad)
        s.mount("http://", ad)
        _SESS = s
    return _SESS

def _load_state():
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception as e:
        print(f"[OMEGA_STATE_READ_ERR] {e}", file=sys.stderr, flush=True)
    return {}

def _save_state(data):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(STATE_FILE))
    except Exception as e:
        print(f"[OMEGA_STATE_WRITE_ERR] {e}", file=sys.stderr, flush=True)

def _get(k, default=""):
    return _load_state().get(k, default)

def _set(k, v):
    st = _load_state()
    st[k] = v
    _save_state(st)

def _tg_creds():
    env = _env()
    tok = ""
    for k in ("TELEGRAM_BOT_TOKEN", "TG_BOT_TOKEN", "BOT_TOKEN", "RELAY_BOT_TOKEN", "TELEGRAM_TOKEN", "TG_TOKEN", "TOKEN"):
        if env.get(k):
            tok = env[k].strip()
            break
    if not tok:
        rx = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{20,}$")
        for k, v in env.items():
            if "TOKEN" in k.upper() and "REACT" not in k.upper() and rx.match(str(v).strip()):
                tok = str(v).strip()
                break
    owner = str(env.get("OWNER_ID") or env.get("ADMIN_ID") or "5773122107").strip()
    return tok, owner

def send_alert(msg):
    tok, owner = _tg_creds()
    if not tok or not owner:
        return False
    env = _env()
    use_tor = str(env.get("USE_TOR", "1")).strip() in ("1", "true", "True", "yes")
    tor = env.get("TOR_PROXY", "socks5h://127.0.0.1:9050").strip()
    url = f"https://api.telegram.org/bot{tok}/sendMessage"
    payload = {"chat_id": owner, "text": msg, "parse_mode": "HTML", "disable_web_page_preview": True}
    order = ([{"http": tor, "https": tor}, None] if use_tor else [None, {"http": tor, "https": tor}])
    for px in order:
        try:
            r = _sess().post(url, json=payload, timeout=15, proxies=px)
            if r.status_code == 200:
                return True
        except Exception:
            continue
    return False

def _ny_now():
    u = datetime.now(timezone.utc)
    if ZoneInfo is not None:
        try:
            return u.astimezone(ZoneInfo("America/New_York"))
        except Exception:
            pass
    y = u.year
    m1 = datetime(y, 3, 1, tzinfo=timezone.utc)
    ds = (m1 + timedelta(days=(6 - m1.weekday()) % 7 + 7)).replace(hour=7)
    n1 = datetime(y, 11, 1, tzinfo=timezone.utc)
    de = (n1 + timedelta(days=(6 - n1.weekday()) % 7)).replace(hour=6)
    return u.astimezone(timezone(timedelta(hours=-4 if ds <= u < de else -5)))

def get_market_closure_info():
    if str(_env().get("FORCE_RUN_WEEKEND", "0")).strip() in ("1", "true", "True") or str(_get("omega_weekend_bypass", "0")) == "1":
        return False, "", "", ""
    ny = _ny_now()
    wd, mins = ny.weekday(), ny.hour * 60 + ny.minute
    if (wd == 4 and mins >= 1025) or wd == 5 or (wd == 6 and mins < 1075):
        fri = ny.date() - timedelta(days=(wd - 4) % 7)
        sun = fri + timedelta(days=2)
        ro = ny.replace(year=sun.year, month=sun.month, day=sun.day, hour=17, minute=55, second=0, microsecond=0)
        bg = ro.astimezone(timezone(timedelta(hours=3)))
        return True, f"WEEKEND_{fri.isoformat()}", "العطلة الأسبوعية لسوق الذهب (السبت والأحد)", bg.strftime("%Y-%m-%d %I:%M %p بتوقيت بغداد")
    if (ny.month == 12 and ny.day == 25) or (ny.month == 1 and ny.day == 1):
        add_d = 2 if wd == 4 else 1
        ro = (ny + timedelta(days=add_d)).replace(hour=17, minute=55, second=0, microsecond=0)
        bg = ro.astimezone(timezone(timedelta(hours=3)))
        return True, f"HOLIDAY_{ny.date().isoformat()}", "عطلة رسمية للسوق العالمي", bg.strftime("%Y-%m-%d %I:%M %p بتوقيت بغداد")
    return False, "", "", ""

def should_main_exit_for_weekend():
    return get_market_closure_info()[0]

def weekend_status_banner():
    c, cid, r, ro = get_market_closure_info()
    return f"[OMEGA_WEEKEND] Closed ({cid}) until {ro}" if c else "[OMEGA_WEEKEND] Market Open"

def get_pids(script_name):
    pids, me, uid = [], os.getpid(), os.getuid()
    for e in Path("/proc").iterdir():
        if not e.name.isdigit() or int(e.name) == me:
            continue
        try:
            if e.stat().st_uid != uid:
                continue
            raw = (e / "cmdline").read_bytes()
            parts = [p.decode("utf-8", "ignore") for p in raw.split(b"\x00") if p]
            if len(parts) < 2 or "python" not in os.path.basename(parts[0]).lower():
                continue
            if any(os.path.basename(p) == script_name for p in parts[1:]):
                joined = " ".join(parts)
                cwd = os.readlink(str(e / "cwd")) if "Trading_bot_777" not in joined else "Trading_bot_777"
                if "Trading_bot_777" in joined or "Trading_bot_777" in cwd:
                    pids.append(int(e.name))
        except Exception:
            continue
    return pids

def stop_script(script_name):
    pids = get_pids(script_name)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except Exception:
            pass
    t0 = time.time()
    while time.time() - t0 < 4.5 and get_pids(script_name):
        time.sleep(0.3)
    for pid in get_pids(script_name):
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass
    return len(pids)

def _trim(p, limit=262144):
    try:
        if p.exists() and p.stat().st_size > limit:
            p.write_bytes(p.read_bytes()[-65536:])
    except Exception:
        pass

def _tail(p, n=6):
    try:
        lines = [x.strip() for x in p.read_text(encoding="utf-8", errors="ignore").splitlines() if x.strip()]
        return "\n".join(lines[-n:]) if lines else "لا توجد تفاصيل."
    except Exception:
        return "تعذر قراءة السجل."

def _launch(script_name, log_path):
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    _trim(log_path)
    py = str(BASE_DIR / ".venv" / "bin" / "python")
    if not Path(py).exists():
        py = sys.executable
    fh = open(log_path, "a", encoding="utf-8")
    fh.write(f"\n--- [OMEGA LAUNCH {script_name} {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] ---\n")
    fh.flush()
    proc = subprocess.Popen([py, "-u", str(BASE_DIR / script_name)], cwd=str(BASE_DIR), stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
    fh.close()
    time.sleep(VERIFY_SEC)
    return (proc.poll() is None and bool(get_pids(script_name))), _tail(log_path, 6)

def _write_status(mode, closed, reopen, main_up, relay_up):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = STATUS_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "mode": mode, "market_closed": closed, "reopen_baghdad": reopen,
            "main_running": main_up, "relay_running": relay_up,
            "updated_at": datetime.now(timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M:%S")
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(tmp), str(STATUS_FILE))
    except Exception:
        pass

def omega_watchdog_tick(force=False):
    _trim(WD_LOG)
    now = time.time()
    relay_up = bool(get_pids("tg_relay_bot.py"))
    if not relay_up:
        ok_r, _ = _launch("tg_relay_bot.py", RELAY_LOG)
        relay_up = ok_r
        if ok_r and (now - float(_get("omega_relay_alert_ts", 0) or 0)) >= ALERT_MIN_GAP:
            _set("omega_relay_alert_ts", int(now))
            send_alert("🐕 <b>OMEGA Watchdog:</b> تمت إعادة تشغيل بوت التحكم (tg_relay_bot.py) تلقائياً ✅")

    closed, cid, reason, reopen = get_market_closure_info()
    main_pids = get_pids("main.py")
    if closed:
        stopped = stop_script("main.py") if main_pids else 0
        if str(_get("omega_last_sleep_id", "")) != cid:
            _set("omega_last_sleep_id", cid)
            act = "تم إيقاف محرك التداول (main.py) تلقائياً" if stopped else "محرك التداول (main.py) متوقف تلقائياً"
            send_alert(
                f"🌙 <b>OMEGA Watchdog — وضع العطلة التلقائي</b>\n"
                f"• السبب: {reason}\n"
                f"• الإجراء: {act} لتوفير الرام، وتم كتم الحارس بالكامل بدون أي رسائل متكررة.\n"
                f"• العودة التلقائية: {reopen} ⏰"
            )
        _write_status("WEEKEND_SLEEP", True, reopen, False, relay_up)
        return

    last_sleep = str(_get("omega_last_sleep_id", ""))
    waking = bool(last_sleep and str(_get("omega_last_wake_id", "")) != last_sleep)
    if main_pids:
        if waking:
            _set("omega_last_wake_id", last_sleep)
        _write_status("ACTIVE", False, "", True, relay_up)
        return

    cooldown_until = float(_get("omega_cooldown_until", 0) or 0)
    if now < cooldown_until:
        _write_status("COOLDOWN", False, "", False, relay_up)
        return

    crashes = [t for t in (_get("omega_crashes", []) or []) if isinstance(t, (int, float)) and (now - t) <= CRASH_WINDOW_SEC]
    if len(crashes) >= MAX_CRASHES:
        _set("omega_cooldown_until", int(now + COOLDOWN_SEC))
        _set("omega_crashes", [])
        send_alert(
            "🚨 <b>OMEGA Watchdog — إيقاف مؤقت لمنع التكرار:</b>\n"
            "تعطل main.py ثلاث مرات خلال 10 دقائق. تهدئة 15 دقيقة.\n\n"
            f"<pre>{html.escape(_tail(MAIN_LOG, 6))}</pre>"
        )
        _write_status("COOLDOWN", False, "", False, relay_up)
        return

    ok_m, err_m = _launch("main.py", MAIN_LOG)
    if ok_m:
        if waking:
            _set("omega_last_wake_id", last_sleep)
            _set("omega_crashes", [])
            send_alert("🔔 <b>OMEGA Watchdog — افتتاح السوق:</b>\nتم تشغيل محرك التداول (main.py) تلقائياً بنجاح ✅")
        else:
            crashes.append(now)
            _set("omega_crashes", crashes)
            if (now - float(_get("omega_restart_alert_ts", 0) or 0)) >= ALERT_MIN_GAP:
                _set("omega_restart_alert_ts", int(now))
                send_alert("🐕 <b>OMEGA Watchdog:</b> تمت إعادة تشغيل محرك التداول (main.py) تلقائياً بنجاح ✅")
        _write_status("ACTIVE", False, "", True, relay_up)
    else:
        crashes.append(now)
        _set("omega_crashes", crashes)
        if len(crashes) >= MAX_CRASHES:
            _set("omega_cooldown_until", int(now + COOLDOWN_SEC))
            _set("omega_crashes", [])
            send_alert(
                "⚠️ <b>OMEGA Watchdog — فشل تشغيل main.py:</b>\n"
                "تهدئة 15 دقيقة لمنع الإزعاج.\n\n"
                f"<pre>{html.escape(err_m)}</pre>"
            )
        _write_status("ERROR", False, "", False, relay_up)
# === OMEGA_WEEKEND_QUIET_FILTER_V1 ===
_OWG_LAST_USER_INPUT_TS = 0.0

def _owg_extract_tg_fields(url, kwargs):
    from urllib.parse import parse_qs, urlparse
    chat_id = ""
    text = ""
    msg_id = None
    sources = []
    for key in ("json", "data", "params"):
        val = kwargs.get(key)
        if isinstance(val, dict):
            sources.append(val)
        elif isinstance(val, (str, bytes)):
            try:
                s = val.decode("utf-8", "ignore") if isinstance(val, bytes) else val
                if s.lstrip().startswith("{"):
                    obj = json.loads(s)
                    if isinstance(obj, dict):
                        sources.append(obj)
                else:
                    qs = parse_qs(s, keep_blank_values=True)
                    sources.append({k: v[0] for k, v in qs.items() if v})
            except Exception:
                pass
    try:
        qs = parse_qs(urlparse(str(url)).query, keep_blank_values=True)
        if qs:
            sources.append({k: v[0] for k, v in qs.items() if v})
    except Exception:
        pass
    for src in sources:
        if not chat_id and src.get("chat_id") is not None:
            chat_id = str(src.get("chat_id")).strip()
        if not text and src.get("text") is not None:
            text = str(src.get("text"))
        if msg_id is None and src.get("message_id") is not None:
            msg_id = src.get("message_id")
    return chat_id, text, msg_id

def _owg_fake_tg_ok(url):
    r = requests.Response()
    r.status_code = 200
    r._content = b'{"ok":true,"result":{"message_id":0}}'
    r.headers["Content-Type"] = "application/json"
    r.encoding = "utf-8"
    r.url = str(url)
    return r

def _owg_should_silence_owner_msg(text):
    if not text:
        return False
    now = time.time()
    closed = should_main_exit_for_weekend()
    manual_reply = (now - _OWG_LAST_USER_INPUT_TS) <= 15.0

    # 1) System monitor alert for main.py stopped -> always silence during weekend
    if ("تنبيه مراقب النظام" in text) or ("محرك الصفقات" in text and "متوقف" in text):
        return closed

    # 2) Private RAM guard alert -> silence on weekend; on weekdays throttle when bot RSS < 220 MB
    if "تنبيه حارس الرام" in text:
        if closed:
            return True
        m = re.search(r"استهلاك البوت\s*(\d+)", text)
        if m and int(m.group(1)) < 220:
            last_ram_ts = float(_get("omega_last_ram_alert_ts", 0) or 0)
            if (now - last_ram_ts) < 21600:
                return True
            _set("omega_last_ram_alert_ts", int(now))
        return False

    # 3) Automatic live summary / periodic reports -> silence during weekend unless owner clicked a button
    summary_keys = ("الملخص الحي للبوت", "ملخص البوت", "التقرير اليومي", "تقرير الأداء")
    if closed and (not manual_reply) and any(k in text for k in summary_keys):
        return True

    return False

def install_quiet_filter():
    if getattr(requests.Session.request, "_owg_quiet_wrapped", False):
        return
    orig_req = requests.Session.request
    _, owner_id = _tg_creds()
    owner_bytes = str(owner_id).encode("utf-8", "ignore")

    def _owg_wrapped_request(self, method, url, *args, **kwargs):
        global _OWG_LAST_USER_INPUT_TS
        u = str(url or "")
        if "api.telegram.org/bot" in u:
            if "/pinChatMessage" in u:
                _, _, mid = _owg_extract_tg_fields(u, kwargs)
                if str(mid).strip() in ("0", "", "None"):
                    return _owg_fake_tg_ok(u)
            elif "/sendMessage" in u:
                cid, txt, _ = _owg_extract_tg_fields(u, kwargs)
                if cid == str(owner_id) and _owg_should_silence_owner_msg(txt):
                    return _owg_fake_tg_ok(u)

        resp = orig_req(self, method, url, *args, **kwargs)

        if "api.telegram.org/bot" in u and "/getUpdates" in u and resp.status_code == 200:
            raw = resp.content or b""
            if owner_bytes and owner_bytes in raw and (b'"message"' in raw or b'"callback_query"' in raw):
                _OWG_LAST_USER_INPUT_TS = time.time()
        return resp

    _owg_wrapped_request._owg_quiet_wrapped = True
    requests.Session.request = _owg_wrapped_request

if __name__ == "__main__":
    if "--tick" in sys.argv:
        omega_watchdog_tick(force=True)
