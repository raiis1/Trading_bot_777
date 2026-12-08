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
from apex_brain import ApexDNABrain, ar_regime, extract_features_and_regime
from council_agents import SupremeCouncil16
from market_feed import MarketFeed

BG_TZ = timezone(timedelta(hours=3))

PACE_PRESETS = {
    "FAST": {"label": "سريع (45–55 صفقة/يوم)", "min": 45, "max": 55, "cap": 75, "cool": 15, "hold": 24, "base": 0.13},
    "BALANCED": {"label": "متوازن (30–45 صفقة/يوم)", "min": 30, "max": 45, "cap": 60, "cool": 30, "hold": 34, "base": 0.17},
    "SNIPER": {"label": "قناص دقيق (18–28 صفقة/يوم)", "min": 18, "max": 28, "cap": 38, "cool": 80, "hold": 48, "base": 0.24},
}

CONSENSUS_LEVELS = {
    "AUTO": {"pct": 0, "label": "⚡ تلقائي ذكي (لتحقيق 45–55 صفقة)"},
    "FLEX": {"pct": 62, "label": "🗳️ مرن ثابت (≥62%)"},
    "STRONG": {"pct": 70, "label": "🗳️ قوي ثابت (≥70%)"},
    "STRICT": {"pct": 78, "label": "🏛️ صارم ثابت (≥78%)"},
}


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


class TradeTracker:
    def __init__(self, db_path) -> None:
        self.db_path = db_path
        self.live_trades: List[Dict[str, Any]] = []
        self.training_trades: List[Dict[str, Any]] = []
        self.shadow_trades: List[Dict[str, Any]] = []
        self.last_close_ts: float = 0.0
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS trade_history ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, day_key TEXT, ts_utc TEXT, "
                "strategy_id TEXT, regime TEXT, side TEXT, entry REAL, exit_price REAL, "
                "stage TEXT, pnl_r REAL, is_live INTEGER)"
            )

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
        t = self._make_pos(plan, idx); self.live_trades.append(t); return t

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
        if not self.live_trades: return "لا توجد صفقة منشورة مفتوحة حالياً لإغلاقها."
        t = self.live_trades.pop(0)
        mv_usd = self._price_move_usd(t, price)
        tot_r = t["realized_r"] + t["rem"] * (mv_usd / t["risk"])
        tot_usd = t["realized_usd"] + t["rem"] * mv_usd
        self.last_close_ts = time.time()
        self._log(t, price, "MANUAL_CLOSE", tot_r, 1)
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
        cur_mv = ((price - t["entry"]) if t["side"] == "BUY" else (t["entry"] - price))
        near_tp1 = abs(t["tp1"] - t["entry"]) * 0.72
        retrace = ((not t.get("tp1_hit")) and (not t.get("dyn_booked")) and (fav_usd >= max(near_tp1, 20.0)) and (cur_mv >= 15.0) and ((fav_usd - cur_mv) >= 5.0))
        if (not t.get("secured_be")) and ((fav_r >= (30.0 / rk)) or (fav_usd >= 30.0)):
            mgmt["dynamic_secure"] = True

        # 1) Smart Voted Re-entry
        if not t["reentry_hit"] and not t["reentry_vetoed"] and not t["tp1_hit"] and not t["secured_be"]:
            if (ib and low <= t["reentry"]) or (not ib and high >= t["reentry"]):
                if mgmt["allow_reentry"]:
                    t["reentry_hit"] = True
                    t["entry"] = round(0.5 * (t["entry"] + t["reentry"]), 2)
                    updates.append(("REENTRY_FILLED", t["reentry"], 0.0, 0.0, {"avg_entry": t["entry"]}, f"⚡ موافقة الخبراء على التعزيز — متوسط الدخول الجديد: <code>{t['entry']}</code>"))
                else:
                    t["reentry_vetoed"] = True
                    council.policy["reentry_blocked"] += 1.0; council._save_policy()
                    mv_u = self._price_move_usd(t, price)
                    updates.append(("REENTRY_VETOED", round(price, 2), mgmt["cur_r"], mv_u, {}, f"🚫 {mgmt['reentry_reason']}"))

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
                new_sl = round(t["entry"] + lock_usd, 2) if ib else round(t["entry"] - lock_usd, 2)
                t["sl"] = new_sl
                mv_u = self._price_move_usd(t, price)
                updates.append(("EARLY_SECURE", round(price, 2), round(fav_r, 2), mv_u, {"new_sl": new_sl}, f"🛡️ تم تأمين الصفقة بعد وصولها +300 نقطة — نقل الستوب إلى <code>{new_sl}</code>"))

            # 6) Dynamic Early Partial Profit Booking
            if (mgmt["dynamic_book"] or retrace) and not t["dyn_booked"] and t["rem"] > 0.35:
                t["dyn_booked"] = True; t["secured_be"] = True
                bf = round(t["rem"] * 0.40, 2); mv_u = max(self._price_move_usd(t, price), 0.0)
                t["realized_r"] += bf * (mv_u / rk); t["realized_usd"] += bf * mv_u
                t["rem"] = round(t["rem"] - bf, 2)
                new_sl = round(t["entry"] + max(lock_usd, 0.8), 2) if ib else round(t["entry"] - max(lock_usd, 0.8), 2)
                t["sl"] = new_sl
                updates.append(("DYNAMIC_BOOK", round(price, 2), round(t["realized_r"], 2), mv_u, {"new_sl": new_sl, "book_pct": int(bf * 100)}, f"💰 {mgmt['book_reason']} ({int(bf*100)}%) + تأمين <code>{new_sl}</code>"))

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
                trail_d = float(t.get("trail_dist_usd", 2.80))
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

    def step_all(
        self, price: float, high: float, low: float,
        brain: ApexDNABrain, council: SupremeCouncil16, council_res: Dict[str, Any],
        relay: RelayBridge, max_hold_min: int, stealth: bool
    ) -> None:
        now = time.time()

        keep_live = []
        for t in self.live_trades:
            is_priv = bool(t.get("is_training", False)) or stealth
            updates, st, ex, tot_r, tot_usd = self._step_position(t, price, high, low, council, council_res, max_hold_min, now)
            for u_st, u_px, u_r, u_usd, u_meta, u_note in updates:
                relay.emit({
                    "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
                    "stage": u_st, "price": u_px, "pnl_r": u_r, "pnl_usd": round(u_usd, 2), "pnl_pips": calc_pips(u_usd),
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": u_note, "is_training": is_priv, **u_meta,
                })
            if st:
                self.last_close_ts = now
                self._log(t, ex, st, tot_r, 2 if is_priv else 1)
                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot_r, t["feature_vec"], is_live=not is_priv, is_training=is_priv, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE)
                ci = council.learn_from_trade(
                    t["side"], tot_r, st, t["max_fav_r"], t["secured_be"], t["reentry_hit"],
                    t["tp1_hit"], t["tp2_hit"], t.get("council_votes") or {}, t.get("hour_utc", 0), now - t["opened_at"], is_live=not is_priv,
                )
                extra = f"✂️ {t['_close_reason']}\n" if t.get("_close_reason") else ""
                note = f"{extra}🧠 تعلّم شامل (#{li['online_updates']}) | تحديث {ci['agents_updated']} خبيراً\n📌 الدرس: {ci['lessons']}"
                if li.get("evolved_name"): note += f"\n🧬 ابتكار: {li['evolved_name']} (جيل {li['generation']})"
                relay.emit({
                    "type": "TRADE_UPDATE", "trade_uid": t["trade_uid"], "symbol": config.SYMBOL, "side": t["side"],
                    "stage": st, "price": round(ex, 2), "pnl_r": round(tot_r, 2), "pnl_usd": round(tot_usd, 2), "pnl_pips": calc_pips(tot_usd),
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note, "is_training": is_priv,
                })
                print(f"[CLOSE] {st} {t['side']} @ {round(ex,2)} ({calc_pips(tot_usd):+d} pips | {tot_r:+.2f}R) | {ci['lessons']}", flush=True)
            else:
                keep_live.append(t)
        self.live_trades = keep_live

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

    last_rep = ""
    last_vec, last_reg, last_px, last_atr = None, "MEAN_REVERT", 0.0, 5.5
    last_council: Optional[Dict[str, Any]] = None

    print(f"🏛️ APEX-DNA v19.0 Supreme 16-Expert Council LIVE | {config.SYMBOL} | Pace={pace_key} | Cons={cons_key}", flush=True)

    while True:
        try:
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
                for sp in sh: tracker.open_shadow(sp)

                if auto_bg_train and len(tracker.training_trades) < 2 and sh:
                    cand = sh[0]
                    if not any(t["strategy_id"] == cand["strategy_id"] for t in tracker.training_trades):
                        tracker.open_training(cand)

                if dec is not None and len(tracker.live_trades) == 0 and cnt < preset["cap"] and (time.time() - tracker.last_close_ts) >= preset["cool"]:
                    idx = cnt + 1
                    dec["is_training"] = stealth_mode
                    t_open = tracker.open_live(dec, idx)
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
            print(f"[LOOP_ERR] {e}", flush=True)
        time.sleep(config.SCAN_INTERVAL_SEC)


if __name__ == "__main__":
    run_engine()
