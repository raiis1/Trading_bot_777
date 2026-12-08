import json, sqlite3, uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import numpy as np

REGIMES = ("TREND_IMPULSE", "MEAN_REVERT", "BREAKOUT_SQUEEZE", "HIGH_VOL_SCALP")
LOGIC_TYPES = ("LINEAR_MOMENTUM", "MEAN_REVERSION", "SQUEEZE_BREAKOUT", "HYBRID_CONFLUENCE")
N_FEATURES = 16

def _ema(a, span):
    al = 2.0 / (span + 1.0)
    out = np.empty_like(a, dtype=np.float64); out[0] = a[0]
    for i in range(1, len(a)): out[i] = al * a[i] + (1.0 - al) * out[i - 1]
    return out

def _rsi(c, period=7):
    d = np.diff(c, prepend=c[0])
    ag = _ema(np.where(d > 0, d, 0.0), period)
    al = _ema(np.where(d < 0, -d, 0.0), period)
    return 100.0 - (100.0 / (1.0 + ag / np.maximum(al, 1e-9)))

def _atr(h, l, c, period=14):
    pc = np.roll(c, 1); pc[0] = c[0]
    return _ema(np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc))), period)

def extract_features_and_regime(m1, m5):
    o, h, l, c, v = m1["open"], m1["high"], m1["low"], m1["close"], m1["volume"]
    c5 = m5["close"]; px = float(c[-1])
    a1 = _atr(h, l, c, 14); atr = float(max(a1[-1], 0.35))
    vol_r = atr / max(float(np.median(a1[-30:])) if len(a1) >= 30 else atr, 0.25)

    e3, e8, e21 = _ema(c, 3), _ema(c, 8), _ema(c, 21)
    f0, f1, f2 = (e3[-1]-e8[-1])/atr, (e8[-1]-e21[-1])/atr, (e8[-1]-e8[-4])/atr

    e5f, e5s = _ema(c5, 5), _ema(c5, 15)
    a5 = float(max(_atr(m5["high"], m5["low"], c5, 10)[-1], 0.5))
    f3, f4 = (e5f[-1]-e5s[-1])/a5, (c5[-1]-e5f[-1])/a5

    w20 = c[-20:]; bm = float(np.mean(w20)); bs = float(max(np.std(w20), 0.15))
    f5 = (px - bm) / (2.0 * bs)
    bw = (4.0 * bs) / max(atr * 4.0, 0.5); f6 = bw - 1.0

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

    vec = np.clip(np.nan_to_num(np.array([f0,f1,f2,f3,f4,f5,f6,f7,f8,f9,f10,f11,f12,f13,f14,f15], dtype=np.float64), nan=0.0, posinf=3.0, neginf=-3.0), -3.0, 3.0)
    ts = abs(f1) + 0.7 * abs(f3)
    reg = "HIGH_VOL_SCALP" if vol_r >= 1.38 else ("BREAKOUT_SQUEEZE" if bw < 0.72 else ("TREND_IMPULSE" if ts >= 1.15 else "MEAN_REVERT"))
    return vec, reg, px, atr

@dataclass
class StrategyGenome:
    genome_id: str; regime: str; logic_type: str; generation: int
    weights: List[float]; mask: List[int]
    sl_atr: float; tp1_rr: float; tp2_rr: float; tp3_rr: float; reentry_atr: float
    alpha: float = 2.0; beta: float = 2.0; total_r: float = 0.0
    trades: int = 0; wins: int = 0; losses: int = 0; consec_losses: int = 0; origin: str = "seed"

    def score_features(self, x):
        w = np.array(self.weights, dtype=np.float64) * np.array(self.mask, dtype=np.float64)
        raw = float(np.dot(w, x)) / max(float(np.sum(np.abs(w))), 1e-6)
        if self.logic_type == "MEAN_REVERSION":
            return float(np.tanh(0.55 * raw + 0.55 * (-0.55*x[5] - 0.35*x[7] + 0.40*x[12] + 0.30*x[8])))
        if self.logic_type == "SQUEEZE_BREAKOUT":
            return float(np.tanh(0.50 * raw + 0.60 * (0.45*x[13] + 0.40*x[11] + 0.35*x[3] + 0.25*x[15])))
        if self.logic_type == "HYBRID_CONFLUENCE":
            return float(np.tanh(raw * (1.25 if x[0] * x[3] > 0 else 0.72)))
        return float(np.tanh(raw * 1.15))

    def thompson_sample(self, rng): return float(rng.beta(max(self.alpha, 0.5), max(self.beta, 0.5)))
    def expectancy(self): return self.total_r / max(self.trades, 1)
    def to_dict(self): return self.__dict__.copy()
    @classmethod
    def from_dict(cls, d): return cls(**d)

class ApexDNABrain:
    def __init__(self, db_path: Path, strategies_per_regime: int = 6, seed: int = 42):
        self.db_path = db_path; self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.spr = strategies_per_regime; self.rng = np.random.default_rng(seed)
        self.genomes: Dict[str, StrategyGenome] = {}
        self.win_memory: List[np.ndarray] = []; self.loss_memory: List[np.ndarray] = []
        self.meta: Dict[str, Any] = {"generation": 1, "invented_count": 0, "vetoed_count": 0, "closes_since_evolve": 0, "online_updates": 0}
        self._init_db(); self._load_state(); self._ensure_population()

    def _conn(self): return sqlite3.connect(self.db_path)

    def _init_db(self):
        with self._conn() as c:
            c.execute("CREATE TABLE IF NOT EXISTS genomes (genome_id TEXT PRIMARY KEY, regime TEXT, payload TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS experience_memory (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT, regime TEXT, outcome TEXT, pnl_r REAL, vec_json TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS brain_meta (k TEXT PRIMARY KEY, v TEXT)")

    def _load_state(self):
        with self._conn() as c:
            for _, _, pl in c.execute("SELECT genome_id, regime, payload FROM genomes").fetchall():
                g = StrategyGenome.from_dict(json.loads(pl)); self.genomes[g.genome_id] = g
            for k, v in c.execute("SELECT k, v FROM brain_meta").fetchall():
                try: self.meta[k] = json.loads(v)
                except Exception: self.meta[k] = v
            for out, vj in c.execute("SELECT outcome, vec_json FROM experience_memory ORDER BY id DESC LIMIT 250").fetchall():
                vec = np.array(json.loads(vj), dtype=np.float64)
                (self.win_memory if out == "WIN" else self.loss_memory).append(vec) if out in ("WIN", "LOSS") else None

    def _save_genome(self, g):
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO genomes VALUES (?,?,?)", (g.genome_id, g.regime, json.dumps(g.to_dict())))

    def _delete_genome(self, gid):
        self.genomes.pop(gid, None)
        with self._conn() as c: c.execute("DELETE FROM genomes WHERE genome_id = ?", (gid,))

    def _save_meta(self):
        with self._conn() as c:
            for k, v in self.meta.items(): c.execute("INSERT OR REPLACE INTO brain_meta VALUES (?,?)", (k, json.dumps(v)))

    def _new_seed_genome(self, regime, logic_type=None, origin="seed"):
        gen = int(self.meta.get("generation", 1))
        if logic_type is None:
            pref = {"TREND_IMPULSE":("LINEAR_MOMENTUM","HYBRID_CONFLUENCE"),"MEAN_REVERT":("MEAN_REVERSION","HYBRID_CONFLUENCE"),"BREAKOUT_SQUEEZE":("SQUEEZE_BREAKOUT","LINEAR_MOMENTUM"),"HIGH_VOL_SCALP":("HYBRID_CONFLUENCE","SQUEEZE_BREAKOUT")}[regime]
            logic_type = str(self.rng.choice(pref))
        w = self.rng.normal(0.0, 0.65, size=N_FEATURES)
        if logic_type == "LINEAR_MOMENTUM": w[[0,1,2,3,10,11]] += 0.65
        elif logic_type == "MEAN_REVERSION": w[[5,7,9,14]] -= 0.70; w[[8,12]] += 0.60
        elif logic_type == "SQUEEZE_BREAKOUT": w[[11,13,15,3]] += 0.70
        else: w[[0,3,8,11,12]] += 0.55
        mask = np.zeros(N_FEATURES, dtype=int); mask[self.rng.choice(N_FEATURES, size=int(self.rng.integers(8, 14)), replace=False)] = 1
        sl = round(float(self.rng.uniform(0.65, 1.05)), 2)
        t1 = round(float(self.rng.uniform(0.75, 1.05)), 2)
        t2 = round(float(t1 + self.rng.uniform(0.45, 0.75)), 2)
        t3 = round(float(t2 + self.rng.uniform(0.50, 0.85)), 2)
        re = round(float(self.rng.uniform(0.32, 0.52)), 2)
        return StrategyGenome(f"APX15_{regime[:2]}G{gen}_{uuid.uuid4().hex[:5].upper()}", regime, logic_type, gen, np.round(np.clip(w,-2.5,2.5),4).tolist(), mask.tolist(), sl, t1, t2, t3, re, origin=origin)

    def _ensure_population(self):
        for reg in REGIMES:
            ex = [g for g in self.genomes.values() if g.regime == reg]
            while len(ex) < self.spr:
                g = self._new_seed_genome(reg, LOGIC_TYPES[len(ex) % len(LOGIC_TYPES)])
                self.genomes[g.genome_id] = g; self._save_genome(g); ex.append(g)

    def compute_dynamic_threshold(self, today_trades, target_min, target_max, base_thr, min_thr, max_thr, utc_hour=None):
        if utc_hour is None:
            now = datetime.now(timezone.utc); utc_hour = now.hour + now.minute / 60.0
        exp_now = 0.5 * (target_min + target_max) * (max(utc_hour, 0.5) / 24.0)
        return float(np.clip(base_thr - 0.025 * (exp_now - today_trades), min_thr, max_thr))

    def is_vetoed_by_loss_memory(self, x, side, sim_thr):
        if len(self.loss_memory) < 3: return False
        probe = x if side == "BUY" else -x; pn = float(np.linalg.norm(probe))
        if pn < 1e-6: return False
        hits = 0
        for lv in self.loss_memory[-80:]:
            ln = float(np.linalg.norm(lv))
            if ln > 1e-6 and float(np.dot(probe, lv) / (pn * ln)) >= sim_thr:
                hits += 1
                if hits >= 2:
                    self.meta["vetoed_count"] = int(self.meta.get("vetoed_count", 0)) + 1
                    self._save_meta(); return True
        return False

    def evaluate(self, x, regime, price, cur_atr, threshold, loss_veto_sim=0.94):
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if not pool: self._ensure_population(); pool = [g for g in self.genomes.values() if g.regime == regime]
        ranked, shadows = [], []
        for g in pool:
            s = g.score_features(x); ranked.append((g.thompson_sample(self.rng), s, g))
            if abs(s) >= max(threshold * 0.85, 0.05):
                shadows.append(self._plan(g, "BUY" if s > 0 else "SELL", abs(s), price, cur_atr, regime, x))
        ranked.sort(key=lambda t: t[0], reverse=True)
        top = ranked[:3]
        ens = sum(w * s for w, s, _ in top) / (sum(w for w, _, _ in top) + 1e-9)
        bv = sum(1 for _, s, _ in top if s > threshold * 0.55)
        sv = sum(1 for _, s, _ in top if s < -threshold * 0.55)
        side = "BUY" if (ens >= threshold and (bv >= 2 or ens >= threshold * 1.30)) else ("SELL" if (ens <= -threshold and (sv >= 2 or abs(ens) >= threshold * 1.30)) else None)
        if side is None or self.is_vetoed_by_loss_memory(x, side, loss_veto_sim):
            return None, shadows
        return self._plan(top[0][2], side, abs(ens), price, cur_atr, regime, x), shadows

    @staticmethod
    def _plan(g, side, conf, px, atr, regime, x):
        sld = max(0.45, min(g.sl_atr * atr, 3.20))
        red = max(0.20, g.reentry_atr * sld)
        sgn = 1.0 if side == "BUY" else -1.0
        return {
            "strategy_id": g.genome_id, "logic_type": g.logic_type, "generation": g.generation, "regime": regime,
            "side": side, "entry": round(px, 2), "reentry": round(px - sgn * red, 2), "sl": round(px - sgn * sld, 2),
            "tp1": round(px + sgn * sld * g.tp1_rr, 2), "tp2": round(px + sgn * sld * g.tp2_rr, 2), "tp3": round(px + sgn * sld * g.tp3_rr, 2),
            "confidence": round(min(conf, 0.99), 3), "feature_vec": x.tolist(),
        }

    def record_outcome(self, genome_id, side, regime, pnl_r, feature_vec, is_live=True, evolve_every=3, learn_rate=0.14):
        g = self.genomes.get(genome_id); wt = 1.0 if is_live else 0.40
        out = "WIN" if pnl_r > 0.05 else ("LOSS" if pnl_r < -0.05 else "BE")
        vec = np.array(feature_vec, dtype=np.float64); signed = vec if side == "BUY" else -vec
        sn = float(np.linalg.norm(signed)); unit = (signed / sn) if sn > 1e-6 else np.zeros(N_FEATURES)

        if g is not None:
            g.trades += 1; g.total_r = round(g.total_r + pnl_r, 4)
            step = learn_rate * wt * float(np.clip(pnl_r, -1.5, 2.0))
            wa = np.clip(np.array(g.weights) + step * unit * np.array(g.mask), -2.5, 2.5)
            g.weights = np.round(wa, 4).tolist()
            if out == "WIN":
                g.wins += 1; g.consec_losses = 0; g.alpha = round(g.alpha + wt * min(1.8, 0.85 + pnl_r * 0.5), 4)
                g.tp2_rr = round(float(np.clip(g.tp2_rr + 0.02 * wt, g.tp1_rr + 0.35, 2.2)), 2)
            elif out == "LOSS":
                g.losses += 1; g.consec_losses += 1; g.beta = round(g.beta + wt * 1.25, 4)
                g.sl_atr = round(float(np.clip(g.sl_atr + 0.03 * wt, 0.60, 1.30)), 2)
            else:
                g.consec_losses = 0; g.alpha = round(g.alpha + 0.20 * wt, 4)
            self._save_genome(g)

        if out == "WIN": self.win_memory = (self.win_memory + [signed])[-200:]
        elif out == "LOSS": self.loss_memory = (self.loss_memory + [signed])[-200:]
        with self._conn() as c:
            c.execute("INSERT INTO experience_memory (ts_utc, regime, outcome, pnl_r, vec_json) VALUES (?,?,?,?,?)",
                      (datetime.now(timezone.utc).isoformat(), regime, out, float(pnl_r), json.dumps(signed.tolist())))

        self.meta["online_updates"] = int(self.meta.get("online_updates", 0)) + 1
        self.meta["closes_since_evolve"] = int(self.meta.get("closes_since_evolve", 0)) + 1
        child = None
        if self.meta["closes_since_evolve"] >= evolve_every or (g is not None and g.consec_losses >= 2):
            child = self.evolve_regime(regime); self.meta["closes_since_evolve"] = 0
        self._save_meta()
        return {"outcome": out, "online_updates": int(self.meta["online_updates"]), "generation": int(self.meta.get("generation", 1)), "evolved_id": child.genome_id if child else None}

    def evolve_regime(self, regime):
        pool = [g for g in self.genomes.values() if g.regime == regime]
        if len(pool) < 3: self._ensure_population(); return None
        pool.sort(key=lambda g: 0.55*(g.alpha/max(g.alpha+g.beta,1.0)) + 0.45*(np.clip(g.expectancy(),-1.5,2.5)/2.0) - 0.28*max(0,g.consec_losses-1), reverse=True)
        p1, p2, worst = pool[0], pool[1], pool[-1]
        ng = int(self.meta.get("generation", 1)) + 1
        self.meta["generation"] = ng; self.meta["invented_count"] = int(self.meta.get("invented_count", 0)) + 1
        pick = self.rng.random(N_FEATURES) < 0.62
        cw = np.where(pick, p1.weights, p2.weights); cm = np.where(pick, p1.mask, p2.mask)
        if len(self.win_memory) >= 2 and len(self.loss_memory) >= 2:
            cd = np.mean(self.win_memory[-40:], axis=0) - np.mean(self.loss_memory[-40:], axis=0)
            nm = float(np.linalg.norm(cd))
            if nm > 1e-6: cw = cw + 0.32 * (cd / nm)
        cw = np.clip(cw + self.rng.normal(0.0, 0.18, size=N_FEATURES), -2.5, 2.5)
        cm[self.rng.choice(N_FEATURES, size=2, replace=False)] ^= 1
        if int(np.sum(cm)) < 6: cm[self.rng.choice(N_FEATURES, size=6, replace=False)] = 1
        lt = p1.logic_type if self.rng.random() > 0.25 else str(self.rng.choice(LOGIC_TYPES))
        sl = round(float(np.clip(0.5*(p1.sl_atr+p2.sl_atr)+self.rng.normal(0,0.06), 0.60, 1.20)), 2)
        t1 = round(float(np.clip(0.5*(p1.tp1_rr+p2.tp1_rr)+self.rng.normal(0,0.06), 0.70, 1.15)), 2)
        t2 = round(float(np.clip(t1+self.rng.uniform(0.45,0.75), t1+0.35, 2.0)), 2)
        t3 = round(float(np.clip(t2+self.rng.uniform(0.50,0.85), t2+0.45, 2.8)), 2)
        re = round(float(np.clip(0.5*(p1.reentry_atr+p2.reentry_atr)+self.rng.normal(0,0.04), 0.28, 0.55)), 2)
        ch = StrategyGenome(f"APX15_{regime[:2]}G{ng}_{uuid.uuid4().hex[:5].upper()}", regime, lt, ng, np.round(cw,4).tolist(), cm.astype(int).tolist(), sl, t1, t2, t3, re, origin=f"evolved({p1.genome_id[-5:]}x{p2.genome_id[-5:]})")
        self._delete_genome(worst.genome_id); self.genomes[ch.genome_id] = ch; self._save_genome(ch)
        return ch

    def best_strategy_summary(self):
        if not self.genomes: return "-"
        b = max(self.genomes.values(), key=lambda g: (g.total_r, g.alpha / (g.alpha + g.beta)))
        return f"{b.genome_id} ({b.logic_type}, {b.total_r:+.2f}R)"
