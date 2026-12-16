#!/usr/bin/env python3
"""
APEX-DNA v47.1 — Clean Channel Updates with Per-Channel Close-Pips Toggle
(show/hide exact win/loss pips on final trade close) + Separated Booking (احجز 🔥🔥)
& Securing (امن 🔥🔥) Alerts + Exact-Pips Developer DM.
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
_CH_STAGE_CD = {}    # (slot, trade_key, kind) -> ts
_PIPS_TXT_RE = re.compile(r"([+-]?\d+(?:\.\d+)?)\s*(?:نقطة|نقاط|pips|pip)\b", re.I)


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
                c.execute("INSERT OR IGNORE INTO v42_channel_prefs VALUES ('show_close_pips_public', '1')")
                c.execute("INSERT OR IGNORE INTO v42_channel_prefs VALUES ('show_close_pips_vip', '1')")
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


def is_close_pips_shown(slot: str = "public") -> bool:
    s = str(slot or "public").lower().strip()
    key = "show_close_pips_vip" if s == "vip" else "show_close_pips_public"
    try:
        with _conn() as c:
            row = c.execute("SELECT v FROM v42_channel_prefs WHERE k=?", (key,)).fetchone()
        return (str(row[0]) == "1") if row else True
    except Exception:
        return True


def toggle_close_pips(slot: str = "all") -> bool:
    """Toggle showing exact win/loss pips at trade close. Returns True if now SHOWN."""
    s = str(slot or "all").lower().strip()
    with _LOCK:
        with _conn() as c:
            if s in ("public", "vip"):
                key = f"show_close_pips_{s}"
                new_show = not is_close_pips_shown(s)
                nv = "1" if new_show else "0"
                c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES (?, ?)", (key, nv))
                c.commit()
                return new_show
            both_on = is_close_pips_shown("public") and is_close_pips_shown("vip")
            new_show = not both_on
            nv = "1" if new_show else "0"
            c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('show_close_pips_public', ?)", (nv,))
            c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('show_close_pips_vip', ?)", (nv,))
            c.commit()
            return new_show


# Backward-compatible hooks used by apex_pro_core.py button injector & callback router:
# True = hidden (🔴 مخفي), False = shown (🟢 شغّال)
def is_sl_hidden(slot: str = "public") -> bool:
    return not is_close_pips_shown(slot)


def are_any_sl_hidden() -> bool:
    return (not is_close_pips_shown("public")) or (not is_close_pips_shown("vip"))


def toggle_sl_hidden(slot: str = "all") -> bool:
    return not toggle_close_pips(slot)


def _dedup_channel_kind(slot: str, trade_key: str, kind: str) -> bool:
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
        if len(_CH_STAGE_CD) > 400:
            cut2 = now - 3600.0
            for k in list(_CH_STAGE_CD.keys()):
                if _CH_STAGE_CD[k] < cut2:
                    del _CH_STAGE_CD[k]
        if kind in ("BOOK", "SECURE"):
            cd_key = (s, trade_key, kind)
            if cd_key in _CH_STAGE_CD and (now - _CH_STAGE_CD[cd_key]) < 180.0:
                return False
            _CH_STAGE_CD[cd_key] = now
            return True
        okey = (s, trade_key, kind)
        if okey in _CH_SENT_ONCE and (now - _CH_SENT_ONCE[okey]) < 21600.0:
            return False
        _CH_SENT_ONCE[okey] = now
        return True


def _is_protected_message(t: str) -> bool:
    if t.count("\n") >= 2 and len(re.findall(r"[0-9]{4}\.[0-9]{1,2}", t)) >= 3:
        return True
    if any(k in t for k in ("صفقة تجريبية", "فحص صفقة", "اختبار النشر", "TEST SIGNAL", "(تجريبية)")):
        return True
    if (
        ("نقطة الدخول" in t and ("SL" in t or "TP" in t or "وقف الخسارة" in t or "الستوب" in t or "هدف" in t))
        or ("GOLD BUY" in t and ("TP" in t or "هدف" in t))
        or ("GOLD SELL" in t and ("TP" in t or "هدف" in t))
        or (("BUY" in t or "SELL" in t) and ("SL" in t or "TP" in t or "الدخول:" in t or "نقطة الدخول" in t))
    ):
        return True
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


_SKIP_STAGES = {"REENTRY_VETOED"}
_REENTRY_STAGES = {"REENTRY_FILLED", "REENTRY_ACTIVE", "REENTRY_HIT", "REENTRY", "REENTRY_TRIGGERED"}
_BOOK_STAGES = {
    "DYNAMIC_BOOK",
    "TP1_BOOK",
    "TP2_BOOK",
    "PARTIAL_BOOK",
    "PROFIT_BOOK",
    "CLOSE_ADD_KEEP_ENTRY",
}
_SECURE_STAGES = {
    "QUICK_PROFIT",
    "EARLY_SECURE",
    "BE_SECURE",
    "BE_MOVED",
    "SECURE",
    "SECURE_BE",
    "SMART_SECURE",
    "PROFIT_LOCK",
    "BE_LOCK",
    "DYNAMIC_SECURE",
    "TRAIL_SL",
    "TRAIL_UPDATE",
    "TRAILING",
    "REENTRY_PROFIT",
    "CLOSE_ENTRY_KEEP_ADD",
}
_SL_STAGES = {"SL_HIT", "EARLY_LOSS_CUT", "LOSS_EXIT"}
_FINAL_STAGES = {
    "SL_HIT",
    "TP1_HIT",
    "TP2_HIT",
    "TP3_HIT",
    "TP1",
    "TP2",
    "TP3",
    "TIME_EXIT",
    "BE_HIT",
    "BE",
    "TRAIL_HIT",
    "TRAIL_STOP",
    "PROFIT_GUARD_EXIT",
    "EARLY_LOSS_CUT",
    "REENTRY_PROFIT_EXIT",
    "EXIT_ALL_REENTRY_PROFIT",
    "MANUAL_CLOSE",
    "CLOSE",
    "FORCE_CLOSE",
    "EMERGENCY_CLOSE",
}


def _extract_pips(ev, text: str = ""):
    if isinstance(ev, dict):
        for pk in ("pnl_pips", "total_pips", "net_pips", "pips_total", "pips"):
            if ev.get(pk) is not None:
                try:
                    return int(round(float(ev[pk])))
                except Exception:
                    pass
        if ev.get("pnl_usd") is not None:
            try:
                return int(round(float(ev["pnl_usd"]) * 10.0))
            except Exception:
                pass
        try:
            side_u = str(ev.get("side") or "").upper()
            entry = float(ev.get("entry") or ev.get("entry_price") or ev.get("avg_entry") or 0.0)
            px = float(ev.get("exit_price") or ev.get("price") or ev.get("close_price") or 0.0)
            if entry > 0 and px > 0 and side_u in ("BUY", "SELL"):
                diff = (px - entry) if side_u == "BUY" else (entry - px)
                return int(round(diff * 10.0))
        except Exception:
            pass
    if isinstance(text, str) and text:
        m = _PIPS_TXT_RE.search(text)
        if m:
            try:
                return int(round(float(m.group(1))))
            except Exception:
                pass
    return None


def _format_channel_outcome(kind: str, base_txt: str, show_pips: bool, pips):
    if not show_pips:
        return base_txt
    if kind == "PROFIT_CLOSE":
        if pips is not None and abs(pips) > 0:
            return f"💰 تم إغلاق الصفقة على ربح (+{abs(pips)} نقطة) ✅"
        return base_txt
    if kind == "SL":
        if pips is not None and abs(pips) > 0:
            return f"⛔️ ستوب معوضة إن شاء الله (-{abs(pips)} نقطة)"
        return base_txt
    if kind == "BE_CLOSE":
        if pips is not None and pips > 0:
            return f"🛡️ تم الخروج على تأمين الدخول بربح (+{abs(pips)} نقطة) ✅"
        return "🛡️ تم الخروج على تأمين الدخول (0 نقطة) ✅"
    if kind == "TP1":
        if pips is not None and abs(pips) > 0:
            return f"🎯 تم ضرب الهدف الأول (+{abs(pips)} نقطة) 🔥🔥"
        return base_txt
    if kind == "TP2":
        if pips is not None and abs(pips) > 0:
            return f"🎯 تم ضرب الهدف الثاني (+{abs(pips)} نقطة) 🔥🔥"
        return base_txt
    if kind == "TP3":
        if pips is not None and abs(pips) > 0:
            return f"🎯 تم ضرب الهدف الثالث (+{abs(pips)} نقطة) 🔥🔥"
        return base_txt
    return base_txt


def _classify_from_event(ev: dict):
    if not isinstance(ev, dict):
        return None
    if str(ev.get("type") or "").upper() != "TRADE_UPDATE":
        return None
    st = str(ev.get("stage") or ev.get("status") or "").upper().strip()
    if not st:
        return None

    pips = _extract_pips(ev)
    raw_r = ev.get("pnl_r") if ev.get("pnl_r") is not None else ev.get("total_r")
    pnl_r = float(raw_r) if raw_r is not None else None

    if st in _SKIP_STAGES:
        return ("SKIP", None)
    if st in _REENTRY_STAGES:
        return ("REENTRY", "تفعل التعزيز 🔥🔥")
    if st in _BOOK_STAGES:
        return ("BOOK", "احجز 🔥🔥")
    if st in _SECURE_STAGES:
        return ("SECURE", "امن 🔥🔥")
    if st in _SL_STAGES:
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    if st in ("TP3_HIT", "TP3"):
        return ("TP3", "🎯 تم ضرب الهدف الثالث 🔥🔥")
    if st in ("TP2_HIT", "TP2"):
        return ("TP2", "🎯 تم ضرب الهدف الثاني 🔥🔥")
    if st in ("TP1_HIT", "TP1"):
        return ("TP1", "🎯 تم ضرب الهدف الأول 🔥🔥")
    if st in ("BE_HIT", "BE"):
        return ("BE_CLOSE", "🛡️ تم الخروج على تأمين الدخول بربح ✅")
    if st in ("TRAIL_HIT", "TRAIL_STOP", "PROFIT_GUARD_EXIT", "REENTRY_PROFIT_EXIT", "EXIT_ALL_REENTRY_PROFIT"):
        if (pips is not None and pips < -1) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    if st in ("TIME_EXIT", "MANUAL_CLOSE", "CLOSE", "FORCE_CLOSE", "EMERGENCY_CLOSE"):
        if (pips is not None and pips < -1) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    if "BOOK" in st:
        return ("BOOK", "احجز 🔥🔥")
    if any(k in st for k in ("SECURE", "TRAIL", "LOCK", "BE_")):
        return ("SECURE", "امن 🔥🔥")
    if any(k in st for k in ("SL", "LOSS")):
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    if (pips is not None and pips < -1) or (pnl_r is not None and pnl_r < -0.05):
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")


def _classify_from_text(t: str):
    t_clean = (
        t.replace("بدون خسارة", "")
        .replace("بلا خسارة", "")
        .replace("صفر خسارة", "")
        .replace("دون خسارة", "")
    )
    if "إلغاء التعزيز" in t or "REENTRY_VETOED" in t:
        return ("SKIP", None)
    if any(k in t for k in ("خرجت بأمان", "خروج تأمين", "إغلاق آمن على نقطة التأمين")):
        return ("BE_CLOSE", "🛡️ تم الخروج على تأمين الدخول بربح ✅")
    has_book = any(k in t for k in ("احجز", "حجز أرباح", "حجز الأرباح", "حجز ذكي"))
    has_secure = any(
        k in t
        for k in (
            "تأمين", "أمن", "امن", "حرك الستوب", "رفع الستوب", "انقل الستوب",
            "تحديث الستوب", "أبقِ التعزيز", "ابقي التعزيز", "استمر أو خروج", "تتبع متحرك",
        )
    )
    if has_book:
        return ("BOOK", "احجز 🔥🔥")
    if has_secure:
        return ("SECURE", "امن 🔥🔥")
    if any(k in t for k in ("الهدف الثالث", "الهدف 3", "TP3")):
        return ("TP3", "🎯 تم ضرب الهدف الثالث 🔥🔥")
    if any(k in t for k in ("الهدف الثاني", "الهدف 2", "TP2")):
        return ("TP2", "🎯 تم ضرب الهدف الثاني 🔥🔥")
    if any(k in t for k in ("الهدف الأول", "الهدف 1", "TP1", "هدف 1")):
        return ("TP1", "🎯 تم ضرب الهدف الأول 🔥🔥")
    if ("ربح" not in t) and any(k in t for k in ("تفعل التعزيز", "تفعيل التعزيز", "دخول التعزيز", "موافقة الخبراء على التعزيز")):
        return ("REENTRY", "تفعل التعزيز 🔥🔥")
    is_real_sl = (
        any(k in t_clean for k in ("معوضة", "ضرب الستوب", "SL_HIT", "EARLY_LOSS_CUT"))
        or ("⛔" in t_clean and ("ستوب" in t_clean or "خسارة" in t_clean))
        or (bool(re.search(r"-\d+(?:\.\d+)?\s*(?:نقطة|pips)", t_clean, re.I)) and ("ربح +" not in t_clean))
    )
    if is_real_sl:
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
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
    if isinstance(ctx_ev, dict) and str(ctx_ev.get("type") or "").upper() in ("SIGNAL_OPEN", "TRADE_OPEN"):
        return text, False
    classified = _classify_from_event(ctx_ev) or _classify_from_text(t)
    if not classified:
        return text, False
    kind, base_txt = classified
    if kind == "SKIP" or base_txt is None:
        return None, True
    pips = _extract_pips(ctx_ev, t)
    out_txt = _format_channel_outcome(kind, base_txt, is_close_pips_shown(slot), pips)
    tkey = ""
    if isinstance(ctx_ev, dict) and ctx_ev.get("trade_uid"):
        tkey = f"uid:{ctx_ev['trade_uid']}"
    elif reply_id:
        tkey = f"rep:{reply_id}"
    if tkey and (not _dedup_channel_kind(slot, tkey, kind)):
        return None, True
    return out_txt, True


def format_dev_trade_dm(ev: dict) -> str:
    if not isinstance(ev, dict) or ev.get("is_training"):
        return ""
    if str(ev.get("type") or "").upper() != "TRADE_UPDATE":
        return ""
    tuid = str(ev.get("trade_uid") or "")
    stage = str(ev.get("stage") or "").upper()
    if stage in _SKIP_STAGES:
        return ""
    side_u = str(ev.get("side") or "").upper()
    side_ar = "🟢 شراء" if side_u == "BUY" else ("🔴 بيع" if side_u == "SELL" else side_u)
    entry = float(ev.get("entry") or ev.get("entry_price") or ev.get("avg_entry") or 0.0)
    px = float(ev.get("exit_price") or ev.get("price") or ev.get("close_price") or 0.0)
    new_sl = float(ev.get("new_sl") or ev.get("sl") or 0.0)
    raw_pips = _extract_pips(ev)
    pips = int(raw_pips) if raw_pips is not None else 0
    raw_r = ev.get("pnl_r") if ev.get("pnl_r") is not None else ev.get("total_r")
    pnl_r = float(raw_r or 0.0)
    is_final = bool(ev.get("is_final") or ev.get("closed") or (stage in _FINAL_STAGES))

    if is_final:
        entry_line = f"• الدخول: <code>{entry:.2f}</code> ➔ الإغلاق: <code>{px:.2f}</code>\n" if entry > 0 else f"• سعر الإغلاق: <code>{px:.2f}</code>\n"
        if pips > 0 or pnl_r > 0.03:
            return (
                f"✅ <b>نتيجة الصفقة (#{html.escape(tuid)}) — ربح:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة ربحت: +{abs(pips)} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
                f"{entry_line}"
                f"• الحالة: <code>{html.escape(stage)}</code></blockquote>"
            )
        if pips < 0 or pnl_r < -0.03:
            return (
                f"⛔️ <b>نتيجة الصفقة (#{html.escape(tuid)}) — خسارة:</b>\n"
                f"<blockquote>• الاتجاه: {side_ar}\n"
                f"• <b>الصفقة خسرت: -{abs(pips)} نقطة</b> (<code>{pnl_r:+.2f}R</code>)\n"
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
            f"💰 <b>حجز أرباح (#{html.escape(tuid)}):</b>\n"
            f"<blockquote>• الاتجاه: {side_ar} | السعر: <code>{px:.2f}</code>{sl_part}\n"
            f"• الربح الحالي: <b>{pips:+d} نقطة</b></blockquote>"
        )
    if stage in _SECURE_STAGES:
        sl_part = f" | التأمين: <code>{new_sl:.2f}</code>" if new_sl > 0 else ""
        return (
            f"🛡️ <b>تأمين الصفقة (#{html.escape(tuid)}):</b>\n"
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
        key, ttl, persist = f"FINAL:{tuid}", 86400.0, True
    elif stage in _REENTRY_STAGES:
        key, ttl, persist = f"REENTRY:{tuid}", 21600.0, True
    elif stage in _BOOK_STAGES:
        key, ttl, persist = f"BOOK:{tuid}", 180.0, False
    else:
        key, ttl, persist = f"SECURE:{tuid}", 180.0, False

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
