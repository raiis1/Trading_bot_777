"""
APEX-DNA v17.0 — المختبر التطوري العربي للذكاء التداولي (معاير لمسافات الذهب الحقيقية)
"""

import json
import os
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

REGIMES = ("TREND_IMPULSE", "MEAN_REVERT", "BREAKOUT_SQUEEZE", "HIGH_VOL_SCALP")
LOGIC_TYPES = ("LINEAR_MOMENTUM", "MEAN_REVERSION", "SQUEEZE_BREAKOUT", "HYBRID_CONFLUENCE")
N_FEATURES = 16

REGIME_AR = {
    "TREND_IMPULSE": "اندفاع اتجاهي",
    "MEAN_REVERT": "ارتداد عرضي",
    "BREAKOUT_SQUEEZE": "انفجار سعري",
    "HIGH_VOL_SCALP": "تذبذب سريع",
}

LOGIC_AR = {
    "LINEAR_MOMENTUM": "قناص الزخم",
    "MEAN_REVERSION": "صائد الارتداد",
    "SQUEEZE_BREAKOUT": "كاسر الضغط",
    "HYBRID_CONFLUENCE": "العقل الهجين",
}

AR_ROOTS = {
    "LINEAR_MOMENTUM": ("قناص_الزخم", "سهم_الاتجاه", "نمر_الزخم", "شعاع_المسار"),
    "MEAN_REVERSION": ("صائد_الارتداد", "ميزان_السعر", "ارتداد_ذكي", "مرآة_السوق"),
    "SQUEEZE_BREAKOUT": ("كاسر_الضغط", "برق_الاختراق", "شرارة_الانفجار", "مفجر_القناة"),
    "HYBRID_CONFLUENCE": ("العقل_الهجين", "نخبة_الذهب", "صقر_السيولة", "راصد_القمة"),
}

AR_CODES = "أبجدهوزحطيكلمنسعفصقرشتثخذضظغ"


def ar_regime(code: str) -> str:
    return REGIME_AR.get(code, code)


def ar_logic(code: str) -> str:
    return LOGIC_AR.get(code, code)


def _ema(a: np.ndarray, span: int) -> np.ndarray:
    al = 2.0 / (span + 1.0)
    out = np.empty_like(a, dtype=np.float64)
    out[0] = a[0]
    for i in range(1, len(a)):
        out[i] = al * a[i] + (1.0 - al) * out[i - 1]
    return out


def _rsi(c: np.ndarray, period: int = 7) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    ag = _ema(np.where(d > 0, d, 0.0), period)
    al = _ema(np.where(d < 0, -d, 0.0), period)
    return 100.0 - (100.0 / (1.0 + ag / np.maximum(al, 1e-9)))


def _atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    pc = np.roll(c, 1)
    pc[0] = c[0]
    return _ema(np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc))), period)


def extract_features_and_regime(
    m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]
) -> Tuple[np.ndarray, str, float, float]:
    o, h, l, c, v = m1["open"], m1["high"], m1["low"], m1["close"], m1["volume"]
    c5 = m5["close"]
    px = float(c[-1])
    a1 = _atr(h, l, c, 14)
    atr = float(max(a1[-1], 0.35))
    vol_r = atr / max(float(np.median(a1[-30:])) if len(a1) >= 30 else atr, 0.25)

    e3, e8, e21 = _ema(c, 3), _ema(c, 8), _ema(c, 21)
    f0, f1, f2 = (e3[-1] - e8[-1]) / atr, (e8[-1] - e21[-1]) / atr, (e8[-1] - e8[-4]) / atr

    e5f, e5s = _ema(c5, 5), _ema(c5, 15)
    a5 = float(max(_atr(m5["high"], m5["low"], c5, 10)[-1], 0.5))
    f3, f4 = (e5f[-1] - e5s[-1]) / a5, (c5[-1] - e5f[-1]) / a5

    w20 = c[-20:]
    bm = float(np.mean(w20))
    bs = float(max(np.std(w20), 0.15))
    f5 = (px - bm) / (2.0 * bs)
    bw = (4.0 * bs) / max(atr * 4.0, 0.5)
    f6 = bw - 1.0

    hh, ll = float(np.max(h[-14:])), float(np.min(l[-14:]))
    sk = (px - ll) / max(hh - ll, 0.1)
    hhp, llp = float(np.max(h[-15:-1])), float(np.min(l[-15:-1]))
    skp = (float(c[-2]) - llp) / max(hhp - llp, 0.1)
    f7, f8 = (sk - 0.5) * 2.0, (sk - skp) * 4.0

    r7 = _rsi(c, 7)
    f9, f10 = (r7[-1] - 50.0) / 25.0, (r7[-1] - r7[-3]) / 20.0
    f11 = (0.65 * (c[-1] - c[-2]) + 0.35 * (c[-2] - c[-3])) / atr

    rng = max(h[-1] - l[-1], 0.05)
    f12 = ((c[-1] - o[-1]) + 0.7 * ((min(o[-1], c[-1]) - l[-1]) - (h[-1] - max(o[-1], c[-1])))) / rng
    dh, dl = float(np.max(h[-10:])), float(np.min(l[-10:]))
    f13 = ((px - dl) / max(dh - dl, 0.1) - 0.5) * 2.0

    wl = min(60, len(c))
    vwap = float(np.sum(c[-wl:] * v[-wl:]) / max(np.sum(v[-wl:]), 1.0))
    f14 = (px - vwap) / (atr * 2.0)
    clv = ((c[-1] - l[-1]) - (h[-1] - c[-1])) / rng
    f15 = clv * min(float(v[-1] / max(np.mean(v[-20:]), 1.0)), 2.5)

    vec = np.clip(
        np.nan_to_num(
            np.array([f0, f1, f2, f3, f4, f5, f6, f7, f8, f9, f10, f11, f12, f13, f14, f15], dtype=np.float64),
            nan=0.0,
            posinf=3.0,
            neginf=-3.0,
        ),
        -3.0,
        3.0,
    )
    ts = abs(f1) + 0.7 * abs(f3)
    if vol_r >= 1.38:
        reg = "HIGH_VOL_SCALP"
    elif bw < 0.72:
        reg = "BREAKOUT_SQUEEZE"
    elif ts >= 1.15:
        reg = "TREND_IMPULSE"
    else:
        reg = "MEAN_REVERT"

    # Realistic Gold ATR blending 1m & 5m so SL/TP are never too tight!
    eff_atr = float(max(atr * 2.5, a5 * 1.40))
    return vec, reg, px, eff_atr


@dataclass
class StrategyGenome:
    genome_id: str
    regime: str
    logic_type: str
    generation: int
    weights: List[float]
    mask: List[int]
    sl_atr: float
    tp1_rr: float
    tp2_rr: float
    tp3_rr: float
    reentry_atr: float
    alpha: float = 2.0
    beta: float = 2.0
    total_r: float = 0.0
    trades: int = 0
    wins: int = 0
    losses: int = 0
    consec_losses: int = 0
    origin: str = "تأسيس"
    arabic_name: str = ""

    def display_name(self) -> str:
        return self.arabic_name or self.genome_id

    def win_rate(self) -> float:
        return (100.0 * self.wins / self.trades) if self.trades > 0 else (100.0 * self.alpha / (self.alpha + self.beta))

    def score_features(self, x: np.ndarray) -> float:
        w = np.array(self.weights, dtype=np.float64) * np.array(self.mask, dtype=np.float64)
        raw = float(np.dot(w, x)) / max(float(np.sum(np.abs(w))), 1e-6)
        if self.logic_type == "MEAN_REVERSION":
            return float(np.tanh(0.55 * raw + 0.55 * (-0.55 * x[5] - 0.35 * x[7] + 0.40 * x[12] + 0.30 * x[8])))
        if self.logic_type == "SQUEEZE_BREAKOUT":
            return float(np.tanh(0.50 * raw + 0.60 * (0.45 * x[13] + 0.40 * x[11] + 0.35 * x[3] + 0.25 * x[15])))
        if self.logic_type == "HYBRID_CONFLUENCE":
            return float(np.tanh(raw * (1.25 if x[0] * x[3] > 0 else 0.72)))
        return float(np.tanh(raw * 1.15))

    def thompson_sample(self, rng: np.random.Generator) -> float:
        return float(rng.beta(max(self.alpha, 0.5), max(self.beta, 0.5)))

    def expectancy(self) -> float:
        return self.total_r / max(self.trades, 1)

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StrategyGenome":
        data = dict(d)
        data.setdefault("arabic_name", "")
        return cls(**data)


class ApexDNABrain:
    def __init__(self, db_path: Path, strategies_per_regime: int = 6, seed: int = 42) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.spr = strategies_per_regime
        self.rng = np.random.default_rng(seed)
        self.genomes: Dict[str, StrategyGenome] = {}
        self.win_memory: List[np.ndarray] = []
        self.loss_memory: List[np.ndarray] = []
        self.meta: Dict[str, Any] = {
            "generation": 1,
            "invented_count": 0,
            "vetoed_count": 0,
            "closes_since_evolve": 0,
            "online_updates": 0,
            "forced_trains": 0,
            "training_trades_done": 0,
        }
        self._init_db()
        self._load_state()
        self._ensure_population()

    def _conn(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS genomes (genome_id TEXT PRIMARY KEY, regime TEXT, payload TEXT)")
            c.execute(
                "CREATE TABLE IF NOT EXISTS experience_memory ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT, regime TEXT, outcome TEXT, pnl_r REAL, vec_json TEXT)"
            )
            c.execute("CREATE TABLE IF NOT EXISTS brain_meta (k TEXT PRIMARY KEY, v TEXT)")

    def _make_arabic_name(self, logic_type: str, gen: int) -> str:
        roots = AR_ROOTS.get(logic_type, ("استراتيجية_ذكية",))
        root = str(self.rng.choice(roots))
        ch = AR_CODES[int(self.rng.integers(0, len(AR_CODES)))]
        num = int(self.rng.integers(1, 99))
        return f"{root}_ج{gen}_{ch}{num}"

    def _load_state(self) -> None:
        with self._conn() as c:
            for _, _, pl in c.execute("SELECT genome_id, regime, payload FROM genomes").fetchall():
                g = StrategyGenome.from_dict(json.loads(pl))
                if not g.arabic_name:
                    g.arabic_name = self._make_arabic_name(g.logic_type, g.generation)
                    self._save_genome(g)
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

    def _save_genome(self, g: StrategyGenome) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO genomes VALUES (?,?,?)", (g.genome_id, g.regime, json.dumps(g.to_dict(), ensure_ascii=False)))

    def _delete_genome(self, gid: str) -> None:
        self.genomes.pop(gid, None)
        with self._conn() as c:
            c.execute("DELETE FROM genomes WHERE genome_id = ?", (gid,))

    def _save_meta(self) -> None:
        with self._conn() as c:
            for k, v in self.meta.items():
                c.execute("INSERT OR REPLACE INTO brain_meta VALUES (?,?)", (k, json.dumps(v, ensure_ascii=False)))

    def _new_seed_genome(self, regime: str, logic_type: Optional[str] = None, origin: str = "تأسيس") -> StrategyGenome:
        gen = int(self.meta.get("generation", 1))
        if logic_type is None:
            pref = {
                "TREND_IMPULSE": ("LINEAR_MOMENTUM", "HYBRID_CONFLUENCE"),
                "MEAN_REVERT": ("MEAN_REVERSION", "HYBRID_CONFLUENCE"),
                "BREAKOUT_SQUEEZE": ("SQUEEZE_BREAKOUT", "LINEAR_MOMENTUM"),
                "HIGH_VOL_SCALP": ("HYBRID_CONFLUENCE", "SQUEEZE_BREAKOUT"),
            }[regime]
            logic_type = str(self.rng.choice(pref))

        w = self.rng.normal(0.0, 0.65, size=N_FEATURES)
        if logic_type == "LINEAR_MOMENTUM":
            w[[0, 1, 2, 3, 10, 11]] += 0.65
        elif logic_type == "MEAN_REVERSION":
            w[[5, 7, 9, 14]] -= 0.70
            w[[8, 12]] += 0.60
        elif logic_type == "SQUEEZE_BREAKOUT":
            w[[11, 13, 15, 3]] += 0.70
        else:
            w[[0, 3, 8, 11, 12]] += 0.55

        mask = np.zeros(N_FEATURES, dtype=int)
        mask[self.rng.choice(N_FEATURES, size=int(self.rng.integers(8, 14)), replace=False)] = 1

        sl = round(float(self.rng.uniform(0.95, 1.35)), 2)
        t1 = round(float(self.rng.uniform(0.85, 1.15)), 2)
        t2 = round(float(t1 + self.rng.uniform(0.55, 0.85)), 2)
        t3 = round(float(t2 + self.rng.uniform(0.65, 1.05)), 2)
        re = round(float(self.rng.uniform(0.42, 0.56)), 2)

        gid = f"APX17_{regime[:2]}G{gen}_{uuid.uuid4().hex[:5].upper()}"
        ar_name = self._make_arabic_name(logic_type, gen)
        return StrategyGenome(
            gid, regime, logic_type, gen, np.round(np.clip(w, -2.5, 2.5), 4).tolist(),
            mask.tolist(), sl, t1, t2, t3, re, origin=origin, arabic_name=ar_name,
        )

    def _ensure_population(self) -> None:
        for reg in REGIMES:
            ex = [g for g in self.genomes.values() if g.regime == reg]
            while len(ex) < self.spr:
                g = self._new_seed_genome(reg, LOGIC_TYPES[len(ex) % len(LOGIC_TYPES)])
                self.genomes[g.genome_id] = g
                self._save_genome(g)
                ex.append(g)

    def compute_dynamic_threshold(
        self, today_trades: int, target_min: int, target_max: int, base_thr: float, min_thr: float, max_thr: float, utc_hour: Optional[float] = None
    ) -> float:
        if utc_hour is None:
            now = datetime.now(timezone.utc)
            utc_hour = now.hour + now.minute / 60.0
        exp_now = 0.5 * (target_min + target_max) * (max(utc_hour, 0.5) / 24.0)
        return float(np.clip(base_thr - 0.025 * (exp_now - today_trades), min_thr, max_thr))

    def is_vetoed_by_loss_memory(self, x: np.ndarray, side: str, sim_thr: float) -> bool:
        if len(self.loss_memory) < 3:
            return False
        probe = x if side == "BUY" else -x
        pn = float(np.linalg.norm(probe))
        if pn < 1e-6:
            return False
        hits = 0
        for lv in self.loss_memory[-80:]:
            ln = float(np.linalg.norm(lv))
            if ln > 1e-6 and float(np.dot(probe, lv) / (pn * ln)) >= sim_thr:
                hits += 1
                if hits >= 2:
                    self.meta["vetoed_count"] = int(self.meta.get("vetoed_count", 0)) + 1
                    self._save_meta()
                    return True
        return False

    def evaluate(
        self,
        x: np.ndarray,
        regime: str,
        price: float,
        eff_atr: float,
        threshold: float,
        loss_veto_sim: float = 0.94,
        quality_gate: bool = False,
        council: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]]]:
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if not pool:
            self._ensure_population()
            pool = [g for g in self.genomes.values() if g.regime == regime]

        ranked, shadows = [], []
        for g in pool:
            s = g.score_features(x)
            ranked.append((g.thompson_sample(self.rng), s, g))
            if abs(s) >= max(threshold * 0.85, 0.05):
                shadows.append(self.build_plan(g, "BUY" if s > 0 else "SELL", abs(s), price, eff_atr, regime, x, council))

        ranked.sort(key=lambda t: t[0], reverse=True)
        top = ranked[:3]
        ens = sum(w * s for w, s, _ in top) / (sum(w for w, _, _ in top) + 1e-9)

        # Fuse evolutionary brain score (55%) + 7-Agent Council consensus (45%)
        council_score = float((council or {}).get("score", 0.0))
        blended = 0.55 * ens + 0.45 * council_score if council else ens

        bv = sum(1 for _, s, _ in top if s > threshold * 0.50)
        sv = sum(1 for _, s, _ in top if s < -threshold * 0.50)
        c_side = (council or {}).get("side")
        c_agree = int((council or {}).get("agree_count", 0))

        side = None
        if blended >= threshold and (bv >= 2 or c_side == "BUY"):
            side = "BUY"
        elif blended <= -threshold and (sv >= 2 or c_side == "SELL"):
            side = "SELL"

        # Prevent trading directly against strong Council majority (4+ experts)
        if side is not None and c_side is not None and c_side != side and c_agree >= 4:
            return None, shadows

        if side is None or self.is_vetoed_by_loss_memory(x, side, loss_veto_sim):
            return None, shadows

        lead = top[0][2]
        if quality_gate and lead.trades >= 3 and lead.total_r < -0.5:
            proven = [g for _, _, g in ranked if g.total_r >= 0.0]
            if proven:
                lead = proven[0]

        return self.build_plan(lead, side, abs(blended), price, eff_atr, regime, x, council), shadows

    def force_training_plan(
        self, x: np.ndarray, regime: str, price: float, eff_atr: float, forced_side: str = "AUTO", council: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if not pool:
            self._ensure_population()
            pool = [g for g in self.genomes.values() if g.regime == regime]
        pool.sort(key=lambda g: (g.trades, -(g.alpha / (g.alpha + g.beta))))
        chosen = pool[0]
        score = chosen.score_features(x)
        c_side = (council or {}).get("side")
        if forced_side.upper() in ("BUY", "SELL"):
            side = forced_side.upper()
        elif c_side in ("BUY", "SELL"):
            side = c_side
        else:
            side = "BUY" if score >= 0 else "SELL"
        plan = self.build_plan(chosen, side, max(abs(score), 0.35), price, eff_atr, regime, x, council)
        plan["is_training"] = True
        plan["forced"] = True
        return plan

    @staticmethod
    def build_plan(
        g: StrategyGenome,
        side: str,
        conf: float,
        px: float,
        eff_atr: float,
        regime: str,
        x: np.ndarray,
        council: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        # Calibrated Gold distances (never tight!)
        min_sl = float(os.getenv("MIN_SL_USD", "5.0"))
        max_sl = float(os.getenv("MAX_SL_USD", "9.5"))
        sld = max(min_sl, min(g.sl_atr * eff_atr, max_sl))
        red = max(2.2, min(max(g.reentry_atr, 0.45) * sld, sld * 0.60))

        tp1_d = max(sld * max(g.tp1_rr, 0.85), 4.5)
        tp2_d = max(sld * max(g.tp2_rr, 1.45), tp1_d + 3.2)
        tp3_d = max(sld * max(g.tp3_rr, 2.20), tp2_d + 4.2)

        agree_bonus = 0.03 * int((council or {}).get("agree_count", 0))
        cal_conf = round(min(0.97, max(0.64, 0.56 + conf * 0.75 + agree_bonus)), 3)

        sgn = 1.0 if side == "BUY" else -1.0
        pol = (council or {}).get("policy") or {}
        votes_map = {
            aid: round(float(rep.get("vote", 0.0)), 3)
            for aid, rep in ((council or {}).get("reports") or {}).items()
        }

        return {
            "strategy_id": g.genome_id,
            "strategy_name": g.display_name(),
            "logic_type": g.logic_type,
            "logic_ar": ar_logic(g.logic_type),
            "generation": g.generation,
            "regime": regime,
            "regime_ar": ar_regime(regime),
            "side": side,
            "entry": round(px, 2),
            "reentry": round(px - sgn * red, 2),
            "sl": round(px - sgn * sld, 2),
            "tp1": round(px + sgn * tp1_d, 2),
            "tp2": round(px + sgn * tp2_d, 2),
            "tp3": round(px + sgn * tp3_d, 2),
            "confidence": cal_conf,
            "feature_vec": x.tolist(),
            "council_agree": int((council or {}).get("agree_count", 0)),
            "council_total": int((council or {}).get("total_voters", 6)),
            "council_summary": list((council or {}).get("summary_lines") or []),
            "council_votes": votes_map,
            "hour_utc": int((council or {}).get("hour_utc", datetime.now(timezone.utc).hour)),
            "early_be_r": float(pol.get("early_be_r", 0.55)),
            "be_lock_usd": float(pol.get("be_lock_usd", 0.65)),
            "tp1_book_pct": float(pol.get("tp1_book_pct", 0.50)),
            "tp2_book_pct": float(pol.get("tp2_book_pct", 0.30)),
            "trail_dist_usd": float(pol.get("trail_dist_usd", 3.20)),
        }

    def record_outcome(
        self,
        genome_id: str,
        side: str,
        regime: str,
        pnl_r: float,
        feature_vec: List[float],
        is_live: bool = True,
        is_training: bool = False,
        evolve_every: int = 3,
        learn_rate: float = 0.14,
    ) -> Dict[str, Any]:
        g = self.genomes.get(genome_id)
        wt = 1.0 if (is_live or is_training) else 0.45
        out = "WIN" if pnl_r > 0.05 else ("LOSS" if pnl_r < -0.05 else "BE")
        vec = np.array(feature_vec, dtype=np.float64)
        signed = vec if side == "BUY" else -vec
        sn = float(np.linalg.norm(signed))
        unit = (signed / sn) if sn > 1e-6 else np.zeros(N_FEATURES)

        if g is not None:
            g.trades += 1
            g.total_r = round(g.total_r + pnl_r, 4)
            step = learn_rate * wt * float(np.clip(pnl_r, -1.5, 2.0))
            wa = np.clip(np.array(g.weights) + step * unit * np.array(g.mask), -2.5, 2.5)
            g.weights = np.round(wa, 4).tolist()
            if out == "WIN":
                g.wins += 1
                g.consec_losses = 0
                g.alpha = round(g.alpha + wt * min(1.8, 0.85 + pnl_r * 0.5), 4)
                g.tp2_rr = round(float(np.clip(g.tp2_rr + 0.02 * wt, g.tp1_rr + 0.40, 2.4)), 2)
            elif out == "LOSS":
                g.losses += 1
                g.consec_losses += 1
                g.beta = round(g.beta + wt * 1.25, 4)
                g.sl_atr = round(float(np.clip(g.sl_atr + 0.03 * wt, 0.85, 1.60)), 2)
            else:
                g.consec_losses = 0
                g.alpha = round(g.alpha + 0.25 * wt, 4)
            self._save_genome(g)

        if out == "WIN":
            self.win_memory = (self.win_memory + [signed])[-250:]
        elif out == "LOSS":
            self.loss_memory = (self.loss_memory + [signed])[-250:]

        with self._conn() as c:
            c.execute(
                "INSERT INTO experience_memory (ts_utc, regime, outcome, pnl_r, vec_json) VALUES (?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(), regime, out, float(pnl_r), json.dumps(signed.tolist())),
            )

        self.meta["online_updates"] = int(self.meta.get("online_updates", 0)) + 1
        if is_training:
            self.meta["training_trades_done"] = int(self.meta.get("training_trades_done", 0)) + 1
        self.meta["closes_since_evolve"] = int(self.meta.get("closes_since_evolve", 0)) + 1

        child = None
        if self.meta["closes_since_evolve"] >= evolve_every or (g is not None and g.consec_losses >= 2):
            child = self.evolve_regime(regime)
            self.meta["closes_since_evolve"] = 0
        self._save_meta()
        return {
            "outcome": out,
            "online_updates": int(self.meta["online_updates"]),
            "generation": int(self.meta.get("generation", 1)),
            "evolved_id": child.genome_id if child else None,
            "evolved_name": child.display_name() if child else None,
        }

    def evolve_regime(self, regime: str) -> Optional[StrategyGenome]:
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if len(pool) < 3:
            self._ensure_population()
            return None
        pool.sort(
            key=lambda g: 0.55 * (g.alpha / max(g.alpha + g.beta, 1.0))
            + 0.45 * (np.clip(g.expectancy(), -1.5, 2.5) / 2.0)
            - 0.28 * max(0, g.consec_losses - 1),
            reverse=True,
        )
        p1, p2, worst = pool[0], pool[1], pool[-1]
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
        sl = round(float(np.clip(0.5 * (p1.sl_atr + p2.sl_atr) + self.rng.normal(0, 0.08), 0.90, 1.50)), 2)
        t1 = round(float(np.clip(0.5 * (p1.tp1_rr + p2.tp1_rr) + self.rng.normal(0, 0.06), 0.85, 1.25)), 2)
        t2 = round(float(np.clip(t1 + self.rng.uniform(0.55, 0.85), t1 + 0.45, 2.3)), 2)
        t3 = round(float(np.clip(t2 + self.rng.uniform(0.65, 1.05), t2 + 0.55, 3.2)), 2)
        re = round(float(np.clip(0.5 * (p1.reentry_atr + p2.reentry_atr) + self.rng.normal(0, 0.04), 0.40, 0.58)), 2)

        gid = f"APX17_{regime[:2]}G{ng}_{uuid.uuid4().hex[:5].upper()}"
        ar_name = self._make_arabic_name(lt, ng)
        ch = StrategyGenome(
            gid, regime, lt, ng, np.round(cw, 4).tolist(), cm.astype(int).tolist(),
            sl, t1, t2, t3, re, origin=f"تطور({p1.display_name()} × {p2.display_name()})", arabic_name=ar_name,
        )
        self._delete_genome(worst.genome_id)
        self.genomes[ch.genome_id] = ch
        self._save_genome(ch)
        return ch

    def force_learn_all_regimes(self) -> Dict[str, Any]:
        replay = self.deep_replay_train(epochs=3)
        born = []
        for reg in REGIMES:
            ch = self.evolve_regime(reg)
            if ch:
                born.append(f"{ch.display_name()} ({ar_regime(reg)})")
        self.meta["forced_trains"] = int(self.meta.get("forced_trains", 0)) + 1
        self._save_meta()
        return {
            "generation": int(self.meta.get("generation", 1)),
            "born": born,
            "replayed_samples": replay["samples"],
            "genomes_tuned": replay["genomes_tuned"],
            "forced_trains": int(self.meta["forced_trains"]),
        }

    def deep_replay_train(self, epochs: int = 5, lr: float = 0.06) -> Dict[str, Any]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT regime, outcome, pnl_r, vec_json FROM experience_memory ORDER BY id DESC LIMIT 120"
            ).fetchall()
        if not rows:
            return {"samples": 0, "genomes_tuned": 0}

        tuned = set()
        for _ in range(epochs):
            for reg, out, pnl_r, vj in rows:
                vec = np.array(json.loads(vj), dtype=np.float64)
                nm = float(np.linalg.norm(vec))
                if nm < 1e-6:
                    continue
                unit = vec / nm
                reward = float(np.clip(pnl_r, -1.2, 1.5))
                for g in self.genomes.values():
                    if g.regime != reg:
                        continue
                    wa = np.array(g.weights, dtype=np.float64)
                    ma = np.array(g.mask, dtype=np.float64)
                    wa = np.clip(wa + (lr * 0.25 * reward) * unit * ma, -2.5, 2.5)
                    g.weights = np.round(wa, 4).tolist()
                    tuned.add(g.genome_id)

        for gid in tuned:
            self._save_genome(self.genomes[gid])
        self.meta["online_updates"] = int(self.meta.get("online_updates", 0)) + len(rows)
        self._save_meta()
        return {"samples": len(rows), "genomes_tuned": len(tuned)}

    def reset_loss_memory(self) -> int:
        cnt = len(self.loss_memory)
        self.loss_memory.clear()
        with self._conn() as c:
            c.execute("DELETE FROM experience_memory WHERE outcome = 'LOSS'")
        self._save_meta()
        return cnt

    def top_strategies(self, limit: int = 6) -> List[Dict[str, Any]]:
        ranked = sorted(
            self.genomes.values(),
            key=lambda g: (g.total_r, g.alpha / (g.alpha + g.beta)),
            reverse=True,
        )[:limit]
        return [
            {
                "name": g.display_name(),
                "regime_ar": ar_regime(g.regime),
                "logic_ar": ar_logic(g.logic_type),
                "gen": g.generation,
                "trades": g.trades,
                "win_rate": round(g.win_rate(), 1),
                "total_r": round(g.total_r, 2),
            }
            for g in ranked
        ]

    def best_strategy_summary(self) -> str:
        top = self.top_strategies(1)
        if not top:
            return "-"
        t = top[0]
        return f"{t['name']} ({t['logic_ar']} | {t['total_r']:+.2f}R)"
