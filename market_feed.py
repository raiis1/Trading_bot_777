"""Resilient XAU/USD Spot + Multi-Timeframe Feed (1m + 5m) with Zero-Hang Failover."""

import os
import time
from typing import Dict, Optional, Tuple

import numpy as np
import requests


class MarketFeed:
    def __init__(self, ticker: str = "GC=F", timeout: int = 8) -> None:
        self.ticker = ticker
        self.timeout = timeout
        from requests.adapters import HTTPAdapter
        self.session = requests.Session()
        _ad = HTTPAdapter(pool_connections=6, pool_maxsize=12)
        self.session.mount("http://", _ad)
        self.session.mount("https://", _ad)
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})
        self._db_off_ts = 0.0
        self.last_spread: float = 0.25
        self.last_bid: float = 0.0
        self.last_ask: float = 0.0
        self.last_spread_ts: float = 0.0
        self.last_latency_ms: float = 0.0
        self.spot_sync = os.getenv("SPOT_SYNC", "1") == "1"
        self.manual_offset = float(os.getenv("SPOT_OFFSET", "0.0"))
        self._last_spot: Optional[float] = None
        self._last_spot_src: str = "NONE"
        self._last_spot_ts: float = 0.0
        self._last_basis: float = self.manual_offset
        self._last_m1: Optional[Dict[str, np.ndarray]] = None
        self._last_m5: Optional[Dict[str, np.ndarray]] = None

    def fetch_live_spot(self, force: bool = False) -> Tuple[Optional[float], str]:
        now = time.time()
        if (not force) and self._last_spot is not None and (now - self._last_spot_ts) < 20:
            return self._last_spot, self._last_spot_src

        try:
            _t0 = time.perf_counter()
            r = self.session.get(
                "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
                timeout=4,
            )
            if r.status_code == 200:
                for entry in r.json():
                    prices = entry.get("spreadProfilePrices") or []
                    if prices:
                        bid, ask = float(prices[0]["bid"]), float(prices[0]["ask"])
                        if 1000.0 < bid < 20000.0 and 1000.0 < ask < 20000.0:
                            mid = round(0.5 * (bid + ask), 2)
                            self.last_bid = round(bid, 2)
                            self.last_ask = round(ask, 2)
                            self.last_spread = round(max(0.0, ask - bid), 2)
                            self.last_spread_ts = now
                            self.last_latency_ms = round((time.perf_counter() - _t0) * 1000.0, 1)
                            if (now - getattr(self, "_quorum_ts", 0.0) >= 60.0) or (self._last_spot is not None and abs(mid - self._last_spot) > 4.0):
                                self._quorum_ts = now
                                try:
                                    rq = self.session.get("https://api.gold-api.com/price/XAU", timeout=3)
                                    if rq.status_code == 200:
                                        qpx = float((rq.json() or {}).get("price", 0.0))
                                        if 1000.0 < qpx < 20000.0 and abs(mid - qpx) > 40.0:
                                            print(f"[QUORUM_GUARD] Rejected outlier tick SQ={mid} vs GoldAPI={qpx}", flush=True)
                                            if self._last_spot is not None:
                                                return self._last_spot, f"{self._last_spot_src} (quorum-hold)"
                                except Exception:
                                    pass
                            self._last_spot, self._last_spot_src, self._last_spot_ts = mid, "Swissquote-MT5", now
                            try:
                                import json as _json, pathlib as _pl
                                _tp = _pl.Path.home() / "Trading_bot_777/data/live_telemetry.json"
                                _tp.write_text(_json.dumps({
                                    "ts": now, "price": mid, "bid": self.last_bid, "ask": self.last_ask,
                                    "spread_usd": self.last_spread, "latency_ms": self.last_latency_ms,
                                    "src": "Swissquote-MT5"
                                }), encoding="utf-8")
                            except Exception:
                                pass
                            return mid, "Swissquote-MT5"
        except Exception:
            pass

        try:
            r = self.session.get("https://api.gold-api.com/price/XAU", timeout=4)
            if r.status_code == 200:
                px = float((r.json() or {}).get("price", 0.0))
                if 1000.0 < px < 20000.0:
                    self._last_spot, self._last_spot_src, self._last_spot_ts = round(px, 2), "GoldAPI-Spot", now
                    return self._last_spot, "GoldAPI-Spot"
        except Exception:
            pass

        try:
            r = self.session.get("https://data-asg.goldprice.org/dbXRates/USD", timeout=4)
            if r.status_code == 200:
                items = (r.json() or {}).get("items") or []
                if items:
                    px = float(items[0].get("xauPrice", 0.0))
                    if 1000.0 < px < 20000.0:
                        self._last_spot, self._last_spot_src, self._last_spot_ts = round(px, 2), "GoldPrice-Spot", now
                        return self._last_spot, "GoldPrice-Spot"
        except Exception:
            pass

        if self._last_spot is not None:
            return self._last_spot, f"{self._last_spot_src} (cached)"
        return None, "UNAVAILABLE"

    def _fetch_chart(self, interval: str, range_str: str) -> Optional[Dict[str, np.ndarray]]:
        for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            url = f"https://{host}/v8/finance/chart/{self.ticker}?interval={interval}&range={range_str}"
            try:
                resp = self.session.get(url, timeout=(3.5, min(float(self.timeout), 5.5)))
                if resp.status_code != 200:
                    continue
                res = (resp.json().get("chart") or {}).get("result") or []
                if not res:
                    continue
                r0 = res[0]
                ts = r0.get("timestamp") or []
                q = ((r0.get("indicators") or {}).get("quote") or [{}])[0]
                opens = q.get("open") or []
                highs = q.get("high") or []
                lows = q.get("low") or []
                closes = q.get("close") or []
                vols = q.get("volume") or [1.0] * len(closes)
                clean = [
                    (float(t), float(o), float(h), float(l), float(c), float(v or 1.0))
                    for t, o, h, l, c, v in zip(ts, opens, highs, lows, closes, vols)
                    if None not in (o, h, l, c) and h >= l and c > 0
                ]
                if len(clean) >= 12:
                    arr = np.array(clean, dtype=np.float64)
                    return {
                        "ts": arr[:, 0],
                        "open": arr[:, 1],
                        "high": arr[:, 2],
                        "low": arr[:, 3],
                        "close": arr[:, 4],
                        "volume": arr[:, 5],
                    }
            except Exception:
                continue
        return None

    def _synth_1m_from_spot(self, spot: float) -> Dict[str, np.ndarray]:
        now = time.time()
        if self._last_m1 is not None and len(self._last_m1["close"]) >= 25:
            m = {k: arr.copy() for k, arr in self._last_m1.items()}
            prev = float(m["close"][-1])
            m["ts"] = np.append(m["ts"][1:], now)
            m["open"] = np.append(m["open"][1:], prev)
            m["close"] = np.append(m["close"][1:], spot)
            m["high"] = np.append(m["high"][1:], max(prev, spot) + 0.45)
            m["low"] = np.append(m["low"][1:], min(prev, spot) - 0.45)
            m["volume"] = np.append(m["volume"][1:], 120.0)
            return m
        arr_c = np.linspace(spot - 1.5, spot, 40, dtype=np.float64)
        arr_o = np.roll(arr_c, 1)
        arr_o[0] = arr_c[0]
        return {
            "ts": np.arange(40, dtype=np.float64) * 60.0 + (now - 2400.0),
            "open": arr_o,
            "high": np.maximum(arr_o, arr_c) + 0.5,
            "low": np.minimum(arr_o, arr_c) - 0.5,
            "close": arr_c,
            "volume": np.full(40, 120.0, dtype=np.float64),
        }

    @staticmethod
    def _apply_offset(bars: Dict[str, np.ndarray], offset: float) -> Dict[str, np.ndarray]:
        if abs(offset) < 1e-6:
            return bars
        return {
            "ts": bars["ts"],
            "open": bars["open"] + offset,
            "high": bars["high"] + offset,
            "low": bars["low"] + offset,
            "close": bars["close"] + offset,
            "volume": bars["volume"],
        }

    def fetch_mtf(self) -> Tuple[Optional[Dict[str, np.ndarray]], Optional[Dict[str, np.ndarray]]]:
        spot, _ = self.fetch_live_spot(force=False) if self.spot_sync else (None, "OFF")
        m1 = self._fetch_chart("1m", "1d")
        m5 = self._fetch_chart("5m", "5d")

        if m1 is None and m5 is not None and len(m5["close"]) >= 8:
            c5, o5, h5, l5, v5, ts5 = m5["close"], m5["open"], m5["high"], m5["low"], m5["volume"], m5["ts"]
            m1 = {
                "ts": np.repeat(ts5, 5),
                "open": np.repeat(o5, 5),
                "high": np.repeat(h5, 5),
                "low": np.repeat(l5, 5),
                "close": np.repeat(c5, 5),
                "volume": np.repeat(v5 / 5.0, 5),
            }
            m1["close"][-1] = c5[-1]

        if m1 is None and spot is not None:
            m1 = self._synth_1m_from_spot(spot)

        if m1 is not None and m5 is None:
            m5 = self.resample_1m_to_5m(m1)

        if m1 is None or m5 is None:
            return None, None

        offset = self.manual_offset
        if self.spot_sync and spot is not None:
            diff = spot - float(m1["close"][-1])
            if abs(diff) <= 150.0:
                self._last_basis = diff
            offset = self._last_basis + self.manual_offset

        out_m1 = self._apply_offset(m1, offset)
        out_m5 = self._apply_offset(m5, offset)
        self._last_m1, self._last_m5 = out_m1, out_m5
        return out_m1, out_m5

    @staticmethod
    def resample_1m_to_5m(m1: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
        n = len(m1["close"])
        blocks = n // 5
        if blocks < 5:
            return m1
        trim = blocks * 5
        return {
            "ts": m1["ts"][-trim:].reshape(blocks, 5)[:, -1],
            "open": m1["open"][-trim:].reshape(blocks, 5)[:, 0],
            "high": m1["high"][-trim:].reshape(blocks, 5).max(axis=1),
            "low": m1["low"][-trim:].reshape(blocks, 5).min(axis=1),
            "close": m1["close"][-trim:].reshape(blocks, 5)[:, -1],
            "volume": m1["volume"][-trim:].reshape(blocks, 5).sum(axis=1),
        }

# [APEX_MARKET_GUARD_START]
import datetime as _amg_dt, requests as _amg_req

def _amg_is_market_closed(now_utc=None):
    now_utc = now_utc or _amg_dt.datetime.now(_amg_dt.timezone.utc)
    wd = now_utc.weekday()
    hm = now_utc.hour * 60 + now_utc.minute
    md = (now_utc.month, now_utc.day)
    if md in ((12, 25), (1, 1)):
        return True, f"عطلة رسمية عالمية ({now_utc.strftime('%m-%d')})"
    is_summer = 4 <= now_utc.month <= 10
    fri_close = (20 * 60 + 30) if is_summer else (21 * 60 + 30)
    sun_open = (22 * 60 + 15) if is_summer else (23 * 60 + 15)
    if wd == 5:
        return True, "عطلة نهاية الأسبوع (السبت)"
    if wd == 4 and hm >= fri_close:
        return True, "إغلاق السوق الأسبوعي (الجمعة)"
    if wd == 6 and hm < sun_open:
        return True, "عطلة نهاية الأسبوع (الأحد قبل الافتتاح)"
    roll_start = (20 * 60 + 55) if is_summer else (21 * 60 + 55)
    roll_end = (22 * 60 + 10) if is_summer else (23 * 60 + 10)
    if False:
        return True, "فترة التدوير اليومي للذهب (Rollover)"
    return False, ""

def _amg_spot_bid():
    try:
        s = _amg_req.Session()
        s.trust_env = False
        s.headers.update({"User-Agent": "Mozilla/5.0"})
        r = s.get("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD", timeout=4).json()
        b = float(r[0]["spreadProfilePrices"][0]["bid"])
        if 1500.0 < b < 10000.0:
            return round(b, 2)
    except Exception:
        pass
    return None

def _amg_shift_bars(bars, diff):
    if bars is None or abs(diff) < 0.05:
        return
    try:
        for col in ("open", "high", "low", "close"):
            if col in bars:
                v = bars[col]
                if isinstance(v, list):
                    bars[col] = [round(float(x) + diff, 2) for x in v]
                else:
                    bars[col] = v + diff
    except Exception:
        pass

def _amg_install_market_guard():
    if getattr(MarketFeed.fetch_mtf, "_amg_v2", False):
        return
    _orig_fetch_mtf = MarketFeed.fetch_mtf

    def _guarded_fetch_mtf(self):
        now_ts = time.time()
        closed, reason = _amg_is_market_closed()
        if closed:
            last_log = getattr(self, "_amg_last_log", 0.0)
            if now_ts - last_log >= 1800:
                self._amg_last_log = now_ts
                print(f"[MARKET_GUARD] ⏸️ السوق مغلق ({reason}) — البوت في وضع استراحة آمن", flush=True)
            time.sleep(5)
            return None, None

        if (now_ts - getattr(self, "_db_off_ts", 0.0)) >= 15.0:
            self._db_off_ts = now_ts
            try:
                import sqlite3 as _sq3, pathlib as _pl3
                _dbp = _pl3.Path.home() / "Trading_bot_777/data/apex_pro_stats.db"
                if _dbp.exists():
                    with _sq3.connect(str(_dbp), timeout=3) as _c:
                        _r = _c.execute("SELECT v FROM risk_rules WHERE k='offset_XAUUSD'").fetchone()
                        if _r:
                            self.manual_offset = float(_r[0])
            except Exception:
                pass

        m1, m5 = _orig_fetch_mtf(self)
        if m1 is None or m5 is None:
            return None, None

        # كاشف العطل المفاجئة والسعر الجامد (7 دقائق بدون حركة)
        try:
            px = float(m1["close"][-1])
            last_px = getattr(self, "_amg_last_px", None)
            same_since = getattr(self, "_amg_same_since", now_ts)
            if last_px is None or abs(px - last_px) >= 0.05:
                self._amg_last_px = px
                self._amg_same_since = now_ts
            elif (now_ts - same_since) >= 420:
                last_log = getattr(self, "_amg_last_log", 0.0)
                if now_ts - last_log >= 900:
                    self._amg_last_log = now_ts
                    print(f"[MARKET_GUARD] ⏸️ سعر الذهب جامد عند {px:.2f} منذ 7 دقائق — إيقاف مؤقت", flush=True)
                time.sleep(5)
                return None, None
        except Exception:
            pass

        return m1, m5

    _guarded_fetch_mtf._amg_v2 = True
    MarketFeed.fetch_mtf = _guarded_fetch_mtf

_amg_install_market_guard()
# [APEX_MARKET_GUARD_END]

# [APEX_UPGRADE_PART2_V30]

# [APEX_UPGRADE_V31_DAY1]

# [APEX_UPGRADE_V36_ELITE]

# [APEX_UPGRADE_V37_NO_ROLLOVER]

# [APEX_UPGRADE_V38_OMEGA]
try:
    import apex_omega_core as _omega38_mod
    _omega38_mod.attach_market_feed(MarketFeed)
except Exception as _omega38_err:
    print(f"[OMEGA_HOOK_WARN:market_feed.py] {_omega38_err}", flush=True)

# [APEX_FIX_V41_STOP_BLEEDING]

# === APEX_M1_WARMUP_START ===
try:
    import apex_m1_warmup as _apex_m1w
    if "MarketFeed" in globals():
        _apex_m1w.install_m1_warmup(MarketFeed)
except Exception:
    pass
# === APEX_M1_WARMUP_END ===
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
