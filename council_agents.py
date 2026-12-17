"""
APEX-DNA v19.0 — المجلس الأعلى للخبراء الـ 16 (16-Expert Autonomous Consensus & Full-Lifecycle Learning)

16 Specialized Bots analyze XAU/USD together in milliseconds, vote on EVERY detail,
and individually LEARN from every closed trade:

[خبراء التحليل والاتجاه — 11 خبيراً]
  1. candle         🕯️ خبير الشموع والسلوك السعري (1m/5m Patterns & Engulfing)
  2. news           📰 خبير الأخبار الاقتصادية (USD Calendar & Volatility Shock Guard)
  3. clock          ⏰ خبير دخول الساعة والجلسات (Hourly Open/Close + 24h Learned Matrix)
  4. orderflow      🏦 خبير الأوامر المالية والسيولة (OB, FVG, VWAP, Volume Delta)
  5. structure      📐 خبير الهيكلة والاتجاه (1m/5m/15m BOS/CHoCH Alignment)
  6. momentum       📊 خبير الزخم والمؤشرات (Bollinger, Stochastic, RSI)
  7. dxy_macro      💵 خبير الدولار (DXY) (Live Inverse Correlation with Gold)
  8. sr_zones       🎯 خبير الدعوم والمقاومات (Swing S/R & Psychological $5 Levels)
  9. divergence     🔀 خبير الدايفرجنس والانعكاس الخفي (RSI/Price Bullish & Bearish Divergence)
 10. volatility     🌊 خبير التقلب والانفجار السعري (Bollinger/Keltner Squeeze & ATR Expansion)
 11. liquidity_trap 🦈 خبير مصائد السيولة والستوب هانت (Equal Highs/Lows Sweeps & Fakeouts)

[خبراء التنفيذ وإدارة الصفقة الحية — 5 خبراء]
 12. reentry_bot    ⚡ خبير التعزيز الذكي (تصويت مسافة التعزيز وتفعيله أو إلغائه وقائياً)
 13. early_cut_bot  ✂️ خبير قطع الخسارة المبكر (الخروج المبكر عند انقلاب المجلس قبل SL)
 14. profit_bot     💰 خبير جني وحجز الأرباح (تحديد TP1/TP2/TP3 وحجز الأرباح الجزئي والمبكر)
 15. secure_bot     🛡️ خبير التأمين والتتبع المتحرك (تحديد SL وتأمين BE+ والستوب المتحرك)
 16. risk_lot_bot   ⚖️ خبير المخاطرة وإدارة الوقت (نسبة المخاطرة المقترحة وتعلّم زمن الإغلاق المثالي)
"""

import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests

BG_TZ = timezone(timedelta(hours=3))

DIRECTIONAL_AGENTS = (
    "candle", "news", "clock", "orderflow", "structure", "momentum",
    "dxy_macro", "sr_zones", "divergence", "volatility", "liquidity_trap",
)
EXECUTION_AGENTS = ("reentry_bot", "early_cut_bot", "profit_bot", "secure_bot", "risk_lot_bot")
ALL_AGENTS = DIRECTIONAL_AGENTS + EXECUTION_AGENTS

AGENT_META = {
    "candle": {"ar": "🕯️ خبير الشموع", "role": "الابتلاع والرفض السعري 1m/5m"},
    "news": {"ar": "📰 خبير الأخبار", "role": "الأخبار الاقتصادية وحماية الانزلاق"},
    "clock": {"ar": "⏰ خبير دخول الساعة", "role": "افتتاح/إغلاق الساعة والساعات الذهبية"},
    "orderflow": {"ar": "🏦 خبير الأوامر المالية", "role": "كتل الأوامر OB وفجوات FVG والسيولة"},
    "structure": {"ar": "📐 خبير الهيكلة والاتجاه", "role": "توافق فريمات 1m/5m/15m وكسر الهيكل"},
    "momentum": {"ar": "📊 خبير الزخم والمؤشرات", "role": "البولنجر والاستوكاستك والـ RSI"},
    "dxy_macro": {"ar": "💵 خبير الدولار (DXY)", "role": "مؤشر الدولار والارتباط العكسي"},
    "sr_zones": {"ar": "🎯 خبير الدعوم والمقاومات", "role": "القمم والقيعان والمستويات النفسية"},
    "divergence": {"ar": "🔀 خبير الدايفرجنس", "role": "الانعكاس الخفي والاختلاف بين السعر والـ RSI"},
    "volatility": {"ar": "🌊 خبير التقلب والانفجار", "role": "ضغط القنوات وتوسع الـ ATR"},
    "liquidity_trap": {"ar": "🦈 خبير مصائد السيولة", "role": "كشف ضرب الستوبات والكسر الكاذب"},
    "reentry_bot": {"ar": "⚡ خبير التعزيز الذكي", "role": "تحديد التعزيز وإلغائه عند الانقلاب"},
    "early_cut_bot": {"ar": "✂️ خبير قطع الخسارة", "role": "الخروج المبكر قبل ضرب SL"},
    "profit_bot": {"ar": "💰 خبير الأرباح والأهداف", "role": "تصويت TP1/2/3 وحجز الأرباح الجزئي"},
    "secure_bot": {"ar": "🛡️ خبير التأمين والتتبع", "role": "تحديد SL والتأمين BE+ والتتبع المتحرك"},
    "risk_lot_bot": {"ar": "⚖️ خبير المخاطرة والوقت", "role": "نسبة المخاطرة والمدة المثالية للصفقة"},
}


def _ema(a: np.ndarray, span: int) -> np.ndarray:
    al = 2.0 / (span + 1.0)
    out = np.empty_like(a, dtype=np.float64)
    out[0] = a[0]
    for i in range(1, len(a)):
        out[i] = al * a[i] + (1.0 - al) * out[i - 1]
    return out


def _rsi_series(c: np.ndarray, period: int = 7) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    ag = _ema(np.where(d > 0, d, 0.0), period)
    al = _ema(np.where(d < 0, -d, 0.0), period)
    return 100.0 - (100.0 / (1.0 + ag / np.maximum(al, 1e-9)))


def _atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    pc = np.roll(c, 1)
    pc[0] = c[0]
    return _ema(np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc))), period)


def _resample_bars(bars: Dict[str, np.ndarray], factor: int) -> Dict[str, np.ndarray]:
    n = len(bars["close"])
    blocks = n // factor
    if blocks < 8:
        return bars
    trim = blocks * factor
    return {
        "ts": bars["ts"][-trim:].reshape(blocks, factor)[:, -1],
        "open": bars["open"][-trim:].reshape(blocks, factor)[:, 0],
        "high": bars["high"][-trim:].reshape(blocks, factor).max(axis=1),
        "low": bars["low"][-trim:].reshape(blocks, factor).min(axis=1),
        "close": bars["close"][-trim:].reshape(blocks, factor)[:, -1],
        "volume": bars["volume"][-trim:].reshape(blocks, factor).sum(axis=1),
    }


class EconomicNewsFeed:
    URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

    def __init__(self) -> None:
        self.events: List[Dict[str, Any]] = []
        self.last_fetch: float = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})

    def refresh_if_needed(self) -> None:
        now = time.time()
        if (now - self.last_fetch) < 1800 and self.events:
            return
        if (now - self.last_fetch) < 120 and not self.events:
            return
        ok = False
        r = None
        try:
            r = self.session.get(self.URL, timeout=5)
        except Exception:
            r = None
        if r is None or r.status_code != 200:
            try:
                tor = {"http": "socks5h://127.0.0.1:9050", "https": "socks5h://127.0.0.1:9050"}
                r = self.session.get(self.URL, proxies=tor, timeout=9)
            except Exception:
                r = None
        try:
            if r is not None and r.status_code == 200:
                parsed = []
                for ev in r.json():
                    ccy = str(ev.get("country", "")).upper()
                    imp = str(ev.get("impact", "")).lower()
                    if ccy not in ("USD", "ALL") or imp not in ("high", "medium"):
                        continue
                    dt_s = str(ev.get("date", "")).strip()
                    if not dt_s:
                        continue
                    try:
                        dt = datetime.fromisoformat(dt_s.replace("Z", "+00:00")).astimezone(timezone.utc)
                        parsed.append({
                            "title": str(ev.get("title", "خبر اقتصادي")),
                            "impact": imp,
                            "ts": dt.timestamp(),
                            "bg_time": dt.astimezone(BG_TZ).strftime("%m-%d %H:%M"),
                        })
                    except Exception:
                        continue
                if parsed:
                    parsed.sort(key=lambda x: x["ts"])
                    self.events = parsed
                    ok = True
        except Exception:
            pass
        self.last_fetch = now if ok else (now - 1680)

    def check_window(self, now_ts: Optional[float] = None) -> Dict[str, Any]:
        self.refresh_if_needed()
        now = now_ts or time.time()
        upcoming, imminent_high, just_released = [], None, None
        for ev in self.events:
            diff_min = (ev["ts"] - now) / 60.0
            if -15.0 <= diff_min <= 240.0:
                upcoming.append({**ev, "in_min": round(diff_min, 1)})
            if ev["impact"] == "high":
                if -5.0 <= diff_min <= 18.0 and imminent_high is None:
                    imminent_high = {**ev, "in_min": round(diff_min, 1)}
                elif -20.0 <= diff_min < -5.0 and just_released is None:
                    just_released = {**ev, "in_min": round(diff_min, 1)}
        return {"imminent_high": imminent_high, "just_released": just_released, "upcoming": upcoming[:5]}


class DXYMacroFeed:
    URL = "https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?interval=5m&range=1d"

    def __init__(self) -> None:
        self.last_fetch: float = 0.0
        self.cached_slope: float = 0.0
        self.cached_px: float = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})

    def get_dxy_signal(self) -> Tuple[float, float]:
        now = time.time()
        if (now - self.last_fetch) < 90:
            return self.cached_slope, self.cached_px
        ok = False
        urls = (
            self.URL,
            "https://query2.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?interval=5m&range=1d",
        )
        tor = {"http": "socks5h://127.0.0.1:9050", "https": "socks5h://127.0.0.1:9050"}
        for u in urls:
            for prx in (None, tor):
                try:
                    r = self.session.get(u, proxies=prx, timeout=4 if prx is None else 8)
                    if r.status_code != 200:
                        continue
                    res = (r.json().get("chart") or {}).get("result") or []
                    if res:
                        closes = [float(x) for x in (((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []) if x is not None]
                        if len(closes) >= 12:
                            arr = np.array(closes[-24:], dtype=np.float64)
                            e_fast, e_slow = _ema(arr, 4)[-1], _ema(arr, 12)[-1]
                            pct = (e_fast - e_slow) / max(e_slow, 1.0) * 1000.0
                            self.cached_slope = float(np.clip(-pct * 0.9, -0.95, 0.95))
                            self.cached_px = round(float(arr[-1]), 3)
                            ok = True
                            break
                except Exception:
                    continue
            if ok:
                break
        self.last_fetch = now if ok else (now - 65)
        return self.cached_slope, self.cached_px


class SupremeCouncil16:
    """16-Expert Autonomous Council: Votes on Entry, Risk%, Levels, Re-entry, Early Cut, Booking, Securing & Hold Time — and learns ALL."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.news_feed = EconomicNewsFeed()
        self.dxy_feed = DXYMacroFeed()
        self.weights: Dict[str, float] = {k: 1.0 for k in ALL_AGENTS}
        self.agent_stats: Dict[str, Dict[str, Any]] = {}
        self.hour_stats: Dict[int, Dict[str, Any]] = {}

        # Learned Full-Lifecycle Parameters (updated automatically after every trade!)
        self.policy: Dict[str, float] = {
            "sl_mult": 1.02,
            "early_be_r": 0.52,
            "be_lock_usd": 0.65,
            "trail_dist_usd": 2.80,
            "tp1_rr": 0.90,
            "tp2_rr": 1.55,
            "tp3_rr": 2.30,
            "tp1_book_pct": 0.50,
            "tp2_book_pct": 0.30,
            "early_book_r": 0.68,
            "reentry_ratio": 0.48,
            "reentry_min_agree": 0.54,
            "reentry_wins": 0.0,
            "reentry_losses": 0.0,
            "reentry_blocked": 0.0,
            "early_cut_r": -0.45,
            "early_cut_flip_pct": 0.70,
            "early_cuts_count": 0.0,
            "early_cuts_saved_r": 0.0,
            "base_risk_pct": 1.00,
            "learned_hold_min": 24.0,
            "secure_saves": 0.0,
            "policy_updates": 0.0,
        }
        self._init_db()
        self._load_state()

    def _c(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db_path, timeout=15)
        c.execute('PRAGMA journal_mode=WAL')
        c.execute('PRAGMA synchronous=NORMAL')
        return c

    def _init_db(self) -> None:
        with self._c() as c:
            c.execute("CREATE TABLE IF NOT EXISTS agent_stats (agent_id TEXT PRIMARY KEY, weight REAL, correct INTEGER, wrong INTEGER, total_r REAL)")
            c.execute("CREATE TABLE IF NOT EXISTS hour_stats (hour_utc INTEGER PRIMARY KEY, trades INTEGER, wins INTEGER, losses INTEGER, total_r REAL)")
            c.execute("CREATE TABLE IF NOT EXISTS securing_policy (k TEXT PRIMARY KEY, v REAL)")

    def _load_state(self) -> None:
        with self._c() as c:
            for aid, wt, cor, wrg, tr in c.execute("SELECT agent_id, weight, correct, wrong, total_r FROM agent_stats").fetchall():
                if aid in ALL_AGENTS:
                    self.weights[aid] = float(wt)
                    self.agent_stats[aid] = {"weight": float(wt), "correct": int(cor), "wrong": int(wrg), "total_r": float(tr)}
            for aid in ALL_AGENTS:
                if aid not in self.agent_stats:
                    self.agent_stats[aid] = {"weight": 1.0, "correct": 0, "wrong": 0, "total_r": 0.0}
                    c.execute("INSERT OR REPLACE INTO agent_stats VALUES (?,?,?,?,?)", (aid, 1.0, 0, 0, 0.0))

            for hr, trd, w, l, tr in c.execute("SELECT hour_utc, trades, wins, losses, total_r FROM hour_stats").fetchall():
                self.hour_stats[int(hr)] = {"trades": int(trd), "wins": int(w), "losses": int(l), "total_r": float(tr)}

            for k, v in c.execute("SELECT k, v FROM securing_policy").fetchall():
                if k in self.policy:
                    self.policy[k] = float(v)
            for k, v in self.policy.items():
                c.execute("INSERT OR IGNORE INTO securing_policy VALUES (?,?)", (k, float(v)))

    def _save_agent(self, aid: str) -> None:
        s = self.agent_stats[aid]
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO agent_stats VALUES (?,?,?,?,?)", (aid, round(s["weight"], 4), s["correct"], s["wrong"], round(s["total_r"], 4)))

    def _save_hour(self, hr: int) -> None:
        s = self.hour_stats[hr]
        with self._c() as c:
            c.execute("INSERT OR REPLACE INTO hour_stats VALUES (?,?,?,?,?)", (hr, s["trades"], s["wins"], s["losses"], round(s["total_r"], 4)))

    def _save_policy(self) -> None:
        with self._c() as c:
            for k, v in self.policy.items():
                c.execute("INSERT OR REPLACE INTO securing_policy VALUES (?,?)", (k, round(float(v), 4)))

    # ==================================================================
    # THE 11 DIRECTIONAL ANALYST EXPERTS
    # ==================================================================
    def _a_candle(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        o, h, l, c = m1["open"], m1["high"], m1["low"], m1["close"]
        o5, h5, l5, c5 = m5["open"], m5["high"], m5["low"], m5["close"]
        score, reasons = 0.0, []
        rng1 = max(h[-1] - l[-1], 0.05)
        body1, prev_b1 = c[-1] - o[-1], c[-2] - o[-2]
        up_w1, lo_w1 = h[-1] - max(o[-1], c[-1]), min(o[-1], c[-1]) - l[-1]

        if body1 > 0 and prev_b1 < 0 and c[-1] >= o[-2] and o[-1] <= c[-2]:
            score += 0.55; reasons.append("ابتلاع شرائي 1m")
        elif body1 < 0 and prev_b1 > 0 and c[-1] <= o[-2] and o[-1] >= c[-2]:
            score -= 0.55; reasons.append("ابتلاع بيعي 1m")

        body5, prev_b5 = c5[-1] - o5[-1], c5[-2] - o5[-2]
        if body5 > 0 and prev_b5 < 0 and c5[-1] >= o5[-2]:
            score += 0.45; reasons.append("ابتلاع صاعد 5m")
        elif body5 < 0 and prev_b5 > 0 and c5[-1] <= o5[-2]:
            score -= 0.45; reasons.append("ابتلاع هابط 5m")

        if lo_w1 > 1.8 * abs(body1) and lo_w1 / rng1 >= 0.50:
            score += 0.45; reasons.append("مطرقة/رفض سفلي")
        elif up_w1 > 1.8 * abs(body1) and up_w1 / rng1 >= 0.50:
            score -= 0.45; reasons.append("نجمة/رفض علوي")

        if c[-1] > o[-1] and c[-2] > o[-2] and c[-3] > o[-3]:
            score += 0.30; reasons.append("3 شموع صاعدة")
        elif c[-1] < o[-1] and c[-2] < o[-2] and c[-3] < o[-3]:
            score -= 0.30; reasons.append("3 شموع هابطة")

        if not reasons:
            score = float(np.tanh((body1 / rng1) * 1.1 + (body5 / max(h5[-1] - l5[-1], 0.1)) * 0.8)) * 0.45
            reasons.append("سلوك شموع صاعد" if score >= 0 else "سلوك شموع هابط")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_news(self, m1: Dict[str, np.ndarray], news_guard: bool) -> Dict[str, Any]:
        cal = self.news_feed.check_window()
        h, l, c = m1["high"], m1["low"], m1["close"]
        med_atr = float(max(np.median(_atr(h, l, c, 14)[-30:]), 0.35))
        spike = float(h[-1] - l[-1]) / med_atr
        imm, rel = cal.get("imminent_high"), cal.get("just_released")

        if imm is not None:
            return {"vote": 0.0, "reason": f"⚠️ خبر قوي ({imm['title']}) خلال {imm['in_min']} د", "veto": news_guard, "news_info": cal}
        if spike >= 3.5:
            ds = 1.0 if c[-1] > c[-2] else -1.0
            return {"vote": ds * 0.25, "reason": f"⚡ قفزة خبرية ({spike:.1f}x)", "veto": news_guard and spike >= 4.4, "news_info": cal}
        if rel is not None:
            v = float(np.clip((c[-1] - c[-6]) / max(med_atr * 3.0, 1.0), -0.85, 0.85))
            return {"vote": v, "reason": f"زخم بعد خبر {rel['title']}", "veto": False, "news_info": cal}
        return {"vote": 0.0, "reason": "أجواء خبرية مستقرة ✅", "veto": False, "news_info": cal}

    def _a_clock(self, m1: Dict[str, np.ndarray]) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        hr, mn = now.hour, now.minute
        c = m1["close"]
        if 7 <= hr < 12: sess, boost = "لندن", 1.15
        elif 12 <= hr < 16: sess, boost = "لندن-نيويورك", 1.25
        elif 16 <= hr < 21: sess, boost = "نيويورك", 1.05
        else: sess, boost = "آسيا", 0.90

        rd = float(np.sign(c[-1] - c[-4])) if abs(c[-1] - c[-4]) > 0.1 else 0.0
        if mn <= 8: phase, vote = "دخول الساعة", rd * 0.55 * min(boost, 1.2)
        elif mn >= 54: phase, vote = "إغلاق الساعة", -rd * 0.22
        else: phase, vote = "منتصف الساعة", rd * 0.30 * boost

        hs = self.hour_stats.get(hr)
        hnote = ""
        if hs and hs["trades"] >= 3:
            wr = hs["wins"] / max(hs["trades"], 1)
            if wr >= 0.60: vote *= 1.25; hnote = f" | ساعة ذهبية ({wr*100:.0f}%)"
            elif wr <= 0.33: vote *= 0.45; hnote = f" | ساعة حذرة ({wr*100:.0f}%)"
        return {"vote": float(np.clip(vote, -1.0, 1.0)), "reason": f"{sess} — {phase}{hnote}", "hour_utc": hr}

    def _a_orderflow(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        o, h, l, c, v = m1["open"], m1["high"], m1["low"], m1["close"], m1["volume"]
        px = float(c[-1])
        a1 = float(max(_atr(h, l, c, 14)[-1], 0.35))
        score, reasons = 0.0, []

        for i in range(-12, -2):
            if l[i + 2] > h[i] + 0.15 and h[i] <= px <= l[i + 2] + a1 * 0.4:
                score += 0.48; reasons.append("فجوة FVG شرائية"); break
            if h[i + 2] < l[i] - 0.15 and h[i + 2] - a1 * 0.4 <= px <= l[i]:
                score -= 0.48; reasons.append("فجوة FVG بيعية"); break

        o5, h5, l5, c5 = m5["open"], m5["high"], m5["low"], m5["close"]
        a5 = float(max(_atr(h5, l5, c5, 10)[-1], 0.5))
        for i in range(-10, -2):
            if c5[i] < o5[i] and (c5[i + 1] - o5[i + 1]) > a5 * 1.1 and l5[i] - 0.5 <= px <= h5[i] + 0.5:
                score += 0.52; reasons.append("كتلة أوامر OB شرائية"); break
            if c5[i] > o5[i] and (o5[i + 1] - c5[i + 1]) > a5 * 1.1 and l5[i] - 0.5 <= px <= h5[i] + 0.5:
                score -= 0.52; reasons.append("كتلة أوامر OB بيعية"); break

        wl = min(60, len(c))
        vwap = float(np.sum(c[-wl:] * v[-wl:]) / max(np.sum(v[-wl:]), 1.0))
        clv = ((c[-5:] - l[-5:]) - (h[-5:] - c[-5:])) / np.maximum(h[-5:] - l[-5:], 0.05)
        vd = float(np.sum(clv * v[-5:]) / max(np.sum(v[-5:]), 1.0))
        score += float(np.clip(vd * 0.55, -0.45, 0.45))
        if abs(vd) >= 0.30: reasons.append("تدفق سيولة شرائي" if vd > 0 else "تدفق سيولة بيعي")
        if not reasons:
            score += 0.22 if px >= vwap else -0.22
            reasons.append("فوق الـ VWAP" if px >= vwap else "تحت الـ VWAP")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_structure(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        c1, c5, h5, l5 = m1["close"], m5["close"], m5["high"], m5["low"]
        c15 = _resample_bars(m5, 3)["close"]
        e1 = 1.0 if _ema(c1, 8)[-1] > _ema(c1, 21)[-1] else -1.0
        e5 = 1.0 if _ema(c5, 8)[-1] > _ema(c5, 21)[-1] else -1.0
        e15 = 1.0 if _ema(c15, 5)[-1] > _ema(c15, 13)[-1] else -1.0
        score, reasons = 0.25 * e1 + 0.40 * e5 + 0.35 * e15, []
        if c5[-1] > float(np.max(h5[-15:-3])): score += 0.35; reasons.append("كسر هيكل صاعد BOS")
        elif c5[-1] < float(np.min(l5[-15:-3])): score -= 0.35; reasons.append("كسر هيكل هابط BOS")
        if e1 == e5 == e15: reasons.append("توافق 1m+5m+15m " + ("صاعد" if e5 > 0 else "هابط"))
        elif not reasons: reasons.append("هيكل صاعد" if score >= 0 else "هيكل هابط")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_momentum(self, m1: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h, l, c = m1["high"], m1["low"], m1["close"]
        px = float(c[-1])
        score, reasons = 0.0, []
        w20 = c[-20:]
        mid, std = float(np.mean(w20)), float(max(np.std(w20), 0.15))
        if px <= mid - 2.0 * std: score += 0.45; reasons.append("حد بولنجر سفلي")
        elif px >= mid + 2.0 * std: score -= 0.45; reasons.append("حد بولنجر علوي")

        ks = []
        for idx in range(-4, 0):
            hh = float(np.max(h[idx - 13 : idx + 1] if idx < -1 else h[-14:]))
            ll = float(np.min(l[idx - 13 : idx + 1] if idx < -1 else l[-14:]))
            ks.append(100.0 * (float(c[idx]) - ll) / max(hh - ll, 0.1))
        kn, kp, dn = ks[-1], ks[-2], float(np.mean(ks[-3:]))
        if kn < 28 and kn > kp and kn >= dn: score += 0.50; reasons.append("تقاطع استوكاستك صاعد")
        elif kn > 72 and kn < kp and kn <= dn: score -= 0.50; reasons.append("تقاطع استوكاستك هابط")
        else: score += 0.25 if kn > dn else -0.25

        rsi = float(_rsi_series(c[-25:], 7)[-1])
        if rsi < 30: score += 0.25; reasons.append(f"تشبع بيعي RSI {rsi:.0f}")
        elif rsi > 70: score -= 0.25; reasons.append(f"تشبع شرائي RSI {rsi:.0f}")
        if not reasons: reasons.append(f"زخم {'شرائي' if score >= 0 else 'بيعي'} (Stoch {kn:.0f})")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_dxy_macro(self) -> Dict[str, Any]:
        bias, dxy_px = self.dxy_feed.get_dxy_signal()
        if dxy_px <= 0:
            return {"vote": 0.0, "reason": "مؤشر الدولار محايد"}
        r = f"هبوط الدولار ({dxy_px}) يدعم الشراء" if bias > 0.15 else (f"صعود الدولار ({dxy_px}) يدعم البيع" if bias < -0.15 else f"الدولار مستقر ({dxy_px})")
        return {"vote": round(bias, 3), "reason": r, "dxy_px": dxy_px}

    def _a_sr_zones(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h5, l5 = m5["high"], m5["low"]
        px = float(m1["close"][-1])
        win = min(40, len(h5))
        res_lvl, sup_lvl = float(np.max(h5[-win:])), float(np.min(l5[-win:]))
        psych_below = float(np.floor(px / 5.0) * 5.0)
        psych_above = psych_below + 5.0
        score, reasons = 0.0, []
        if px - sup_lvl <= 2.2: score += 0.55; reasons.append(f"ارتداد دعم ({sup_lvl:.1f})")
        elif res_lvl - px <= 2.2: score -= 0.55; reasons.append(f"مقاومة ({res_lvl:.1f})")
        if abs(px - psych_below) <= 0.9: score += 0.30; reasons.append(f"نفسي {psych_below:.0f}")
        elif abs(psych_above - px) <= 0.9: score -= 0.30; reasons.append(f"نفسي {psych_above:.0f}")
        if not reasons:
            score = 0.25 if px < 0.5 * (res_lvl + sup_lvl) else -0.25
            reasons.append(f"دعم {sup_lvl:.1f} / مقاومة {res_lvl:.1f}")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2]), "support": round(sup_lvl, 2), "resistance": round(res_lvl, 2)}

    def _a_divergence(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        """Expert 9: Detects Regular & Hidden RSI/Price Divergence on 1m & 5m."""
        c1 = m1["close"]
        if len(c1) < 25:
            return {"vote": 0.0, "reason": "بيانات غير كافية"}
        r1 = _rsi_series(c1[-30:], 7)
        p_early_lo, p_late_lo = float(np.min(c1[-20:-8])), float(np.min(c1[-8:]))
        r_early_lo, r_late_lo = float(np.min(r1[-20:-8])), float(np.min(r1[-8:]))
        p_early_hi, p_late_hi = float(np.max(c1[-20:-8])), float(np.max(c1[-8:]))
        r_early_hi, r_late_hi = float(np.max(r1[-20:-8])), float(np.max(r1[-8:]))

        score, reason = 0.0, "لا يوجد دايفرجنس واضح"
        if p_late_lo < p_early_lo and r_late_lo > r_early_lo + 4.0:
            score, reason = 0.70, "دايفرجنس شرائي إيجابي (RSI)"
        elif p_late_hi > p_early_hi and r_late_hi < r_early_hi - 4.0:
            score, reason = -0.70, "دايفرجنس بيعي سلبي (RSI)"
        elif p_late_lo > p_early_lo and r_late_lo < r_early_lo - 4.0:
            score, reason = 0.45, "دايفرجنس خفي استمراري صاعد"
        elif p_late_hi < p_early_hi and r_late_hi > r_early_hi + 4.0:
            score, reason = -0.45, "دايفرجنس خفي استمراري هابط"
        else:
            slope = (r1[-1] - r1[-5]) / 30.0
            score = float(np.clip(slope, -0.35, 0.35))
            reason = "انحراف زخم صاعد" if score >= 0 else "انحراف زخم هابط"
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": reason}

    def _a_volatility(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        """Expert 10: Detects Bollinger/Keltner Squeeze & Directional Volatility Expansion."""
        h, l, c = m1["high"], m1["low"], m1["close"]
        atr1 = _atr(h, l, c, 14)
        cur_atr = float(max(atr1[-1], 0.30))
        med_atr = float(max(np.median(atr1[-30:]), 0.30))
        exp_ratio = cur_atr / med_atr

        w20 = c[-20:]
        bb_std = float(np.std(w20))
        in_squeeze = (2.0 * bb_std) < (1.35 * cur_atr)
        dir_move = float(c[-1] - c[-4]) / max(cur_atr, 0.35)

        if in_squeeze and abs(dir_move) >= 0.45:
            vote = float(np.clip(dir_move * 0.65, -0.85, 0.85))
            reason = f"انفجار من ضغط سعري ({'صاعد' if vote > 0 else 'هابط'})"
        elif exp_ratio >= 1.25:
            vote = float(np.clip(dir_move * 0.55, -0.80, 0.80))
            reason = f"توسع تقلب نشط ({exp_ratio:.1f}x ATR)"
        else:
            vote = float(np.clip(dir_move * 0.25, -0.40, 0.40))
            reason = "تقلب طبيعي مستقر"
        return {"vote": vote, "reason": reason, "exp_ratio": round(exp_ratio, 2)}

    def _a_liquidity_trap(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        """Expert 11: Detects Stop-Hunts, Equal Highs/Lows Sweeps & Fakeouts."""
        o, h, l, c = m1["open"], m1["high"], m1["low"], m1["close"]
        prev_hi = float(np.max(h[-18:-2]))
        prev_lo = float(np.min(l[-18:-2]))
        recent_hi = float(np.max(h[-2:]))
        recent_lo = float(np.min(l[-2:]))

        score, reason = 0.0, "لا توجد مصيدة سيولة حالياً"
        if recent_lo < prev_lo - 0.15 and c[-1] > prev_lo + 0.10:
            score, reason = 0.78, "🦈 سحب سيولة القيعان (Stop Hunt شرائي)"
        elif recent_hi > prev_hi + 0.15 and c[-1] < prev_hi - 0.10:
            score, reason = -0.78, "🦈 سحب سيولة القمم (Stop Hunt بيعي)"
        else:
            # Check wick rejection on 5m
            rng5 = max(m5["high"][-1] - m5["low"][-1], 0.1)
            lo_w5 = min(m5["open"][-1], m5["close"][-1]) - m5["low"][-1]
            up_w5 = m5["high"][-1] - max(m5["open"][-1], m5["close"][-1])
            if lo_w5 / rng5 >= 0.48:
                score, reason = 0.45, "امتصاص سيولة سفلي (5m)"
            elif up_w5 / rng5 >= 0.48:
                score, reason = -0.45, "امتصاص سيولة علوي (5m)"
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": reason}

    # ==================================================================
    # FULL 16-EXPERT DELIBERATION + RISK RECOMMENDATION
    # ==================================================================
    def deliberate(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray], news_guard: bool = True) -> Dict[str, Any]:
        t0 = time.perf_counter()
        reports = {
            "candle": self._a_candle(m1, m5),
            "news": self._a_news(m1, news_guard),
            "clock": self._a_clock(m1),
            "orderflow": self._a_orderflow(m1, m5),
            "structure": self._a_structure(m1, m5),
            "momentum": self._a_momentum(m1),
            "dxy_macro": self._a_dxy_macro(),
            "sr_zones": self._a_sr_zones(m1, m5),
            "divergence": self._a_divergence(m1, m5),
            "volatility": self._a_volatility(m1, m5),
            "liquidity_trap": self._a_liquidity_trap(m1, m5),
        }

        w_buy, w_sell, buy_n, sell_n = 0.0, 0.0, 0, 0
        for aid in DIRECTIONAL_AGENTS:
            v = float(reports[aid]["vote"])
            w = float(self.weights.get(aid, 1.0))
            if v >= 0.08:
                w_buy += w * abs(v); buy_n += 1
            elif v <= -0.08:
                w_sell += w * abs(v); sell_n += 1

        tot_w = w_buy + w_sell
        active_n = buy_n + sell_n
        if tot_w < 1e-6 or active_n == 0:
            side, score, agree_pct, agree_n = None, 0.0, 0.0, 0
        elif w_buy >= w_sell:
            side = "BUY"; agree_pct = round(100.0 * w_buy / tot_w, 1); score = round((w_buy - w_sell) / tot_w, 4); agree_n = buy_n
        else:
            side = "SELL"; agree_pct = round(100.0 * w_sell / tot_w, 1); score = round(-(w_sell - w_buy) / tot_w, 4); agree_n = sell_n

        # Risk & Time Expert computes adaptive risk % based on consensus strength & volatility
        p = self.policy
        exp_r = float(reports["volatility"].get("exp_ratio", 1.0))
        risk_pct = round(float(np.clip(p["base_risk_pct"] * (0.75 + 0.55 * (agree_pct / 100.0)) / max(exp_r, 0.9), 0.5, 2.0)), 2)

        reports["reentry_bot"] = {"vote": 0.0, "reason": f"تعزيز عند {int(p['reentry_ratio']*100)}% SL (شرط ≥{int(p['reentry_min_agree']*100)}%)"}
        reports["early_cut_bot"] = {"vote": 0.0, "reason": f"قطع مبكر عند {p['early_cut_r']:.2f}R (انقلاب ≥{int(p['early_cut_flip_pct']*100)}%)"}
        reports["profit_bot"] = {"vote": 0.0, "reason": f"أهداف {p['tp1_rr']:.2f}/{p['tp2_rr']:.2f}/{p['tp3_rr']:.2f}R | حجز {int(p['tp1_book_pct']*100)}%"}
        reports["secure_bot"] = {"vote": 0.0, "reason": f"تأمين BE+ عند +{p['early_be_r']:.2f}R (+${p['be_lock_usd']:.2f}) | تتبع ${p['trail_dist_usd']:.2f}"}
        reports["risk_lot_bot"] = {"vote": 0.0, "reason": f"مخاطرة مقترحة {risk_pct}% | أقصى مدة {int(p['learned_hold_min'])} د"}

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        if reports["news"].get("veto"):
            return {
                "veto": True, "veto_reason": reports["news"]["reason"],
                "side": None, "score": 0.0, "agree_pct": 0.0, "agree_count": 0, "active_voters": 0,
                "reports": reports, "summary_lines": [f"{AGENT_META['news']['ar']}: {reports['news']['reason']}"],
                "policy": dict(self.policy), "hour_utc": reports["clock"]["hour_utc"], "session_code": ("ASIA" if reports["clock"]["hour_utc"] < 7 else ("LONDON" if reports["clock"]["hour_utc"] < 12 else ("OVERLAP" if reports["clock"]["hour_utc"] < 16 else "NY"))), "risk_pct": risk_pct, "elapsed_ms": elapsed_ms,
            }

        # 1) Live Spread Guard (reads latest Bid/Ask spread from MarketFeed telemetry)
        live_spread = 0.0
        max_spread = max(1.15, float(os.getenv("MAX_SPREAD_USD", "1.15")))
        try:
            _tp = Path.home() / "Trading_bot_777/data/live_telemetry.json"
            if _tp.exists():
                _td = json.loads(_tp.read_text(encoding="utf-8"))
                if (time.time() - float(_td.get("ts", 0))) < 45.0:
                    live_spread = float(_td.get("spread_usd", 0.0))
        except Exception:
            live_spread = 0.0

        if live_spread > max_spread:
            sp_msg = f"🚫 اتساع السبريد الحي (${live_spread:.2f} > ${max_spread:.2f}) — انتظار السيولة"
            return {
                "veto": True, "veto_reason": sp_msg,
                "side": None, "score": 0.0, "agree_pct": 0.0, "agree_count": 0, "active_voters": 0,
                "reports": reports, "summary_lines": [sp_msg],
                "policy": dict(self.policy), "hour_utc": reports["clock"]["hour_utc"],
                "risk_pct": risk_pct, "elapsed_ms": elapsed_ms,
            }

        # 2) H1 Macro Trend Alignment Filter (resampled from 5m bars, zero extra RAM/API)
        h1_bias = "NEUTRAL"
        h1_note = ""
        try:
            h1_bars = _resample_bars(m5, 12)
            c_h1 = h1_bars["close"]
            if len(c_h1) >= 12:
                e8_h1 = float(_ema(c_h1, 8)[-1])
                e21_h1 = float(_ema(c_h1, 21)[-1])
                if e8_h1 > e21_h1 and float(c_h1[-1]) >= e21_h1:
                    h1_bias = "BUY"
                elif e8_h1 < e21_h1 and float(c_h1[-1]) <= e21_h1:
                    h1_bias = "SELL"
        except Exception:
            h1_bias = "NEUTRAL"

        raw_agree_pct = agree_pct
        if side in ("BUY", "SELL") and h1_bias in ("BUY", "SELL"):
            if side == h1_bias:
                agree_pct = round(min(99.5, agree_pct + 2.0), 1)
                h1_note = f"📐 فريم الساعة (H1): متوافق ({'صاعد' if h1_bias == 'BUY' else 'هابط'}) +2% ✅"
            else:
                agree_pct = round(max(0.0, agree_pct - 2.5), 1)
                h1_note = f"⚠️ فريم الساعة (H1): معاكس ({'صاعد' if h1_bias == 'BUY' else 'هابط'}) — تعديل -2.5%"

        summary_lines = []
        if h1_note:
            summary_lines.append(h1_note)
        for aid in DIRECTIONAL_AGENTS:
            rep = reports[aid]
            v = float(rep["vote"])
            ic = "🟢" if v >= 0.08 else ("🔴" if v <= -0.08 else "⚪")
            summary_lines.append(f"{ic} {AGENT_META[aid]['ar']}: {rep['reason']}")

        return {
            "veto": False, "veto_reason": "", "side": side, "score": score,
            "agree_pct": agree_pct, "raw_agree_pct": locals().get("raw_agree_pct", agree_pct), "agree_count": agree_n, "active_voters": active_n,
            "reports": reports, "summary_lines": summary_lines,
            "policy": dict(self.policy), "hour_utc": reports["clock"]["hour_utc"],
            "sr_zones": reports["sr_zones"], "risk_pct": risk_pct,
            "h1_bias": h1_bias, "live_spread": live_spread, "elapsed_ms": elapsed_ms,
        }

    def record_autopsy(self, trade_side: str, outcome_kind: str, council_votes: Dict[str, float]) -> str:
        p = self.policy
        trade_dir = 1.0 if trade_side == "BUY" else -1.0
        if outcome_kind == "TIGHT_SL":
            p["sl_mult"] = float(np.clip(p.get("sl_mult", 0.92) + 0.02, 0.75, 1.05))
            sb = self.agent_stats["secure_bot"]
            sb["weight"] = float(np.clip(sb["weight"] + 0.04, 0.40, 2.50))
            self.weights["secure_bot"] = sb["weight"]
            self._save_agent("secure_bot")
            self._save_policy()
            return f"توسيع معامل الستوب إلى {p['sl_mult']:.2f}x (ضرب ستوب ضيق ثم ارتد للهدف)"
        for aid in DIRECTIONAL_AGENTS:
            v = float((council_votes or {}).get(aid, 0.0))
            if (v * trade_dir) >= 0.25:
                s = self.agent_stats[aid]
                s["weight"] = float(np.clip(s["weight"] - 0.03, 0.65, 1.60))
                self.weights[aid] = s["weight"]
                self._save_agent(aid)
        return "تأكيد خطأ الاتجاه وتخفيض وزن الخبراء المندفعين" 

    def vote_trade_levels(
        self, side: str, px: float, eff_atr: float, genome_sl: float, genome_tp: Tuple[float, float, float], council: Dict[str, Any]
    ) -> Dict[str, float]:
        p = self.policy
        sr = council.get("sr_zones") or {}
        min_sl = float(os.getenv("MIN_SL_USD", "4.5"))
        max_sl = float(os.getenv("MAX_SL_USD", "8.2"))
        sgn = 1.0 if side == "BUY" else -1.0

        sl_a = eff_atr * p["sl_mult"]
        sl_b = eff_atr * genome_sl
        if side == "BUY" and sr.get("support"):
            sl_c = max(min_sl, min((px - float(sr["support"])) + 1.4, max_sl))
        elif side == "SELL" and sr.get("resistance"):
            sl_c = max(min_sl, min((float(sr["resistance"]) - px) + 1.4, max_sl))
        else:
            sl_c = sl_a

        w_sec, w_sr, w_str = self.weights.get("secure_bot", 1.0), self.weights.get("sr_zones", 1.0), self.weights.get("structure", 1.0)
        sld = float(np.clip((w_sec * sl_a + w_str * sl_b + w_sr * sl_c) / max(w_sec + w_str + w_sr, 1e-6), min_sl, max_sl))
        red = float(np.clip(sld * p["reentry_ratio"], 2.0, sld * 0.60))

        w_pr = self.weights.get("profit_bot", 1.0)
        tp1_rr = (w_pr * p["tp1_rr"] + w_str * max(genome_tp[0], 1.35)) / max(w_pr + w_str, 1e-6)
        tp2_rr = (w_pr * p["tp2_rr"] + w_str * max(genome_tp[1], 1.40)) / max(w_pr + w_str, 1e-6)
        tp3_rr = (w_pr * p["tp3_rr"] + w_str * max(genome_tp[2], 2.05)) / max(w_pr + w_str, 1e-6)

        tp1_d = max(sld * tp1_rr, 4.0)
        tp2_d = max(sld * tp2_rr, tp1_d + 3.0)
        tp3_d = max(sld * tp3_rr, tp2_d + 3.8)

        return {
            "entry": round(px, 2),
            "reentry": round(px - sgn * red, 2),
            "sl": round(px - sgn * sld, 2),
            "tp1": round(px + sgn * tp1_d, 2),
            "tp2": round(px + sgn * tp2_d, 2),
            "tp3": round(px + sgn * tp3_d, 2),
        }

    def evaluate_live_management(self, trade: Dict[str, Any], cur_price: float, council: Dict[str, Any]) -> Dict[str, Any]:
        p = self.policy
        ib = trade["side"] == "BUY"
        rk = max(float(trade["risk"]), 1.0)
        cur_r = ((cur_price - trade["entry"]) / rk) if ib else ((trade["entry"] - cur_price) / rk)

        c_side = council.get("side")
        c_pct = float(council.get("agree_pct", 0.0)) / 100.0
        opp_dir = (c_side is not None and c_side != trade["side"])

        allow_reentry = True
        reentry_reason = "توافق المجلس على التعزيز"
        if opp_dir and c_pct >= (1.0 - p["reentry_min_agree"] + 0.24):
            allow_reentry = False
            reentry_reason = f"إلغاء التعزيز (انقلاب {int(c_pct*100)}% من الخبراء عكس الصفقة)"

        early_cut = False
        cut_reason = ""
        if (not trade.get("tp1_hit")) and cur_r <= p["early_cut_r"] and opp_dir and c_pct >= p["early_cut_flip_pct"]:
            early_cut = True
            cut_reason = f"انقلاب {int(c_pct*100)}% من الخبراء الـ 16 عند {cur_r:+.2f}R — قطع خسارة مبكر"

        dynamic_book = False
        book_reason = ""
        if (not trade.get("tp1_hit")) and cur_r >= p["early_book_r"] and opp_dir and c_pct >= 0.66:
            dynamic_book = True
            book_reason = f"رصد ضعف زخم ({int(c_pct*100)}% انعكاس) عند +{cur_r:.2f}R — حجز أرباح مبكر"

        dynamic_secure = (not trade.get("secured_be")) and cur_r >= p["early_be_r"]

        return {
            "cur_r": round(cur_r, 3), "allow_reentry": allow_reentry, "reentry_reason": reentry_reason,
            "early_cut": early_cut, "cut_reason": cut_reason,
            "dynamic_book": dynamic_book, "book_reason": book_reason, "dynamic_secure": dynamic_secure,
        }

    def learn_from_trade(
        self, trade_side: str, pnl_r: float, close_stage: str, max_fav_r: float,
        secured_be: bool, reentry_hit: bool, tp1_hit: bool, tp2_hit: bool,
        council_votes: Dict[str, float], hour_utc: int, hold_sec: float = 0.0, is_live: bool = True
    ) -> Dict[str, Any]:
        wt = 1.0 if is_live else 0.45
        is_win, is_loss = pnl_r > 0.05, pnl_r < -0.05
        trade_dir = 1.0 if trade_side == "BUY" else -1.0
        p = self.policy
        lessons = []
        updated = 0

        # 1) Update all 11 Directional Experts
        for aid in DIRECTIONAL_AGENTS:
            v = float((council_votes or {}).get(aid, 0.0))
            if abs(v) < 0.08:
                continue
            s = self.agent_stats[aid]
            aligned = (v * trade_dir) > 0
            if (aligned and is_win) or ((not aligned) and is_loss):
                s["correct"] += 1; s["weight"] = float(np.clip(s["weight"] + 0.05 * wt, 0.65, 1.60))
            elif (aligned and is_loss) or ((not aligned) and is_win):
                s["wrong"] += 1; s["weight"] = float(np.clip(s["weight"] - 0.05 * wt, 0.65, 1.60))
            if aligned: s["total_r"] = round(s["total_r"] + pnl_r * wt, 4)
            self.weights[aid] = s["weight"]; self._save_agent(aid); updated += 1

        # 2) Learn Re-entry Specialist
        if reentry_hit:
            rb = self.agent_stats["reentry_bot"]
            if is_win or pnl_r >= 0.0:
                rb["correct"] += 1; rb["weight"] = float(np.clip(rb["weight"] + 0.06 * wt, 0.4, 2.5))
                p["reentry_wins"] += 1.0; p["reentry_ratio"] = float(np.clip(p["reentry_ratio"] - 0.01 * wt, 0.36, 0.62))
                lessons.append("نجاح التعزيز")
            else:
                rb["wrong"] += 1; rb["weight"] = float(np.clip(rb["weight"] - 0.06 * wt, 0.4, 2.5))
                p["reentry_losses"] += 1.0; p["reentry_ratio"] = float(np.clip(p["reentry_ratio"] + 0.02 * wt, 0.36, 0.62))
                p["reentry_min_agree"] = float(np.clip(p["reentry_min_agree"] + 0.02 * wt, 0.45, 0.80))
                lessons.append(f"تعديل مسافة التعزيز إلى {int(p['reentry_ratio']*100)}%")
            rb["total_r"] = round(rb["total_r"] + pnl_r * wt, 4)
            self.weights["reentry_bot"] = rb["weight"]; self._save_agent("reentry_bot"); updated += 1

        # 3) Learn Early Loss Cut Specialist
        ec = self.agent_stats["early_cut_bot"]
        if close_stage == "EARLY_LOSS_CUT":
            saved = max(0.0, 1.0 + pnl_r)
            ec["correct"] += 1; ec["weight"] = float(np.clip(ec["weight"] + 0.06 * wt, 0.4, 2.5))
            ec["total_r"] = round(ec["total_r"] + saved * wt, 4)
            p["early_cuts_count"] += 1.0; p["early_cuts_saved_r"] = round(p["early_cuts_saved_r"] + saved, 3)
            self.weights["early_cut_bot"] = ec["weight"]; self._save_agent("early_cut_bot")
            lessons.append(f"توفير +{saved:.2f}R بالقطع المبكر"); updated += 1
        elif close_stage == "SL_HIT" and not secured_be:
            p["early_cut_flip_pct"] = float(np.clip(p["early_cut_flip_pct"] - 0.015 * wt, 0.62, 0.84))
            p["sl_mult"] = float(np.clip(p["sl_mult"] + 0.015 * wt, 0.75, 1.05))

        # 4) Learn Secure & Trailing Specialist
        sb = self.agent_stats["secure_bot"]
        if close_stage == "SL_HIT" and max_fav_r >= 0.40 and not secured_be:
            sb["wrong"] += 1; p["early_be_r"] = float(np.clip(p["early_be_r"] - 0.03 * wt, 0.35, 0.78))
            lessons.append(f"تبكير التأمين إلى +{p['early_be_r']:.2f}R")
        elif close_stage in ("BE_HIT", "TRAIL_HIT") and pnl_r >= 0.0:
            sb["correct"] += 1; sb["weight"] = float(np.clip(sb["weight"] + 0.05 * wt, 0.4, 2.5))
            sb["total_r"] = round(sb["total_r"] + pnl_r * wt, 4)
            p["secure_saves"] += 1.0; p["be_lock_usd"] = float(np.clip(p["be_lock_usd"] + 0.04 * wt, 0.40, 1.50))
            lessons.append(f"التأمين حمى +{pnl_r:.2f}R")
        self.weights["secure_bot"] = sb["weight"]; self._save_agent("secure_bot"); updated += 1

        # 5) Learn Profit Booking & Target Specialist
        pb = self.agent_stats["profit_bot"]
        if close_stage in ("TP3_HIT", "TRAIL_HIT") or tp2_hit:
            pb["correct"] += 1; pb["weight"] = float(np.clip(pb["weight"] + 0.05 * wt, 0.4, 2.5))
            pb["total_r"] = round(pb["total_r"] + pnl_r * wt, 4)
            p["tp2_rr"] = float(np.clip(p["tp2_rr"] + 0.03 * wt, 1.25, 2.25))
            p["tp1_book_pct"] = float(np.clip(p["tp1_book_pct"] - 0.015 * wt, 0.38, 0.65))
        elif close_stage == "SL_HIT" and max_fav_r >= 0.55 and not tp1_hit:
            pb["wrong"] += 1; p["tp1_rr"] = float(np.clip(p["tp1_rr"] - 0.03 * wt, 0.72, 1.25))
            p["tp1_book_pct"] = float(np.clip(p["tp1_book_pct"] + 0.02 * wt, 0.38, 0.65))
            lessons.append(f"تقريب TP1 إلى {p['tp1_rr']:.2f}R")
        self.weights["profit_bot"] = pb["weight"]; self._save_agent("profit_bot"); updated += 1

        # 6) Learn Risk & Hold-Time Specialist (risk_lot_bot)
        rl = self.agent_stats["risk_lot_bot"]
        if close_stage == "TIME_EXIT":
            if is_win:
                rl["correct"] += 1; rl["weight"] = float(np.clip(rl["weight"] + 0.04 * wt, 0.4, 2.5))
            else:
                rl["wrong"] += 1; p["learned_hold_min"] = float(np.clip(p["learned_hold_min"] - 1.0 * wt, 16.0, 35.0))
                lessons.append(f"تقليص وقت الانتظار إلى {int(p['learned_hold_min'])} د")
        elif is_win:
            rl["correct"] += 1; rl["total_r"] = round(rl["total_r"] + pnl_r * wt, 4)
            p["base_risk_pct"] = float(np.clip(p["base_risk_pct"] + 0.02 * wt, 0.6, 1.5))
        elif is_loss:
            rl["wrong"] += 1; p["base_risk_pct"] = float(np.clip(p["base_risk_pct"] - 0.03 * wt, 0.6, 1.5))
        self.weights["risk_lot_bot"] = rl["weight"]; self._save_agent("risk_lot_bot"); updated += 1

        # 7) Hourly Matrix
        hr = int(hour_utc) % 24
        hs = self.hour_stats.setdefault(hr, {"trades": 0, "wins": 0, "losses": 0, "total_r": 0.0})
        hs["trades"] += 1
        if is_win: hs["wins"] += 1
        elif is_loss: hs["losses"] += 1
        hs["total_r"] = round(hs["total_r"] + pnl_r, 4)
        self._save_hour(hr)

        p["policy_updates"] += 1.0
        self._save_policy()
        return {"agents_updated": updated, "hour_utc": hr, "lessons": " | ".join(lessons[:3]) if lessons else "تحديث أوزان الـ 16 خبيراً"}

    def council_dashboard_text(self) -> str:
        lines = []
        for aid, s in sorted(self.agent_stats.items(), key=lambda kv: kv[1]["weight"], reverse=True):
            tot = s["correct"] + s["wrong"]
            acc = (100.0 * s["correct"] / tot) if tot > 0 else 50.0
            lines.append(f"• <b>{AGENT_META[aid]['ar']}</b>: <code>{s['weight']:.2f}x</code> | دقة <b>{acc:.0f}%</b> ({s['correct']}/{tot}) | <code>{s['total_r']:+.2f}R</code>")
        p = self.policy
        pol_txt = (
            f"• <b>التأمين (BE+):</b> عند <code>+{p['early_be_r']:.2f}R</code> بربح <code>+${p['be_lock_usd']:.2f}</code> | تتبع <code>${p['trail_dist_usd']:.2f}</code>\n"
            f"• <b>حجز الأرباح:</b> <code>{int(p['tp1_book_pct']*100)}%</code> عند TP1 (<code>{p['tp1_rr']:.2f}R</code>) | <code>{int(p['tp2_book_pct']*100)}%</code> عند TP2\n"
            f"• <b>التعزيز الذكي:</b> مسافة <code>{int(p['reentry_ratio']*100)}%</code> SL | إلغاءات وقائية: <code>{int(p['reentry_blocked'])}</code>\n"
            f"• <b>قطع الخسارة المبكر:</b> عند <code>{p['early_cut_r']:.2f}R</code> (انقلاب ≥<code>{int(p['early_cut_flip_pct']*100)}%</code>) | موفّر: <code>+{p['early_cuts_saved_r']:.2f}R</code>\n"
            f"• <b>المخاطرة والوقت:</b> أساسي <code>{p['base_risk_pct']:.2f}%</code> | مدة الصفقة: <code>{int(p['learned_hold_min'])} د</code> | تحديثات: <code>{int(p['policy_updates'])}</code>"
        )
        return (
            "🏛️ <b>المجلس الأعلى للخبراء الـ 16 — الأوزان والدقة الحية</b>\n<blockquote>"
            + "\n".join(lines)
            + "</blockquote>\n\n🧠 <b>السياسة الشاملة المتعلَّمة تلقائياً:</b>\n<blockquote>"
            + pol_txt
            + "</blockquote>"
        )

    def news_clock_dashboard_text(self) -> str:
        cal = self.news_feed.check_window()
        up = cal.get("upcoming") or []
        news_lines = [f"• {'🔴' if e['impact']=='high' else '🟠'} <code>{e['bg_time']}</code> — {e['title']} (بعد {e['in_min']} د)" for e in up] if up else ["• لا توجد أخبار USD عالية الخطورة خلال الساعات الأربع القادمة ✅"]
        ranked_h = sorted([(hr, s) for hr, s in self.hour_stats.items() if s["trades"] > 0], key=lambda kv: (kv[1]["total_r"], kv[1]["wins"] / max(kv[1]["trades"], 1)), reverse=True)
        hr_lines = [f"• الساعة <code>{(hr+3)%24:02d}:00</code> بغداد: صفقات <code>{s['trades']}</code> | نجاح <b>{100.0*s['wins']/max(s['trades'],1):.0f}%</b> | صافي <b>{s['total_r']:+.2f}R</b>" for hr, s in ranked_h[:6]] if ranked_h else ["• جاري تجميع إحصائيات ساعات الدخول تلقائياً..."]
        _, dxy_px = self.dxy_feed.get_dxy_signal()
        return (
            "📰 <b>تقرير الأخبار الاقتصادية (USD / XAU)</b>\n<blockquote>" + "\n".join(news_lines)
            + f"</blockquote>\n💵 <b>مؤشر الدولار الحي (DXY):</b> <code>{dxy_px if dxy_px > 0 else 'قيد التحديث'}</code>\n\n⏰ <b>أفضل ساعات التداول التي تعلّمها البوت:</b>\n<blockquote>"
            + "\n".join(hr_lines) + "</blockquote>"
        )

# [APEX_AI_MANAGER_START]
def _patch_supreme_council_ai():
    _orig_init = SupremeCouncil16.__init__

    def _ai_init(self, db_path, *args, **kwargs):
        _orig_init(self, db_path, *args, **kwargs)
        extra_defaults = {
            "early_book_pct": 0.40,
            "early_book_flip_pct": 0.64,
            "retrace_min_r": 0.62,
            "retrace_giveback_r": 0.24,
            "ai_book_count": 0.0,
            "be_whipsaws": 0.0,
        }
        try:
            with self._c() as c:
                saved = dict(c.execute("SELECT k, v FROM securing_policy").fetchall())
                for k, v in extra_defaults.items():
                    if k in saved:
                        self.policy[k] = float(saved[k])
                    else:
                        self.policy.setdefault(k, float(v))
                        c.execute("INSERT OR IGNORE INTO securing_policy VALUES (?,?)", (k, float(v)))
                c.commit()
        except Exception:
            for k, v in extra_defaults.items():
                self.policy.setdefault(k, float(v))

    def _ai_evaluate_live_management(self, trade, cur_price, council):
        p = self.policy
        ib = trade["side"] == "BUY"
        rk = max(float(trade.get("risk", 1.0)), 1.0)
        entry = float(trade["entry"])
        cur_r = ((cur_price - entry) / rk) if ib else ((entry - cur_price) / rk)
        max_fav_r = max(float(trade.get("max_fav_r", 0.0)), cur_r)
        giveback_r = max(0.0, max_fav_r - cur_r)

        c_side = council.get("side")
        c_pct = float(council.get("agree_pct", 0.0)) / 100.0
        same_dir = (c_side is not None and c_side == trade["side"])
        opp_dir = (c_side is not None and c_side != trade["side"])

        allow_reentry = True
        reentry_reason = "توافق المجلس على التعزيز"
        if opp_dir and c_pct >= (1.0 - p.get("reentry_min_agree", 0.54) + 0.24):
            allow_reentry = False
            reentry_reason = f"إلغاء التعزيز (انقلاب {int(c_pct*100)}% عكس الصفقة)"

        early_cut = False
        cut_reason = ""
        if (not trade.get("tp1_hit")) and cur_r <= p.get("early_cut_r", -0.45) and opp_dir and c_pct >= p.get("early_cut_flip_pct", 0.70):
            early_cut = True
            cut_reason = f"انقلاب {int(c_pct*100)}% عند {cur_r:+.2f}R — قطع خسارة مبكر"

        base_be_r = float(p.get("early_be_r", 0.52))
        if same_dir and c_pct >= 0.72:
            eff_be_r = max(0.72, min(0.92, base_be_r * 1.15))
        elif opp_dir and c_pct >= 0.58:
            eff_be_r = max(0.32, base_be_r * 0.75)
        else:
            eff_be_r = base_be_r

        lock_usd = float(p.get("be_lock_usd", 0.65))
        cand_be = round(entry + lock_usd, 2) if ib else round(entry - lock_usd, 2)
        if (ib and cur_price <= cand_be + 0.35) or ((not ib) and cur_price >= cand_be - 0.35):
            cand_be = round(entry + 0.20, 2) if ib else round(entry - 0.20, 2)

        dynamic_secure = False
        secure_reason = ""
        if (not trade.get("secured_be")) and cur_r >= eff_be_r:
            dynamic_secure = True
            if opp_dir and c_pct >= 0.58:
                secure_reason = f"تأمين ذكي مبكر (انعكاس {int(c_pct*100)}%)"
            else:
                secure_reason = f"تأمين ذكي عند +{cur_r:.2f}R"

        base_book_r = float(p.get("early_book_r", 0.68))
        flip_thr = float(p.get("early_book_flip_pct", 0.64))
        ret_min_r = float(p.get("retrace_min_r", 0.62))
        ret_gb_r = float(p.get("retrace_giveback_r", 0.24))
        base_book_pct = float(p.get("early_book_pct", 0.40))

        dynamic_book = False
        book_reason = ""
        book_pct = base_book_pct
        if (not trade.get("tp1_hit")) and (not trade.get("dyn_booked")) and float(trade.get("rem", 1.0)) > 0.30:
            if cur_r >= base_book_r and opp_dir and c_pct >= flip_thr:
                dynamic_book = True
                book_pct = float(np.clip(base_book_pct + (c_pct - flip_thr) * 0.45, 0.25, 0.65))
                book_reason = f"حجز ذكي (انقلاب {int(c_pct*100)}%)"
            elif max_fav_r >= ret_min_r and giveback_r >= ret_gb_r and cur_r >= 0.32 and (not (same_dir and c_pct >= 0.78)):
                dynamic_book = True
                book_pct = float(np.clip(base_book_pct + 0.05, 0.25, 0.65))
                book_reason = "حجز ذكي (ارتداد من القمة)"
            elif cur_r >= max(base_book_r + 0.14, 0.78) and (c_side is None or opp_dir):
                dynamic_book = True
                book_pct = float(np.clip(base_book_pct, 0.25, 0.60))
                book_reason = "حجز ذكي (تباطؤ الزخم)"

        base_trail = float(p.get("trail_dist_usd", 2.80))
        if same_dir and c_pct >= 0.75:
            ai_trail_dist = round(min(4.80, base_trail * 1.12), 2)
        elif opp_dir and c_pct >= 0.62:
            ai_trail_dist = round(max(1.50, base_trail * 0.78), 2)
        else:
            ai_trail_dist = round(base_trail, 2)

        return {
            "cur_r": round(cur_r, 3),
            "allow_reentry": allow_reentry,
            "reentry_reason": reentry_reason,
            "early_cut": early_cut,
            "cut_reason": cut_reason,
            "dynamic_book": dynamic_book,
            "book_reason": book_reason,
            "book_pct": round(book_pct, 2),
            "dynamic_secure": dynamic_secure,
            "secure_reason": secure_reason,
            "be_price": cand_be,
            "ai_trail_dist": ai_trail_dist,
        }

    _orig_learn = SupremeCouncil16.learn_from_trade

    def _ai_learn_from_trade(
        self, trade_side, pnl_r, close_stage, max_fav_r,
        secured_be, reentry_hit, tp1_hit, tp2_hit,
        council_votes, hour_utc, hold_sec=0.0, is_live=True
    ):
        res = _orig_learn(
            self, trade_side, pnl_r, close_stage, max_fav_r,
            secured_be, reentry_hit, tp1_hit, tp2_hit,
            council_votes, hour_utc, hold_sec=hold_sec, is_live=is_live,
        )
        wt = 1.0 if is_live else 0.45
        p = self.policy
        ai_lessons = []

        p.setdefault("early_book_pct", 0.40)
        p.setdefault("early_book_flip_pct", 0.64)
        p.setdefault("retrace_min_r", 0.62)
        p.setdefault("retrace_giveback_r", 0.24)
        p.setdefault("ai_book_count", 0.0)
        p.setdefault("be_whipsaws", 0.0)

        if close_stage == "BE_HIT" and hold_sec < 240 and max_fav_r < 0.72 and not tp1_hit:
            p["be_whipsaws"] = p.get("be_whipsaws", 0.0) + 1.0
            p["early_be_r"] = float(np.clip(p["early_be_r"] + 0.02 * wt, 0.72, 0.92))
            p["be_lock_usd"] = float(np.clip(p["be_lock_usd"] - 0.03 * wt, 0.35, 1.50))
            ai_lessons.append(f"موازنة التأمين إلى +{p['early_be_r']:.2f}R")

        evap = ((close_stage in ("SL_HIT", "TIME_EXIT") and max_fav_r >= 0.52) or (close_stage == "BE_HIT" and max_fav_r >= 0.65))
        if evap and pnl_r < 0.18 and not tp1_hit:
            p["early_book_r"] = float(np.clip(p["early_book_r"] - 0.025 * wt, 0.42, 0.90))
            p["retrace_min_r"] = float(np.clip(p["retrace_min_r"] - 0.02 * wt, 0.45, 0.95))
            p["retrace_giveback_r"] = float(np.clip(p["retrace_giveback_r"] - 0.015 * wt, 0.16, 0.42))
            p["early_book_flip_pct"] = float(np.clip(p["early_book_flip_pct"] - 0.015 * wt, 0.54, 0.78))
            p["early_book_pct"] = float(np.clip(p["early_book_pct"] + 0.02 * wt, 0.25, 0.62))
            ai_lessons.append(f"تطوير الحجز: {int(p['early_book_pct']*100)}% عند +{p['early_book_r']:.2f}R")

        elif close_stage == "TP3_HIT" or (close_stage == "TRAIL_HIT" and pnl_r >= 1.35):
            p["early_book_r"] = float(np.clip(p["early_book_r"] + 0.015 * wt, 0.42, 0.90))
            p["retrace_giveback_r"] = float(np.clip(p["retrace_giveback_r"] + 0.01 * wt, 0.16, 0.42))
            p["early_book_pct"] = float(np.clip(p["early_book_pct"] - 0.01 * wt, 0.25, 0.62))
            p["tp2_book_pct"] = float(np.clip(p["tp2_book_pct"] - 0.01 * wt, 0.20, 0.45))

        if close_stage == "TRAIL_HIT":
            giveback_ratio = (max_fav_r - pnl_r) / max(max_fav_r, 0.5)
            if giveback_ratio > 0.42:
                p["trail_dist_usd"] = float(np.clip(p["trail_dist_usd"] - 0.12 * wt, 1.60, 4.50))
                ai_lessons.append(f"تشديد التتبع إلى ${p['trail_dist_usd']:.2f}")
            elif tp1_hit and (not tp2_hit) and hold_sec < 300:
                p["trail_dist_usd"] = float(np.clip(p["trail_dist_usd"] + 0.10 * wt, 1.60, 4.50))
                ai_lessons.append(f"توسيع التتبع إلى ${p['trail_dist_usd']:.2f}")

        if ai_lessons:
            self._save_policy()
            old_l = res.get("lessons", "")
            res["lessons"] = " | ".join(([old_l] if old_l and "تحديث أوزان" not in old_l else []) + ai_lessons)[:180]
        return res

    _orig_dash = SupremeCouncil16.council_dashboard_text

    def _ai_dash(self):
        base = _orig_dash(self)
        p = self.policy
        extra = (
            f"\n• <b>الحجز الذكي المتعلَّم:</b> <code>{int(p.get('early_book_pct',0.4)*100)}%</code> "
            f"عند <code>+{p.get('early_book_r',0.68):.2f}R</code> (انعكاس ≥<code>{int(p.get('early_book_flip_pct',0.64)*100)}%</code> "
            f"| ارتداد <code>{p.get('retrace_giveback_r',0.24):.2f}R</code>)"
        )
        if base.endswith("</blockquote>"):
            return base[:-13] + extra + "</blockquote>"
        return base + extra

    SupremeCouncil16.__init__ = _ai_init
    SupremeCouncil16.evaluate_live_management = _ai_evaluate_live_management
    SupremeCouncil16.learn_from_trade = _ai_learn_from_trade
    SupremeCouncil16.council_dashboard_text = _ai_dash

_patch_supreme_council_ai()
# [APEX_AI_MANAGER_END]

# [APEX_VIP_SHIELD_START]
def _install_vip_profit_shield():
    _prev_init = SupremeCouncil16.__init__

    def _vip_init(self, db_path, *args, **kwargs):
        _prev_init(self, db_path, *args, **kwargs)
        defaults = {
            "vip_quick_profit_usd": 2.00,
            "vip_guard_peak_usd": 2.80,
            "vip_guard_floor_usd": 1.10,
            "split_add_bank_usd": 1.60,
            "split_entry_be_usd": 0.30,
            "reentry_profit_usd": 0.70,
            "split_flip_pct": 0.56,
            "vip_saves": 0.0,
        }
        try:
            with self._c() as c:
                saved = dict(c.execute("SELECT k, v FROM securing_policy").fetchall())
                for k, v in defaults.items():
                    if k in saved:
                        self.policy[k] = float(saved[k])
                    else:
                        self.policy.setdefault(k, float(v))
                        c.execute("INSERT OR IGNORE INTO securing_policy VALUES (?,?)", (k, float(v)))
                c.commit()
        except Exception:
            for k, v in defaults.items():
                self.policy.setdefault(k, float(v))

    _prev_eval = SupremeCouncil16.evaluate_live_management

    def _vip_eval(self, trade, cur_price, council):
        res = _prev_eval(self, trade, cur_price, council)
        p = self.policy
        ib = trade["side"] == "BUY"
        c_side = council.get("side")
        c_pct = float(council.get("agree_pct", 0.0)) / 100.0
        same_dir = (c_side is not None and c_side == trade["side"])
        opp_dir = (c_side is not None and c_side != trade["side"])

        orig_e = float(trade.get("orig_entry") or trade["entry"])
        add_px = float(trade.get("reentry_px") or trade.get("reentry") or orig_e)
        leg1_mv = (cur_price - orig_e) if ib else (orig_e - cur_price)
        leg2_mv = (cur_price - add_px) if ib else (add_px - cur_price)
        avg_mv = (cur_price - float(trade["entry"])) if ib else (float(trade["entry"]) - cur_price)

        prev_peak = float(trade.get("max_fav_usd", 0.0))
        if avg_mv > prev_peak:
            trade["max_fav_usd"] = round(avg_mv, 3)
        peak_usd = float(trade.get("max_fav_usd", avg_mv))

        if trade.get("reentry_hit"):
            prev_p2 = float(trade.get("leg2_max_usd", 0.0))
            if leg2_mv > prev_p2:
                trade["leg2_max_usd"] = round(leg2_mv, 3)
            leg2_peak = float(trade.get("leg2_max_usd", leg2_mv))
            leg2_giveback = max(0.0, leg2_peak - leg2_mv)
        else:
            leg2_peak, leg2_giveback = 0.0, 0.0

        qp_thr = float(p.get("vip_quick_profit_usd", 2.00))
        gp_thr = float(p.get("vip_guard_peak_usd", 2.80))
        gf_thr = float(p.get("vip_guard_floor_usd", 1.10))
        flip_thr = float(p.get("split_flip_pct", 0.56))
        add_bank_thr = float(p.get("split_add_bank_usd", 1.60))
        entry_be_thr = float(p.get("split_entry_be_usd", 0.30))
        rp_thr = float(p.get("reentry_profit_usd", 0.70))

        vip_action = ""
        vip_sl = None
        vip_hint = "hold"

        # 1) الدخول + التعزيز مفتوحان معاً
        if trade.get("reentry_hit") and trade.get("leg1_open", True) and trade.get("leg2_open", True) and (not trade.get("tp1_hit")):
            if leg1_mv >= entry_be_thr and leg2_mv >= 1.60 and (not (same_dir and c_pct >= 0.80)):
                vip_action = "CLOSE_ENTRY_KEEP_ADD"
                lock_a = max(0.45, min(leg2_mv * 0.45, 2.00))
                vip_sl = round(add_px + lock_a, 2) if ib else round(add_px - lock_a, 2)
            elif avg_mv >= rp_thr:
                if opp_dir and c_pct >= max(flip_thr + 0.06, 0.62):
                    vip_action = "EXIT_ALL_REENTRY_PROFIT"
                    vip_sl = round(cur_price, 2)
                elif not trade.get("reentry_profit_alerted"):
                    vip_action = "REENTRY_PROFIT"
                    vip_sl = round(float(trade["entry"]) + 0.30, 2) if ib else round(float(trade["entry"]) - 0.30, 2)
                    vip_hint = "exit" if (opp_dir and c_pct >= 0.52) else "hold"
            elif leg2_mv >= add_bank_thr and leg1_mv < -0.50 and (
                (opp_dir and c_pct >= flip_thr)
                or (leg2_peak >= add_bank_thr + 0.70 and leg2_giveback >= 0.80)
                or (c_side is None and leg2_mv >= add_bank_thr + 0.90)
            ):
                vip_action = "CLOSE_ADD_KEEP_ENTRY"
                vip_sl = float(trade["sl"])

        # 2) الصفقة الأساسية (أو بعد فصل عقد) — درع أرباح VIP لمنع تحول الربح لخسارة
        elif not trade.get("tp1_hit"):
            eff_qp = qp_thr * 0.85 if (opp_dir and c_pct >= 0.55) else qp_thr
            if (not trade.get("quick_profit_alerted")) and (not trade.get("secured_be")) and avg_mv >= eff_qp:
                vip_action = "QUICK_PROFIT"
                vip_sl = round(float(trade["entry"]) + 0.30, 2) if ib else round(float(trade["entry"]) - 0.30, 2)
                vip_hint = "exit" if (opp_dir and c_pct >= 0.55) else "hold"
            elif trade.get("secured_be") and peak_usd >= gp_thr and avg_mv >= gf_thr and (peak_usd - avg_mv) >= 1.30 and opp_dir and c_pct >= 0.60:
                vip_action = "PROFIT_GUARD_EXIT"
                vip_sl = round(cur_price, 2)

        res["vip_action"] = vip_action
        res["vip_sl"] = vip_sl
        res["vip_hint"] = vip_hint
        res["leg1_mv"] = round(leg1_mv, 3)
        res["leg2_mv"] = round(leg2_mv, 3)
        return res

    _prev_learn = SupremeCouncil16.learn_from_trade

    def _vip_learn(
        self, trade_side, pnl_r, close_stage, max_fav_r,
        secured_be, reentry_hit, tp1_hit, tp2_hit,
        council_votes, hour_utc, hold_sec=0.0, is_live=True
    ):
        res = _prev_learn(
            self, trade_side, pnl_r, close_stage, max_fav_r,
            secured_be, reentry_hit, tp1_hit, tp2_hit,
            council_votes, hour_utc, hold_sec=hold_sec, is_live=is_live,
        )
        wt = 1.0 if is_live else 0.45
        p = self.policy
        for k, v in (
            ("vip_quick_profit_usd", 2.00), ("vip_guard_peak_usd", 2.80), ("vip_guard_floor_usd", 1.10),
            ("split_add_bank_usd", 1.60), ("split_entry_be_usd", 0.30), ("reentry_profit_usd", 0.70),
            ("split_flip_pct", 0.56), ("vip_saves", 0.0),
        ):
            p.setdefault(k, v)

        changed = False
        if close_stage == "SL_HIT" and max_fav_r >= 0.22:
            p["vip_quick_profit_usd"] = float(np.clip(p["vip_quick_profit_usd"] - 0.12 * wt, 1.30, 3.00))
            p["reentry_profit_usd"] = float(np.clip(p["reentry_profit_usd"] - 0.06 * wt, 0.45, 1.50))
            p["split_add_bank_usd"] = float(np.clip(p["split_add_bank_usd"] - 0.10 * wt, 1.10, 2.80))
            p["split_flip_pct"] = float(np.clip(p["split_flip_pct"] - 0.015 * wt, 0.48, 0.70))
            changed = True
        elif close_stage == "BE_HIT" and hold_sec < 180 and (not tp1_hit):
            p["vip_quick_profit_usd"] = float(np.clip(p["vip_quick_profit_usd"] + 0.08 * wt, 1.30, 3.00))
            p["vip_saves"] = p.get("vip_saves", 0.0) + 1.0
            changed = True
        elif close_stage in ("PROFIT_GUARD_EXIT", "REENTRY_PROFIT_EXIT", "TP3_HIT") or pnl_r >= 0.75:
            p["vip_saves"] = p.get("vip_saves", 0.0) + 1.0
            if close_stage == "TP3_HIT":
                p["vip_guard_peak_usd"] = float(np.clip(p["vip_guard_peak_usd"] + 0.10 * wt, 2.20, 4.20))
            changed = True

        if changed:
            self._save_policy()
        return res

    SupremeCouncil16.__init__ = _vip_init
    SupremeCouncil16.evaluate_live_management = _vip_eval
    SupremeCouncil16.learn_from_trade = _vip_learn

_install_vip_profit_shield()
# [APEX_VIP_SHIELD_END]

# [APEX_UPGRADE_V30]

# [APEX_UPGRADE_V31_DAY1]

# [APEX_UPGRADE_V36_ELITE]
def _v36_install_council_elite():
    if getattr(SupremeCouncil16.deliberate, "_v36_wrapped", False):
        return
    _orig_delib = SupremeCouncil16.deliberate

    def _v36_deliberate(self, m1, m5, *args, **kwargs):
        res = _orig_delib(self, m1, m5, *args, **kwargs)
        try:
            if not isinstance(res, dict) or res.get("veto"):
                return res
            side = res.get("side")
            if side not in ("BUY", "SELL"):
                return res
            agree_pct = float(res.get("agree_pct", 0.0))
            reports = res.get("reports") or {}
            notes = []
            try:
                c1, h1, l1 = m1["close"], m1["high"], m1["low"]
                if len(c1) >= 15:
                    a1 = float(max(np.mean(h1[-14:] - l1[-14:]), 0.45))
                    imp3 = float(c1[-1] - c1[-4]) / a1
                    if (side == "BUY" and imp3 > 1.85) or (side == "SELL" and imp3 < -1.85):
                        agree_pct -= 2.0
                        notes.append("⚠️ تمدد سعري مفاجئ (-2%)")
            except Exception:
                pass
            try:
                o_l, h_l, l_l, c_l = float(m1["open"][-1]), float(m1["high"][-1]), float(m1["low"][-1]), float(m1["close"][-1])
                body = max(abs(c_l - o_l), 0.08)
                up_w = h_l - max(o_l, c_l)
                dn_w = min(o_l, c_l) - l_l
                trap_v = float(reports.get("liquidity_trap", {}).get("vote", 0.0))
                if side == "BUY":
                    if dn_w >= body * 1.6 and trap_v >= 0.25:
                        agree_pct += 3.5
                        notes.append("🦈 تأكيد ذيل سيولة صاعد (+3.5%)")
                    elif up_w >= body * 1.8 and c_l < o_l:
                        agree_pct -= 1.5
                        notes.append("⚠️ رفض علوي قوي (-1.5%)")
                else:
                    if up_w >= body * 1.6 and trap_v <= -0.25:
                        agree_pct += 3.5
                        notes.append("🦈 تأكيد ذيل سيولة هابط (+3.5%)")
                    elif dn_w >= body * 1.8 and c_l > o_l:
                        agree_pct -= 1.5
                        notes.append("⚠️ رفض سفلي قوي (-1.5%)")
            except Exception:
                pass
            try:
                hr = int(res.get("hour_utc", datetime.now(timezone.utc).hour))
                hs = (getattr(self, "hour_stats", None) or {}).get(hr)
                if hs and int(hs.get("trades", 0)) >= 5:
                    wr = float(hs.get("wins", 0)) / max(int(hs["trades"]), 1)
                    if wr < 0.28 and float(hs.get("total_r", 0.0)) < -1.0:
                        agree_pct -= 2.5
                        notes.append(f"🚫 ساعة عالية الخطورة ({wr*100:.0f}% | -2.5%)")
            except Exception:
                pass
            agree_pct = round(float(np.clip(agree_pct, 0.0, 99.5)), 1)
            try:
                p = self.policy
                today_code = float(datetime.now(timezone.utc).strftime("%Y%m%d"))
                if float(p.get("daily_r_day", 0.0)) != today_code:
                    p["daily_r_day"] = today_code
                    p["daily_live_r"] = 0.0
                if float(p.get("daily_live_r", 0.0)) <= -6.0:
                    h1_b = str(res.get("h1_bias") or "NEUTRAL")
                    res["risk_pct"] = 0.35
                    if agree_pct < 70.0 and (h1_b in ("BUY", "SELL") and h1_b != side):
                        agree_pct = round(max(0.0, agree_pct - 4.0), 1)
                        notes.append("🧯 وضع حماية التراجع اليومي (-3.5R)")
            except Exception:
                pass
            res["agree_pct"] = agree_pct
            if notes and isinstance(res.get("summary_lines"), list):
                res["summary_lines"] = notes + res["summary_lines"]
        except Exception:
            pass
        return res

    _v36_deliberate._v36_wrapped = True
    SupremeCouncil16.deliberate = _v36_deliberate

_v36_install_council_elite()

# [APEX_UPGRADE_V37_SMART_PROFIT_LOCK]
def _v37_install_smart_profit_lock():
    if not hasattr(SupremeCouncil16, "evaluate_live_management"):
        return
    if getattr(SupremeCouncil16.evaluate_live_management, "_v37_plock_wrapped", False):
        return
    _orig_elm = SupremeCouncil16.evaluate_live_management

    def _v37_smart_lock_usd(mv_usd: float, peak_usd: float, is_trailing: bool = False) -> float:
        if peak_usd >= 7.0:
            tgt = max(4.20, peak_usd * 0.60)
        elif peak_usd >= 5.0:
            tgt = max(2.50, peak_usd * 0.50)
        elif peak_usd >= 3.5:
            tgt = max(1.20, peak_usd * 0.35)
        elif peak_usd >= 2.5:
            tgt = max(0.75, peak_usd * 0.30)
        else:
            tgt = 0.50
        buf = 1.60 if is_trailing else 1.40
        if mv_usd > (buf + 0.45):
            cap = mv_usd - buf
        else:
            cap = max(0.35, mv_usd - 0.60)
        return round(max(0.35, min(tgt, cap)), 2)

    def _v37_evaluate_live_management(self, *args, **kwargs):
        res = _orig_elm(self, *args, **kwargs)
        try:
            if not isinstance(res, dict):
                return res
            trade = kwargs.get("trade") if "trade" in kwargs else (args[0] if len(args) > 0 and isinstance(args[0], dict) else None)
            cur_price = kwargs.get("cur_price") if "cur_price" in kwargs else (args[1] if len(args) > 1 and isinstance(args[1], (int, float)) else None)
            if not trade or cur_price is None:
                return res
            side = str(trade.get("side") or "").upper()
            entry = float(trade.get("entry") or 0.0)
            cp = float(cur_price)
            if side not in ("BUY", "SELL") or entry <= 0.0 or cp <= 0.0:
                return res
            ib = (side == "BUY")
            mv_usd = (cp - entry) if ib else (entry - cp)
            if mv_usd <= 0.65:
                return res
            rk = max(float(trade.get("risk") or 0.0), 1.0)
            prev_peak = float(trade.get("v37_peak_usd") or 0.0)
            mf_usd = float(trade.get("max_fav_r") or 0.0) * rk
            peak_usd = max(mv_usd, prev_peak, mf_usd)
            trade["v37_peak_usd"] = round(peak_usd, 3)
            vip_act = str(res.get("vip_action") or "")
            if vip_act in ("PROFIT_GUARD_EXIT", "EXIT_ALL_REENTRY_PROFIT"):
                return res
            is_sec_event = bool(res.get("dynamic_secure")) or (vip_act == "QUICK_PROFIT")
            lock_u = _v37_smart_lock_usd(mv_usd, peak_usd, is_trailing=(not is_sec_event))
            smart_sl = round(entry + lock_u, 2) if ib else round(entry - lock_u, 2)
            if is_sec_event:
                updated_any = False
                for k, v in list(res.items()):
                    kl = str(k).lower()
                    if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 500.0 and ("sl" in kl or "be" in kl):
                        better = max(float(v), smart_sl) if ib else min(float(v), smart_sl)
                        res[k] = round(better, 2)
                        updated_any = True
                if vip_act == "QUICK_PROFIT" and (not updated_any or not res.get("vip_sl")):
                    res["vip_sl"] = smart_sl
            elif trade.get("secured_be") and peak_usd >= 3.5:
                cur_sl = float(trade.get("sl") or 0.0)
                if cur_sl > 0.0:
                    imp = (smart_sl - cur_sl) if ib else (cur_sl - smart_sl)
                    if imp >= 0.50:
                        trade["sl"] = smart_sl
        except Exception:
            pass
        return res

    _v37_evaluate_live_management._v37_plock_wrapped = True
    SupremeCouncil16.evaluate_live_management = _v37_evaluate_live_management

_v37_install_smart_profit_lock()

# [APEX_UPGRADE_V38_OMEGA]
try:
    import apex_omega_core as _omega38_mod
    _omega38_mod.attach_council(SupremeCouncil16)
except Exception as _omega38_err:
    print(f"[OMEGA_HOOK_WARN:council_agents.py] {_omega38_err}", flush=True)

# [APEX_UPGRADE_V40_DM_ALERTS]
try:
    import apex_v40_alerts as _v40_mod
    _v40_mod.attach_council_v40(SupremeCouncil16)
except Exception as _v40_err:
    print(f"[V40_HOOK_WARN:council_agents.py] {_v40_err}", flush=True)

# [APEX_MASTER_V45_CONSENSUS]
def _v45_install_consensus_guard():
    if getattr(SupremeCouncil16, "_v45_cons_patched", False):
        return
    if hasattr(SupremeCouncil16, "deliberate"):
        _v45_orig_delib = SupremeCouncil16.deliberate
        def _v45_delib(self, m1, m5, *args, **kwargs):
            res = _v45_orig_delib(self, m1, m5, *args, **kwargs)
            try:
                if not isinstance(res, dict) or res.get("veto"):
                    return res
                side = res.get("side")
                if side not in ("BUY", "SELL"):
                    return res
                cur_ag = float(res.get("agree_pct") or 0.0)
                raw_ag = float(res.get("raw_agree_pct") or 0.0)
                if raw_ag >= 55.0:
                    floor_ag = round(max(0.0, raw_ag - 3.0), 1)
                    if cur_ag < floor_ag:
                        cur_ag = floor_ag
                if 69.5 <= cur_ag < 70.0:
                    cur_ag = 70.0
                res["agree_pct"] = round(min(cur_ag, 99.5), 1)
            except Exception:
                pass
            return res
        SupremeCouncil16.deliberate = _v45_delib
    SupremeCouncil16._v45_cons_patched = True

_v45_install_consensus_guard()

# [APEX_V47_QUANT_BOOST]
def _v47_wilder_rsi_c(c: np.ndarray, period: int = 7) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 50.0, dtype=np.float64)
    d = np.diff(c)
    g = np.where(d > 0, d, 0.0)
    l = np.where(d < 0, -d, 0.0)
    ag = np.zeros(n, dtype=np.float64)
    al = np.zeros(n, dtype=np.float64)
    ag[period] = float(np.mean(g[:period]))
    al[period] = float(np.mean(l[:period]))
    for i in range(period + 1, n):
        ag[i] = (ag[i - 1] * (period - 1) + g[i - 1]) / period
        al[i] = (al[i - 1] * (period - 1) + l[i - 1]) / period
    rs = ag / np.maximum(al, 1e-9)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi[:period] = 50.0
    return rsi


def _v47_wilder_atr_c(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(c)
    if n < period + 1:
        return np.full(n, 0.35, dtype=np.float64)
    pc = np.empty(n, dtype=np.float64)
    pc[0] = c[0]
    pc[1:] = c[:-1]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.zeros(n, dtype=np.float64)
    out[period] = float(np.mean(tr[1:period + 1]))
    for i in range(period + 1, n):
        out[i] = (out[i - 1] * (period - 1) + tr[i]) / period
    out[:period] = out[period] if period < n else 0.35
    return out


_rsi_series = _v47_wilder_rsi_c
_atr = _v47_wilder_atr_c


def _v47_install_council_quant():
    if getattr(SupremeCouncil16, "_v47_quant_patched", False):
        return

    # 1) Clean Candle-Clarity Boost (+1.5%) when 1m & 5m strong bodies align with consensus
    if hasattr(SupremeCouncil16, "deliberate"):
        _orig_d47 = SupremeCouncil16.deliberate
        def _v47_delib(self, m1, m5, *args, **kwargs):
            res = _orig_d47(self, m1, m5, *args, **kwargs)
            try:
                if isinstance(res, dict) and (not res.get("veto")) and res.get("side") in ("BUY", "SELL"):
                    ag = float(res.get("agree_pct") or 0.0)
                    if ag >= 58.0 and m1 is not None and m5 is not None:
                        sgn = 1.0 if res["side"] == "BUY" else -1.0
                        b1 = float(m1["close"][-1] - m1["open"][-1])
                        r1 = max(float(m1["high"][-1] - m1["low"][-1]), 0.15)
                        b5 = float(m5["close"][-1] - m5["open"][-1])
                        r5 = max(float(m5["high"][-1] - m5["low"][-1]), 0.25)
                        if (b1 * sgn) / r1 >= 0.55 and (b5 * sgn) / r5 >= 0.45:
                            res["agree_pct"] = round(min(99.5, ag + 1.5), 1)
                            if isinstance(res.get("summary_lines"), list):
                                res["summary_lines"] = ["⚡ وضوح زخم شمعتي 1m+5m (+1.5%)"] + res["summary_lines"]
            except Exception:
                pass
            return res
        SupremeCouncil16.deliberate = _v47_delib

    # 2) Volatility-Adaptive SL/TP & Spread-Aware Buffer in vote_trade_levels
    if hasattr(SupremeCouncil16, "vote_trade_levels"):
        _orig_vl47 = SupremeCouncil16.vote_trade_levels
        def _v47_vote_levels(self, side, px, eff_atr, genome_sl, genome_tp, council, *args, **kwargs):
            lvls = _orig_vl47(self, side, px, eff_atr, genome_sl, genome_tp, council, *args, **kwargs)
            try:
                if not isinstance(lvls, dict) or side not in ("BUY", "SELL"):
                    return lvls
                sgn = 1.0 if side == "BUY" else -1.0
                entry = float(lvls["entry"])
                sld = abs(entry - float(lvls["sl"]))
                tp1_d = abs(float(lvls["tp1"]) - entry)
                tp2_d = abs(float(lvls["tp2"]) - entry)
                tp3_d = abs(float(lvls["tp3"]) - entry)
                red = abs(entry - float(lvls["reentry"]))

                min_sl = float(os.getenv("MIN_SL_USD", "4.5"))
                max_sl = float(os.getenv("MAX_SL_USD", "8.2"))
                exp_r = float(((council or {}).get("reports") or {}).get("volatility", {}).get("exp_ratio", 1.0))
                sp_buf = min(0.45, max(0.0, float((council or {}).get("live_spread") or 0.0) * 0.5))

                if exp_r >= 1.35:
                    sld = float(np.clip(sld * 1.08 + sp_buf, min_sl, max_sl))
                    tp1_d = max(tp1_d + sp_buf, 4.0)
                    tp2_d = max(tp2_d * 1.10, tp1_d + 3.0)
                    tp3_d = max(tp3_d * 1.10, tp2_d + 3.8)
                elif exp_r <= 0.85:
                    sld = float(np.clip(sld + sp_buf * 0.5, min_sl, max_sl))
                    tp1_d = max(tp1_d * 0.92 + sp_buf, 3.8)
                    tp2_d = max(tp2_d, tp1_d + 2.8)
                    tp3_d = max(tp3_d, tp2_d + 3.5)
                else:
                    sld = float(np.clip(sld + sp_buf * 0.5, min_sl, max_sl))
                    tp1_d = max(tp1_d + sp_buf * 0.5, 4.0)
                    tp2_d = max(tp2_d, tp1_d + 3.0)
                    tp3_d = max(tp3_d, tp2_d + 3.8)

                red = float(np.clip(red, 2.0, sld * 0.58))
                lvls["sl"] = round(entry - sgn * sld, 2)
                lvls["reentry"] = round(entry - sgn * red, 2)
                lvls["tp1"] = round(entry + sgn * tp1_d, 2)
                lvls["tp2"] = round(entry + sgn * tp2_d, 2)
                lvls["tp3"] = round(entry + sgn * tp3_d, 2)
            except Exception:
                pass
            return lvls
        SupremeCouncil16.vote_trade_levels = _v47_vote_levels

    SupremeCouncil16._v47_quant_patched = True


_v47_install_council_quant()

# === APEX_EXPERT_17_AI_JUDGE_START ===
try:
    import ai_candle_judge as _apex_ai17
    if "SupremeCouncil16" in globals():
        _apex_ai17.install_expert_17(SupremeCouncil16)
except Exception:
    pass
# === APEX_EXPERT_17_AI_JUDGE_END ===

# === APEX_RAM_DIET_START ===
try:
    import apex_ram_diet as _apex_diet
    _apex_diet.start_ram_diet("main")
except Exception:
    pass
# === APEX_RAM_DIET_END ===

# === APEX_RR_GUARD_START ===
try:
    import apex_rr_guard as _apex_rr_guard
    if "SupremeCouncil16" in globals():
        _apex_rr_guard.install_rr_guard(SupremeCouncil16)
except Exception as _rrg_err:
    print(f"[RR-GUARD] init warning: {_rrg_err}", flush=True)
# === APEX_RR_GUARD_END ===

# === VIBE_GOLD_EDGE_HOOK_V1 ===
def _install_vibe_gold_edge():
    import functools
    try:
        import vibe_gold_edge as _vge
    except Exception as _e:
        print(f"[VIBE-EDGE] load skipped: {_e}")
        return
    cls = globals().get("SupremeCouncil16")
    if cls is None:
        return
    def _is_candle_seq(obj):
        if obj is None:
            return False
        if hasattr(obj, "iloc") and hasattr(obj, "columns"):
            return True
        if isinstance(obj, (list, tuple)) and len(obj) >= 10:
            first = obj[0]
            if isinstance(first, dict) and any(k in first for k in ("close", "c", "Close")):
                return True
            if isinstance(first, (list, tuple)) and len(first) >= 4:
                return True
        return False
    def _extract_m1_m5(args, kwargs):
        m1 = kwargs.get("m1") or kwargs.get("df_m1") or kwargs.get("candles_m1")
        m5 = kwargs.get("m5") or kwargs.get("df_m5") or kwargs.get("candles_m5")
        if m1 is None and m5 is None:
            for k in ("snap", "snapshot", "market", "data"):
                val = kwargs.get(k)
                if isinstance(val, dict):
                    m1 = m1 or val.get("m1") or val.get("df_m1") or val.get("candles_m1")
                    m5 = m5 or val.get("m5") or val.get("df_m5") or val.get("candles_m5")
        if m1 is None or m5 is None:
            seqs = [a for a in args[1:] if _is_candle_seq(a)]
            if len(seqs) >= 2:
                m1 = m1 if m1 is not None else seqs[0]
                m5 = m5 if m5 is not None else seqs[1]
            elif len(seqs) == 1:
                m5 = m5 if m5 is not None else seqs[0]
        return m1, m5
    def _apply_vibe_result(res, m1, m5):
        if not isinstance(res, dict):
            return res
        if _vge.is_halted():
            for k in ("side", "direction", "action", "decision", "signal"):
                if k in res and str(res[k]).upper() in ("BUY", "SELL", "LONG", "SHORT"):
                    res[k] = "HOLD"
            for k in ("approved", "allow", "can_trade"):
                if k in res:
                    res[k] = False
            res["vibe_edge"] = {"halted": True, "reason": "GLOBAL_HALT_ACTIVE"}
            return res
        side, side_key = None, None
        for k in ("side", "direction", "action", "decision", "signal"):
            v = res.get(k)
            if v and str(v).upper() in ("BUY", "SELL", "LONG", "SHORT"):
                side, side_key = str(v).upper(), k
                break
        if not side:
            return res
        ev = _vge.evaluate_gold_edge(m1=m1, m5=m5, intended_side=side)
        res["vibe_edge"] = {"score": ev["score"], "aligned": ev["aligned_score"], "conf_delta": ev["conf_delta"], "veto": ev["veto"], "hv_pct": ev.get("hv_pct"), "regime": ev.get("regime"), "vwap": ev.get("vwap"), "poc": ev.get("poc"), "sl_scale": ev["sl_scale"], "tp_scale": ev["tp_scale"], "reason": ev["reason"]}
        conf_key = next((ck for ck in ("confidence", "consensus", "score", "conf", "final_score") if ck in res and isinstance(res[ck], (int, float))), None)
        if conf_key is not None and ev["conf_delta"] != 0.0:
            old_c = float(res[conf_key])
            is_unit = 0.0 <= old_c <= 1.0
            delta = (ev["conf_delta"] / 100.0) if is_unit else ev["conf_delta"]
            new_c = old_c + delta
            res[conf_key] = round(max(0.0, min(1.0, new_c)), 4) if is_unit else round(max(0.0, min(99.0, new_c)), 2)
        if ev["veto"]:
            cur_c = float(res.get(conf_key, 60.0)) if conf_key else 60.0
            cur_pct = cur_c * 100.0 if cur_c <= 1.0 else cur_c
            if cur_pct < 78.0:
                if side_key:
                    res[side_key] = "HOLD"
                for ak in ("approved", "allow", "can_trade"):
                    if ak in res:
                        res[ak] = False
                print(f"[VIBE-EDGE VETO] {ev['reason']}")
                return res
        try:
            entry = float(res.get("entry") or res.get("entry_price") or 0.0)
            sl = float(res.get("sl") or res.get("stop_loss") or 0.0)
            if entry > 0 and sl > 0 and abs(entry - sl) > 0.5:
                sl_dist = abs(entry - sl) * float(ev["sl_scale"])
                try:
                    import config as _cfg
                    min_sl, max_sl = float(getattr(_cfg, "MIN_SL_USD", 4.5)), float(getattr(_cfg, "MAX_SL_USD", 8.2))
                except Exception:
                    min_sl, max_sl = 4.5, 8.2
                scaled_sl = max(min_sl, min(max_sl, sl_dist))
                sign = 1.0 if ("BUY" in side or "LONG" in side) else -1.0
                res["sl" if "sl" in res else "stop_loss"] = round(entry - sign * scaled_sl, 2)
                tp_scale = float(ev["tp_scale"])
                for tk, min_rr in (("tp1", 0.75), ("tp2", 1.35), ("tp3", 2.10)):
                    if tk in res and isinstance(res[tk], (int, float)) and float(res[tk]) > 0:
                        opt_d = max(abs(float(res[tk]) - entry) * tp_scale, scaled_sl * min_rr)
                        res[tk] = round(entry + sign * opt_d, 2)
        except Exception:
            pass
        if ev["conf_delta"] != 0.0:
            print(f"[VIBE-EDGE {ev['conf_delta']:+.1f}%] {ev['reason']}")
        return res
    wrapped = []
    for name in ("deliberate", "evaluate", "decide", "analyze", "consult", "vote", "run_council", "get_decision", "evaluate_signal"):
        fn = getattr(cls, name, None)
        if callable(fn) and not getattr(fn, "_vibe_edge_wrapped", False):
            def _mk(orig):
                @functools.wraps(orig)
                def _w(*args, **kwargs):
                    res = orig(*args, **kwargs)
                    try:
                        m1, m5 = _extract_m1_m5(args, kwargs)
                        return _apply_vibe_result(res, m1, m5)
                    except Exception as _ex:
                        print(f"[VIBE-EDGE] safe fallback: {_ex}")
                        return res
                _w._vibe_edge_wrapped = True
                return _w
            setattr(cls, name, _mk(fn))
            wrapped.append(name)
    if wrapped:
        print(f"[VIBE-EDGE] Active on SupremeCouncil16.{', '.join(wrapped)}")

try:
    _install_vibe_gold_edge()
except Exception as _vge_err:
    print(f"[VIBE-EDGE] init warning: {_vge_err}")
# === APEX_QUANT_V31_HOOK ===
def _install_v31_quant_council():
    try:
        from apex_quant_core import QUANT_CORE
    except Exception:
        return

    cls = globals().get("SupremeCouncil16")
    if cls is None or getattr(cls, "_v31_quant_hooked", False):
        return

    for mname in ("deliberate", "evaluate", "decide", "analyze", "vote"):
        orig = getattr(cls, mname, None)
        if not callable(orig):
            continue

        def _make_wrapper(fn):
            def _wrapped(self, *args, **kwargs):
                res = fn(self, *args, **kwargs)
                try:
                    if not isinstance(res, dict):
                        return res
                    side_key = None
                    for k in ("action", "signal", "side", "decision", "direction"):
                        if k in res and str(res[k]).upper() in ("BUY", "SELL"):
                            side_key = k
                            break
                    if not side_key:
                        return res

                    side_val = str(res[side_key]).upper()
                    conf_key = None
                    for k in ("confidence", "consensus", "score", "agreement", "win_prob"):
                        if k in res and isinstance(res[k], (int, float)):
                            conf_key = k
                            break
                    conf_val = float(res[conf_key]) if conf_key else 0.65

                    votes = res.get("votes") or res.get("expert_votes") or res.get("details")
                    m5 = kwargs.get("m5") or kwargs.get("candles_m5")
                    if m5 is None:
                        for a in args:
                            if isinstance(a, (list, tuple)) and len(a) >= 20:
                                m5 = a
                                break

                    gate = QUANT_CORE.evaluate_decision_gate(
                        side=side_val,
                        confidence=conf_val,
                        votes_map=votes,
                        m5_candles=m5,
                    )
                    res["quant_meta"] = gate
                    if conf_key and gate.get("adjusted_conf") is not None:
                        res[conf_key] = gate["adjusted_conf"]
                    if gate.get("sl_usd"):
                        res["quant_sl_usd"] = gate["sl_usd"]

                    if not gate.get("allow", True):
                        res[side_key] = "WAIT"
                        res["quant_blocked"] = gate.get("reason", "QUANT_FILTER")
                        print(f"[QUANT-V31] Blocked {side_val}: {res['quant_blocked']}", flush=True)
                except Exception:
                    pass
                return res
            return _wrapped

        setattr(cls, mname, _make_wrapper(orig))
        break

    cls._v31_quant_hooked = True

_install_v31_quant_council()
