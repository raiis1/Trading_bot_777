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
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})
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
                            self._last_spot, self._last_spot_src, self._last_spot_ts = mid, "Swissquote-MT5", now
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
                resp = self.session.get(url, timeout=self.timeout)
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
