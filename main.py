#!/usr/bin/env python3
"""
APEX-DNA v16.0 — Autonomous Sequential Engine + Arabic Learning Lab
Features:
  - Strictly 1-by-1 published live trade completion before opening the next
  - Parallel Hidden Training Trades (unpublished) + Forced Training Trades from Telegram
  - Stealth Training Mode (learn live without publishing to Channel/Viewers)
  - Live bidirectional command polling from isolated tg_relay_bot.py
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

import config
from apex_brain import ApexDNABrain, ar_regime, extract_features_and_regime
from market_feed import MarketFeed

BG_TZ = timezone(timedelta(hours=3))

PACE_PRESETS = {
    "FAST": {"label": "سريع جداً (50–70 صفقة)", "min": 50, "max": 70, "cap": 90, "cool": 15, "hold": 15, "base": 0.14},
    "BALANCED": {"label": "متوازن (35–50 صفقة)", "min": 35, "max": 50, "cap": 65, "cool": 30, "hold": 20, "base": 0.18},
    "SNIPER": {"label": "قناص دقيق (18–30 صفقة)", "min": 18, "max": 30, "cap": 40, "cool": 90, "hold": 30, "base": 0.26},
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
        self.training_trades: List[Dict[str, Any]] = []  # Unpublished active training trades!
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
            n = c.execute(
                "SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)
            ).fetchone()[0]
        return int(n) + len(self.live_trades)

    def today_training_count(self) -> int:
        with sqlite3.connect(self.db_path) as c:
            n = c.execute(
                "SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 2", (utc_day(),)
            ).fetchone()[0]
        return int(n) + len(self.training_trades)

    def _make_pos(self, plan: Dict[str, Any], idx: int = 0) -> Dict[str, Any]:
        return dict(
            plan,
            opened_at=time.time(),
            orig_sl=plan["sl"],
            risk=max(abs(plan["entry"] - plan["sl"]), 0.25),
            reentry_hit=False,
            tp1_hit=False,
            tp2_hit=False,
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
        # kind: 1=live published, 2=unpublished training, 0=shadow
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                "INSERT INTO trade_history (day_key,ts_utc,strategy_id,regime,side,entry,exit_price,stage,pnl_r,is_live) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    utc_day(), datetime.now(timezone.utc).isoformat(), t["strategy_id"],
                    t["regime"], t["side"], t["entry"], px, stage, round(r, 4), kind,
                ),
            )

    def force_close_live(self, price: float, brain: ApexDNABrain, relay: RelayBridge, req_chat: int) -> str:
        if not self.live_trades:
            return "لا توجد صفقة منشورة مفتوحة حالياً لإغلاقها."
        t = self.live_trades.pop(0)
        ib = t["side"] == "BUY"
        mr = ((price - t["entry"]) / t["risk"]) if ib else ((t["entry"] - price) / t["risk"])
        tot = t["realized_r"] + t["rem"] * mr
        self.last_close_ts = time.time()
        self._log(t, price, "MANUAL_CLOSE", tot, 1)
        li = brain.record_outcome(
            t["strategy_id"], t["side"], t["regime"], tot, t["feature_vec"],
            is_live=True, evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE,
        )
        note = f"🧠 تم إغلاقها يدوياً وتعلّم المحرك فوراً (#{li['online_updates']})"
        relay.emit({
            "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": "MANUAL_CLOSE",
            "price": round(price, 2), "pnl_r": round(tot, 2), "strategy_id": t["strategy_id"],
            "strategy_name": t.get("strategy_name", t["strategy_id"]), "note": note,
            "is_training": bool(t.get("is_training", False)),
        })
        return f"✅ تم إغلاق الصفقة ({t.get('strategy_name')}) عند <code>{round(price,2)}</code> بنتيجة <b>{tot:+.2f}R</b> وتحديث التعلم."

    def _step_position(self, t: Dict[str, Any], price: float, high: float, low: float, max_hold_min: int, now: float):
        ib = t["side"] == "BUY"
        rk = t["risk"]
        updates = []
        closed_stage = None
        ex = price
        tot = 0.0

        if not t["reentry_hit"] and not t["tp1_hit"] and ((ib and low <= t["reentry"]) or (not ib and high >= t["reentry"])):
            t["reentry_hit"] = True
            t["entry"] = round(0.5 * (t["entry"] + t["reentry"]), 2)
            updates.append(("REENTRY_FILLED", t["reentry"], 0.0, f"متوسط الدخول الجديد: {t['entry']}"))

        if (ib and low <= t["sl"]) or (not ib and high >= t["sl"]):
            ex = t["sl"]
            mr = ((ex - t["entry"]) / rk) if ib else ((t["entry"] - ex) / rk)
            tot = t["realized_r"] + t["rem"] * mr
            closed_stage = "BE_HIT" if t["tp1_hit"] else "SL_HIT"
        elif (ib and high >= t["tp3"]) or (not ib and low <= t["tp3"]):
            ex = t["tp3"]
            tot = t["realized_r"] + t["rem"] * (abs(t["tp3"] - t["entry"]) / rk)
            closed_stage = "TP3_HIT"
        else:
            if not t["tp1_hit"] and ((ib and high >= t["tp1"]) or (not ib and low <= t["tp1"])):
                t["tp1_hit"] = True
                t["realized_r"] += 0.50 * (abs(t["tp1"] - t["entry"]) / rk)
                t["rem"] = 0.50
                t["sl"] = t["entry"]
                updates.append(("TP1_BE", t["tp1"], t["realized_r"], ""))
            if t["tp1_hit"] and not t["tp2_hit"] and ((ib and high >= t["tp2"]) or (not ib and low <= t["tp2"])):
                t["tp2_hit"] = True
                t["realized_r"] += 0.30 * (abs(t["tp2"] - t["entry"]) / rk)
                t["rem"] = 0.20
                t["sl"] = t["tp1"]
                updates.append(("TP2_HIT", t["tp2"], t["realized_r"], ""))
            if (now - t["opened_at"]) >= max_hold_min * 60:
                mr = ((price - t["entry"]) / rk) if ib else ((t["entry"] - price) / rk)
                tot = t["realized_r"] + t["rem"] * mr
                closed_stage = "TIME_EXIT"

        return updates, closed_stage, ex, tot

    def step_all(
        self, price: float, high: float, low: float, brain: ApexDNABrain, relay: RelayBridge, max_hold_min: int, stealth: bool
    ) -> None:
        now = time.time()

        # 1) Live trades (published unless stealth was active when opened)
        keep_live = []
        for t in self.live_trades:
            is_priv = bool(t.get("is_training", False)) or stealth
            updates, st, ex, tot = self._step_position(t, price, high, low, max_hold_min, now)
            for u_st, u_px, u_r, u_note in updates:
                relay.emit({
                    "type": "TRADE_UPDATE", "symbol": config.SYMBOL, "side": t["side"], "stage": u_st,
                    "price": u_px, "pnl_r": round(u_r, 2), "strategy_id": t["strategy_id"],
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
                note = f"🧠 تعلّم فوري (#{li['online_updates']}) — تم تحديث أوزان {t.get('strategy_name', t['strategy_id'])}"
                if li.get("evolved_name"):
                    note += f"\n🧬 ابتكار استراتيجية جديدة: {li['evolved_name']} (جيل {li['generation']})"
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

        # 2) Unpublished Active Training Trades (owner-only lab learning!)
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
                note = f"🧪 صفقة تعليمية غير منشورة — تعلّم فوري (#{li['online_updates']})"
                if li.get("evolved_name"):
                    note += f"\n🧬 ابتكار: {li['evolved_name']} (جيل {li['generation']})"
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
            ib = s["side"] == "BUY"
            rk = s["risk"]
            dr = None
            if (ib and low <= s["sl"]) or (not ib and high >= s["sl"]):
                dr = s["realized_r"] + (0.0 if s["tp1_hit"] else -1.0)
            elif (ib and high >= s["tp2"]) or (not ib and low <= s["tp2"]):
                dr = s["realized_r"] + s["rem"] * (abs(s["tp2"] - s["entry"]) / rk)
            elif not s["tp1_hit"] and ((ib and high >= s["tp1"]) or (not ib and low <= s["tp1"])):
                s["tp1_hit"] = True
                s["realized_r"] = 0.5 * (abs(s["tp1"] - s["entry"]) / rk)
                s["rem"] = 0.5
                s["sl"] = s["entry"]
            elif (now - s["opened_at"]) >= max_hold_min * 60:
                dr = s["realized_r"] + s["rem"] * (((price - s["entry"]) / rk) if ib else ((s["entry"] - price) / rk))
            if dr is not None:
                self._log(s, price, "SHADOW_CLOSE", dr, 0)
                brain.record_outcome(
                    s["strategy_id"], s["side"], s["regime"], dr, s["feature_vec"],
                    is_live=False, is_training=False,
                    evolve_every=config.EVOLVE_EVERY_CLOSES, learn_rate=config.ONLINE_LEARN_RATE,
                )
            else:
                ks.append(s)
        self.shadow_trades = ks

    def build_report(self, brain: ApexDNABrain) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute(
                "SELECT stage, pnl_r FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)
            ).fetchall()
            tr_rows = c.execute(
                "SELECT pnl_r FROM trade_history WHERE day_key = ? AND is_live = 2", (utc_day(),)
            ).fetchall()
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
            "best_strategy": brain.best_strategy_summary(),
        }


def run_engine() -> None:
    feed = MarketFeed(config.DATA_TICKER)
    brain = ApexDNABrain(config.DB_PATH, config.STRATEGIES_PER_REGIME)
    tracker = TradeTracker(config.DB_PATH)
    relay = RelayBridge()

    # Runtime settings (persisted in brain.meta so they survive restarts)
    stealth_mode = bool(brain.meta.get("stealth_mode", False))
    quality_gate = bool(brain.meta.get("quality_gate", True))
    auto_bg_train = bool(brain.meta.get("auto_bg_train", True))
    pace_key = str(brain.meta.get("pace_key", "FAST"))
    if pace_key not in PACE_PRESETS:
        pace_key = "FAST"

    last_rep = ""
    last_vec, last_reg, last_px, last_atr = None, "MEAN_REVERT", 0.0, 1.0

    print(f"🧬 APEX-DNA v16.0 Arabic Lab LIVE | {config.SYMBOL} | Pace: {pace_key}", flush=True)

    while True:
        try:
            preset = PACE_PRESETS[pace_key]
            m1, m5 = feed.fetch_mtf()
            if m1 is not None and m5 is not None:
                last_vec, last_reg, last_px, last_atr = extract_features_and_regime(m1, m5)
                tracker.step_all(last_px, float(m1["high"][-1]), float(m1["low"][-1]), brain, relay, preset["hold"], stealth_mode)

            # Handle live commands sent from Telegram Control Panel!
            for cmd in relay.poll_commands():
                act = str(cmd.get("action", "")).upper()
                rcid = cmd.get("chat_id")

                if act == "FORCE_EVOLVE":
                    res = brain.force_learn_all_regimes()
                    born_txt = "\n".join(f"  • <code>{b}</code>" for b in res["born"]) or "  • لا يوجد"
                    relay.emit({
                        "type": "LAB_REPORT", "chat_id": rcid,
                        "text": (
                            f"⚡ <b>تم تنفيذ التعليم الإجباري الشامل بنجاح!</b>\n"
                            f"<blockquote>"
                            f"• الجيل الحالي: <code>{res['generation']}</code>\n"
                            f"• عينات الذاكرة المُعاد تدريبها: <code>{res['replayed_samples']}</code>\n"
                            f"• استراتيجيات مُحسّنة: <code>{res['genomes_tuned']}</code>\n"
                            f"• الاستراتيجيات المبتكرة الآن:\n{born_txt}"
                            f"</blockquote>"
                        ),
                    })

                elif act == "DEEP_REPLAY":
                    res = brain.deep_replay_train(epochs=6)
                    relay.emit({
                        "type": "LAB_REPORT", "chat_id": rcid,
                        "text": (
                            f"🧠 <b>اكتملت جلسة التدريب العميق من الذاكرة!</b>\n"
                            f"<blockquote>"
                            f"• صفقات الذاكرة المحلّلة: <code>{res['samples']}</code>\n"
                            f"• الاستراتيجيات التي تطوّرت أوزانها: <code>{res['genomes_tuned']}</code>\n"
                            f"• إجمالي التحديثات الذكية: <code>{brain.meta.get('online_updates', 0)}</code>"
                            f"</blockquote>"
                        ),
                    })

                elif act in ("FORCE_TRAIN_BUY", "FORCE_TRAIN_SELL", "FORCE_TRAIN_AUTO"):
                    if last_vec is None or last_px <= 0:
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": "⏳ بانتظار أول شمعة حية لفتح الصفقة التعليمية."})
                    else:
                        fside = act.replace("FORCE_TRAIN_", "")
                        plan = brain.force_training_plan(last_vec, last_reg, last_px, last_atr, fside)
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
                    st_txt = "مفعّل 🕵️ (الصفقات للتعليم فقط ولن تُنشر للعامة)" if stealth_mode else "متوقف 📢 (النشر للعامة والمشاهدين فعّال)"
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🕵️ <b>وضع التدريب السري:</b> {st_txt}"})

                elif act == "TOGGLE_BG_TRAIN":
                    auto_bg_train = not auto_bg_train
                    brain.meta["auto_bg_train"] = auto_bg_train
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧪 <b>الصفقات التعليمية الخلفية التلقائية:</b> {'مفعّلة ✅' if auto_bg_train else 'متوقفة ⏸️'}"})

                elif act == "TOGGLE_QUALITY_GATE":
                    quality_gate = not quality_gate
                    brain.meta["quality_gate"] = quality_gate
                    brain._save_meta()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🛡️ <b>فلتر نضج الاستراتيجيات قبل النشر:</b> {'مفعّل ✅' if quality_gate else 'متوقف ⏸️'}"})

                elif act.startswith("SET_PACE_"):
                    pk = act.replace("SET_PACE_", "")
                    if pk in PACE_PRESETS:
                        pace_key = pk
                        brain.meta["pace_key"] = pace_key
                        brain._save_meta()
                        relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"⚙️ <b>تم تغيير وتيرة الصفقات إلى:</b> {PACE_PRESETS[pace_key]['label']}"})

                elif act == "FORCE_CLOSE_LIVE":
                    msg = tracker.force_close_live(last_px, brain, relay, rcid)
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": msg})

                elif act == "RESET_LOSS_MEMORY":
                    cleared = brain.reset_loss_memory()
                    relay.emit({"type": "LAB_REPORT", "chat_id": rcid, "text": f"🧹 تم تنظيف <code>{cleared}</code> بصمة من ذاكرة حجب الخسائر وإعادة ضبط الفلتر."})

                elif act == "REQUEST_REPORT":
                    rep = tracker.build_report(brain)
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
                    relay.emit({
                        "type": "LAB_REPORT", "chat_id": rcid,
                        "text": "🏆 <b>أقوى استراتيجيات المختبر العربي حالياً:</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>",
                    })

            if m1 is None or m5 is None or last_vec is None:
                time.sleep(config.SCAN_INTERVAL_SEC)
                continue

            cnt = tracker.today_live_count()
            thr = brain.compute_dynamic_threshold(
                cnt, preset["min"], preset["max"], preset["base"], config.MIN_CONFIDENCE_THR, config.MAX_CONFIDENCE_THR
            )
            dec, sh = brain.evaluate(last_vec, last_reg, last_px, last_atr, thr, config.LOSS_VETO_SIMILARITY, quality_gate)

            for sp in sh:
                tracker.open_shadow(sp)

            # Auto background unpublished training trade (keeps bots learning continuously!)
            if auto_bg_train and len(tracker.training_trades) < 2 and sh:
                cand = sh[0]
                if not any(t["strategy_id"] == cand["strategy_id"] for t in tracker.training_trades):
                    tracker.open_training(cand)

            # Strictly 1-by-1 live trade execution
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
                print(f"[OPEN #{idx}] {dec['side']} @ {dec['entry']} | {dec['strategy_name']} ({dec['regime_ar']}) | stealth={stealth_mode}", flush=True)

            # Rich Arabic Heartbeat to Relay Bot
            active_info = None
            if tracker.live_trades:
                lt = tracker.live_trades[0]
                active_info = f"{'🟢 شراء' if lt['side']=='BUY' else '🔴 بيع'} @ {lt['entry']} ({lt.get('strategy_name', '')})"
            relay.emit({
                "type": "HEARTBEAT",
                "price": round(last_px, 2),
                "regime": last_reg,
                "regime_ar": ar_regime(last_reg),
                "today_trades": tracker.today_live_count(),
                "today_training": tracker.today_training_count(),
                "open_trades": len(tracker.live_trades),
                "open_training": len(tracker.training_trades),
                "active_trade": active_info or "لا توجد صفقة مفتوحة",
                "threshold": round(thr, 3),
                "generation": brain.meta.get("generation", 1),
                "invented": brain.meta.get("invented_count", 0),
                "vetoed": brain.meta.get("vetoed_count", 0),
                "online_updates": brain.meta.get("online_updates", 0),
                "stealth_mode": stealth_mode,
                "auto_bg_train": auto_bg_train,
                "quality_gate": quality_gate,
                "pace_key": pace_key,
                "pace_label": preset["label"],
                "best_strategy": brain.best_strategy_summary(),
            })

            now_bg = datetime.now(BG_TZ)
            bd = bg_day()
            if now_bg.hour == config.REPORT_HOUR_BAGHDAD and last_rep != bd:
                relay.emit(tracker.build_report(brain))
                last_rep = bd

        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"[LOOP_ERR] {e}", flush=True)
        time.sleep(config.SCAN_INTERVAL_SEC)


if __name__ == "__main__":
    run_engine()
