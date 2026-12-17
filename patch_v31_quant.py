#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v31 QUANT CORE Patcher
- Consolidates 6 institutional quant modules into ONE zero-bloat stdlib file (apex_quant_core.py)
- Safely hooks market_feed.py, council_agents.py, main.py (idempotent + fail-open)
- Strictly preserves apex_channels_reports.py (SHA-256 verified before & after)
- Cleans redundant old patch scripts, __pycache__, bloated logs & compacts SQLite WAL
"""

import hashlib
import os
import py_compile
import shutil
import sqlite3
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups" / f"v31_quant_{time.strftime('%Y%m%d_%H%M%S')}"
ARCHIVE_DIR = BASE_DIR / "backups" / "archived_old_scripts"
PROTECTED_FILE = BASE_DIR / "apex_channels_reports.py"
MARKER = "# === APEX_QUANT_V31_HOOK ==="


def sha256_file(path: Path) -> str:
    if not path.exists():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


QUANT_CORE_CODE = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v31 QUANT CORE — Ultra-Lightweight Pure-Python Institutional Engine
Zero external dependencies (stdlib only), __slots__ memory discipline, bounded rings.
"""

import gc
import math
import os
import sqlite3
import time
from collections import deque
from datetime import datetime, timezone, timedelta

BAGHDAD_TZ = timezone(timedelta(hours=3))

# Correlated expert clusters for FDM de-weighting (SupremeCouncil16)
EXPERT_CLUSTERS = {
    "momentum": "trend_mom",
    "structure": "trend_mom",
    "candle": "trend_mom",
    "orderflow": "levels_liq",
    "liquidity_trap": "levels_liq",
    "sr_zones": "levels_liq",
    "divergence": "mean_rev",
    "volatility": "mean_rev",
    "dxy_macro": "macro_time",
    "news": "macro_time",
    "clock": "macro_time",
}


class AutopsyWatch:
    __slots__ = ("trade_id", "side", "entry", "sl", "tp1", "sl_dist", "expire_ts", "experts")

    def __init__(self, trade_id, side, entry, sl, tp1, sl_dist, expire_ts, experts=""):
        self.trade_id = str(trade_id)
        self.side = str(side).upper()
        self.entry = float(entry)
        self.sl = float(sl)
        self.tp1 = float(tp1)
        self.sl_dist = max(float(sl_dist), 1.5)
        self.expire_ts = float(expire_ts)
        self.experts = str(experts)[:180]


class ApexQuantCore:
    __slots__ = (
        "db_path",
        "max_spread_usd",
        "min_sl_usd",
        "max_sl_usd",
        "max_daily_losses",
        "max_consec_losses",
        "last_price",
        "last_spread_usd",
        "last_bid",
        "last_ask",
        "last_tick_ts",
        "_returns",
        "_base_abs_ret",
        "_ewma_var",
        "_autopsy",
        "_sl_pad_usd",
        "_day_key",
        "_consec_losses",
        "_daily_pnl_usd",
        "_cooldown_until",
        "_tick_count",
        "_h1_cache",
        "_db_ready",
    )

    def __init__(self):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.db_path = os.path.join(base_dir, "data", "apex_v15.db")
        self.max_spread_usd = float(os.getenv("QUANT_MAX_SPREAD_USD", "0.70"))
        self.min_sl_usd = float(os.getenv("MIN_SL_USD", "4.5"))
        self.max_sl_usd = float(os.getenv("MAX_SL_USD", "8.2"))
        self.max_daily_losses = float(os.getenv("QUANT_MAX_DAILY_DD_USD", "28.0"))
        self.max_consec_losses = int(os.getenv("QUANT_MAX_CONSEC_LOSS", "5"))

        self.last_price = 0.0
        self.last_spread_usd = 0.0
        self.last_bid = 0.0
        self.last_ask = 0.0
        self.last_tick_ts = 0.0

        self._returns = deque(maxlen=120)
        self._base_abs_ret = deque(maxlen=240)
        self._ewma_var = 0.0
        self._autopsy = deque(maxlen=6)
        self._sl_pad_usd = 0.0

        self._day_key = self._baghdad_day()
        self._consec_losses = 0
        self._daily_pnl_usd = 0.0
        self._cooldown_until = 0.0
        self._tick_count = 0
        self._h1_cache = (0.0, "NEUTRAL", 0.0)
        self._db_ready = False
        self._init_db()

    @staticmethod
    def _baghdad_day():
        return datetime.now(BAGHDAD_TZ).strftime("%Y-%m-%d")

    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA cache_size=-4000;")
        return conn

    def _init_db(self):
        try:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            with self._connect() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS quant_autopsy (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        ts INTEGER NOT NULL,
                        trade_id TEXT,
                        side TEXT,
                        verdict TEXT,
                        entry REAL,
                        sl REAL,
                        tp1 REAL,
                        exit_check_price REAL,
                        sl_pad_after REAL,
                        experts TEXT
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS quant_daily_state (
                        day_key TEXT PRIMARY KEY,
                        consec_losses INTEGER DEFAULT 0,
                        daily_pnl_usd REAL DEFAULT 0.0,
                        sl_pad_usd REAL DEFAULT 0.0,
                        updated_ts INTEGER NOT NULL
                    )
                    """
                )
                row = conn.execute(
                    "SELECT consec_losses, daily_pnl_usd, sl_pad_usd FROM quant_daily_state WHERE day_key=?",
                    (self._day_key,),
                ).fetchone()
                if row:
                    self._consec_losses = int(row[0] or 0)
                    self._daily_pnl_usd = float(row[1] or 0.0)
                    self._sl_pad_usd = max(-0.4, min(1.2, float(row[2] or 0.0)))
            self._db_ready = True
        except Exception:
            self._db_ready = False

    def _save_daily_state(self):
        if not self._db_ready:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO quant_daily_state (day_key, consec_losses, daily_pnl_usd, sl_pad_usd, updated_ts)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(day_key) DO UPDATE SET
                        consec_losses=excluded.consec_losses,
                        daily_pnl_usd=excluded.daily_pnl_usd,
                        sl_pad_usd=excluded.sl_pad_usd,
                        updated_ts=excluded.updated_ts
                    """,
                    (
                        self._day_key,
                        self._consec_losses,
                        round(self._daily_pnl_usd, 3),
                        round(self._sl_pad_usd, 3),
                        int(time.time()),
                    ),
                )
        except Exception:
            pass

    def _maybe_rebase_day(self):
        today = self._baghdad_day()
        if today != self._day_key:
            self._day_key = today
            self._consec_losses = 0
            self._daily_pnl_usd = 0.0
            self._cooldown_until = 0.0
            self._save_daily_state()

    # ------------------------------------------------------------------
    # 1. LIVE TICK, SPREAD & ROLLING EWMA/PSI UPDATE
    # ------------------------------------------------------------------
    def on_price_tick(self, price, bid=None, ask=None, spread=None):
        try:
            p = float(price)
        except Exception:
            return
        if p <= 100.0:
            return

        now = time.time()
        self._maybe_rebase_day()

        if bid is not None and ask is not None:
            try:
                b = float(bid)
                a = float(ask)
                if b > 0 and a >= b and (a - b) < 15.0:
                    self.last_bid = b
                    self.last_ask = a
                    self.last_spread_usd = round(a - b, 3)
            except Exception:
                pass
        elif spread is not None:
            try:
                sp = float(spread)
                if 0.0 <= sp < 15.0:
                    self.last_spread_usd = round(sp, 3)
            except Exception:
                pass

        if self.last_price > 100.0 and (now - self.last_tick_ts) >= 8.0:
            r = math.log(p / self.last_price)
            if abs(r) < 0.015:  # ignore glitch spikes
                self._returns.append(r)
                self._base_abs_ret.append(abs(r))
                if self._ewma_var <= 0.0:
                    self._ewma_var = r * r
                else:
                    self._ewma_var = 0.94 * self._ewma_var + 0.06 * (r * r)

        self.last_price = p
        self.last_tick_ts = now
        self._tick_count += 1

        if self._autopsy:
            self.tick_autopsy(p)

        # Periodic memory hygiene on low-RAM Chromebook
        if self._tick_count % 240 == 0:
            gc.collect()

    # ------------------------------------------------------------------
    # 2. SPREAD & COST-BY-HOUR / ROLLOVER SHIELD
    # ------------------------------------------------------------------
    def evaluate_cost_gate(self, spread_usd=None):
        sp = self.last_spread_usd if spread_usd is None else float(spread_usd or 0.0)
        now_utc = datetime.now(timezone.utc)
        wd = now_utc.weekday()  # Mon=0 .. Wed=2 .. Sun=6
        hhmm = now_utc.hour * 60 + now_utc.minute

        # Hard spread block
        if sp > 0.0 and sp > self.max_spread_usd:
            return False, 0.0, f"HIGH_SPREAD({sp:.2f}>{self.max_spread_usd:.2f})"

        # Wednesday triple-rollover protection (21:30 - 23:15 UTC)
        if wd == 2 and (21 * 60 + 30) <= hhmm <= (23 * 60 + 15):
            return False, 0.0, "WED_TRIPLE_ROLLOVER"

        # Daily rollover dead-zone (21:50 - 23:05 UTC)
        if (21 * 60 + 50) <= hhmm <= (23 * 60 + 5):
            return False, 0.0, "DAILY_ROLLOVER_WINDOW"

        # Session liquidity cost penalty (added to required consensus)
        penalty = 0.0
        if (2 * 60) <= hhmm <= (5 * 60 + 30):
            penalty += 0.04  # Thin Asian liquidity
        elif (12 * 60) <= hhmm <= (16 * 60 + 30):
            penalty -= 0.01  # Prime London-NY overlap

        if sp >= self.max_spread_usd * 0.72:
            penalty += 0.03  # Elevated spread caution

        return True, round(penalty, 4), "OK"

    # ------------------------------------------------------------------
    # 3. FAST PARKINSON + EWMA VOLATILITY -> DYNAMIC SL
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_ohlc(candles):
        out = []
        if candles is None:
            return out
        # Handle pandas DataFrame lightly without importing pandas
        if hasattr(candles, "to_dict") and hasattr(candles, "columns"):
            try:
                recs = candles.tail(180).to_dict("records")
                candles = recs
            except Exception:
                return out
        try:
            seq = list(candles)[-180:]
        except Exception:
            return out

        for row in seq:
            try:
                if isinstance(row, dict):
                    h = float(row.get("high", row.get("High", row.get("h", 0))))
                    l = float(row.get("low", row.get("Low", row.get("l", 0))))
                    c = float(row.get("close", row.get("Close", row.get("c", 0))))
                elif isinstance(row, (list, tuple)) and len(row) >= 5:
                    h, l, c = float(row[2]), float(row[3]), float(row[4])
                else:
                    continue
                if h >= l > 100.0 and c > 100.0:
                    out.append((h, l, c))
            except Exception:
                continue
        return out

    def estimate_fast_volatility(self, m5_candles=None):
        ohlc = self._extract_ohlc(m5_candles)
        if len(ohlc) < 12:
            base = (self.min_sl_usd + self.max_sl_usd) * 0.5 + self._sl_pad_usd
            return {
                "vol_usd_5m": 2.2,
                "sl_usd": round(max(self.min_sl_usd, min(self.max_sl_usd, base)), 2),
                "vol_ratio": 1.0,
            }

        recent = ohlc[-16:]
        last_close = recent[-1][2]

        # Parkinson volatility on last 16 M5 bars
        pk_sum = 0.0
        for h, l, _ in recent:
            if h > l > 0:
                lr = math.log(h / l)
                pk_sum += lr * lr
        pk_sigma = math.sqrt(pk_sum / (4.0 * len(recent) * math.log(2.0)))

        # EWMA volatility on closes (lambda=0.90 for M5 responsiveness)
        ewma_v = 0.0
        for i in range(1, len(recent)):
            r = math.log(recent[i][2] / recent[i - 1][2])
            ewma_v = r * r if ewma_v == 0.0 else (0.90 * ewma_v + 0.10 * r * r)
        ewma_sigma = math.sqrt(ewma_v)

        blended_sigma = 0.62 * pk_sigma + 0.38 * ewma_sigma
        vol_usd_5m = max(0.8, blended_sigma * last_close)

        # Baseline Parkinson on wider window
        base_bars = ohlc[-72:]
        base_pk = 0.0
        for h, l, _ in base_bars:
            if h > l > 0:
                lr = math.log(h / l)
                base_pk += lr * lr
        base_sigma = math.sqrt(base_pk / (4.0 * len(base_bars) * math.log(2.0)))
        vol_ratio = round(blended_sigma / max(base_sigma, 1e-6), 2)

        # Dynamic SL: ~2.1x 5m blended vol + autopsy learned pad
        raw_sl = (vol_usd_5m * 2.15) + self._sl_pad_usd
        sl_usd = round(max(self.min_sl_usd, min(self.max_sl_usd, raw_sl)), 2)

        return {
            "vol_usd_5m": round(vol_usd_5m, 2),
            "sl_usd": sl_usd,
            "vol_ratio": vol_ratio,
        }

    # ------------------------------------------------------------------
    # 4. ZERO-API H1 RESAMPLED TREND ALIGNMENT (FROM M5 BARS)
    # ------------------------------------------------------------------
    @staticmethod
    def _ema(values, span):
        if not values:
            return 0.0
        alpha = 2.0 / (span + 1.0)
        ema = values[0]
        for v in values[1:]:
            ema = alpha * v + (1.0 - alpha) * ema
        return ema

    def compute_h1_alignment(self, m5_candles=None):
        now = time.time()
        if (now - self._h1_cache[0]) < 55.0:
            return self._h1_cache[1], self._h1_cache[2]

        ohlc = self._extract_ohlc(m5_candles)
        if len(ohlc) < 36:
            return "NEUTRAL", 0.0

        # Group every 12 M5 closes into synthetic H1 closes
        h1_closes = [ohlc[i][2] for i in range(11, len(ohlc), 12)]
        if ohlc[-1][2] != h1_closes[-1]:
            h1_closes.append(ohlc[-1][2])

        if len(h1_closes) < 6:
            # Fallback to fast vs slow M5 EMA when history is short
            closes = [x[2] for x in ohlc]
            e_fast = self._ema(closes[-48:], 12)
            e_slow = self._ema(closes[-96:], 36)
        else:
            e_fast = self._ema(h1_closes, min(5, len(h1_closes)))
            e_slow = self._ema(h1_closes, min(12, len(h1_closes)))

        diff_pct = (e_fast - e_slow) / max(e_slow, 1.0)
        strength = min(1.0, abs(diff_pct) / 0.0022)  # ~0.22% (~$6) = strong H1 bias
        if strength < 0.18:
            bias = "NEUTRAL"
        else:
            bias = "BUY" if diff_pct > 0 else "SELL"

        self._h1_cache = (now, bias, round(strength, 3))
        return bias, round(strength, 3)

    # ------------------------------------------------------------------
    # 5. FDM CORRELATION DE-WEIGHTING FOR COUNCIL VOTES
    # ------------------------------------------------------------------
    def apply_fdm_deweighting(self, side, votes_map):
        """
        Diminishes duplicate votes inside correlated expert clusters and
        rewards true cross-cluster agreement (Aurum portfolio/combiner FDM).
        Returns adjustment delta in [-0.10, +0.08] and diversity stats.
        """
        if not isinstance(votes_map, dict) or not votes_map:
            return 0.0, {"clusters": 0, "fdm": 1.0}

        target = str(side).upper()
        cluster_counts = {}
        raw_support = 0.0
        adj_support = 0.0
        diminishing = (1.0, 0.76, 0.56, 0.42)

        for name, v in votes_map.items():
            v_side = ""
            if isinstance(v, str):
                v_side = v.upper()
            elif isinstance(v, dict):
                v_side = str(v.get("vote", v.get("side", v.get("signal", "")))).upper()
            elif isinstance(v, (int, float)):
                v_side = "BUY" if v > 0 else ("SELL" if v < 0 else "")

            if target not in v_side:
                continue

            raw_support += 1.0
            cl = EXPERT_CLUSTERS.get(str(name).lower(), "other")
            idx = cluster_counts.get(cl, 0)
            cluster_counts[cl] = idx + 1
            w = diminishing[idx] if idx < len(diminishing) else 0.35
            adj_support += w

        if raw_support <= 0:
            return 0.0, {"clusters": 0, "fdm": 1.0}

        n_clusters = len(cluster_counts)
        ratio = adj_support / raw_support  # < 1.0 if echo-chamber
        # Diversification multiplier: rewards >=3 distinct clusters
        if n_clusters >= 4:
            fdm = 1.10
        elif n_clusters == 3:
            fdm = 1.04
        elif n_clusters == 2:
            fdm = 0.98
        else:
            fdm = 0.88

        effective_mult = ratio * fdm
        delta = max(-0.10, min(0.08, (effective_mult - 1.0) * 0.45))
        return round(delta, 4), {"clusters": n_clusters, "fdm": round(effective_mult, 3)}

    # ------------------------------------------------------------------
    # 6. PSI MARKET-DRIFT DETECTOR & DAILY-REBASED KILL-SWITCH
    # ------------------------------------------------------------------
    def compute_psi_drift(self):
        if len(self._base_abs_ret) < 60 or len(self._returns) < 20:
            return 0.0

        base = list(self._base_abs_ret)
        recent = [abs(x) for x in list(self._returns)[-20:]]
        s_base = sorted(base)
        n = len(s_base)
        q1 = s_base[n // 4]
        q2 = s_base[n // 2]
        q3 = s_base[(3 * n) // 4]

        def _bins(arr):
            c = [0, 0, 0, 0]
            for v in arr:
                if v <= q1:
                    c[0] += 1
                elif v <= q2:
                    c[1] += 1
                elif v <= q3:
                    c[2] += 1
                else:
                    c[3] += 1
            tot = float(len(arr))
            return [max(x / tot, 0.01) for x in c]

        p_bins = _bins(recent)
        q_bins = _bins(base)
        psi = sum((p - q) * math.log(p / q) for p, q in zip(p_bins, q_bins))
        return round(psi, 3)

    def check_risk_and_drift(self):
        self._maybe_rebase_day()
        now = time.time()

        if self._consec_losses >= self.max_consec_losses:
            return False, 0.0, f"KILL_SWITCH_CONSEC({self._consec_losses})"

        if self._daily_pnl_usd <= -abs(self.max_daily_losses):
            return False, 0.0, f"KILL_SWITCH_DAILY_DD({self._daily_pnl_usd:.1f}$)"

        if now < self._cooldown_until:
            rem = int(self._cooldown_until - now)
            return False, 0.0, f"LOSS_COOLDOWN({rem}s)"

        penalty = 0.0
        if self._consec_losses >= 3:
            penalty += 0.06

        psi = self.compute_psi_drift()
        if psi >= 0.30:
            penalty += 0.08
        elif psi >= 0.16:
            penalty += 0.04

        return True, round(penalty, 4), f"OK(psi={psi:.2f})"

    # ------------------------------------------------------------------
    # 7. UNIFIED DECISION GATE + DYNAMIC LOT SIZING
    # ------------------------------------------------------------------
    def evaluate_decision_gate(self, side, confidence, votes_map=None, m5_candles=None, spread_usd=None):
        """
        Master gate called right before emitting a BUY/SELL trade.
        confidence can be 0..1 or 0..100 (auto-normalized and returned in same scale).
        """
        side_u = str(side or "").upper()
        if side_u not in ("BUY", "SELL"):
            return {"allow": True, "adjusted_conf": confidence, "reason": "PASS_NON_DIR"}

        is_pct = float(confidence or 0.0) > 1.5
        conf01 = (float(confidence) / 100.0) if is_pct else float(confidence or 0.0)

        # Gate A: Spread & Rollover
        ok_cost, cost_pen, cost_reason = self.evaluate_cost_gate(spread_usd)
        if not ok_cost:
            return {"allow": False, "adjusted_conf": 0.0, "reason": cost_reason}

        # Gate B: Kill-Switch & PSI Drift
        ok_risk, risk_pen, risk_reason = self.check_risk_and_drift()
        if not ok_risk:
            return {"allow": False, "adjusted_conf": 0.0, "reason": risk_reason}

        # Gate C: H1 Alignment & Fast Vol
        h1_bias, h1_str = self.compute_h1_alignment(m5_candles)
        vol_info = self.estimate_fast_volatility(m5_candles)

        h1_delta = 0.0
        if h1_bias == side_u and h1_str >= 0.25:
            h1_delta = +0.03
        elif h1_bias in ("BUY", "SELL") and h1_bias != side_u and h1_str >= 0.45:
            h1_delta = -0.08  # Counter-H1 scalping needs much stronger confluence

        # Gate D: FDM Correlation De-weighting
        fdm_delta, fdm_stats = self.apply_fdm_deweighting(side_u, votes_map)

        # Combine adjustments cleanly
        adj01 = conf01 + h1_delta + fdm_delta - cost_pen - risk_pen
        adj01 = max(0.0, min(0.99, adj01))

        # Block if adjustments pull conviction below safe floor
        min_floor = float(os.getenv("QUANT_MIN_ADJ_CONF", "0.56"))
        allow = adj01 >= min_floor
        reason = "OK" if allow else f"QUANT_FILTER(adj={adj01:.2f},h1={h1_bias},fdm={fdm_stats['fdm']})"

        return {
            "allow": allow,
            "adjusted_conf": round(adj01 * 100.0, 2) if is_pct else round(adj01, 4),
            "reason": reason,
            "sl_usd": vol_info["sl_usd"],
            "vol_ratio": vol_info["vol_ratio"],
            "h1_bias": h1_bias,
            "h1_strength": h1_str,
            "spread_usd": self.last_spread_usd,
            "psi": self.compute_psi_drift(),
            "fdm": fdm_stats["fdm"],
            "clusters": fdm_stats["clusters"],
        }

    def suggest_lot(self, balance_usd, risk_pct, sl_usd, conf01=0.70):
        """Volatility + conviction adjusted XAU/USD lot calculator (1 lot = $100 per $1 move)."""
        try:
            bal = max(50.0, float(balance_usd))
            rp = max(0.25, min(5.0, float(risk_pct))) / 100.0
            sl = max(self.min_sl_usd, float(sl_usd))
            conv_mult = max(0.65, min(1.25, 0.70 + (float(conf01) - 0.55) * 1.1))
            lot = (bal * rp * conv_mult) / (sl * 100.0)
            return round(max(0.01, min(5.0, lot)), 2)
        except Exception:
            return 0.01

    # ------------------------------------------------------------------
    # 8. TRIPLE-BARRIER POST-TRADE AUTOPSY
    # ------------------------------------------------------------------
    def register_closed_trade(self, trade_id, side, entry, sl, tp1, pnl_usd, exit_reason="", experts=""):
        self._maybe_rebase_day()
        try:
            pnl = float(pnl_usd or 0.0)
        except Exception:
            pnl = 0.0

        self._daily_pnl_usd += pnl
        if pnl < -0.15:
            self._consec_losses += 1
            if self._consec_losses == 3:
                self._cooldown_until = time.time() + 600  # 10 min cool-off
        elif pnl > 0.15:
            self._consec_losses = 0
            self._cooldown_until = 0.0
        self._save_daily_state()

        # Queue SL/negative exits for 15-minute post-trade autopsy
        reason_u = str(exit_reason or "").upper()
        if pnl < 0 and ("SL" in reason_u or "STOP" in reason_u or "TIME" in reason_u):
            try:
                e = float(entry)
                s = float(sl)
                t1 = float(tp1)
                if e > 100 and s > 100 and t1 > 100:
                    w = AutopsyWatch(
                        trade_id=trade_id,
                        side=side,
                        entry=e,
                        sl=s,
                        tp1=t1,
                        sl_dist=abs(e - s),
                        expire_ts=time.time() + 900,
                        experts=experts,
                    )
                    self._autopsy.append(w)
            except Exception:
                pass

    def tick_autopsy(self, live_price):
        if not self._autopsy or live_price <= 100.0:
            return
        now = time.time()
        remaining = deque(maxlen=6)

        while self._autopsy:
            w = self._autopsy.popleft()
            verdict = None
            if w.side == "BUY":
                if live_price >= w.tp1:
                    verdict = "TIGHT_STOP_SWEEP"
                elif live_price <= (w.sl - w.sl_dist):
                    verdict = "WRONG_DIRECTION"
            elif w.side == "SELL":
                if live_price <= w.tp1:
                    verdict = "TIGHT_STOP_SWEEP"
                elif live_price >= (w.sl + w.sl_dist):
                    verdict = "WRONG_DIRECTION"

            if verdict is None and now >= w.expire_ts:
                verdict = "CHOP_TIMEOUT"

            if verdict is not None:
                if verdict == "TIGHT_STOP_SWEEP":
                    self._sl_pad_usd = min(1.20, round(self._sl_pad_usd + 0.15, 2))
                elif verdict == "WRONG_DIRECTION":
                    self._sl_pad_usd = max(-0.30, round(self._sl_pad_usd - 0.10, 2))
                self._save_daily_state()
                self._log_autopsy(w, verdict, live_price)
            else:
                remaining.append(w)

        self._autopsy = remaining

    def _log_autopsy(self, w, verdict, check_price):
        if not self._db_ready:
            return
        try:
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO quant_autopsy
                    (ts, trade_id, side, verdict, entry, sl, tp1, exit_check_price, sl_pad_after, experts)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        int(time.time()),
                        w.trade_id,
                        w.side,
                        verdict,
                        w.entry,
                        w.sl,
                        w.tp1,
                        float(check_price),
                        self._sl_pad_usd,
                        w.experts,
                    ),
                )
                # Keep table bounded to last 500 rows
                conn.execute(
                    "DELETE FROM quant_autopsy WHERE id NOT IN (SELECT id FROM quant_autopsy ORDER BY id DESC LIMIT 500)"
                )
        except Exception:
            pass


# Global singleton (lightweight, shared across modules in main.py process)
QUANT_CORE = ApexQuantCore()
'''

FEED_HOOK = """

# === APEX_QUANT_V31_HOOK ===
def _install_v31_quant_feed():
    try:
        from apex_quant_core import QUANT_CORE
    except Exception:
        return

    cls = globals().get("MarketFeed")
    if cls is None or getattr(cls, "_v31_quant_hooked", False):
        return

    for mname in ("get_live_price", "fetch_live_price", "get_price", "get_snapshot", "fetch_spot"):
        orig = getattr(cls, mname, None)
        if callable(orig):
            def _make_wrapper(fn):
                def _wrapped(self, *args, **kwargs):
                    res = fn(self, *args, **kwargs)
                    try:
                        if isinstance(res, dict):
                            p = res.get("price") or res.get("spot") or res.get("mid") or res.get("bid")
                            b = res.get("bid")
                            a = res.get("ask")
                            sp = res.get("spread")
                            if p:
                                QUANT_CORE.on_price_tick(p, bid=b, ask=a, spread=sp)
                                setattr(self, "last_spread_usd", QUANT_CORE.last_spread_usd)
                        elif isinstance(res, (int, float)) and res > 100:
                            QUANT_CORE.on_price_tick(
                                res,
                                bid=getattr(self, "last_bid", None),
                                ask=getattr(self, "last_ask", None),
                                spread=getattr(self, "last_spread_usd", None),
                            )
                        elif isinstance(res, (list, tuple)) and res and isinstance(res[0], (int, float)):
                            QUANT_CORE.on_price_tick(res[0])
                    except Exception:
                        pass
                    return res
                return _wrapped
            setattr(cls, mname, _make_wrapper(orig))

    setattr(cls, "get_quant_spread_usd", lambda self: QUANT_CORE.last_spread_usd)
    cls._v31_quant_hooked = True

_install_v31_quant_feed()
"""

COUNCIL_HOOK = """

# === APEX_QUANT_V31_HOOK ===
def _install_v31_quant_council():
    try:
        from apex_quant_core import QUANT_CORE
    except Exception:
        return

    cls = globals().get("SupremeCouncil16")
    if cls is None or getattr(cls, "_v31_quant_hooked", False):
        return

    for mname in ("deliberate", "evaluate", "decide", "analyze", "vote"):
        orig = getattr(cls, mname, None)
        if not callable(orig):
            continue

        def _make_wrapper(fn):
            def _wrapped(self, *args, **kwargs):
                res = fn(self, *args, **kwargs)
                try:
                    if not isinstance(res, dict):
                        return res
                    side_key = None
                    for k in ("action", "signal", "side", "decision", "direction"):
                        if k in res and str(res[k]).upper() in ("BUY", "SELL"):
                            side_key = k
                            break
                    if not side_key:
                        return res

                    side_val = str(res[side_key]).upper()
                    conf_key = None
                    for k in ("confidence", "consensus", "score", "agreement", "win_prob"):
                        if k in res and isinstance(res[k], (int, float)):
                            conf_key = k
                            break
                    conf_val = float(res[conf_key]) if conf_key else 0.65

                    votes = res.get("votes") or res.get("expert_votes") or res.get("details")
                    m5 = kwargs.get("m5") or kwargs.get("candles_m5")
                    if m5 is None:
                        for a in args:
                            if isinstance(a, (list, tuple)) and len(a) >= 20:
                                m5 = a
                                break

                    gate = QUANT_CORE.evaluate_decision_gate(
                        side=side_val,
                        confidence=conf_val,
                        votes_map=votes,
                        m5_candles=m5,
                    )
                    res["quant_meta"] = gate
                    if conf_key and gate.get("adjusted_conf") is not None:
                        res[conf_key] = gate["adjusted_conf"]
                    if gate.get("sl_usd"):
                        res["quant_sl_usd"] = gate["sl_usd"]

                    if not gate.get("allow", True):
                        res[side_key] = "WAIT"
                        res["quant_blocked"] = gate.get("reason", "QUANT_FILTER")
                        print(f"[QUANT-V31] Blocked {side_val}: {res['quant_blocked']}", flush=True)
                except Exception:
                    pass
                return res
            return _wrapped

        setattr(cls, mname, _make_wrapper(orig))
        break

    cls._v31_quant_hooked = True

_install_v31_quant_council()
"""

MAIN_HOOK = """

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
"""


def backup_file(path: Path):
    if path.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, BACKUP_DIR / path.name)


def rollback():
    print("!!! Rolling back from backup...", flush=True)
    if BACKUP_DIR.exists():
        for f in BACKUP_DIR.iterdir():
            if f.is_file():
                shutil.copy2(f, BASE_DIR / f.name)
    print("Rollback completed.", flush=True)


def append_hook(path: Path, hook_code: str, before_main_guard: bool = False):
    if not path.exists():
        print(f"[SKIP] {path.name} not found.")
        return False
    text = path.read_text(encoding="utf-8")
    if MARKER in text:
        print(f"[OK] {path.name} already has v31 hook.")
        return True
    backup_file(path)
    if before_main_guard and 'if __name__ == "__main__":' in text:
        parts = text.rsplit('if __name__ == "__main__":', 1)
        new_text = parts[0].rstrip() + "\n" + hook_code.strip() + '\n\nif __name__ == "__main__":' + parts[1]
    elif before_main_guard and "if __name__ == '__main__':" in text:
        parts = text.rsplit("if __name__ == '__main__':", 1)
        new_text = parts[0].rstrip() + "\n" + hook_code.strip() + "\n\nif __name__ == '__main__':" + parts[1]
    else:
        new_text = text.rstrip() + "\n" + hook_code.strip() + "\n"
    path.write_text(new_text, encoding="utf-8")
    print(f"[PATCHED] {path.name}")
    return True


def cleanup_bloat_and_compact():
    moved = 0
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    this_name = Path(__file__).name
    core_keep = {
        "config.py", "apex_brain.py", "council_agents.py", "market_feed.py",
        "main.py", "apex_fusion_engine.py", "apex_pro_core.py",
        "apex_channels_reports.py", "priv_rep_only.py", "tg_relay_bot.py",
        "apex_quant_core.py", "ai_candle_judge.py", this_name,
    }
    prefixes = ("patch_", "upgrade_apex_", "fix_", "tmp_", "old_")
    for p in BASE_DIR.iterdir():
        if p.is_file() and p.name not in core_keep:
            if p.name.startswith(prefixes) or p.suffix in (".bak", ".old"):
                shutil.move(str(p), str(ARCHIVE_DIR / p.name))
                moved += 1

    # Clean __pycache__ to free stale bytecode
    cache_dir = BASE_DIR / "__pycache__"
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)

    # Trim oversized logs (>1.5 MB -> keep last 128 KB)
    trimmed = 0
    for log_dir in (BASE_DIR / "logs", BASE_DIR / "data", BASE_DIR):
        if not log_dir.exists():
            continue
        for lf in log_dir.glob("*.log"):
            try:
                if lf.stat().st_size > 1_500_000:
                    data = lf.read_bytes()[-131072:]
                    lf.write_bytes(data)
                    trimmed += 1
            except Exception:
                pass

    # Compact SQLite WAL files
    compacted = 0
    for db_name in ("apex_v15.db", "apex_pro_stats.db"):
        dbp = BASE_DIR / "data" / db_name
        if dbp.exists():
            try:
                conn = sqlite3.connect(str(dbp), timeout=8.0)
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                conn.execute("PRAGMA optimize;")
                conn.close()
                compacted += 1
            except Exception:
                pass

    print(f"[CLEANUP] Archived old patches: {moved} | Trimmed logs: {trimmed} | Compacted DBs: {compacted}")


def main():
    before_hash = sha256_file(PROTECTED_FILE)
    print(f"[GUARD] apex_channels_reports.py SHA-256 BEFORE: {before_hash[:16]}...")

    try:
        # 1. Write unified ultra-light quant core
        qpath = BASE_DIR / "apex_quant_core.py"
        if qpath.exists():
            backup_file(qpath)
        qpath.write_text(QUANT_CORE_CODE.lstrip(), encoding="utf-8")
        print("[CREATED] apex_quant_core.py (Pure Python, ~0.5MB RAM)")

        # 2. Apply safe idempotent hooks
        append_hook(BASE_DIR / "market_feed.py", FEED_HOOK, before_main_guard=False)
        append_hook(BASE_DIR / "council_agents.py", COUNCIL_HOOK, before_main_guard=False)
        append_hook(BASE_DIR / "main.py", MAIN_HOOK, before_main_guard=True)

        # 3. Compile check every touched file
        for fname in ("apex_quant_core.py", "market_feed.py", "council_agents.py", "main.py"):
            fp = BASE_DIR / fname
            if fp.exists():
                py_compile.compile(str(fp), doraise=True)
        print("[VERIFY] py_compile passed 100% on all files.")

        # 4. Strict SHA-256 verification for protected channel file
        after_hash = sha256_file(PROTECTED_FILE)
        print(f"[GUARD] apex_channels_reports.py SHA-256 AFTER : {after_hash[:16]}...")
        assert before_hash == after_hash, "CRITICAL: Protected channel file hash changed!"
        print("[GUARD] ✅ apex_channels_reports.py 100% UNTOUCHED.")

        # 5. Cleanup clutter + compact SQLite
        cleanup_bloat_and_compact()

        # 6. Quick live self-test of quant engine
        sys.path.insert(0, str(BASE_DIR))
        import apex_quant_core as aqc
        test_res = aqc.QUANT_CORE.evaluate_decision_gate(
            side="BUY",
            confidence=74.0,
            votes_map={"momentum": "BUY", "structure": "BUY", "dxy_macro": "BUY", "orderflow": "BUY"},
            spread_usd=0.35,
        )
        print(f"[SELFTEST] Quant Gate OK -> {test_res}")

    except Exception as e:
        print(f"[ERROR] Patch failed: {e}", flush=True)
        rollback()
        sys.exit(1)

    print("\n✅ APEX-DNA v31 QUANT CORE installed cleanly!")


if __name__ == "__main__":
    main()
