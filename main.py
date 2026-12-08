#!/usr/bin/env python3
"""
APEX-DNA v15.0 — Main Autonomous Trading Engine
Decoupled from Telegram: dispatches clean JSON events to standalone tg_relay_bot.py
via HTTP Relay API (with automatic JSONL file-queue fallback).
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

import config
from apex_brain import ApexDNABrain, extract_features_and_regime
from market_feed import MarketFeed

BAGHDAD_TZ = timezone(timedelta(hours=3))


def utc_day_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def baghdad_day_key() -> str:
    return datetime.now(BAGHDAD_TZ).strftime("%Y-%m-%d")


class RelayDispatcher:
    """Sends structured events to the isolated tg_relay_bot.py."""

    def __init__(self) -> None:
        self.session = requests.Session()
        config.QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, event: Dict[str, Any]) -> bool:
        try:
            r = self.session.post(
                config.RELAY_URL,
                json=event,
                headers={"X-Relay-Secret": config.RELAY_SECRET},
                timeout=4,
            )
            if r.status_code == 200 and r.json().get("ok"):
                return True
        except Exception:
            pass

        # Fallback: append to shared queue file (only for non-heartbeat events)
        if event.get("type") != "HEARTBEAT":
            with config.QUEUE_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        return False


class TradeTracker:
    """Manages Live & Shadow trades with Re-entry, TP1 Partial Close + Break-Even, TP2, TP3, SL."""

    def __init__(self, db_path) -> None:
        self.db_path = db_path
        self.live_trades: List[Dict[str, Any]] = []
        self.shadow_trades: List[Dict[str, Any]] = []
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS trade_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    day_key TEXT,
                    ts_utc TEXT,
                    strategy_id TEXT,
                    regime TEXT,
                    side TEXT,
                    entry REAL,
                    exit_price REAL,
                    stage TEXT,
                    pnl_r REAL,
                    is_live INTEGER
                )
                """
            )

    def today_live_count(self) -> int:
        with sqlite3.connect(self.db_path) as c:
            closed = c.execute(
                "SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 1",
                (utc_day_key(),),
            ).fetchone()[0]
        return int(closed) + len(self.live_trades)

    def open_live(self, plan: Dict[str, Any], daily_index: int) -> Dict[str, Any]:
        t = dict(plan)
        t.update(
            {
                "opened_at": time.time(),
                "orig_sl": plan["sl"],
                "risk": max(abs(plan["entry"] - plan["sl"]), 0.25),
                "reentry_hit": False,
                "tp1_hit": False,
                "tp2_hit": False,
                "realized_r": 0.0,
                "remaining_weight": 1.0,
                "daily_index": daily_index,
            }
        )
        self.live_trades.append(t)
        return t

    def open_shadow(self, plan: Dict[str, Any]) -> None:
        # Keep max 1 active shadow trade per strategy
        if any(s["strategy_id"] == plan["strategy_id"] for s in self.shadow_trades):
            return
        t = dict(plan)
        t.update(
            {
                "opened_at": time.time(),
                "risk": max(abs(plan["entry"] - plan["sl"]), 0.25),
                "tp1_hit": False,
                "realized_r": 0.0,
                "remaining_weight": 1.0,
            }
        )
        self.shadow_trades.append(t)

    def _log_closed(self, t: Dict[str, Any], exit_price: float, stage: str, pnl_r: float, is_live: bool) -> None:
        with sqlite3.connect(self.db_path) as c:
            c.execute(
                """
                INSERT INTO trade_history
                (day_key, ts_utc, strategy_id, regime, side, entry, exit_price, stage, pnl_r, is_live)
                VALUES (?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    utc_day_key(),
                    datetime.now(timezone.utc).isoformat(),
                    t["strategy_id"],
                    t["regime"],
                    t["side"],
                    t["entry"],
                    exit_price,
                    stage,
                    round(pnl_r, 4),
                    1 if is_live else 0,
                ),
            )

    def step_trades(
        self,
        price: float,
        high: float,
        low: float,
        brain: ApexDNABrain,
        relay: RelayDispatcher,
    ) -> None:
        now = time.time()

        # 1) Update Live Trades
        still_live = []
        for t in self.live_trades:
            is_buy = t["side"] == "BUY"
            risk = t["risk"]
            closed_stage: Optional[str] = None
            exit_px = price

            # Check Re-entry (before TP1)
            if not t["reentry_hit"] and not t["tp1_hit"]:
                if (is_buy and low <= t["reentry"]) or (not is_buy and high >= t["reentry"]):
                    t["reentry_hit"] = True
                    t["entry"] = round(0.5 * (t["entry"] + t["reentry"]), 2)
                    relay.emit(
                        {
                            "type": "TRADE_UPDATE",
                            "symbol": config.SYMBOL,
                            "side": t["side"],
                            "stage": "REENTRY_FILLED",
                            "price": t["reentry"],
                            "pnl_r": 0.0,
                            "strategy_id": t["strategy_id"],
                            "note": f"متوسط الدخول الجديد: {t['entry']}",
                        }
                    )

            # Check Stop Loss / Break-Even
            if (is_buy and low <= t["sl"]) or (not is_buy and high >= t["sl"]):
                exit_px = t["sl"]
                move_r = ((exit_px - t["entry"]) / risk) if is_buy else ((t["entry"] - exit_px) / risk)
                total_r = t["realized_r"] + t["remaining_weight"] * move_r
                closed_stage = "BE_HIT" if t["tp1_hit"] else "SL_HIT"

            # Check TP3
            elif (is_buy and high >= t["tp3"]) or (not is_buy and low <= t["tp3"]):
                exit_px = t["tp3"]
                move_r = abs(t["tp3"] - t["entry"]) / risk
                total_r = t["realized_r"] + t["remaining_weight"] * move_r
                closed_stage = "TP3_HIT"

            else:
                # Check TP1 -> Partial Close 50% + Move SL to Break-Even (حجز الصفقة)
                if not t["tp1_hit"] and ((is_buy and high >= t["tp1"]) or (not is_buy and low <= t["tp1"])):
                    t["tp1_hit"] = True
                    tp1_r = abs(t["tp1"] - t["entry"]) / risk
                    t["realized_r"] += 0.50 * tp1_r
                    t["remaining_weight"] = 0.50
                    t["sl"] = t["entry"]  # Move SL to Entry (BE)
                    relay.emit(
                        {
                            "type": "TRADE_UPDATE",
                            "symbol": config.SYMBOL,
                            "side": t["side"],
                            "stage": "TP1_BE",
                            "price": t["tp1"],
                            "pnl_r": t["realized_r"],
                            "strategy_id": t["strategy_id"],
                        }
                    )

                # Check TP2 -> Partial Close 30%
                if t["tp1_hit"] and not t["tp2_hit"] and ((is_buy and high >= t["tp2"]) or (not is_buy and low <= t["tp2"])):
                    t["tp2_hit"] = True
                    tp2_r = abs(t["tp2"] - t["entry"]) / risk
                    t["realized_r"] += 0.30 * tp2_r
                    t["remaining_weight"] = 0.20
                    t["sl"] = t["tp1"]  # Trail SL to TP1
                    relay.emit(
                        {
                            "type": "TRADE_UPDATE",
                            "symbol": config.SYMBOL,
                            "side": t["side"],
                            "stage": "TP2_HIT",
                            "price": t["tp2"],
                            "pnl_r": t["realized_r"],
                            "strategy_id": t["strategy_id"],
                        }
                    )

                # Time-Stop exit so scalp capital rotates cleanly
                if (now - t["opened_at"]) >= config.MAX_HOLD_MINUTES * 60:
                    move_r = ((price - t["entry"]) / risk) if is_buy else ((t["entry"] - price) / risk)
                    total_r = t["realized_r"] + t["remaining_weight"] * move_r
                    closed_stage = "TIME_EXIT"

            if closed_stage:
                self._log_closed(t, exit_px, closed_stage, total_r, is_live=True)
                brain.record_outcome(
                    t["strategy_id"],
                    t["side"],
                    t["regime"],
                    total_r,
                    t["feature_vec"],
                    is_live=True,
                    evolve_every=config.EVOLVE_EVERY_CLOSES,
                )
                relay.emit(
                    {
                        "type": "TRADE_UPDATE",
                        "symbol": config.SYMBOL,
                        "side": t["side"],
                        "stage": closed_stage,
                        "price": round(exit_px, 2),
                        "pnl_r": round(total_r, 2),
                        "strategy_id": t["strategy_id"],
                    }
                )
            else:
                still_live.append(t)

        self.live_trades = still_live

        # 2) Update Shadow Arena Trades silently (accelerates evolution & learning)
        still_shadow = []
        for s in self.shadow_trades:
            is_buy = s["side"] == "BUY"
            risk = s["risk"]
            done_r: Optional[float] = None
            if (is_buy and low <= s["sl"]) or (not is_buy and high >= s["sl"]):
                done_r = s["realized_r"] + (0.0 if s["tp1_hit"] else -1.0)
            elif (is_buy and high >= s["tp2"]) or (not is_buy and low <= s["tp2"]):
                done_r = s["realized_r"] + s["remaining_weight"] * (abs(s["tp2"] - s["entry"]) / risk)
            elif not s["tp1_hit"] and ((is_buy and high >= s["tp1"]) or (not is_buy and low <= s["tp1"])):
                s["tp1_hit"] = True
                s["realized_r"] = 0.5 * (abs(s["tp1"] - s["entry"]) / risk)
                s["remaining_weight"] = 0.5
                s["sl"] = s["entry"]
            elif (now - s["opened_at"]) >= config.MAX_HOLD_MINUTES * 60:
                move_r = ((price - s["entry"]) / risk) if is_buy else ((s["entry"] - price) / risk)
                done_r = s["realized_r"] + s["remaining_weight"] * move_r

            if done_r is not None:
                self._log_closed(s, price, "SHADOW_CLOSE", done_r, is_live=False)
                brain.record_outcome(
                    s["strategy_id"],
                    s["side"],
                    s["regime"],
                    done_r,
                    s["feature_vec"],
                    is_live=False,
                    evolve_every=config.EVOLVE_EVERY_CLOSES,
                )
            else:
                still_shadow.append(s)

        self.shadow_trades = still_shadow

    def build_daily_report(self, brain: ApexDNABrain) -> Dict[str, Any]:
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute(
                "SELECT stage, pnl_r FROM trade_history WHERE day_key = ? AND is_live = 1",
                (utc_day_key(),),
            ).fetchall()
        total = len(rows)
        wins = sum(1 for _, r in rows if r > 0.05)
        losses = sum(1 for _, r in rows if r < -0.05)
        be = total - wins - losses
        net_r = sum(float(r) for _, r in rows)
        wr = (100.0 * wins / total) if total > 0 else 0.0
        return {
            "type": "DAILY_REPORT",
            "total_trades": total,
            "wins": wins,
            "losses": losses,
            "be_closes": be,
            "win_rate": wr,
            "net_r": net_r,
            "generations": brain.meta.get("generation", 1),
            "invented": brain.meta.get("invented_count", 0),
            "vetoed": brain.meta.get("vetoed_count", 0),
            "best_strategy": brain.best_strategy_summary(),
        }


def run_engine() -> None:
    feed = MarketFeed(config.DATA_TICKER)
    brain = ApexDNABrain(config.DB_PATH, strategies_per_regime=config.STRATEGIES_PER_REGIME)
    tracker = TradeTracker(config.DB_PATH)
    relay = RelayDispatcher()

    last_entry_ts = 0.0
    last_candle_ts = 0.0
    last_report_day = ""

    print(f"🧬 APEX-DNA v15.0 Engine LIVE | {config.SYMBOL} | Target: {config.TARGET_TRADES_MIN}-{config.TARGET_TRADES_MAX}/day")

    while True:
        try:
            m1, m5 = feed.fetch_mtf()
            if m1 is None or m5 is None:
                print("[FEED] Waiting for live Gold candles...")
                time.sleep(config.SCAN_INTERVAL_SEC)
                continue

            vec, regime, price, cur_atr = extract_features_and_regime(m1, m5)
            bar_hi, bar_lo, bar_ts = float(m1["high"][-1]), float(m1["low"][-1]), float(m1["ts"][-1])

            # 1) Manage open Live + Shadow positions
            tracker.step_trades(price, bar_hi, bar_lo, brain, relay)

            # 2) Evaluate new entries on fresh candles
            today_cnt = tracker.today_live_count()
            thr = brain.compute_dynamic_threshold(
                today_trades=today_cnt,
                target_min=config.TARGET_TRADES_MIN,
                target_max=config.TARGET_TRADES_MAX,
                base_thr=config.BASE_CONFIDENCE_THR,
                min_thr=config.MIN_CONFIDENCE_THR,
                max_thr=config.MAX_CONFIDENCE_THR,
            )

            decision, shadows = brain.evaluate(
                x=vec,
                regime=regime,
                price=price,
                cur_atr=cur_atr,
                threshold=thr,
                loss_veto_sim=config.LOSS_VETO_SIMILARITY,
            )

            for sp in shadows:
                tracker.open_shadow(sp)

            can_open = (
                decision is not None
                and today_cnt < config.MAX_DAILY_TRADES
                and len(tracker.live_trades) < config.MAX_OPEN_TRADES
                and (time.time() - last_entry_ts) >= config.MIN_COOLDOWN_SEC
                and bar_ts != last_candle_ts
                and not any(t["side"] == decision["side"] for t in tracker.live_trades)
            )

            if can_open and decision is not None:
                day_idx = today_cnt + 1
                tracker.open_live(decision, day_idx)
                last_entry_ts = time.time()
                last_candle_ts = bar_ts
                relay.emit(
                    {
                        "type": "SIGNAL_OPEN",
                        "symbol": config.SYMBOL,
                        "daily_index": day_idx,
                        "daily_cap": config.TARGET_TRADES_MAX,
                        **{k: v for k, v in decision.items() if k != "feature_vec"},
                    }
                )
                print(
                    f"[OPEN #{day_idx}] {decision['side']} @ {decision['entry']} | "
                    f"{decision['strategy_id']} ({regime}) | thr={thr:.2f}"
                )

            # 3) Heartbeat to Relay Bot (silent — powers /status)
            relay.emit(
                {
                    "type": "HEARTBEAT",
                    "price": price,
                    "regime": regime,
                    "today_trades": tracker.today_live_count(),
                    "open_trades": len(tracker.live_trades),
                    "threshold": round(thr, 3),
                }
            )

            # 4) Once-per-24h Executive Report (Baghdad time)
            now_bg = datetime.now(BAGHDAD_TZ)
            bg_day = baghdad_day_key()
            if now_bg.hour == config.REPORT_HOUR_BAGHDAD and last_report_day != bg_day:
                relay.emit(tracker.build_daily_report(brain))
                last_report_day = bg_day

        except KeyboardInterrupt:
            print("\n🛑 APEX-DNA v15.0 stopped cleanly.")
            break
        except Exception as exc:
            print(f"[LOOP_ERR] {exc}")

        time.sleep(config.SCAN_INTERVAL_SEC)


if __name__ == "__main__":
    run_engine()
