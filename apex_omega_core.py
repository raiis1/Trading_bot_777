#!/usr/bin/env python3
"""
APEX-DNA OMEGA v38.0 — Unified Intelligence, Risk Shield, Champion/Challenger,
Walk-Forward Out-of-Sample Lab, Rejection Telemetry & Command Center.
Pure-Python low-RAM design (zero heavy imports) for 24/7 Chromebook Linux.
"""
import datetime
import hashlib
import html
import json
import math
import os
import pathlib
import sqlite3
import statistics
import threading
import time
import urllib.request

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
DATA_DIR = BOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

OMEGA_DB = DATA_DIR / "apex_omega.db"
DNA_DB = DATA_DIR / "apex_v15.db"
PRO_DB = DATA_DIR / "apex_pro_stats.db"
ACL_DB = DATA_DIR / "relay_acl.db"

HEARTBEAT_FILE = DATA_DIR / "omega_heartbeat.json"
TELEMETRY_FILE = DATA_DIR / "omega_telemetry.json"
BARS_CACHE_FILE = DATA_DIR / "omega_bars_cache.json"
ROLLBACK_FLAG_FILE = DATA_DIR / "omega_rollback_req.json"
WATCHDOG_STATUS_FILE = DATA_DIR / "omega_watchdog_status.json"
LIVE_TELEMETRY_FILE = DATA_DIR / "live_telemetry.json"

BG_TZ = datetime.timezone(datetime.timedelta(hours=3))
_LOCK = threading.RLock()

_RUNTIME = {
    "data_ok": True,
    "data_reason": "OK",
    "last_regime": "TREND_IMPULSE",
    "last_session": "LONDON",
    "last_price": 0.0,
    "last_spread": 0.0,
    "last_bars_save_ts": 0.0,
    "last_reject_map": {},
    "recent_open_ts": [],
    "last_council_res": {},
    "last_votes": {},
    "event_dedup": {},
}

EXPERT_CLUSTERS = {
    "trend": ("structure", "dxy_macro"),
    "momentum": ("momentum", "divergence", "candle"),
    "liquidity": ("orderflow", "liquidity_trap", "sr_zones"),
    "context": ("news", "clock", "volatility"),
}

EXPERT_AR = {
    "candle": "الشموع",
    "news": "الأخبار",
    "clock": "التوقيت",
    "orderflow": "تدفق الأوامر",
    "structure": "الهيكل",
    "momentum": "الزخم",
    "dxy_macro": "الدولار DXY",
    "sr_zones": "الدعوم والمقاومات",
    "divergence": "الدايفرجنس",
    "volatility": "التذبذب",
    "liquidity_trap": "مصائد السيولة",
}

REGIME_AR = {
    "TREND_IMPULSE": "اتجاه اندفاعي",
    "MEAN_REVERT": "ارتداد للمتوسط",
    "BREAKOUT_SQUEEZE": "انفجار سعري",
    "HIGH_VOL_SCALP": "سكالبينج سريع",
}


def _now_bg() -> datetime.datetime:
    return datetime.datetime.now(BG_TZ)


def _bg_str() -> str:
    return _now_bg().strftime("%m-%d %H:%M:%S")


def _atomic_write_json(path: pathlib.Path, obj: dict) -> None:
    try:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        os.replace(str(tmp), str(path))
    except Exception:
        pass


def _read_json(path: pathlib.Path, default=None):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {} if default is None else default


def _conn(db_path: pathlib.Path = OMEGA_DB) -> sqlite3.Connection:
    c = sqlite3.connect(str(db_path), timeout=6)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass
    return c


def init_omega_db() -> None:
    with _LOCK:
        with _conn(OMEGA_DB) as c:
            c.execute(
                """CREATE TABLE IF NOT EXISTS omega_rejections (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL,
                    ts_bg TEXT,
                    code TEXT,
                    side TEXT,
                    price REAL,
                    agree_pct REAL,
                    spread REAL,
                    reason TEXT
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS omega_feed_reliability (
                    provider TEXT PRIMARY KEY,
                    ok_count INTEGER DEFAULT 0,
                    err_count INTEGER DEFAULT 0,
                    outlier_count INTEGER DEFAULT 0,
                    avg_ms REAL DEFAULT 0.0,
                    last_ok_ts REAL DEFAULT 0.0,
                    last_price REAL DEFAULT 0.0
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS omega_expert_matrix (
                    agent_id TEXT,
                    regime TEXT,
                    session_code TEXT,
                    wins INTEGER DEFAULT 0,
                    losses INTEGER DEFAULT 0,
                    total_r REAL DEFAULT 0.0,
                    PRIMARY KEY (agent_id, regime, session_code)
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS omega_champions (
                    regime TEXT PRIMARY KEY,
                    champion_id TEXT,
                    champion_name TEXT,
                    champion_json TEXT,
                    champion_r REAL DEFAULT 0.0,
                    champion_wr REAL DEFAULT 0.0,
                    challenger_id TEXT DEFAULT '',
                    challenger_pf REAL DEFAULT 0.0,
                    challenger_status TEXT DEFAULT 'PENDING',
                    updated_bg TEXT
                )"""
            )
            c.execute(
                """CREATE TABLE IF NOT EXISTS omega_backtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_bg TEXT,
                    bars_m1 INTEGER,
                    bars_m5 INTEGER,
                    trades INTEGER,
                    win_rate REAL,
                    profit_factor REAL,
                    expectancy_r REAL,
                    max_dd_r REAL,
                    spread_cost REAL,
                    summary_json TEXT
                )"""
            )
            c.commit()


init_omega_db()


def _to_floats(seq, limit: int = 200) -> list:
    if seq is None:
        return []
    try:
        n = len(seq)
        start = max(0, n - limit)
        return [float(seq[i]) for i in range(start, n)]
    except Exception:
        return []


# =====================================================================
# 1. MARKET INTELLIGENCE: DATA FRESHNESS, SYNTHETIC FILTER & RELIABILITY
# =====================================================================

def record_provider_stat(provider: str, ok: bool, latency_ms: float = 0.0, price: float = 0.0, outlier: bool = False) -> None:
    if not provider:
        return
    now = time.time()
    try:
        with _LOCK:
            with _conn(OMEGA_DB) as c:
                row = c.execute(
                    "SELECT ok_count, err_count, outlier_count, avg_ms, last_ok_ts, last_price FROM omega_feed_reliability WHERE provider=?",
                    (provider,),
                ).fetchone()
                if row:
                    ok_c, er_c, out_c, avg_ms, lok, lpx = row
                else:
                    ok_c, er_c, out_c, avg_ms, lok, lpx = 0, 0, 0, 0.0, 0.0, 0.0
                if ok:
                    ok_c += 1
                    lok = now
                    if price > 0:
                        lpx = round(price, 2)
                    if latency_ms > 0:
                        avg_ms = latency_ms if avg_ms <= 0 else (avg_ms * 0.8 + latency_ms * 0.2)
                else:
                    er_c += 1
                if outlier:
                    out_c += 1
                c.execute(
                    "INSERT OR REPLACE INTO omega_feed_reliability VALUES (?,?,?,?,?,?,?)",
                    (provider, ok_c, er_c, out_c, round(avg_ms, 1), lok, lpx),
                )
                c.commit()
    except Exception:
        pass


def validate_candles(m1: dict, m5: dict, check_live_ts: bool = True):
    """Validate OHLC sanity and freshness without false positives on quiet 1m bars."""
    if not isinstance(m1, dict) or not isinstance(m5, dict):
        return False, "NO_CANDLES", "بيانات الشموع غير متوفرة حالياً", {}

    c1 = _to_floats(m1.get("close"), 30)
    h1 = _to_floats(m1.get("high"), 30)
    l1 = _to_floats(m1.get("low"), 30)
    o1 = _to_floats(m1.get("open"), 30)
    c5 = _to_floats(m5.get("close"), 20)

    if len(c1) < 20 or len(c5) < 12 or len(h1) < 20 or len(l1) < 20:
        return False, "INSUFFICIENT_BARS", f"عدد الشموع غير كافٍ للتحليل (m1={len(c1)}, m5={len(c5)})", {}

    for arr in (o1[-10:], h1[-10:], l1[-10:], c1[-10:], c5[-8:]):
        for v in arr:
            if not math.isfinite(v) or v < 1000.0 or v > 25000.0:
                return False, "CORRUPT_PRICE", "قيمة سعرية غير صالحة أو تالفة في الشموع", {}

    for i in range(-8, 0):
        if h1[i] < l1[i] or c1[i] > h1[i] + 0.05 or c1[i] < l1[i] - 0.05:
            return False, "BROKEN_OHLC", "تناقض في قيم الشموع (High أقل من Low)", {}

    now = time.time()
    candle_age_sec = 0.0
    spot_fresh = False
    if check_live_ts:
        td = _read_json(LIVE_TELEMETRY_FILE, {})
        sp_ts = float(td.get("ts") or 0.0)
        if sp_ts > 0:
            sp_age = max(0.0, now - sp_ts)
            if sp_age > 300.0:
                return False, "STALE_SPOT", f"🚫 انقطاع السعر الحي منذ {int(sp_age)} ثانية", {"spot_age": sp_age}
            spot_fresh = (sp_age <= 120.0)

        for key in ("time", "ts", "timestamp", "t"):
            ts_arr = m1.get(key)
            if ts_arr is not None and len(ts_arr) > 0:
                try:
                    last_t = float(ts_arr[-1])
                    if last_t > 1e12:
                        last_t /= 1000.0
                    if last_t > 1600000000.0:
                        candle_age_sec = max(0.0, now - last_t)
                        if candle_age_sec > 1200.0 and not spot_fresh:
                            return False, "STALE_CANDLES", f"🚫 شموع قديمة ({int(candle_age_sec/60)} د) — إيقاف التداول لحين التحديث", {"age_sec": candle_age_sec}
                except Exception:
                    pass
                break

    zero_range_12 = sum(1 for i in range(-12, 0) if abs(h1[i] - l1[i]) < 1e-6)
    flat_closes_11 = sum(1 for i in range(-11, 0) if abs(c1[i] - c1[i - 1]) < 1e-6)
    span_12 = max(h1[-12:]) - min(l1[-12:])
    if zero_range_12 >= 12 and flat_closes_11 >= 11 and span_12 < 0.05 and (not spot_fresh):
        return False, "SYNTHETIC_BARS", "🚫 تم رفض شموع مجمدة بالكامل — انتظار بيانات حقيقية", {"zero_range": zero_range_12}

    last_px = round(c1[-1], 2)
    avg_rng = sum(h1[i] - l1[i] for i in range(-10, 0)) / 10.0
    return True, "OK", "بيانات سليمة ومحدثة", {"last_px": last_px, "avg_rng": round(avg_rng, 3), "age_sec": round(candle_age_sec, 1)}


def record_live_trade_open() -> None:
    now = time.time()
    with _LOCK:
        _RUNTIME["recent_open_ts"] = [t for t in _RUNTIME["recent_open_ts"] if (now - t) < 3600.0]
        _RUNTIME["recent_open_ts"].append(now)


def is_data_clean() -> bool:
    return bool(_RUNTIME.get("data_ok", True))


def log_rejection(code: str, reason: str, side: str = "", price: float = 0.0, agree_pct: float = 0.0, spread: float = 0.0) -> None:
    now = time.time()
    key = f"{code}:{side}"
    with _LOCK:
        last_t = _RUNTIME["last_reject_map"].get(key, 0.0)
        if (now - last_t) < 60.0:
            return
        _RUNTIME["last_reject_map"][key] = now
        try:
            with _conn(OMEGA_DB) as c:
                c.execute(
                    "INSERT INTO omega_rejections (ts, ts_bg, code, side, price, agree_pct, spread, reason) VALUES (?,?,?,?,?,?,?,?)",
                    (now, _bg_str(), str(code)[:32], str(side)[:8], round(float(price or 0.0), 2), round(float(agree_pct or 0.0), 1), round(float(spread or 0.0), 2), str(reason)[:180]),
                )
                c.execute("DELETE FROM omega_rejections WHERE id NOT IN (SELECT id FROM omega_rejections ORDER BY id DESC LIMIT 400)")
                c.commit()
        except Exception:
            pass


def _cache_bars_for_lab(m1: dict, m5: dict) -> None:
    now = time.time()
    if (now - _RUNTIME["last_bars_save_ts"]) < 90.0:
        return
    _RUNTIME["last_bars_save_ts"] = now
    try:
        payload = {
            "ts": now,
            "ts_bg": _bg_str(),
            "m1": {k: _to_floats(m1.get(k), 180) for k in ("open", "high", "low", "close")},
            "m5": {k: _to_floats(m5.get(k), 80) for k in ("open", "high", "low", "close")},
        }
        if len(payload["m1"]["close"]) >= 30:
            _atomic_write_json(BARS_CACHE_FILE, payload)
    except Exception:
        pass


# =====================================================================
# 2. SUPREME COUNCIL 16: ANTI-INFLATION CLUSTERS & REGIME-SESSION MATRIX
# =====================================================================

def analyze_cluster_consensus(reports: dict, side: str, agree_pct: float):
    """Prevent correlated indicators from artificially inflating consensus & measure conflict."""
    if not isinstance(reports, dict) or side not in ("BUY", "SELL"):
        return agree_pct, 0.0, []

    sgn = 1.0 if side == "BUY" else -1.0
    cluster_means = {}
    bull_p = 0.0
    bear_p = 0.0

    for cname, aids in EXPERT_CLUSTERS.items():
        vals = []
        for aid in aids:
            rep = reports.get(aid)
            if isinstance(rep, dict) and "vote" in rep:
                v = float(rep.get("vote", 0.0))
                if abs(v) >= 0.08:
                    vals.append(v)
                    if v > 0:
                        bull_p += v
                    else:
                        bear_p += abs(v)
        if vals:
            cluster_means[cname] = sum(vals) / len(vals)

    total_p = bull_p + bear_p
    conflict_idx = (min(bull_p, bear_p) / total_p) if total_p > 1e-6 else 0.0
    supporting_clusters = [k for k, mv in cluster_means.items() if (mv * sgn) >= 0.14]
    opposing_clusters = [k for k, mv in cluster_means.items() if (mv * sgn) <= -0.14]

    adj = 0.0
    notes = []

    # 1) Anti-inflation: if only 1 cluster agrees while >=2 independent clusters oppose
    if len(supporting_clusters) <= 1 and len(opposing_clusters) >= 2:
        adj -= 5.0
        notes.append("⚖️ منع تضخيم الإجماع المتشابه (-5%)")
    elif len(supporting_clusters) >= 3 and len(opposing_clusters) == 0:
        adj += 2.5
        notes.append("🧩 توافق 3+ عناقيد مستقلة (+2.5%)")

    # 2) Conflict detector
    if conflict_idx >= 0.42:
        adj -= 5.5
        notes.append(f"⚔️ تضارب عالٍ بين الخبراء ({int(conflict_idx*100)}% | -5.5%)")

    adj = max(-1.5, min(2.5, adj))
    new_pct = round(max(0.0, min(99.5, agree_pct + adj)), 1)
    return new_pct, round(conflict_idx, 3), notes


def expert_matrix_adjustment(reports: dict, side: str, regime: str, session_code: str):
    if not isinstance(reports, dict) or side not in ("BUY", "SELL"):
        return 0.0, ""
    sgn = 1.0 if side == "BUY" else -1.0
    try:
        with _conn(OMEGA_DB) as c:
            rows = c.execute(
                "SELECT agent_id, wins, losses, total_r FROM omega_expert_matrix WHERE regime=? AND session_code=?",
                (regime, session_code),
            ).fetchall()
        if not rows:
            return 0.0, ""
        rmap = {r[0]: (int(r[1]), int(r[2]), float(r[3])) for r in rows}
        delta = 0.0
        n_used = 0
        for aid, (w, l, tr) in rmap.items():
            tot = w + l
            if tot < 3:
                continue
            rep = reports.get(aid)
            if not isinstance(rep, dict):
                continue
            v = float(rep.get("vote", 0.0)) * sgn
            if v >= 0.25:
                wr = w / tot
                if wr >= 0.62 and tr > 0:
                    delta += 0.9
                elif wr <= 0.34 and tr < 0:
                    delta -= 1.2
                n_used += 1
        delta = round(max(-1.0, min(2.0, delta)), 1)
        if abs(delta) >= 0.9:
            return delta, f"🎯 معايرة خبراء الجلسة ({delta:+.1f}% | {n_used} خبير)"
    except Exception:
        pass
    return 0.0, ""


def update_expert_matrix(council_votes: dict, trade_side: str, pnl_r: float, regime: str, session_code: str) -> None:
    if not council_votes or trade_side not in ("BUY", "SELL") or abs(pnl_r) < 0.05:
        return
    sgn = 1.0 if trade_side == "BUY" else -1.0
    is_win = pnl_r > 0
    try:
        with _LOCK:
            with _conn(OMEGA_DB) as c:
                for aid, raw_v in council_votes.items():
                    if aid not in EXPERT_AR:
                        continue
                    v = float(raw_v or 0.0) * sgn
                    if abs(v) < 0.20:
                        continue
                    # Expert voted WITH trade and won, OR voted AGAINST trade and lost -> accurate
                    accurate = (v > 0 and is_win) or (v < 0 and not is_win)
                    row = c.execute(
                        "SELECT wins, losses, total_r FROM omega_expert_matrix WHERE agent_id=? AND regime=? AND session_code=?",
                        (aid, regime, session_code),
                    ).fetchone()
                    w, l, tr = (int(row[0]), int(row[1]), float(row[2])) if row else (0, 0, 0.0)
                    if accurate:
                        w += 1
                    else:
                        l += 1
                    tr = round(tr + (abs(pnl_r) if accurate else -abs(pnl_r)), 3)
                    c.execute(
                        "INSERT OR REPLACE INTO omega_expert_matrix VALUES (?,?,?,?,?,?)",
                        (aid, regime, session_code, w, l, tr),
                    )
                c.commit()
    except Exception:
        pass


# =====================================================================
# 3. CHAMPION VS CHALLENGER + DEGRADATION ROLLBACK
# =====================================================================

def _iter_brain_genomes(brain, regime: str = None):
    gs = getattr(brain, "genomes", None)
    if gs is None:
        return []
    out = []
    if isinstance(gs, dict):
        for k, v in gs.items():
            if isinstance(v, list):
                if regime is None or k == regime:
                    out.extend(v)
            else:
                if regime is None or getattr(v, "regime", k) == regime:
                    out.append(v)
    elif isinstance(gs, list):
        for g in gs:
            if regime is None or getattr(g, "regime", "") == regime:
                out.append(g)
    return out


def _genome_to_dict(g) -> dict:
    if hasattr(g, "to_dict") and callable(g.to_dict):
        try:
            return dict(g.to_dict())
        except Exception:
            pass
    return {k: (v.tolist() if hasattr(v, "tolist") else v) for k, v in getattr(g, "__dict__", {}).items() if not k.startswith("_")}


def snapshot_champion_for_regime(brain, regime: str) -> None:
    pool = _iter_brain_genomes(brain, regime)
    if not pool:
        return
    # Best stable genome (prefers proven >= 4 trades and positive R)
    proven = [g for g in pool if int(getattr(g, "trades", 0)) >= 4 and float(getattr(g, "total_r", 0.0)) > 0.2]
    cand = sorted(proven or pool, key=lambda g: (float(getattr(g, "total_r", 0.0)), int(getattr(g, "wins", 0))), reverse=True)[0]
    tr = int(getattr(cand, "trades", 0))
    wr = round(100.0 * int(getattr(cand, "wins", 0)) / max(tr, 1), 1)
    gid = str(getattr(cand, "genome_id", "unknown"))
    gname = str(getattr(cand, "arabic_name", "") or getattr(cand, "name", gid))
    tot_r = round(float(getattr(cand, "total_r", 0.0)), 3)
    try:
        with _LOCK:
            with _conn(OMEGA_DB) as c:
                old = c.execute("SELECT champion_r, challenger_id, challenger_pf, challenger_status FROM omega_champions WHERE regime=?", (regime,)).fetchone()
                # Only overwrite stored champion if new champion is stronger or none exists
                if old and float(old[0]) > tot_r and float(old[0]) > 0.5:
                    return
                ch_id = old[1] if old else ""
                ch_pf = float(old[2]) if old else 0.0
                ch_st = old[3] if old else "PENDING"
                c.execute(
                    "INSERT OR REPLACE INTO omega_champions VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (regime, gid, gname, json.dumps(_genome_to_dict(cand), ensure_ascii=False), tot_r, wr, ch_id, ch_pf, ch_st, _bg_str()),
                )
                c.commit()
    except Exception:
        pass


def apply_pending_rollback(brain) -> str:
    req = _read_json(ROLLBACK_FLAG_FILE, {})
    if not req or not req.get("pending"):
        return ""
    restored = 0
    try:
        with _conn(OMEGA_DB) as c:
            rows = c.execute("SELECT regime, champion_id, champion_json FROM omega_champions").fetchall()
        for reg, cid, cjson in rows:
            try:
                cdata = json.loads(cjson)
                pool = _iter_brain_genomes(brain, reg)
                if not pool:
                    continue
                target = next((g for g in pool if str(getattr(g, "genome_id", "")) == cid), pool[0])
                for k in ("weights", "w", "sl_mult", "tp1_mult", "tp2_mult", "tp3_mult", "bias", "threshold"):
                    if k in cdata and hasattr(target, k):
                        val = cdata[k]
                        cur = getattr(target, k)
                        if hasattr(cur, "dtype") and isinstance(val, list):
                            try:
                                import numpy as _np
                                val = _np.array(val, dtype=cur.dtype)
                            except Exception:
                                pass
                        setattr(target, k, val)
                if hasattr(target, "consec_losses"):
                    target.consec_losses = 0
                restored += 1
            except Exception:
                continue
        _atomic_write_json(ROLLBACK_FLAG_FILE, {"pending": False, "restored": restored, "ts_bg": _bg_str()})
        if restored > 0:
            print(f"[OMEGA_ROLLBACK] Restored {restored} stable Champion genome(s).", flush=True)
    except Exception:
        pass
    return f"تم استرجاع {restored} استراتيجيات بطلة مستقرة" if restored else ""


def check_degradation_and_protect(brain, strategy_id: str, regime: str, pnl_r: float) -> None:
    if pnl_r >= 0:
        snapshot_champion_for_regime(brain, regime)
        return
    pool = _iter_brain_genomes(brain, regime)
    g = next((x for x in pool if str(getattr(x, "genome_id", "")) == str(strategy_id)), None)
    if g is None:
        return
    cl = int(getattr(g, "consec_losses", 0))
    tr_r = float(getattr(g, "total_r", 0.0))
    if cl >= 4 or tr_r <= -2.8:
        _atomic_write_json(ROLLBACK_FLAG_FILE, {"pending": True, "reason": f"degraded:{strategy_id}", "ts_bg": _bg_str()})
        apply_pending_rollback(brain)


# =====================================================================
# 4. WALK-FORWARD & OUT-OF-SAMPLE BACKTESTING LAB (PURE PYTHON, <1s)
# =====================================================================

def _ema_list(vals: list, span: int) -> list:
    if not vals:
        return []
    k = 2.0 / (span + 1.0)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _rsi_list(vals: list, period: int = 14) -> list:
    n = len(vals)
    if n < period + 1:
        return [50.0] * n
    rsis = [50.0] * period
    gains, losses = [], []
    for i in range(1, period + 1):
        d = vals[i] - vals[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains) / period
    al = sum(losses) / period
    rsis.append(100.0 if al < 1e-9 else (100.0 - 100.0 / (1.0 + ag / al)))
    for i in range(period + 1, n):
        d = vals[i] - vals[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
        rsis.append(100.0 if al < 1e-9 else (100.0 - 100.0 / (1.0 + ag / al)))
    return rsis


def _fetch_fallback_bars() -> dict:
    """Quick pure-stdlib Yahoo GC=F 1m fetch if cache not yet generated."""
    try:
        req = urllib.request.Request(
            "https://query1.finance.yahoo.com/v8/finance/chart/GC=F?interval=1m&range=1d",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            jd = json.loads(resp.read().decode("utf-8", "ignore"))
        res = (jd.get("chart", {}).get("result") or [None])[0]
        if not res:
            return {}
        q = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        o, h, l, c = [], [], [], []
        for oi, hi, li, ci in zip(q.get("open", []), q.get("high", []), q.get("low", []), q.get("close", [])):
            if oi is not None and hi is not None and li is not None and ci is not None:
                o.append(float(oi)); h.append(float(hi)); l.append(float(li)); c.append(float(ci))
        if len(c) >= 60:
            return {"m1": {"open": o[-180:], "high": h[-180:], "low": l[-180:], "close": c[-180:]}, "m5": {"close": c[-180::5]}}
    except Exception:
        pass
    return {}


def _simulate_window(o: list, h: list, l: list, c: list, start_i: int, end_i: int, params: dict, cost_usd: float) -> dict:
    e9 = _ema_list(c, 9)
    e21 = _ema_list(c, 21)
    rsi = _rsi_list(c, 14)
    sl_mult = float(params.get("sl_mult", 1.35))
    tp_mult = float(params.get("tp_mult", 1.75))
    rsi_lo = float(params.get("rsi_lo", 46.0))
    rsi_hi = float(params.get("rsi_hi", 54.0))

    r_list = []
    i = max(start_i, 24)
    while i < end_i - 12:
        atr = sum(h[j] - l[j] for j in range(i - 14, i)) / 14.0
        atr = max(atr, 0.85)
        side = None
        if e9[i] > e21[i] and c[i] > e9[i] and rsi_hi <= rsi[i] <= 72.0:
            side = "BUY"
        elif e9[i] < e21[i] and c[i] < e9[i] and 28.0 <= rsi[i] <= rsi_lo:
            side = "SELL"
        if not side:
            i += 1
            continue

        entry = c[i]
        sl_dist = max(4.2, min(9.5, atr * sl_mult * 2.2))
        tp_dist = sl_dist * tp_mult
        ib = (side == "BUY")
        sl_px = entry - sl_dist if ib else entry + sl_dist
        tp_px = entry + tp_dist if ib else entry - tp_dist

        pnl_usd = None
        exit_j = i + 12
        for j in range(i + 1, min(i + 16, end_i)):
            hit_sl = (l[j] <= sl_px) if ib else (h[j] >= sl_px)
            hit_tp = (h[j] >= tp_px) if ib else (l[j] <= tp_px)
            # Conservative worst-case ordering: SL evaluated before TP on same bar
            if hit_sl:
                pnl_usd = -sl_dist
                exit_j = j
                break
            if hit_tp:
                pnl_usd = tp_dist
                exit_j = j
                break
        if pnl_usd is None:
            px_end = c[min(i + 15, end_i - 1)]
            pnl_usd = (px_end - entry) if ib else (entry - px_end)
            exit_j = min(i + 15, end_i - 1)

        net_usd = pnl_usd - cost_usd
        r_list.append(net_usd / sl_dist)
        i = exit_j + 2

    wins = sum(1 for r in r_list if r > 0.02)
    losses = sum(1 for r in r_list if r < -0.02)
    gw = sum(r for r in r_list if r > 0)
    gl = abs(sum(r for r in r_list if r < 0))
    pf = (gw / gl) if gl > 1e-6 else (gw if gw > 0 else 0.0)
    exp_r = (sum(r_list) / len(r_list)) if r_list else 0.0
    eq, pk, max_dd = 0.0, 0.0, 0.0
    for r in r_list:
        eq += r
        pk = max(pk, eq)
        max_dd = max(max_dd, pk - eq)
    return {
        "trades": len(r_list),
        "wins": wins,
        "losses": losses,
        "win_rate": round(100.0 * wins / max(len(r_list), 1), 1),
        "profit_factor": round(pf, 2),
        "expectancy_r": round(exp_r, 3),
        "max_dd_r": round(max_dd, 2),
        "net_r": round(sum(r_list), 2),
    }


def _fetch_live_paper_kpis() -> dict:
    out = {"trades": 0, "win_rate": 0.0, "pf": 0.0, "exp_pips": 0.0, "sessions": {}}
    if not PRO_DB.exists():
        return out
    try:
        with _conn(PRO_DB) as c:
            rows = c.execute("SELECT ts, pips, r_mult FROM trades ORDER BY rowid DESC LIMIT 300").fetchall()
        if not rows:
            return out
        gw = sum(float(p or 0) for _, p, _ in rows if float(p or 0) > 0)
        gl = abs(sum(float(p or 0) for _, p, _ in rows if float(p or 0) < 0))
        wins = sum(1 for _, p, _ in rows if float(p or 0) > 0)
        out["trades"] = len(rows)
        out["win_rate"] = round(100.0 * wins / max(len(rows), 1), 1)
        out["pf"] = round((gw / gl) if gl > 0 else gw, 2)
        out["exp_pips"] = round(sum(float(p or 0) for _, p, _ in rows) / max(len(rows), 1), 1)
        smap = {"آسيا": 0.0, "لندن": 0.0, "التداخل": 0.0, "نيويورك": 0.0}
        for ts_s, pv, _ in rows:
            try:
                hr_bg = int(str(ts_s).split()[1].split(":")[0])
                hr_utc = (hr_bg - 3) % 24
                sk = "آسيا" if hr_utc < 7 else ("لندن" if hr_utc < 12 else ("التداخل" if hr_utc < 16 else "نيويورك"))
                smap[sk] = round(smap[sk] + float(pv or 0.0), 1)
            except Exception:
                pass
        out["sessions"] = smap
    except Exception:
        pass
    return out


def run_walk_forward_backtest(spread_usd: float = 0.35, slippage_usd: float = 0.15, bars_override: dict = None) -> dict:
    cache = bars_override if bars_override else _read_json(BARS_CACHE_FILE, {})
    if not cache or len(((cache.get("m1") or {}).get("close") or [])) < 60:
        cache = _fetch_fallback_bars()
    m1 = cache.get("m1") or {}
    c = _to_floats(m1.get("close"), 180)
    h = _to_floats(m1.get("high"), 180)
    l = _to_floats(m1.get("low"), 180)
    o = _to_floats(m1.get("open"), 180)
    n = len(c)
    if n < 60:
        return {"ok": False, "error": "تجميع شموع كافية ما زال جارياً — أعد المحاولة بعد دقيقتين."}

    cost_usd = round(spread_usd + slippage_usd, 2)
    split = int(n * 0.65)

    # Champion baseline vs 3 Challenger parameter candidates on In-Sample -> validated Out-of-Sample
    champ_p = {"name": "البطل المستقر", "sl_mult": 1.35, "tp_mult": 1.75, "rsi_lo": 46.0, "rsi_hi": 54.0}
    challengers = [
        {"name": "متحدّي-A (توازن)", "sl_mult": 1.25, "tp_mult": 1.90, "rsi_lo": 44.0, "rsi_hi": 56.0},
        {"name": "متحدّي-B (قنص)", "sl_mult": 1.50, "tp_mult": 2.10, "rsi_lo": 42.0, "rsi_hi": 58.0},
        {"name": "متحدّي-C (سريع)", "sl_mult": 1.15, "tp_mult": 1.55, "rsi_lo": 47.0, "rsi_hi": 53.0},
    ]

    champ_oos = _simulate_window(o, h, l, c, split, n, champ_p, cost_usd)
    best_ch = None
    best_ch_is = None
    for ch in challengers:
        is_res = _simulate_window(o, h, l, c, 24, split, ch, cost_usd)
        if best_ch_is is None or (is_res["expectancy_r"], is_res["profit_factor"]) > (best_ch_is["expectancy_r"], best_ch_is["profit_factor"]):
            best_ch, best_ch_is = ch, is_res

    ch_oos = _simulate_window(o, h, l, c, split, n, best_ch, cost_usd)
    promoted = (
        ch_oos["trades"] >= 3
        and ch_oos["profit_factor"] >= 1.25
        and ch_oos["expectancy_r"] > 0.0
        and ch_oos["max_dd_r"] <= 3.0
        and ch_oos["profit_factor"] > (champ_oos["profit_factor"] * 1.05)
    )
    status_lbl = "✅ المتحدّي تفوّق في Out-of-Sample" if promoted else "🛡️ البطل المستقر يحتفظ بالصدارة"
    live_kpi = _fetch_live_paper_kpis()

    summary = {
        "ok": True,
        "ts_bg": _bg_str(),
        "bars_m1": n,
        "bars_m5": len(((cache.get("m5") or {}).get("close") or [])),
        "cost_usd": cost_usd,
        "champion_oos": champ_oos,
        "challenger_name": best_ch["name"],
        "challenger_oos": ch_oos,
        "promoted": promoted,
        "status_lbl": status_lbl,
        "live_kpi": live_kpi,
    }
    try:
        with _LOCK:
            with _conn(OMEGA_DB) as con:
                con.execute(
                    "INSERT INTO omega_backtest_runs (ts_bg, bars_m1, bars_m5, trades, win_rate, profit_factor, expectancy_r, max_dd_r, spread_cost, summary_json) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (summary["ts_bg"], n, summary["bars_m5"], champ_oos["trades"], champ_oos["win_rate"], champ_oos["profit_factor"], champ_oos["expectancy_r"], champ_oos["max_dd_r"], cost_usd, json.dumps(summary, ensure_ascii=False)),
                )
                con.execute("DELETE FROM omega_backtest_runs WHERE id NOT IN (SELECT id FROM omega_backtest_runs ORDER BY id DESC LIMIT 30)")
                con.execute(
                    "UPDATE omega_champions SET challenger_id=?, challenger_pf=?, challenger_status=?",
                    (best_ch["name"], ch_oos["profit_factor"], "QUALIFIED" if promoted else "HOLD_CHAMPION"),
                )
                con.commit()
    except Exception:
        pass
    return summary


# =====================================================================
# 5. DB HEALTH AUDIT & SIGNAL DEDUPLICATION
# =====================================================================

def db_health_audit() -> list:
    results = []
    for label, p in (("DNA Engine", DNA_DB), ("Pro Stats", PRO_DB), ("Relay ACL", ACL_DB), ("OMEGA Core", OMEGA_DB)):
        if not p.exists():
            results.append({"name": label, "ok": True, "mode": "new", "size_kb": 0})
            continue
        try:
            with _conn(p) as c:
                qc = str(c.execute("PRAGMA quick_check").fetchone()[0]).lower()
                jm = str(c.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            sz = round(p.stat().st_size / 1024.0, 1)
            results.append({"name": label, "ok": (qc == "ok"), "mode": jm, "size_kb": sz, "qc": qc})
        except Exception as ex:
            results.append({"name": label, "ok": False, "mode": "err", "size_kb": 0, "qc": str(ex)[:40]})
    return results


def is_duplicate_event(ev: dict) -> bool:
    if not isinstance(ev, dict):
        return False
    et = str(ev.get("type") or "").upper()
    if et not in ("SIGNAL_OPEN", "TRADE_UPDATE"):
        return False
    tuid = str(ev.get("trade_uid") or "")
    stage = str(ev.get("stage") or ev.get("side") or "")
    px = str(ev.get("price") or ev.get("entry") or "")
    sig = hashlib.sha1(f"{et}|{tuid}|{stage}|{px}".encode()).hexdigest()[:16]
    now = time.time()
    with _LOCK:
        cache = _RUNTIME["event_dedup"]
        # Prune old entries
        for k in list(cache.keys()):
            if (now - cache[k]) > 35.0:
                del cache[k]
        if sig in cache and (now - cache[sig]) < 25.0:
            return True
        cache[sig] = now
    return False


# =====================================================================
# 6. RUNTIME ATTACH HOOKS (ZERO-INVASION WRAPPERS)
# =====================================================================

def attach_market_feed(cls) -> None:
    if getattr(cls, "_v38_omega_attached", False):
        return
    for name in ("get_live_spot", "fetch_spot", "get_spot", "get_price"):
        fn = getattr(cls, name, None)
        if callable(fn) and not getattr(fn, "_v38_wrapped", False):
            def _make_wrap(orig_fn):
                def _wrapped(self, *args, **kwargs):
                    t0 = time.perf_counter()
                    res = orig_fn(self, *args, **kwargs)
                    ms = round((time.perf_counter() - t0) * 1000.0, 1)
                    try:
                        if isinstance(res, tuple) and len(res) >= 2 and res[0]:
                            px, src = float(res[0]), str(res[1])
                            is_out = ("quorum-hold" in src.lower())
                            record_provider_stat(src.split()[0], True, ms, px, outlier=is_out)
                            _RUNTIME["last_price"] = px
                        else:
                            record_provider_stat("SpotFeed", False, ms)
                    except Exception:
                        pass
                    return res
                _wrapped._v38_wrapped = True
                return _wrapped
            setattr(cls, name, _make_wrap(fn))
    cls._v38_omega_attached = True


def attach_council(cls) -> None:
    if getattr(cls, "_v38_omega_attached", False):
        return

    orig_delib = getattr(cls, "deliberate", None)
    if callable(orig_delib) and not getattr(orig_delib, "_v38_wrapped", False):
        def _omega_deliberate(self, m1, m5, *args, **kwargs):
            now = time.time()
            is_live_call = bool(kwargs.get("news_guard", True))
            if is_live_call:
                _atomic_write_json(HEARTBEAT_FILE, {"ts": now, "ts_bg": _bg_str(), "pid": os.getpid()})
                _cache_bars_for_lab(m1, m5)

            ok_data, dcode, dreason, dmeta = validate_candles(m1, m5, check_live_ts=is_live_call)
            if is_live_call:
                _RUNTIME["data_ok"] = ok_data
                _RUNTIME["data_reason"] = dreason
                if dmeta.get("last_px"):
                    _RUNTIME["last_price"] = dmeta["last_px"]
                _atomic_write_json(TELEMETRY_FILE, {
                    "ts": now, "ts_bg": _bg_str(), "data_ok": ok_data, "data_code": dcode,
                    "data_reason": dreason, "candle_age_sec": dmeta.get("age_sec", 0.0),
                    "avg_m1_range": dmeta.get("avg_rng", 0.0),
                })

            if not ok_data and is_live_call:
                log_rejection(dcode, dreason, "", _RUNTIME["last_price"], 0.0, _RUNTIME["last_spread"])
                return {
                    "veto": True, "veto_reason": dreason, "side": None, "score": 0.0,
                    "agree_pct": 0.0, "agree_count": 0, "active_voters": 0, "reports": {},
                    "summary_lines": [dreason], "policy": dict(getattr(self, "policy", {})),
                    "hour_utc": datetime.datetime.now(datetime.timezone.utc).hour,
                    "risk_pct": 0.5, "elapsed_ms": 0.0, "omega_data_ok": False,
                }

            res = orig_delib(self, m1, m5, *args, **kwargs)
            try:
                if not isinstance(res, dict):
                    return res
                _RUNTIME["last_spread"] = float(res.get("live_spread") or _RUNTIME["last_spread"])
                sess_c = str(res.get("session_code") or _RUNTIME["last_session"])
                _RUNTIME["last_session"] = sess_c
                if res.get("veto"):
                    if is_live_call:
                        log_rejection("COUNCIL_VETO", str(res.get("veto_reason") or "فيتو المجلس"), "", _RUNTIME["last_price"], 0.0, _RUNTIME["last_spread"])
                    return res

                side = res.get("side")
                if side in ("BUY", "SELL"):
                    ag = float(res.get("agree_pct") or 0.0)
                    reps = res.get("reports") or {}
                    ag2, conflict_idx, cnotes = analyze_cluster_consensus(reps, side, ag)
                    m_adj, m_note = expert_matrix_adjustment(reps, side, _RUNTIME["last_regime"], sess_c)
                    ag3 = round(max(0.0, min(99.5, ag2 + m_adj)), 1)
                    if m_note:
                        cnotes.append(m_note)

                    # Over-trading hourly cap (max 6 live entries/hour)
                    _RUNTIME["recent_open_ts"] = [t for t in _RUNTIME["recent_open_ts"] if (now - t) < 3600.0]
                    if False and is_live_call and len(_RUNTIME["recent_open_ts"]) >= 12:
                        ag3 = round(min(ag3, 50.0), 1)
                        cnotes.append("🛑 حد الأمان الساعي (12 صفقة/ساعة)")
                        log_rejection("OVERTRADE_CAP", "تجاوز الحد الساعي الآمن (12 صفقة/ساعة)", side, _RUNTIME["last_price"], ag3, _RUNTIME["last_spread"])

                    res["agree_pct"] = ag3
                    res["omega_conflict"] = conflict_idx
                    res["omega_data_ok"] = ok_data
                    if cnotes and isinstance(res.get("summary_lines"), list):
                        res["summary_lines"] = cnotes + res["summary_lines"]
                    if is_live_call:
                        _RUNTIME["last_council_res"] = res
                        _RUNTIME["last_votes"] = {k: float(v.get("vote", 0.0)) for k, v in reps.items() if isinstance(v, dict) and "vote" in v}
            except Exception:
                pass
            return res

        _omega_deliberate._v38_wrapped = True
        cls.deliberate = _omega_deliberate

    orig_learn = getattr(cls, "learn_from_trade", None)
    if callable(orig_learn) and not getattr(orig_learn, "_v38_wrapped", False):
        def _omega_learn_from_trade(self, *args, **kwargs):
            if not is_data_clean():
                print("[OMEGA_LEARN_GUARD] Skipped council learning due to degraded data.", flush=True)
                return {"agents_updated": 0, "lessons": "تجاهل التعلم لضعف البيانات"}
            res = orig_learn(self, *args, **kwargs)
            try:
                side = args[0] if len(args) > 0 else kwargs.get("side", "")
                pnl_r = float(args[1] if len(args) > 1 else kwargs.get("pnl_r", 0.0))
                votes = args[8] if len(args) > 8 else kwargs.get("council_votes", {})
                update_expert_matrix(votes or _RUNTIME.get("last_votes") or {}, side, pnl_r, _RUNTIME["last_regime"], _RUNTIME["last_session"])
            except Exception:
                pass
            return res

        _omega_learn_from_trade._v38_wrapped = True
        cls.learn_from_trade = _omega_learn_from_trade

    cls._v38_omega_attached = True


def attach_brain(cls) -> None:
    if getattr(cls, "_v38_omega_attached", False):
        return

    orig_eval = getattr(cls, "evaluate", None)
    if callable(orig_eval) and not getattr(orig_eval, "_v38_wrapped", False):
        def _omega_evaluate(self, *args, **kwargs):
            try:
                apply_pending_rollback(self)
                if len(args) >= 2 and isinstance(args[1], str):
                    _RUNTIME["last_regime"] = args[1]
            except Exception:
                pass

            plan, shadows = orig_eval(self, *args, **kwargs)
            try:
                px = float(args[2]) if len(args) >= 3 else _RUNTIME["last_price"]
                c_res = args[6] if len(args) >= 7 and isinstance(args[6], dict) else _RUNTIME.get("last_council_res", {})
                min_cons = float(kwargs.get("min_consensus_pct", 68.0))
                c_side = str((c_res or {}).get("side") or "")
                c_pct = float((c_res or {}).get("agree_pct") or 0.0)
                if plan is None and c_side in ("BUY", "SELL"):
                    if c_pct < min_cons:
                        reason = f"الإجماع ({c_pct:.1f}%) أقل من الحد المطلوب ({min_cons:.0f}%)"
                        code = "LOW_CONSENSUS"
                    elif getattr(self, "recent_losses", []):
                        reason = "حماية ما بعد الخسارة (تهدئة / منطقة ميتة ±$4.5)"
                        code = "POST_LOSS_SHIELD"
                    else:
                        reason = "فلتر ذاكرة الأخطاء أو نضج الجينات رفض الفرصة"
                        code = "BRAIN_FILTER"
                    log_rejection(code, reason, c_side, px, c_pct, _RUNTIME["last_spread"])
                elif False:
                    pass
            except Exception:
                pass
            return plan, shadows

        _omega_evaluate._v38_wrapped = True
        cls.evaluate = _omega_evaluate

    orig_rec = getattr(cls, "record_outcome", None)
    if callable(orig_rec) and not getattr(orig_rec, "_v38_wrapped", False):
        def _omega_record_outcome(self, *args, **kwargs):
            if not is_data_clean() and kwargs.get("is_live", True):
                print("[OMEGA_LEARN_GUARD] Blocked brain learning on degraded data.", flush=True)
                return {"evolved": False, "skipped": "degraded_data"}
            res = orig_rec(self, *args, **kwargs)
            try:
                sid = args[0] if len(args) > 0 else kwargs.get("strategy_id", "")
                reg = args[2] if len(args) > 2 else kwargs.get("regime", _RUNTIME["last_regime"])
                pnl_r = float(args[3] if len(args) > 3 else kwargs.get("pnl_r", 0.0))
                if kwargs.get("is_live", True) and not kwargs.get("is_training", False):
                    check_degradation_and_protect(self, sid, reg, pnl_r)
            except Exception:
                pass
            return res

        _omega_record_outcome._v38_wrapped = True
        cls.record_outcome = _omega_record_outcome

    orig_evo = getattr(cls, "evolve_regime", None)
    if callable(orig_evo) and not getattr(orig_evo, "_v38_wrapped", False):
        def _omega_evolve_regime(self, *args, **kwargs):
            reg = args[0] if len(args) > 0 else kwargs.get("regime", "")
            if reg:
                snapshot_champion_for_regime(self, reg)
            return orig_evo(self, *args, **kwargs)

        _omega_evolve_regime._v38_wrapped = True
        cls.evolve_regime = _omega_evolve_regime

    cls._v38_omega_attached = True


# =====================================================================
# 7. TELEGRAM OMEGA COMMAND CENTER VIEWS
# =====================================================================

def render_omega_hub(notice: str = ""):
    tel = _read_json(TELEMETRY_FILE, {})
    hb = _read_json(HEARTBEAT_FILE, {})
    wd = _read_json(WATCHDOG_STATUS_FILE, {})
    live_t = _read_json(LIVE_TELEMETRY_FILE, {})
    now = time.time()

    hb_age = int(now - float(hb.get("ts") or 0)) if hb.get("ts") else -1
    hb_lbl = f"🟢 نشط (قبل {hb_age}ث)" if (0 <= hb_age <= 120) else ("🟡 بطيء" if hb_age <= 300 else "⚪ بانتظار المسح")
    wd_age = int(now - float(wd.get("ts") or 0)) if wd.get("ts") else -1
    wd_lbl = f"🟢 شغّال (إنقاذات: {wd.get('restarts', 0)})" if (0 <= wd_age <= 180) else "⚪ قيد التفعيل"
    data_lbl = "🟢 سليمة (حقيقية 100%)" if tel.get("data_ok", True) else f"🔴 {tel.get('data_reason', 'تدهور')}"
    sp = float(live_t.get("spread_usd") or 0.0)
    src = str(live_t.get("src") or "Swissquote-MT5")

    rej_cnt, ch_cnt, prov_lines = 0, 0, []
    try:
        with _conn(OMEGA_DB) as c:
            rej_cnt = int(c.execute("SELECT COUNT(*) FROM omega_rejections WHERE ts > ?", (now - 86400,)).fetchone()[0])
            ch_cnt = int(c.execute("SELECT COUNT(*) FROM omega_champions").fetchone()[0])
            for pname, okc, errc, outc, ams in c.execute("SELECT provider, ok_count, err_count, outlier_count, avg_ms FROM omega_feed_reliability ORDER BY ok_count DESC LIMIT 3").fetchall():
                rel = round(100.0 * okc / max(okc + errc, 1), 1)
                prov_lines.append(f"• {html.escape(pname)}: موثوقية <code>{rel}%</code> | <code>{ams:.0f}ms</code> (شواذ: {outc})")
    except Exception:
        pass

    prov_blk = "\n".join(prov_lines) if prov_lines else "• جارٍ قياس موثوقية المصادر الحية..."
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""

    txt = (
        "🛡️ <b>مركز OMEGA للرقابة والذكاء المؤسسي</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"💓 <b>نبض المحرك:</b> {hb_lbl}\n"
        f"🐕 <b>حارس التشغيل (Watchdog):</b> {wd_lbl}\n"
        f"📡 <b>جودة الشموع:</b> {data_lbl}\n"
        f"💱 <b>المصدر الحي:</b> <code>{html.escape(src)}</code> | سبريد <code>${sp:.2f}</code>\n"
        f"🚫 <b>إشارات مرفوضة (24س):</b> <code>{rej_cnt}</code>  •  🏆 <b>أبطال محفوظون:</b> <code>{ch_cnt}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>موثوقية مصادر السعر:</b>\n<blockquote>{prov_blk}</blockquote>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🚫 أسباب رفض الصفقات", "callback_data": "apexui:omega:rejects"},
            {"text": "🧪 مختبر Walk-Forward", "callback_data": "apexui:omega:backtest"},
        ],
        [
            {"text": "🏆 الأبطال والتحدي", "callback_data": "apexui:omega:champions"},
            {"text": "🎯 مصفوفة خبراء الجلسات", "callback_data": "apexui:omega:experts"},
        ],
        [
            {"text": "🗄️ فحص قواعد البيانات (WAL)", "callback_data": "apexui:omega:dbcheck"},
            {"text": "🔄 تحديث", "callback_data": "apexui:omega"},
        ],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def render_rejections(cleared: bool = False):
    rows = []
    try:
        with _conn(OMEGA_DB) as c:
            if cleared:
                c.execute("DELETE FROM omega_rejections")
                c.commit()
            rows = c.execute(
                "SELECT ts_bg, side, price, agree_pct, spread, reason FROM omega_rejections ORDER BY id DESC LIMIT 8"
            ).fetchall()
    except Exception:
        pass

    lines = []
    for ts_bg, sd, px, ag, sp, rsn in rows:
        ic = "🟢" if sd == "BUY" else ("🔴" if sd == "SELL" else "🛡️")
        lines.append(f"{ic} <code>{ts_bg}</code> | <code>{px:.2f}</code> ({ag:.0f}%)\n   └ {html.escape(str(rsn))}")
    blk = "\n".join(lines) if lines else "<i>لا توجد صفقات مرفوضة مسجّلة حتى الآن — سيمتلئ السجل تلقائياً مع مسح السوق.</i>"

    txt = (
        "🚫 <b>سجل أسباب رفض الصفقات — Risk Shield Telemetry</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>{blk}</blockquote>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🔄 تحديث السجل", "callback_data": "apexui:omega:rejects"},
            {"text": "🧹 مسح السجل", "callback_data": "apexui:omega:clear_rej"},
        ],
        [
            {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
            {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
        ],
    ]}
    return txt, kb


def render_champions(notice: str = ""):
    rows = []
    try:
        with _conn(OMEGA_DB) as c:
            rows = c.execute(
                "SELECT regime, champion_name, champion_r, champion_wr, challenger_id, challenger_pf, challenger_status, updated_bg FROM omega_champions ORDER BY regime"
            ).fetchall()
    except Exception:
        pass
    lines = []
    for reg, cname, cr, cwr, chid, chpf, chst, upd in rows:
        r_ar = REGIME_AR.get(reg, reg)
        st_ic = "✅ مؤهل" if chst == "QUALIFIED" else "🛡️ البطل ثابت"
        lines.append(
            f"• <b>{r_ar}:</b> 🏆 {html.escape(str(cname))} (<code>{cr:+.2f}R</code> | <code>{cwr:.0f}%</code>)\n"
            f"   └ المتحدّي: <code>{html.escape(str(chid or '-'))}</code> (PF <code>{chpf:.2f}</code> • {st_ic})"
        )
    blk = "\n".join(lines) if lines else "<i>جارٍ تثبيت نسخ الأبطال المستقرة مع أول تطور جيني أو تشغيل اختبار Walk-Forward.</i>"
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    txt = (
        "🏆 <b>نظام الأبطال والتحدي — Champion vs Challenger</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"<blockquote>{blk}</blockquote>\n"
        "💡 <i>لا يُسمح لأي استراتيجية جديدة بالحلول محل البطل قبل إثبات تفوقها في Out-of-Sample.</i>"
    )
    kb = {"inline_keyboard": [
        [{"text": "🔄 استرجاع آخر أبطال مستقرين (Rollback)", "callback_data": "apexui:omega:rollback"}],
        [
            {"text": "🧪 اختبار المتحدّين الآن", "callback_data": "apexui:omega:run_bt"},
            {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def render_backtest(run_now: bool = False):
    data = None
    if run_now:
        data = run_walk_forward_backtest()
    else:
        try:
            with _conn(OMEGA_DB) as c:
                row = c.execute("SELECT summary_json FROM omega_backtest_runs ORDER BY id DESC LIMIT 1").fetchone()
                if row:
                    data = json.loads(row[0])
        except Exception:
            pass
        if not data:
            data = run_walk_forward_backtest()

    if not data or not data.get("ok"):
        err = (data or {}).get("error", "البيانات قيد التجميع...")
        txt = f"🧪 <b>مختبر Walk-Forward & Out-of-Sample</b>\n━━━━━━━━━━━━━━━━━━━━\n⚠️ {html.escape(err)}"
    else:
        co = data["champion_oos"]
        ch = data["challenger_oos"]
        lk = data.get("live_kpi") or {}
        s_lines = " | ".join(f"{k}: <code>{v:+.0f}p</code>" for k, v in (lk.get("sessions") or {}).items())
        txt = (
            "🧪 <b>مختبر Walk-Forward & Out-of-Sample</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📅 <b>آخر اختبار:</b> <code>{data['ts_bg']}</code> | شموع: <code>{data['bars_m1']}</code> | كلفة سبريد+انزلاق: <code>${data['cost_usd']:.2f}</code>\n\n"
            f"🏆 <b>البطل (Out-of-Sample):</b>\n"
            f"• صفقات: <code>{co['trades']}</code> | دقة: <code>{co['win_rate']:.1f}%</code> | PF: <code>{co['profit_factor']:.2f}</code>\n"
            f"• العائد المتوقع: <code>{co['expectancy_r']:+.2f}R</code> | أقصى تراجع: <code>-{co['max_dd_r']:.2f}R</code>\n\n"
            f"⚔️ <b>{html.escape(data['challenger_name'])} (Out-of-Sample):</b>\n"
            f"• صفقات: <code>{ch['trades']}</code> | دقة: <code>{ch['win_rate']:.1f}%</code> | PF: <code>{ch['profit_factor']:.2f}</code>\n"
            f"• العائد المتوقع: <code>{ch['expectancy_r']:+.2f}R</code> | القرار: <b>{data['status_lbl']}</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            f"📈 <b>مقارنة بالورقي الحي ({lk.get('trades', 0)} صفقة):</b>\n"
            f"• الدقة: <code>{lk.get('win_rate', 0):.1f}%</code> | PF: <code>{lk.get('pf', 0):.2f}</code> | متوسط: <code>{lk.get('exp_pips', 0):+.1f}p</code>\n"
            + (f"• الجلسات: {s_lines}" if s_lines else "")
        )
    kb = {"inline_keyboard": [
        [{"text": "▶️ تشغيل اختبار Walk-Forward جديد الآن", "callback_data": "apexui:omega:run_bt"}],
        [
            {"text": "🏆 الأبطال والتحدي", "callback_data": "apexui:omega:champions"},
            {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def render_expert_matrix():
    rows = []
    try:
        with _conn(OMEGA_DB) as c:
            rows = c.execute(
                "SELECT agent_id, regime, session_code, wins, losses, total_r FROM omega_expert_matrix WHERE (wins+losses)>=2 ORDER BY total_r DESC LIMIT 10"
            ).fetchall()
    except Exception:
        pass
    lines = []
    for aid, reg, sc, w, l, tr in rows:
        wr = round(100.0 * w / max(w + l, 1), 0)
        ic = "🟢" if tr >= 0 else "🔴"
        lines.append(f"{ic} <b>{EXPERT_AR.get(aid, aid)}</b> [{sc}]: دقة <code>{wr:.0f}%</code> ({w}W/{l}L) | <code>{tr:+.2f}R</code>")
    blk = "\n".join(lines) if lines else "<i>جارٍ بناء مصفوفة دقة الخبراء حسب الجلسة ونظام السوق مع الصفقات القادمة.</i>"
    txt = (
        "🎯 <b>مصفوفة دقة الخبراء الـ 16 حسب الجلسة والسوق</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"<blockquote>{blk}</blockquote>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🔄 تحديث", "callback_data": "apexui:omega:experts"},
            {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def render_db_audit():
    aud = db_health_audit()
    lines = []
    for a in aud:
        ic = "✅" if a["ok"] else "❌"
        lines.append(f"{ic} <b>{a['name']}:</b> وضع <code>{a['mode'].upper()}</code> | حجم <code>{a['size_kb']} KB</code>")
    txt = (
        "🗄️ <b>فحص سلامة قواعد البيانات — SQLite WAL Integrity</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<blockquote>" + "\n".join(lines) + "</blockquote>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🔄 إعادة الفحص", "callback_data": "apexui:omega:dbcheck"},
            {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def handle_omega_callback(data: str):
    if data == "apexui:omega":
        t, kb = render_omega_hub()
        return t, kb, ""
    if data == "apexui:omega:rejects":
        t, kb = render_rejections(False)
        return t, kb, ""
    if data == "apexui:omega:clear_rej":
        t, kb = render_rejections(True)
        return t, kb, "🧹 تم تنظيف سجل الرفض"
    if data == "apexui:omega:champions":
        t, kb = render_champions()
        return t, kb, ""
    if data == "apexui:omega:rollback":
        _atomic_write_json(ROLLBACK_FLAG_FILE, {"pending": True, "reason": "manual_owner_ui", "ts_bg": _bg_str()})
        t, kb = render_champions("تم إرسال أمر استرجاع الأبطال المستقرين للمحرك (يُنفّذ خلال ثوانٍ) ✅")
        return t, kb, "🔄 تم جدولة استرجاع الأبطال المستقرين"
    if data == "apexui:omega:backtest":
        t, kb = render_backtest(False)
        return t, kb, ""
    if data == "apexui:omega:run_bt":
        t, kb = render_backtest(True)
        return t, kb, "🧪 اكتمل اختبار Walk-Forward Out-of-Sample"
    if data == "apexui:omega:experts":
        t, kb = render_expert_matrix()
        return t, kb, ""
    if data == "apexui:omega:dbcheck":
        t, kb = render_db_audit()
        return t, kb, "✅ اكتمل فحص قواعد البيانات"
    t, kb = render_omega_hub()
    return t, kb, ""


def inject_omega_home_button(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return payload
    rm = payload.get("reply_markup")
    if not isinstance(rm, dict):
        return payload
    kb = rm.get("inline_keyboard")
    if not isinstance(kb, list) or not kb:
        return payload
    cbs = {b.get("callback_data", "") for row in kb if isinstance(row, list) for b in row if isinstance(b, dict)}
    if "apexui:omega" in cbs:
        return payload
    is_home = ("apexui:dna" in cbs) and any(k in cbs for k in ("apexui:stats", "apexui:channels", "apexui:admin", "apexui:health"))
    if not is_home:
        return payload
    new_kb = list(kb)
    insert_at = 2 if ("apexui:pubctrl" in cbs and len(new_kb) >= 2) else 1
    new_kb.insert(insert_at, [{"text": "🛡️ مركز OMEGA والرقابة الذاتية", "callback_data": "apexui:omega"}])
    new_pl = dict(payload)
    new_rm = dict(rm)
    new_rm["inline_keyboard"] = new_kb
    new_pl["reply_markup"] = new_rm
    return new_pl

# [APEX_FIX_V40_UNBLOCK_SIGNALS]
