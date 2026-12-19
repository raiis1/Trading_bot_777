#!/usr/bin/env python3
"""
APEX-DNA v19.0 — البوت الوسيط المتطور المعزول
- القناة والمشاهدون: توصيات نظيفة ومختصرة بالعربي + الإنجليزي في نفس الرسالة (بدون تفاصيل المختبر)
  مع ردود مباشرة (Reply) على التوصية عند التعزيز، التأمين، حجز الأرباح، والخروج الكامل مع عدد النقاط (Pips)
- المطور والأدمنية داخل البوت: كل التفاصيل الكاملة (تصويت الـ 16 خبيراً، الإجماع، نسبة المخاطرة، الاستراتيجية، والدروس المتعلَّمة)
"""
# === OMEGA_QUIET_HOOK ===
try:
    import omega_weekend_guard as _owg_q
    _owg_q.install_quiet_filter()
except Exception as _owg_qe:
    print(f'[OMEGA_QUIET_WARN] {_owg_qe}', flush=True)

import json
import os
import sqlite3
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
import sys as _psys, os as _pos; _psys.path.insert(0, _pos.path.expanduser('~/Trading_bot_777')); import priv_rep_only
def load_env(p: str = ".env") -> None:
    f = Path(p)
    if not f.exists():
        return
    for line in f.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "5773122107"))
CHANNEL_ID = os.getenv("CHANNEL_ID", "@I6IlIl").strip()
RELAY_HOST = os.getenv("RELAY_HOST", "127.0.0.1")
RELAY_PORT = int(os.getenv("RELAY_PORT", "8787"))
RELAY_SECRET = os.getenv("RELAY_SECRET", "apex_777_bridge_key")
USE_TOR = os.getenv("USE_TOR", "1") == "1"
TOR_PROXY = os.getenv("TOR_PROXY", "socks5h://127.0.0.1:9050")
QUEUE_FILE = Path(os.getenv("QUEUE_FILE", "/home/aliza6746/Trading_bot_777/data/signal_queue.jsonl"))
ACL_DB = Path(os.getenv("ACL_DB", "data/relay_acl.db"))
ENGINE_DB = Path(os.getenv("DB_PATH", "data/apex_v15.db"))

BG_TZ = timezone(timedelta(hours=3))


def now_bg() -> str: return datetime.now(BG_TZ).strftime("%Y-%m-%d %H:%M:%S")


class ACLStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path; self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS roles (user_id INTEGER PRIMARY KEY, role TEXT, label TEXT, added_at TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS msg_map (owner_msg_id INTEGER PRIMARY KEY, target_user_id INTEGER, target_name TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS known_users (user_id INTEGER PRIMARY KEY, name TEXT, username TEXT, last_seen TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS trade_msgs (trade_uid TEXT, chat_id TEXT, msg_id INTEGER, PRIMARY KEY (trade_uid, chat_id))")

    def _c(self) -> sqlite3.Connection: return sqlite3.connect(self.db_path)

    def get_setting(self, k: str, default: str = "") -> str:
        with self._c() as c:
            row = c.execute("SELECT v FROM settings WHERE k = ?", (k,)).fetchone()
        return row[0] if row else default

    def set_setting(self, k: str, v: str) -> None:
        with self._c() as c: c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (k, str(v)))

    def record_user(self, uid: int, name: str, username: str) -> None:
        with self._c() as c: c.execute("INSERT OR REPLACE INTO known_users VALUES (?,?,?,?)", (uid, name, username, now_bg()))

    def set_role(self, uid: int, role: str, label: str = "") -> None:
        with self._c() as c: c.execute("INSERT OR REPLACE INTO roles VALUES (?,?,?,?)", (uid, role, label, now_bg()))

    def remove_role(self, uid: int) -> None:
        with self._c() as c: c.execute("DELETE FROM roles WHERE user_id = ?", (uid,))

    def get_role(self, uid: int) -> Optional[str]:
        if uid == OWNER_ID: return "owner"
        with self._c() as c:
            row = c.execute("SELECT role FROM roles WHERE user_id = ?", (uid,)).fetchone()
        return row[0] if row else None

    def list_role(self, role: str) -> List[Dict[str, Any]]:
        with self._c() as c:
            rows = c.execute("SELECT user_id, label, added_at FROM roles WHERE role = ?", (role,)).fetchall()
        return [{"user_id": r[0], "label": r[1] or str(r[0]), "added_at": r[2]} for r in rows]

    def map_forwarded(self, owner_msg_id: int, target_uid: int, target_name: str) -> None:
        with self._c() as c: c.execute("INSERT OR REPLACE INTO msg_map VALUES (?,?,?)", (owner_msg_id, target_uid, target_name))

    def lookup_forwarded(self, owner_msg_id: int) -> Optional[Dict[str, Any]]:
        with self._c() as c:
            row = c.execute("SELECT target_user_id, target_name FROM msg_map WHERE owner_msg_id = ?", (owner_msg_id,)).fetchone()
        return {"user_id": row[0], "name": row[1]} if row else None

    def save_trade_msg(self, trade_uid: str, chat_id: Any, msg_id: int) -> None:
        if not trade_uid: return
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO trade_msgs VALUES (?,?,?)", (str(trade_uid), str(chat_id), int(msg_id)))

    def get_trade_msg(self, trade_uid: str, chat_id: Any) -> Optional[int]:
        if not trade_uid: return None
        with self._c() as c:
            row = c.execute("SELECT msg_id FROM trade_msgs WHERE trade_uid = ? AND chat_id = ?", (str(trade_uid), str(chat_id))).fetchone()
        return int(row[0]) if row else None


ACL = ACLStore(ACL_DB)
if not ACL.get_setting("channel_enabled"): ACL.set_setting("channel_enabled", "1")
if not ACL.get_setting("notify_owner_training"): ACL.set_setting("notify_owner_training", "0")
if not ACL.get_setting("private_signals"): ACL.set_setting("private_signals", "0")

LOCK = threading.Lock()
ST: Dict[str, Any] = {"paused": False, "sent": 0, "last": "لا يوجد", "eng": {}, "pending_input": {}, "cmd_queue": []}

from requests.adapters import HTTPAdapter as _HTTPAdapter
SESS = requests.Session()
_SESS_AD = _HTTPAdapter(pool_connections=8, pool_maxsize=16)
SESS.mount("http://", _SESS_AD)
SESS.mount("https://", _SESS_AD)
if USE_TOR and TOR_PROXY: SESS.proxies = {"http": TOR_PROXY, "https": TOR_PROXY}


def tg_call(method: str, data: Optional[Dict[str, Any]] = None, files: Any = None, timeout: int = 25) -> Dict[str, Any]:
    if not BOT_TOKEN: return {"ok": False, "error": "NO_TOKEN"}
    try:
        url = f"https://api.telegram.org/bot{BOT_TOKEN}/{method}"
        r = SESS.post(url, data=data or {}, files=files, timeout=timeout) if files else SESS.post(url, json=data or {}, timeout=timeout)
        return r.json()
    except Exception as e:
        return {"ok": False, "error": str(e)}


def tg_send(cid: Any, text: str, kb: Optional[List[List[Dict[str, str]]]] = None, reply_to: Optional[int] = None) -> Dict[str, Any]:
    p: Dict[str, Any] = {"chat_id": cid, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if kb is not None: p["reply_markup"] = {"inline_keyboard": kb}
    if reply_to: p["reply_to_message_id"] = int(reply_to)
    return tg_call("sendMessage", p)


def tg_edit(cid: Any, mid: int, text: str, kb: Optional[List[List[Dict[str, str]]]] = None) -> Dict[str, Any]:
    p: Dict[str, Any] = {"chat_id": cid, "message_id": mid, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if kb is not None: p["reply_markup"] = {"inline_keyboard": kb}
    return tg_call("editMessageText", p)


def tg_answer_cb(cb_id: str, text: str = "", alert: bool = False) -> None:
    tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text, "show_alert": alert}, timeout=10)


def is_owner(uid: int) -> bool: return uid == OWNER_ID
def is_admin_or_owner(uid: int) -> bool: return ACL.get_role(uid) in ("owner", "admin")


def queue_engine_cmd(action: str, chat_id: int) -> None:
    with LOCK: ST["cmd_queue"].append({"action": action, "chat_id": chat_id, "ts": time.time()})


# ==============================================================================
# 1) CLEAN BILINGUAL (ARABIC + ENGLISH) FORMATTER FOR CHANNEL & VIP VIEWERS
# ==============================================================================
def fmt_channel_bilingual(ev: Dict[str, Any]) -> Optional[str]:
    """Clean, direct Arabic + English signal & Pips result formatter for Channel & Viewers."""
    t = str(ev.get("type", "")).upper()
    sym = ev.get("symbol", "XAU/USD")

    if t == "SIGNAL_OPEN":
        s = str(ev.get("side", "BUY")).upper()
        ic = "🟢" if s == "BUY" else "🔴"
        side_ar = "شراء" if s == "BUY" else "بيع"
        return (
            f"{ic} <b>توصية جديدة | {sym} — {side_ar}</b>\n"
            f"<blockquote>"
            f"• الدخول: <code>{ev.get('entry')}</code>\n"
            f"• التعزيز: <code>{ev.get('reentry')}</code>\n"
            f"• وقف الخسارة: <code>{ev.get('sl')}</code>\n"
            f"• الأهداف: TP1 <code>{ev.get('tp1')}</code> | TP2 <code>{ev.get('tp2')}</code> | TP3 <code>{ev.get('tp3')}</code>"
            f"</blockquote>\n"
            f"━━━━━━━━━━━━━━\n"
            f"{ic} <b>NEW SIGNAL | {sym} — {s}</b>\n"
            f"<blockquote>"
            f"• Entry: <code>{ev.get('entry')}</code>\n"
            f"• Re-entry: <code>{ev.get('reentry')}</code>\n"
            f"• Stop Loss: <code>{ev.get('sl')}</code>\n"
            f"• Targets: TP1 <code>{ev.get('tp1')}</code> | TP2 <code>{ev.get('tp2')}</code> | TP3 <code>{ev.get('tp3')}</code>"
            f"</blockquote>"
        )

    if t == "TRADE_UPDATE":
        st = str(ev.get("stage", "")).upper()
        px = ev.get("price")
        raw_pips = ev.get("pnl_pips")
        raw_usd = ev.get("pnl_usd")
        raw_r = float(ev.get("pnl_r", 0.0))

        if raw_pips is not None and int(raw_pips) != 0:
            pips = int(raw_pips)
        elif raw_usd is not None and abs(float(raw_usd)) > 1e-6:
            pips = int(round(float(raw_usd) * 10.0))
        elif abs(raw_r) > 1e-6:
            pips = int(round(raw_r * 60.0))
        else:
            pips = 0

        new_sl = ev.get("new_sl")
        book_pct = ev.get("book_pct", 50)
        avg_en = ev.get("avg_entry")

        if st == "REENTRY_FILLED":
            return (
                f"⚡ <b>تفعيل التعزيز | {sym}</b>\n"
                f"• السعر: <code>{px}</code> | متوسط الدخول: <code>{avg_en or px}</code>\n"
                f"━━━━━━━━━━━━━━\n"
                f"⚡ <b>RE-ENTRY ACTIVATED | {sym}</b>\n"
                f"• Price: <code>{px}</code> | Avg Entry: <code>{avg_en or px}</code>"
            )
        if st == "REENTRY_VETOED":
            return (
                f"🚫 <b>إلغاء أمر التعزيز | {sym}</b>\n"
                f"• تم إلغاء التعزيز حفاظاً على رأس المال.\n"
                f"━━━━━━━━━━━━━━\n"
                f"🚫 <b>RE-ENTRY CANCELLED | {sym}</b>\n"
                f"• Re-entry skipped for risk protection."
            )
        if st == "EARLY_SECURE":
            return (
                f"🛡️ <b>تأمين الصفقة | {sym}</b>\n"
                f"• انقل وقف الخسارة للتأمين على: <code>{new_sl}</code> (الربح الحالي: <b>+{abs(pips)} نقطة</b>)\n"
                f"━━━━━━━━━━━━━━\n"
                f"🛡️ <b>TRADE SECURED (BE+) | {sym}</b>\n"
                f"• Move SL to: <code>{new_sl}</code> (Running Profit: <b>+{abs(pips)} Pips</b>)"
            )
        if st in ("TP1_BOOK", "DYNAMIC_BOOK"):
            t_ar = "حجز أرباح — تحقق TP1 ✅" if st == "TP1_BOOK" else "حجز أرباح مبكر 💰"
            t_en = "PARTIAL PROFIT BOOKED — TP1 HIT ✅" if st == "TP1_BOOK" else "EARLY PARTIAL PROFIT BOOKED 💰"
            return (
                f"💰 <b>{t_ar} | {sym}</b>\n"
                f"• احجز <b>{book_pct}%</b> من الأرباح عند <code>{px}</code> (<b>+{abs(pips)} نقطة</b>)\n"
                f"• تأمين المتبقي على: <code>{new_sl}</code>\n"
                f"━━━━━━━━━━━━━━\n"
                f"💰 <b>{t_en} | {sym}</b>\n"
                f"• Book <b>{book_pct}%</b> profit at <code>{px}</code> (<b>+{abs(pips)} Pips</b>)\n"
                f"• Secure remaining SL at: <code>{new_sl}</code>"
            )
        if st == "TP2_BOOK":
            return (
                f"🎯 <b>حجز أرباح إضافي — تحقق TP2 | {sym}</b>\n"
                f"• السعر: <code>{px}</code> (<b>+{abs(pips)} نقطة</b>) | رفع التأمين إلى: <code>{new_sl}</code>\n"
                f"━━━━━━━━━━━━━━\n"
                f"🎯 <b>TP2 HIT — BOOK MORE PROFIT | {sym}</b>\n"
                f"• Price: <code>{px}</code> (<b>+{abs(pips)} Pips</b>) | Move SL to: <code>{new_sl}</code>"
            )
        if st == "TRAIL_UPDATE":
            return (
                f"🔒 <b>تحديث تأمين الأرباح | {sym}</b>\n"
                f"• ارفع وقف الخسارة لحماية الأرباح إلى: <code>{new_sl}</code> (الربح الحالي: <b>+{abs(pips)} نقطة</b>)\n"
                f"━━━━━━━━━━━━━━\n"
                f"🔒 <b>TRAILING STOP UPDATED | {sym}</b>\n"
                f"• Move SL to lock profit at: <code>{new_sl}</code> (Running Profit: <b>+{abs(pips)} Pips</b>)"
            )

        if pips > 0 or raw_r > 0.05:
            pts = max(abs(pips), 1)
            line_ar = f"ربحت <b>+{pts} نقطة</b> ✅"
            line_en = f"Won <b>+{pts} Pips</b> ✅"
        elif pips < 0 or raw_r < -0.05:
            pts = max(abs(pips), 1)
            line_ar = f"خسرت <b>-{pts} نقطة</b> 🛑"
            line_en = f"Lost <b>-{pts} Pips</b> 🛑"
        else:
            line_ar = "تعادل <b>0 نقطة</b> 🛡️"
            line_en = "Break-Even <b>0 Pips</b> 🛡️"

        return (
            f"📊 <b>نتيجة الصفقة | {sym}</b>\n"
            f"• {line_ar} | سعر الإغلاق: <code>{px}</code>\n"
            f"━━━━━━━━━━━━━━\n"
            f"📊 <b>TRADE RESULT | {sym}</b>\n"
            f"• {line_en} | Close Price: <code>{px}</code>"
        )

    return None


# ==============================================================================
# 2) FULL DETAILED DEVELOPER/ADMIN FORMATTER (INSIDE THE BOT)
# ==============================================================================
STAGES_AR = {
    "REENTRY_FILLED": "⚡ تفعيل أمر التعزيز (بموافقة المجلس)",
    "REENTRY_VETOED": "🚫 إلغاء أمر التعزيز الوقائي",
    "EARLY_SECURE": "🛡️ تأمين الصفقة — نقل الستوب على الدخول + ربح مضمون",
    "DYNAMIC_BOOK": "💰 حجز أرباح مبكر — ضعف زخم مرصود",
    "TP1_BOOK": "💰 حجز الأرباح — تحقق TP1 وتأمين الصفقة",
    "TP2_BOOK": "🎯 حجز أرباح إضافي — تحقق TP2",
    "TRAIL_UPDATE": "🔒 تتبع الأرباح المتحرك (Trailing Stop)",
    "TP3_HIT": "🏆 خروج كامل — تحقق الهدف الثالث TP3",
    "EARLY_LOSS_CUT": "✂️ خروج مبكر بخسارة أقل — تصويت الـ 16 خبيراً",
    "SL_HIT": "🛑 إغلاق على وقف الخسارة (SL) — تحديث الخبراء الـ 16",
    "BE_HIT": "🛡️ إغلاق آمن على نقطة التأمين",
    "TRAIL_HIT": "🔒 إغلاق على ستوب حماية الأرباح المتحرك",
    "TIME_EXIT": "⏱️ إغلاق زمني ذكي للسكالب",
    "MANUAL_CLOSE": "🧯 إغلاق يدوي من لوحة المطور",
}


def fmt_owner_detailed(ev: Dict[str, Any]) -> Optional[str]:
    t = str(ev.get("type", "")).upper()
    is_tr = bool(ev.get("is_training", False))

    if t == "SIGNAL_OPEN":
        s = str(ev.get("side", "BUY")).upper()
        ic = "🟢" if s == "BUY" else "🔴"
        side_ar = "شراء" if s == "BUY" else "بيع"
        header = (
            f"🧪 <b>صفقة تعليمية غير منشورة (للمطور فقط) — {ic} {side_ar}</b>"
            if is_tr else f"{ic} <b>صفقة بالإجماع — المجلس الأعلى للخبراء الـ 16</b>"
        )
        sname = ev.get("strategy_name") or ev.get("strategy_id", "استراتيجية_ذكية")
        reg_ar = ev.get("regime_ar") or ev.get("regime", "سكالب")
        logic_ar = ev.get("logic_ar", "")
        c_pct = ev.get("council_agree_pct", 0)
        c_ag = ev.get("council_agree", 0)
        c_act = ev.get("council_active", 11)
        ms = ev.get("elapsed_ms", 0)
        r_pct = ev.get("risk_pct", 1.0)
        c_lines = ev.get("council_summary") or []
        council_blk = (
            f"\n🏛️ <b>تصويت الخبراء الـ 16 ({c_pct:.0f}% إجماع | {c_ag}/{c_act} | {ms}ms):</b>\n<blockquote>"
            + "\n".join(c_lines[:11])
            + "</blockquote>"
        ) if c_lines else ""

        return (
            f"{header}\n<blockquote>"
            f"• الزوج: <code>{ev.get('symbol', 'XAU/USD')}</code> | القرار: <b>{ic} {side_ar} ({s})</b>\n"
            f"• الدخول: <code>{ev.get('entry')}</code> | التعزيز: <code>{ev.get('reentry')}</code>\n"
            f"• وقف الخسارة (SL): <code>{ev.get('sl')}</code> | المخاطرة المقترحة: <b>{r_pct}%</b>\n"
            f"• الأهداف: TP1 <code>{ev.get('tp1')}</code> | TP2 <code>{ev.get('tp2')}</code> | TP3 <code>{ev.get('tp3')}</code>\n"
            f"• الاستراتيجية: <code>{sname}</code> ({reg_ar}{' | ' + logic_ar if logic_ar else ''})\n"
            f"• الثقة: <b>{float(ev.get('confidence', 0.75))*100:.0f}%</b> | عداد اليوم: <code>#{ev.get('daily_index', 1)}/{ev.get('daily_cap', 55)}</code>\n"
            f"• خطة الإدارة: تأمين BE+ عند <code>+{float(ev.get('early_be_r', 0.52)):.2f}R</code> | حجز <code>{int(float(ev.get('tp1_book_pct', 0.5))*100)}%</code> عند TP1"
            f"</blockquote>{council_blk}\n🕒 {now_bg()} (بغداد)"
        )

    if t == "TRADE_UPDATE":
        s = str(ev.get("side", "BUY")).upper()
        ic = "🟢" if s == "BUY" else "🔴"
        side_ar = "شراء" if s == "BUY" else "بيع"
        st = str(ev.get("stage", "UPDATE")).upper()
        pr = float(ev.get("pnl_r", 0))
        pips = int(ev.get("pnl_pips", 0))
        usd = float(ev.get("pnl_usd", 0.0))
        note = ev.get("note", "")
        sname = ev.get("strategy_name") or ev.get("strategy_id", "-")
        prefix = "🧪 [تعليم سري] " if is_tr else ""
        return (
            f"{prefix}<b>{STAGES_AR.get(st, st)}</b>\n<blockquote>"
            f"• الزوج: <code>{ev.get('symbol', 'XAU/USD')}</code> | الصفقة: <b>{ic} {side_ar}</b>\n"
            f"• السعر: <code>{ev.get('price')}</code> | النتيجة: <b>{pips:+d} نقطة</b> (<code>{usd:+.2f}$</code> | <b>{pr:+.2f}R</b>)\n"
            f"• الاستراتيجية: <code>{sname}</code>"
            f"{(chr(10) + '• ' + note) if note else ''}"
            f"</blockquote>\n🕒 {now_bg()} (بغداد)"
        )

    if t == "DAILY_REPORT":
        return (
            f"📊 <b>التقرير التنفيذي — مجلس الخبراء الـ 16 (v19.0)</b>\n<blockquote>"
            f"• الصفقات المنشورة: <code>{ev.get('total_trades', 0)}</code>\n"
            f"• رابحة: <code>{ev.get('wins', 0)}</code> | خاسرة: <code>{ev.get('losses', 0)}</code> | تأمين (BE): <code>{ev.get('be_closes', 0)}</code>\n"
            f"• نسبة النجاح: <b>{float(ev.get('win_rate', 0)):.1f}%</b> | الصافي: <b>{float(ev.get('net_r', 0)):+.2f}R</b>\n"
            f"• صفقات التعليم السري: <code>{ev.get('training_today', 0)}</code> (صافي: <code>{float(ev.get('training_net_r', 0)):+.2f}R</code>)\n"
            f"• إنقاذات التأمين: <code>{ev.get('secure_saves', 0)}</code> | وفّر القطع المبكر: <code>+{ev.get('early_cuts_saved', 0)}R</code>\n"
            f"• الجيل: <code>{ev.get('generations', 1)}</code> | مبتكرة: <code>{ev.get('invented', 0)}</code> | تحديثات التعلم: <code>{ev.get('online_updates', 0)}</code>\n"
            f"• الأقوى: <code>{ev.get('best_strategy', '-')}</code>"
            f"</blockquote>\n🕒 {now_bg()} (بغداد)"
        )

    if t == "LAB_REPORT": return str(ev.get("text", "")).strip() or None
    if t == "HEARTBEAT":
        with LOCK: ST["eng"] = dict(ev)
        return None
    if t == "RAW": return str(ev.get("text", "")).strip() or None
    return None


def broadcast_dual(ev: Dict[str, Any], force: bool = False) -> Dict[str, Any]:
    """
    Sends:
      - FULL DETAILED report to Owner & Admins (inside the Bot)
      - CLEAN BILINGUAL (Arabic + English) signal & replies to Channel & Viewers!
    """
    with LOCK:
        if ST["paused"] and not force:
            return {"ok": True, "skipped": "paused"}

    etype = str(ev.get("type", "")).upper()
    tuid = str(ev.get("trade_uid", "") or "")

    detailed_msg = fmt_owner_detailed(ev)
    bilingual_msg = fmt_channel_bilingual(ev)

    # 1) Private DM Signals to Owner/Admins (disabled by default -> channels only)
    send_priv_sig = (ACL.get_setting("private_signals", "0") == "1")
    admin_targets = []
    if send_priv_sig:
        admin_targets.append(OWNER_ID)
        for a in ACL.list_role("admin"):
            if a["user_id"] not in admin_targets:
                admin_targets.append(a["user_id"])

    first_res = {"ok": False}
    if detailed_msg and admin_targets:
        for cid in admin_targets:
            rep_mid = ACL.get_trade_msg(tuid, cid) if etype == "TRADE_UPDATE" else None
            r = tg_send(cid, detailed_msg, reply_to=rep_mid)
            if etype == "SIGNAL_OPEN" and r.get("ok"):
                ACL.save_trade_msg(tuid, cid, int(r["result"]["message_id"]))
            if cid == OWNER_ID:
                first_res = r

    # 2) Viewers + Channel get CLEAN Bilingual (Arabic + English) only!
    if bilingual_msg:
        for v in ACL.list_role("viewer"):
            vcid = v["user_id"]
            if vcid in admin_targets: continue
            rep_mid = ACL.get_trade_msg(tuid, vcid) if etype == "TRADE_UPDATE" else None
            r = tg_send(vcid, bilingual_msg, reply_to=rep_mid)
            if etype == "SIGNAL_OPEN" and r.get("ok"):
                ACL.save_trade_msg(tuid, vcid, int(r["result"]["message_id"]))

        if CHANNEL_ID and ACL.get_setting("channel_enabled", "1") == "1":
            rep_mid = ACL.get_trade_msg(tuid, CHANNEL_ID) if etype == "TRADE_UPDATE" else None
            r = tg_send(CHANNEL_ID, bilingual_msg, reply_to=rep_mid)
            if r.get("ok") and not first_res.get("ok"):
                first_res = r
            if etype == "SIGNAL_OPEN" and r.get("ok"):
                ACL.save_trade_msg(tuid, CHANNEL_ID, int(r["result"]["message_id"]))

    if first_res.get("ok"):
        with LOCK: ST["sent"] += 1; ST["last"] = now_bg()
    return first_res


def dispatch_event(ev: Dict[str, Any]) -> Dict[str, Any]:
    etype = str(ev.get("type", "")).upper()
    if etype == "HEARTBEAT":
        with LOCK: ST["eng"] = dict(ev)
        return {"ok": True, "ignored": True}

    if etype == "LAB_REPORT" or ev.get("private_only"):
        msg = fmt_owner_detailed(ev)
        return tg_send(int(ev.get("chat_id") or OWNER_ID), msg) if msg else {"ok": True}

    # Unpublished Training Trade -> Never Channel/Viewers; Owner only if private_signals enabled or explicit chat_id
    if bool(ev.get("is_training", False)):
        msg = fmt_owner_detailed(ev)
        if msg and (ev.get("chat_id") or (ACL.get_setting("private_signals", "0") == "1" and ACL.get_setting("notify_owner_training", "0") == "1")):
            return tg_send(int(ev.get("chat_id") or OWNER_ID), msg)
        return {"ok": True, "silent_training": True}

    if etype == "DAILY_REPORT":
        msg = fmt_owner_detailed(ev)
        if not msg: return {"ok": True}
        r = tg_send(OWNER_ID, msg)
        for a in ACL.list_role("admin"): tg_send(a["user_id"], msg)
        return r

    return broadcast_dual(ev)


# ==============================================================================
# Inline Keyboards (v19.0 — 16-Expert Supreme Council UI)
# ==============================================================================
def kb_main(uid: int) -> List[List[Dict[str, str]]]:
    rows = [
        [{"text": "💵 السعر الفوري الآن", "callback_data": "act:spot"}, {"text": "📊 الحالة والمختبر الحي", "callback_data": "m:status"}],
        [{"text": "🧬 مختبر التعليم والتطور", "callback_data": "m:lab"}, {"text": "🎯 الصفقات والتأمين", "callback_data": "m:trades"}],
        [{"text": "📰⏰ الأخبار والدولار والساعات", "callback_data": "eng:REQUEST_NEWS_CLOCK"}, {"text": "🏆 أقوى الاستراتيجيات", "callback_data": "eng:REQUEST_STRATEGIES"}],
        [{"text": "🏛️ مجلس الخبراء الـ 16", "callback_data": "eng:REQUEST_COUNCIL"}, {"text": "📈 تقرير فوري", "callback_data": "eng:REQUEST_REPORT"}],
    ]
    if is_owner(uid):
        rows.append([{"text": "👥 المشاهدين والأدمنية", "callback_data": "m:acl"}, {"text": "📢 إذاعة للجميع", "callback_data": "in:broadcast"}])
        rows.append([{"text": "💾 نسخة احتياطية فورية", "callback_data": "act:backup"}, {"text": "🧪 صفقة اختبارية (قناة + بوت)", "callback_data": "act:test"}])
    return rows


def kb_lab() -> List[List[Dict[str, str]]]:
    e = ST.get("eng") or {}
    stealth = "مفعّل 🕵️" if e.get("stealth_mode") else "متوقف 📢"
    bg_tr = "مفعّل ✅" if e.get("auto_bg_train", True) else "متوقف ⏸️"
    qgate = "مفعّل 🛡️" if e.get("quality_gate", True) else "متوقف 🔓"
    ng = "مفعّل 📰" if e.get("news_guard", True) else "متوقف 🔓"
    ntf = "مفعّل 🔔" if ACL.get_setting("notify_owner_training", "1") == "1" else "صامت 🔕"
    return [
        [{"text": "⚡ تعليم إجباري شامل الآن (ابتكار + تدريب)", "callback_data": "eng:FORCE_EVOLVE"}],
        [{"text": "🧠 تدريب عميق من الذاكرة (Deep Replay)", "callback_data": "eng:DEEP_REPLAY"}],
        [{"text": "🟢 شراء إجباري للتعليم", "callback_data": "eng:FORCE_TRAIN_BUY"}, {"text": "🔴 بيع إجباري للتعليم", "callback_data": "eng:FORCE_TRAIN_SELL"}],
        [{"text": "🤖 صفقة تعليمية تلقائية (غير منشورة)", "callback_data": "eng:FORCE_TRAIN_AUTO"}],
        [{"text": f"🕵️ التعليم السري: {stealth}", "callback_data": "eng:TOGGLE_STEALTH"}, {"text": f"🧪 تدريب خلفي: {bg_tr}", "callback_data": "eng:TOGGLE_BG_TRAIN"}],
        [{"text": f"📰 حارس الأخبار: {ng}", "callback_data": "eng:TOGGLE_NEWS_GUARD"}, {"text": f"🛡️ فلتر النضج: {qgate}", "callback_data": "eng:TOGGLE_QUALITY_GATE"}],
        [{"text": f"إشعارات التدريب: {ntf}", "callback_data": "tog:train_notify"}, {"text": "🧹 تنظيف ذاكرة الخسائر", "callback_data": "eng:RESET_LOSS_MEMORY"}],
        [{"text": "⚙️ الوتيرة ونسبة الإجماع", "callback_data": "m:settings"}, {"text": "🔙 الرئيسية", "callback_data": "m:home"}],
    ]


def kb_trades() -> List[List[Dict[str, str]]]:
    p_btn = "▶️ استئناف البث للعامة" if ST["paused"] else "⏸️ إيقاف مؤقت للبث"
    ch_on = ACL.get_setting("channel_enabled", "1") == "1"
    ch_btn = "📡 النشر بالقناة: مفعّل ✅" if ch_on else "📡 النشر بالقناة: متوقف ⏸️"
    return [
        [{"text": "🛡️ تأمين الصفقة الآن (BE+)", "callback_data": "eng:FORCE_SECURE_LIVE"}, {"text": "💰 حجز أرباح 50% الآن", "callback_data": "eng:FORCE_BOOK_LIVE"}],
        [{"text": "🧯 إغلاق الصفقة المفتوحة وتعلم منها", "callback_data": "eng:FORCE_CLOSE_LIVE"}],
        [{"text": p_btn, "callback_data": "tog:pause"}],
        [{"text": ch_btn, "callback_data": "tog:channel"}],
        [{"text": "🔙 الرجوع للقائمة الرئيسية", "callback_data": "m:home"}],
    ]


def kb_settings() -> List[List[Dict[str, str]]]:
    e = ST.get("eng") or {}
    pk, ck = e.get("pace_key", "FAST"), e.get("cons_key", "AUTO")
    def mp(k: str, lbl: str) -> Dict[str, str]: return {"text": ("✅ " if pk == k else "") + lbl, "callback_data": f"eng:SET_PACE_{k}"}
    def mc(k: str, lbl: str) -> Dict[str, str]: return {"text": ("✅ " if ck == k else "") + lbl, "callback_data": f"eng:SET_CONS_{k}"}
    return [
        [mp("FAST", "🔥 سريع (45–55/يوم)"), mp("BALANCED", "⚖️ متوازن (30–45)")],
        [mp("SNIPER", "🎯 قناص (18–28/يوم)")],
        [mc("AUTO", "⚡ إجماع تلقائي ذكي (موصى به لـ 45–55 صفقة)")],
        [mc("FLEX", "🗳️ مرن ≥62%"), mc("STRONG", "🗳️ قوي ≥70%"), mc("STRICT", "🏛️ صارم ≥78%")],
        [{"text": "🔙 الرجوع للقائمة الرئيسية", "callback_data": "m:home"}],
    ]


def kb_acl() -> List[List[Dict[str, str]]]:
    return [
        [{"text": "➕ إضافة مشاهد صفقات", "callback_data": "in:add_viewer"}, {"text": "➖ حذف مشاهد", "callback_data": "in:del_viewer"}],
        [{"text": "➕ إضافة أدمن", "callback_data": "in:add_admin"}, {"text": "➖ حذف أدمن", "callback_data": "in:del_admin"}],
        [{"text": "📋 عرض المشاهدين والأدمنية", "callback_data": "act:list_acl"}, {"text": "🔓 فك حظر مستخدم", "callback_data": "in:unban"}],
        [{"text": "🔙 الرجوع للقائمة الرئيسية", "callback_data": "m:home"}],
    ]


def render_status_text() -> str:
    with LOCK: paused, sent, last, e = ST["paused"], ST["sent"], ST["last"], dict(ST.get("eng") or {})
    ch_on = ACL.get_setting("channel_enabled", "1") == "1"
    v_n, a_n = len(ACL.list_role("viewer")), len(ACL.list_role("admin"))
    if e:
        eng_blk = (
            f"• السعر الحي (MT5): <code>{e.get('price', '-')}</code> | السوق: <b>{e.get('regime_ar', '-')}</b>\n"
            f"• نبض المجلس (16 خبيراً): <code>{e.get('council_live', '-')}</code>\n"
            f"• الصفقة النشطة: <code>{e.get('active_trade', 'لا توجد')}</code>\n"
            f"• صفقات اليوم: <code>{e.get('today_trades', 0)}</code> | تعليم سري: <code>{e.get('today_training', 0)}</code> (نشط: <code>{e.get('open_training', 0)}</code>)\n"
            f"• الجيل: <code>{e.get('generation', 1)}</code> | مبتكرة: <code>{e.get('invented', 0)}</code> | تحديثات التعلم: <code>{e.get('online_updates', 0)}</code>\n"
            f"• إنقاذات التأمين: <code>{e.get('secure_saves', 0)}</code> | قطع خسارة مبكر: <code>{e.get('early_cuts', 0)}</code>\n"
            f"• الوتيرة: <code>{e.get('pace_label', '-')}</code>\n"
            f"• الإجماع: <code>{e.get('cons_label', '-')}</code>\n"
            f"• الأقوى حالياً: <code>{e.get('best_strategy', '-')}</code>"
        )
    else:
        eng_blk = "• ⏳ بانتظار نبضة المحرك..."
    return (
        f"📡 <b>لوحة المتابعة — المجلس الأعلى للخبراء الـ 16 (v19.0)</b>\n<blockquote>"
        f"• البث: <b>{'متوقف ⏸️' if paused else 'نشط ✅'}</b> | القناة (عربي+إنجليزي): <b>{'مفعّلة ✅' if ch_on else 'متوقفة ⏸️'}</b>\n"
        f"• المشاهدون: <code>{v_n}</code> | الأدمنية: <code>{a_n}</code> | Tor: <code>{'ON' if USE_TOR else 'OFF'}</code>\n"
        f"• المرسلة: <code>{sent}</code> | آخر بث: <code>{last}</code>\n"
        f"━━━━━━━━━━━━━━\n{eng_blk}"
        f"</blockquote>\n🕒 {now_bg()} (بغداد)"
    )


def send_backup_zip(chat_id: int) -> None:
    tmp = Path("/tmp/apex_v19_backup.zip")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in (ENGINE_DB, ACL_DB):
            if p.exists(): zf.write(p, p.name)
    if tmp.exists():
        with tmp.open("rb") as f:
            tg_call("sendDocument", data={"chat_id": str(chat_id), "caption": f"💾 نسخة احتياطية كاملة APEX v19 — {now_bg()}"}, files={"document": ("apex_v19_backup.zip", f)}, timeout=45)


class RelayHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, *a: Any) -> None: return
    def _rep(self, code: int, obj: Dict[str, Any]) -> None:
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self) -> None:
        if self.path == "/health":
            with LOCK: p = {"ok": True, "paused": ST["paused"], "sent": ST["sent"], "last": ST["last"], "eng": ST["eng"]}
            return self._rep(200, p)
        if self.path == "/commands":
            if self.headers.get("X-Relay-Secret", "") != RELAY_SECRET: return self._rep(403, {"ok": False})
            with LOCK: cmds = list(ST["cmd_queue"]); ST["cmd_queue"].clear()
            return self._rep(200, {"ok": True, "commands": cmds})
        self._rep(404, {"ok": False})
    def do_POST(self) -> None:
        if self.path != "/event": return self._rep(404, {"ok": False})
        if self.headers.get("X-Relay-Secret", "") != RELAY_SECRET: return self._rep(403, {"ok": False})
        try:
            n = int(self.headers.get("Content-Length", "0"))
            self._rep(200, dispatch_event(json.loads(self.rfile.read(n).decode("utf-8"))))
        except Exception as e:
            self._rep(400, {"ok": False, "error": str(e)})


def q_loop() -> None:
    QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    off_f = QUEUE_FILE.with_suffix(".offset")
    off = int(off_f.read_text().strip()) if off_f.exists() else 0
    while True:
        try:
            if QUEUE_FILE.exists():
                sz = QUEUE_FILE.stat().st_size
                if sz < off:
                    off = 0
                if sz > off:
                    with QUEUE_FILE.open("rb") as f:
                        f.seek(off)
                        chunk = f.read()
                        off = f.tell()
                    off_f.write_text(str(off))
                    for ln in chunk.decode("utf-8", errors="ignore").splitlines():
                        if not ln.strip():
                            continue
                        try:
                            dispatch_event(json.loads(ln))
                        except Exception as le:
                            print("[Q_LINE_ERR]", le, flush=True)
                    if off >= sz and sz > 262144:
                        with QUEUE_FILE.open("wb") as wf:
                            wf.truncate(0)
                        off = 0
                        off_f.write_text("0")
        except Exception as e:
            print("[Q_ERR]", e, flush=True)
        time.sleep(1.5)



def fetch_spot_now() -> str:
    for url, kind in (
        ("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD", "sq"),
        ("https://api.gold-api.com/price/XAU", "ga"),
        ("https://data-asg.goldprice.org/dbXRates/USD", "gp"),
    ):
        try:
            r = SESS.get(url, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 14)"}, proxies={"http": None, "https": None}, timeout=4)
            if r.status_code != 200:
                continue
            if kind == "sq":
                for entry in r.json():
                    prices = entry.get("spreadProfilePrices") or []
                    if prices:
                        bid, ask = float(prices[0]["bid"]), float(prices[0]["ask"])
                        if bid > 1000 and ask > 1000:
                            mid = round(0.5 * (bid + ask), 2)
                            return (
                                f"💵 <b>السعر الفوري للذهب (XAU/USD — MT5)</b>\n<blockquote>"
                                f"• السعر الوسطي: <b><code>{mid}</code></b>\n"
                                f"• الشراء (Ask): <code>{round(ask, 2)}</code> | البيع (Bid): <code>{round(bid, 2)}</code>\n"
                                f"• المصدر: <code>Swissquote BBO</code>"
                                f"</blockquote>\n🕒 {now_bg()} (بغداد)"
                            )
            elif kind == "ga":
                px = float((r.json() or {}).get("price", 0.0))
                if px > 1000:
                    return f"💵 <b>السعر الفوري للذهب (XAU/USD):</b> <b><code>{round(px, 2)}</code></b>\n🕒 {now_bg()} (بغداد)"
            elif kind == "gp":
                items = (r.json() or {}).get("items") or []
                if items:
                    px = float(items[0].get("xauPrice", 0.0))
                    if px > 1000:
                        return f"💵 <b>السعر الفوري للذهب (XAU/USD):</b> <b><code>{round(px, 2)}</code></b>\n🕒 {now_bg()} (بغداد)"
        except Exception:
            continue
    eng_px = (ST.get("eng") or {}).get("price")
    if eng_px:
        return f"💵 <b>آخر سعر مسجل في المحرك:</b> <b><code>{eng_px}</code></b>\n🕒 {now_bg()} (بغداد)"
    return "⚠️ تعذر جلب السعر الفوري الآن، جرّب بعد ثوانٍ."


def handle_callback(cb: Dict[str, Any]) -> None:
    cb_id, uid = cb["id"], int((cb.get("from") or {}).get("id", 0))
    msg = cb.get("message") or {}
    cid, mid, data = int((msg.get("chat") or {}).get("id", 0)), int(msg.get("message_id", 0)), str(cb.get("data") or "")
    if not is_admin_or_owner(uid):
        tg_answer_cb(cb_id, "⛔ هذه اللوحة مخصصة للمطور والإدارة فقط.", alert=True); return
    if (data.startswith("m:acl") or data.startswith("in:add_") or data.startswith("in:del_") or data.startswith("in:unban") or data.startswith("in:broadcast") or data.startswith("u:") or data in ("act:backup", "act:list_acl")) and not is_owner(uid):
        tg_answer_cb(cb_id, "🔒 هذه الصلاحية حصرية للمطور الرئيسي فقط.", alert=True); return
    tg_answer_cb(cb_id)

    if data == "m:home": tg_edit(cid, mid, "🎛️ <b>لوحة التحكم — المجلس الأعلى للخبراء الـ 16 (v19.0)</b>", kb_main(uid))
    elif data == "m:status": tg_edit(cid, mid, render_status_text(), [[{"text": "🔄 تحديث الآن", "callback_data": "m:status"}], [{"text": "🔙 الرئيسية", "callback_data": "m:home"}]])
    elif data == "m:lab": tg_edit(cid, mid, "🧬 <b>مختبر التعليم والتطور العربي (v19.0)</b>", kb_lab())
    elif data == "m:trades": tg_edit(cid, mid, "🎯 <b>إدارة الصفقات والتأمين وحجز الأرباح</b>", kb_trades())
    elif data == "m:settings": tg_edit(cid, mid, "⚙️ <b>الوتيرة اليومية ونسبة إجماع الخبراء الـ 16</b>:", kb_settings())
    elif data == "m:acl": tg_edit(cid, mid, "👥 <b>إدارة المشاهدين والأدمنية</b>:", kb_acl())
    elif data.startswith("eng:"):
        act = data.split(":", 1)[1]; queue_engine_cmd(act, cid)
        tg_send(cid, f"⏳ جاري تنفيذ <code>{act}</code> عبر المجلس الأعلى للخبراء الـ 16...")
    elif data == "act:spot":
        tg_send(cid, fetch_spot_now())
    elif data == "act:backup": tg_send(cid, "💾 جاري تجهيز النسخة الاحتياطية..."); send_backup_zip(cid)
    elif data == "act:test":
        sample = {
            "type": "SIGNAL_OPEN", "trade_uid": "test_v19", "symbol": "XAU/USD", "side": "BUY",
            "entry": 3775.0, "reentry": 3772.2, "sl": 3769.2, "tp1": 3780.5, "tp2": 3784.5, "tp3": 3789.0,
            "strategy_name": "نخبة_الذهب_تجريبي", "regime_ar": "اندفاع اتجاهي", "logic_ar": "العقل الهجين",
            "confidence": 0.91, "risk_pct": 1.15, "daily_index": 1, "daily_cap": 55,
            "council_agree_pct": 86.0, "council_agree": 9, "council_active": 11, "elapsed_ms": 2.8,
            "council_summary": [
                "🟢 🕯️ خبير الشموع: ابتلاع شرائي 1m + مطرقة",
                "🟢 🏦 خبير الأوامر المالية: كتلة أوامر OB شرائية",
                "🟢 📐 خبير الهيكلة والاتجاه: توافق 1m+5m+15m صاعد",
                "🟢 📊 خبير الزخم والمؤشرات: تقاطع استوكاستك صاعد",
                "🟢 💵 خبير الدولار (DXY): هبوط الدولار يدعم الشراء",
                "🟢 🎯 خبير الدعوم والمقاومات: ارتداد دعم 3773.5",
                "🟢 🔀 خبير الدايفرجنس: دايفرجنس شرائي إيجابي (RSI)",
                "🟢 🌊 خبير التقلب والانفجار: انفجار من ضغط سعري صاعد",
                "🟢 🦈 خبير مصائد السيولة: سحب سيولة القيعان (Stop Hunt)",
                "🟢 ⏰ خبير دخول الساعة: لندن — دخول الساعة",
                "⚪ 📰 خبير الأخبار: أجواء خبرية مستقرة ✅",
            ],
        }
        broadcast_dual(sample, force=True)
        broadcast_dual({
            "type": "TRADE_UPDATE", "trade_uid": "test_v19", "symbol": "XAU/USD", "side": "BUY",
            "stage": "TP1_BOOK", "price": 3780.5, "new_sl": 3776.0, "book_pct": 50,
            "pnl_r": 0.47, "pnl_usd": 5.50, "pnl_pips": 55, "strategy_name": "نخبة_الذهب_تجريبي",
            "note": "💰 مثال حي لحجز الأرباح وتأمين الصفقة",
        }, force=True)
    elif data == "act:list_acl":
        adms, vws, bans = ACL.list_role("admin"), ACL.list_role("viewer"), ACL.list_role("banned")
        a_t = "\n".join(f"  • <code>{x['user_id']}</code> ({x['label']})" for x in adms) or "  • لا يوجد"
        v_t = "\n".join(f"  • <code>{x['user_id']}</code> ({x['label']})" for x in vws) or "  • لا يوجد"
        b_t = "\n".join(f"  • <code>{x['user_id']}</code>" for x in bans) or "  • لا يوجد"
        tg_send(cid, f"📋 <b>قائمة الصلاحيات</b>\n<blockquote>👑 المطور: <code>{OWNER_ID}</code>\n🛡️ الأدمنية ({len(adms)}):\n{a_t}\n👁️ المشاهدون ({len(vws)}):\n{v_t}\n🚫 المحظورون ({len(bans)}):\n{b_t}</blockquote>")
    elif data == "tog:pause":
        with LOCK: ST["paused"] = not ST["paused"]
        tg_edit(cid, mid, "🎯 <b>إدارة الصفقات والتأمين وحجز الأرباح</b>", kb_trades())
    elif data == "tog:channel":
        ACL.set_setting("channel_enabled", "0" if ACL.get_setting("channel_enabled", "1") == "1" else "1")
        tg_edit(cid, mid, "🎯 <b>إدارة الصفقات والتأمين وحجز الأرباح</b>", kb_trades())
    elif data == "tog:train_notify":
        ACL.set_setting("notify_owner_training", "0" if ACL.get_setting("notify_owner_training", "1") == "1" else "1")
        tg_edit(cid, mid, "🧬 <b>مختبر التعليم والتطور العربي</b>", kb_lab())
    elif data.startswith("in:"):
        mode = data.split(":", 1)[1]
        prompts = {
            "add_viewer": "👁️ أرسل الـ ID الرقمي للشخص المراد إضافته كمشاهد (مثال: <code>123456789 أحمد</code>):\nللإلغاء: <code>/cancel</code>",
            "del_viewer": "➖ أرسل الـ ID الرقمي للمشاهد المراد حذفه:",
            "add_admin": "🛡️ أرسل الـ ID الرقمي للأدمن الجديد:",
            "del_admin": "➖ أرسل الـ ID الرقمي للأدمن المراد حذفه:",
            "unban": "🔓 أرسل الـ ID الرقمي لفك حظره:",
            "broadcast": "📢 أرسل الرسالة (نص أو صورة) لإذاعتها للجميع والقناة:",
        }
        with LOCK: ST["pending_input"][uid] = {"mode": mode}
        tg_send(cid, prompts.get(mode, "أرسل القيمة الآن:"))
    elif data.startswith("u:"):
        _, act, ts = data.split(":", 2); tuid = int(ts)
        if act == "reply":
            with LOCK: ST["pending_input"][uid] = {"mode": "reply_user", "target_uid": tuid}
            tg_send(cid, f"↩️ اكتب ردّك الآن (نص أو ميديا) وسيُرسل إلى <code>{tuid}</code>:")
        elif act == "viewer":
            ACL.set_role(tuid, "viewer", f"مشاهد_{tuid}")
            tg_send(cid, f"✅ تمت إضافة <code>{tuid}</code> كمشاهد صفقات.")
            tg_send(tuid, "🎉 تم تفعيل وصول توصيات الذهب (عربي + إنجليزي) لحسابك.")
        elif act == "ban":
            ACL.set_role(tuid, "banned", "محظور"); tg_send(cid, f"🚫 تم حظر <code>{tuid}</code>.")


def handle_pending_input(uid: int, cid: int, msg: Dict[str, Any]) -> bool:
    with LOCK: state = ST["pending_input"].get(uid)
    if not state: return False
    txt = (msg.get("text") or "").strip()
    if txt.lower() == "/cancel":
        with LOCK: ST["pending_input"].pop(uid, None)
        tg_send(cid, "✅ تم الإلغاء."); return True
    mode = state["mode"]
    with LOCK: ST["pending_input"].pop(uid, None)
    if mode == "reply_user":
        tuid = int(state["target_uid"])
        r = tg_send(tuid, f"💬 <b>رد من المطور:</b>\n{txt}") if txt else tg_call("copyMessage", {"chat_id": tuid, "from_chat_id": cid, "message_id": msg["message_id"]})
        tg_send(cid, "✅ تم إرسال ردّك بنجاح." if r.get("ok") else "⚠️ تعذر الإرسال."); return True
    if mode == "broadcast":
        targets = {x["user_id"] for x in ACL.list_role("viewer") + ACL.list_role("admin")}
        sn = sum(1 for tuid in targets if (tg_send(tuid, f"📢 <b>تنبيه من المطور:</b>\n{txt}") if txt else tg_call("copyMessage", {"chat_id": tuid, "from_chat_id": cid, "message_id": msg["message_id"]})).get("ok"))
        if CHANNEL_ID and ACL.get_setting("channel_enabled", "1") == "1":
            tg_send(CHANNEL_ID, f"📢 <b>تنبيه:</b>\n{txt}") if txt else tg_call("copyMessage", {"chat_id": CHANNEL_ID, "from_chat_id": cid, "message_id": msg["message_id"]})
        tg_send(cid, f"✅ تمت الإذاعة إلى <code>{sn}</code> مشترك والقناة."); return True
    parts = txt.split(maxsplit=1)
    if not parts or not parts[0].lstrip("-").isdigit():
        tg_send(cid, "⚠️ يرجى إدخال ID رقمي صحيح."); return True
    tuid, lbl = int(parts[0]), (parts[1].strip() if len(parts) > 1 else parts[0])
    if mode == "add_viewer":
        ACL.set_role(tuid, "viewer", lbl); tg_send(cid, f"✅ تمت إضافة <b>{lbl}</b> (<code>{tuid}</code>) كمشاهد.")
        tg_send(tuid, "🎉 تم تفعيل وصول توصيات الذهب (عربي + إنجليزي) لحسابك.")
    elif mode == "del_viewer": ACL.remove_role(tuid); tg_send(cid, f"🗑️ تم حذف المشاهد <code>{tuid}</code>.")
    elif mode == "add_admin":
        ACL.set_role(tuid, "admin", lbl); tg_send(cid, f"🛡️ تمت ترقية <b>{lbl}</b> (<code>{tuid}</code>) إلى أدمن.")
        tg_send(tuid, "🛡️ تمت ترقيتك كأدمن في <b>APEX v19.0</b> — أرسل <code>/start</code>.")
    elif mode == "del_admin": ACL.remove_role(tuid); tg_send(cid, f"🗑️ تم سحب صلاحية الأدمن من <code>{tuid}</code>.")
    elif mode == "unban": ACL.remove_role(tuid); tg_send(cid, f"🔓 تم فك الحظر عن <code>{tuid}</code>.")
    return True


def forward_member_message_to_owner(msg: Dict[str, Any]) -> None:
    user = msg.get("from") or {}; uid = int(user.get("id", 0))
    if ACL.get_role(uid) == "banned": return
    fname = ((user.get("first_name") or "") + (" " + user.get("last_name") if user.get("last_name") else "")).strip() or "مستخدم"
    uname = f"@{user['username']}" if user.get("username") else "بدون معرف"
    ACL.record_user(uid, fname, uname)
    role_ar = "مشاهد صفقات 👁️" if ACL.get_role(uid) == "viewer" else "عضو عادي 👤"
    kb = [[{"text": "↩️ رد على المرسل", "callback_data": f"u:reply:{uid}"}, {"text": "👁️ إضافته كمشاهد", "callback_data": f"u:viewer:{uid}"}], [{"text": "🚫 حظر المرسل", "callback_data": f"u:ban:{uid}"}]]
    cp = tg_call("copyMessage", {"chat_id": OWNER_ID, "from_chat_id": msg["chat"]["id"], "message_id": msg["message_id"]})
    if cp.get("ok"): ACL.map_forwarded(int(cp["result"]["message_id"]), uid, fname)
    card = tg_send(OWNER_ID, f"📩 <b>رسالة واردة جديدة</b>\n<blockquote>• الاسم: <b>{fname}</b> ({uname})\n• المعرف: <code>{uid}</code> | الصفة: {role_ar}\n• للرد: اضغط الزر أو سوّي <b>Reply</b> مباشرة على هذه الرسالة.</blockquote>", kb=kb)
    if card.get("ok"): ACL.map_forwarded(int(card["result"]["message_id"]), uid, fname)
    tg_send(msg["chat"]["id"], "✅ تم استلام رسالتك وتحويلها مباشرة إلى المطور، سيتم الرد عليك قريباً.")


def handle_message(msg: Dict[str, Any]) -> None:
    user, chat = msg.get("from") or {}, msg.get("chat") or {}
    uid, cid = int(user.get("id", 0)), int(chat.get("id", 0))
    if chat.get("type") != "private": return
    txt = (msg.get("text") or "").strip()
    if is_admin_or_owner(uid) and msg.get("reply_to_message"):
        mapped = ACL.lookup_forwarded(int(msg["reply_to_message"]["message_id"]))
        if mapped:
            tuid = int(mapped["user_id"])
            r = tg_send(tuid, f"💬 <b>رد من الإدارة:</b>\n{txt}") if txt else tg_call("copyMessage", {"chat_id": tuid, "from_chat_id": cid, "message_id": msg["message_id"]})
            tg_send(cid, f"✅ تم إرسال ردّك إلى <b>{mapped['name']}</b>." if r.get("ok") else "⚠️ تعذر الإرسال."); return
    if is_admin_or_owner(uid) and handle_pending_input(uid, cid, msg): return
    if is_admin_or_owner(uid):
        cmd = txt.split()[0].lower() if txt.startswith("/") else ""
        if cmd in ("/start", "/panel"): tg_send(cid, "🎛️ <b>لوحة التحكم — المجلس الأعلى للخبراء الـ 16 (v19.0)</b>", kb_main(uid))
        elif cmd == "/status": tg_send(cid, render_status_text(), [[{"text": "🔄 تحديث", "callback_data": "m:status"}, {"text": "🎛️ اللوحة", "callback_data": "m:home"}]])
        elif cmd == "/id": tg_send(cid, f"🆔 معرّفك الرقمي: <code>{cid}</code>")
        return
    if txt.startswith("/start"):
        if ACL.get_role(uid) == "viewer": tg_send(cid, "👋 أهلاً بك! حسابك مفعّل لاستلام توصيات الذهب وتحديثات التأمين وحجز الأرباح تلقائياً.")
        else: tg_send(cid, f"👋 أهلاً بك! للتواصل مع المطور أرسل رسالتك هنا مباشرة.\n🆔 معرّفك: <code>{uid}</code>")
        return
    if txt.startswith("/id"): tg_send(cid, f"🆔 معرّفك الرقمي: <code>{uid}</code>"); return
    forward_member_message_to_owner(msg)


def poll_loop() -> None:
    off = 0
    while True:
        try:
            r = tg_call("getUpdates", {"offset": off, "timeout": 20, "allowed_updates": ["message", "callback_query"]}, timeout=30)
            if r.get("ok"):
                for u in r.get("result", []):
                    off = max(off, int(u["update_id"]) + 1)
                    # [V40_POLL_GUARD]
                    if callable(globals().get('_v40_intercept_update')) and _v40_intercept_update(u):
                        continue
                    if "callback_query" in u: handle_callback(u["callback_query"])
                    elif "message" in u: handle_message(u["message"])
            else:
                print("[POLL_FAIL]", r, flush=True); time.sleep(3)
        except Exception as e:
            print("[POLL_ERR]", e, flush=True); time.sleep(4)





# [APEX_PRO_HOOK_START]
try:
    import apex_pro_core as _apex_pro
    _apex_pro.install(globals())
except Exception as _apex_e:
    print(f'[APEX_V25_WARN] {_apex_e}', flush=True)
# [APEX_PRO_HOOK_END]


# [APEX_PRIVATE_REPORTS_START]
import hashlib as _apr_hl, threading as _apr_th, datetime as _apr_dt, sqlite3 as _apr_sql, socket as _apr_sock, pathlib as _apr_pl

_APR_RECENT = {}
_APR_LOCK = _apr_th.Lock()
_APR_REPORT_KEYS = (
    "حصيلة اليوم", "حصيلة الأسبوع", "حصيلة الشهر", "حصيلة الصفقات",
    "التقرير اليومي", "التقرير الأسبوعي", "التقرير الشهري",
    "DAILY REPORT", "WEEKLY REPORT", "MONTHLY REPORT",
)

def _apr_is_report_text(txt) -> bool:
    if not isinstance(txt, str) or not txt:
        return False
    return any(k in txt for k in _APR_REPORT_KEYS)

def _apr_frame_report(txt: str) -> str:
    if "📌 ━━━━━━━━━━━━━━━ 📌" in txt:
        return txt
    return f"📌 ━━━━━━━━━━━━━━━ 📌\n{txt}\n📌 ━━━━━━━━━━━━━━━ 📌"

def _apr_pin_message(chat_id, msg_id) -> bool:
    if not msg_id:
        return False
    payload = {"chat_id": chat_id, "message_id": int(msg_id), "disable_notification": False}
    for fn_name in ("tg_api", "tg_call", "tg_req", "api_call"):
        fn = globals().get(fn_name)
        if callable(fn):
            try:
                r = fn("pinChatMessage", payload)
                if isinstance(r, dict) and r.get("ok"):
                    return True
            except Exception:
                pass
    try:
        tok = globals().get("BOT_TOKEN") or globals().get("TOKEN") or os.getenv("BOT_TOKEN", "")
        if not tok:
            return False
        import requests as _apr_req
        sess = globals().get("SESSION") or globals().get("TG_SESSION") or _apr_req.Session()
        proxies = None
        try:
            with _apr_sock.create_connection(("127.0.0.1", 9050), 1):
                proxies = {"http": "socks5h://127.0.0.1:9050", "https": "socks5h://127.0.0.1:9050"}
        except Exception:
            pass
        url = f"https://api.telegram.org/bot{tok}/pinChatMessage"
        r = sess.post(url, json=payload, timeout=15, proxies=proxies).json()
        return bool(r.get("ok"))
    except Exception:
        return False

def _apr_install_hooks():
    orig_send = globals().get("tg_send")
    if not callable(orig_send) or getattr(orig_send, "_apr_wrapped", False):
        return

    def _wrapped_tg_send(chat_id, text, *args, **kwargs):
        cid_s = str(chat_id or "").strip()
        if _apr_is_report_text(text) and not (cid_s.startswith("@") or cid_s.startswith("-100")):
            owner_id = globals().get("OWNER_ID")
            try:
                is_owner = (owner_id is not None) and (int(str(chat_id).strip()) == int(owner_id))
            except Exception:
                is_owner = False

            framed = _apr_frame_report(text)
            sig = _apr_hl.md5(framed.encode("utf-8", "ignore")).hexdigest()
            now_ts = time.time()

            with _APR_LOCK:
                for k in list(_APR_RECENT.keys()):
                    if now_ts - _APR_RECENT[k] > 90:
                        _APR_RECENT.pop(k, None)
                already_sent = (sig in _APR_RECENT)
                if not already_sent:
                    _APR_RECENT[sig] = now_ts

            if not is_owner:
                if already_sent or owner_id is None:
                    return {"ok": True, "private_report_only": True}
                chat_id = int(owner_id)
            elif already_sent:
                return {"ok": True, "dedup_private_report": True}

            res = orig_send(chat_id, framed, *args, **kwargs)
            if isinstance(res, dict) and res.get("ok"):
                mid = (res.get("result") or {}).get("message_id")
                if mid:
                    _apr_pin_message(chat_id, mid)
            return res
        return orig_send(chat_id, text, *args, **kwargs)

    _wrapped_tg_send._apr_wrapped = True
    globals()["tg_send"] = _wrapped_tg_send

def _apr_private_scheduler_loop():
    dbp = _apr_pl.Path.home() / "Trading_bot_777/data/apex_pro_stats.db"
    tz = _apr_dt.timezone(_apr_dt.timedelta(hours=3))
    time.sleep(15)
    while True:
        try:
            now = _apr_dt.datetime.now(tz)
            owner_id = globals().get("OWNER_ID")
            if owner_id is not None:
                due = []
                if now.hour == 23 and now.minute >= 55:
                    due.append(("daily", f"daily_{now.strftime('%Y-%m-%d')}"))
                if now.weekday() == 4 and now.hour == 23 and now.minute >= 57:
                    due.append(("weekly", f"weekly_{now.strftime('%Y-W%W')}"))
                tomorrow = now + _apr_dt.timedelta(days=1)
                if tomorrow.day == 1 and now.hour == 23 and now.minute >= 59:
                    due.append(("monthly", f"monthly_{now.strftime('%Y-%m')}"))

                if due:
                    import sys as _apr_sys
                    bdir = str(_apr_pl.Path.home() / "Trading_bot_777")
                    if bdir not in _apr_sys.path:
                        _apr_sys.path.insert(0, bdir)
                    import apex_channels_reports as _acr

                    with _apr_sql.connect(str(dbp), timeout=10) as c:
                        c.execute("CREATE TABLE IF NOT EXISTS private_report_log (rkey TEXT PRIMARY KEY, sent_at TEXT)")
                        for period, rkey in due:
                            short_k = f"{period[0]}_{rkey.split('_', 1)[1]}"
                            if c.execute("SELECT 1 FROM private_report_log WHERE rkey IN (?,?)", (rkey, short_k)).fetchone():
                                continue
                            cfg = {"show_dev": False, "show_channel": False, "show_en": False}
                            txt = _acr.build_period_report_text(period, cfg)
                            r = globals()["tg_send"](int(owner_id), txt)
                            if isinstance(r, dict) and r.get("ok"):
                                ts_s = now.strftime("%Y-%m-%d %H:%M:%S")
                                c.execute("INSERT OR REPLACE INTO private_report_log VALUES (?,?)", (rkey, ts_s))
                                c.execute("INSERT OR REPLACE INTO private_report_log VALUES (?,?)", (short_k, ts_s))
                                c.commit()
        except Exception:
            pass
        time.sleep(30)

_apr_install_hooks()
_apr_th.Thread(target=_apr_private_scheduler_loop, daemon=True).start()
# [APEX_PRIVATE_REPORTS_END]
# === APEX_UI_V32_HOOK ===
try:
    from apex_ui_formatter import install_telegram_channel_formatter
    install_telegram_channel_formatter()
except Exception:
    pass

if __name__ == "__main__":
    print(f"🏛️ APEX-DNA v19.0 Dual-Mode 16-Expert Relay UP on http://{RELAY_HOST}:{RELAY_PORT} | TOR={USE_TOR} | CH={CHANNEL_ID}", flush=True)
    threading.Thread(target=q_loop, daemon=True).start()
    threading.Thread(target=poll_loop, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer((RELAY_HOST, RELAY_PORT), RelayHTTPHandler).serve_forever()

# [APEX_UPGRADE_PART2_V30]

# [APEX_UPGRADE_V32_DAY2]
