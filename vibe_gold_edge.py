#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# vibe_gold_edge.py — Lightweight Institutional Edge Engine for APEX-DNA (XAU/USD)
# Extracted & optimized from Vibe-Trading (pure Python, <1 MB RAM, zero extra deps):
#   1. 13-Pattern Candlestick Detector (M5 + M1)
#   2. Ichimoku Kinko Hyo Triple-Filter Cloud Engine
#   3. Pure-Python Smart Money Concepts (Swing Fractals + BOS/CHoCH + Active FVG)
#   4. HV Percentile Volatility Regime + 24-Bar VWAP Band Z-Score & POC + Adaptive RR
#   5. Fail-Closed Filesystem Kill-Switch (data/HALT)
from __future__ import annotations
import json, math, os, time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = Path(__file__).resolve().parent
HALT_FILE = BASE_DIR / "data" / "HALT"

def is_halted() -> bool:
    return HALT_FILE.exists()

def read_halt_info() -> Optional[Dict[str, Any]]:
    if not HALT_FILE.exists():
        return None
    try:
        return json.loads(HALT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"reason": "HALT sentinel present", "by": "file"}

def trip_halt(reason: str = "manual", by: str = "dev") -> Path:
    HALT_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = HALT_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"tripped_at": int(time.time()), "by": by, "reason": reason}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, HALT_FILE)
    return HALT_FILE

def clear_halt() -> bool:
    try:
        if HALT_FILE.exists():
            HALT_FILE.unlink()
            return True
    except OSError:
        pass
    return False

def normalize_candles(raw: Any, max_bars: int = 160) -> List[Dict[str, float]]:
    if raw is None:
        return []
    bars: List[Dict[str, float]] = []
    if hasattr(raw, "iloc") and hasattr(raw, "columns"):
        try:
            cols_map = {str(c).lower(): c for c in raw.columns}
            ko = cols_map.get("open") or cols_map.get("o")
            kh = cols_map.get("high") or cols_map.get("h")
            kl = cols_map.get("low") or cols_map.get("l")
            kc = cols_map.get("close") or cols_map.get("c")
            kv = cols_map.get("volume") or cols_map.get("vol") or cols_map.get("v")
            if not (ko and kh and kl and kc):
                return []
            sub = raw.iloc[-max_bars:]
            vs_l = sub[kv].tolist() if kv else [1.0] * len(sub)
            for o, h, l, c, v in zip(sub[ko].tolist(), sub[kh].tolist(), sub[kl].tolist(), sub[kc].tolist(), vs_l):
                o, h, l, c = float(o), float(h), float(l), float(c)
                v = float(v) if v is not None and not math.isnan(float(v)) else 1.0
                if not (math.isnan(o) or math.isnan(h) or math.isnan(l) or math.isnan(c)) and c > 0:
                    bars.append({"o": o, "h": h, "l": l, "c": c, "v": max(v, 1.0)})
            return bars
        except Exception:
            return []
    if isinstance(raw, (list, tuple)):
        for item in raw[-max_bars:]:
            try:
                if isinstance(item, dict):
                    o = float(item.get("open", item.get("o", item.get("Open", 0))))
                    h = float(item.get("high", item.get("h", item.get("High", 0))))
                    l = float(item.get("low", item.get("l", item.get("Low", 0))))
                    c = float(item.get("close", item.get("c", item.get("Close", 0))))
                    v = float(item.get("volume", item.get("vol", item.get("v", item.get("Volume", 1.0)))) or 1.0)
                elif isinstance(item, (list, tuple)) and len(item) >= 4:
                    if len(item) >= 5 and float(item[0]) > 1e8:
                        o, h, l, c = float(item[1]), float(item[2]), float(item[3]), float(item[4])
                        v = float(item[5]) if len(item) >= 6 else 1.0
                    else:
                        o, h, l, c = float(item[0]), float(item[1]), float(item[2]), float(item[3])
                        v = float(item[4]) if len(item) >= 5 else 1.0
                else:
                    continue
                if c > 0 and h >= l:
                    bars.append({"o": o, "h": h, "l": l, "c": c, "v": max(v, 1.0)})
            except Exception:
                continue
    return bars

def detect_candlestick_patterns(bars: List[Dict[str, float]], shadow_ratio: float = 2.0) -> Dict[str, Any]:
    if len(bars) < 4:
        return {"score": 0.0, "direction": 0, "patterns": []}
    b1, b2, b3 = bars[-3], bars[-2], bars[-1]
    o, h, l, c = b3["o"], b3["h"], b3["l"], b3["c"]
    o1, h1, l1, c1 = b2["o"], b2["h"], b2["l"], b2["c"]
    o2, h2, l2, c2 = b1["o"], b1["h"], b1["l"], b1["c"]
    bd = abs(c - o)
    us = h - max(o, c)
    ls = min(o, c) - l
    bd1 = abs(c1 - o1)
    rng1 = max(h1 - l1, 1e-9)
    bd2 = abs(c2 - o2)
    pts, found = 0.0, []
    if bd > 0:
        if ls >= shadow_ratio * bd and us < bd and c1 < c2:
            pts += 1.0; found.append("HAMMER")
        elif us >= shadow_ratio * bd and ls < bd:
            if c1 > c2:
                pts -= 1.0; found.append("SHOOTING_STAR")
            else:
                pts += 0.6; found.append("INV_HAMMER")
    prev_bear, prev_bull = c1 < o1, c1 > o1
    curr_bull, curr_bear = c > o, c < o
    if prev_bear and curr_bull and c >= o1 and o <= c1 and bd >= bd1 * 0.95:
        pts += 1.5; found.append("BULL_ENGULF")
    elif prev_bull and curr_bear and c <= o1 and o >= c1 and bd >= bd1 * 0.95:
        pts -= 1.5; found.append("BEAR_ENGULF")
    if bd1 > bd * 1.15 and max(o, c) <= max(o1, c1) and min(o, c) >= min(o1, c1):
        if prev_bear and curr_bull:
            pts += 0.7; found.append("BULL_HARAMI")
        elif prev_bull and curr_bear:
            pts -= 0.7; found.append("BEAR_HARAMI")
    mid1 = (o1 + c1) / 2.0
    if prev_bear and curr_bull and o <= c1 + rng1 * 0.1 and c > mid1 and c < o1:
        pts += 1.0; found.append("PIERCING")
    elif prev_bull and curr_bear and o >= c1 - rng1 * 0.1 and c < mid1 and c > o1:
        pts -= 1.0; found.append("DARK_CLOUD")
    day2_small = (bd1 / rng1) < 0.35
    mid2 = (o2 + c2) / 2.0
    if c2 < o2 and day2_small and curr_bull and c > mid2 and bd2 > 0:
        pts += 1.4; found.append("MORNING_STAR")
    elif c2 > o2 and day2_small and curr_bear and c < mid2 and bd2 > 0:
        pts -= 1.4; found.append("EVENING_STAR")
    if c2 > o2 and c1 > o1 and c > o and c1 > c2 and c > c1 and o1 >= o2 and o >= o1:
        pts += 1.4; found.append("3_WHITE_SOLDIERS")
    elif c2 < o2 and c1 < o1 and c < o and c1 < c2 and c < c1 and o1 <= o2 and o <= o1:
        pts -= 1.4; found.append("3_BLACK_CROWS")
    norm_score = max(-1.0, min(1.0, pts / 2.5))
    return {"score": round(norm_score, 3), "direction": 1 if norm_score > 0.15 else (-1 if norm_score < -0.15 else 0), "patterns": found}

def compute_ichimoku_edge(bars: List[Dict[str, float]]) -> Dict[str, Any]:
    if len(bars) < 60:
        return {"score": 0.0, "direction": 0, "state": "WARMUP", "tk_cross": 0}
    def dmid(sl: List[Dict[str, float]]) -> float:
        return (max(b["h"] for b in sl) + min(b["l"] for b in sl)) / 2.0
    tenkan_now, kijun_now = dmid(bars[-9:]), dmid(bars[-26:])
    tenkan_prev, kijun_prev = dmid(bars[-10:-1]), dmid(bars[-27:-1])
    idx_s = len(bars) - 26
    if idx_s >= 52:
        span_a = (dmid(bars[idx_s - 9 : idx_s]) + dmid(bars[idx_s - 26 : idx_s])) / 2.0
        span_b = dmid(bars[idx_s - 52 : idx_s])
    else:
        span_a, span_b = (tenkan_now + kijun_now) / 2.0, dmid(bars[-52:])
    close = bars[-1]["c"]
    cloud_top, cloud_bot = max(span_a, span_b), min(span_a, span_b)
    tk_cross = 1 if (tenkan_now > kijun_now and tenkan_prev <= kijun_prev) else (-1 if (tenkan_now < kijun_now and tenkan_prev >= kijun_prev) else 0)
    score = 0.0
    if close > cloud_top:
        score += 0.45; state = "ABOVE_CLOUD"
    elif close < cloud_bot:
        score -= 0.45; state = "BELOW_CLOUD"
    else:
        state = "IN_CLOUD"
    score += 0.20 if span_a > span_b else (-0.20 if span_a < span_b else 0.0)
    score += 0.20 if tenkan_now > kijun_now else (-0.20 if tenkan_now < kijun_now else 0.0)
    if tk_cross == 1 and close > cloud_top and span_a > span_b:
        score = 1.0
    elif tk_cross == -1 and close < cloud_bot and span_a < span_b:
        score = -1.0
    score = max(-1.0, min(1.0, score))
    return {"score": round(score, 3), "direction": 1 if score >= 0.35 else (-1 if score <= -0.35 else 0), "state": state, "tk_cross": tk_cross, "cloud_top": round(cloud_top, 2), "cloud_bot": round(cloud_bot, 2)}

def compute_smc_edge(bars: List[Dict[str, float]], swing_len: int = 4) -> Dict[str, Any]:
    n = len(bars)
    if n < swing_len * 2 + 6:
        return {"score": 0.0, "direction": 0, "event": "NONE", "fvg": 0}
    shs: List[Tuple[int, float]] = []
    sls: List[Tuple[int, float]] = []
    for i in range(swing_len, n - swing_len):
        hi, lo = bars[i]["h"], bars[i]["l"]
        if all(hi >= bars[j]["h"] for j in range(i - swing_len, i + swing_len + 1) if j != i):
            shs.append((i, hi))
        if all(lo <= bars[j]["l"] for j in range(i - swing_len, i + swing_len + 1) if j != i):
            sls.append((i, lo))
    if not shs or not sls:
        return {"score": 0.0, "direction": 0, "event": "NONE", "fvg": 0}
    last_sh, last_sl = shs[-1][1], sls[-1][1]
    prev_trend = 0
    if len(shs) >= 2 and len(sls) >= 2:
        if shs[-1][1] > shs[-2][1] and sls[-1][1] > sls[-2][1]:
            prev_trend = 1
        elif shs[-1][1] < shs[-2][1] and sls[-1][1] < sls[-2][1]:
            prev_trend = -1
    rec_c = [b["c"] for b in bars[-3:]]
    if any(c > last_sh for c in rec_c):
        sdir, event = 1, ("CHOCH_BULL" if prev_trend == -1 else "BOS_BULL")
    elif any(c < last_sl for c in rec_c):
        sdir, event = -1, ("CHOCH_BEAR" if prev_trend == 1 else "BOS_BEAR")
    else:
        sdir = prev_trend
        event = "TREND_UP" if prev_trend == 1 else ("TREND_DN" if prev_trend == -1 else "RANGE")
    fvg_dir, curr_p = 0, bars[-1]["c"]
    for i in range(max(2, n - 12), n):
        if bars[i]["l"] > bars[i - 2]["h"] and curr_p >= bars[i - 2]["h"]:
            fvg_dir = 1
        elif bars[i]["h"] < bars[i - 2]["l"] and curr_p <= bars[i - 2]["l"]:
            fvg_dir = -1
    score = (0.85 * sdir) if event.startswith("CHOCH") else ((0.65 * sdir) if event.startswith("BOS") else (0.25 * sdir))
    if fvg_dir != 0:
        score = (score + 0.20 * fvg_dir) if fvg_dir == sdir else ((score + 0.35 * fvg_dir) if sdir == 0 else score * 0.60)
    score = max(-1.0, min(1.0, score))
    return {"score": round(score, 3), "direction": 1 if score > 0.25 else (-1 if score < -0.25 else 0), "event": event, "fvg": fvg_dir, "last_sh": round(last_sh, 2), "last_sl": round(last_sl, 2)}

def compute_vol_and_vwap(bars: List[Dict[str, float]], hv_win: int = 16, lookback: int = 72) -> Dict[str, Any]:
    n = len(bars)
    if n < 20:
        c0 = bars[-1]["c"] if bars else 0.0
        return {"hv_pct": 50.0, "regime": "NORMAL", "vwap": c0, "poc": c0, "atr": 1.8, "vwap_z": 0.0, "sl_scale": 1.0, "tp_scale": 1.0}
    trs = [max(bars[i]["h"] - bars[i]["l"], abs(bars[i]["h"] - bars[i - 1]["c"]), abs(bars[i]["l"] - bars[i - 1]["c"])) for i in range(1, n)]
    atr14 = sum(trs[-14:]) / max(1, len(trs[-14:]))
    rets = [math.log(bars[i]["c"] / bars[i - 1]["c"]) for i in range(1, n) if bars[i - 1]["c"] > 0]
    hvs = []
    for i in range(hv_win, len(rets) + 1):
        w = rets[i - hv_win : i]
        m = sum(w) / hv_win
        hvs.append(math.sqrt(sum((x - m) ** 2 for x in w) / max(1, hv_win - 1)))
    if len(hvs) >= 5:
        ref = hvs[-min(lookback, len(hvs)) :]
        hv_pct = (sum(1 for x in ref if x <= hvs[-1]) / len(ref)) * 100.0
    else:
        hv_pct = 50.0
    sess = bars[-min(24, n) :]
    vwap = sum(((b["h"] + b["l"] + b["c"]) / 3.0) * b["v"] for b in sess) / (sum(b["v"] for b in sess) or 1.0)
    diffs = [b["c"] - vwap for b in sess]
    md = sum(diffs) / len(diffs)
    bstd = math.sqrt(sum((d - md) ** 2 for d in diffs) / max(1, len(diffs)))
    vp = bars[-min(48, n) :]
    lo_p, hi_p = min(b["l"] for b in vp), max(b["h"] for b in vp)
    span = max(hi_p - lo_p, 1e-6)
    bins = [0.0] * 16
    for b in vp:
        bins[min(15, max(0, int(((b["c"] - lo_p) / span) * 16)))] += b["v"]
    poc = lo_p + ((max(range(16), key=lambda k: bins[k]) + 0.5) / 16.0) * span
    vwap_z = (bars[-1]["c"] - vwap) / max(bstd, atr14 * 0.5, 0.25)
    if hv_pct < 22.0:
        regime, sl_s, tp_s = "SQUEEZE", 0.88, 1.15
    elif hv_pct > 86.0:
        regime, sl_s, tp_s = "EXTREME", 1.06, 1.25
    elif hv_pct > 68.0:
        regime, sl_s, tp_s = "EXPANSION", 0.98, 1.18
    else:
        regime, sl_s, tp_s = "NORMAL", 0.94, 1.12
    return {"hv_pct": round(hv_pct, 1), "regime": regime, "vwap": round(vwap, 2), "poc": round(poc, 2), "atr": round(atr14, 3), "vwap_z": round(vwap_z, 2), "sl_scale": sl_s, "tp_scale": tp_s}

def evaluate_gold_edge(m1: Any = None, m5: Any = None, intended_side: Optional[str] = None) -> Dict[str, Any]:
    if is_halted():
        return {"halted": True, "side": "HOLD", "score": 0.0, "aligned_score": -1.0, "conf_delta": -100.0, "veto": True, "sl_scale": 1.0, "tp_scale": 1.0, "reason": "GLOBAL_HALT_ACTIVE"}
    b5 = normalize_candles(m5, max_bars=140)
    b1 = normalize_candles(m1, max_bars=120)
    primary = b5 if len(b5) >= 20 else b1
    if len(primary) < 10:
        return {"halted": False, "side": "HOLD", "score": 0.0, "aligned_score": 0.0, "conf_delta": 0.0, "veto": False, "sl_scale": 1.0, "tp_scale": 1.0, "reason": "INSUFFICIENT_BARS"}
    c_m5 = detect_candlestick_patterns(primary)
    c_m1 = detect_candlestick_patterns(b1) if len(b1) >= 4 else {"score": 0.0, "direction": 0, "patterns": []}
    ichi = compute_ichimoku_edge(primary)
    smc = compute_smc_edge(primary, swing_len=4)
    vol = compute_vol_and_vwap(primary)
    vwap_z = vol["vwap_z"]
    vwap_bias = 0.35 if 0.15 <= vwap_z <= 2.15 else (-0.35 if -2.15 <= vwap_z <= -0.15 else (-0.45 if vwap_z > 2.65 else (0.45 if vwap_z < -2.65 else 0.0)))
    candle_comb = (c_m5["score"] * 0.65) + (c_m1["score"] * 0.35)
    comp = max(-1.0, min(1.0, candle_comb * 0.30 + smc["score"] * 0.30 + ichi["score"] * 0.25 + vwap_bias * 0.15))
    edge_side = "BUY" if comp >= 0.18 else ("SELL" if comp <= -0.18 else "HOLD")
    side_sign = 0
    if intended_side:
        su = str(intended_side).upper()
        side_sign = 1 if ("BUY" in su or "LONG" in su) else (-1 if ("SELL" in su or "SHORT" in su) else 0)
    aligned = (comp * side_sign) if side_sign != 0 else abs(comp)
    conf_delta, veto = 0.0, False
    if side_sign != 0:
        extreme_chase = (side_sign == 1 and vwap_z > 2.65 and candle_comb < -0.20) or (side_sign == -1 and vwap_z < -2.65 and candle_comb > 0.20)
        if aligned >= 0.48:
            conf_delta = 6.5
        elif aligned >= 0.25:
            conf_delta = 3.5
        elif aligned <= -0.60 or extreme_chase:
            conf_delta, veto = -11.0, True
        elif aligned <= -0.32:
            conf_delta = -5.5
    pats = (c_m5["patterns"] + [f"M1:{p}" for p in c_m1["patterns"]])[:4]
    reason = f"VibeEdge={comp:+.2f}({edge_side}) | SMC:{smc['event']} | Ichi:{ichi['state']} | HV:{vol['hv_pct']:.0f}%({vol['regime']}) | VWAPz:{vwap_z:+.1f}" + (f" | Pat:{','.join(pats)}" if pats else "")
    return {"halted": False, "side": edge_side, "score": round(comp, 3), "aligned_score": round(aligned, 3), "conf_delta": round(conf_delta, 2), "veto": veto, "sl_scale": vol["sl_scale"], "tp_scale": vol["tp_scale"], "hv_pct": vol["hv_pct"], "regime": vol["regime"], "vwap": vol["vwap"], "poc": vol["poc"], "atr": vol["atr"], "vwap_z": vwap_z, "smc": smc, "ichimoku": ichi, "candles_m5": c_m5, "candles_m1": c_m1, "reason": reason}
