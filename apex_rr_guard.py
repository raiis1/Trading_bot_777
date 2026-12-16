#!/usr/bin/env python3
"""
APEX-DNA R:R, Smart-Breakeven & Post-SL Cooldown Guardian (Low-RAM, Zero Extra Threads)
- Enforces realistic gold scalping SL ($2.80 - $4.20 = 28 to 42 pips)
- Enforces positive Risk:Reward (TP1 >= 1.35R, TP2 >= 2.25R, TP3 >= 3.20R)
- Blocks premature +8 pip securing/QUICK_PROFIT until >= +25 pips ($2.50) unrealized profit
- Enforces 5-minute Post-SL cooldown (7 min same direction) to eliminate revenge re-entries
"""
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

BASE = Path("/home/aliza6746/Trading_bot_777")
DB_V15 = BASE / "data" / "apex_v15.db"

MIN_SL_USD = float(os.getenv("APEX_MIN_SL_USD", "2.80"))
MAX_SL_USD = float(os.getenv("APEX_MAX_SL_USD", "4.20"))
MIN_TP1_RR = float(os.getenv("APEX_MIN_TP1_RR", "1.35"))
MIN_TP2_RR = float(os.getenv("APEX_MIN_TP2_RR", "2.25"))
MIN_TP3_RR = float(os.getenv("APEX_MIN_TP3_RR", "3.20"))
MIN_TP1_USD = float(os.getenv("APEX_MIN_TP1_USD", "4.00"))
MIN_SECURE_PROFIT_USD = float(os.getenv("APEX_MIN_SECURE_USD", "2.50"))
MIN_LOCK_PROFIT_USD = float(os.getenv("APEX_MIN_LOCK_USD", "1.40"))
MIN_BREATHE_USD = float(os.getenv("APEX_MIN_BREATHE_USD", "1.20"))
POST_SL_COOLDOWN_SEC = int(os.getenv("APEX_POST_SL_COOLDOWN_SEC", "300"))
POST_SL_SAME_DIR_SEC = int(os.getenv("APEX_POST_SL_SAME_DIR_SEC", "420"))

_LAST_SL_CACHE: Dict[str, Any] = {"checked_at": 0.0, "ts": 0.0, "side": ""}


def _parse_ts(val: Any) -> float:
    if val is None:
        return 0.0
    if isinstance(val, (int, float)):
        fv = float(val)
        return fv / 1000.0 if fv > 1e12 else fv
    s = str(val).strip()
    if not s:
        return 0.0
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def _get_last_sl_hit() -> Tuple[float, str]:
    now = time.time()
    if (now - _LAST_SL_CACHE["checked_at"]) < 10.0:
        return float(_LAST_SL_CACHE["ts"]), str(_LAST_SL_CACHE["side"])
    _LAST_SL_CACHE["checked_at"] = now
    if not DB_V15.exists():
        return 0.0, ""
    try:
        c = sqlite3.connect(str(DB_V15), timeout=2.0)
        c.row_factory = sqlite3.Row
        cols = [r[1] for r in c.execute("PRAGMA table_info(trade_history)").fetchall()]
        if not cols:
            c.close()
            return 0.0, ""
        ts_c = next((x for x in ("closed_at", "close_ts", "ts", "timestamp", "created_at", "time") if x in cols), None)
        res_c = next((x for x in ("exit_reason", "outcome", "result", "status", "stage") if x in cols), None)
        side_c = next((x for x in ("side", "direction") if x in cols), None)
        pnl_c = next((x for x in ("pnl_r", "pnl_pips", "pips", "pnl_usd", "pnl") if x in cols), None)
        rows = c.execute("SELECT * FROM trade_history ORDER BY rowid DESC LIMIT 8").fetchall()
        c.close()
        for r in rows:
            d = dict(r)
            rv = str(d.get(res_c, "")).upper() if res_c else ""
            pnl = float(d.get(pnl_c) or 0.0) if pnl_c else 0.0
            if any(k in rv for k in ("SL", "LOSS", "STOP")) or pnl <= -0.35:
                sl_ts = _parse_ts(d.get(ts_c)) if ts_c else 0.0
                sl_side = str(d.get(side_c, "")).upper() if side_c else ""
                _LAST_SL_CACHE["ts"] = sl_ts
                _LAST_SL_CACHE["side"] = sl_side
                return sl_ts, sl_side
    except Exception:
        pass
    return 0.0, ""


def _enforce_decision_rr(dec: Any) -> Any:
    if not isinstance(dec, dict):
        return dec
    side = str(dec.get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return dec

    # 1. Post-SL cooldown check to stop revenge trading right after a Stop Loss
    sl_ts, sl_side = _get_last_sl_hit()
    if sl_ts > 0:
        elapsed = time.time() - sl_ts
        req_wait = POST_SL_SAME_DIR_SEC if (sl_side and sl_side == side) else POST_SL_COOLDOWN_SEC
        if 0 <= elapsed < req_wait:
            rem = int(req_wait - elapsed)
            dec = dict(dec)
            if "approved" in dec:
                dec["approved"] = False
            if "ok" in dec:
                dec["ok"] = False
            if "signal" in dec:
                dec["signal"] = "HOLD"
            if "score" in dec:
                dec["score"] = 0.0
            dec["side"] = "HOLD"
            dec["veto"] = True
            dec["reason"] = f"POST_SL_COOLDOWN ({rem}s remaining)"
            print(f"[RR-GUARD] Blocked revenge {side} after recent SL ({rem}s cooldown left)", flush=True)
            return dec

    # 2. Enforce tight SL ($2.80 - $4.20) & positive R:R TP1/TP2/TP3
    try:
        entry = float(dec.get("entry") or 0.0)
        sl = float(dec.get("sl") or 0.0)
    except Exception:
        return dec
    if entry <= 100.0 or sl <= 100.0:
        return dec

    orig_sl_dist = abs(entry - sl)
    sl_dist = max(MIN_SL_USD, min(MAX_SL_USD, orig_sl_dist))
    sgn = 1.0 if side == "BUY" else -1.0

    new_sl = round(entry - sgn * sl_dist, 2)

    def _cur_dist(key: str, fallback: float) -> float:
        try:
            v = float(dec.get(key) or 0.0)
            if v > 100.0:
                d = (v - entry) * sgn
                if d > 0:
                    return d
        except Exception:
            pass
        return fallback

    tp1_d = max(_cur_dist("tp1", 0.0), round(sl_dist * MIN_TP1_RR, 2), MIN_TP1_USD)
    tp2_d = max(_cur_dist("tp2", 0.0), round(sl_dist * MIN_TP2_RR, 2), round(tp1_d + 2.50, 2))
    tp3_d = max(_cur_dist("tp3", 0.0), round(sl_dist * MIN_TP3_RR, 2), round(tp2_d + 3.00, 2))

    dec["sl"] = new_sl
    dec["tp1"] = round(entry + sgn * tp1_d, 2)
    if "tp2" in dec and dec.get("tp2"):
        dec["tp2"] = round(entry + sgn * tp2_d, 2)
    if "tp3" in dec and dec.get("tp3"):
        dec["tp3"] = round(entry + sgn * tp3_d, 2)

    # Keep re-entry cleanly positioned inside the SL zone (45% of SL distance)
    for rk in ("reentry", "reentry_price", "add_entry", "re_entry"):
        if rk in dec and dec.get(rk):
            try:
                if float(dec[rk]) > 100.0:
                    dec[rk] = round(entry - sgn * round(sl_dist * 0.45, 2), 2)
            except Exception:
                pass

    if "sl_dist" in dec:
        dec["sl_dist"] = round(sl_dist, 2)
    if "risk_usd" in dec:
        dec["risk_usd"] = round(sl_dist, 2)

    if abs(orig_sl_dist - sl_dist) >= 0.05:
        print(
            f"[RR-GUARD] Adjusted {side} @ {entry:.2f}: SL {orig_sl_dist:.2f}$->{sl_dist:.2f}$ ({new_sl:.2f}) | "
            f"TP1={dec['tp1']:.2f} ({tp1_d/sl_dist:.2f}R)",
            flush=True,
        )
    return dec


def _extract_trade_and_price(args: Tuple[Any, ...], kwargs: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], float]:
    trade = None
    price = 0.0
    for v in list(args) + list(kwargs.values()):
        if isinstance(v, dict) and any(k in v for k in ("entry", "entry_price")) and "side" in v:
            trade = v
        elif isinstance(v, (int, float)) and 1000.0 < float(v) < 20000.0 and price == 0.0:
            price = float(v)
    return trade, price


def _guard_management_result(res: Any, args: Tuple[Any, ...], kwargs: Dict[str, Any]) -> Any:
    if not isinstance(res, dict):
        return res
    trade, price = _extract_trade_and_price(args, kwargs)
    if not trade or price <= 100.0:
        return res

    side = str(trade.get("side") or "").upper()
    if side not in ("BUY", "SELL"):
        return res
    try:
        entry = float(trade.get("entry") or trade.get("entry_price") or 0.0)
    except Exception:
        return res
    if entry <= 100.0:
        return res

    sgn = 1.0 if side == "BUY" else -1.0
    profit_usd = (price - entry) * sgn
    reentry_hit = bool(trade.get("reentry_hit"))
    tp1_hit = bool(trade.get("tp1_hit"))

    # Only gate single-leg trades (allow re-entry recovery logic to protect combined equity)
    if reentry_hit:
        return res

    vip_act = str(res.get("vip_action") or "").upper()
    dyn_sec = bool(res.get("dynamic_secure"))
    sec_be = bool(res.get("secure_be") or res.get("move_be"))

    # 1. Suppress premature securing / QUICK_PROFIT / PROFIT_GUARD_EXIT before +25 pips ($2.50)
    if (dyn_sec or sec_be or vip_act in ("QUICK_PROFIT", "PROFIT_GUARD_EXIT")) and profit_usd < MIN_SECURE_PROFIT_USD:
        res = dict(res)
        if dyn_sec:
            res["dynamic_secure"] = False
        if sec_be:
            res["secure_be"] = False
            res["move_be"] = False
        if vip_act in ("QUICK_PROFIT", "PROFIT_GUARD_EXIT"):
            res["vip_action"] = ""
            res.pop("vip_sl", None)
        return res

    # 2. When securing IS legitimately triggered (>= +25 pips), enforce meaningful lock + breathing room
    if (dyn_sec or sec_be or vip_act == "QUICK_PROFIT") and profit_usd >= MIN_SECURE_PROFIT_USD:
        target_lock = 2.20 if tp1_hit else MIN_LOCK_PROFIT_USD
        max_safe_lock = max(0.80, profit_usd - MIN_BREATHE_USD)
        eff_lock = min(target_lock, max_safe_lock)
        if eff_lock < 1.10 and not tp1_hit:
            # Not enough room yet to lock > +11 pips AND leave $1.20 breathing space -> wait slightly longer
            res = dict(res)
            res["dynamic_secure"] = False
            if vip_act == "QUICK_PROFIT":
                res["vip_action"] = ""
                res.pop("vip_sl", None)
            return res

        safe_sl = round(entry + sgn * eff_lock, 2)
        for sl_k in ("vip_sl", "new_sl", "secure_sl"):
            if sl_k in res and res.get(sl_k):
                try:
                    cur_v = float(res[sl_k])
                    cur_lock = (cur_v - entry) * sgn
                    # Improve tiny +8 pip lock or overly tight lock that suffocates price
                    if cur_lock < eff_lock or (profit_usd - cur_lock) < MIN_BREATHE_USD:
                        res = dict(res)
                        res[sl_k] = safe_sl
                except Exception:
                    pass
    return res


def install_rr_guard(council_cls: Any) -> Dict[str, Any]:
    if getattr(council_cls, "_apex_rr_guard_installed", False):
        return {"installed": True, "already": True}

    hooked = []
    if hasattr(council_cls, "deliberate") and callable(getattr(council_cls, "deliberate")):
        orig_delib = council_cls.deliberate

        def _wrapped_deliberate(self, *args, **kwargs):
            dec = orig_delib(self, *args, **kwargs)
            return _enforce_decision_rr(dec)

        council_cls.deliberate = _wrapped_deliberate
        hooked.append("deliberate")

    for mname in dir(council_cls):
        if mname.startswith("_"):
            continue
        ml = mname.lower()
        if any(k in ml for k in ("manage", "shield", "advise", "monitor", "evaluate_open")):
            fn = getattr(council_cls, mname, None)
            if callable(fn):
                def _make_mwrap(orig_fn):
                    def _mwrapped(self, *args, **kwargs):
                        res = orig_fn(self, *args, **kwargs)
                        return _guard_management_result(res, args, kwargs)
                    return _mwrapped
                setattr(council_cls, mname, _make_mwrap(fn))
                hooked.append(mname)

    setattr(council_cls, "_apex_rr_guard_installed", True)
    print(
        f"[RR-GUARD] ACTIVE on {hooked} | SL=[{MIN_SL_USD:.2f}-{MAX_SL_USD:.2f}$] | "
        f"TP1>={MIN_TP1_RR:.2f}R | Secure>={MIN_SECURE_PROFIT_USD:.2f}$ | Post-SL={POST_SL_COOLDOWN_SEC}s",
        flush=True,
    )
    return {"installed": True, "hooked": hooked}
