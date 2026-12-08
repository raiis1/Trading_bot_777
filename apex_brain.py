"""
APEX-DNA v15.0 — Self-Evolving Quantitative Trading Brain
Scientific Mechanisms:
  1. 16-Feature Microstructure & MTF Vector (EMA slopes, Bollinger %B & Squeeze,
     Stochastic %K/%D, RSI7 velocity, ATR%, Candle Wick/Body rejection, Donchian, VWAP-Z)
  2. 4-Regime Live Market Classifier (TREND_IMPULSE, MEAN_REVERT, BREAKOUT_SQUEEZE, HIGH_VOL_SCALP)
  3. Contextual Beta-Bayesian Thompson Sampling per Strategy Genome
  4. Shadow Arena (all non-selected genomes trade live candles silently to prove edge)
  5. Contrastive Experience Memory (cosine-similarity loss veto + win-vs-loss gradient evolution)
  6. True Strategy Invention (crossover + structural logic mutation + feature mask evolution)
  7. Adaptive Pace Governor (smoothly targets 30-40 quality scalps/day without dry spells)
"""

import json
import sqlite3
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

REGIMES = ("TREND_IMPULSE", "MEAN_REVERT", "BREAKOUT_SQUEEZE", "HIGH_VOL_SCALP")
LOGIC_TYPES = ("LINEAR_MOMENTUM", "MEAN_REVERSION", "SQUEEZE_BREAKOUT", "HYBRID_CONFLUENCE")
N_FEATURES = 16


def _ema(arr: np.ndarray, span: int) -> np.ndarray:
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(arr, dtype=np.float64)
    out[0] = arr[0]
    for i in range(1, len(arr)):
        out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
    return out


def _rsi(close: np.ndarray, period: int = 7) -> np.ndarray:
    diff = np.diff(close, prepend=close[0])
    gain = np.where(diff > 0, diff, 0.0)
    loss = np.where(diff < 0, -diff, 0.0)
    avg_g = _ema(gain, period)
    avg_l = _ema(loss, period)
    rs = avg_g / np.maximum(avg_l, 1e-9)
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    prev_c = np.roll(close, 1)
    prev_c[0] = close[0]
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_c), np.abs(low - prev_c)))
    return _ema(tr, period)


def extract_features_and_regime(
    m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]
) -> Tuple[np.ndarray, str, float, float]:
    """
    Returns:
      - feature_vec: normalized np.ndarray of shape (16,), clipped to [-3, 3]
      - regime: one of REGIMES
      - current_price: latest close
      - cur_atr: current 1m ATR (with floor)
    """
    o, h, l, c, v = m1["open"], m1["high"], m1["low"], m1["close"], m1["volume"]
    c5 = m5["close"]

    price = float(c[-1])
    atr1 = _atr(h, l, c, 14)
    cur_atr = float(max(atr1[-1], 0.35))
    atr_med = float(np.median(atr1[-30:])) if len(atr1) >= 30 else cur_atr
    vol_ratio = cur_atr / max(atr_med, 0.25)

    # 1-3: Multi-horizon EMA trend & slopes (1m)
    e3, e8, e21 = _ema(c, 3), _ema(c, 8), _ema(c, 21)
    f0 = (e3[-1] - e8[-1]) / cur_atr
    f1 = (e8[-1] - e21[-1]) / cur_atr
    f2 = (e8[-1] - e8[-4]) / cur_atr

    # 4-5: M5 higher-timeframe bias
    e5_fast = _ema(c5, 5)
    e5_slow = _ema(c5, 15)
    atr5 = float(max(_atr(m5["high"], m5["low"], c5, 10)[-1], 0.5))
    f3 = (e5_fast[-1] - e5_slow[-1]) / atr5
    f4 = (c5[-1] - e5_fast[-1]) / atr5

    # 6-7: Bollinger Bands %B and Squeeze Bandwidth
    win = c[-20:]
    bb_mid = float(np.mean(win))
    bb_std = float(max(np.std(win), 0.15))
    f5 = (price - bb_mid) / (2.0 * bb_std)  # z-position in Bollinger Band
    bb_bw = (4.0 * bb_std) / max(cur_atr * 4.0, 0.5)
    f6 = bb_bw - 1.0  # negative = squeeze, positive = expansion

    # 8-9: Stochastic %K and %K-%D cross (fast scalping oscillator)
    hh = float(np.max(h[-14:]))
    ll = float(np.min(l[-14:]))
    stoch_k = (price - ll) / max(hh - ll, 0.1)
    hh_p = float(np.max(h[-15:-1]))
    ll_p = float(np.min(l[-15:-1]))
    stoch_k_prev = (float(c[-2]) - ll_p) / max(hh_p - ll_p, 0.1)
    f7 = (stoch_k - 0.5) * 2.0
    f8 = (stoch_k - stoch_k_prev) * 4.0

    # 10-11: RSI(7) level & velocity
    r7 = _rsi(c, 7)
    f9 = (r7[-1] - 50.0) / 25.0
    f10 = (r7[-1] - r7[-3]) / 20.0

    # 12: Micro-impulse (last 2 candles normalized)
    f11 = (0.65 * (c[-1] - c[-2]) + 0.35 * (c[-2] - c[-3])) / cur_atr

    # 13: Candle Body vs Wick Rejection (pinbar/absorption detector)
    rng = max(h[-1] - l[-1], 0.05)
    body = c[-1] - o[-1]
    upper_wick = h[-1] - max(o[-1], c[-1])
    lower_wick = min(o[-1], c[-1]) - l[-1]
    f12 = (body + 0.7 * (lower_wick - upper_wick)) / rng

    # 14: Donchian Micro-Breakout (10-bar channel position)
    d_hi = float(np.max(h[-10:]))
    d_lo = float(np.min(l[-10:]))
    f13 = ((price - d_lo) / max(d_hi - d_lo, 0.1) - 0.5) * 2.0

    # 15: Session VWAP Z-Score (last 60 bars proxy)
    w_len = min(60, len(c))
    vwap = float(np.sum(c[-w_len:] * v[-w_len:]) / max(np.sum(v[-w_len:]), 1.0))
    f14 = (price - vwap) / (cur_atr * 2.0)

    # 16: Orderflow CLV * Volume Impulse
    clv = ((c[-1] - l[-1]) - (h[-1] - c[-1])) / rng
    v_rel = float(v[-1] / max(np.mean(v[-20:]), 1.0))
    f15 = clv * min(v_rel, 2.5)

    vec = np.array(
        [f0, f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15],
        dtype=np.float64,
    )
    vec = np.nan_to_num(vec, nan=0.0, posinf=3.0, neginf=-3.0)
    vec = np.clip(vec, -3.0, 3.0)

    # 4-Regime Classifier
    trend_strength = abs(f1) + 0.7 * abs(f3)
    if vol_ratio >= 1.38:
        regime = "HIGH_VOL_SCALP"
    elif bb_bw < 0.72:
        regime = "BREAKOUT_SQUEEZE"
    elif trend_strength >= 1.15:
        regime = "TREND_IMPULSE"
    else:
        regime = "MEAN_REVERT"

    return vec, regime, price, cur_atr


@dataclass
class StrategyGenome:
    genome_id: str
    regime: str
    logic_type: str
    generation: int
    weights: List[float]
    mask: List[int]  # 0/1 feature selection mask (creates distinct strategies)
    sl_atr: float
    tp1_rr: float
    tp2_rr: float
    tp3_rr: float
    reentry_atr: float
    alpha: float = 2.0  # Thompson Beta prior wins
    beta: float = 2.0   # Thompson Beta prior losses
    total_r: float = 0.0
    trades: int = 0
    wins: int = 0
    losses: int = 0
    consec_losses: int = 0
    origin: str = "seed"

    def score_features(self, x: np.ndarray) -> float:
        w = np.array(self.weights, dtype=np.float64) * np.array(self.mask, dtype=np.float64)
        denom = max(float(np.sum(np.abs(w))), 1e-6)
        raw = float(np.dot(w, x)) / denom

        if self.logic_type == "MEAN_REVERSION":
            # Reward stretched Bollinger/Stoch snapping back against extreme
            stretch = -0.55 * x[5] - 0.35 * x[7] + 0.40 * x[12] + 0.30 * x[8]
            return float(np.tanh(0.55 * raw + 0.55 * stretch))
        if self.logic_type == "SQUEEZE_BREAKOUT":
            # Amplify Donchian breakout + impulse + M5 alignment
            brk = 0.45 * x[13] + 0.40 * x[11] + 0.35 * x[3] + 0.25 * x[15]
            return float(np.tanh(0.50 * raw + 0.60 * brk))
        if self.logic_type == "HYBRID_CONFLUENCE":
            # Non-linear gate: boosts when M1 and M5 agree
            agree = 1.25 if (x[0] * x[3] > 0) else 0.72
            return float(np.tanh(raw * agree))
        # LINEAR_MOMENTUM
        return float(np.tanh(raw * 1.15))

    def thompson_sample(self, rng: np.random.Generator) -> float:
        return float(rng.beta(max(self.alpha, 0.5), max(self.beta, 0.5)))

    def expectancy(self) -> float:
        return self.total_r / max(self.trades, 1)

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StrategyGenome":
        return cls(**d)


class ApexDNABrain:
    """Self-evolving multi-regime strategy laboratory with Shadow Arena & Contrastive Memory."""

    def __init__(self, db_path: Path, strategies_per_regime: int = 6, seed: int = 42) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.strategies_per_regime = strategies_per_regime
        self.rng = np.random.default_rng(seed)
        self.genomes: Dict[str, StrategyGenome] = {}
        self.win_memory: List[np.ndarray] = []
        self.loss_memory: List[np.ndarray] = []
        self.meta: Dict[str, Any] = {
            "generation": 1,
            "invented_count": 0,
            "vetoed_count": 0,
            "closes_since_evolve": 0,
        }
        self._init_db()
        self._load_state()
        self._ensure_population()

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS genomes (
                    genome_id TEXT PRIMARY KEY,
                    regime TEXT,
                    payload TEXT
                )
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS experience_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc TEXT,
                    regime TEXT,
                    outcome TEXT,
                    pnl_r REAL,
                    vec_json TEXT
                )
                """
            )
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS brain_meta (
                    k TEXT PRIMARY KEY,
                    v TEXT
                )
                """
            )

    def _load_state(self) -> None:
        with self._conn() as c:
            for _, _, payload in c.execute("SELECT genome_id, regime, payload FROM genomes").fetchall():
                g = StrategyGenome.from_dict(json.loads(payload))
                self.genomes[g.genome_id] = g
            for k, v in c.execute("SELECT k, v FROM brain_meta").fetchall():
                try:
                    self.meta[k] = json.loads(v)
                except Exception:
                    self.meta[k] = v
            rows = c.execute(
                "SELECT outcome, vec_json FROM experience_memory ORDER BY id DESC LIMIT 250"
            ).fetchall()
            for outcome, vj in rows:
                vec = np.array(json.loads(vj), dtype=np.float64)
                if outcome == "WIN":
                    self.win_memory.append(vec)
                elif outcome == "LOSS":
                    self.loss_memory.append(vec)

    def _save_genome(self, g: StrategyGenome) -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO genomes (genome_id, regime, payload) VALUES (?,?,?)",
                (g.genome_id, g.regime, json.dumps(g.to_dict())),
            )

    def _delete_genome(self, gid: str) -> None:
        self.genomes.pop(gid, None)
        with self._conn() as c:
            c.execute("DELETE FROM genomes WHERE genome_id = ?", (gid,))

    def _save_meta(self) -> None:
        with self._conn() as c:
            for k, v in self.meta.items():
                c.execute("INSERT OR REPLACE INTO brain_meta (k, v) VALUES (?,?)", (k, json.dumps(v)))

    def _new_seed_genome(self, regime: str, logic_type: Optional[str] = None, origin: str = "seed") -> StrategyGenome:
        gen = int(self.meta["generation"])
        if logic_type is None:
            preferred = {
                "TREND_IMPULSE": ("LINEAR_MOMENTUM", "HYBRID_CONFLUENCE"),
                "MEAN_REVERT": ("MEAN_REVERSION", "HYBRID_CONFLUENCE"),
                "BREAKOUT_SQUEEZE": ("SQUEEZE_BREAKOUT", "LINEAR_MOMENTUM"),
                "HIGH_VOL_SCALP": ("HYBRID_CONFLUENCE", "SQUEEZE_BREAKOUT"),
            }[regime]
            logic_type = str(self.rng.choice(preferred))

        w = self.rng.normal(0.0, 0.65, size=N_FEATURES)
        # Domain-informed inductive bias (still fully evolvable!)
        if logic_type == "LINEAR_MOMENTUM":
            w[[0, 1, 2, 3, 10, 11]] += 0.65
        elif logic_type == "MEAN_REVERSION":
            w[[5, 7, 9, 14]] -= 0.70
            w[[8, 12]] += 0.60
        elif logic_type == "SQUEEZE_BREAKOUT":
            w[[11, 13, 15, 3]] += 0.70
        else:
            w[[0, 3, 8, 11, 12]] += 0.55

        # Feature subset mask (each strategy specializes in 8-13 indicators)
        k_active = int(self.rng.integers(8, 14))
        mask = np.zeros(N_FEATURES, dtype=int)
        mask[self.rng.choice(N_FEATURES, size=k_active, replace=False)] = 1

        sl_atr = float(np.round(self.rng.uniform(0.75, 1.35), 2))
        tp1_rr = float(np.round(self.rng.uniform(0.85, 1.25), 2))
        tp2_rr = float(np.round(tp1_rr + self.rng.uniform(0.55, 0.95), 2))
        tp3_rr = float(np.round(tp2_rr + self.rng.uniform(0.65, 1.15), 2))
        reentry_atr = float(np.round(self.rng.uniform(0.32, 0.55), 2))

        prefix = regime[:2]
        gid = f"APX15_{prefix}G{gen}_{uuid.uuid4().hex[:5].upper()}"
        return StrategyGenome(
            genome_id=gid,
            regime=regime,
            logic_type=logic_type,
            generation=gen,
            weights=np.round(np.clip(w, -2.5, 2.5), 4).tolist(),
            mask=mask.tolist(),
            sl_atr=sl_atr,
            tp1_rr=tp1_rr,
            tp2_rr=tp2_rr,
            tp3_rr=tp3_rr,
            reentry_atr=reentry_atr,
            origin=origin,
        )

    def _ensure_population(self) -> None:
        for reg in REGIMES:
            existing = [g for g in self.genomes.values() if g.regime == reg]
            while len(existing) < self.strategies_per_regime:
                lt = LOGIC_TYPES[len(existing) % len(LOGIC_TYPES)]
                g = self._new_seed_genome(reg, logic_type=lt, origin="seed")
                self.genomes[g.genome_id] = g
                self._save_genome(g)
                existing.append(g)

    def compute_dynamic_threshold(
        self,
        today_trades: int,
        target_min: int,
        target_max: int,
        base_thr: float,
        min_thr: float,
        max_thr: float,
        utc_hour: Optional[float] = None,
    ) -> float:
        """
        Adaptive Pace Governor: smoothly tracks 30-40 trades/day across 24h.
        Tightens when ahead of target curve; relaxes safely when behind so the bot
        never freezes for hours while still demanding statistical edge.
        """
        if utc_hour is None:
            now = datetime.now(timezone.utc)
            utc_hour = now.hour + now.minute / 60.0
        target_mid = 0.5 * (target_min + target_max)
        expected_by_now = target_mid * (max(utc_hour, 0.5) / 24.0)
        gap = expected_by_now - today_trades  # positive = behind schedule

        # Smooth adjustment: each trade behind shifts threshold slightly lower
        adj = -0.022 * gap
        return float(np.clip(base_thr + adj, min_thr, max_thr))

    def is_vetoed_by_loss_memory(self, x: np.ndarray, side: str, sim_thr: float) -> bool:
        if len(self.loss_memory) < 3:
            return False
        probe = x if side == "BUY" else -x
        p_norm = float(np.linalg.norm(probe))
        if p_norm < 1e-6:
            return False

        bad_hits = 0
        for lv in self.loss_memory[-80:]:
            l_norm = float(np.linalg.norm(lv))
            if l_norm < 1e-6:
                continue
            cos = float(np.dot(probe, lv) / (p_norm * l_norm))
            if cos >= sim_thr:
                bad_hits += 1
                if bad_hits >= 2:
                    self.meta["vetoed_count"] = int(self.meta.get("vetoed_count", 0)) + 1
                    self._save_meta()
                    return True
        return False

    def evaluate(
        self,
        x: np.ndarray,
        regime: str,
        price: float,
        cur_atr: float,
        threshold: float,
        loss_veto_sim: float = 0.93,
    ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Evaluates all genomes in the active regime.
        Returns:
          - live_decision: Best Thompson-weighted ensemble signal (or None)
          - shadow_proposals: Per-genome proposals for the Shadow Arena
        """
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if not pool:
            self._ensure_population()
            pool = [g for g in self.genomes.values() if g.regime == regime]

        ranked: List[Tuple[float, float, StrategyGenome]] = []
        shadow_proposals: List[Dict[str, Any]] = []

        for g in pool:
            s = g.score_features(x)
            ts_weight = g.thompson_sample(self.rng)
            ranked.append((ts_weight, s, g))

            if abs(s) >= max(threshold * 0.92, 0.08):
                side = "BUY" if s > 0 else "SELL"
                shadow_proposals.append(self._build_trade_plan(g, side, abs(s), price, cur_atr, regime, x))

        # Sort by Thompson-sampled quality
        ranked.sort(key=lambda item: item[0], reverse=True)
        top_k = ranked[:3]

        w_sum = sum(w for w, _, _ in top_k) + 1e-9
        ensemble_score = sum(w * s for w, s, _ in top_k) / w_sum
        lead = top_k[0][2]

        # Require directional agreement from at least 2 of top 3 OR very strong lead signal
        buy_votes = sum(1 for _, s, _ in top_k if s > threshold * 0.65)
        sell_votes = sum(1 for _, s, _ in top_k if s < -threshold * 0.65)

        side: Optional[str] = None
        if ensemble_score >= threshold and (buy_votes >= 2 or ensemble_score >= threshold * 1.45):
            side = "BUY"
        elif ensemble_score <= -threshold and (sell_votes >= 2 or abs(ensemble_score) >= threshold * 1.45):
            side = "SELL"

        if side is None:
            return None, shadow_proposals

        if self.is_vetoed_by_loss_memory(x, side, loss_veto_sim):
            return None, shadow_proposals

        decision = self._build_trade_plan(lead, side, abs(ensemble_score), price, cur_atr, regime, x)
        return decision, shadow_proposals

    @staticmethod
    def _build_trade_plan(
        g: StrategyGenome,
        side: str,
        confidence: float,
        price: float,
        cur_atr: float,
        regime: str,
        x: np.ndarray,
    ) -> Dict[str, Any]:
        sl_dist = max(0.55, g.sl_atr * cur_atr)
        reentry_dist = max(0.25, g.reentry_atr * sl_dist)
        tp1_dist = sl_dist * g.tp1_rr
        tp2_dist = sl_dist * g.tp2_rr
        tp3_dist = sl_dist * g.tp3_rr

        if side == "BUY":
            entry = round(price, 2)
            reentry = round(price - reentry_dist, 2)
            sl = round(price - sl_dist, 2)
            tp1 = round(price + tp1_dist, 2)
            tp2 = round(price + tp2_dist, 2)
            tp3 = round(price + tp3_dist, 2)
        else:
            entry = round(price, 2)
            reentry = round(price + reentry_dist, 2)
            sl = round(price + sl_dist, 2)
            tp1 = round(price - tp1_dist, 2)
            tp2 = round(price - tp2_dist, 2)
            tp3 = round(price - tp3_dist, 2)

        return {
            "strategy_id": g.genome_id,
            "logic_type": g.logic_type,
            "generation": g.generation,
            "regime": regime,
            "side": side,
            "entry": entry,
            "reentry": reentry,
            "sl": sl,
            "tp1": tp1,
            "tp2": tp2,
            "tp3": tp3,
            "confidence": round(min(confidence, 0.99), 3),
            "feature_vec": x.tolist(),
        }

    def record_outcome(
        self,
        genome_id: str,
        side: str,
        regime: str,
        pnl_r: float,
        feature_vec: List[float],
        is_live: bool = True,
        evolve_every: int = 8,
    ) -> bool:
        """
        Updates Thompson Sampling priors, Contrastive Experience Memory,
        and triggers Evolutionary Strategy Synthesis when enough experience accumulates.
        Returns True if an evolution cycle ran.
        """
        g = self.genomes.get(genome_id)
        weight = 1.0 if is_live else 0.45  # Shadow trades teach faster with damped weight
        outcome = "WIN" if pnl_r > 0.05 else ("LOSS" if pnl_r < -0.05 else "BE")

        if g is not None:
            g.trades += 1
            g.total_r = round(g.total_r + pnl_r, 4)
            if outcome == "WIN":
                g.wins += 1
                g.consec_losses = 0
                g.alpha = round(g.alpha + weight * min(1.8, 0.8 + pnl_r * 0.5), 4)
            elif outcome == "LOSS":
                g.losses += 1
                g.consec_losses += 1
                g.beta = round(g.beta + weight * 1.15, 4)
            else:
                g.consec_losses = 0
                g.alpha = round(g.alpha + 0.15 * weight, 4)
            self._save_genome(g)

        # Store signed feature fingerprint so BUY and SELL patterns live in one space
        vec = np.array(feature_vec, dtype=np.float64)
        signed = vec if side == "BUY" else -vec
        if outcome == "WIN":
            self.win_memory.append(signed)
            self.win_memory = self.win_memory[-200:]
        elif outcome == "LOSS":
            self.loss_memory.append(signed)
            self.loss_memory = self.loss_memory[-200:]

        with self._conn() as c:
            c.execute(
                "INSERT INTO experience_memory (ts_utc, regime, outcome, pnl_r, vec_json) VALUES (?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), regime, outcome, float(pnl_r), json.dumps(signed.tolist())),
            )

        self.meta["closes_since_evolve"] = int(self.meta.get("closes_since_evolve", 0)) + 1
        evolved = False
        if self.meta["closes_since_evolve"] >= evolve_every or (g is not None and g.consec_losses >= 3):
            self.evolve_regime(regime)
            self.meta["closes_since_evolve"] = 0
            evolved = True

        self._save_meta()
        return evolved

    def evolve_regime(self, regime: str) -> Optional[StrategyGenome]:
        """
        True Strategy Invention:
          1. Culls weakest/stalled genome in `regime`
          2. Selects top 2 elite parents by Thompson mean + expectancy
          3. Synthesizes a brand-new child strategy via:
             - Uniform Crossover (weights + feature masks + risk DNA)
             - Contrastive Gradient Shift: moves weights toward (mean(wins) - mean(losses))
             - Structural Mutation (may flip indicator mask bits or logic_type)
        """
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if len(pool) < 3:
            self._ensure_population()
            return None

        def fitness(g: StrategyGenome) -> float:
            bayesian_wr = g.alpha / max(g.alpha + g.beta, 1.0)
            exp = np.clip(g.expectancy(), -1.5, 2.5)
            penalty = 0.25 * max(0, g.consec_losses - 1)
            return float(0.55 * bayesian_wr + 0.45 * (exp / 2.0) - penalty)

        pool.sort(key=fitness, reverse=True)
        p1, p2 = pool[0], pool[1]
        worst = pool[-1]

        # Increment generation
        new_gen = int(self.meta.get("generation", 1)) + 1
        self.meta["generation"] = new_gen
        self.meta["invented_count"] = int(self.meta.get("invented_count", 0)) + 1

        # Crossover weights & feature masks
        w1, w2 = np.array(p1.weights), np.array(p2.weights)
        m1, m2 = np.array(p1.mask), np.array(p2.mask)
        pick = self.rng.random(N_FEATURES) < 0.62
        child_w = np.where(pick, w1, w2)
        child_m = np.where(pick, m1, m2)

        # Contrastive Learning Shift (science: push strategy toward winning DNA, away from losing DNA)
        if len(self.win_memory) >= 2 and len(self.loss_memory) >= 2:
            win_centroid = np.mean(self.win_memory[-40:], axis=0)
            loss_centroid = np.mean(self.loss_memory[-40:], axis=0)
            contrastive_dir = win_centroid - loss_centroid
            norm = float(np.linalg.norm(contrastive_dir))
            if norm > 1e-6:
                child_w = child_w + 0.30 * (contrastive_dir / norm)

        # Gaussian & structural feature-mask mutation
        child_w = child_w + self.rng.normal(0.0, 0.18, size=N_FEATURES)
        child_w = np.clip(child_w, -2.5, 2.5)
        flip_idx = self.rng.choice(N_FEATURES, size=2, replace=False)
        child_m[flip_idx] = 1 - child_m[flip_idx]
        if int(np.sum(child_m)) < 6:
            child_m[self.rng.choice(N_FEATURES, size=6, replace=False)] = 1

        # Mutate logic type 25% of time to invent novel architectures
        logic = p1.logic_type if self.rng.random() > 0.25 else str(self.rng.choice(LOGIC_TYPES))

        # Risk DNA evolution
        sl_atr = float(np.clip(0.5 * (p1.sl_atr + p2.sl_atr) + self.rng.normal(0, 0.08), 0.65, 1.45))
        tp1_rr = float(np.clip(0.5 * (p1.tp1_rr + p2.tp1_rr) + self.rng.normal(0, 0.08), 0.75, 1.35))
        tp2_rr = float(np.clip(tp1_rr + self.rng.uniform(0.55, 0.95), tp1_rr + 0.4, 2.4))
        tp3_rr = float(np.clip(tp2_rr + self.rng.uniform(0.65, 1.15), tp2_rr + 0.5, 3.6))
        reentry_atr = float(np.clip(0.5 * (p1.reentry_atr + p2.reentry_atr) + self.rng.normal(0, 0.04), 0.28, 0.58))

        gid = f"APX15_{regime[:2]}G{new_gen}_{uuid.uuid4().hex[:5].upper()}"
        child = StrategyGenome(
            genome_id=gid,
            regime=regime,
            logic_type=logic,
            generation=new_gen,
            weights=np.round(child_w, 4).tolist(),
            mask=child_m.astype(int).tolist(),
            sl_atr=round(sl_atr, 2),
            tp1_rr=round(tp1_rr, 2),
            tp2_rr=round(tp2_rr, 2),
            tp3_rr=round(tp3_rr, 2),
            reentry_atr=round(reentry_atr, 2),
            origin=f"evolved({p1.genome_id[-5:]}x{p2.genome_id[-5:]})",
        )

        self._delete_genome(worst.genome_id)
        self.genomes[child.genome_id] = child
        self._save_genome(child)
        return child

    def best_strategy_summary(self) -> str:
        if not self.genomes:
            return "-"
        best = max(self.genomes.values(), key=lambda g: (g.total_r, g.alpha / (g.alpha + g.beta)))
        return f"{best.genome_id} ({best.logic_type}, {best.total_r:+.2f}R)"
