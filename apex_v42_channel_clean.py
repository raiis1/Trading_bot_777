#!/usr/bin/env python3
"""
APEX-DNA v42.0 — Number-Free Channel Trade Updates, Stop-Loss Channel Visibility Toggle,
and Exact-Points Private Developer Trade Reports.
"""
import html
import pathlib
import re
import sqlite3
import threading
import time

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
OMEGA_DB = BOT_DIR / "data" / "apex_omega.db"
OMEGA_DB.parent.mkdir(parents=True, exist_ok=True)

_LOCK = threading.RLock()
_DM_DEDUP = {}


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(str(OMEGA_DB), timeout=6)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass
    return c


def init_v42_db() -> None:
    try:
        with _LOCK:
            with _conn() as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS v42_channel_prefs ("
                    "k TEXT PRIMARY KEY, v TEXT NOT NULL)"
                )
                c.execute("INSERT OR IGNORE INTO v42_channel_prefs VALUES ('hide_sl_public', '0')")
                c.execute("INSERT OR IGNORE INTO v42_channel_prefs VALUES ('hide_sl_vip', '0')")
                c.commit()
    except Exception:
        pass


init_v42_db()


def is_sl_hidden(slot: str = "public") -> bool:
    s = str(slot or "public").lower().strip()
    key = "hide_sl_vip" if s == "vip" else "hide_sl_public"
    try:
        with _conn() as c:
            row = c.execute("SELECT v FROM v42_channel_prefs WHERE k=?", (key,)).fetchone()
        return (str(row[0]) == "1") if row else False
    except Exception:
        return False


def are_any_sl_hidden() -> bool:
    return is_sl_hidden("public") or is_sl_hidden("vip")


def toggle_sl_hidden(slot: str = "all") -> bool:
    s = str(slot or "all").lower().strip()
    with _LOCK:
        with _conn() as c:
            if s in ("public", "vip"):
                key = f"hide_sl_{s}"
                cur = is_sl_hidden(s)
                nv = "0" if cur else "1"
                c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES (?, ?)", (key, nv))
                c.commit()
                return nv == "1"
            else:
                new_hide = not are_any_sl_hidden()
                nv = "1" if new_hide else "0"
                c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('hide_sl_public', ?)", (nv,))
                c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('hide_sl_vip', ?)", (nv,))
                c.commit()
                return new_hide


def transform_channel_text(text: str, slot: str = "public"):
    """
    Keep numbers ONLY on initial signals and periodic reports.
    All trade updates in channels become clean, number-free Arabic phrases:
      - Re-entry: 'تفعل التعزيز 🔥🔥'
      - Book/Secure: 'احجز وامن 🔥🔥'
      - Stop Loss: '⛔️ ستوب معوضة إن شاء الله' (or None if hidden)
      - Profit/TP: clean profit text with zero price/pip numbers
    """
    if not isinstance(text, str) or not text.strip():
        return text, False

    t = text.strip()

    # 1) Never alter initial trade signals (keep all entry, re-entry, TP1-3, SL numbers)
    if (
        ("نقطة الدخول" in t and ("SL" in t or "TP" in t or "وقف الخسارة" in t))
        or ("GOLD BUY" in t and "TP" in t)
        or ("GOLD SELL" in t and "TP" in t)
    ):
        return text, False

    # 2) Never alter periodic reports (Daily / Weekly / Monthly summaries)
    if any(
        k in t
        for k in (
            "التقرير اليومي",
            "التقرير الأسبوعي",
            "التقرير الشهري",
            "حصيلة اليوم",
            "حصيلة الأسبوع",
            "حصيلة الشهر",
            "إجمالي النقاط",
        )
    ):
        return text, False

    # 3) Stop-Loss / Loss Exit updates
    is_sl = any(k in t for k in ("ستوب", "معوضة", "SL_HIT", "EARLY_LOSS_CUT", "ضرب الستوب", "خسارة"))
    if (not is_sl) and re.search(r"-\d+(?:\.\d+)?\s*نقطة", t):
        is_sl = True

    if is_sl:
        if is_sl_hidden(slot):
            return None, True
        return "⛔️ ستوب معوضة إن شاء الله", True

    # 4) Re-entry activated
    if any(k in t for k in ("التعزيز", "تفعيل التعزيز", "تفعل التعزيز", "REENTRY")):
        return "تفعل التعزيز 🔥🔥", True

    # 5) Booking & Securing (before final exit)
    is_final_exit = any(
        k in t
        for k in (
            "خرجت بأمان",
            "إغلاق",
            "تم ضرب الهدف",
            "TP1",
            "TP2",
            "TP3",
            "الهدف الأول",
            "الهدف الثاني",
            "الهدف الثالث",
        )
    )
    if (not is_final_exit) and any(k in t for k in ("احجز", "أمن", "امن", "تأمين", "حجز", "BE")):
        return "احجز وامن 🔥🔥", True

    # 6) Take-Profit / Safe Exit / Profit Close (zero numbers)
    if any(k in t for k in ("الهدف الثالث", "الهدف 3", "TP3")):
        return "🎯 تم ضرب الهدف الثالث 🔥🔥", True
    if any(k in t for k in ("الهدف الثاني", "الهدف 2", "TP2")):
        return "🎯 تم ضرب الهدف الثاني 🔥🔥", True
    if any(k in t for k in ("الهدف الأول", "الهدف 1", "TP1", "هدف 1")):
        return "🎯 تم ضرب الهدف الأول 🔥🔥", True
    if any(k in t for k in ("خرجت بأمان", "تأمين الدخول")):
        return "🛡️ تم الخروج على تأمين الدخول بربح ✅", True
    if any(k in t for k in ("ربح", "إغلاق", "أرباح")):
        return "💰 تم إغلاق الصفقة على ربح ✅", True

    return text, False


# =====================================================================
# PRIVATE DEVELOPER DM FORMATTER (EXACT PIPS & PRICES)
# =====================================================================

_FINAL_STAGES = {
    "SL_HIT",
    "TP1_HIT",
    "TP2_HIT",
    "TP3_HIT",
    "TIME_EXIT",
    "BE_HIT",
    "PROFIT_GUARD_EXIT",
    "EARLY_LOSS_CUT",
    "EXIT_ALL_REENTRY_PROFIT",
    "TRAIL_STOP",
    "MANUAL_CLOSE",
}


def format_dev_trade_dm(ev: dict) -> str:
    if not isinstance(ev, dict):
        return ""
    if ev.get("is_training"):
        return ""
    et = str(ev.get("type") or "").upper()
    if et != "TRADE_UPDATE":
        return ""

    tuid = str(ev.get("trade_uid") or "")
    stage = str(ev.get("stage") or "").upper()
    side_u = str(ev.get("side") or "").upper()
    side_ar = "🟢 شراء" if side_u == "BUY" else ("🔴 بيع" if side_u == "SELL" else side_u)

    entry = float(ev.get("entry") or 0.0)
    px = float(ev.get("exit_price") or ev.get("price") or 0.0)
    new_sl = float(ev.get("new_sl") or ev.get("sl") or 0.0)

    raw_pips = ev.get("total_pips") if ev.get("total_pips") is not None else ev.get("pips")
    if raw_pips is not None:
        pips = int(round(float(raw_pips)))
    elif entry > 0 and px > 0 and side_u in ("BUY", "SELL"):
        diff = (px - entry) if side_u == "BUY" else (entry - px)
        pips = int(round(diff * 10.0))
    else:
        pips = 0

    raw_r = ev.get("total_r") if ev.get("total_r") is not None else ev.get("pnl_r")
    pnl_r = float(raw_r or 0.0)

    is_final = bool(ev.get("is_final") or ev.get("closed") or (stage in _FINAL_STAGES))

    if is_final:
        if pips > 0:
            return (
                f"✅ <b>نتيجة الصفقة (#{html.escape(tuid)}) — ربح:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة ربحت: +{pips} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
                f"• الدخول: <code>{entry:.2f}</code> ➔ الإغلاق: <code>{px:.2f}</code>\n"
                f"• الحالة: <code>{html.escape(stage)}</code></blockquote>"
            )
        if pips < 0:
            return (
                f"⛔️ <b>نتيجة الصفقة (#{html.escape(tuid)}) — خسارة:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة خسرت: {pips} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
                f"• الدخول: <code>{entry:.2f}</code> ➔ الإغلاق: <code>{px:.2f}</code>\n"
                f"• السبب: <code>{html.escape(stage)}</code> (مسجّلة للتعلّم 🧠)</blockquote>"
            )
        return (
            f"🛡️ <b>نتيجة الصفقة (#{html.escape(tuid)}) — تعادل:</b>\n"
            f"<blockquote>• الاتجاه: {side_ar}\n"
            f"• <b>الصفقة أُغلقت على 0 نقطة</b> (<code>{px:.2f}</code>)</blockquote>"
        )

    if stage in ("REENTRY_ACTIVE", "REENTRY"):
        return (
            f"🔥 <b>تفعل التعزيز (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | سعر التعزيز: <code>{px:.2f}</code></blockquote>"
        )
    if stage in ("QUICK_PROFIT", "BE_SECURE", "DYNAMIC_SECURE", "SECURE"):
        sl_part = f" | التأمين: <code>{new_sl:.2f}</code>" if new_sl > 0 else ""
        return (
            f"🛡️ <b>حجز وتأمين (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | السعر: <code>{px:.2f}</code>{sl_part}\n"
            f"• الربح الحالي: <b>{pips:+d} نقطة</b></blockquote>"
        )
    if stage in ("TP1_BOOK", "TP2_BOOK"):
        return (
            f"🎯 <b>حجز هدف جزئي (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | السعر: <code>{px:.2f}</code> | الربح: <b>{pips:+d} نقطة</b></blockquote>"
        )
    return ""


def should_send_dev_dm(ev: dict) -> bool:
    if not isinstance(ev, dict):
        return False
    tuid = str(ev.get("trade_uid") or "")
    stage = str(ev.get("stage") or "").upper()
    key = f"{tuid}:{stage}"
    now = time.time()
    with _LOCK:
        if len(_DM_DEDUP) > 250:
            cutoff = now - 600.0
            for k in list(_DM_DEDUP.keys()):
                if _DM_DEDUP[k] < cutoff:
                    del _DM_DEDUP[k]
        if key in _DM_DEDUP and (now - _DM_DEDUP[key]) < 60.0:
            return False
        _DM_DEDUP[key] = now
    return True
