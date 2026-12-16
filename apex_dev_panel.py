#!/usr/bin/env python3
"""
APEX-DNA v6.0 — Live Native Menu Organizer & Developer HUD (Zero Missing Commands)
- Lets tg_relay_bot.py + apex_pro_core.py build 100% of their REAL native /start & submenu buttons.
- Intercepts ONLY outgoing private messages to OWNER_ID (NEVER touches channels or apex_channels_reports.py).
- Strips ONLY VIP-subscriber / external-admin buttons (preserves Private/VIP Channel & ALL old controls).
- Reorganizes ALL original buttons into a big, sleek, 5-section Arabic inline dashboard with a live HUD header
  + adds Expert 17 & Spread Guard, Lot Calculator, and 1-tap RAM Cleaner.
"""
import html
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter

BASE = Path("/home/aliza6746/Trading_bot_777")
ENV_FILE = BASE / ".env"
CAPTURED_HOME_FILE = BASE / "data" / "captured_home_buttons.json"
DB_V15 = BASE / "data" / "apex_v15.db"
DB_PRO = BASE / "data" / "apex_pro_stats.db"
DB_ACL = BASE / "data" / "relay_acl.db"
ACTIVE_TRADE_FILE = BASE / "data" / "active_live_trades.json"
BAGHDAD_TZ = timezone(timedelta(hours=3))

_TLS = threading.local()
_LOCK = threading.Lock()
_SEEN_UPDATES: OrderedDict[int, float] = OrderedDict()
_PENDING_INPUT: Dict[int, Dict[str, Any]] = {}
_STATE: Dict[str, Any] = {
    "installed": False,
    "ns": {},
    "token": "",
    "owner_id": 5773122107,
    "tg_sess": None,
    "direct_sess": None,
    "commands_cleaned": False,
    "last_owner_input": {"kind": "none", "ts": 0.0},
    "captured_home_btns": [],
    "start_ts": time.time(),
}

# Callbacks that signal returning to the Home Menu
_HOME_TRIGGER_CBS = {
    "home", "main", "main_menu", "menu", "menu_home", "start",
    "back_main", "back_home", "apexui:home", "apexui:main", "apexui:menu", "ch:home",
}

# Buttons that belong ONLY to VIP subscriber / external admin management (to be removed)
_HIDE_SUB_CBS = (
    "view_vip", "vip_sub", "add_vip", "del_vip", "rem_vip", "renew_vip", "vip_list",
    "vip_user", "sub_list", "subscribers", "view_admin", "add_admin", "del_admin",
    "bot_admin", "admins", "manage_admin", "users_list", "bot_users", "user_mgr",
)
_HIDE_SUB_TXT = (
    "مشترك", "المشتركين", "اشتراكات", "اشتراك vip", "إضافة vip", "اضافة vip",
    "تجديد vip", "المشرفين", "إضافة مشرف", "اضافة مشرف", "المستخدمين",
    "إدارة الأعضاء", "ادارة الاعضاء", "قائمة الأعضاء",
)

# Explicit keywords that ALWAYS protect channel / trade / system buttons from filtering
_PROTECT_TXT = (
    "قناة", "قنوات", "القناة", "الخاصة", "العامة", "النشر", "معرف", "معرفي",
    "إعلان", "اعلان", "تثبيت", "تقرير", "صفقة", "صفقات", "تعزيز", "تأمين", "تامين",
    "حجز", "إغلاق", "اغلاق", "إنهاء", "انهاء", "الخبير", "خبراء", "المجلس",
)
_PROTECT_CB = (
    "ch_", "chan", "channel", "pub", "priv_ch", "vip_ch", "vip_channel",
    "post", "broadcast", "handle", "footer", "owner_handle", "trade", "live",
)

_SECTION_TITLES = [
    ("live", "━━━ 🔥 الصفقة المباشرة والتحكم ━━━"),
    ("channels", "━━━ 📢 القنوات والنشر (العامة والخاصة) ━━━"),
    ("ai_engine", "━━━ 🤖 الذكاء والخبراء (17 + DNA) ━━━"),
    ("reports_tools", "━━━ 📊 التقارير والتحليل والأدوات ━━━"),
    ("system", "━━━ 🩺 السيرفر والرام والصيانة ━━━"),
]


def _read_env() -> Dict[str, str]:
    out: Dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _upsert_env(updates: Dict[str, str]) -> None:
    with _LOCK:
        lines = ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines() if ENV_FILE.exists() else []
        out, seen = [], set()
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k = s.split("=", 1)[0].strip()
                if k in updates:
                    if k not in seen:
                        out.append(f"{k}={updates[k]}")
                        seen.add(k)
                    continue
            out.append(line)
        for k, v in updates.items():
            if k not in seen:
                out.append(f"{k}={v}")
        ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
        for k, v in updates.items():
            os.environ[k] = str(v)


def _discover_token(ns: Optional[Dict[str, Any]] = None) -> str:
    tok_re = re.compile(r"^\d{7,}:[A-Za-z0-9_-]{20,}$")
    env = _read_env()
    for src in (ns or {}, env, dict(os.environ)):
        for k in ("TG_BOT_TOKEN", "BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_TOKEN", "RELAY_BOT_TOKEN", "TOKEN"):
            v = str(src.get(k, "") or "").strip()
            if tok_re.match(v):
                return v
        for k, v in src.items():
            if "TOKEN" in str(k).upper() and isinstance(v, str) and tok_re.match(v.strip()):
                return v.strip()
    return ""


def _now_b() -> datetime:
    return datetime.now(BAGHDAD_TZ)


def _time_12h() -> str:
    return _now_b().strftime("%I:%M %p")


def _esc(v: Any) -> str:
    return html.escape(str(v if v is not None else ""))


def _make_sess(use_tor: bool) -> requests.Session:
    s = requests.Session()
    ad = HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=0)
    s.mount("https://", ad)
    s.mount("http://", ad)
    if use_tor:
        env = _read_env()
        proxy = env.get("TOR_PROXY", os.getenv("TOR_PROXY", "socks5h://127.0.0.1:9050")).strip()
        s.proxies.update({"http": proxy, "https": proxy})
    return s


def _get_sessions() -> Tuple[requests.Session, requests.Session]:
    if _STATE["direct_sess"] is None:
        _STATE["direct_sess"] = _make_sess(use_tor=False)
    env = _read_env()
    use_tor = str(env.get("USE_TOR", os.getenv("USE_TOR", "1"))).strip().lower() in ("1", "true", "yes", "on")
    if use_tor:
        if _STATE["tg_sess"] is None:
            _STATE["tg_sess"] = _make_sess(use_tor=True)
        return _STATE["tg_sess"], _STATE["direct_sess"]
    return _STATE["direct_sess"], _STATE["direct_sess"]


def _tg_call(method: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 12.0) -> Dict[str, Any]:
    token = _STATE.get("token", "").strip() or _discover_token(_STATE.get("ns"))
    if not token:
        return {"ok": False, "error": "no_token"}
    _STATE["token"] = token
    url = f"https://api.telegram.org/bot{token}/{method}"
    primary, backup = _get_sessions()
    _TLS.bypass = True
    try:
        for idx, sess in enumerate((primary, backup)):
            if idx == 1 and backup is primary:
                break
            try:
                r = sess.post(url, json=payload or {}, timeout=timeout)
                return r.json()
            except Exception:
                continue
        return {"ok": False}
    finally:
        _TLS.bypass = False


def _send_or_edit(chat_id: int, text: str, buttons: List[List[Dict[str, Any]]], msg_id: Optional[int] = None) -> Optional[int]:
    markup = {"inline_keyboard": buttons}
    if msg_id:
        res = _tg_call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": msg_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": markup,
            },
        )
        if res.get("ok") or "message is not modified" in str(res.get("description", "")).lower():
            return msg_id
    res2 = _tg_call(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": markup,
        },
    )
    if res2.get("ok") and isinstance(res2.get("result"), dict):
        return res2["result"].get("message_id")
    return None


def _answer_cb(cb_id: str, text: str = "", alert: bool = False) -> None:
    if cb_id:
        _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:180], "show_alert": alert}, timeout=5.0)


def _db(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    try:
        c = sqlite3.connect(str(path), timeout=2.5)
        c.row_factory = sqlite3.Row
        return c
    except Exception:
        return None


def _cols(c: sqlite3.Connection, table: str) -> List[str]:
    try:
        return [r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception:
        return []


def _find_table_db(table: str) -> Optional[Path]:
    for p in (DB_PRO, DB_ACL, DB_V15):
        c = _db(p)
        if not c:
            continue
        try:
            if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                return p
        except Exception:
            pass
        finally:
            c.close()
    return None


def _get_set(key: str, default: str = "") -> str:
    c = _db(DB_PRO)
    if not c:
        return default
    try:
        cols = _cols(c, "pro_settings")
        if len(cols) >= 2:
            row = c.execute(f"SELECT {cols[1]} FROM pro_settings WHERE {cols[0]}=?", (key,)).fetchone()
            if row and row[0] is not None:
                return str(row[0])
    except Exception:
        pass
    finally:
        c.close()
    return default


def _is_owner(uid: int) -> bool:
    return bool(uid) and int(uid) == int(_STATE.get("owner_id", 5773122107))


# ==============================================================================
# LIVE HUD DATA (FAST & LOW-RAM)
# ==============================================================================

def _live_gold() -> Dict[str, Any]:
    try:
        offset = float(_get_set("offset_XAUUSD", "0") or 0.0)
    except Exception:
        offset = 0.0
    bid = ask = mid = spread = None
    try:
        import priv_rep_only as _pro
        if hasattr(_pro, "_direct_spot_bid_ask"):
            res = _pro._direct_spot_bid_ask()
            if isinstance(res, tuple) and len(res) >= 2 and res[0] and res[1]:
                bid, ask = float(res[0]), float(res[1])
                mid = (bid + ask) / 2.0 + offset
                spread = round(ask - bid, 2)
    except Exception:
        pass
    if mid is None:
        try:
            _, direct = _get_sessions()
            _TLS.bypass = True
            try:
                r = direct.get("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD", timeout=1.6)
                if r.status_code == 200:
                    best = None
                    for item in r.json():
                        for p in item.get("spreadProfilePrices", []):
                            b, a = float(p.get("bid", 0) or 0), float(p.get("ask", 0) or 0)
                            if b > 1000 and a >= b and (best is None or (a - b) < best[2]):
                                best = (b, a, a - b)
                    if best:
                        bid, ask, spread = best[0], best[1], round(best[2], 2)
                        mid = (bid + ask) / 2.0 + offset
            finally:
                _TLS.bypass = False
        except Exception:
            pass
    now_u = datetime.now(timezone.utc)
    wd, hr = now_u.weekday(), now_u.hour
    return {
        "mid": round(mid, 2) if mid else None,
        "spread": spread,
        "offset": round(offset, 2),
        "open": not (wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22)),
    }


def _active_trades() -> List[Dict[str, Any]]:
    if not ACTIVE_TRADE_FILE.exists():
        return []
    try:
        data = json.loads(ACTIVE_TRADE_FILE.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            if "trades" in data and isinstance(data["trades"], list):
                return [x for x in data["trades"] if isinstance(x, dict)]
            if any(k in data for k in ("side", "entry", "entry_price", "sl")):
                return [data]
            return [v for v in data.values() if isinstance(v, dict)]
    except Exception:
        pass
    return []


def _bots_ram() -> Dict[str, Any]:
    out = {"total_mb": 0.0, "dup": False}
    try:
        ps = subprocess.run(["ps", "-eo", "pid,rss,args"], capture_output=True, text=True, timeout=2).stdout.splitlines()
        cnt = {"main": 0, "relay": 0}
        for line in ps:
            if "python" not in line or "grep" in line:
                continue
            parts = line.strip().split(None, 2)
            if len(parts) < 3:
                continue
            mb, cmd = int(parts[1]) / 1024.0, parts[2]
            if "/Trading_bot_777/main.py" in cmd:
                cnt["main"] += 1
                out["total_mb"] += mb
            elif "/Trading_bot_777/tg_relay_bot.py" in cmd:
                cnt["relay"] += 1
                out["total_mb"] += mb
            elif "/reactions_bot.py" in cmd:
                out["total_mb"] += mb
        out["total_mb"] = round(out["total_mb"], 1)
        out["dup"] = any(v > 1 for v in cnt.values())
    except Exception:
        pass
    return out


def _channels_summary() -> Tuple[str, str]:
    dbp = _find_table_db("channels_cfg")
    if not dbp:
        return "—", "—"
    c = _db(dbp)
    if not c:
        return "—", "—"
    pub_on = pub_tot = vip_on = vip_tot = 0
    try:
        cols = _cols(c, "channels_cfg")
        role_c = next((x for x in ("role", "kind", "type", "channel_type", "tier") if x in cols), None)
        en_c = next((x for x in ("enabled", "active", "is_enabled", "publish", "paused") if x in cols), None)
        for r in c.execute("SELECT * FROM channels_cfg").fetchall():
            d = dict(r)
            rr = str(d.get(role_c) or "public").lower() if role_c else "public"
            en = (not bool(int(d.get(en_c) or 0))) if en_c == "paused" else (bool(int(d.get(en_c) or 0)) if en_c else True)
            if any(k in rr for k in ("vip", "priv", "خاص")):
                vip_tot += 1
                if en:
                    vip_on += 1
            else:
                pub_tot += 1
                if en:
                    pub_on += 1
    except Exception:
        pass
    finally:
        c.close()
    ps = ("🟢 شغالة" if pub_on else "⏸ متوقفة") if pub_tot else "—"
    vs = ("🟢 شغالة" if vip_on else "⏸ متوقفة") if vip_tot else "—"
    return ps, vs


def _today_stats() -> Dict[str, Any]:
    st = {"total": 0, "wins": 0, "losses": 0, "pips": 0.0, "wr": 0.0}
    now_b = _now_b()
    cut_ts = now_b.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    today_s = now_b.strftime("%Y-%m-%d")
    for dbp, tbl in ((DB_V15, "trade_history"), (DB_PRO, "trades")):
        c = _db(dbp)
        if not c:
            continue
        try:
            cols = _cols(c, tbl)
            if not cols:
                c.close()
                continue
            ts_c = next((x for x in ("closed_at", "close_ts", "ts", "created_at", "timestamp", "time") if x in cols), None)
            res_c = next((x for x in ("outcome", "result", "status", "exit_reason") if x in cols), None)
            pnl_c = next((x for x in ("pnl_pips", "pips", "net_pips", "profit_pips", "pnl_usd", "pnl") if x in cols), None)
            rows = c.execute(f"SELECT * FROM {tbl} ORDER BY rowid DESC LIMIT 200").fetchall()
            c.close()
            if not rows:
                continue
            for r in rows:
                d = dict(r)
                if ts_c and d.get(ts_c) is not None:
                    v = d[ts_c]
                    if isinstance(v, (int, float)):
                        if (float(v) / 1000.0 if float(v) > 1e12 else float(v)) < cut_ts:
                            continue
                    elif not str(v).strip().startswith(today_s):
                        continue
                st["total"] += 1
                pnl = float(d.get(pnl_c) or 0) if pnl_c else 0.0
                st["pips"] += pnl
                rv = str(d.get(res_c, "")).upper() if res_c else ""
                if any(k in rv for k in ("WIN", "TP", "PROFIT", "BOOK")) or pnl > 0.5:
                    st["wins"] += 1
                elif any(k in rv for k in ("SL", "LOSS", "CUT")) or pnl < -0.5:
                    st["losses"] += 1
            break
        except Exception:
            try:
                c.close()
            except Exception:
                pass
    if st["total"] > 0:
        st["wr"] = round(st["wins"] / st["total"] * 100.0, 1)
    st["pips"] = round(st["pips"], 1)
    return st


def _ai17_stats(limit: int = 5) -> Dict[str, Any]:
    out = {"today": 0, "boost": 0, "veto": 0, "spread": 0, "recent": []}
    c = _db(DB_V15)
    if not c:
        return out
    try:
        pfx = _now_b().strftime("%Y-%m-%d")
        for app, cnt in c.execute("SELECT applied, COUNT(*) FROM ai_judge_log WHERE ts_baghdad LIKE ? GROUP BY applied", (pfx + "%",)).fetchall():
            out["today"] += int(cnt)
            al = str(app).upper()
            if "BOOST" in al:
                out["boost"] += int(cnt)
            elif "SPREAD" in al:
                out["spread"] += int(cnt)
            elif "VETO" in al:
                out["veto"] += int(cnt)
        out["recent"] = [dict(r) for r in c.execute(
            "SELECT ts_baghdad, provider, side, orig_score, final_score, applied, latency_ms, reason FROM ai_judge_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()]
    except Exception:
        pass
    finally:
        c.close()
    return out


# ==============================================================================
# SMART BUTTON FILTERING, CATEGORIZATION & EXECUTIVE LAYOUT ENGINE
# ==============================================================================

def _should_hide_btn(btn: Dict[str, Any]) -> bool:
    bt = str(btn.get("text") or "")
    bc = str(btn.get("callback_data") or "")
    btl, bcl = bt.lower(), bc.lower()
    if any(k in btl for k in _PROTECT_TXT) or any(k in bcl for k in _PROTECT_CB):
        return False
    if any(k in bcl for k in _HIDE_SUB_CBS) or any(k in btl for k in _HIDE_SUB_TXT):
        return True
    return False


def _classify_home_btn(btn: Dict[str, Any]) -> str:
    bt = str(btn.get("text") or "")
    bc = str(btn.get("callback_data") or "")
    blob = f"{bt} {bc}".lower()

    if any(k in blob for k in (
        "صفقة", "صفقات", "مباشر", "نشط", "تعزيز", "تأمين", "تامين", "حجز", "إغلاق", "اغلاق",
        "إنهاء", "انهاء", "أوقف", "اوقف", "تجريبي", "وهمي", "اختبار صفقة",
        "live", "trade", "close", "secure", "reentry", "book", "mock", "test_sig", "pos", "pause", "resume"
    )):
        return "live"

    if any(k in blob for k in (
        "قناة", "قنوات", "القناة", "النشر", "نشر", "معرف", "معرفي", "إعلان", "اعلان", "تثبيت", "ترتيب",
        "الخاصة", "العامة", "chan", "ch_", "pub", "priv", "broadcast", "handle", "footer", "pin", "discov"
    )):
        return "channels"

    if any(k in blob for k in (
        "خبير", "خبراء", "المجلس", "ذكاء", "سبريد", "إيقاع", "ايقاع", "إجماع", "اجماع", "جين", "تعلم", "تطور",
        "المحرك", "dna", "council", "agent", "pace", "consens", "brain", "evolve", "learn", "ai17", "spread"
    )):
        return "ai_engine"

    if any(k in blob for k in (
        "سيرفر", "رام", "صحة", "نسخ", "احتياط", "تنظيف", "سجل", "لوج", "ريستارت", "حالة البوت", "المراقب",
        "health", "ram", "backup", "log", "sys", "db", "watchdog", "clean", "status"
    )):
        return "system"

    return "reports_tools"


def _pack_rows_cleanly(btns: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Packs buttons neatly: 2 per row for crisp buttons (<=22 chars), full-width for long labels."""
    rows: List[List[Dict[str, Any]]] = []
    buf: List[Dict[str, Any]] = []
    for b in btns:
        txt = str(b.get("text") or "").strip()
        if len(txt) > 22:
            if buf:
                rows.append(buf)
                buf = []
            rows.append([b])
        else:
            buf.append(b)
            if len(buf) == 2:
                rows.append(buf)
                buf = []
    if buf:
        rows.append(buf)
    return rows


def _build_hud_header() -> str:
    g = _live_gold()
    tr = _active_trades()
    st = _today_stats()
    ai = _ai17_stats(2)
    ram = _bots_ram()
    env = _read_env()
    pub_s, vip_s = _channels_summary()

    mkt = "🟢 مفتوح" if g["open"] else "🔴 مغلق"
    p_s = f"<b>${g['mid']:.2f}</b>" if g["mid"] else "—"
    sp_s = f"<code>{g['spread']:.2f}$</code>" if g["spread"] is not None else "—"
    max_sp = env.get("MAX_SPREAD_USD", "0.70")

    if tr:
        t = tr[0]
        side = str(t.get("side") or t.get("direction") or "?").upper()
        ent = float(t.get("entry") or t.get("entry_price") or 0)
        sl = float(t.get("sl") or 0)
        pnl = ""
        if g["mid"] and ent > 0:
            d = (g["mid"] - ent) if side == "BUY" else (ent - g["mid"])
            pnl = f" | <b>{d*10:+.0f} نقطة</b>"
        tr_line = f"🔥 <b>{side}</b> @ <code>{ent:.2f}</code> (ستوب <code>{sl:.2f}</code>){pnl}"
    else:
        tr_line = "💤 لا توجد صفقة مفتوحة — رصد مستمر"

    ai_on = env.get("AI_JUDGE_ENABLED", "1") == "1"
    ai_sh = env.get("AI_SHADOW_MODE", "0") == "1"
    ai_s = "🟢 فعّال" if (ai_on and not ai_sh) else ("👁 صامت" if ai_on else "🔴 متوقف")

    return (
        f"⚜️ <b>نخبة الأسواق EX — غرفة قيادة المطور</b>\n"
        f"🕒 بغداد <code>{_time_12h()}</code>  |  السوق: {mkt}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>الذهب:</b> {p_s}  |  <b>السبريد:</b> {sp_s} (حد <code>{max_sp}$</code>)\n"
        f"📌 <b>الصفقة:</b> {tr_line}\n"
        f"📊 <b>اليوم:</b> <code>{st['total']}</code> صفقة  |  نجاح <b>{st['wr']}%</b>  |  <code>{st['pips']:+.1f}</code> نقطة\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📢 العامة: {pub_s}  |  🔐 الخاصة: {vip_s}\n"
        f"🤖 خبير 17: {ai_s} (<code>+{ai['boost']}</code> / <code>🛡{ai['veto']}</code>)  |  🩺 الرام: <code>{ram['total_mb']} MB</code>"
    )


def _organize_full_home_keyboard(raw_kb: List[List[Dict[str, Any]]]) -> List[List[Dict[str, Any]]]:
    flat: List[Dict[str, Any]] = []
    seen_cb = set()
    refresh_btn: Optional[Dict[str, Any]] = None

    for row in raw_kb:
        if not isinstance(row, list):
            continue
        for btn in row:
            if not isinstance(btn, dict):
                continue
            bc = str(btn.get("callback_data") or "").strip()
            bt = str(btn.get("text") or "").strip()
            if not bt:
                continue
            if bc.startswith("dp:sec:") or _should_hide_btn(btn):
                continue
            if bc.lower() in _HOME_TRIGGER_CBS or ("تحديث" in bt and len(bt) <= 18 and not bc.startswith("dp:")):
                if refresh_btn is None:
                    refresh_btn = dict(btn)
                continue
            key = bc or bt
            if key in seen_cb:
                continue
            seen_cb.add(key)
            flat.append(dict(btn))

    # Persist the exact real native buttons for instant refresh / back-to-home
    native_only = [b for b in flat if not str(b.get("callback_data") or "").startswith("dp:")]
    if len(native_only) >= 4:
        _STATE["captured_home_btns"] = native_only
        try:
            CAPTURED_HOME_FILE.parent.mkdir(parents=True, exist_ok=True)
            CAPTURED_HOME_FILE.write_text(json.dumps(native_only, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    buckets: Dict[str, List[Dict[str, Any]]] = {k: [] for k, _ in _SECTION_TITLES}
    for btn in flat:
        buckets[_classify_home_btn(btn)].append(btn)

    # Inject our 3 new high-value developer tools in their natural sections (deduped)
    existing_cbs = {str(b.get("callback_data") or "") for b in flat}
    if "dp:ai17" not in existing_cbs:
        buckets["ai_engine"].insert(0, {"text": "🤖 الخبير 17 والسبريد", "callback_data": "dp:ai17"})
    if "dp:lot_calc" not in existing_cbs:
        buckets["reports_tools"].append({"text": "🧮 حاسبة اللوت والمخاطر", "callback_data": "dp:lot_calc"})
    if "dp:ram_clean" not in existing_cbs:
        buckets["system"].append({"text": "🧹 تنظيف الرام الآن", "callback_data": "dp:ram_clean"})

    out_kb: List[List[Dict[str, Any]]] = []
    for sec_key, sec_banner in _SECTION_TITLES:
        items = buckets.get(sec_key) or []
        if not items:
            continue
        out_kb.append([{"text": sec_banner, "callback_data": f"dp:sec:{sec_key}"}])
        out_kb.extend(_pack_rows_cleanly(items))

    # Bottom refresh row
    if refresh_btn and refresh_btn.get("callback_data"):
        out_kb.append([{"text": "🔄 تحديث اللوحة بالكامل", "callback_data": refresh_btn["callback_data"]}])
    else:
        out_kb.append([{"text": "🔄 تحديث اللوحة بالكامل", "callback_data": "dp:home"}])

    return out_kb


def _polish_submenu_keyboard(raw_kb: List[List[Dict[str, Any]]]) -> List[List[Dict[str, Any]]]:
    """Preserves 100% of original submenu buttons, strips ONLY VIP-subs/admins, and packs rows cleanly."""
    body_btns: List[Dict[str, Any]] = []
    nav_btns: List[Dict[str, Any]] = []
    for row in raw_kb:
        if not isinstance(row, list):
            continue
        for btn in row:
            if not isinstance(btn, dict):
                continue
            if _should_hide_btn(btn):
                continue
            bt = str(btn.get("text") or "")
            bc = str(btn.get("callback_data") or "").lower()
            if bc in _HOME_TRIGGER_CBS or any(w in bt for w in ("رجوع", "العودة", "الرئيسية", "القائمة الرئيسية")):
                nav_btns.append(dict(btn))
            else:
                body_btns.append(dict(btn))

    out = _pack_rows_cleanly(body_btns)
    if nav_btns:
        out.extend(_pack_rows_cleanly(nav_btns))
    return out


def _looks_like_home_keyboard(raw_kb: List[List[Dict[str, Any]]]) -> bool:
    flat = [b for row in raw_kb if isinstance(row, list) for b in row if isinstance(b, dict)]
    if len(flat) < 6:
        return False
    cats = {_classify_home_btn(b) for b in flat if not _should_hide_btn(b)}
    return len(cats) >= 3


def _beautify_outgoing_for_owner(kwargs: Dict[str, Any]) -> None:
    """Runs ONLY on private sendMessage/editMessageText to OWNER_ID. NEVER touches channels."""
    owner_s = str(_STATE.get("owner_id", 5773122107))
    for key in ("json", "data"):
        body = kwargs.get(key)
        if not isinstance(body, dict):
            continue
        if str(body.get("chat_id", "")).strip() != owner_s:
            return
        rm = body.get("reply_markup")
        if not rm:
            return
        was_str = isinstance(rm, str)
        try:
            rm_obj = json.loads(rm) if was_str else rm
        except Exception:
            return
        if not isinstance(rm_obj, dict) or not isinstance(rm_obj.get("inline_keyboard"), list):
            return

        raw_kb = rm_obj["inline_keyboard"]
        # Already formatted by us? Skip.
        if any(
            isinstance(b, dict) and str(b.get("callback_data") or "").startswith("dp:sec:")
            for r in raw_kb if isinstance(r, list) for b in r
        ):
            return

        last_in = _STATE.get("last_owner_input") or {}
        recent_home = (last_in.get("kind") == "home") and ((time.time() - float(last_in.get("ts") or 0)) <= 12.0)
        is_home = (recent_home and sum(len(r) for r in raw_kb if isinstance(r, list)) >= 4) or _looks_like_home_keyboard(raw_kb)

        new_body = dict(body)
        new_rm = dict(rm_obj)
        if is_home:
            new_rm["inline_keyboard"] = _organize_full_home_keyboard(raw_kb)
            if "text" in new_body:
                new_body["text"] = _build_hud_header()
                new_body["parse_mode"] = "HTML"
                new_body["disable_web_page_preview"] = True
        else:
            new_rm["inline_keyboard"] = _polish_submenu_keyboard(raw_kb)

        new_body["reply_markup"] = json.dumps(new_rm, ensure_ascii=False) if was_str else new_rm
        kwargs[key] = new_body
        return


# ==============================================================================
# OUR 3 NEW BUILT-IN TOOLS (EXPERT 17 + SPREAD, LOT CALC, RAM CLEAN)
# ==============================================================================

def _get_cached_home_btns() -> List[Dict[str, Any]]:
    if _STATE["captured_home_btns"]:
        return list(_STATE["captured_home_btns"])
    if CAPTURED_HOME_FILE.exists():
        try:
            data = json.loads(CAPTURED_HOME_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                _STATE["captured_home_btns"] = data
                return list(data)
        except Exception:
            pass
    return []


def _screen_ai17(limit: int = 5, note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    env = _read_env()
    st = _ai17_stats(limit)
    on = env.get("AI_JUDGE_ENABLED", "1") == "1"
    sh = env.get("AI_SHADOW_MODE", "0") == "1"
    sp = env.get("MAX_SPREAD_USD", "0.70")
    badge = "🟢 فعّال (يعزز ويمنع الفخاخ)" if (on and not sh) else ("👁 صامت (مراقبة فقط)" if on else "🔴 متوقف")

    lines = [
        "🤖 <b>الخبير 17 (الذكاء الاصطناعي) وحارس السبريد</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• الحالة: <b>{badge}</b>",
        f"• الأساسي (Groq): <code>{_esc(env.get('GROQ_MODEL', 'auto'))}</code>",
        f"• الاحتياط (Gemini): <code>{_esc(env.get('GEMINI_MODEL', 'auto'))}</code>",
        f"• حد السبريد الأقصى: <code>{sp}$</code>",
        f"• اليوم: فحص <code>{st['today']}</code> | تعزيز <code>+{st['boost']}</code> | فخ <code>{st['veto']}</code> | سبريد <code>{st['spread']}</code>",
    ]
    if st["recent"]:
        lines.append(f"\n<b>آخر {len(st['recent'])} قرارات:</b>")
        for r in st["recent"]:
            tm = str(r.get("ts_baghdad", ""))[-11:]
            lines.append(f"• <code>{tm}</code> {r.get('side')} {float(r.get('orig_score',0)):.0f}→{float(r.get('final_score',0)):.0f} | <b>{_esc(r.get('applied'))}</b> ({r.get('latency_ms')}ms)")
    else:
        lines.append("\n<i>جاهز — بانتظار أول صفقة لتسجيل قرارات الخبير 17.</i>")
    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])

    btns = [
        [{"text": ("🔴 إيقاف الخبير 17" if on else "🟢 تشغيل الخبير 17"), "callback_data": "dp:ai_tog"},
         {"text": ("⚡ تحويل لفعّال" if sh else "👁 تحويل لصامت"), "callback_data": "dp:ai_sh"}],
        [{"text": f"📏 حد السبريد ({sp}$)", "callback_data": "dp:sp_cyc"},
         {"text": "🧪 اختبار سرعة AI", "callback_data": "dp:ai_test"}],
        [{"text": "📜 آخر 10 قرارات", "callback_data": "dp:ai17_10"},
         {"text": "🔄 تحديث", "callback_data": "dp:ai17"}],
        [{"text": "🏠 العودة للوحة الرئيسية", "callback_data": "dp:home"}],
    ]
    return "\n".join(lines), btns


def _handle_dp_callback(cb: Dict[str, Any]) -> None:
    cb_id = cb.get("id", "")
    uid = int((cb.get("from") or {}).get("id") or 0)
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    mid = msg.get("message_id")
    data = str(cb.get("data") or "")

    if not _is_owner(uid):
        _answer_cb(cb_id, "هذا البوت خاص بالمطور فقط.", alert=True)
        return

    _PENDING_INPUT.pop(uid, None)

    if data.startswith("dp:sec:"):
        sec_k = data.split(":")[-1]
        names = {
            "live": "الصفقة المباشرة والتحكم",
            "channels": "القنوات والنشر (العامة والخاصة)",
            "ai_engine": "الذكاء والخبراء (17 + DNA)",
            "reports_tools": "التقارير والتحليل والأدوات",
            "system": "السيرفر والرام والصيانة",
        }
        _answer_cb(cb_id, f"القسم: {names.get(sec_k, sec_k)}")
        return

    if data == "dp:home":
        _answer_cb(cb_id, "تم التحديث")
        cached = _get_cached_home_btns()
        if cached:
            kb = _organize_full_home_keyboard([cached])
            _send_or_edit(chat_id, _build_hud_header(), kb, mid)
        else:
            _send_or_edit(chat_id, "أرسل /start مرة واحدة لتحميل كل الأوامر المرتبة.", [[{"text": "🤖 الخبير 17", "callback_data": "dp:ai17"}]], mid)
        return

    if data in ("dp:ai17", "dp:ai17_10"):
        _answer_cb(cb_id)
        t, b = _screen_ai17(10 if data == "dp:ai17_10" else 5)
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_tog":
        env = _read_env()
        nxt = "0" if env.get("AI_JUDGE_ENABLED", "1") == "1" else "1"
        _upsert_env({"AI_JUDGE_ENABLED": nxt})
        _answer_cb(cb_id, "🟢 تم تشغيل الخبير 17" if nxt == "1" else "🔴 تم إيقاف الخبير 17")
        t, b = _screen_ai17(5, "✅ يطبّق بالمحرك فوراً بدون ريستارت.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_sh":
        env = _read_env()
        nxt = "0" if env.get("AI_SHADOW_MODE", "0") == "1" else "1"
        _upsert_env({"AI_SHADOW_MODE": nxt})
        _answer_cb(cb_id, "👁 صامت" if nxt == "1" else "⚡ فعّال")
        t, b = _screen_ai17(5, "✅ تم تحديث الوضع فورياً.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:sp_cyc":
        env = _read_env()
        cur = env.get("MAX_SPREAD_USD", "0.70")
        ring = ["0.50", "0.70", "0.90", "1.20"]
        nxt = ring[(ring.index(cur) + 1) % len(ring)] if cur in ring else "0.70"
        _upsert_env({"MAX_SPREAD_USD": nxt})
        _answer_cb(cb_id, f"حد السبريد: {nxt}$")
        t, b = _screen_ai17(5, f"📏 تم ضبط حد السبريد إلى <code>{nxt}$</code> فوراً.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_test":
        _answer_cb(cb_id, "جاري اختبار سرعة AI...")
        note = ""
        try:
            import ai_candle_judge as aj
            if hasattr(aj, "_load_local_env"):
                aj._load_local_env(force=True)
            s1 = [{"o": 2650.0, "h": 2650.8, "l": 2649.8, "c": 2650.7}, {"o": 2650.7, "h": 2651.5, "l": 2650.6, "c": 2651.4},
                  {"o": 2651.4, "h": 2652.1, "l": 2651.3, "c": 2652.0}, {"o": 2652.0, "h": 2652.9, "l": 2651.9, "c": 2652.8},
                  {"o": 2652.8, "h": 2653.6, "l": 2652.7, "c": 2653.5}]
            s5 = [{"o": 2648.0, "h": 2651.0, "l": 2647.5, "c": 2650.7}, {"o": 2650.7, "h": 2653.6, "l": 2650.5, "c": 2653.5}]
            v, ms = aj.get_judge().judge("BUY", 2653.5, 55.0, 60.0, s1, s5, {"regime": "TREND_IMPULSE"})
            note = f"🧪 <b>نجح الاختبار:</b> <code>{_esc(v.get('provider'))}</code>\n⚡ السرعة: <code>{ms}ms</code> | القرار: <b>{_esc(v.get('action'))}</b> (فخ {v.get('trap_risk')}%)"
        except Exception as e:
            note = f"⚠️ خطأ: <code>{_esc(e)}</code>"
        t, b = _screen_ai17(5, note)
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ram_clean":
        b_mb = _bots_ram()["total_mb"]
        try:
            import apex_ram_diet as _diet
            _diet.run_diet_cycle("main")
        except Exception:
            pass
        a_mb = _bots_ram()["total_mb"]
        _answer_cb(cb_id, f"🧹 تم تنظيف الرام: {b_mb} MB ⬅️ {a_mb} MB", alert=True)
        cached = _get_cached_home_btns()
        if cached:
            _send_or_edit(chat_id, _build_hud_header(), _organize_full_home_keyboard([cached]), mid)

    elif data == "dp:lot_calc":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "lot_calc", "ts": time.time(), "msg_id": mid}
        _send_or_edit(
            chat_id,
            "🧮 <b>حاسبة اللوت وإدارة المخاطر للذهب (XAU/USD)</b>\n━━━━━━━━━━━━━━━━━━━━\nأرسل الآن رصيد حسابك بالدولار (مثال: <code>500</code> أو <code>1000</code>):",
            [[{"text": "🏠 العودة للوحة الرئيسية", "callback_data": "dp:home"}]],
            mid,
        )


def _handle_dp_msg(msg: Dict[str, Any]) -> None:
    uid = int((msg.get("from") or {}).get("id") or 0)
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    txt = str(msg.get("text") or "").strip()
    pend = _PENDING_INPUT.pop(uid, None)
    if not pend or pend.get("mode") != "lot_calc":
        return
    try:
        bal = float(txt.replace(",", ".").replace("$", "").strip())
        if bal <= 0:
            raise ValueError("bad")
        sl_usd = 6.0
        lines = [
            f"🧮 <b>خطة اللوت لرصيد ${bal:,.0f} (ستوب {sl_usd}$):</b>",
            "━━━━━━━━━━━━━━━━━━━━",
        ]
        for label, pct in (("🛡 محافظ (1%)", 0.01), ("⚖️ متوازن (2%)", 0.02), ("🚀 هجومي (3%)", 0.03)):
            risk_usd = bal * pct
            lot = max(0.01, round(risk_usd / (sl_usd * 100.0), 2))
            lines.append(f"• {label}: دخول <b>{lot:.2f}</b> | تعزيز (دبل): <code>{lot*2:.2f}</code> (مخاطرة ${risk_usd:.1f})")
        out_txt = "\n".join(lines)
    except Exception:
        out_txt = "⚠️ الرجاء إرسال رقم الرصيد فقط مثل <code>500</code> أو <code>1000</code>."
    _send_or_edit(
        chat_id,
        out_txt,
        [
            [{"text": "🧮 حساب رصيد آخر", "callback_data": "dp:lot_calc"}],
            [{"text": "🏠 العودة للوحة الرئيسية", "callback_data": "dp:home"}],
        ],
    )


def _clean_slash_commands() -> None:
    if _STATE["commands_cleaned"]:
        return
    _STATE["commands_cleaned"] = True
    try:
        owner_id = int(_STATE.get("owner_id", 5773122107))
        _tg_call(
            "setMyCommands",
            {
                "commands": [{"command": "start", "description": "🏠 فتح لوحة المطور الكاملة"}],
                "scope": {"type": "chat", "chat_id": owner_id},
            },
            timeout=6.0,
        )
    except Exception:
        pass


def attach_namespace(ns: Optional[Dict[str, Any]] = None) -> None:
    if isinstance(ns, dict):
        _STATE["ns"] = ns
        if not _STATE["token"]:
            tok = _discover_token(ns)
            if tok:
                _STATE["token"] = tok


def install_dev_panel(ns: Optional[Dict[str, Any]] = None) -> bool:
    attach_namespace(ns)
    if _STATE["installed"]:
        return True
    _STATE["installed"] = True

    env = _read_env()
    try:
        _STATE["owner_id"] = int(env.get("OWNER_ID") or (ns or {}).get("OWNER_ID") or 5773122107)
    except Exception:
        _STATE["owner_id"] = 5773122107
    if not _STATE["token"]:
        _STATE["token"] = _discover_token(ns)

    orig_req = requests.Session.request

    def _wrapped_request(self: requests.Session, method: str, url: str, *args: Any, **kwargs: Any) -> requests.Response:
        if getattr(_TLS, "bypass", False):
            return orig_req(self, method, url, *args, **kwargs)

        u_str = str(url or "")
        # Beautify & reorganize outgoing private menus to OWNER_ID ONLY (NEVER touches channels!)
        if "api.telegram.org/bot" in u_str and ("/sendMessage" in u_str or "/editMessageText" in u_str or "/editMessageReplyMarkup" in u_str):
            try:
                _beautify_outgoing_for_owner(kwargs)
            except Exception as exc:
                print(f"[DEV-PANEL v6] beautify skip: {exc}", flush=True)

        resp = orig_req(self, method, url, *args, **kwargs)
        if "api.telegram.org/bot" not in u_str or "/getUpdates" not in u_str or resp.status_code != 200:
            return resp

        if not _STATE["token"]:
            m = re.search(r"api\.telegram\.org/bot([^/]+)/", u_str)
            if m:
                _STATE["token"] = m.group(1)
        if _STATE["token"] and not _STATE["commands_cleaned"]:
            threading.Thread(target=_clean_slash_commands, daemon=True).start()

        try:
            data = resp.json()
        except Exception:
            return resp
        if not (isinstance(data, dict) and data.get("ok") and isinstance(data.get("result"), list)):
            return resp

        changed = False
        new_res = []
        for upd in data["result"]:
            uid_num = int(upd.get("update_id") or 0)
            cb = upd.get("callback_query")
            msg = upd.get("message")

            # Intercept ONLY our own dp:* callbacks and active dp lot_calc text input
            if isinstance(cb, dict) and str(cb.get("data") or "").startswith("dp:"):
                changed = True
                with _LOCK:
                    dup = uid_num in _SEEN_UPDATES
                    if not dup and uid_num:
                        _SEEN_UPDATES[uid_num] = time.time()
                        while len(_SEEN_UPDATES) > 150:
                            _SEEN_UPDATES.popitem(last=False)
                if not dup:
                    threading.Thread(target=_handle_dp_callback, args=(cb,), daemon=True).start()
                new_res.append({"update_id": uid_num})
                continue

            if isinstance(msg, dict) and (msg.get("chat") or {}).get("type") == "private":
                from_id = int((msg.get("from") or {}).get("id") or 0)
                txt = str(msg.get("text") or "").strip()
                if _is_owner(from_id):
                    pend = _PENDING_INPUT.get(from_id)
                    if pend and (time.time() - pend.get("ts", 0) <= 180) and txt and not txt.startswith("/"):
                        changed = True
                        threading.Thread(target=_handle_dp_msg, args=(msg,), daemon=True).start()
                        new_res.append({"update_id": uid_num})
                        continue
                    if txt.split()[0].lower() in ("/start", "/menu", "/panel") if txt else False:
                        _STATE["last_owner_input"] = {"kind": "home", "ts": time.time()}
                        _PENDING_INPUT.pop(from_id, None)

            if isinstance(cb, dict):
                from_id = int((cb.get("from") or {}).get("id") or 0)
                if _is_owner(from_id):
                    cdata = str(cb.get("data") or "").strip().lower()
                    _STATE["last_owner_input"] = {
                        "kind": "home" if cdata in _HOME_TRIGGER_CBS else "sub",
                        "ts": time.time(),
                    }
                    _PENDING_INPUT.pop(from_id, None)

            # Pass ALL native /start and native buttons straight through to tg_relay_bot & apex_pro_core!
            new_res.append(upd)

        if changed:
            data["result"] = new_res
            resp._content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        return resp

    requests.Session.request = _wrapped_request  # type: ignore[assignment]
    print(f"[DEV-PANEL v6] LIVE NATIVE ORGANIZER ACTIVE (owner={_STATE['owner_id']})", flush=True)
    return True
