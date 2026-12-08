#!/usr/bin/env python3
"""
APEX-DNA v17.0 — محرك مجلس الخبراء السبعة + التأمين الذكي وحجز الأرباح التلقائي
- 7 Specialist AI Agents analyze Gold simultaneously & learn from every closed trade
- Realistic Gold SL ($5–$9.5), Re-entry ($2.2–$4.8), TP1/TP2/TP3
- Explicit live alerts for: Early Break-Even Secure (تأمين الصفقة), TP1/TP2 Partial Profit Booking (حجز الأرباح),
  and Dynamic Trailing Stop (تتبع الربح المتحرك) — plus manual Secure/Book buttons from Telegram!
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

import config
from apex_brain import ApexDNABrain, ar_regime, extract_features_and_regime
from council_agents import MultiAgentCouncil
from market_feed import MarketFeed

BG_TZ = timezone(timedelta(hours=3))

PACE_PRESETS = {
    "FAST": {"label": "سريع جداً (45–65 صفقة)", "min": 45, "max": 65, "cap": 80, "cool": 20, "hold": 30, "base": 0.14},
    "BALANCED": {"label": "متوازن (30–45 صفقة)", "min": 30, "max": 45, "cap": 60, "cool": 35, "hold": 40, "base": 0.18},
    "SNIPER": {"label": "قناص دقيق (15–28 صفقة)", "min": 15, "max": 28, "cap": 38, "cool": 90, "hold": 55, "base": 0.25},
}


def utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def bg_day() -> str:
    return datetime.now(BG_TZ).strftime("%Y-%m-%d")


class RelayBridge:
    def __init__(self) -> None:
        self.s = requests.Session()
        self.hdr = {"X-Relay-Secret": config.RELAY_SECRET}
        config.QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, ev: Dict[str, Any]) -> bool:
        try:
            r = self.s.post(config.RELAY_URL, json=ev, headers=self.hdr, timeout=4)
            if r.status_code == 200 and r.json().get("ok"):
                return True
        except Exception:
            pass
        if ev.get("type") != "HEARTBEAT":
            with config.QUEUE_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return False

    def poll_commands(self) -> List[Dict[str, Any]]:
        try:
            r = self.s.get(config.RELAY_CMD_URL, headers=self.hdr, timeout=3)
            if r.status_code == 200:
                return r.json().get("commands") or []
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
            opened_at=time.time(),
            orig_sl=plan["sl"],
            risk=max(abs(plan["entry"] - plan["sl"]), 1.0),
            reentry_hit=False,
            secured_be=False,
            tp1_hit=False,
            tp2_hit=False,
            trail_active=False,
            last_trail_sl=plan["sl"],
            max_fav_r=0.0,
            realized_r=0.0,
            rem=1.0,
            daily_index=idx,
        )

    def open_live(self, plan: Dict[str, Any], idx: int) -> Dict[str, Any]:
        t = self._make_pos(plan, idx)
        self.live_trades.append(t)
        return t

    def open_training(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        t = self._make_pos(plan, 0)
        t["is_training"] = True
        self.training_trades.append(t)
        return t

    def open_shadow(self, plan: Dict[str, Any]) -> None:
        if any(s["strategy_id"] == plan["strategy_id"] for s in self.shadow_trades):
            return
        self.shadow_trades.append(self._make_pos(plan, 0))

    def _log(self, t: Dict[str, Any], px: float, stage: str, r: float, kind: int) -> None:
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                "INSERT INTO trade_history (day_key,ts_utc,strategy_id,regime,side,entry,exit_price,stage,pnl_r,is_live) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    utc_day(), datetime.now(timezone.utc).isoformat(), t["strategy_id"],
                    t["regime"], t["side"], t["entry"], px, stage, round(r, 4), kind,
                ),
            )

    def manual_secure_live(self, price: float, relay: RelayBridge) -> str:
        if not self.live_trades:
            return "لا توجد صفقة مفتوحة حالياً لتأمينها."
        t = self.live_trades[0]
        ib = t["side"] == "BUY"
        lock = float(t.get("be_lock_usd", 0.65))
        new_sl = round(t["entry"] + lock, 2) if ib else round(t["entry"] - lock, 2)
        in_profit = (price > new_sl + 0.2) if ib else (price < new_sl - 0.2)
        if not in_profit:
            new_sl = t["entry"]
        t["sl"] = new_sl
        t["secured_be"] = True
        relay.emit({
            "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": "EARLY_SECURE",
            "price": round(price, 2), "pnl_r": round(((price - t["entry"]) / t["risk"]) if ib else ((t["entry"] - price) / t["risk"]), 2),
            "strategy_id": t["strategy_id"], "strategy_name": t.get("strategy_name", t["strategy_id"]),
            "note": f"🛡️ تم تأمين الصفقة يدوياً — نقل الستوب إلى <code>{new_sl}</code> (دخول + حماية)",
            "is_training": bool(t.get("is_training", False)),
        })
        return f"🛡️ تم تأمين الصفقة ونقل الستوب إلى <code>{new_sl}</code> وإرسال الإشعار للجميع."

    def manual_book_live(self, price: float, relay: RelayBridge) -> str:
        if not self.live_trades:
            return "لا توجد صفقة مفتوحة حالياً لحجز أرباحها."
        t = self.live_trades[0]
        if t["rem"] <= 0.25:
            return "تم حجز معظم أرباح هذه الصفقة مسبقاً."
        ib = t["side"] == "BUY"
        cur_r = ((price - t["entry"]) / t["risk"]) if ib else ((t["entry"] - price) / t["risk"])
        book_frac = round(t["rem"] * 0.50, 2)
        t["realized_r"] += book_frac * cur_r
        t["rem"] = round(t["rem"] - book_frac, 2)
        lock = float(t.get("be_lock_usd", 0.65))
        t["sl"] = round(t["entry"] + lock, 2) if (ib and price > t["entry"] + lock) else (round(t["entry"] - lock, 2) if ((not ib) and price < t["entry"] - lock) else t["entry"])
        t["secured_be"] = True
        relay.emit({
            "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": "TP1_BOOK",
            "price": round(price, 2), "pnl_r": round(t["realized_r"], 2),
            "strategy_id": t["strategy_id"], "strategy_name": t.get("strategy_name", t["strategy_id"]),
            "note": f"💰 حجز أرباح يدوي ({int(book_frac*100)}% من العقد) + نقل الستوب للتأمين <code>{t['sl']}</code>",
            "is_training": bool(t.get("is_training", False)),
        })
        return f"💰 تم حجز أرباح {int(book_frac*100)}% عند <code>{round(price,2)}</code> وتأمين المتبقي عند <code>{t['sl']}</code>."

    def force_close_live(self, price: float, brain: ApexDNABrain, council: MultiAgentCouncil, relay: RelayBridge) -> str:
        if not self.live_trades:
            return "لا توجد صفقة منشورة مفتوحة حالياً لإغلاقها."
        t = self.live_trades.pop(0)
        ib = t["side"] == "BUY"
        mr = ((price - t["entry"]) / t["risk"]) if ib else ((t["entry"] - price) / t["risk"])
        tot = t["realized_r"] + t["rem"] * mr
        self.last_close_ts = time.time()
        self._log(t, price, "MANUAL_CLOSE", tot, 1)
        li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot, t["feature_vec"], is_live=True)
        ci = council.learn_from_trade(
            t["side"], tot, "MANUAL_CLOSE", t["max_fav_r"], t["secured_be"], t["tp1_hit"], t["tp2_hit"],
            t.get("council_votes") or {}, t.get("hour_utc", 0), is_live=True,
        )
        note = f"🧠 إغلاق يدوي — تعلّم الاستراتيجية (#{li['online_updates']}) + تحديث {ci['agents_updated']} خبراء"
        relay.emit({
            "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": "MANUAL_CLOSE",
            "price": round(price, 2), "pnl_r": round(tot, 2), "strategy_id": t["strategy_id"],
            "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note,
            "is_training": bool(t.get("is_training", False)),
        })
        return f"✅ تم إغلاق الصفقة عند <code>{round(price,2)}</code> بنتيجة <b>{tot:+.2f}R</b> وتحديث التعلم."

    def _step_position(self, t: Dict[str, Any], price: float, high: float, low: float, max_hold_min: int, now: float):
        ib = t["side"] == "BUY"
        rk = t["risk"]
        updates = []
        closed_stage = None
        ex = price
        tot = 0.0

        # Track Maximum Favorable Excursion (MFE) for securing-policy learning!
        fav_px = high if ib else low
        fav_r = ((fav_px - t["entry"]) / rk) if ib else ((t["entry"] - fav_px) / rk)
        if fav_r > t["max_fav_r"]:
            t["max_fav_r"] = round(fav_r, 3)

        # 1) Re-entry before TP1/Secure
        if not t["reentry_hit"] and not t["tp1_hit"] and not t["secured_be"]:
            if (ib and low <= t["reentry"]) or (not ib and high >= t["reentry"]):
                t["reentry_hit"] = True
                t["entry"] = round(0.5 * (t["entry"] + t["reentry"]), 2)
                updates.append(("REENTRY_FILLED", t["reentry"], 0.0, f"📌 تفعيل التعزيز — متوسط الدخول الجديد: <code>{t['entry']}</code>"))

        # 2) Check SL / Break-Even / Trailing Stop Hit
        if (ib and low <= t["sl"]) or (not ib and high >= t["sl"]):
            ex = t["sl"]
            mr = ((ex - t["entry"]) / rk) if ib else ((t["entry"] - ex) / rk)
            tot = t["realized_r"] + t["rem"] * mr
            if t["trail_active"]:
                closed_stage = "TRAIL_HIT"
            elif t["secured_be"] or t["tp1_hit"]:
                closed_stage = "BE_HIT"
            else:
                closed_stage = "SL_HIT"

        # 3) Check TP3 Full Completion
        elif (ib and high >= t["tp3"]) or (not ib and low <= t["tp3"]):
            ex = t["tp3"]
            tot = t["realized_r"] + t["rem"] * (abs(t["tp3"] - t["entry"]) / rk)
            closed_stage = "TP3_HIT"

        else:
            # 4) Early Break-Even Securing (تأمين الصفقة المبكر قبل TP1)
            early_r = float(t.get("early_be_r", 0.55))
            lock_usd = float(t.get("be_lock_usd", 0.65))
            if not t["secured_be"] and not t["tp1_hit"] and fav_r >= early_r:
                t["secured_be"] = True
                new_sl = round(t["entry"] + lock_usd, 2) if ib else round(t["entry"] - lock_usd, 2)
                t["sl"] = new_sl
                updates.append((
                    "EARLY_SECURE", round(price, 2), round(fav_r, 2),
                    f"🛡️ نقل الستوب للتأمين على <code>{new_sl}</code> (دخول + ربح مضمون ${lock_usd:.2f})",
                ))

            # 5) TP1 Hit -> Partial Profit Booking (حجز الأرباح الجزئي) + Secure
            if not t["tp1_hit"] and ((ib and high >= t["tp1"]) or (not ib and low <= t["tp1"])):
                t["tp1_hit"] = True
                t["secured_be"] = True
                book1 = float(t.get("tp1_book_pct", 0.50))
                tp1_r = abs(t["tp1"] - t["entry"]) / rk
                t["realized_r"] += book1 * tp1_r
                t["rem"] = round(max(0.10, 1.0 - book1), 2)
                new_sl = round(t["entry"] + max(lock_usd, 1.0), 2) if ib else round(t["entry"] - max(lock_usd, 1.0), 2)
                t["sl"] = new_sl
                t["last_trail_sl"] = new_sl
                updates.append((
                    "TP1_BOOK", t["tp1"], round(t["realized_r"], 2),
                    f"💰 حجز أرباح {int(book1*100)}% من العقد + تأمين المتبقي ({int(t['rem']*100)}%) على <code>{new_sl}</code>",
                ))

            # 6) TP2 Hit -> Additional Profit Booking + Lock SL at TP1
            if t["tp1_hit"] and not t["tp2_hit"] and ((ib and high >= t["tp2"]) or (not ib and low <= t["tp2"])):
                t["tp2_hit"] = True
                t["trail_active"] = True
                book2 = min(float(t.get("tp2_book_pct", 0.30)), max(0.0, t["rem"] - 0.15))
                tp2_r = abs(t["tp2"] - t["entry"]) / rk
                t["realized_r"] += book2 * tp2_r
                t["rem"] = round(max(0.10, t["rem"] - book2), 2)
                t["sl"] = t["tp1"]
                t["last_trail_sl"] = t["tp1"]
                updates.append((
                    "TP2_BOOK", t["tp2"], round(t["realized_r"], 2),
                    f"🎯 حجز {int(book2*100)}% أرباح إضافية + رفع الستوب إلى TP1 (<code>{t['tp1']}</code>)",
                ))

            # 7) Dynamic Trailing Stop after TP1 (تتبع الربح المتحرك)
            if t["tp1_hit"]:
                trail_d = float(t.get("trail_dist_usd", 3.20))
                cand_sl = round(high - trail_d, 2) if ib else round(low + trail_d, 2)
                improved = (cand_sl >= t["sl"] + config.TRAIL_STEP_USD) if ib else (cand_sl <= t["sl"] - config.TRAIL_STEP_USD)
                if improved:
                    t["sl"] = cand_sl
                    t["trail_active"] = True
                    t["last_trail_sl"] = cand_sl
                    updates.append((
                        "TRAIL_UPDATE", round(price, 2), round(t["realized_r"] + t["rem"] * max(fav_r, 0.0), 2),
                        f"🔒 رفع ستوب حماية الأرباح تلقائياً إلى <code>{cand_sl}</code>",
                    ))

            # 8) Smart Time-Stop
            if (now - t["opened_at"]) >= max_hold_min * 60:
                mr = ((price - t["entry"]) / rk) if ib else ((t["entry"] - price) / rk)
                tot = t["realized_r"] + t["rem"] * mr
                closed_stage = "TIME_EXIT"

        return updates, closed_stage, ex, tot

    def step_all(
        self,
        price: float,
        high: float,
        low: float,
        brain: ApexDNABrain,
        council: MultiAgentCouncil,
        relay: RelayBridge,
        max_hold_min: int,
        stealth: bool,
    ) -> None:
        now = time.time()

        # 1) Live trade (strictly 1-by-1)
        keep_live = []
        for t in self.live_trades:
            is_priv = bool(t.get("is_training", False)) or stealth
            updates, st, ex, tot = self._step_position(t, price, high, low, max_hold_min, now)
            for u_st, u_px, u_r, u_note in updates:
                relay.emit({
                    "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": u_st,
                    "price": u_px, "pnl_r": u_r, "strategy_id": t["strategy_id"],
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": u_note,
                    "is_training": is_priv,
                })
            if st:
                self.last_close_ts = now
                self._log(t, ex, st, tot, 2 if is_priv else 1)
                li = brain.record_outcome(
                    t["strategy_id"], t["side"], t["regime"], tot, t["feature_vec"],
                    is_live=not is_priv, is_training=is_priv,
                    evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE,
                )
                ci = council.learn_from_trade(
                    t["side"], tot, st, t["max_fav_r"], t["secured_be"], t["tp1_hit"], t["tp2_hit"],
                    t.get("council_votes") or {}, t.get("hour_utc", 0), is_live=not is_priv,
                )
                note = (
                    f"🧠 تعلّم فوري (#{li['online_updates']}) | تحديث أوزان {ci['agents_updated']} خبراء + ساعة التداول"
                )
                if ci.get("policy_note"):
                    note += f"\n🛡️ تعلّم التأمين: {ci['policy_note']}"
                if li.get("evolved_name"):
                    note += f"\n🧬 ابتكار استراتيجية: {li['evolved_name']} (جيل {li['generation']})"
                relay.emit({
                    "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": st,
                    "price": round(ex, 2), "pnl_r": round(tot, 2), "strategy_id": t["strategy_id"],
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note,
                    "is_training": is_priv,
                })
                print(f"[CLOSE] {st} {t['side']} @ {round(ex,2)} ({tot:+.2f}R) | {t.get('strategy_name')}", flush=True)
            else:
                keep_live.append(t)
        self.live_trades = keep_live

        # 2) Unpublished Active Training Trades
        keep_tr = []
        for t in self.training_trades:
            _, st, ex, tot = self._step_position(t, price, high, low, max_hold_min, now)
            if st:
                self._log(t, ex, st, tot, 2)
                li = brain.record_outcome(
                    t["strategy_id"], t["side"], t["regime"], tot, t["feature_vec"],
                    is_live=False, is_training=True,
                    evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE,
                )
                ci = council.learn_from_trade(
                    t["side"], tot, st, t["max_fav_r"], t["secured_be"], t["tp1_hit"], t["tp2_hit"],
                    t.get("council_votes") or {}, t.get("hour_utc", 0), is_live=False,
                )
                note = f"🧪 تعليم سري (#{li['online_updates']}) | تحديث {ci['agents_updated']} خبراء"
                if ci.get("policy_note"):
                    note += f" | {ci['policy_note']}"
                relay.emit({
                    "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": st,
                    "price": round(ex, 2), "pnl_r": round(tot, 2), "strategy_id": t["strategy_id"],
                    "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note,
                    "is_training": True,
                })
            else:
                keep_tr.append(t)
        self.training_trades = keep_tr

        # 3) Silent Shadow Arena
        ks = []
        for s in self.shadow_trades:
            _, st, ex, tot = self._step_position(s, price, high, low, max_hold_min, now)
            if st:
                self._log(s, ex, "SHADOW_CLOSE", tot, 0)
                brain.record_outcome(
                    s["strategy_id"], s["side"], s["regime"], tot, s["feature_vec"],
                    is_live=False, is_training=False,
                    evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE,
                )
                council.learn_from_trade(
                    s["side"], tot, st, s["max_fav_r"], s["secured_be"], s["tp1_hit"], s["tp2_hit"],
                    s.get("council_votes") or {}, s.get("hour_utc", 0), is_live=False,
                )
            else:
                ks.append(s)
        self.shadow_trades = ks

    def build_report(self, brain: ApexDNABrain, council: MultiAgentCouncil) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute("SELECT stage, pnl_r FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)).fetchall()
            tr_rows = c.execute("SELECT pnl_r FROM trade_history WHERE day_key = ? AND is_live = 2", (utc_day(),)).fetchall()
        tot = len(rows)
        w = sum(1 for _, r in rows if r > 0.05)
        l = sum(1 for _, r in rows if r < -0.05)
        return {
            "type": "DAILY_REPORT",
            "total_trades": tot,
            "wins": w,
            "losses": l,
            "be_closes": tot - w - l,
            "win_rate": (100.0 * w / tot) if tot else 0.0,
            "net_r": sum(float(r) for _, r in rows),
            "training_today": len(tr_rows),
            "training_net_r": sum(float(r[0]) for r in tr_rows),
            "generations": brain.meta.get("generation", 1),
            "invented": brain.meta.get("invented_count", 0),
            "vetoed": brain.meta.get("vetoed_count", 0),
            "online_updates": brain.meta.get("online_updates", 0),
            "secure_saves": int(council.securing_policy.get("secure_saves", 0)),
            "best_strategy": brain.best_strategy_summary(),
        }


def run_engine() -> None:
    feed = MarketFeed(config.DATA_TICKER)
    brain = ApexDNABrain(config.DB_PATH, config.STRATEGIES_PER_REGIME)
    council = MultiAgentCouncil(config.DB_PATH)
    tracker = TradeTracker(config.DB_PATH)
    relay = RelayBridge()

    stealth_mode = bool(brain.meta.get("stealth_mode", False))
    quality_gate = bool(brain.meta.get("quality_gate", True))
    auto_bg_train = bool(brain.meta.get("auto_bg_train", True))
    news_guard = bool(brain.meta.get("news_guard", True))
    pace_key = str(brain.meta.get("pace_key", "FAST"))
    if pace_key not in PACE_PRESETS:
        pace_key = "FAST"

    last_rep = ""
    last_vec, last_reg, last_px, last_atr = None, "MEAN_REVERT", 0.0, 6.0
    last_council: Optional[Dict[str, Any]] = None

    print(f"🏛️ APEX-DNA v17.0 Multi-Agent Council LIVE | {config.SYMBOL} | 7 Specialist Bots", flush=True)

    while True:
        try:
            preset = PACE_PRESETS[pace_key]
            m1, m5 = feed.fetch_mtf()
            if m1 is not None and m5 is not None:
                last_vec, last_reg, last_px, last_atr = extract_features_and_regime(m1, m5)
                last_council = council.deliberate(m1, m5, news_guard=news_guard)
                tracker.step_all(last_px, float(m1["high"][-1]), float(m1["low"][-1]), brain, council, relay, preset["hold"], stealth_mode)

            # Process live commands from Telegram Control Panel
            for cmd in relay.poll_commands():
                act = str(cmd.get("action", "")).upper()
                rcid = cmd.get("chat_id")

                if act == "FORCE_EVOLVE":
                    res = brain.force_learn_all_regimes()
                    born_txt = "\n".join(f"  • <code>{b}</code>" for b in res["born"]) or "  • لا يوجد"
                    relay.emit({
                        "type": "LAB_REPORT", "chat_id": rcid,
                        "text": (
                            f"⚡ <b>تم تنفيذ التعليم الإجباري الشامل بنجاح!</b>\n<blockquote>"
                            f"• الجيل الحالي: <code>{res['generation']}</code>\n"
                            f"• عينات الذاكرة المُعاد تدريبها: <code>{res['replayed_samples']}</code>\n"
                            f"• استراتيجيات مُحسّنة: <code>{res['genomes_tuned']}</code>\n"
                            f"• الاستراتيجيات المبتكرة الآن:\n{born_txt}</blockquote>"
                        ),
                    })
                elif act == "DEEP_REPLAY":
                    res = brain.deep_replay_train(epochs=6)
                    relay.emit({
                        "type": "LAB_REPORT", "chat_id": rcid,
                        "text": (
                            f"🧠 <b>اكتملت جلسة التدريب العميق من الذاكرة!</b>\n<blockquote>"
                            f"• صفقات الذاكرة المحلّلة: <code>{res['samples']}</code>\n"
                            f"• الاستراتيجيات التي تطوّرت أوزانها: <code>{res['genomes_tuned']}</code>\n"
                            f"• إجمالي التحديثات الذكية: <code>{brain.meta.get('online_updates', 0)}</code></blockquote>"
                        ),
                    })
                elif act in ("FORCE_TRAIN_BUY", "FORCE_TRAIN_SELL", "FORCE_TRAIN_AUTO"):
                    if last_vec is None or last_px <= 0:
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": "⏳ بانتظار أول شمعة حية."})
                    else:
                        fside = act.replace("FORCE_TRAIN_", "")
                        plan = brain.force_training_plan(last_vec, last_reg, last_px, last_atr, fside, last_council)
                        tracker.open_training(plan)
                        relay.emit({
                            "type": "SIGNAL_OPEN", "symbol": config.SYMBOL, "is_training": True,
                            "daily_index": tracker.today_training_count(), "daily_cap": config.MAX_TRAINING_TRADES,
                            "chat_id": rcid, **{k: v for k, v in plan.items() if k != "feature_vec"},
                        })
                elif act == "TOGGLE_STEALTH":
                    stealth_mode = not stealth_mode
                    brain.meta["stealth_mode"] = stealth_mode
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🕵️ <b>وضع التدريب السري:</b> {'مفعّل (للتعليم فقط)' if stealth_mode else 'متوقف (النشر فعّال)'}"})
                elif act == "TOGGLE_BG_TRAIN":
                    auto_bg_train = not auto_bg_train
                    brain.meta["auto_bg_train"] = auto_bg_train
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧪 <b>التدريب الخلفي التلقائي:</b> {'مفعّل ✅' if auto_bg_train else 'متوقف ⏸️'}"})
                elif act == "TOGGLE_QUALITY_GATE":
                    quality_gate = not quality_gate
                    brain.meta["quality_gate"] = quality_gate
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🛡️ <b>فلتر نضج الاستراتيجيات:</b> {'مفعّل ✅' if quality_gate else 'متوقف ⏸️'}"})
                elif act == "TOGGLE_NEWS_GUARD":
                    news_guard = not news_guard
                    brain.meta["news_guard"] = news_guard
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"📰 <b>حارس الأخبار الاقتصادية:</b> {'مفعّل 🛡️' if news_guard else 'متوقف 🔓'}"})
                elif act.startswith("SET_PACE_"):
                    pk = act.replace("SET_PACE_", "")
                    if pk in PACE_PRESETS:
                        pace_key = pk
                        brain.meta["pace_key"] = pace_key
                        brain._save_meta()
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"⚙️ <b>تم تغيير الوتيرة إلى:</b> {PACE_PRESETS[pace_key]['label']}"})
                elif act == "FORCE_SECURE_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.manual_secure_live(last_px, relay)})
                elif act == "FORCE_BOOK_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.manual_book_live(last_px, relay)})
                elif act == "FORCE_CLOSE_LIVE":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": tracker.force_close_live(last_px, brain, council, relay)})
                elif act == "RESET_LOSS_MEMORY":
                    cleared = brain.reset_loss_memory()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧹 تم تنظيف <code>{cleared}</code> بصمة من ذاكرة الخسائر."})
                elif act == "REQUEST_REPORT":
                    rep = tracker.build_report(brain, council)
                    rep["chat_id"] = rcid
                    rep["private_only"] = True
                    relay.emit(rep)
                elif act == "REQUEST_STRATEGIES":
                    tops = brain.top_strategies(6)
                    lines = [
                        f"{i+1}. <b>{t['name']}</b> — {t['regime_ar']}\n"
                        f"   النوع: <code>{t['logic_ar']}</code> | صفقات: <code>{t['trades']}</code> | نجاح: <b>{t['win_rate']}%</b> | صافي: <b>{t['total_r']:+.2f}R</b>"
                        for i, t in enumerate(tops)
                    ]
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": "🏆 <b>أقوى استراتيجيات المختبر العربي:</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>"})
                elif act == "REQUEST_COUNCIL":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": council.council_dashboard_text()})
                elif act == "REQUEST_NEWS_CLOCK":
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": council.news_clock_dashboard_text()})

            if m1 is None or m5 is None or last_vec is None or last_council is None:
                time.sleep(config.SCAN_INTERVAL_SEC)
                continue

            # If News Agent issued a HARD VETO, skip opening new live trade
            if last_council.get("veto"):
                print(f"[NEWS_VETO] {last_council.get('veto_reason')}", flush=True)
            else:
                cnt = tracker.today_live_count()
                thr = brain.compute_dynamic_threshold(
                    cnt, preset["min"], preset["max"], preset["base"], config.MIN_CONFIDENCE_THR, config.MAX_CONFIDENCE_THR
                )
                dec, sh = brain.evaluate(
                    last_vec, last_reg, last_px, last_atr, thr, config.LOSS_VETO_SIMILARITY, quality_gate, last_council
                )
                for sp in sh:
                    tracker.open_shadow(sp)

                if auto_bg_train and len(tracker.training_trades) < 2 and sh:
                    cand = sh[0]
                    if not any(t["strategy_id"] == cand["strategy_id"] for t in tracker.training_trades):
                        tracker.open_training(cand)

                # Strictly 1-by-1 published live trade
                if (
                    dec is not None
                    and len(tracker.live_trades) == 0
                    and cnt < preset["cap"]
                    and (time.time() - tracker.last_close_ts) >= preset["cool"]
                ):
                    idx = cnt + 1
                    dec["is_training"] = stealth_mode
                    tracker.open_live(dec, idx)
                    relay.emit({
                        "type": "SIGNAL_OPEN", "symbol": config.SYMBOL, "is_training": stealth_mode,
                        "daily_index": idx, "daily_cap": preset["max"],
                        **{k: v for k, v in dec.items() if k != "feature_vec"},
                    })
                    print(
                        f"[OPEN #{idx}] {dec['side']} @ {dec['entry']} SL={dec['sl']} TP1={dec['tp1']} | "
                        f"Council {dec['council_agree']}/{dec['council_total']} | {dec['strategy_name']}",
                        flush=True,
                    )

            # Rich Heartbeat to Relay Bot
            active_info = "لا توجد صفقة مفتوحة"
            if tracker.live_trades:
                lt = tracker.live_trades[0]
                sec_tag = " [مؤمّنة 🛡️]" if lt["secured_be"] else ""
                active_info = f"{'🟢 شراء' if lt['side']=='BUY' else '🔴 بيع'} @ {lt['entry']} (SL:{lt['sl']}){sec_tag}"
            relay.emit({
                "type": "HEARTBEAT",
                "price": round(last_px, 2),
                "regime": last_reg,
                "regime_ar": ar_regime(last_reg),
                "today_trades": tracker.today_live_count(),
                "today_training": tracker.today_training_count(),
                "open_trades": len(tracker.live_trades),
                "open_training": len(tracker.training_trades),
                "active_trade": active_info,
                "generation": brain.meta.get("generation", 1),
                "invented": brain.meta.get("invented_count", 0),
                "vetoed": brain.meta.get("vetoed_count", 0),
                "online_updates": brain.meta.get("online_updates", 0),
                "secure_saves": int(council.securing_policy.get("secure_saves", 0)),
                "stealth_mode": stealth_mode,
                "auto_bg_train": auto_bg_train,
                "quality_gate": quality_gate,
                "news_guard": news_guard,
                "pace_key": pace_key,
                "pace_label": preset["label"],
                "best_strategy": brain.best_strategy_summary(),
            })

            now_bg = datetime.now(BG_TZ)
            bd = bg_day()
            if now_bg.hour == config.REPORT_HOUR_BAGHDAD and last_rep != bd:
                relay.emit(tracker.build_report(brain, council))
                last_rep = bd

        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"[LOOP_ERR] {e}", flush=True)
        time.sleep(config.SCAN_INTERVAL_SEC)


if __name__ == "__main__":
    run_engine()
