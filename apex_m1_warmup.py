#!/usr/bin/env python3
"""
APEX-DNA Instant M1 Warmup & Candle Cache (Zero extra RAM, zero network calls)
- Eliminates the 20-minute "عدد الشموع غير كافٍ للتحليل (m1<20)" delay after restarts
  by restoring recent M1 bars from disk and backfilling missing M1 bars from available M5 bars.
- Persists fresh M1 & M5 bars to data/m1_warmup_cache.json for instant restarts & Expert-17 AI.
"""
import json
import math
import os
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE = Path("/home/aliza6746/Trading_bot_777")
CACHE_PATH = BASE / "data" / "m1_warmup_cache.json"
_LOCK = threading.Lock()
_LAST_SAVE_TS = 0.0
_HOOKED_METHODS: List[str] = []


def _is_candle_list(obj: Any) -> bool:
    if not isinstance(obj, list) or not obj:
        return False
    first = obj[-1]
    if not isinstance(first, dict):
        return False
    lk = {str(k).lower() for k in first.keys()}
    has_short = {"o", "h", "l", "c"}.issubset(lk)
    has_long = {"open", "high", "low", "close"}.issubset(lk)
    return has_short or has_long


def _detect_keys(sample: Dict[str, Any]) -> Dict[str, Optional[str]]:
    lk = {str(k).lower(): k for k in sample.keys()}
    return {
        "o": lk.get("o") or lk.get("open"),
        "h": lk.get("h") or lk.get("high"),
        "l": lk.get("l") or lk.get("low"),
        "c": lk.get("c") or lk.get("close"),
        "v": lk.get("v") or lk.get("vol") or lk.get("volume"),
        "t": lk.get("t") or lk.get("ts") or lk.get("time") or lk.get("timestamp") or lk.get("datetime"),
    }


def _to_epoch(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        fv = float(val)
        return fv / 1000.0 if fv > 1e12 else fv
    if isinstance(val, str):
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00")).timestamp()
        except Exception:
            return None
    return None


def _shift_time(sample_val: Any, delta_sec: int) -> Any:
    if sample_val is None:
        return None
    if isinstance(sample_val, int):
        step = delta_sec * 1000 if sample_val > 1e12 else delta_sec
        return int(sample_val + step)
    if isinstance(sample_val, float):
        step = delta_sec * 1000.0 if sample_val > 1e12 else float(delta_sec)
        return sample_val + step
    if isinstance(sample_val, str):
        try:
            dt = datetime.fromisoformat(sample_val.replace("Z", "+00:00")) + timedelta(seconds=delta_sec)
            return dt.isoformat()
        except Exception:
            return sample_val
    return sample_val


def _norm_simple(bars: List[Dict[str, Any]], limit: int) -> List[Dict[str, float]]:
    if not bars:
        return []
    keys = _detect_keys(bars[-1])
    if not all(keys[k] for k in ("o", "h", "l", "c")):
        return []
    out = []
    for b in bars[-limit:]:
        try:
            o = float(b[keys["o"]])
            h = float(b[keys["h"]])
            l = float(b[keys["l"]])
            c = float(b[keys["c"]])
            v = float(b.get(keys["v"], 0.0) or 0.0) if keys["v"] else 0.0
            if o > 0 and h > 0 and l > 0 and c > 0:
                item: Dict[str, Any] = {"o": round(o, 2), "h": round(h, 2), "l": round(l, 2), "c": round(c, 2), "v": round(v, 1)}
                if keys["t"] and b.get(keys["t"]) is not None:
                    ep = _to_epoch(b[keys["t"]])
                    if ep is not None:
                        item["ts"] = int(ep)
                out.append(item)
        except Exception:
            continue
    return out


def _save_cache(m1: List[Dict[str, Any]], m5: List[Dict[str, Any]]) -> None:
    global _LAST_SAVE_TS
    now = time.time()
    if (now - _LAST_SAVE_TS) < 40.0:
        return
    with _LOCK:
        if (time.time() - _LAST_SAVE_TS) < 40.0:
            return
        _LAST_SAVE_TS = time.time()
        try:
            payload = {
                "updated_at": int(time.time()),
                "m1_raw": m1[-60:],
                "m5_raw": m5[-40:],
                "m1": _norm_simple(m1, 30),
                "m5": _norm_simple(m5, 20),
            }
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
            os.replace(tmp, CACHE_PATH)
        except Exception:
            pass


def _load_cache() -> Dict[str, Any]:
    if not CACHE_PATH.exists():
        return {}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, dict) and (time.time() - float(data.get("updated_at", 0))) <= 5400:
            return data
    except Exception:
        pass
    return {}


def _split_m5_bar_to_5_m1(bar: Dict[str, Any], m5_keys: Dict[str, Optional[str]], out_keys: Dict[str, Optional[str]], template: Dict[str, Any], base_t: Any) -> List[Dict[str, Any]]:
    o = float(bar[m5_keys["o"]])
    h = float(bar[m5_keys["h"]])
    l = float(bar[m5_keys["l"]])
    c = float(bar[m5_keys["c"]])
    v = float(bar.get(m5_keys["v"], 0.0) or 0.0) if m5_keys["v"] else 0.0
    v_each = round(v / 5.0, 2)

    p1 = round(o + 0.25 * (c - o), 2)
    p2 = round(o + 0.50 * (c - o), 2)
    p3 = round(o + 0.75 * (c - o), 2)
    p4 = round(o + 0.90 * (c - o), 2)

    if c >= o:
        segs = [
            (o, max(o, p1), l, p1),
            (p1, max(p1, p2), min(p1, p2), p2),
            (p2, max(p2, p3), min(p2, p3), p3),
            (p3, h, min(p3, p4), p4),
            (p4, max(p4, c), min(p4, c), c),
        ]
    else:
        segs = [
            (o, h, min(o, p1), p1),
            (p1, max(p1, p2), min(p1, p2), p2),
            (p2, max(p2, p3), min(p2, p3), p3),
            (p3, max(p3, p4), l, p4),
            (p4, max(p4, c), min(p4, c), c),
        ]

    out = []
    for idx, (so, sh, sl, sc) in enumerate(segs):
        row = dict(template)
        row[out_keys["o"]] = round(so, 2)
        row[out_keys["h"]] = round(max(sh, so, sc), 2)
        row[out_keys["l"]] = round(min(sl, so, sc), 2)
        row[out_keys["c"]] = round(sc, 2)
        if out_keys["v"]:
            row[out_keys["v"]] = v_each
        if out_keys["t"] and base_t is not None:
            row[out_keys["t"]] = _shift_time(base_t, -(5 - idx) * 60)
        out.append(row)
    return out


def backfill_m1(m1: List[Dict[str, Any]], m5: List[Dict[str, Any]], min_bars: int = 28) -> List[Dict[str, Any]]:
    if not _is_candle_list(m5) and not _is_candle_list(m1):
        return m1

    if len(m1) >= min_bars:
        _save_cache(m1, m5)
        return m1

    # Pick output schema from m1 if present, else m5
    sample = m1[0] if _is_candle_list(m1) else m5[0]
    out_keys = _detect_keys(sample)
    if not all(out_keys[k] for k in ("o", "h", "l", "c")):
        return m1

    result = list(m1)

    # 1) Prepend strictly earlier real M1 candles from disk cache (if fresh & price-aligned)
    cache = _load_cache()
    cached_m1 = cache.get("m1_raw") if isinstance(cache.get("m1_raw"), list) else []
    if cached_m1 and _is_candle_list(cached_m1):
        ck = _detect_keys(cached_m1[-1])
        first_ep = _to_epoch(result[0].get(out_keys["t"])) if (result and out_keys["t"]) else None
        first_open = float(result[0][out_keys["o"]]) if result else float(m5[-1][_detect_keys(m5[-1])["c"]])
        if set(ck.values()) == set(out_keys.values()):
            prefix = []
            for cb in cached_m1:
                cep = _to_epoch(cb.get(ck["t"])) if ck["t"] else None
                if first_ep is not None and cep is not None and cep >= first_ep:
                    continue
                if abs(float(cb[ck["c"]]) - first_open) <= 35.0:
                    prefix.append(cb)
            if prefix:
                need = max(0, min_bars - len(result))
                result = prefix[-need:] + result

    # 2) If still below min_bars, synthesize smooth earlier M1 bars from existing M5 history
    if len(result) < min_bars and _is_candle_list(m5) and len(m5) >= 6:
        m5_keys = _detect_keys(m5[-1])
        if all(m5_keys[k] for k in ("o", "h", "l", "c")):
            need_m1 = min_bars - len(result)
            skip_tail = max(1, int(math.ceil(len(result) / 5.0)))
            usable_m5 = m5[:-skip_tail] if len(m5) > skip_tail + 2 else m5[:-1]
            need_m5 = min(len(usable_m5), int(math.ceil(need_m1 / 5.0)))
            selected = usable_m5[-need_m5:] if need_m5 > 0 else []

            anchor_t = result[0].get(out_keys["t"]) if (result and out_keys["t"]) else (m5[-1].get(m5_keys["t"]) if m5_keys["t"] else None)
            synth: List[Dict[str, Any]] = []
            total_synth_bars = len(selected) * 5
            for idx_b, b5 in enumerate(selected):
                offset_from_anchor = (total_synth_bars - (idx_b + 1) * 5) * 60
                block_t = _shift_time(anchor_t, -offset_from_anchor) if anchor_t is not None else None
                synth.extend(_split_m5_bar_to_5_m1(b5, m5_keys, out_keys, sample, block_t))

            if synth:
                result = synth[-need_m1:] + result

    _save_cache(result, m5)
    return result


def install_m1_warmup(mf_cls: Any) -> List[str]:
    if getattr(mf_cls, "_apex_m1_warmup_installed", False):
        return list(_HOOKED_METHODS)

    min_bars = int(os.getenv("MIN_M1_WARMUP_BARS", "28"))
    target_hints = ("snap", "candle", "bar", "ohlc", "fetch", "get", "poll", "market", "data", "feed", "frame")

    for name in dir(mf_cls):
        if name.startswith("_"):
            continue
        if not any(h in name.lower() for h in target_hints):
            continue
        fn = getattr(mf_cls, name, None)
        if not callable(fn):
            continue

        def _make_wrapper(orig_fn):
            def _wrapped(self, *args, **kwargs):
                res = orig_fn(self, *args, **kwargs)
                try:
                    if isinstance(res, dict) and isinstance(res.get("m1"), list) and isinstance(res.get("m5"), list):
                        if len(res["m1"]) < min_bars or (time.time() - _LAST_SAVE_TS) >= 40.0:
                            res["m1"] = backfill_m1(res["m1"], res["m5"], min_bars=min_bars)
                    elif isinstance(res, tuple) and len(res) >= 2:
                        # Handle (m1, m5) or (spot, m1, m5, ...)
                        list_idxs = [i for i, x in enumerate(res) if isinstance(x, list) and (len(x) == 0 or _is_candle_list(x))]
                        if len(list_idxs) >= 2:
                            i1, i5 = list_idxs[0], list_idxs[1]
                            l1, l5 = res[i1], res[i5]
                            if _is_candle_list(l5) and (len(l1) < min_bars or (time.time() - _LAST_SAVE_TS) >= 40.0):
                                new_l1 = backfill_m1(l1, l5, min_bars=min_bars)
                                tmp = list(res)
                                tmp[i1] = new_l1
                                return tuple(tmp)
                except Exception:
                    pass
                return res
            return _wrapped

        try:
            setattr(mf_cls, name, _make_wrapper(fn))
            _HOOKED_METHODS.append(name)
        except Exception:
            continue

    setattr(mf_cls, "_apex_m1_warmup_installed", True)
    return list(_HOOKED_METHODS)
