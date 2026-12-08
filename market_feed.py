"""Resilient Multi-Timeframe Gold Market Data Feed (1m + 5m) with Live MT5 XAU/USD Spot Auto-Sync."""

import os
import time
from typing import Dict, Optional, Tuple

import numpy as np
import requests


class MarketFeed:
    def __init__(self, ticker: str = "GC=F", timeout: int = 12) -> None:
        self.ticker = ticker
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})
        self.spot_sync = os.getenv("SPOT_SYNC", "1") == "1"
        self.manual_offset = float(os.getenv("SPOT_OFFSET", "0.0"))
        self._last_spot: Optional[float] = None
        self._last_spot_ts: float = 0.0
        self._last_basis: float = self.manual_offset

    def _fetch_live_spot(self) -> Optional[float]:
        """Fetches real-time XAU/USD Spot price (matches MT5) with 3-source failover."""
        now = time.time()
        if self._last_spot is not None and (now - self._last_spot_ts) < 45:
            return self._last_spot

        # Source 1: Swissquote institutional BBO feed (closest to MT5 Bid/Ask)
        try:
            r = self.session.get(
                "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD",
                timeout=6,
            )
            if r.status_code == 200:
                data = r.json()
                for entry in data:
                    prices = entry.get("spreadProfilePrices") or []
                    if prices:
                        bid = float(prices[0]["bid"])
                        ask = float(prices[0]["ask"])
                        if bid > 1000 and ask > 1000:
                            mid = round(0.5 * (bid + ask), 2)
                            self._last_spot, self._last_spot_ts = mid, now
                            return mid
        except Exception:
            pass

        # Source 2: Gold-API live spot
        try:
            r = self.session.get("https://api.gold-api.com/price/XAU", timeout=6)
            if r.status_code == 200:
                px = float((r.json() or {}).get("price", 0))
                if px > 1000:
                    self._last_spot, self._last_spot_ts = round(px, 2), now
                    return self._last_spot
        except Exception:
            pass

        # Source 3: GoldPrice.org live spot
        try:
            r = self.session.get("https://data-asg.goldprice.org/dbXRates/USD", timeout=6)
            if r.status_code == 200:
                items = (r.json() or {}).get("items") or []
                if items:
                    px = float(items[0].get("xauPrice", 0))
                    if px > 1000:
                        self._last_spot, self._last_spot_ts = round(px, 2), now
                        return self._last_spot
        except Exception:
            pass

        return self._last_spot

    def _fetch_yahoo_chart(self, interval: str, range_str: str) -> Optional[Dict[str, np.ndarray]]:
        urls = [
            f"https://query1.finance.yahoo.com/v8/finance/chart/{self.ticker}?interval={interval}&range={range_str}",
            f"https://query2.finance.yahoo.com/v8/finance/chart/{self.ticker}?interval={interval}&range={range_str}",
        ]
        for url in urls:
            for attempt in range(2):
                try:
                    resp = self.session.get(url, timeout=self.timeout)
                    if resp.status_code != 200:
                        time.sleep(0.5)
                        continue
                    data = resp.json()
                    res = (data.get("chart") or {}).get("result") or []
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

                    clean = []
                    for t, o, h, l, c, v in zip(ts, opens, highs, lows, closes, vols):
                        if None in (o, h, l, c):
                            continue
                        if h < l or c <= 0:
                            continue
                        clean.append((float(t), float(o), float(h), float(l), float(c), float(v or 1.0)))

                    if len(clean) < 30:
                        continue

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
                    time.sleep(0.4 * (attempt + 1))
        return None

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
        """Returns (bars_1m, bars_5m) synced to live MT5 XAU/USD Spot price."""
        m1 = self._fetch_yahoo_chart("1m", "1d")
        m5 = self._fetch_yahoo_chart("5m", "5d")
        if m1 is not None and m5 is None:
            m5 = self.resample_1m_to_5m(m1)
        if m1 is None or m5 is None:
            return m1, m5

        offset = self.manual_offset
        if self.spot_sync:
            spot = self._fetch_live_spot()
            if spot is not None:
                fut_last = float(m1["close"][-1])
                diff = spot - fut_last
                if abs(diff) <= 150.0:
                    self._last_basis = diff
                offset = self._last_basis + self.manual_offset

        return self._apply_offset(m1, offset), self._apply_offset(m5, offset)

    @staticmethod
    def resample_1m_to_5m(m1: Dict[str, np.ndarray]) -> Dict[str, np.ndarray]:
        n = len(m1["close"])
        blocks = n // 5
        if blocks < 10:
            return m1
        trim = blocks * 5
        ts = m1["ts"][-trim:].reshape(blocks, 5)[:, -1]
        o = m1["open"][-trim:].reshape(blocks, 5)[:, 0]
        h = m1["high"][-trim:].reshape(blocks, 5).max(axis=1)
        l = m1["low"][-trim:].reshape(blocks, 5).min(axis=1)
        c = m1["close"][-trim:].reshape(blocks, 5)[:, -1]
        v = m1["volume"][-trim:].reshape(blocks, 5).sum(axis=1)
        return {"ts": ts, "open": o, "high": h, "low": l, "close": c, "volume": v}
