#!/usr/bin/env python3
"""
APEX-DNA v42.1 — Stage-Accurate Number-Free Channel Updates, Per-Trade Deduplication,
Stop-Loss Visibility Toggle & Exact-Points Developer DM Reports.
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
_TLS = threading.local()
_DM_DEDUP = {}
_CH_SENT_ONCE = {}   # (slot, trade_key, kind) -> ts
_CH_BOOK_CD = {}     # (slot, trade_key) -> ts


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
                c.execute("CREATE TABLE IF NOT EXISTS v42_sent_dm (k TEXT PRIMARY KEY, ts REAL)")
                c.commit()
    except Exception:
        pass


init_v42_db()


def set_event_ctx(ev) -> None:
    _TLS.ev = ev if isinstance(ev, dict) else None


def get_event_ctx():
    return getattr(_TLS, "ev", None)


def set_in_channel_send(flag: bool) -> None:
    _TLS.in_ch_send = bool(flag)


def is_in_channel_send() -> bool:
    return bool(getattr(_TLS, "in_ch_send", False))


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


def _dedup_channel_kind(slot: str, trade_key: str, kind: str) -> bool:
    """Return True if allowed to send, False if duplicate/rate-limited."""
    if not trade_key:
        return True
    now = time.time()
    s = str(slot or "public").lower()
    with _LOCK:
        if len(_CH_SENT_ONCE) > 500:
            cut = now - 21600.0
            for k in list(_CH_SENT_ONCE.keys()):
                if _CH_SENT_ONCE[k] < cut:
                    del _CH_SENT_ONCE[k]
        if len(_CH_BOOK_CD) > 300:
            cut2 = now - 3600.0
            for k in list(_CH_BOOK_CD.keys()):
                if _CH_BOOK_CD[k] < cut2:
                    del _CH_BOOK_CD[k]

        if kind == "BOOK":
            bkey = (s, trade_key)
            if bkey in _CH_BOOK_CD and (now - _CH_BOOK_CD[bkey]) < 180.0:
                return False
            _CH_BOOK_CD[bkey] = now
            return True

        # Strictly ONCE per trade per channel for REENTRY, SL, TP1/2/3, BE_CLOSE, PROFIT_CLOSE
        okey = (s, trade_key, kind)
        if okey in _CH_SENT_ONCE and (now - _CH_SENT_ONCE[okey]) < 21600.0:
            return False
        _CH_SENT_ONCE[okey] = now
        return True


def _is_protected_message(t: str) -> bool:
    # [V43_1_AR_SIG_PROTECT]
    if t.count(chr(10)) >= 2 and len(re.findall(r"[0-9]{4}[.][0-9]{1,2}", t)) >= 3:
        return True
    if any(k in t for k in ("صفقة تجريبية","فحص صفقة","اختبار النشر","TEST SIGNAL")):
        return True
    # 1) Initial trade signal card -> MUST keep all numbers
    if (
        ("نقطة الدخول" in t and ("SL" in t or "TP" in t or "وقف الخسارة" in t))
        or ("GOLD BUY" in t and "TP" in t)
        or ("GOLD SELL" in t and "TP" in t)
        or (("BUY" in t or "SELL" in t) and ("SL" in t or "TP" in t or "نقطة الدخول" in t))
    ):
        return True
    # 2) Periodic / closing day reports -> MUST keep all numbers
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
            "ختام يومنا",
            "صفقات رابحة",
        )
    ):
        return True
    return False


_REENTRY_STAGES = {"REENTRY_ACTIVE", "REENTRY_HIT", "REENTRY", "REENTRY_TRIGGERED"}
_BOOK_STAGES = {
    "EARLY_SECURE",
    "SECURE_BE",
    "PROFIT_LOCK",
    "BE_LOCK",
    "SMART_SECURE",
    "QUICK_PROFIT",
    "BE_SECURE",
    "BE_MOVED",
    "SECURE",
    "DYNAMIC_SECURE",
    "TRAIL_SL",
    "TRAIL_UPDATE",
    "TRAILING",
    "TP1_BOOK",
    "TP2_BOOK",
    "PARTIAL_BOOK",
    "REENTRY_PROFIT",
    "CLOSE_ENTRY_KEEP_ADD",
    "CLOSE_ADD_KEEP_ENTRY",
    "PROFIT_BOOK",
}
_SL_STAGES = {"SL_HIT", "EARLY_LOSS_CUT", "LOSS_EXIT"}


def _classify_from_event(ev: dict):
    """Exact classification using the engine event stage (zero text guesswork)."""
    if not isinstance(ev, dict):
        return None
    if str(ev.get("type") or "").upper() != "TRADE_UPDATE":
        return None
    st = str(ev.get("stage") or "").upper().strip()
    if not st:
        return None

    raw_pips = ev.get("total_pips") if ev.get("total_pips") is not None else ev.get("pips")
    pips = float(raw_pips) if raw_pips is not None else None
    raw_r = ev.get("total_r") if ev.get("total_r") is not None else ev.get("pnl_r")
    pnl_r = float(raw_r) if raw_r is not None else None

    if st in _REENTRY_STAGES:
        return ("REENTRY", "تفعل التعزيز 🔥🔥")
    if st in _BOOK_STAGES:
        return ("BOOK", "احجز وامن 🔥🔥")
    if st in _SL_STAGES:
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    if st in ("TP3_HIT", "TP3"):
        return ("TP3", "🎯 تم ضرب الهدف الثالث 🔥🔥")
    if st in ("TP2_HIT", "TP2"):
        return ("TP2", "🎯 تم ضرب الهدف الثاني 🔥🔥")
    if st in ("TP1_HIT", "TP1"):
        return ("TP1", "🎯 تم ضرب الهدف الأول 🔥🔥")
    if st == "BE_HIT":
        return ("BE_CLOSE", "🛡️ تم الخروج على تأمين الدخول بربح ✅")
    if st in ("PROFIT_GUARD_EXIT", "EXIT_ALL_REENTRY_PROFIT", "TRAIL_STOP"):
        if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    if st in ("TIME_EXIT", "MANUAL_CLOSE", "FORCE_CLOSE", "EMERGENCY_CLOSE"):
        if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    # Catch-all for any future/custom TRADE_UPDATE stage so numbers NEVER leak to channels
    if any(k in st for k in ("SECURE", "BOOK", "TRAIL", "LOCK", "BE_")):
        return ("BOOK", "احجز وامن 🔥🔥")
    if any(k in st for k in ("SL", "LOSS")):
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")


def _classify_from_text(t: str):
    """Safe fallback classifier when event stage is unavailable."""
    # Strip misleading neutral phrases BEFORE checking for SL
    t_clean = (
        t.replace("بدون خسارة", "")
        .replace("بلا خسارة", "")
        .replace("صفر خسارة", "")
        .replace("دون خسارة", "")
    )

    # 1) Final breakeven safe exit
    if any(k in t for k in ("خرجت بأمان", "خروج تأمين", "تأمين الدخول")):
        return ("BE_CLOSE", "🛡️ تم الخروج على تأمين الدخول بربح ✅")

    # 2) Final TP hits (only if not an instruction to 'احجز وامن' mid-trade)
    has_book_cmd = any(k in t for k in ("احجز", "أمن", "امن", "حرك الستوب", "رفع الستوب", "انقل الستوب", "تحديث الستوب", "أبقِ التعزيز", "ابقي التعزيز", "استمر أو خروج"))
    if not has_book_cmd:
        if any(k in t for k in ("الهدف الثالث", "الهدف 3", "TP3")):
            return ("TP3", "🎯 تم ضرب الهدف الثالث 🔥🔥")
        if any(k in t for k in ("الهدف الثاني", "الهدف 2", "TP2")):
            return ("TP2", "🎯 تم ضرب الهدف الثاني 🔥🔥")
        if any(k in t for k in ("الهدف الأول", "الهدف 1", "TP1", "هدف 1")):
            return ("TP1", "🎯 تم ضرب الهدف الأول 🔥🔥")

    # 3) Book & Secure / Trailing Stop move (checked BEFORE Stop-Loss!)
    if has_book_cmd or any(k in t for k in ("تأمين", "حجز")):
        return ("BOOK", "احجز وامن 🔥🔥")

    # 4) Re-entry activated ONLY (not 'أبقِ التعزيز' or profit mentions)
    if ("ربح" not in t) and any(k in t for k in ("تفعل التعزيز", "تفعيل التعزيز", "دخول التعزيز")):
        return ("REENTRY", "تفعل التعزيز 🔥🔥")

    # 5) Genuine Stop-Loss ONLY
    is_real_sl = (
        any(k in t_clean for k in ("معوضة", "ضرب الستوب", "SL_HIT", "EARLY_LOSS_CUT"))
        or ("⛔" in t_clean and ("ستوب" in t_clean or "خسارة" in t_clean))
        or (bool(re.search(r"-\d+(?:\.\d+)?\s*نقطة", t_clean)) and ("ربح +" not in t_clean))
    )
    if is_real_sl:
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")

    # 6) Generic profit close
    if any(k in t for k in ("ربح", "أرباح", "إغلاق")):
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")

    return None


def transform_channel_text(text: str, slot: str = "public", ev: dict = None, reply_id=None):
    if not isinstance(text, str) or not text.strip():
        return text, False

    t = text.strip()
    if _is_protected_message(t):
        return text, False

    ctx_ev = ev if isinstance(ev, dict) else get_event_ctx()
    if isinstance(ctx_ev, dict) and str(ctx_ev.get('type') or '').upper() == 'SIGNAL_OPEN':
        return text, False
    classified = _classify_from_event(ctx_ev) or _classify_from_text(t)
    if not classified:
        return text, False

    kind, out_txt = classified

    # Hide Stop-Loss if user toggled SL off for this channel
    if kind == "SL" and is_sl_hidden(slot):
        return None, True

    # Build stable trade key for per-trade deduplication
    tkey = ""
    if isinstance(ctx_ev, dict) and ctx_ev.get("trade_uid"):
        tkey = f"uid:{ctx_ev['trade_uid']}"
    elif reply_id:
        tkey = f"rep:{reply_id}"

    if tkey and (not _dedup_channel_kind(slot, tkey, kind)):
        return None, True

    return out_txt, True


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
    if not isinstance(ev, dict) or ev.get("is_training"):
        return ""
    if str(ev.get("type") or "").upper() != "TRADE_UPDATE":
        return ""

    tuid = str(ev.get("trade_uid") or "")
    stage = str(ev.get("stage") or "").upper()
    side_u = str(ev.get("side") or "").upper()
    side_ar = "🟢 شراء" if side_u == "BUY" else ("🔴 بيع" if side_u == "SELL" else side_u)

    entry = float(ev.get("entry") or ev.get("entry_price") or ev.get("avg_entry") or 0.0)
    px = float(ev.get("exit_price") or ev.get("price") or ev.get("close_price") or 0.0)
    new_sl = float(ev.get("new_sl") or ev.get("sl") or 0.0)

    raw_pips = None
    for pk in ("total_pips", "net_pips", "pips_total", "pips"):
        if ev.get(pk) is not None:
            raw_pips = ev.get(pk)
            break

    if raw_pips is not None:
        pips = int(round(float(raw_pips)))
    else:
        m_p = re.search(r"([+-]?\d+(?:\.\d+)?)\s*نقطة", str(ev.get("text") or ev.get("msg") or ev.get("reason") or ""))
        if m_p:
            pips = int(round(float(m_p.group(1))))
        elif entry > 0 and px > 0 and side_u in ("BUY", "SELL"):
            diff = (px - entry) if side_u == "BUY" else (entry - px)
            pips = int(round(diff * 10.0))
        else:
            pips = 0

    raw_r = ev.get("total_r") if ev.get("total_r") is not None else ev.get("pnl_r")
    pnl_r = float(raw_r or 0.0)

    is_final = bool(ev.get("is_final") or ev.get("closed") or (stage in _FINAL_STAGES))

    if is_final:
        entry_line = f"• الدخول: <code>{entry:.2f}</code> ➔ الإغلاق: <code>{px:.2f}</code>\n" if entry > 0 else f"• سعر الإغلاق: <code>{px:.2f}</code>\n"
        if pips > 0:
            return (
                f"✅ <b>نتيجة الصفقة (#{html.escape(tuid)}) — ربح:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة ربحت: +{pips} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
                f"{entry_line}"
                f"• الحالة: <code>{html.escape(stage)}</code></blockquote>"
            )
        if pips < 0:
            return (
                f"⛔️ <b>نتيجة الصفقة (#{html.escape(tuid)}) — خسارة:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة خسرت: {pips} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
                f"{entry_line}"
                f"• السبب: <code>{html.escape(stage)}</code> (مسجّلة للتعلّم 🧠)</blockquote>"
            )
        return (
            f"🛡️ <b>نتيجة الصفقة (#{html.escape(tuid)}) — تعادل:</b>\n"
            f"<blockquote>• الاتجاه: {side_ar}\n"
            f"• <b>الصفقة أُغلقت على 0 نقطة</b> (<code>{px:.2f}</code>)</blockquote>"
        )

    if stage in _REENTRY_STAGES:
        return (
            f"🔥 <b>تفعل التعزيز (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | سعر التعزيز: <code>{px:.2f}</code></blockquote>"
        )
    if stage in _BOOK_STAGES:
        sl_part = f" | التأمين: <code>{new_sl:.2f}</code>" if new_sl > 0 else ""
        return (
            f"🛡️ <b>حجز وتأمين (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | السعر: <code>{px:.2f}</code>{sl_part}\n"
            f"• الربح الحالي: <b>{pips:+d} نقطة</b></blockquote>"
        )
    return ""


def should_send_dev_dm(ev: dict) -> bool:
    if not isinstance(ev, dict):
        return False
    tuid = str(ev.get("trade_uid") or "").strip()
    stage = str(ev.get("stage") or "").upper().strip()
    if not tuid:
        tuid = f"{ev.get('side', '')}:{ev.get('price', '')}"

    is_final = bool(ev.get("is_final") or ev.get("closed") or (stage in _FINAL_STAGES))
    if is_final:
        key = f"FINAL:{tuid}"
        ttl = 86400.0
        persist = True
    elif stage in _REENTRY_STAGES:
        key = f"REENTRY:{tuid}"
        ttl = 21600.0
        persist = True
    else:
        key = f"BOOK:{tuid}"
        ttl = 180.0
        persist = False

    now = time.time()
    with _LOCK:
        if len(_DM_DEDUP) > 400:
            cutoff = now - 86400.0
            for k in list(_DM_DEDUP.keys()):
                if _DM_DEDUP[k] < cutoff:
                    del _DM_DEDUP[k]
        if key in _DM_DEDUP and (now - _DM_DEDUP[key]) < ttl:
            return False

        if persist:
            try:
                with _conn() as c:
                    c.execute("CREATE TABLE IF NOT EXISTS v42_sent_dm (k TEXT PRIMARY KEY, ts REAL)")
                    row = c.execute("SELECT ts FROM v42_sent_dm WHERE k=?", (key,)).fetchone()
                    if row and (now - float(row[0] or 0.0)) < ttl:
                        _DM_DEDUP[key] = float(row[0])
                        return False
                    c.execute("INSERT OR REPLACE INTO v42_sent_dm (k, ts) VALUES (?, ?)", (key, now))
                    c.execute("DELETE FROM v42_sent_dm WHERE ts < ?", (now - 172800.0,))
                    c.commit()
            except Exception:
                pass

        _DM_DEDUP[key] = now
    return True


# [APEX_FIX_V43_FULL_SIGNAL_REPAIR]
