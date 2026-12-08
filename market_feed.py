"""Resilient Multi-Timeframe Gold Market Data Feed (1m + 5m)."""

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

    def fetch_mtf(self) -> Tuple[Optional[Dict[str, np.ndarray]], Optional[Dict[str, np.ndarray]]]:
        """Returns (bars_1m, bars_5m). If 5m fails, resamples 1m cleanly."""
        m1 = self._fetch_yahoo_chart("1m", "1d")
        m5 = self._fetch_yahoo_chart("5m", "5d")
        if m1 is not None and m5 is None:
            m5 = self.resample_1m_to_5m(m1)
        return m1, m5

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
