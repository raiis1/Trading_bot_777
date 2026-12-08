#!/usr/bin/env python3
import json, sqlite3, time
from datetime import datetime, timedelta, timezone
import requests
import config
from apex_brain import ApexDNABrain, extract_features_and_regime
from market_feed import MarketFeed

BG_TZ = timezone(timedelta(hours=3))
def utc_day(): return datetime.now(timezone.utc).strftime("%Y-%m-%d")
def bg_day(): return datetime.now(BG_TZ).strftime("%Y-%m-%d")

class RelayDispatcher:
    def __init__(self):
        self.s = requests.Session(); config.QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
    def emit(self, ev):
        try:
            r = self.s.post(config.RELAY_URL, json=ev, headers={"X-Relay-Secret": config.RELAY_SECRET}, timeout=4)
            if r.status_code == 200 and r.json().get("ok"): return True
        except Exception: pass
        if ev.get("type") != "HEARTBEAT":
            with config.QUEUE_FILE.open("a", encoding="utf-8") as f: f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        return False

class TradeTracker:
    def __init__(self, db_path):
        self.db_path = db_path; self.live_trades = []; self.shadow_trades = []; self.last_close_ts = 0.0
        with sqlite3.connect(self.db_path) as c:
            c.execute("CREATE TABLE IF NOT EXISTS trade_history (id INTEGER PRIMARY KEY AUTOINCREMENT, day_key TEXT, ts_utc TEXT, strategy_id TEXT, regime TEXT, side TEXT, entry REAL, exit_price REAL, stage TEXT, pnl_r REAL, is_live INTEGER)")

    def today_live_count(self):
        with sqlite3.connect(self.db_path) as c:
            n = c.execute("SELECT COUNT(*) FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)).fetchone()[0]
        return int(n) + len(self.live_trades)

    def open_live(self, plan, idx):
        t = dict(plan, opened_at=time.time(), orig_sl=plan["sl"], risk=max(abs(plan["entry"]-plan["sl"]),0.25), reentry_hit=False, tp1_hit=False, tp2_hit=False, realized_r=0.0, rem=1.0, daily_index=idx)
        self.live_trades.append(t); return t

    def open_shadow(self, plan):
        if any(s["strategy_id"] == plan["strategy_id"] for s in self.shadow_trades): return
        self.shadow_trades.append(dict(plan, opened_at=time.time(), risk=max(abs(plan["entry"]-plan["sl"]),0.25), tp1_hit=False, realized_r=0.0, rem=1.0))

    def _log(self, t, px, stage, r, live):
        with sqlite3.connect(self.db_path) as c:
            c.execute("INSERT INTO trade_history (day_key,ts_utc,strategy_id,regime,side,entry,exit_price,stage,pnl_r,is_live) VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (utc_day(), datetime.now(timezone.utc).isoformat(), t["strategy_id"], t["regime"], t["side"], t["entry"], px, stage, round(r,4), 1 if live else 0))

    def step_trades(self, price, high, low, brain, relay):
        now = time.time(); keep = []
        for t in self.live_trades:
            ib = t["side"] == "BUY"; rk = t["risk"]; st = None; ex = price; tot = 0.0
            if not t["reentry_hit"] and not t["tp1_hit"] and ((ib and low <= t["reentry"]) or (not ib and high >= t["reentry"])):
                t["reentry_hit"] = True; t["entry"] = round(0.5*(t["entry"]+t["reentry"]), 2)
                relay.emit({"type":"TRADE_UPDATE","symbol":config.SYMBOL,"side":t["side"],"stage":"REENTRY_FILLED","price":t["reentry"],"pnl_r":0.0,"strategy_id":t["strategy_id"],"note":f"متوسط الدخول الجديد: {t['entry']}"})
            if (ib and low <= t["sl"]) or (not ib and high >= t["sl"]):
                ex = t["sl"]; mr = ((ex-t["entry"])/rk) if ib else ((t["entry"]-ex)/rk)
                tot = t["realized_r"] + t["rem"]*mr; st = "BE_HIT" if t["tp1_hit"] else "SL_HIT"
            elif (ib and high >= t["tp3"]) or (not ib and low <= t["tp3"]):
                ex = t["tp3"]; tot = t["realized_r"] + t["rem"]*(abs(t["tp3"]-t["entry"])/rk); st = "TP3_HIT"
            else:
                if not t["tp1_hit"] and ((ib and high >= t["tp1"]) or (not ib and low <= t["tp1"])):
                    t["tp1_hit"] = True; t["realized_r"] += 0.50*(abs(t["tp1"]-t["entry"])/rk); t["rem"] = 0.50; t["sl"] = t["entry"]
                    relay.emit({"type":"TRADE_UPDATE","symbol":config.SYMBOL,"side":t["side"],"stage":"TP1_BE","price":t["tp1"],"pnl_r":t["realized_r"],"strategy_id":t["strategy_id"]})
                if t["tp1_hit"] and not t["tp2_hit"] and ((ib and high >= t["tp2"]) or (not ib and low <= t["tp2"])):
                    t["tp2_hit"] = True; t["realized_r"] += 0.30*(abs(t["tp2"]-t["entry"])/rk); t["rem"] = 0.20; t["sl"] = t["tp1"]
                    relay.emit({"type":"TRADE_UPDATE","symbol":config.SYMBOL,"side":t["side"],"stage":"TP2_HIT","price":t["tp2"],"pnl_r":t["realized_r"],"strategy_id":t["strategy_id"]})
                if (now - t["opened_at"]) >= config.MAX_HOLD_MINUTES * 60:
                    mr = ((price-t["entry"])/rk) if ib else ((t["entry"]-price)/rk)
                    tot = t["realized_r"] + t["rem"]*mr; st = "TIME_EXIT"
            if st:
                self.last_close_ts = now; self._log(t, ex, st, tot, True)
                li = brain.record_outcome(t["strategy_id"], t["side"], t["regime"], tot, t["feature_vec"], True, config.EVOLVE_EVERY_CLOSES, config.ONLINE_LEARN_RATE)
                note = f"🧠 تعلّم فوري (#{li['online_updates']}) — تم تحديث أوزان الاستراتيجية"
                if li.get("evolved_id"): note += f" | 🧬 ابتكار: {li['evolved_id']} (جيل {li['generation']})"
                relay.emit({"type":"TRADE_UPDATE","symbol":config.SYMBOL,"side":t["side"],"stage":st,"price":round(ex,2),"pnl_r":round(tot,2),"strategy_id":t["strategy_id"],"note":note})
                print(f"[CLOSE] {st} {t['side']} @ {round(ex,2)} ({tot:+.2f}R) | {note}", flush=True)
            else:
                keep.append(t)
        self.live_trades = keep

        ks = []
        for s in self.shadow_trades:
            ib = s["side"] == "BUY"; rk = s["risk"]; dr = None
            if (ib and low <= s["sl"]) or (not ib and high >= s["sl"]): dr = s["realized_r"] + (0.0 if s["tp1_hit"] else -1.0)
            elif (ib and high >= s["tp2"]) or (not ib and low <= s["tp2"]): dr = s["realized_r"] + s["rem"]*(abs(s["tp2"]-s["entry"])/rk)
            elif not s["tp1_hit"] and ((ib and high >= s["tp1"]) or (not ib and low <= s["tp1"])):
                s["tp1_hit"] = True; s["realized_r"] = 0.5*(abs(s["tp1"]-s["entry"])/rk); s["rem"] = 0.5; s["sl"] = s["entry"]
            elif (now - s["opened_at"]) >= config.MAX_HOLD_MINUTES * 60:
                dr = s["realized_r"] + s["rem"]*(((price-s["entry"])/rk) if ib else ((s["entry"]-price)/rk))
            if dr is not None:
                self._log(s, price, "SHADOW_CLOSE", dr, False)
                brain.record_outcome(s["strategy_id"], s["side"], s["regime"], dr, s["feature_vec"], False, config.EVOLVE_EVERY_CLOSES, config.ONLINE_LEARN_RATE)
            else:
                ks.append(s)
        self.shadow_trades = ks

    def build_daily_report(self, brain):
        with sqlite3.connect(self.db_path) as c:
            rows = c.execute("SELECT stage, pnl_r FROM trade_history WHERE day_key = ? AND is_live = 1", (utc_day(),)).fetchall()
        tot = len(rows); w = sum(1 for _, r in rows if r > 0.05); l = sum(1 for _, r in rows if r < -0.05)
        return {"type":"DAILY_REPORT","total_trades":tot,"wins":w,"losses":l,"be_closes":tot-w-l,"win_rate":(100.0*w/tot) if tot else 0.0,"net_r":sum(float(r) for _,r in rows),"generations":brain.meta.get("generation",1),"invented":brain.meta.get("invented_count",0),"vetoed":brain.meta.get("vetoed_count",0),"best_strategy":brain.best_strategy_summary()}

def run_engine():
    feed = MarketFeed(config.DATA_TICKER)
    brain = ApexDNABrain(config.DB_PATH, config.STRATEGIES_PER_REGIME)
    tracker = TradeTracker(config.DB_PATH)
    relay = RelayDispatcher(); last_rep = ""
    print(f"🧬 APEX-DNA v15.2 Sequential LIVE | {config.SYMBOL} | 1-by-1 | Target: {config.TARGET_TRADES_MIN}-{config.TARGET_TRADES_MAX}/day", flush=True)
    while True:
        try:
            m1, m5 = feed.fetch_mtf()
            if m1 is None or m5 is None:
                time.sleep(config.SCAN_INTERVAL_SEC); continue
            vec, reg, px, atr = extract_features_and_regime(m1, m5)
            tracker.step_trades(px, float(m1["high"][-1]), float(m1["low"][-1]), brain, relay)
            cnt = tracker.today_live_count()
            thr = brain.compute_dynamic_threshold(cnt, config.TARGET_TRADES_MIN, config.TARGET_TRADES_MAX, config.BASE_CONFIDENCE_THR, config.MIN_CONFIDENCE_THR, config.MAX_CONFIDENCE_THR)
            dec, sh = brain.evaluate(vec, reg, px, atr, thr, config.LOSS_VETO_SIMILARITY)
            for sp in sh: tracker.open_shadow(sp)

            if dec is not None and len(tracker.live_trades) == 0 and cnt < config.MAX_DAILY_TRADES and (time.time() - tracker.last_close_ts) >= config.MIN_COOLDOWN_SEC:
                idx = cnt + 1; tracker.open_live(dec, idx)
                relay.emit({"type":"SIGNAL_OPEN","symbol":config.SYMBOL,"daily_index":idx,"daily_cap":config.TARGET_TRADES_MAX,**{k:v for k,v in dec.items() if k!="feature_vec"}})
                print(f"[OPEN #{idx}] {dec['side']} @ {dec['entry']} | {dec['strategy_id']} ({reg}) | thr={thr:.2f}", flush=True)

            relay.emit({"type":"HEARTBEAT","price":round(px,2),"regime":reg,"today_trades":tracker.today_live_count(),"open_trades":len(tracker.live_trades),"threshold":round(thr,3)})
            now_bg = datetime.now(BG_TZ); bd = bg_day()
            if now_bg.hour == config.REPORT_HOUR_BAGHDAD and last_rep != bd:
                relay.emit(tracker.build_daily_report(brain)); last_rep = bd
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"[LOOP_ERR] {e}", flush=True)
        time.sleep(config.SCAN_INTERVAL_SEC)

if __name__ == "__main__":
    run_engine()
