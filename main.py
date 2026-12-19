import traceback

def _okx_exec(*args):
    pass  # [OKX_REMOVED]

#!/usr/bin/env python3
"""
APEX-DNA v19.0 — محرك المجلس الأعلى للخبراء الـ 16 + حساب دقيق للنقاط (Pips) + ضبط تلقائي لـ 45–55 صفقة يومياً
"""

import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

import config
import gc
from apex_brain import ApexDNABrain, DriftDetector, ShadowArena, ar_regime, extract_features_and_regime
from apex_journal import FeatureStore, TradeJournal  # [V47_MAIN_INTEGRATION]
from council_agents import SupremeCouncil16
from market_feed import MarketFeed

BG_TZ = timezone(timedelta(hours=3))

PACE_PRESETS = {
    "FAST": {"label": "سريع (45–55 صفقة/يوم)", "min": 45, "max": 55, "cap": 999999, "cool": 15, "hold": 24, "base": 0.13},
    "BALANCED": {"label": "متوازن (30–45 صفقة/يوم)", "min": 30, "max": 45, "cap": 999999, "cool": 30, "hold": 34, "base": 0.17},
    "SNIPER": {"label": "قناص دقيق (18–28 صفقة/يوم)", "min": 18, "max": 28, "cap": 999999, "cool": 80, "hold": 48, "base": 0.24},
}

CONSENSUS_LEVELS = {
    "AUTO": {"pct": 0, "label": "⚡ تلقائي ذكي (لتحقيق 45–55 صفقة)"},
    "FLEX": {"pct": 62, "label": "🗳️ مرن ثابت (≥62%)"},
    "STRONG": {"pct": 70, "label": "🗳️ قوي ثابت (≥70%)"},
    "STRICT": {"pct": 78, "label": "🏛️ صارم ثابت (≥78%)"},
}


# OKX_AUTO_BRIDGE_V1
def _okx_fire(*args):
    pass  # [OKX_REMOVED]

def _okx_on_open(t):
    pass  # [OKX_REMOVED]

def _okx_on_step(t, updates, st):
    pass  # [OKX_REMOVED]

def utc_day() -> str: return datetime.now(timezone.utc).strftime("%Y-%m-%d")
def bg_day() -> str: return datetime.now(BG_TZ).strftime("%Y-%m-%d")


def calc_pips(usd_diff: float) -> int:
    """Standard Gold pip convention: $1.00 = 10 pips (e.g. $5.20 = 52 pips)."""
    return int(round(usd_diff * 10.0))


class RelayBridge:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.hdr = {"X-Relay-Secret": config.RELAY_SECRET}
        config.QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, ev: Dict[str, Any]) -> bool:
        try:
            r = self.s.post(config.RELAY_URL, json=ev, headers=self.hdr, timeout=4)
            if r.status_code == 200 and r.json().get("ok"): return True
        except Exception:
            pass
        if ev.get("type") != "HEARTBEAT":
            with config.QUEUE_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return False

    def poll_commands(self) -> List[Dict[str, Any]]:
        try:
            r = self.s.get(config.RELAY_CMD_URL, headers=self.hdr, timeout=3)
            if r.status_code == 200: return r.json().get("commands") or []
        except Exception:
            pass
        return []





# [APEX_BREAKDOWN_HELPER_START]
import pathlib as _apex_pl
from datetime import timedelta as _apex_td

def _apex_calc_breakdown(t, ex, tot_usd):
    ib = (t.get("side") == "BUY")
    sgn = 1.0 if ib else -1.0
    had_re = bool(t.get("reentry_hit", False))
    was_sec = bool(t.get("secured_be", False) or t.get("tp1_hit", False) or t.get("trail_active", False))
    if not had_re:
        mp = int(round(float(tot_usd) * 10.0))
        return {"had_reentry": False, "was_secured": was_sec, "main_pips": mp, "reentry_pips": 0, "total_pips": mp}

    orig_e = float(t.get("orig_entry") or t.get("entry") or ex)
    add_p = float(t.get("reentry_px") or t.get("reentry") or orig_e)
    avg_e = (orig_e + 2.0 * add_p) / 3.0

    if t.get("leg1_closed_usd") is not None:
        l1_usd = float(t["leg1_closed_usd"])
        l2_usd = 2.0 * sgn * (float(ex) - add_p)
    elif t.get("leg2_closed_usd") is not None:
        l2_usd = 2.0 * float(t["leg2_closed_usd"])
        l1_usd = sgn * (float(ex) - orig_e)
    else:
        eff_ex = avg_e + sgn * float(tot_usd)
        l1_usd = sgn * (eff_ex - orig_e)
        l2_usd = 2.0 * sgn * (eff_ex - add_p)

    mp = int(round(l1_usd * 10.0))
    rp = int(round(l2_usd * 10.0))
    return {"had_reentry": True, "was_secured": was_sec, "main_pips": mp, "reentry_pips": rp, "total_pips": mp + rp}


def _apex_save_breakdown(t, stage, ex, tot_r, bd):
    try:
        dbp = _apex_pl.Path.home() / "Trading_bot_777/data/apex_pro_stats.db"
        dbp.parent.mkdir(parents=True, exist_ok=True)
        bg = datetime.now(timezone.utc) + _apex_td(hours=3)
        with sqlite3.connect(str(dbp), timeout=10) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS trade_breakdown ("
                "trade_uid TEXT PRIMARY KEY, date_str TEXT NOT NULL, symbol TEXT DEFAULT 'XAUUSD', "
                "side TEXT DEFAULT '', stage TEXT DEFAULT '', had_reentry INTEGER DEFAULT 0, "
                "was_secured INTEGER DEFAULT 0, main_pips REAL DEFAULT 0.0, reentry_pips REAL DEFAULT 0.0, "
                "total_pips REAL DEFAULT 0.0, pnl_r REAL DEFAULT 0.0, ts TEXT NOT NULL)"
            )
            c.execute(
                "INSERT OR REPLACE INTO trade_breakdown VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    str(t.get("trade_uid") or f"t_{int(time.time())}"),
                    bg.strftime("%Y-%m-%d"),
                    str(t.get("symbol") or "XAUUSD"),
                    str(t.get("side") or ""),
                    str(stage or ""),
                    1 if bd["had_reentry"] else 0,
                    1 if bd["was_secured"] else 0,
                    float(bd["main_pips"]),
                    float(bd["reentry_pips"]),
                    float(bd["total_pips"]),
                    float(round(tot_r, 3)),
                    bg.strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            c.commit()
    except Exception:
        pass
# [APEX_BREAKDOWN_HELPER_END]

class TradeTracker:
    def __init__(self, db_path) -> None:
        self.db_path = db_path
        self.state_file = config.DB_PATH.parent / "active_live_trades.json"
        self.live_trades: List[Dict[str, Any]] = []
        self.training_trades: List[Dict[str, Any]] = []
        self.shadow_trades: List[Dict[str, Any]] = []
        self.last_close_ts: float = 0.0
        with sqlite3.connect(self.db_path, timeout=15) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            c.execute(
                "CREATE TABLE IF NOT EXISTS trade_history ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, day_key TEXT, ts_utc TEXT, "
                "strategy_id TEXT, regime TEXT, side TEXT, entry REAL, exit_price REAL, "
                "stage TEXT, pnl_r REAL, is_live INTEGER)"
            )
        self._load_live_state()
        self.autopsy_watchlist: List[Dict[str, Any]] = []

    def _save_live_state(self) -> None:
        try:
            tmp = self.state_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.live_trades, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.state_file)
        except Exception:
            pass

    def _load_live_state(self) -> None:
        try:
            if not self.state_file.exists():
                return
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                now = time.time()
                valid = [x for x in data if isinstance(x, dict) and (now - float(x.get("opened_at", 0))) < 21600]
                if valid:
                    self.live_trades = valid
                    print(f"[RECOVER] Restored {len(valid)} open live trade(s) after restart.", flush=True)
        except Exception:
            pass

    def today_live_count(self) -> int:
        with sqlite3.connect(self.db_path) as c:
            n = c.execute("SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)).fetchone()[0]
        return int(n) + len(self.live_trades)

    def today_training_count(self) -> int:
        with sqlite3.connect(self.db_path) as c:
            n = c.execute("SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 2", (utc_day(),)).fetchone()[0]
        return int(n) + len(self.training_trades)

    def _make_pos(self, plan: Dict[str, Any], idx: int = 0) -> Dict[str, Any]:
        return dict(
            plan,
            trade_uid=uuid.uuid4().hex[:10],
            opened_at=time.time(),
            orig_sl=plan["sl"],
            risk=max(abs(plan["entry"] - plan["sl"]), 1.0),
            reentry_hit=False,
            reentry_vetoed=False,
            secured_be=False,
            dyn_booked=False,
            tp1_hit=False,
            tp2_hit=False,
            trail_active=False,
            max_fav_r=0.0,
            realized_r=0.0,
            realized_usd=0.0,
            rem=1.0,
            daily_index=idx,
        )

    def open_live(self, plan: Dict[str, Any], idx: int) -> Dict[str, Any]:
        t = self._make_pos(plan, idx)
        self.live_trades.append(t)
        self._save_live_state()
        return t

    def open_training(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        t = self._make_pos(plan, 0); t["is_training"] = True; self.training_trades.append(t); return t

    def open_shadow(self, plan: Dict[str, Any]) -> None:
        if any(s["strategy_id"] == plan["strategy_id"] for s in self.shadow_trades): return
        self.shadow_trades.append(self._make_pos(plan, 0))

    def _log(self, t: Dict[str, Any], px: float, stage: str, r: float, kind: int) -> None:
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                "INSERT INTO trade_history (day_key,ts_utc,strategy_id,regime,side,entry,exit_price,stage,pnl_r,is_live) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (utc_day(), datetime.now(timezone.utc).isoformat(), t["strategy_id"], t["regime"], t["side"], t["entry"], px, stage, round(r, 4), kind),
            )

    def _price_move_usd(self, t: Dict[str, Any], px: float) -> float:
        return (px - t["entry"]) if t["side"] == "BUY" else (t["entry"] - px)

    def manual_secure_live(self, price: float, relay: RelayBridge) -> str:
        pass  # [OKX_REMOVED]
        if not self.live_trades: return "لا توجد صفقة مفتوحة حالياً لتأمينها."
        t = self.live_trades[0]; ib = t["side"] == "BUY"
        lock = float(t.get("be_lock_usd", 0.65))
        cand = round(t["entry"] + lock, 2) if ib else round(t["entry"] - lock, 2)
        new_sl = cand if ((price > cand + 0.2) if ib else (price < cand - 0.2)) else t["entry"]
        t["sl"] = new_sl; t["secured_be"] = True
        mv_usd = self._price_move_usd(t, price)
        relay.emit({
            "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
            "stage": "EARLY_SECURE", "price": round(price, 2), "new_sl": new_sl,
            "pnl_r": round(mv_usd / t["risk"], 2), "pnl_usd": round(mv_usd, 2), "pnl_pips": calc_pips(mv_usd),
            "strategy_name": t.get("strategy_name", t["strategy_id"]),
            "note": f"🛡️ تأمين يدوي من المطور — نقل الستوب إلى <code>{new_sl}</code>",
            "is_training": bool(t.get("is_training", False)),
        })
        return f"🛡️ تم تأمين الصفقة على <code>{new_sl}</code> وإرسال الإشعار للقناة والجميع."

    def manual_book_live(self, price: float, relay: RelayBridge) -> str:
        pass  # [OKX_REMOVED]
        if not self.live_trades: return "لا توجد صفقة مفتوحة حالياً لحجز أرباحها."
        t = self.live_trades[0]
        if t["rem"] <= 0.25: return "تم حجز معظم أرباح الصفقة مسبقاً."
        mv_usd = self._price_move_usd(t, price)
        bf = round(t["rem"] * 0.50, 2)
        t["realized_r"] += bf * (mv_usd / t["risk"])
        t["realized_usd"] += bf * mv_usd
        t["rem"] = round(t["rem"] - bf, 2)
        t["sl"] = t["entry"]; t["secured_be"] = True
        relay.emit({
            "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
            "stage": "TP1_BOOK", "price": round(price, 2), "new_sl": t["sl"], "book_pct": int(bf * 100),
            "pnl_r": round(t["realized_r"], 2), "pnl_usd": round(mv_usd, 2), "pnl_pips": calc_pips(mv_usd),
            "strategy_name": t.get("strategy_name", t["strategy_id"]),
            "note": f"💰 حجز أرباح يدوي ({int(bf*100)}%) + تأمين المتبقي على الدخول <code>{t['sl']}</code>",
            "is_training": bool(t.get("is_training", False)),
        })
        return f"💰 تم حجز {int(bf*100)}% عند <code>{round(price,2)}</code> ({calc_pips(mv_usd):+d} نقطة) وتأمين المتبقي."

    def force_close_live(self, price: float, brain: ApexDNABrain, council: SupremeCouncil16, relay: RelayBridge) -> str:
        pass  # [OKX_REMOVED]
        if not self.live_trades: return "لا توجد صفقة منشورة مفتوحة حالياً لإغلاقها."
        t = self.live_trades.pop(0)
        self._save_live_state()
        mv_usd = self._price_move_usd(t, price)
        tot_r = t["realized_r"] + t["rem"] * (mv_usd / t["risk"])
        tot_usd = t["realized_usd"] + t["rem"] * mv_usd
        self.last_close_ts = time.time()
        self._log(t, price, "MANUAL_CLOSE", tot_r, 1)
        brain.set_genome_in_use(t["strategy_id"], False)
        if getattr(self, "trade_journal", None):
            self.trade_journal.log_close(t["trade_uid"], tot_r, calc_pips(tot_usd), "MANUAL_CLOSE")
        li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=True)
        ci = council.learn_from_trade(
            t["side"], tot_r, "MANUAL_CLOSE", t["max_fav_r"], t["secured_be"], t["reentry_hit"],
            t["tp1_hit"], t["tp2_hit"], t.get("council_votes") or {}, t.get("hour_utc", 0), time.time() - t["opened_at"], is_live=True,
        )
        relay.emit({
            "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
            "stage": "MANUAL_CLOSE", "price": round(price, 2),
            "pnl_r": round(tot_r, 2), "pnl_usd": round(tot_usd, 2), "pnl_pips": calc_pips(tot_usd),
            "strategy_name": t.get("strategy_name", t["strategy_id"]),
            "note": f"🧠 إغلاق يدوي (#{li['online_updates']}) | {ci['lessons']}",
            "is_training": bool(t.get("is_training", False)),
        })
        return f"✅ تم إغلاق الصفقة عند <code>{round(price,2)}</code> ({calc_pips(tot_usd):+d} نقطة | <b>{tot_r:+.2f}R</b>) وتحديث الـ 16 خبيراً."

    def _step_position(
        self, t: Dict[str, Any], price: float, high: float, low: float,
        council: SupremeCouncil16, council_res: Dict[str, Any], max_hold_min: int, now: float
    ):
        ib = t["side"] == "BUY"; rk = t["risk"]
        updates = []
        closed_stage, ex, tot_r, tot_usd = None, price, 0.0, 0.0

        fav_px = high if ib else low
        fav_usd = self._price_move_usd(t, fav_px)
        fav_r = fav_usd / rk
        if fav_r > t["max_fav_r"]: t["max_fav_r"] = round(fav_r, 3)

        mgmt = council.evaluate_live_management(t, price, council_res)
        retrace = False  # AI evaluate_live_management controls adaptive BE & booking

        # 1) Smart Voted Re-entry
        if not t["reentry_hit"] and not t["reentry_vetoed"] and not t["tp1_hit"] and not t["secured_be"]:
            if (ib and low <= t["reentry"]) or (not ib and high >= t["reentry"]):
                if mgmt["allow_reentry"]:
                    t["reentry_hit"] = True
                    t.setdefault("orig_entry", t["entry"])
                    t["reentry_px"] = t["reentry"]
                    t["leg1_open"] = True
                    t["leg2_open"] = True
                    _old_avg_re = float(t["entry"])
                    t["entry"] = round((_old_avg_re + 2.0 * t["reentry"]) / 3.0, 2)
                    _shift_tp = abs(_old_avg_re - t["entry"]) * 0.65
                    if _shift_tp >= 0.40:
                        if t.get("side") == "BUY":
                            t["tp1"] = round(max(t["entry"] + 2.8, float(t["tp1"]) - _shift_tp), 2)
                            t["tp2"] = round(max(t["tp1"] + 2.5, float(t["tp2"]) - _shift_tp * 0.7), 2)
                        else:
                            t["tp1"] = round(min(t["entry"] - 2.8, float(t["tp1"]) + _shift_tp), 2)
                            t["tp2"] = round(min(t["tp1"] - 2.5, float(t["tp2"]) + _shift_tp * 0.7), 2)
                    updates.append(("REENTRY_FILLED", t["reentry"], 0.0, 0.0, {"avg_entry": t["entry"]}, f"⚡ موافقة الخبراء على التعزيز — متوسط الدخول الجديد: <code>{t['entry']}</code>"))
                else:
                    t["reentry_vetoed"] = True
                    council.policy["reentry_blocked"] += 1.0; council._save_policy()
                    mv_u = self._price_move_usd(t, price)
                    updates.append(("REENTRY_VETOED", round(price, 2), mgmt["cur_r"], mv_u, {}, f"🚫 {mgmt['reentry_reason']}"))


        # [APEX_REENTRY_PROFIT_START]
        _va = mgmt.get("vip_action", "")
        _vh = mgmt.get("vip_hint", "hold")
        if _va == "QUICK_PROFIT":
            t["quick_profit_alerted"] = True
            t["secured_be"] = True
            _mv = self._price_move_usd(t, price)
            _nsl = float(mgmt.get("vip_sl") or (round(t["entry"] + 0.30, 2) if ib else round(t["entry"] - 0.30, 2)))
            if (ib and _nsl > t["sl"]) or ((not ib) and _nsl < t["sl"]):
                t["sl"] = _nsl
            updates.append((
                "QUICK_PROFIT", round(price, 2), round(_mv / rk, 2), _mv,
                {"new_sl": t["sl"], "hint": _vh},
                f"الصفقة على ربح حالياً عند <code>{round(price,2)}</code> — تقدر تطلع أو أمّن على <code>{t['sl']}</code>",
            ))
        elif _va == "PROFIT_GUARD_EXIT":
            ex = round(price, 2)
            mv_u = self._price_move_usd(t, ex)
            tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
            tot_usd = t["realized_usd"] + t["rem"] * mv_u
            return updates, "PROFIT_GUARD_EXIT", ex, tot_r, tot_usd
        elif _va == "CLOSE_ENTRY_KEEP_ADD":
            t["leg1_open"] = False
            t["secured_be"] = True
            t["reentry_profit_alerted"] = True
            _orig_e = float(t.get("orig_entry") or t["entry"])
            _add_p = float(t.get("reentry_px") or t["reentry"])
            _l1_mv = float(mgmt.get("leg1_mv", 0.0))
            _l2_mv = float(mgmt.get("leg2_mv", 0.0))
            t["realized_usd"] += 0.5 * _l1_mv
            t["realized_r"] += 0.5 * (_l1_mv / rk)
            t["entry"] = _add_p
            t["rem"] = round(max(0.45, t["rem"] * 0.5), 2)
            _nsl = float(mgmt.get("vip_sl") or _add_p)
            if (ib and _nsl > t["sl"]) or ((not ib) and _nsl < t["sl"]):
                t["sl"] = _nsl
            updates.append((
                "CLOSE_ENTRY_KEEP_ADD", round(price, 2), round((_l2_mv * 2.0) / rk, 2), _l2_mv * 2.0,
                {"new_sl": t["sl"], "orig_entry": _orig_e, "add_px": _add_p},
                f"أغلق الدخول الأول عند <code>{round(price,2)}</code> وبقّي التعزيز مأمّن على <code>{t['sl']}</code>",
            ))
        elif _va == "CLOSE_ADD_KEEP_ENTRY":
            t["leg2_open"] = False
            _orig_e = float(t.get("orig_entry") or t["entry"])
            _add_p = float(t.get("reentry_px") or t["reentry"])
            _l2_mv = float(mgmt.get("leg2_mv", 0.0))
            t["realized_usd"] += 0.5 * _l2_mv
            t["realized_r"] += 0.5 * (_l2_mv / rk)
            t["entry"] = _orig_e
            t["rem"] = round(max(0.45, t["rem"] * 0.5), 2)
            updates.append((
                "CLOSE_ADD_KEEP_ENTRY", round(price, 2), round((_l2_mv * 2.0) / rk, 2), _l2_mv * 2.0,
                {"new_sl": t["sl"], "orig_entry": _orig_e, "add_px": _add_p},
                f"أغلق التعزيز على ربح عند <code>{round(price,2)}</code> وبقّي الدخول الأول",
            ))
        elif _va == "EXIT_ALL_REENTRY_PROFIT":
            ex = round(price, 2)
            mv_u = self._price_move_usd(t, ex)
            tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
            tot_usd = t["realized_usd"] + t["rem"] * mv_u
            return updates, "REENTRY_PROFIT_EXIT", ex, tot_r, tot_usd
        elif _va == "REENTRY_PROFIT":
            t["reentry_profit_alerted"] = True
            t["secured_be"] = True
            _rp_mv = self._price_move_usd(t, price)
            _rp_sl = float(mgmt.get("vip_sl") or (round(t["entry"] + 0.30, 2) if ib else round(t["entry"] - 0.30, 2)))
            if (ib and _rp_sl > t["sl"]) or ((not ib) and _rp_sl < t["sl"]):
                t["sl"] = _rp_sl
            updates.append((
                "REENTRY_PROFIT", round(price, 2), round((_rp_mv * 3.0) / rk, 2), _rp_mv * 3.0,
                {"avg_entry": t["entry"], "new_sl": t["sl"], "hint": _vh},
                f"كلها على ربح حالياً عند <code>{round(price,2)}</code> — تقدر تطلع أو أمّن على <code>{t['sl']}</code>",
            ))
        # [APEX_REENTRY_PROFIT_END]

        # 2) SL / BE / Trailing Stop Hit
        if (ib and low <= t["sl"]) or (not ib and high >= t["sl"]):
            ex = t["sl"]; mv_u = self._price_move_usd(t, ex)
            tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
            tot_usd = t["realized_usd"] + t["rem"] * mv_u
            closed_stage = "TRAIL_HIT" if t["trail_active"] else ("BE_HIT" if (t["secured_be"] or t["tp1_hit"]) else "SL_HIT")

        # 3) TP3 Full Completion
        elif (ib and high >= t["tp3"]) or (not ib and low <= t["tp3"]):
            ex = t["tp3"]; mv_u = abs(t["tp3"] - t["entry"])
            tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
            tot_usd = t["realized_usd"] + t["rem"] * mv_u
            closed_stage = "TP3_HIT"

        # 4) Early Loss Cut by 16-Expert Vote
        elif mgmt["early_cut"]:
            ex = round(price, 2); mv_u = self._price_move_usd(t, ex)
            tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
            tot_usd = t["realized_usd"] + t["rem"] * mv_u
            closed_stage = "EARLY_LOSS_CUT"; t["_close_reason"] = mgmt["cut_reason"]

        else:
            lock_usd = float(t.get("be_lock_usd", 0.65))
            # 5) Early Break-Even Secure
            if mgmt["dynamic_secure"] and not t["tp1_hit"]:
                t["secured_be"] = True
                new_sl = float(mgmt.get("be_price") or (round(t["entry"] + lock_usd, 2) if ib else round(t["entry"] - lock_usd, 2)))
                t["sl"] = new_sl
                mv_u = self._price_move_usd(t, price)
                s_rsn = mgmt.get("secure_reason") or "تأمين ذكي"
                updates.append(("EARLY_SECURE", round(price, 2), round(fav_r, 2), mv_u, {"new_sl": new_sl, "ai_reason": s_rsn}, f"🛡️ {s_rsn} — <code>{new_sl}</code>"))

            # 6) Dynamic Early Partial Profit Booking
            if (mgmt["dynamic_book"] or retrace) and not t["dyn_booked"] and t["rem"] > 0.30:
                t["dyn_booked"] = True; t["secured_be"] = True
                ai_bp = float(mgmt.get("book_pct", 0.40))
                bf = round(min(t["rem"] - 0.15, t["rem"] * ai_bp), 2)
                mv_u = max(self._price_move_usd(t, price), 0.0)
                t["realized_r"] += bf * (mv_u / rk); t["realized_usd"] += bf * mv_u
                t["rem"] = round(t["rem"] - bf, 2)
                new_sl = float(mgmt.get("be_price") or (round(t["entry"] + max(lock_usd, 0.8), 2) if ib else round(t["entry"] - max(lock_usd, 0.8), 2)))
                t["sl"] = new_sl
                b_rsn = mgmt.get("book_reason") or "حجز أرباح ذكي"
                updates.append(("DYNAMIC_BOOK", round(price, 2), round(t["realized_r"], 2), mv_u, {"new_sl": new_sl, "book_pct": max(15, int(round(bf * 100))), "ai_reason": b_rsn}, f"💰 {b_rsn} ({int(round(bf*100))}%) + تأمين <code>{new_sl}</code>"))

            # 7) TP1 Partial Booking + Secure
            if not t["tp1_hit"] and ((ib and high >= t["tp1"]) or (not ib and low <= t["tp1"])):
                t["tp1_hit"] = True; t["secured_be"] = True
                book1 = min(float(t.get("tp1_book_pct", 0.50)), max(0.0, t["rem"] - 0.20))
                mv_u = abs(t["tp1"] - t["entry"])
                t["realized_r"] += book1 * (mv_u / rk); t["realized_usd"] += book1 * mv_u
                t["rem"] = round(max(0.15, t["rem"] - book1), 2)
                new_sl = round(t["entry"] + max(lock_usd, 1.0), 2) if ib else round(t["entry"] - max(lock_usd, 1.0), 2)
                t["sl"] = new_sl
                updates.append(("TP1_BOOK", t["tp1"], round(t["realized_r"], 2), mv_u, {"new_sl": new_sl, "book_pct": int(book1 * 100)}, f"💰 حجز أرباح {int(book1*100)}% عند TP1 + تأمين المتبقي ({int(t['rem']*100)}%) على <code>{new_sl}</code>"))

            # 8) TP2 Additional Booking + Lock SL at TP1
            if t["tp1_hit"] and not t["tp2_hit"] and ((ib and high >= t["tp2"]) or (not ib and low <= t["tp2"])):
                t["tp2_hit"] = True; t["trail_active"] = True
                book2 = min(float(t.get("tp2_book_pct", 0.30)), max(0.0, t["rem"] - 0.15))
                mv_u = abs(t["tp2"] - t["entry"])
                t["realized_r"] += book2 * (mv_u / rk); t["realized_usd"] += book2 * mv_u
                t["rem"] = round(max(0.10, t["rem"] - book2), 2)
                t["sl"] = t["tp1"]
                updates.append(("TP2_BOOK", t["tp2"], round(t["realized_r"], 2), mv_u, {"new_sl": t["tp1"], "book_pct": int(book2 * 100)}, f"🎯 حجز {int(book2*100)}% إضافية عند TP2 + رفع الستوب إلى TP1 (<code>{t['tp1']}</code>)"))

            # 9) Dynamic Trailing Stop after TP1
            if t["tp1_hit"]:
                trail_d = float(mgmt.get("ai_trail_dist") or t.get("trail_dist_usd", 2.80))
                cand_sl = round(high - trail_d, 2) if ib else round(low + trail_d, 2)
                if (cand_sl >= t["sl"] + config.TRAIL_STEP_USD) if ib else (cand_sl <= t["sl"] - config.TRAIL_STEP_USD):
                    t["sl"] = cand_sl; t["trail_active"] = True
                    mv_u = self._price_move_usd(t, price)
                    updates.append(("TRAIL_UPDATE", round(price, 2), round(t["realized_r"] + t["rem"] * max(fav_r, 0.0), 2), mv_u, {"new_sl": cand_sl}, f"🔒 تتبع متحرك — رفع الستوب إلى <code>{cand_sl}</code>"))

            # 10) Learned Hold-Time Exit
            eff_hold = min(max_hold_min, int(council.policy.get("learned_hold_min", max_hold_min)))
            if (now - t["opened_at"]) >= eff_hold * 60:
                mv_u = self._price_move_usd(t, price)
                tot_r = t["realized_r"] + t["rem"] * (mv_u / rk)
                tot_usd = t["realized_usd"] + t["rem"] * mv_u
                closed_stage = "TIME_EXIT"

        return updates, closed_stage, ex, tot_r, tot_usd

    def _step_autopsy(self, price: float, high: float, low: float, council: SupremeCouncil16, relay: RelayBridge, now: float) -> None:
        if not self.autopsy_watchlist:
            return
        keep = []
        for w in self.autopsy_watchlist:
            ib = w["side"] == "BUY"
            hit_tp1 = (high >= float(w["tp1"])) if ib else (low <= float(w["tp1"]))
            age = now - float(w["closed_at"])
            if hit_tp1:
                lesson = council.record_autopsy(w["side"], "TIGHT_SL", w.get("votes") or {})
                relay.emit({
                    "type": "LAB_REPORT",
                    "text": f"🔬 <b>تشريح ما بعد الستوب (#{w['trade_uid']}):</b>\n<blockquote>• السعر عاد وضرب TP1 (<code>{w['tp1']}</code>) بعد ضرب الستوب!\n• الإجراء التلقائي: {lesson} ✅</blockquote>",
                })
            elif age >= 900:
                lesson = council.record_autopsy(w["side"], "CONFIRMED_WRONG", w.get("votes") or {})
                print(f"[AUTOPSY] #{w['trade_uid']} -> {lesson}", flush=True)
            else:
                keep.append(w)
        self.autopsy_watchlist = keep[-5:]

    def step_all(
        self, price: float, high: float, low: float,
        brain: ApexDNABrain, council: SupremeCouncil16, council_res: Dict[str, Any],
        relay: RelayBridge, max_hold_min: int, stealth: bool
    ) -> None:
        now = time.time()
        self._step_autopsy(price, high, low, council, relay, now)

        keep_live = []
        for t in self.live_trades:
            if price <= 0 or abs(price - float(t["entry"])) / max(float(t["entry"]), 1.0) > 0.04 or (high - low) > max(35.0, float(t["risk"]) * 6.5):
                print(f"[SPIKE_GUARD] Ignored glitch tick px={price} h={high} l={low}", flush=True)
                keep_live.append(t)
                continue
            is_priv = bool(t.get("is_training", False)) or stealth
            updates, st, ex, tot_r, tot_usd = self._step_position(t, price, high, low, council, council_res, max_hold_min, now)
            pass  # [OKX_REMOVED]
            for u_st, u_px, u_r, u_usd, u_meta, u_note in updates:
                relay.emit({
                    "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
                    "stage": u_st, "price": u_px, "pnl_r": u_r, "pnl_usd": round(u_usd, 2), "pnl_pips": calc_pips(u_usd),
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": u_note, "is_training": is_priv, **u_meta,
                })
            if st:
                self.last_close_ts = now
                self._log(t, ex, st, tot_r, 2 if is_priv else 1)
                brain.set_genome_in_use(t["strategy_id"], False)
                if (not is_priv) and getattr(self, "trade_journal", None):
                    self.trade_journal.log_close(t["trade_uid"], tot_r, calc_pips(tot_usd), st)
                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=not is_priv, is_training=is_priv, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)
                if (not is_priv) and getattr(self, "drift_detector", None) and self.drift_detector.update(tot_r):
                    _dr = brain.force_learn_all_regimes()
                    print(f"[V47_DRIFT] Concept drift detected -> evolved gen #{_dr.get('generation')}", flush=True)
                    relay.emit({"type": "OMEGA_ALERT", "category": "evo_ai", "text": f"🌊 <b>كاشف تغيّر السوق (v47 Drift):</b>\n<blockquote>• تم رصد تحوّل إحصائي في سلوك الذهب وتفعيل إعادة تكيّف الجينات تلقائياً (جيل <code>#{_dr.get('generation')}</code>) ✅</blockquote>"})
                ci = council.learn_from_trade(
                    t["side"], tot_r, st, t["max_fav_r"], t["secured_be"], t["reentry_hit"],
                    t["tp1_hit"], t["tp2_hit"], t.get("council_votes") or {}, t.get("hour_utc", 0), now - t["opened_at"], is_live=not is_priv,
                )
                extra = f"✂️ {t['_close_reason']}\n" if t.get("_close_reason") else ""
                note = f"{extra}🧠 تعلّم شامل (#{li['online_updates']}) | تحديث {ci['agents_updated']} خبيراً\n📌 الدرس: {ci['lessons']}"
                if li.get("evolved_name"): note += f"\n🧬 ابتكار: {li['evolved_name']} (جيل {li['generation']})"
                relay.emit({
                    "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
                    "stage": st, "entry": round(float(t["entry"]), 2), "price": round(ex, 2), "is_final": True, "pnl_r": round(tot_r, 2), "pnl_usd": round(tot_usd, 2), "pnl_pips": calc_pips(tot_usd),
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note, "is_training": is_priv,
                })
                print(f"[CLOSE] {st} {t['side']} @ {round(ex,2)} ({calc_pips(tot_usd):+d} pips | {tot_r:+.2f}R) | {ci['lessons']}", flush=True)
                if (not is_priv) and (not __import__("os").path.exists(__import__("os").path.expanduser("~/Trading_bot_777/apex_v42_channel_clean.py"))) and (tot_r < -0.05 or st in ("SL_HIT", "EARLY_LOSS_CUT")):
                    try:
                        _sd39 = "🟢 شراء" if t.get("side") == "BUY" else "🔴 بيع"
                        _pips39 = calc_pips(tot_usd)
                        _les39 = str((ci or {}).get("lessons") or "تحديث أوزان الخبراء وذاكرة الأخطاء")
                        relay.emit({
                            "type": "LAB_REPORT",
                            "text": (
                                f"🧠 <b>تنبيه تعلّم بعد خسارة (#{t['trade_uid']}):</b>\n"
                                f"<blockquote>• الصفقة: {_sd39} | الإغلاق: <code>{round(ex, 2)}</code> ({_pips39:+d} نقطة | <code>{tot_r:+.2f}R</code>)\n"
                                f"• السبب: <code>{st}</code>\n"
                                f"• 📚 <b>سأتعلّم منها الآن:</b> {_les39}\n"
                                "• 🛡️ تم تسجيل الخطأ في الذاكرة وتفعيل المراقبة لتفادي تكراره ✅</blockquote>"
                            ),
                        })
                    except Exception:
                        pass
                if not is_priv:
                    import datetime as _dt36
                    _dcode = float(_dt36.datetime.now(_dt36.timezone.utc).strftime("%Y%m%d"))
                    if float(council.policy.get("daily_r_day", 0.0)) != _dcode:
                        council.policy["daily_r_day"] = _dcode
                        council.policy["daily_live_r"] = 0.0
                    council.policy["daily_live_r"] = round(float(council.policy.get("daily_live_r", 0.0)) + float(tot_r), 3)
                    council._save_policy()
                if st == "SL_HIT" and not is_priv:
                    self.autopsy_watchlist = (self.autopsy_watchlist + [{
                        "trade_uid": t["trade_uid"], "side": t["side"], "entry": t["entry"],
                        "sl": t["orig_sl"], "tp1": t["tp1"], "risk": t["risk"],
                        "closed_at": now, "votes": dict(t.get("council_votes") or {}),
                    }])[-5:]
            else:
                keep_live.append(t)
        self.live_trades = keep_live
        self._save_live_state()

        keep_tr = []
        for t in self.training_trades:
            _, st, ex, tot_r, tot_usd = self._step_position(t, price, high, low, council, council_res, max_hold_min, now)
            if st:
                self._log(t, ex, st, tot_r, 2)
                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=False, is_training=True, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)
                ci = council.learn_from_trade(
                    t["side"], tot_r, st, t["max_fav_r"], t["secured_be"], t["reentry_hit"],
                    t["tp1_hit"], t["tp2_hit"], t.get("council_votes") or {}, t.get("hour_utc", 0), now - t["opened_at"], is_live=False,
                )
                relay.emit({
                    "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
                    "stage": st, "price": round(ex, 2), "pnl_r": round(tot_r, 2), "pnl_usd": round(tot_usd, 2), "pnl_pips": calc_pips(tot_usd),
                    "strategy_name": t.get("strategy_name", t["strategy_id"]),
                    "note": f"🧪 تعليم سري (#{li['online_updates']}) | {ci['lessons']}", "is_training": True,
                })
            else:
                keep_tr.append(t)
        self.training_trades = keep_tr

        ks = []
        for s in self.shadow_trades:
            _, st, ex, tot_r, _ = self._step_position(s, price, high, low, council, council_res, max_hold_min, now)
            if st:
                self._log(s, ex, "SHADOW_CLOSE", tot_r, 0)
                brain.record_outcome(s["strategy_id"], s["side"], s["regime"], tot_r, s["feature_vec"], is_live=False, is_training=False, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)
                council.learn_from_trade(
                    s["side"], tot_r, st, s["max_fav_r"], s["secured_be"], s["reentry_hit"],
                    s["tp1_hit"], s["tp2_hit"], s.get("council_votes") or {}, s.get("hour_utc", 0), now - s["opened_at"], is_live=False,
                )
            else:
                ks.append(s)
        self.shadow_trades = ks

    def build_report(self, brain: ApexDNABrain, council: SupremeCouncil16) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute("SELECT stage, pnl_r FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)).fetchall()
            tr_rows = c.execute("SELECT pnl_r FROM trade_history WHERE day_key = ? AND is_live = 2", (utc_day(),)).fetchall()
        tot = len(rows); w = sum(1 for _, r in rows if r > 0.05); l = sum(1 for _, r in rows if r < -0.05)
        return {
            "type": "DAILY_REPORT", "total_trades": tot, "wins": w, "losses": l, "be_closes": tot - w - l,
            "win_rate": (100.0 * w / tot) if tot else 0.0, "net_r": sum(float(r) for _, r in rows),
            "training_today": len(tr_rows), "training_net_r": sum(float(r[0]) for r in tr_rows),
            "generations": brain.meta.get("generation", 1), "invented": brain.meta.get("invented_count", 0),
            "vetoed": brain.meta.get("vetoed_count", 0), "online_updates": brain.meta.get("online_updates", 0),
            "secure_saves": int(council.policy.get("secure_saves", 0)),
            "early_cuts_saved": round(council.policy.get("early_cuts_saved_r", 0.0), 2),
            "best_strategy": brain.best_strategy_summary(),
        }


def run_engine() -> None:
    try:
        import omega_weekend_guard as _owg
        if _owg.should_main_exit_for_weekend():
            print(_owg.weekend_status_banner(), flush=True)
            raise SystemExit(0)
    except SystemExit:
        raise
    except Exception as _owg_e:
        print(f'[OMEGA_WEEKEND_WARN] {_owg_e}', flush=True)
    feed = MarketFeed(config.DATA_TICKER)
    brain = ApexDNABrain(config.DB_PATH, config.STRATEGIES_PER_REGIME)
    council = SupremeCouncil16(config.DB_PATH)
    tracker = TradeTracker(config.DB_PATH)
    relay = RelayBridge()

    stealth_mode = bool(brain.meta.get("stealth_mode", False))
    quality_gate = bool(brain.meta.get("quality_gate", True))
    auto_bg_train = bool(brain.meta.get("auto_bg_train", True))
    news_guard = bool(brain.meta.get("news_guard", True))
    pace_key = str(brain.meta.get("pace_key", "FAST"))
    cons_key = str(brain.meta.get("cons_key", "AUTO"))
    if pace_key not in PACE_PRESETS: pace_key = "FAST"
    if cons_key not in CONSENSUS_LEVELS: cons_key = "AUTO"

    trade_journal = TradeJournal()
    feature_store = FeatureStore(config.DB_PATH)
    drift_detector = DriftDetector()
    shadow_arena = ShadowArena(config.DB_PATH)
    tracker.trade_journal = trade_journal
    tracker.drift_detector = drift_detector
    for _lt in tracker.live_trades:
        brain.set_genome_in_use(_lt.get('strategy_id', ''), True)
    _unconf = trade_journal.recover_unconfirmed()
    if _unconf:
        print(f'[V47_JOURNAL] Recovered {len(_unconf)} unconfirmed entry(s) on boot.', flush=True)
    _v47_last_5m = time.time()
    _v47_last_60m = time.time()
    last_rep = ""
    last_vec, last_reg, last_px, last_atr = None, "MEAN_REVERT", 0.0, 5.5
    last_council: Optional[Dict[str, Any]] = None

    print(f"🏛️ APEX-DNA v19.0 Supreme 16-Expert Council LIVE | {config.SYMBOL} | Pace={pace_key} | Cons={cons_key}", flush=True)

    while True:
        try:
            # [V46_LIVE_META_SYNC]
            try:
                with brain._conn() as _mc:
                    for _mk, _mv in _mc.execute("SELECT k, v FROM brain_meta WHERE k IN ('pace_key','cons_key')").fetchall():
                        _dv = json.loads(_mv)
                        if _mk == 'pace_key' and _dv in PACE_PRESETS:
                            pace_key = _dv; brain.meta['pace_key'] = _dv
                        elif _mk == 'cons_key' and _dv in CONSENSUS_LEVELS:
                            cons_key = _dv; brain.meta['cons_key'] = _dv
            except Exception:
                pass
            preset = PACE_PRESETS[pace_key]
            cons_cfg = CONSENSUS_LEVELS[cons_key]
            m1, m5 = feed.fetch_mtf()
            if m1 is not None and m5 is not None:
                last_vec, last_reg, last_px, last_atr = extract_features_and_regime(m1, m5)
                last_council = council.deliberate(m1, m5, news_guard=news_guard)
                tracker.step_all(last_px, float(m1["high"][-1]), float(m1["low"][-1]), brain, council, last_council, relay, preset["hold"], stealth_mode)

            for cmd in relay.poll_commands():
                act = str(cmd.get("action", "")).upper()
                rcid = cmd.get("chat_id")
                if act == "FORCE_EVOLVE":
                    res = brain.force_learn_all_regimes()
                    born_txt = "\n".join(f"  • <code>{b}</code>" for b in res["born"]) or "  • لا يوجد"
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"⚡ <b>تم التعليم الإجباري الشامل بنجاح!</b>\n<blockquote>• الجيل: <code>{res['generation']}</code> | عينات معادة: <code>{res['replayed_samples']}</code>\n• المبتكرة الآن:\n{born_txt}</blockquote>"})
                elif act == "DEEP_REPLAY":
                    res = brain.deep_replay_train(epochs=6)
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧠 <b>اكتمل التدريب العميق من الذاكرة!</b>\n<blockquote>• صفقات محللة: <code>{res['samples']}</code> | استراتيجيات مطوّرة: <code>{res['genomes_tuned']}</code></blockquote>"})
                elif act in ("FORCE_TRAIN_BUY", "FORCE_TRAIN_SELL", "FORCE_TRAIN_AUTO"):
                    if last_vec is None or last_px <= 0 or last_council is None:
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": "⏳ بانتظار أول شمعة حية."})
                    else:
                        plan = brain.force_training_plan(last_vec, last_reg, last_px, last_atr, act.replace("FORCE_TRAIN_", ""), council, last_council)
                        t_tr = tracker.open_training(plan)
                        relay.emit({"type": "SIGNAL_OPEN", "trade_uid": t_tr["trade_uid"], "symbol": config.SYMBOL, "is_training": True, "daily_index": tracker.today_training_count(), "daily_cap": config.MAX_TRAINING_TRADES, "chat_id": rcid, **{k: v for k, v in plan.items() if k != "feature_vec"}})
                elif act == "TOGGLE_STEALTH":
                    stealth_mode = not stealth_mode; brain.meta["stealth_mode"] = stealth_mode; brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🕵️ <b>التعليم السري:</b> {'مفعّل' if stealth_mode else 'متوقف'}"})
                elif act == "TOGGLE_BG_TRAIN":
                    auto_bg_train = not auto_bg_train; brain.meta["auto_bg_train"] = auto_bg_train; brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧪 <b>التدريب الخلفي:</b> {'مفعّل ✅' if auto_bg_train else 'متوقف ⏸️'}"})
                elif act == "TOGGLE_QUALITY_GATE":
                    quality_gate = not quality_gate; brain.meta["quality_gate"] = quality_gate; brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🛡️ <b>فلتر النضج:</b> {'مفعّل ✅' if quality_gate else 'متوقف ⏸️'}"})
                elif act == "TOGGLE_NEWS_GUARD":
                    news_guard = not news_guard; brain.meta["news_guard"] = news_guard; brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"📰 <b>حارس الأخبار:</b> {'مفعّل 🛡️' if news_guard else 'متوقف 🔓'}"})
                elif act.startswith("SET_PACE_"):
                    pk = act.replace("SET_PACE_", "")
                    if pk in PACE_PRESETS:
                        pace_key = pk; brain.meta["pace_key"] = pace_key; brain._save_meta()
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"⚙️ <b>تم تغيير الوتيرة إلى:</b> {PACE_PRESETS[pace_key]['label']}"})
                elif act.startswith("SET_CONS_"):
                    ck = act.replace("SET_CONS_", "")
                    if ck in CONSENSUS_LEVELS:
                        cons_key = ck; brain.meta["cons_key"] = cons_key; brain._save_meta()
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🗳️ <b>تم ضبط إجماع الخبراء الـ 16 إلى:</b> {CONSENSUS_LEVELS[cons_key]['label']}"})
                elif act == "FORCE_SECURE_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.manual_secure_live(last_px, relay)})
                elif act == "FORCE_BOOK_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.manual_book_live(last_px, relay)})
                elif act == "FORCE_CLOSE_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.force_close_live(last_px, brain, council, relay)})
                elif act == "RESET_LOSS_MEMORY":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧹 تم تنظيف <code>{brain.reset_loss_memory()}</code> بصمة من ذاكرة الخسائر."})
                elif act == "REQUEST_REPORT":
                    rep = tracker.build_report(brain, council); rep["chat_id"] = rcid; rep["private_only"] = True; relay.emit(rep)
                elif act == "REQUEST_STRATEGIES":
                    lines = [f"{i+1}. <b>{t['name']}</b> — {t['regime_ar']} | <code>{t['win_rate']}%</code> | <b>{t['total_r']:+.2f}R</b>" for i, t in enumerate(brain.top_strategies(6))]
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": "🏆 <b>أقوى استراتيجيات المختبر العربي:</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>"})
                elif act == "REQUEST_COUNCIL":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": council.council_dashboard_text()})
                elif act == "REQUEST_NEWS_CLOCK":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": council.news_clock_dashboard_text()})

            if m1 is None or m5 is None or last_vec is None or last_council is None:
                time.sleep(config.SCAN_INTERVAL_SEC); continue

            cnt = tracker.today_live_count()
            eff_cons_pct = (
                brain.compute_auto_consensus_pct(cnt, preset["min"], preset["max"])
                if cons_key == "AUTO"
                else float(cons_cfg["pct"])
            )

            if last_council.get("veto"):
                print(f"[NEWS_VETO] {last_council.get('veto_reason')}", flush=True)
            else:
                thr = brain.compute_dynamic_threshold(cnt, preset["min"], preset["max"], preset["base"], config.MIN_CONFIDENCE_THR, config.MAX_CONFIDENCE_THR)
                dec, sh = brain.evaluate(
                    last_vec, last_reg, last_px, last_atr, thr, council, last_council,
                    min_consensus_pct=eff_cons_pct, loss_veto_sim=config.LOSS_VETO_SIMILARITY, quality_gate=quality_gate,
                )
                for sp in sh:
                    tracker.open_shadow(sp)
                    shadow_arena.register_shadow(sp)
                if dec is None and last_council.get('side') in ('BUY', 'SELL') and float(last_council.get('agree_pct') or 0.0) >= 50.0:
                    brain.log_rejection({'side': last_council['side'], 'entry': last_px, 'regime': last_reg, 'agree_pct': last_council.get('agree_pct', 0.0)}, f'cons<{eff_cons_pct:.0f}%')

                if auto_bg_train and len(tracker.training_trades) < 2 and sh:
                    cand = sh[0]
                    if not any(t["strategy_id"] == cand["strategy_id"] for t in tracker.training_trades):
                        tracker.open_training(cand)

                if dec is not None and len(tracker.live_trades) == 0 and (time.time() - tracker.last_close_ts) >= preset["cool"]:
                    idx = cnt + 1
                    dec["is_training"] = stealth_mode
                    t_open = tracker.open_live(dec, idx)
                    brain.set_genome_in_use(dec.get('strategy_id', ''), True)
                    feature_store.snapshot(t_open['trade_uid'], last_vec, last_reg)
                    trade_journal.log_send(t_open['trade_uid'], dec)
                    trade_journal.log_confirm(t_open['trade_uid'], 'LIVE_PAPER')
                    relay.emit({
                        "type": "SIGNAL_OPEN", "trade_uid": t_open["trade_uid"], "symbol": config.SYMBOL,
                        "is_training": stealth_mode, "daily_index": idx, "daily_cap": preset["max"],
                        **{k: v for k, v in dec.items() if k != "feature_vec"},
                    })
                    print(f"[OPEN #{idx}] {dec['side']} @ {dec['entry']} SL={dec['sl']} TP1={dec['tp1']} | Cons={dec['council_agree_pct']}% (req {eff_cons_pct}%) | {dec['elapsed_ms']}ms", flush=True)

            active_info = "لا توجد صفقة مفتوحة"
            if tracker.live_trades:
                lt = tracker.live_trades[0]
                active_info = f"{'🟢 شراء' if lt['side']=='BUY' else '🔴 بيع'} @ {lt['entry']} (SL:{lt['sl']}){' [مؤمّنة 🛡️]' if lt['secured_be'] else ''}"

            relay.emit({
                "type": "HEARTBEAT", "price": round(last_px, 2), "regime": last_reg, "regime_ar": ar_regime(last_reg),
                "today_trades": tracker.today_live_count(), "today_training": tracker.today_training_count(),
                "open_trades": len(tracker.live_trades), "open_training": len(tracker.training_trades),
                "active_trade": active_info, "generation": brain.meta.get("generation", 1),
                "invented": brain.meta.get("invented_count", 0), "vetoed": brain.meta.get("vetoed_count", 0),
                "online_updates": brain.meta.get("online_updates", 0),
                "secure_saves": int(council.policy.get("secure_saves", 0)),
                "early_cuts": int(council.policy.get("early_cuts_count", 0)),
                "stealth_mode": stealth_mode, "auto_bg_train": auto_bg_train,
                "quality_gate": quality_gate, "news_guard": news_guard,
                "pace_key": pace_key, "pace_label": preset["label"],
                "cons_key": cons_key, "cons_label": f"{cons_cfg['label']} (حالياً ≥{eff_cons_pct:.0f}%)",
                "council_live": f"{last_council.get('side') or 'محايد'} ({last_council.get('agree_pct', 0):.0f}% | {last_council.get('elapsed_ms', 0)}ms)",
                "best_strategy": brain.best_strategy_summary(),
            })

            now_bg = datetime.now(BG_TZ); bd = bg_day()
            if now_bg.hour == config.REPORT_HOUR_BAGHDAD and last_rep != bd:
                relay.emit(tracker.build_report(brain, council)); last_rep = bd

        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"[LOOP_ERR] {e} | " + " / ".join(traceback.format_exc().strip().splitlines()[-3:]), flush=True)
        _now47 = time.time()
        if last_px > 1000.0 and (_now47 - _v47_last_5m) >= 300.0:
            _v47_last_5m = _now47
            shadow_arena.evaluate_pending(last_px)
            brain.evaluate_rejections(last_px, minutes_later=25)
        if (_now47 - _v47_last_60m) >= 3600.0:
            _v47_last_60m = _now47
            shadow_arena.promote_best(brain)
            gc.collect()
        time.sleep(config.SCAN_INTERVAL_SEC)
# === APEX_QUANT_V31_HOOK ===
def _install_v31_quant_main():
    try:
        from apex_quant_core import QUANT_CORE
    except Exception:
        return

    cls = globals().get("TradeTracker")
    if cls is None or getattr(cls, "_v31_quant_hooked", False):
        return

    for mname in ("_close_trade", "close_trade", "record_close", "finalize_trade"):
        orig = getattr(cls, mname, None)
        if callable(orig):
            def _make_close_wrapper(fn):
                def _wrapped(self, *args, **kwargs):
                    res = fn(self, *args, **kwargs)
                    try:
                        t = args[0] if args and isinstance(args[0], dict) else (res if isinstance(res, dict) else {})
                        if isinstance(t, dict):
                            QUANT_CORE.register_closed_trade(
                                trade_id=t.get("id", t.get("trade_id", int(time.time()))),
                                side=t.get("side", t.get("direction", "")),
                                entry=t.get("entry", t.get("entry_price", 0)),
                                sl=t.get("sl", t.get("stop_loss", 0)),
                                tp1=t.get("tp1", t.get("tp", 0)),
                                pnl_usd=t.get("pnl_usd", t.get("pnl", t.get("profit_usd", 0))),
                                exit_reason=t.get("close_reason", t.get("reason", kwargs.get("reason", ""))),
                                experts=str(t.get("experts", "")),
                            )
                    except Exception:
                        pass
                    return res
                return _wrapped
            setattr(cls, mname, _make_close_wrapper(orig))

    cls._v31_quant_hooked = True

_install_v31_quant_main()

if __name__ == "__main__":
    run_engine()

# [APEX_UPGRADE_V30]

# [APEX_UPGRADE_V31_DAY1]

# [APEX_UPGRADE_V36_ELITE]

# [APEX_UPGRADE_V39_OWNER_DM]

# [APEX_UPGRADE_V40_DM_ALERTS]
try:
    import apex_v40_alerts as _v40_mod
    _v40_mod.attach_main_v40(RelayBridge)
except Exception as _v40_err:
    print(f"[V40_HOOK_WARN:main.py] {_v40_err}", flush=True)
