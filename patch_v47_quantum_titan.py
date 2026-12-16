#!/usr/bin/env python3
import datetime
import hashlib
import importlib
import pathlib
import py_compile
import re
import shutil
import sqlite3
import sys
import tempfile
import time

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
BACKUP_DIR = BOT_DIR / "backups" / ("v47_quantum_titan_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))


APEX_JOURNAL_CODE = r'''#!/usr/bin/env python3
"""
APEX-DNA v47.0 — Crash-Safe Trade Journal (JSONL Auto-Rotating) & Versioned Feature Store.
Pure Python / Low RAM for 24/7 Chromebook Linux.
"""
import json
import pathlib
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
DEFAULT_JOURNAL = BOT_DIR / "logs" / "trade_journal.jsonl"
DEFAULT_DB = BOT_DIR / "data" / "apex_v15.db"


class TradeJournal:
    """Append-only crash-safe trade lifecycle journal with automatic 1 MB rotation."""

    def __init__(self, path: pathlib.Path = DEFAULT_JOURNAL, max_bytes: int = 1048576) -> None:
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()

    def _rotate_if_needed(self) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                lines = self.path.read_text("utf-8", "ignore").splitlines()[-500:]
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
                tmp.replace(self.path)
        except Exception:
            pass

    def _append(self, rec: Dict[str, Any]) -> None:
        try:
            with self._lock:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                self._rotate_if_needed()
        except Exception:
            pass

    def log_send(self, oid: str, data: Dict[str, Any]) -> None:
        slim = {
            k: data.get(k)
            for k in ("side", "entry", "sl", "tp1", "strategy_id", "regime", "council_agree_pct")
            if k in data
        }
        self._append({"op": "SEND", "oid": str(oid), "data": slim, "ts": round(time.time(), 2)})

    def log_confirm(self, oid: str, broker_id: str = "LIVE_PAPER") -> None:
        self._append({"op": "CONFIRMED", "oid": str(oid), "broker_id": str(broker_id), "ts": round(time.time(), 2)})

    def log_close(self, oid: str, pnl_r: float, pnl_pips: int = 0, stage: str = "") -> None:
        self._append({
            "op": "CLOSE",
            "oid": str(oid),
            "pnl_r": round(float(pnl_r), 4),
            "pnl_pips": int(pnl_pips),
            "stage": str(stage),
            "ts": round(time.time(), 2),
        })

    def recover_unconfirmed(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        sent: Dict[str, Dict[str, Any]] = {}
        done = set()
        try:
            for ln in self.path.read_text("utf-8", "ignore").splitlines()[-1000:]:
                if not ln.strip():
                    continue
                try:
                    e = json.loads(ln)
                except Exception:
                    continue
                op = e.get("op")
                oid = str(e.get("oid") or "")
                if not oid:
                    continue
                if op == "SEND":
                    sent[oid] = e
                elif op in ("CONFIRMED", "CLOSE"):
                    done.add(oid)
        except Exception:
            return []
        return [ev for oid, ev in sent.items() if oid not in done]


class FeatureStore:
    """Versioned 16-feature trade snapshot store backed by SQLite WAL (bounded to 1,000 rows)."""

    VERSION = "v47_16f"
    N_FEATURES = 16

    def __init__(self, db_path: pathlib.Path = DEFAULT_DB) -> None:
        self.db_path = pathlib.Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._inserts = 0
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=8)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS feature_snapshots ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id TEXT, version TEXT, "
                "vec_json TEXT, regime TEXT, ts TEXT)"
            )
            c.commit()

    def snapshot(self, trade_id: str, vec: Any, regime: str) -> None:
        try:
            vlist = [round(float(x), 5) for x in (vec.tolist() if hasattr(vec, "tolist") else vec)]
            ts = datetime.now(timezone.utc).isoformat()
            with self._conn() as c:
                c.execute(
                    "INSERT INTO feature_snapshots (trade_id, version, vec_json, regime, ts) VALUES (?,?,?,?,?)",
                    (str(trade_id), self.VERSION, json.dumps(vlist), str(regime), ts),
                )
                self._inserts += 1
                if self._inserts % 50 == 0:
                    c.execute(
                        "DELETE FROM feature_snapshots WHERE id NOT IN "
                        "(SELECT id FROM feature_snapshots ORDER BY id DESC LIMIT 1000)"
                    )
                c.commit()
        except Exception:
            pass

    def replay(self, trade_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT version, vec_json, regime, ts FROM feature_snapshots WHERE trade_id=? ORDER BY id DESC LIMIT 1",
                    (str(trade_id),),
                ).fetchone()
            if not row:
                return None
            return {"version": row[0], "vec": json.loads(row[1]), "regime": row[2], "ts": row[3]}
        except Exception:
            return None
'''


V47_CHANNEL_CLEAN_CODE = r'''#!/usr/bin/env python3
"""
APEX-DNA v47.0 — Stage-Accurate Channel Cleaner with Separated Booking (احجز 🔥🔥)
& Securing (امن 🔥🔥) Messages, Independent Cooldowns & Exact-Pips Developer DM.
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
                nv = "0" if is_sl_hidden(s) else "1"
                c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES (?, ?)", (key, nv))
                c.commit()
                return nv == "1"
            new_hide = not are_any_sl_hidden()
            nv = "1" if new_hide else "0"
            c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('hide_sl_public', ?)", (nv,))
            c.execute("INSERT OR REPLACE INTO v42_channel_prefs VALUES ('hide_sl_vip', ?)", (nv,))
            c.commit()
            return new_hide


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
    "TIME_EXIT",
    "BE_HIT",
    "TRAIL_HIT",
    "TRAIL_STOP",
    "PROFIT_GUARD_EXIT",
    "EARLY_LOSS_CUT",
    "REENTRY_PROFIT_EXIT",
    "EXIT_ALL_REENTRY_PROFIT",
    "MANUAL_CLOSE",
    "FORCE_CLOSE",
    "EMERGENCY_CLOSE",
}


def _extract_pips(ev: dict):
    for pk in ("pnl_pips", "total_pips", "net_pips", "pips_total", "pips"):
        if ev.get(pk) is not None:
            try:
                return float(ev[pk])
            except Exception:
                pass
    return None


def _classify_from_event(ev: dict):
    if not isinstance(ev, dict):
        return None
    if str(ev.get("type") or "").upper() != "TRADE_UPDATE":
        return None
    st = str(ev.get("stage") or "").upper().strip()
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
    if st == "BE_HIT":
        return ("BE_CLOSE", "🛡️ تم الخروج على تأمين الدخول بربح ✅")
    if st in ("TRAIL_HIT", "TRAIL_STOP", "PROFIT_GUARD_EXIT", "REENTRY_PROFIT_EXIT", "EXIT_ALL_REENTRY_PROFIT"):
        if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    if st in ("TIME_EXIT", "MANUAL_CLOSE", "FORCE_CLOSE", "EMERGENCY_CLOSE"):
        if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
            return ("SL", "⛔️ ستوب معوضة إن شاء الله")
        return ("PROFIT_CLOSE", "💰 تم إغلاق الصفقة على ربح ✅")
    if "BOOK" in st:
        return ("BOOK", "احجز 🔥🔥")
    if any(k in st for k in ("SECURE", "TRAIL", "LOCK", "BE_")):
        return ("SECURE", "امن 🔥🔥")
    if any(k in st for k in ("SL", "LOSS")):
        return ("SL", "⛔️ ستوب معوضة إن شاء الله")
    if (pips is not None and pips < -1.0) or (pnl_r is not None and pnl_r < -0.05):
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
        or (bool(re.search(r"-\d+(?:\.\d+)?\s*(?:نقطة|pips)", t_clean)) and ("ربح +" not in t_clean))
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
    kind, out_txt = classified
    if kind == "SKIP" or out_txt is None:
        return None, True
    if kind == "SL" and is_sl_hidden(slot):
        return None, True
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
    if raw_pips is not None:
        pips = int(round(raw_pips))
    elif ev.get("pnl_usd") is not None:
        pips = int(round(float(ev["pnl_usd"]) * 10.0))
    elif entry > 0 and px > 0 and side_u in ("BUY", "SELL"):
        diff = (px - entry) if side_u == "BUY" else (entry - px)
        pips = int(round(diff * 10.0))
    else:
        pips = 0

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
'''


V47_BRAIN_ADDON = r'''
# [APEX_V47_QUANTUM_TITAN]
import collections as _v47_col
import math as _v47_math
import time as _v47_time
from datetime import timedelta as _v47_td


def _v47_wilder_rsi(c: np.ndarray, period: int = 7) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 50.0, dtype=np.float64)
    d = np.diff(c)
    g = np.where(d > 0, d, 0.0)
    l = np.where(d < 0, -d, 0.0)
    ag = np.zeros(n, dtype=np.float64)
    al = np.zeros(n, dtype=np.float64)
    ag[period] = float(np.mean(g[:period]))
    al[period] = float(np.mean(l[:period]))
    for i in range(period + 1, n):
        ag[i] = (ag[i - 1] * (period - 1) + g[i - 1]) / period
        al[i] = (al[i - 1] * (period - 1) + l[i - 1]) / period
    rs = ag / np.maximum(al, 1e-9)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi[:period] = 50.0
    return rsi


def _v47_wilder_atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 0.35, dtype=np.float64)
    pc = np.empty(n, dtype=np.float64)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.zeros(n, dtype=np.float64)
    out[period] = float(np.mean(tr[1:period + 1]))
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    out[:period] = out[period] if period < n else 0.35
    return out


_rsi = _v47_wilder_rsi
_atr = _v47_wilder_atr


def _v47_wilson_low(wins: int, trades: int, z: float = 1.96) -> float:
    if trades <= 0:
        return 0.0
    p = float(wins) / float(trades)
    n = float(trades)
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    margin = z * _v47_math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n) / denom
    return max(0.0, center - margin)


def calculate_kelly_fraction(genome: StrategyGenome, max_fraction: float = 0.018) -> float:
    if genome is None or int(getattr(genome, "trades", 0)) < 30:
        return 0.008
    p = max(0.01, min(0.99, genome.win_rate() / 100.0))
    avg_r = float(genome.expectancy())
    if avg_r <= 0.0:
        return 0.005
    b = (avg_r + (1.0 - p)) / p
    if b <= 0.0:
        return 0.005
    kelly = (p * b - (1.0 - p)) / b
    return round(max(0.005, min(kelly * 0.25, max_fraction)), 4)


class DriftDetector:
    """ADWIN-like statistical concept drift detector on live trade R-multiples."""

    def __init__(self, window_size: int = 50, delta: float = 0.002, min_gap_trades: int = 15) -> None:
        self.window = _v47_col.deque(maxlen=window_size)
        self.window_size = window_size
        self.delta = float(delta)
        self.min_gap_trades = int(min_gap_trades)
        self._since_last_drift = min_gap_trades
        self.drift_count = 0

    def update(self, r_multiple: float) -> bool:
        self.window.append(float(r_multiple))
        self._since_last_drift += 1
        if len(self.window) < 30 or self._since_last_drift < self.min_gap_trades:
            return False
        arr = np.array(self.window, dtype=np.float64)
        n = len(arr)
        log_term = _v47_math.log(2.0 / self.delta)
        for split in range(10, n - 10):
            left, right = arr[:split], arr[split:]
            nl, nr = len(left), len(right)
            pooled_var = max((float(left.var()) * nl + float(right.var()) * nr) / n, 1e-4)
            eps = _v47_math.sqrt(2.0 * pooled_var * (1.0 / nl + 1.0 / nr) * log_term)
            if abs(float(left.mean()) - float(right.mean())) > eps:
                self.window = _v47_col.deque(right.tolist(), maxlen=self.window_size)
                self._since_last_drift = 0
                self.drift_count += 1
                return True
        return False


class ShadowArena:
    """Zero-extra-API Shadow Outcome evaluator & proven-genome promoter (SQLite WAL, bounded 500 rows)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._last_reg: Dict[str, float] = {}
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=8)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS shadow_outcomes ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, genome_id TEXT, entry_price REAL, "
                "risk_usd REAL, side TEXT, regime TEXT, ts_generated REAL, "
                "ts_evaluated REAL DEFAULT 0, target_check_ts REAL, "
                "price_at_target REAL DEFAULT 0, hypothetical_r REAL DEFAULT 0, "
                "would_have_won INTEGER DEFAULT 0, evaluated INTEGER DEFAULT 0)"
            )
            c.commit()

    def register_shadow(self, plan: Dict[str, Any], check_after_sec: int = 1800) -> bool:
        gid = str(plan.get("strategy_id") or "")
        entry = float(plan.get("entry") or 0.0)
        sl = float(plan.get("sl") or 0.0)
        side = str(plan.get("side") or "").upper()
        if (not gid) or entry <= 0.0 or side not in ("BUY", "SELL"):
            return False
        now = _v47_time.time()
        if (now - self._last_reg.get(gid, 0.0)) < 900.0:
            return False
        self._last_reg[gid] = now
        if len(self._last_reg) > 120:
            self._last_reg.clear()
        risk = max(abs(entry - sl), 4.0)
        try:
            with self._conn() as c:
                c.execute(
                    "INSERT INTO shadow_outcomes (genome_id, entry_price, risk_usd, side, regime, ts_generated, target_check_ts) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (gid, entry, risk, side, str(plan.get("regime") or ""), now, now + float(check_after_sec)),
                )
                c.commit()
            return True
        except Exception:
            return False

    def evaluate_pending(self, cur_price: float) -> int:
        px = float(cur_price or 0.0)
        if px <= 1000.0:
            return 0
        now = _v47_time.time()
        n_done = 0
        try:
            with self._conn() as c:
                rows = c.execute(
                    "SELECT id, entry_price, risk_usd, side FROM shadow_outcomes WHERE evaluated=0 AND target_check_ts<=? LIMIT 60",
                    (now,),
                ).fetchall()
                for rid, ep, rk, sd in rows:
                    diff = (px - float(ep)) if sd == "BUY" else (float(ep) - px)
                    hr = round(diff / max(float(rk), 1.0), 3)
                    won = 1 if hr > 0.08 else 0
                    c.execute(
                        "UPDATE shadow_outcomes SET ts_evaluated=?, price_at_target=?, hypothetical_r=?, would_have_won=?, evaluated=1 WHERE id=?",
                        (now, round(px, 2), hr, won, rid),
                    )
                    n_done += 1
                if n_done > 0:
                    c.execute(
                        "DELETE FROM shadow_outcomes WHERE id NOT IN "
                        "(SELECT id FROM shadow_outcomes ORDER BY id DESC LIMIT 500)"
                    )
                    c.commit()
        except Exception:
            pass
        return n_done

    def promote_best(self, brain: "ApexDNABrain", min_shadow_trades: int = 15, min_win_rate: float = 0.55) -> List[str]:
        promoted = []
        try:
            with self._conn() as c:
                rows = c.execute(
                    "SELECT genome_id, COUNT(*), SUM(would_have_won), AVG(hypothetical_r) "
                    "FROM shadow_outcomes WHERE evaluated=1 GROUP BY genome_id HAVING COUNT(*)>=?",
                    (int(min_shadow_trades),),
                ).fetchall()
            for gid, cnt, wins, avg_r in rows:
                wr = float(wins or 0) / max(int(cnt), 1)
                if wr >= min_win_rate and float(avg_r or 0.0) > 0.0:
                    brain.mark_as_proven(str(gid))
                    promoted.append(str(gid))
        except Exception:
            pass
        return promoted


def _v47_patch_brain_classes() -> None:
    if getattr(ApexDNABrain, "_v47_patched", False):
        return

    # 1) StrategyGenome: backward-compatible in_use + Thompson exploration decay
    _orig_from_dict = StrategyGenome.from_dict
    def _v47_from_dict(cls, d: Dict[str, Any]) -> StrategyGenome:
        data = dict(d)
        data.setdefault("arabic_name", "")
        data.setdefault("session_r", {})
        data.pop("in_use", None)
        valid_keys = set(cls.__dataclass_fields__.keys())
        clean = {k: v for k, v in data.items() if k in valid_keys}
        g = cls(**clean)
        g.in_use = False
        return g
    StrategyGenome.from_dict = classmethod(_v47_from_dict)

    def _v47_to_dict(self) -> Dict[str, Any]:
        d = self.__dict__.copy()
        d.pop("in_use", None)
        return d
    StrategyGenome.to_dict = _v47_to_dict

    def _v47_thompson_sample(self, rng: np.random.Generator, decay: float = 0.995) -> float:
        if self.trades > 30 and decay < 1.0:
            self.alpha = round(max(self.alpha * decay, 2.0), 4)
            self.beta = round(max(self.beta * decay, 2.0), 4)
        return float(rng.beta(max(self.alpha, 0.5), max(self.beta, 0.5)))
    StrategyGenome.thompson_sample = _v47_thompson_sample

    # 2) ApexDNABrain: batch save + Wilson fitness + smart evolution + in_use protection + Kelly + counterfactuals
    def _v47_save_genomes_batch(self, genomes: List[StrategyGenome]) -> None:
        if not genomes:
            return
        with self._conn() as c:
            c.executemany(
                "INSERT OR REPLACE INTO genomes VALUES (?,?,?)",
                [(g.genome_id, g.regime, json.dumps(g.to_dict(), ensure_ascii=False)) for g in genomes],
            )
            c.commit()
    ApexDNABrain._save_genomes_batch = _v47_save_genomes_batch

    def _v47_load_state(self) -> None:
        to_save = []
        with self._conn() as c:
            for _, _, pl in c.execute("SELECT genome_id, regime, payload FROM genomes").fetchall():
                g = StrategyGenome.from_dict(json.loads(pl))
                if not g.arabic_name:
                    g.arabic_name = self._make_arabic_name(g.logic_type, g.generation)
                    to_save.append(g)
                self.genomes[g.genome_id] = g
            for k, v in c.execute("SELECT k, v FROM brain_meta").fetchall():
                try:
                    self.meta[k] = json.loads(v)
                except Exception:
                    self.meta[k] = v
            for out, vj in c.execute("SELECT outcome, vec_json FROM experience_memory ORDER BY id DESC LIMIT 300").fetchall():
                vec = np.array(json.loads(vj), dtype=np.float64)
                if out == "WIN":
                    self.win_memory.append(vec)
                elif out == "LOSS":
                    self.loss_memory.append(vec)
        if to_save:
            self._save_genomes_batch(to_save)
    ApexDNABrain._load_state = _v47_load_state

    def _v47_auto_cons(self, today_trades: int, target_min: int, target_max: int) -> float:
        now = datetime.now(timezone.utc)
        utc_hr = max(now.hour + now.minute / 60.0, 0.5)
        expected = 0.5 * (target_min + target_max) * (utc_hr / 24.0)
        dyn = 65.0 - 1.5 * (expected - today_trades)
        return round(float(np.clip(dyn, 60.0, 74.0)), 1)
    ApexDNABrain.compute_auto_consensus_pct = _v47_auto_cons

    def _v47_fitness(self, g: StrategyGenome) -> float:
        if g.trades < 10:
            return 0.50 * (g.alpha / max(g.alpha + g.beta, 1.0))
        ci_low = _v47_wilson_low(g.wins, g.trades)
        exp_norm = min(max(g.expectancy(), -1.5), 2.0) / 2.0
        bayes = g.alpha / max(g.alpha + g.beta, 1.0)
        tot_norm = min(max(g.total_r, -10.0), 20.0) / 20.0
        pen = 0.05 * max(0, g.consec_losses - 2)
        proven_bonus = 0.06 if g.genome_id in (self.meta.get("proven_genomes") or []) else 0.0
        return (0.35 * ci_low + 0.30 * exp_norm + 0.20 * bayes + 0.15 * tot_norm) - pen + proven_bonus
    ApexDNABrain._fitness = _v47_fitness

    def _v47_should_evolve(self, g: StrategyGenome) -> bool:
        if g is None:
            return False
        if int(getattr(g, "consec_losses", 0)) >= 4:
            return True
        if int(getattr(g, "trades", 0)) >= 30 and _v47_wilson_low(g.wins, g.trades) < 0.45:
            return True
        return False
    ApexDNABrain.should_evolve = _v47_should_evolve

    def _v47_is_proven(self, g: StrategyGenome, min_trades: int = 30) -> bool:
        return bool(g is not None and g.trades >= min_trades and _v47_wilson_low(g.wins, g.trades) > 0.50)
    ApexDNABrain.is_statistically_proven = _v47_is_proven

    def _v47_mark_proven(self, genome_id: str) -> None:
        if genome_id not in self.genomes:
            return
        lst = list(self.meta.get("proven_genomes") or [])
        if genome_id not in lst:
            lst = (lst + [genome_id])[-40:]
            self.meta["proven_genomes"] = lst
            self._save_meta()
    ApexDNABrain.mark_as_proven = _v47_mark_proven

    def _v47_set_in_use(self, genome_id: str, flag: bool) -> None:
        g = self.genomes.get(str(genome_id or ""))
        if g is not None:
            g.in_use = bool(flag)
    ApexDNABrain.set_genome_in_use = _v47_set_in_use

    _orig_build_plan = ApexDNABrain.build_plan
    @staticmethod
    def _v47_build_plan(g, side, conf, px, eff_atr, regime, x, council_obj, council_res):
        c_safe = dict(council_res or {})
        c_safe["agree_pct"] = max(0.0, min(100.0, float(c_safe.get("agree_pct", 68.0))))
        plan = _orig_build_plan(g, side, conf, px, eff_atr, regime, x, council_obj, c_safe)
        kelly_pct = round(calculate_kelly_fraction(g) * 100.0, 2)
        plan["kelly_pct"] = kelly_pct
        if getattr(g, "trades", 0) >= 30:
            base_r = float(plan.get("risk_pct", 1.0))
            plan["risk_pct"] = round(float(np.clip(0.5 * base_r + 0.5 * kelly_pct, 0.5, 1.8)), 2)
        return plan
    ApexDNABrain.build_plan = _v47_build_plan

    def _v47_evolve_regime(self, regime: str) -> Optional[StrategyGenome]:
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if len(pool) < 3:
            self._ensure_population()
            return None
        pool.sort(key=self._fitness, reverse=True)
        p1, p2 = pool[0], pool[1]
        mature = [g for g in pool[2:] if g.trades >= 2]
        cands = mature if mature else pool[2:]
        worst = cands[-1]
        if getattr(worst, "in_use", False):
            if "[deprecated]" not in (worst.origin or ""):
                worst.origin = (worst.origin or "") + " [deprecated]"
                self._save_genome(worst)
            alt_found = None
            for alt in reversed(cands[:-1]):
                if not getattr(alt, "in_use", False):
                    alt_found = alt
                    break
            if alt_found is None:
                return None
            worst = alt_found
        ng = int(self.meta.get("generation", 1)) + 1
        self.meta["generation"] = ng
        self.meta["invented_count"] = int(self.meta.get("invented_count", 0)) + 1
        pick = self.rng.random(N_FEATURES) < 0.62
        cw = np.where(pick, p1.weights, p2.weights)
        cm = np.where(pick, p1.mask, p2.mask)
        if len(self.win_memory) >= 2 and len(self.loss_memory) >= 2:
            cd = np.mean(self.win_memory[-40:], axis=0) - np.mean(self.loss_memory[-40:], axis=0)
            nm = float(np.linalg.norm(cd))
            if nm > 1e-6:
                cw = cw + 0.32 * (cd / nm)
        cw = np.clip(cw + self.rng.normal(0.0, 0.18, size=N_FEATURES), -2.5, 2.5)
        cm[self.rng.choice(N_FEATURES, size=2, replace=False)] ^= 1
        if int(np.sum(cm)) < 6:
            cm[self.rng.choice(N_FEATURES, size=6, replace=False)] = 1
        lt = p1.logic_type if self.rng.random() > 0.25 else str(self.rng.choice(LOGIC_TYPES))
        sl = round(float(np.clip(0.5 * (p1.sl_atr + p2.sl_atr) + self.rng.normal(0, 0.08), 0.85, 1.40)), 2)
        t1 = round(float(np.clip(0.5 * (p1.tp1_rr + p2.tp1_rr) + self.rng.normal(0, 0.06), 0.80, 1.20)), 2)
        t2 = round(float(np.clip(t1 + self.rng.uniform(0.50, 0.80), t1 + 0.40, 2.2)), 2)
        t3 = round(float(np.clip(t2 + self.rng.uniform(0.60, 0.95), t2 + 0.50, 3.0)), 2)
        re_r = round(float(np.clip(0.5 * (p1.reentry_atr + p2.reentry_atr) + self.rng.normal(0, 0.04), 0.40, 0.58)), 2)
        ch = StrategyGenome(
            f"APX47_{regime[:2]}G{ng}_{uuid.uuid4().hex[:5].upper()}",
            regime, lt, ng, np.round(cw, 4).tolist(), cm.astype(int).tolist(),
            sl, t1, t2, t3, re_r,
            origin=f"تطور({p1.display_name()} × {p2.display_name()})",
            arabic_name=self._make_arabic_name(lt, ng),
        )
        ch.in_use = False
        self._delete_genome(worst.genome_id)
        self.genomes[ch.genome_id] = ch
        self._save_genome(ch)
        return ch
    ApexDNABrain.evolve_regime = _v47_evolve_regime

    _orig_rec = ApexDNABrain.record_outcome
    def _v47_record_outcome(
        self, genome_id: str, side: str, regime: str, pnl_r: float, feature_vec: List[float],
        is_live: bool = True, is_training: bool = False, evolve_every: int = 15, learn_rate: float = 0.14
    ) -> Dict[str, Any]:
        g = self.genomes.get(genome_id)
        eff_every = max(int(evolve_every), 12)
        # Temporarily suppress noisy 2-consec-loss trigger inside legacy method by delegating cleanly
        res = _orig_rec(
            self, genome_id, side, regime, pnl_r, feature_vec,
            is_live=is_live, is_training=is_training, evolve_every=eff_every, learn_rate=learn_rate,
        )
        if g is not None and self.is_statistically_proven(g):
            self.mark_as_proven(g.genome_id)
        if (not res.get("evolved_id")) and g is not None and self.should_evolve(g):
            ch = self.evolve_regime(regime)
            if ch is not None:
                self.meta["closes_since_evolve"] = 0
                self._save_meta()
                res["evolved_id"] = ch.genome_id
                res["evolved_name"] = ch.display_name()
                res["generation"] = int(self.meta.get("generation", 1))
        return res
    ApexDNABrain.record_outcome = _v47_record_outcome

    def _v47_log_rejection(self, plan: Dict[str, Any], reason: str) -> None:
        now = _v47_time.time()
        if (now - getattr(self, "_v47_last_rej_ts", 0.0)) < 300.0:
            return
        self._v47_last_rej_ts = now
        slim = {
            "side": str(plan.get("side") or ""),
            "entry": float(plan.get("entry") or 0.0),
            "regime": str(plan.get("regime") or ""),
            "agree_pct": float(plan.get("agree_pct") or 0.0),
        }
        if slim["side"] not in ("BUY", "SELL") or slim["entry"] <= 1000.0:
            return
        try:
            with self._conn() as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS rejected_trades ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, plan_json TEXT, reason TEXT, ts TEXT, "
                    "price REAL, regime TEXT, evaluated INTEGER DEFAULT 0, would_have_won INTEGER DEFAULT 0)"
                )
                c.execute(
                    "INSERT INTO rejected_trades (plan_json, reason, ts, price, regime) VALUES (?,?,?,?,?)",
                    (json.dumps(slim), str(reason)[:80], datetime.now(timezone.utc).isoformat(), slim["entry"], slim["regime"]),
                )
                c.commit()
        except Exception:
            pass
    ApexDNABrain.log_rejection = _v47_log_rejection

    def _v47_eval_rejections(self, cur_price: float, minutes_later: int = 25) -> int:
        px = float(cur_price or 0.0)
        if px <= 1000.0:
            return 0
        cutoff = (datetime.now(timezone.utc) - _v47_td(minutes=int(minutes_later))).isoformat()
        n_done = 0
        try:
            with self._conn() as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS rejected_trades ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, plan_json TEXT, reason TEXT, ts TEXT, "
                    "price REAL, regime TEXT, evaluated INTEGER DEFAULT 0, would_have_won INTEGER DEFAULT 0)"
                )
                rows = c.execute(
                    "SELECT id, plan_json FROM rejected_trades WHERE evaluated=0 AND ts<=? LIMIT 50",
                    (cutoff,),
                ).fetchall()
                for rid, pj in rows:
                    p = json.loads(pj)
                    ep = float(p.get("entry") or 0.0)
                    sd = str(p.get("side") or "")
                    diff = (px - ep) if sd == "BUY" else (ep - px)
                    won = 1 if diff >= 1.5 else 0
                    c.execute("UPDATE rejected_trades SET evaluated=1, would_have_won=? WHERE id=?", (won, rid))
                    n_done += 1
                if n_done > 0:
                    c.execute(
                        "DELETE FROM rejected_trades WHERE id NOT IN "
                        "(SELECT id FROM rejected_trades ORDER BY id DESC LIMIT 400)"
                    )
                    c.commit()
        except Exception:
            pass
        return n_done
    ApexDNABrain.evaluate_rejections = _v47_eval_rejections

    ApexDNABrain._v47_patched = True


_v47_patch_brain_classes()
'''


V47_COUNCIL_ADDON = r'''
# [APEX_V47_QUANT_BOOST]
def _v47_wilder_rsi_c(c: np.ndarray, period: int = 7) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 50.0, dtype=np.float64)
    d = np.diff(c)
    g = np.where(d > 0, d, 0.0)
    l = np.where(d < 0, -d, 0.0)
    ag = np.zeros(n, dtype=np.float64)
    al = np.zeros(n, dtype=np.float64)
    ag[period] = float(np.mean(g[:period]))
    al[period] = float(np.mean(l[:period]))
    for i in range(period + 1, n):
        ag[i] = (ag[i - 1] * (period - 1) + g[i - 1]) / period
        al[i] = (al[i - 1] * (period - 1) + l[i - 1]) / period
    rs = ag / np.maximum(al, 1e-9)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi[:period] = 50.0
    return rsi


def _v47_wilder_atr_c(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 0.35, dtype=np.float64)
    pc = np.empty(n, dtype=np.float64)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.zeros(n, dtype=np.float64)
    out[period] = float(np.mean(tr[1:period + 1]))
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    out[:period] = out[period] if period < n else 0.35
    return out


_rsi_series = _v47_wilder_rsi_c
_atr = _v47_wilder_atr_c


def _v47_install_council_quant():
    if getattr(SupremeCouncil16, "_v47_quant_patched", False):
        return

    # 1) Clean Candle-Clarity Boost (+1.5%) when 1m & 5m strong bodies align with consensus
    if hasattr(SupremeCouncil16, "deliberate"):
        _orig_d47 = SupremeCouncil16.deliberate
        def _v47_delib(self, m1, m5, *args, **kwargs):
            res = _orig_d47(self, m1, m5, *args, **kwargs)
            try:
                if isinstance(res, dict) and (not res.get("veto")) and res.get("side") in ("BUY", "SELL"):
                    ag = float(res.get("agree_pct") or 0.0)
                    if ag >= 58.0 and m1 is not None and m5 is not None:
                        sgn = 1.0 if res["side"] == "BUY" else -1.0
                        b1 = float(m1["close"][-1] - m1["open"][-1])
                        r1 = max(float(m1["high"][-1] - m1["low"][-1]), 0.15)
                        b5 = float(m5["close"][-1] - m5["open"][-1])
                        r5 = max(float(m5["high"][-1] - m5["low"][-1]), 0.25)
                        if (b1 * sgn) / r1 >= 0.55 and (b5 * sgn) / r5 >= 0.45:
                            res["agree_pct"] = round(min(99.5, ag + 1.5), 1)
                            if isinstance(res.get("summary_lines"), list):
                                res["summary_lines"] = ["⚡ وضوح زخم شمعتي 1m+5m (+1.5%)"] + res["summary_lines"]
            except Exception:
                pass
            return res
        SupremeCouncil16.deliberate = _v47_delib

    # 2) Volatility-Adaptive SL/TP & Spread-Aware Buffer in vote_trade_levels
    if hasattr(SupremeCouncil16, "vote_trade_levels"):
        _orig_vl47 = SupremeCouncil16.vote_trade_levels
        def _v47_vote_levels(self, side, px, eff_atr, genome_sl, genome_tp, council, *args, **kwargs):
            lvls = _orig_vl47(self, side, px, eff_atr, genome_sl, genome_tp, council, *args, **kwargs)
            try:
                if not isinstance(lvls, dict) or side not in ("BUY", "SELL"):
                    return lvls
                sgn = 1.0 if side == "BUY" else -1.0
                entry = float(lvls["entry"])
                sld = abs(entry - float(lvls["sl"]))
                tp1_d = abs(float(lvls["tp1"]) - entry)
                tp2_d = abs(float(lvls["tp2"]) - entry)
                tp3_d = abs(float(lvls["tp3"]) - entry)
                red = abs(entry - float(lvls["reentry"]))

                min_sl = float(os.getenv("MIN_SL_USD", "4.5"))
                max_sl = float(os.getenv("MAX_SL_USD", "8.2"))
                exp_r = float(((council or {}).get("reports") or {}).get("volatility", {}).get("exp_ratio", 1.0))
                sp_buf = min(0.45, max(0.0, float((council or {}).get("live_spread") or 0.0) * 0.5))

                if exp_r >= 1.35:
                    sld = float(np.clip(sld * 1.08 + sp_buf, min_sl, max_sl))
                    tp1_d = max(tp1_d + sp_buf, 4.0)
                    tp2_d = max(tp2_d * 1.10, tp1_d + 3.0)
                    tp3_d = max(tp3_d * 1.10, tp2_d + 3.8)
                elif exp_r <= 0.85:
                    sld = float(np.clip(sld + sp_buf * 0.5, min_sl, max_sl))
                    tp1_d = max(tp1_d * 0.92 + sp_buf, 3.8)
                    tp2_d = max(tp2_d, tp1_d + 2.8)
                    tp3_d = max(tp3_d, tp2_d + 3.5)
                else:
                    sld = float(np.clip(sld + sp_buf * 0.5, min_sl, max_sl))
                    tp1_d = max(tp1_d + sp_buf * 0.5, 4.0)
                    tp2_d = max(tp2_d, tp1_d + 3.0)
                    tp3_d = max(tp3_d, tp2_d + 3.8)

                red = float(np.clip(red, 2.0, sld * 0.58))
                lvls["sl"] = round(entry - sgn * sld, 2)
                lvls["reentry"] = round(entry - sgn * red, 2)
                lvls["tp1"] = round(entry + sgn * tp1_d, 2)
                lvls["tp2"] = round(entry + sgn * tp2_d, 2)
                lvls["tp3"] = round(entry + sgn * tp3_d, 2)
            except Exception:
                pass
            return lvls
        SupremeCouncil16.vote_trade_levels = _v47_vote_levels

    SupremeCouncil16._v47_quant_patched = True


_v47_install_council_quant()
'''


def sha256(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def patch_config(p: pathlib.Path) -> None:
    txt = p.read_text("utf-8")
    updates = {
        "MAX_DAILY_TRADES": "MAX_DAILY_TRADES = 999999",
        "MIN_COOLDOWN_SEC": "MIN_COOLDOWN_SEC = 15",
        "EVOLVE_EVERY_CLOSES": 'EVOLVE_EVERY_CLOSES = max(12, int(os.getenv("EVOLVE_EVERY_CLOSES", "15")))',
    }
    for k, line in updates.items():
        pat = rf"(?m)^{k}\s*=.*$"
        if re.search(pat, txt):
            txt = re.sub(pat, line, txt, count=1)
        else:
            txt += "\n" + line + "\n"
    p.write_text(txt, "utf-8")
    py_compile.compile(str(p), doraise=True)
    print("[OK] config.py: EVOLVE_EVERY_CLOSES=15 (anti-noise) & unlimited daily trades verified")


def patch_apex_brain(p: pathlib.Path) -> None:
    txt = p.read_text("utf-8")
    marker = "# [APEX_V47_QUANTUM_TITAN]"
    if marker in txt:
        # Strip old v47 block cleanly before re-inserting
        txt = re.sub(r"\n?# \[APEX_V47_QUANTUM_TITAN\][\s\S]*?(?=\n# \[APEX_UPGRADE_V38_OMEGA\]|\Z)", "", txt)
    anchor = "# [APEX_UPGRADE_V38_OMEGA]"
    if anchor in txt:
        txt = txt.replace(anchor, V47_BRAIN_ADDON.strip() + "\n\n" + anchor, 1)
    else:
        txt = txt.rstrip() + "\n\n" + V47_BRAIN_ADDON.strip() + "\n"
    p.write_text(txt, "utf-8")
    py_compile.compile(str(p), doraise=True)
    print("[OK] apex_brain.py: Wilder RSI/ATR, Batch Save, Thompson Decay, Wilson Fitness, in_use, Kelly, DriftDetector, ShadowArena, Counterfactual")


def patch_council_agents(p: pathlib.Path) -> None:
    txt = p.read_text("utf-8")
    marker = "# [APEX_V47_QUANT_BOOST]"
    if marker in txt:
        txt = txt.split(marker, 1)[0].rstrip()
    txt = txt.rstrip() + "\n\n" + V47_COUNCIL_ADDON.strip() + "\n"
    p.write_text(txt, "utf-8")
    py_compile.compile(str(p), doraise=True)
    print("[OK] council_agents.py: Wilder RSI/ATR, Volatility-Adaptive SL/TP, Spread Buffer & Candle Clarity Boost")


def patch_main_py(p: pathlib.Path) -> None:
    txt = p.read_text("utf-8")
    if "# [V47_MAIN_INTEGRATION]" not in txt:
        # 1) Imports
        old_imp = "from apex_brain import ApexDNABrain, ar_regime, extract_features_and_regime"
        new_imp = (
            "import gc\n"
            "from apex_brain import ApexDNABrain, DriftDetector, ShadowArena, ar_regime, extract_features_and_regime\n"
            "from apex_journal import FeatureStore, TradeJournal  # [V47_MAIN_INTEGRATION]"
        )
        if old_imp not in txt:
            raise RuntimeError("Could not find apex_brain import in main.py")
        txt = txt.replace(old_imp, new_imp, 1)

        # 2) Mark genome not in_use & log journal on force_close_live
        old_fc = '        li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=True)'
        new_fc = (
            '        brain.set_genome_in_use(t["strategy_id"], False)\n'
            '        if getattr(self, "trade_journal", None):\n'
            '            self.trade_journal.log_close(t["trade_uid"], tot_r, calc_pips(tot_usd), "MANUAL_CLOSE")\n'
            '        li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=True)'
        )
        if old_fc in txt:
            txt = txt.replace(old_fc, new_fc, 1)

        # 3) On live close in step_all: release in_use, write journal, check Concept Drift
        old_cl = '                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=not is_priv, is_training=is_priv, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)'
        new_cl = (
            '                brain.set_genome_in_use(t["strategy_id"], False)\n'
            '                if (not is_priv) and getattr(self, "trade_journal", None):\n'
            '                    self.trade_journal.log_close(t["trade_uid"], tot_r, calc_pips(tot_usd), st)\n'
            '                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=not is_priv, is_training=is_priv, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)\n'
            '                if (not is_priv) and getattr(self, "drift_detector", None) and self.drift_detector.update(tot_r):\n'
            '                    _dr = brain.force_learn_all_regimes()\n'
            '                    print(f"[V47_DRIFT] Concept drift detected -> evolved gen #{_dr.get(\'generation\')}", flush=True)\n'
            '                    relay.emit({"type": "OMEGA_ALERT", "category": "evo_ai", "text": f"🌊 <b>كاشف تغيّر السوق (v47 Drift):</b>\\n<blockquote>• تم رصد تحوّل إحصائي في سلوك الذهب وتفعيل إعادة تكيّف الجينات تلقائياً (جيل <code>#{_dr.get(\'generation\')}</code>) ✅</blockquote>"})'
        )
        if old_cl not in txt:
            raise RuntimeError("Could not find step_all live close anchor in main.py")
        txt = txt.replace(old_cl, new_cl, 1)

        # 4) Instantiate v47 components at start of run_engine()
        old_boot = "    last_rep = \"\"\n    last_vec, last_reg, last_px, last_atr = None, \"MEAN_REVERT\", 0.0, 5.5"
        new_boot = (
            "    trade_journal = TradeJournal()\n"
            "    feature_store = FeatureStore(config.DB_PATH)\n"
            "    drift_detector = DriftDetector()\n"
            "    shadow_arena = ShadowArena(config.DB_PATH)\n"
            "    tracker.trade_journal = trade_journal\n"
            "    tracker.drift_detector = drift_detector\n"
            "    for _lt in tracker.live_trades:\n"
            "        brain.set_genome_in_use(_lt.get('strategy_id', ''), True)\n"
            "    _unconf = trade_journal.recover_unconfirmed()\n"
            "    if _unconf:\n"
            "        print(f'[V47_JOURNAL] Recovered {len(_unconf)} unconfirmed entry(s) on boot.', flush=True)\n"
            "    _v47_last_5m = time.time()\n"
            "    _v47_last_60m = time.time()\n"
            "    last_rep = \"\"\n"
            "    last_vec, last_reg, last_px, last_atr = None, \"MEAN_REVERT\", 0.0, 5.5"
        )
        if old_boot not in txt:
            raise RuntimeError("Could not find run_engine boot anchor in main.py")
        txt = txt.replace(old_boot, new_boot, 1)

        # 5) Register shadows & counterfactual rejections
        old_sh = "                for sp in sh: tracker.open_shadow(sp)"
        new_sh = (
            "                for sp in sh:\n"
            "                    tracker.open_shadow(sp)\n"
            "                    shadow_arena.register_shadow(sp)\n"
            "                if dec is None and last_council.get('side') in ('BUY', 'SELL') and float(last_council.get('agree_pct') or 0.0) >= 50.0:\n"
            "                    brain.log_rejection({'side': last_council['side'], 'entry': last_px, 'regime': last_reg, 'agree_pct': last_council.get('agree_pct', 0.0)}, f'cons<{eff_cons_pct:.0f}%')"
        )
        if old_sh not in txt:
            raise RuntimeError("Could not find shadow loop anchor in main.py")
        txt = txt.replace(old_sh, new_sh, 1)

        # 6) Mark genome in_use + snapshot features + journal on live open
        old_open = "                    t_open = tracker.open_live(dec, idx)"
        new_open = (
            "                    t_open = tracker.open_live(dec, idx)\n"
            "                    brain.set_genome_in_use(dec.get('strategy_id', ''), True)\n"
            "                    feature_store.snapshot(t_open['trade_uid'], last_vec, last_reg)\n"
            "                    trade_journal.log_send(t_open['trade_uid'], dec)\n"
            "                    trade_journal.log_confirm(t_open['trade_uid'], 'LIVE_PAPER')"
        )
        if old_open not in txt:
            raise RuntimeError("Could not find open_live anchor in main.py")
        txt = txt.replace(old_open, new_open, 1)

        # 7) Periodic 5m evaluation + 60m promotion & GC
        old_sleep = "        time.sleep(config.SCAN_INTERVAL_SEC)"
        new_sleep = (
            "        _now47 = time.time()\n"
            "        if last_px > 1000.0 and (_now47 - _v47_last_5m) >= 300.0:\n"
            "            _v47_last_5m = _now47\n"
            "            shadow_arena.evaluate_pending(last_px)\n"
            "            brain.evaluate_rejections(last_px, minutes_later=25)\n"
            "        if (_now47 - _v47_last_60m) >= 3600.0:\n"
            "            _v47_last_60m = _now47\n"
            "            shadow_arena.promote_best(brain)\n"
            "            gc.collect()\n"
            "        time.sleep(config.SCAN_INTERVAL_SEC)"
        )
        if old_sleep not in txt:
            raise RuntimeError("Could not find loop sleep anchor in main.py")
        txt = txt.replace(chr(10)+old_sleep+chr(10), chr(10)+new_sleep+chr(10), 1)

    p.write_text(txt, "utf-8")
    py_compile.compile(str(p), doraise=True)
    print("[OK] main.py: DriftDetector, ShadowArena, Counterfactual, FeatureStore, TradeJournal & Hourly GC hooked")


def patch_v40_alerts(p: pathlib.Path) -> None:
    txt = p.read_text("utf-8")
    if "v47_intel_line" not in txt:
        anchor = '    wr = round(100.0 * day_w / max(day_w + day_l, 1), 1)'
        extra = (
            '    v47_intel_line = ""\n'
            '    try:\n'
            '        if DNA_DB.exists():\n'
            '            with _conn(DNA_DB) as c:\n'
            '                tbls47 = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type=\'table\'").fetchall()}\n'
            '                r_pr = c.execute("SELECT v FROM brain_meta WHERE k=\'proven_genomes\'").fetchone()\n'
            '                n_pr = len(json.loads(r_pr[0])) if r_pr else 0\n'
            '                cf_str = ""\n'
            '                if "rejected_trades" in tbls47:\n'
            '                    rt, rw = c.execute("SELECT COUNT(*), COALESCE(SUM(would_have_won),0) FROM rejected_trades WHERE evaluated=1").fetchone()\n'
            '                    if int(rt or 0) > 0:\n'
            '                        cf_str = f" • رفض فائت: <code>{round(100.0*int(rw)/int(rt))}%</code> ({int(rt)})"\n'
            '                v47_intel_line = f"🧬 <b>ذكاء v47:</b> جينات مثبتة <code>{n_pr}</code>{cf_str}\\n"\n'
            '    except Exception:\n'
            '        v47_intel_line = ""\n'
            '    wr = round(100.0 * day_w / max(day_w + day_l, 1), 1)'
        )
        if anchor in txt:
            txt = txt.replace(anchor, extra, 1)
            txt = txt.replace(
                '        f"🧠 <b>الذكاء والتعلّم:</b> الجيل <code>#{gen_num}</code> • الدروس <code>{lessons_cnt}</code>\\n"\n',
                '        f"🧠 <b>الذكاء والتعلّم:</b> الجيل <code>#{gen_num}</code> • الدروس <code>{lessons_cnt}</code>\\n"\n'
                '        f"{v47_intel_line}"\n',
                1,
            )
    p.write_text(txt, "utf-8")
    py_compile.compile(str(p), doraise=True)
    print("[OK] apex_v40_alerts.py: added v47 intelligence summary line to 4-hour pulse")


def run_self_tests() -> None:
    import numpy as np
    sys.path.insert(0, str(BOT_DIR))
    import config
    import apex_journal as aj
    import apex_brain as ab
    import council_agents as ca
    import apex_v42_channel_clean as v42
    import apex_v40_alerts as v40
    import market_feed as mf
    import main as m

    for mod in (config, aj, ab, ca, v42, v40, mf, m):
        importlib.reload(mod)

    # 1) Wilder RSI & ATR correctness + short array guard
    up = np.linspace(3700.0, 3720.0, 40)
    rsi_up = ab._rsi(up, 7)
    assert rsi_up[-1] > 95.0 and rsi_up[0] == 50.0, f"Wilder RSI failed: {rsi_up[-1]}"
    assert len(ab._rsi(np.array([1.0, 2.0]), 7)) == 2
    atr_v = ab._atr(up + 1.0, up - 1.0, up, 14)
    assert 1.8 < atr_v[-1] < 2.6, f"Wilder ATR failed: {atr_v[-1]}"
    assert ca._rsi_series(up, 7)[-1] > 95.0 and ca._atr(up + 1.0, up - 1.0, up, 14)[-1] > 1.8

    # 2) Isolated temp-DB tests for Brain, in_use protection, ShadowArena, Counterfactual, Journal, FeatureStore
    with tempfile.TemporaryDirectory() as td:
        tdir = pathlib.Path(td)
        tdb = tdir / "test_v47.db"
        br = ab.ApexDNABrain(tdb, strategies_per_regime=4, seed=7)

        # Thompson decay & Wilson fitness & Kelly
        g0 = list(br.genomes.values())[0]
        g0.trades, g0.wins, g0.losses, g0.alpha, g0.beta, g0.total_r = 40, 28, 12, 20.0, 10.0, 14.0
        old_a = g0.alpha
        g0.thompson_sample(br.rng)
        assert g0.alpha < old_a, "Thompson decay did not trigger!"
        assert br.is_statistically_proven(g0), "Wilson proven check failed!"
        kf = ab.calculate_kelly_fraction(g0)
        assert 0.005 <= kf <= 0.018, f"Kelly out of bounds: {kf}"

        # in_use genome deletion protection
        reg_pool = [g for g in br.genomes.values() if g.regime == "TREND_IMPULSE"]
        for g in reg_pool:
            g.trades = 5; g.in_use = True
        assert br.evolve_regime("TREND_IMPULSE") is None, "evolve_regime deleted in_use genome!"
        reg_pool[-1].in_use = False
        born = br.evolve_regime("TREND_IMPULSE")
        assert born is not None and born.genome_id in br.genomes, "evolve_regime failed when candidate free!"

        # ShadowArena + Counterfactual
        sa = ab.ShadowArena(tdb)
        assert sa.register_shadow({"strategy_id": g0.genome_id, "entry": 3700.0, "sl": 3694.0, "side": "BUY", "regime": "TREND_IMPULSE"}, check_after_sec=-1)
        assert sa.evaluate_pending(3708.0) == 1, "Shadow evaluate failed!"
        br._v47_last_rej_ts = 0.0
        br.log_rejection({"side": "BUY", "entry": 3700.0, "regime": "TREND_IMPULSE", "agree_pct": 66.0}, "test")
        assert br.evaluate_rejections(3705.0, minutes_later=-1) == 1, "Counterfactual evaluate failed!"

        # TradeJournal + FeatureStore
        tj = aj.TradeJournal(tdir / "j.jsonl")
        tj.log_send("U1", {"side": "BUY", "entry": 3700.0})
        assert len(tj.recover_unconfirmed()) == 1
        tj.log_confirm("U1", "LIVE_PAPER")
        assert len(tj.recover_unconfirmed()) == 0
        tj.log_close("U1", 1.2, 72, "TP2_BOOK")
        fs = aj.FeatureStore(tdb)
        fs.snapshot("U1", np.zeros(16), "TREND_IMPULSE")
        rp = fs.replay("U1")
        assert rp is not None and len(rp["vec"]) == 16 and rp["version"] == "v47_16f"

    # 3) DriftDetector triggers on regime performance drop
    dd = ab.DriftDetector(window_size=50, delta=0.002, min_gap_trades=1)
    fired = False
    for val in ([1.1] * 20) + ([-0.9] * 20):
        if dd.update(val):
            fired = True
            break
    assert fired, "DriftDetector did not fire on sharp regime drop!"

    # 4) Separated BOOK ("احجز 🔥🔥") & SECURE ("امن 🔥🔥") with independent cooldowns
    v42._CH_SENT_ONCE.clear()
    v42._CH_STAGE_CD.clear()
    s_out, s_ch = v42.transform_channel_text("تأمين الصفقة", "public", ev={"type": "TRADE_UPDATE", "trade_uid": "V47T", "stage": "EARLY_SECURE", "pnl_pips": 20})
    b_out, b_ch = v42.transform_channel_text("حجز أرباح TP1", "public", ev={"type": "TRADE_UPDATE", "trade_uid": "V47T", "stage": "TP1_BOOK", "pnl_pips": 55})
    assert s_ch and s_out == "امن 🔥🔥", f"Secure msg wrong: {s_out!r}"
    assert b_ch and b_out == "احجز 🔥🔥", f"Book msg wrong: {b_out!r}"
    v42._CH_SENT_ONCE.clear()
    v42._CH_STAGE_CD.clear()

    # 5) Unlimited trades & v47 Council Quant Boost & 4h pulse check
    assert int(config.MAX_DAILY_TRADES) >= 999999 and int(config.EVOLVE_EVERY_CLOSES) >= 12
    assert getattr(ca.SupremeCouncil16, "_v47_quant_patched", False)
    pt = v40.build_4h_pulse_text()
    assert (" ص بغداد" in pt or " م بغداد" in pt) and "ذكاء v47" in pt, "v47 pulse check failed!"

    # 6) Live dry-run on real market candles
    feed = mf.MarketFeed(config.DATA_TICKER)
    m1, m5 = feed.fetch_mtf()
    council = ca.SupremeCouncil16(config.DB_PATH)
    if m1 is not None and m5 is not None:
        res = council.deliberate(m1, m5, news_guard=True)
        lv = council.vote_trade_levels(res.get("side") or "BUY", float(m1["close"][-1]), 5.5, 1.05, (0.9, 1.5, 2.2), res)
        print(
            f"[LIVE DRY-RUN] px={float(m1['close'][-1]):.2f} | side={res.get('side')} "
            f"| agree={res.get('agree_pct')}% | SL={lv['sl']} | TP1={lv['tp1']} | TP2={lv['tp2']} | veto={res.get('veto')}"
        )
    else:
        print("[LIVE DRY-RUN] Market closed or bars temporarily unavailable.")

    for fn in ("config.py", "apex_journal.py", "apex_brain.py", "council_agents.py", "main.py", "apex_v42_channel_clean.py", "apex_v40_alerts.py", "tg_relay_bot.py"):
        py_compile.compile(str(BOT_DIR / fn), doraise=True)
    print("[SELF-TEST] ALL 12 APEX-DNA v47.0 Quantum Titan tests PASSED 100%!")


def main():
    ch_file = BOT_DIR / "apex_channels_reports.py"
    h0 = sha256(ch_file)
    targets = ["config.py", "apex_brain.py", "council_agents.py", "main.py", "apex_v42_channel_clean.py", "apex_v40_alerts.py"]
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for fn in targets:
        src = BOT_DIR / fn
        if src.exists():
            shutil.copy2(src, BACKUP_DIR / fn)
    print("[BACKUP] Saved all 6 files to:", BACKUP_DIR)

    j_file = BOT_DIR / "apex_journal.py"
    try:
        j_file.write_text(APEX_JOURNAL_CODE.strip() + "\n", "utf-8")
        py_compile.compile(str(j_file), doraise=True)
        print("[OK] apex_journal.py created (TradeJournal + FeatureStore)")

        (BOT_DIR / "apex_v42_channel_clean.py").write_text(V47_CHANNEL_CLEAN_CODE.strip() + "\n", "utf-8")
        py_compile.compile(str(BOT_DIR / "apex_v42_channel_clean.py"), doraise=True)
        print("[OK] apex_v42_channel_clean.py: separated احجز 🔥🔥 & امن 🔥🔥 alerts")

        patch_config(BOT_DIR / "config.py")
        patch_apex_brain(BOT_DIR / "apex_brain.py")
        patch_council_agents(BOT_DIR / "council_agents.py")
        patch_main_py(BOT_DIR / "main.py")
        patch_v40_alerts(BOT_DIR / "apex_v40_alerts.py")
        run_self_tests()
    except Exception as ex:
        print("[ERROR]", repr(ex), "-> Rolling back all files...")
        for fn in targets:
            b = BACKUP_DIR / fn
            if b.exists():
                shutil.copy2(b, BOT_DIR / fn)
        sys.exit(1)

    assert h0 == sha256(ch_file), "apex_channels_reports.py was modified!"
    print("[VERIFIED] apex_channels_reports.py UNTOUCHED (SHA-256 identical).")
    print("[DONE] APEX-DNA v47.0 Quantum Titan Edition installed cleanly!")


if __name__ == "__main__":
    main()
