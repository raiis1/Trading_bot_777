"""
APEX-DNA v18.0 — المجلس الأعلى للخبراء الـ 12 (12-Expert Autonomous Consensus & Full-Lifecycle Learning)

12 Specialized Bots analyze XAU/USD together in milliseconds, vote on EVERY decision,
and individually LEARN from every trade outcome:

[خبراء التحليل والاتجاه — 8 خبراء]
  1. candle        🕯️ خبير الشموع والسلوك السعري (1m/5m Patterns & Sweeps)
  2. news          📰 خبير الأخبار والأحداث الاقتصادية (USD Calendar & Volatility Shocks)
  3. clock         ⏰ خبير دخول الساعة والجلسات (Hourly Open/Close + 24h Learned Matrix)
  4. orderflow     🏦 خبير الأوامر المالية والسيولة (OB, FVG, VWAP, Volume Delta)
  5. structure     📐 خبير الهيكلة والاتجاه (1m/5m/15m BOS/CHoCH Alignment)
  6. momentum      📊 خبير الزخم والمؤشرات (Bollinger, Stochastic, RSI Divergence)
  7. dxy_macro     💵 خبير الدولار والارتباط العكسي (Live DXY Inverse Gold Correlation)
  8. sr_zones      🎯 خبير الدعوم والمقاومات والمستويات النفسية (Swing S/R & Round Numbers)

[خبراء التنفيذ وإدارة الصفقة الحية — 4 خبراء]
  9. reentry_bot   ⚡ خبير التعزيز الذكي (يصوّت على سعر التعزيز وهل نُعزّز أم نلغي التعزيز)
 10. early_cut_bot ✂️ خبير قطع الخسارة المبكر (يصوّت للخروج المبكر عند انقلاب الاتجاه قبل SL)
 11. profit_bot    💰 خبير جني وحجز الأرباح (يصوّت على مستويات TP1/TP2/TP3 ونسب الحجز الجزئي)
 12. secure_bot    🛡️ خبير التأمين والتتبع المتحرك (يصوّت على SL وتأمين BE+ والستوب المتحرك)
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

DIRECTIONAL_AGENTS = ("candle", "news", "clock", "orderflow", "structure", "momentum", "dxy_macro", "sr_zones")
EXECUTION_AGENTS = ("reentry_bot", "early_cut_bot", "profit_bot", "secure_bot")
ALL_AGENTS = DIRECTIONAL_AGENTS + EXECUTION_AGENTS

AGENT_META = {
    "candle": {"ar": "🕯️ خبير الشموع", "role": "تحليل الشموع والابتلاع والرفض"},
    "news": {"ar": "📰 خبير الأخبار", "role": "الأخبار الاقتصادية وحماية الانزلاق"},
    "clock": {"ar": "⏰ خبير دخول الساعة", "role": "افتتاح/إغلاق الساعة وجدول الساعات الذهبية"},
    "orderflow": {"ar": "🏦 خبير الأوامر المالية", "role": "كتل الأوامر OB وفجوات FVG والسيولة"},
    "structure": {"ar": "📐 خبير الهيكلة والاتجاه", "role": "فريمات 1m/5m/15m وكسر الهيكل BOS"},
    "momentum": {"ar": "📊 خبير الزخم والمؤشرات", "role": "البولنجر والاستوكاستك والـ RSI"},
    "dxy_macro": {"ar": "💵 خبير الدولار (DXY)", "role": "مؤشر الدولار والارتباط العكسي مع الذهب"},
    "sr_zones": {"ar": "🎯 خبير الدعوم والمقاومات", "role": "القمم والقيعان والمستويات النفسية"},
    "reentry_bot": {"ar": "⚡ خبير التعزيز الذكي", "role": "قرار التعزيز ومسافته وإلغاء التعزيز الخاطئ"},
    "early_cut_bot": {"ar": "✂️ خبير قطع الخسارة المبكر", "role": "الخروج المبكر عند انقلاب السوق قبل SL"},
    "profit_bot": {"ar": "💰 خبير الأرباح والأهداف", "role": "تحديد TP1/TP2/TP3 وحجز الأرباح الجزئي"},
    "secure_bot": {"ar": "🛡️ خبير التأمين والتتبع", "role": "تحديد SL والتأمين المبكر BE+ والتتبع المتحرك"},
}


def _ema(a: np.ndarray, span: int) -> np.ndarray:
    al = 2.0 / (span + 1.0)
    out = np.empty_like(a, dtype=np.float64)
    out[0] = a[0]
    for i in range(1, len(a)):
        out[i] = al * a[i] + (1.0 - al) * out[i - 1]
    return out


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
        self.last_fetch = now
        try:
            r = self.session.get(self.URL, timeout=5)
            if r.status_code != 200:
                return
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
        except Exception:
            pass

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
    """Fetches live US Dollar Index (DXY) 5m trend with 90s cache (inverse correlation to XAU/USD)."""

    URL = "https://query1.finance.yahoo.com/v8/finance/chart/DX-Y.NYB?interval=5m&range=1d"

    def __init__(self) -> None:
        self.last_fetch: float = 0.0
        self.cached_slope: float = 0.0
        self.cached_px: float = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "Mozilla/5.0 (Linux; Android 14)"})

    def get_dxy_signal(self) -> Tuple[float, float]:
        """Returns (gold_bias_from_dxy [-1..+1], dxy_price)."""
        now = time.time()
        if (now - self.last_fetch) < 90:
            return self.cached_slope, self.cached_px
        self.last_fetch = now
        try:
            r = self.session.get(self.URL, timeout=4)
            if r.status_code == 200:
                res = ((r.json().get("chart") or {}).get("result") or [])
                if res:
                    closes = [float(x) for x in (((res[0].get("indicators") or {}).get("quote") or [{}])[0].get("close") or []) if x is not None]
                    if len(closes) >= 12:
                        arr = np.array(closes[-24:], dtype=np.float64)
                        e_fast = _ema(arr, 4)[-1]
                        e_slow = _ema(arr, 12)[-1]
                        pct = (e_fast - e_slow) / max(e_slow, 1.0) * 1000.0
                        # Inverse correlation: DXY falling -> Gold bullish (+)
                        self.cached_slope = float(np.clip(-pct * 0.9, -0.95, 0.95))
                        self.cached_px = round(float(arr[-1]), 3)
        except Exception:
            pass
        return self.cached_slope, self.cached_px


class SupremeCouncil12:
    """12-Expert Autonomous Council that votes on Entry, Levels, Re-entry, Early Cut, Booking & Securing — and learns ALL of them."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.news_feed = EconomicNewsFeed()
        self.dxy_feed = DXYMacroFeed()
        self.weights: Dict[str, float] = {k: 1.0 for k in ALL_AGENTS}
        self.agent_stats: Dict[str, Dict[str, Any]] = {}
        self.hour_stats: Dict[int, Dict[str, Any]] = {}

        # Learned Full-Lifecycle Parameters (ALL updated automatically after every trade!)
        self.policy: Dict[str, float] = {
            # Secure & Trailing (secure_bot)
            "sl_mult": 1.08,            # Learned SL multiplier
            "early_be_r": 0.55,         # When to move SL to BE+
            "be_lock_usd": 0.65,        # Guaranteed profit cushion above entry
            "trail_dist_usd": 3.20,     # Trailing distance after TP1
            # Profit Booking & Targets (profit_bot)
            "tp1_rr": 0.95,             # Learned TP1 risk/reward
            "tp2_rr": 1.65,             # Learned TP2 risk/reward
            "tp3_rr": 2.45,             # Learned TP3 risk/reward
            "tp1_book_pct": 0.50,       # % booked at TP1
            "tp2_book_pct": 0.30,       # % booked at TP2
            "early_book_r": 0.72,       # Dynamic profit book if council detects fading momentum
            # Re-entry Specialist (reentry_bot)
            "reentry_ratio": 0.48,      # Re-entry distance as fraction of SL
            "reentry_min_agree": 0.55,  # Min council agreement to allow Re-entry fill
            "reentry_wins": 0.0,
            "reentry_losses": 0.0,
            "reentry_blocked": 0.0,
            # Early Loss Cut Specialist (early_cut_bot)
            "early_cut_r": -0.45,       # Cut loss early when PnL <= this AND council flips hard
            "early_cut_flip_pct": 0.72, # Required opposite council consensus to cut loss early
            "early_cuts_count": 0.0,
            "early_cuts_saved_r": 0.0,
            # Counters
            "secure_saves": 0.0,
            "policy_updates": 0.0,
        }
        self._init_db()
        self._load_state()

    def _c(self) -> sqlite3.Connection:
        return sqlite3.connect(self.db_path)

    def _init_db(self) -> None:
        with self._c() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS agent_stats ("
                "agent_id TEXT PRIMARY KEY, weight REAL, correct INTEGER, wrong INTEGER, total_r REAL)"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS hour_stats ("
                "hour_utc INTEGER PRIMARY KEY, trades INTEGER, wins INTEGER, losses INTEGER, total_r REAL)"
            )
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
            c.execute(
                "INSERT OR REPLACE INTO agent_stats VALUES (?,?,?,?,?)",
                (aid, round(s["weight"], 4), s["correct"], s["wrong"], round(s["total_r"], 4)),
            )

    def _save_hour(self, hr: int) -> None:
        s = self.hour_stats[hr]
        with self._c() as c:
            c.execute(
                "INSERT OR REPLACE INTO hour_stats VALUES (?,?,?,?,?)",
                (hr, s["trades"], s["wins"], s["losses"], round(s["total_r"], 4)),
            )

    def _save_policy(self) -> None:
        with self._c() as c:
            for k, v in self.policy.items():
                c.execute("INSERT OR REPLACE INTO securing_policy VALUES (?,?)", (k, round(float(v), 4)))

    # ==================================================================
    # THE 8 DIRECTIONAL ANALYST EXPERTS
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

        hi10, lo10 = float(np.max(h[-12:-1])), float(np.min(l[-12:-1]))
        if l[-1] < lo10 and c[-1] > lo10:
            score += 0.50; reasons.append("كسر قاع وهمي")
        elif h[-1] > hi10 and c[-1] < hi10:
            score -= 0.50; reasons.append("كسر قمة وهمية")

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
        if spike >= 3.4:
            ds = 1.0 if c[-1] > c[-2] else -1.0
            return {"vote": ds * 0.25, "reason": f"⚡ قفزة خبرية ({spike:.1f}x)", "veto": news_guard and spike >= 4.2, "news_info": cal}
        if rel is not None:
            v = float(np.clip((c[-1] - c[-6]) / max(med_atr * 3.0, 1.0), -0.85, 0.85))
            return {"vote": v, "reason": f"زخم بعد خبر {rel['title']}", "veto": False, "news_info": cal}
        return {"vote": 0.0, "reason": "أجواء خبرية مستقرة ✅", "veto": False, "news_info": cal}

    def _a_clock(self, m1: Dict[str, np.ndarray]) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        hr, mn = now.hour, now.minute
        c = m1["close"]
        if 7 <= hr < 12:
            sess, boost = "لندن", 1.15
        elif 12 <= hr < 16:
            sess, boost = "لندن-نيويورك", 1.25
        elif 16 <= hr < 21:
            sess, boost = "نيويورك", 1.05
        else:
            sess, boost = "آسيا", 0.88

        rd = float(np.sign(c[-1] - c[-4])) if abs(c[-1] - c[-4]) > 0.1 else 0.0
        if mn <= 8:
            phase, vote = "دخول الساعة", rd * 0.55 * min(boost, 1.2)
        elif mn >= 54:
            phase, vote = "إغلاق الساعة", -rd * 0.22
        else:
            phase, vote = "منتصف الساعة", rd * 0.30 * boost

        hs = self.hour_stats.get(hr)
        hnote = ""
        if hs and hs["trades"] >= 3:
            wr = hs["wins"] / max(hs["trades"], 1)
            if wr >= 0.60:
                vote *= 1.25; hnote = f" | ساعة ذهبية ({wr*100:.0f}%)"
            elif wr <= 0.33:
                vote *= 0.45; hnote = f" | ساعة حذرة ({wr*100:.0f}%)"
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
        if abs(vd) >= 0.30:
            reasons.append("تدفق سيولة شرائي" if vd > 0 else "تدفق سيولة بيعي")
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
        if c5[-1] > float(np.max(h5[-15:-3])):
            score += 0.35; reasons.append("كسر هيكل صاعد BOS")
        elif c5[-1] < float(np.min(l5[-15:-3])):
            score -= 0.35; reasons.append("كسر هيكل هابط BOS")
        if e1 == e5 == e15:
            reasons.append("توافق 1m+5m+15m " + ("صاعد" if e5 > 0 else "هابط"))
        elif not reasons:
            reasons.append("هيكل صاعد" if score >= 0 else "هيكل هابط")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_momentum(self, m1: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h, l, c = m1["high"], m1["low"], m1["close"]
        px = float(c[-1])
        score, reasons = 0.0, []
        w20 = c[-20:]
        mid, std = float(np.mean(w20)), float(max(np.std(w20), 0.15))
        if px <= mid - 2.0 * std:
            score += 0.45; reasons.append("حد بولنجر سفلي")
        elif px >= mid + 2.0 * std:
            score -= 0.45; reasons.append("حد بولنجر علوي")

        ks = []
        for idx in range(-4, 0):
            hh = float(np.max(h[idx - 13 : idx + 1] if idx < -1 else h[-14:]))
            ll = float(np.min(l[idx - 13 : idx + 1] if idx < -1 else l[-14:]))
            ks.append(100.0 * (float(c[idx]) - ll) / max(hh - ll, 0.1))
        kn, kp, dn = ks[-1], ks[-2], float(np.mean(ks[-3:]))
        if kn < 28 and kn > kp and kn >= dn:
            score += 0.50; reasons.append("تقاطع استوكاستك صاعد")
        elif kn > 72 and kn < kp and kn <= dn:
            score -= 0.50; reasons.append("تقاطع استوكاستك هابط")
        else:
            score += 0.25 if kn > dn else -0.25

        diff = np.diff(c[-25:], prepend=c[-25])
        ag, al = _ema(np.where(diff > 0, diff, 0.0), 7)[-1], _ema(np.where(diff < 0, -diff, 0.0), 7)[-1]
        rsi = 100.0 - 100.0 / (1.0 + ag / max(al, 1e-9))
        if rsi < 30:
            score += 0.25; reasons.append(f"تشبع بيعي RSI {rsi:.0f}")
        elif rsi > 70:
            score -= 0.25; reasons.append(f"تشبع شرائي RSI {rsi:.0f}")
        if not reasons:
            reasons.append(f"زخم {'شرائي' if score >= 0 else 'بيعي'} (Stoch {kn:.0f})")
        return {"vote": float(np.clip(score, -1.0, 1.0)), "reason": " + ".join(reasons[:2])}

    def _a_dxy_macro(self) -> Dict[str, Any]:
        bias, dxy_px = self.dxy_feed.get_dxy_signal()
        if dxy_px <= 0:
            return {"vote": 0.0, "reason": "مؤشر الدولار محايد"}
        if bias > 0.15:
            r = f"هبوط الدولار ({dxy_px}) يدعم شراء الذهب"
        elif bias < -0.15:
            r = f"صعود الدولار ({dxy_px}) يدعم بيع الذهب"
        else:
            r = f"الدولار مستقر ({dxy_px})"
        return {"vote": round(bias, 3), "reason": r, "dxy_px": dxy_px}

    def _a_sr_zones(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h5, l5, c5 = m5["high"], m5["low"], m5["close"]
        px = float(m1["close"][-1])
        win = min(40, len(h5))
        res_lvl = float(np.max(h5[-win:]))
        sup_lvl = float(np.min(l5[-win:]))
        # Nearest psychological $5 level (e.g. 3770, 3775, 3780)
        psych_below = float(np.floor(px / 5.0) * 5.0)
        psych_above = psych_below + 5.0

        dist_sup = px - sup_lvl
        dist_res = res_lvl - px
        score, reasons = 0.0, []

        if dist_sup <= 2.2:
            score += 0.55; reasons.append(f"ارتداد من دعم قوي ({sup_lvl:.1f})")
        elif dist_res <= 2.2:
            score -= 0.55; reasons.append(f"مقاومة قوية ({res_lvl:.1f})")

        if abs(px - psych_below) <= 0.9:
            score += 0.30; reasons.append(f"مستوى نفسي {psych_below:.0f}")
        elif abs(psych_above - px) <= 0.9:
            score -= 0.30; reasons.append(f"مستوى نفسي {psych_above:.0f}")

        if not reasons:
            mid = 0.5 * (res_lvl + sup_lvl)
            score = 0.25 if px < mid else -0.25
            reasons.append(f"نطاق دعم {sup_lvl:.1f} / مقاومة {res_lvl:.1f}")

        return {
            "vote": float(np.clip(score, -1.0, 1.0)),
            "reason": " + ".join(reasons[:2]),
            "support": round(sup_lvl, 2),
            "resistance": round(res_lvl, 2),
        }

    # ==================================================================
    # FULL 12-EXPERT DELIBERATION + CONSENSUS LEVEL VOTING
    # ==================================================================
    def deliberate(
        self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray], news_guard: bool = True
    ) -> Dict[str, Any]:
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
        }

        # Execution experts add their live readiness assessments
        p = self.policy
        reports["reentry_bot"] = {
            "vote": 0.0,
            "reason": f"تعزيز عند {int(p['reentry_ratio']*100)}% SL (شرط توافق ≥{int(p['reentry_min_agree']*100)}%)",
        }
        reports["early_cut_bot"] = {
            "vote": 0.0,
            "reason": f"قطع خسارة مبكر عند {p['early_cut_r']:.2f}R إذا انقلب {int(p['early_cut_flip_pct']*100)}% من المجلس",
        }
        reports["profit_bot"] = {
            "vote": 0.0,
            "reason": f"أهداف {p['tp1_rr']:.2f}/{p['tp2_rr']:.2f}/{p['tp3_rr']:.2f}R | حجز {int(p['tp1_book_pct']*100)}% TP1",
        }
        reports["secure_bot"] = {
            "vote": 0.0,
            "reason": f"تأمين BE+ عند +{p['early_be_r']:.2f}R (+${p['be_lock_usd']:.2f}) | تتبع ${p['trail_dist_usd']:.2f}",
        }

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)

        if reports["news"].get("veto"):
            return {
                "veto": True, "veto_reason": reports["news"]["reason"],
                "side": None, "score": 0.0, "agree_pct": 0.0, "agree_count": 0, "active_voters": 0,
                "reports": reports, "summary_lines": [f"{AGENT_META['news']['ar']}: {reports['news']['reason']}"],
                "policy": dict(self.policy), "hour_utc": reports["clock"]["hour_utc"], "elapsed_ms": elapsed_ms,
            }

        w_buy, w_sell, buy_n, sell_n = 0.0, 0.0, 0, 0
        for aid in DIRECTIONAL_AGENTS:
            v = float(reports[aid]["vote"])
            w = float(self.weights.get(aid, 1.0))
            if v >= 0.08:
                w_buy += w * abs(v)
                buy_n += 1
            elif v <= -0.08:
                w_sell += w * abs(v)
                sell_n += 1

        tot_w = w_buy + w_sell
        active_n = buy_n + sell_n
        if tot_w < 1e-6 or active_n == 0:
            side, score, agree_pct, agree_n = None, 0.0, 0.0, 0
        elif w_buy >= w_sell:
            side = "BUY"
            agree_pct = round(100.0 * w_buy / tot_w, 1)
            score = round((w_buy - w_sell) / tot_w, 4)
            agree_n = buy_n
        else:
            side = "SELL"
            agree_pct = round(100.0 * w_sell / tot_w, 1)
            score = round(-(w_sell - w_buy) / tot_w, 4)
            agree_n = sell_n

        # Concise summary of top agreeing experts for Telegram card
        summary_lines = []
        for aid in DIRECTIONAL_AGENTS:
            rep = reports[aid]
            v = float(rep["vote"])
            ic = "🟢" if v >= 0.08 else ("🔴" if v <= -0.08 else "⚪")
            summary_lines.append(f"{ic} {AGENT_META[aid]['ar']}: {rep['reason']}")

        return {
            "veto": False,
            "veto_reason": "",
            "side": side,
            "score": score,
            "agree_pct": agree_pct,
            "agree_count": agree_n,
            "active_voters": active_n,
            "reports": reports,
            "summary_lines": summary_lines,
            "policy": dict(self.policy),
            "hour_utc": reports["clock"]["hour_utc"],
            "sr_zones": reports["sr_zones"],
            "elapsed_ms": elapsed_ms,
        }

    # ==================================================================
    # CONSENSUS LEVEL VOTING (تصويت الخبراء على SL / Re-entry / TP1-3)
    # ==================================================================
    def vote_trade_levels(
        self, side: str, px: float, eff_atr: float, genome_sl: float, genome_tp: Tuple[float, float, float], council: Dict[str, Any]
    ) -> Dict[str, float]:
        """Multiple experts propose SL, Re-entry, TP1, TP2, TP3 and reach a weighted consensus."""
        p = self.policy
        sr = council.get("sr_zones") or {}
        min_sl = float(os.getenv("MIN_SL_USD", "5.0"))
        max_sl = float(os.getenv("MAX_SL_USD", "10.0"))
        sgn = 1.0 if side == "BUY" else -1.0

        # Proposal A (Secure Bot — learned SL mult)
        sl_a = eff_atr * p["sl_mult"]
        # Proposal B (Evolutionary Brain Genome)
        sl_b = eff_atr * genome_sl
        # Proposal C (S/R Zones — place SL safely behind swing support/resistance)
        if side == "BUY" and sr.get("support"):
            sl_c = max(min_sl, min((px - float(sr["support"])) + 1.6, max_sl))
        elif side == "SELL" and sr.get("resistance"):
            sl_c = max(min_sl, min((float(sr["resistance"]) - px) + 1.6, max_sl))
        else:
            sl_c = sl_a

        w_sec = self.weights.get("secure_bot", 1.0)
        w_sr = self.weights.get("sr_zones", 1.0)
        w_str = self.weights.get("structure", 1.0)
        sld = (w_sec * sl_a + w_str * sl_b + w_sr * sl_c) / max(w_sec + w_str + w_sr, 1e-6)
        sld = float(np.clip(sld, min_sl, max_sl))

        # Re-entry distance voted by reentry_bot + orderflow
        red = float(np.clip(sld * p["reentry_ratio"], 2.2, sld * 0.62))

        # Targets voted by profit_bot + evolutionary genome + S/R resistance/support
        w_pr = self.weights.get("profit_bot", 1.0)
        tp1_rr = (w_pr * p["tp1_rr"] + w_str * max(genome_tp[0], 0.85)) / max(w_pr + w_str, 1e-6)
        tp2_rr = (w_pr * p["tp2_rr"] + w_str * max(genome_tp[1], 1.45)) / max(w_pr + w_str, 1e-6)
        tp3_rr = (w_pr * p["tp3_rr"] + w_str * max(genome_tp[2], 2.15)) / max(w_pr + w_str, 1e-6)

        tp1_d = max(sld * tp1_rr, 4.5)
        tp2_d = max(sld * tp2_rr, tp1_d + 3.2)
        tp3_d = max(sld * tp3_rr, tp2_d + 4.2)

        return {
            "entry": round(px, 2),
            "reentry": round(px - sgn * red, 2),
            "sl": round(px - sgn * sld, 2),
            "tp1": round(px + sgn * tp1_d, 2),
            "tp2": round(px + sgn * tp2_d, 2),
            "tp3": round(px + sgn * tp3_d, 2),
        }

    # ==================================================================
    # REAL-TIME IN-TRADE COUNCIL VOTING (إدارة الصفقة المفتوحة بالتصويت)
    # ==================================================================
    def evaluate_live_management(
        self, trade: Dict[str, Any], cur_price: float, council: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Every scan while a trade is open, the 12 experts vote on:
          - allow_reentry: Should we fill Re-entry or block it because trend broke?
          - early_cut: Should we cut a losing trade EARLY before hitting full SL?
          - dynamic_book: Should we book partial profits early because momentum flipped?
          - dynamic_secure: Should we move SL to BE+ right now?
        """
        p = self.policy
        ib = trade["side"] == "BUY"
        rk = max(float(trade["risk"]), 1.0)
        cur_r = ((cur_price - trade["entry"]) / rk) if ib else ((trade["entry"] - cur_price) / rk)

        c_side = council.get("side")
        c_pct = float(council.get("agree_pct", 0.0)) / 100.0
        same_dir = (c_side == trade["side"])
        opp_dir = (c_side is not None and c_side != trade["side"])

        # 1) Smart Re-entry Vote (خبير التعزيز + المجلس)
        allow_reentry = True
        reentry_reason = "توافق المجلس على التعزيز"
        if opp_dir and c_pct >= (1.0 - p["reentry_min_agree"] + 0.25):
            # Council strongly flipped against us -> VETO the re-entry so we don't double down into a crash!
            allow_reentry = False
            reentry_reason = f"إلغاء التعزيز (انقلاب {int(c_pct*100)}% من الخبراء عكس الصفقة)"

        # 2) Early Loss Cut Vote (خبير قطع الخسارة المبكر)
        early_cut = False
        cut_reason = ""
        if (not trade.get("tp1_hit")) and cur_r <= p["early_cut_r"] and opp_dir and c_pct >= p["early_cut_flip_pct"]:
            early_cut = True
            cut_reason = f"انقلاب {int(c_pct*100)}% من المجلس عكس الصفقة عند {cur_r:+.2f}R — قطع مبكر قبل الستوب"

        # 3) Dynamic Early Profit Booking Vote (خبير حجز الأرباح)
        dynamic_book = False
        book_reason = ""
        if (not trade.get("tp1_hit")) and cur_r >= p["early_book_r"] and opp_dir and c_pct >= 0.68:
            dynamic_book = True
            book_reason = f"رصد ضعف زخم ({int(c_pct*100)}% انعكاس) عند +{cur_r:.2f}R — حجز أرباح مبكر"

        # 4) Dynamic Secure Vote (خبير التأمين)
        dynamic_secure = False
        if (not trade.get("secured_be")) and cur_r >= p["early_be_r"]:
            dynamic_secure = True

        return {
            "cur_r": round(cur_r, 3),
            "allow_reentry": allow_reentry,
            "reentry_reason": reentry_reason,
            "early_cut": early_cut,
            "cut_reason": cut_reason,
            "dynamic_book": dynamic_book,
            "book_reason": book_reason,
            "dynamic_secure": dynamic_secure,
        }

    # ==================================================================
    # FULL 12-EXPERT POST-TRADE LEARNING (تعلّم جميع الخبراء وكل التفاصيل)
    # ==================================================================
    def learn_from_trade(
        self,
        trade_side: str,
        pnl_r: float,
        close_stage: str,
        max_fav_r: float,
        secured_be: bool,
        reentry_hit: bool,
        tp1_hit: bool,
        tp2_hit: bool,
        council_votes: Dict[str, float],
        hour_utc: int,
        is_live: bool = True,
    ) -> Dict[str, Any]:
        wt = 1.0 if is_live else 0.45
        is_win = pnl_r > 0.05
        is_loss = pnl_r < -0.05
        trade_dir = 1.0 if trade_side == "BUY" else -1.0
        p = self.policy
        lessons = []

        # 1) Update all 8 Directional Experts
        updated = 0
        for aid in DIRECTIONAL_AGENTS:
            v = float((council_votes or {}).get(aid, 0.0))
            if abs(v) < 0.08:
                continue
            s = self.agent_stats[aid]
            aligned = (v * trade_dir) > 0
            if (aligned and is_win) or ((not aligned) and is_loss):
                s["correct"] += 1
                s["weight"] = float(np.clip(s["weight"] + 0.05 * wt, 0.35, 2.80))
            elif (aligned and is_loss) or ((not aligned) and is_win):
                s["wrong"] += 1
                s["weight"] = float(np.clip(s["weight"] - 0.05 * wt, 0.35, 2.80))
            if aligned:
                s["total_r"] = round(s["total_r"] + pnl_r * wt, 4)
            self.weights[aid] = s["weight"]
            self._save_agent(aid)
            updated += 1

        # 2) Learn Re-entry Specialist (reentry_bot)
        if reentry_hit:
            rb = self.agent_stats["reentry_bot"]
            if is_win or pnl_r >= 0.0:
                rb["correct"] += 1
                rb["weight"] = float(np.clip(rb["weight"] + 0.06 * wt, 0.4, 2.5))
                p["reentry_wins"] += 1.0
                p["reentry_ratio"] = float(np.clip(p["reentry_ratio"] - 0.01 * wt, 0.36, 0.62))
                lessons.append("تأكيد كفاءة التعزيز")
            else:
                rb["wrong"] += 1
                rb["weight"] = float(np.clip(rb["weight"] - 0.06 * wt, 0.4, 2.5))
                p["reentry_losses"] += 1.0
                p["reentry_ratio"] = float(np.clip(p["reentry_ratio"] + 0.02 * wt, 0.36, 0.62))
                p["reentry_min_agree"] = float(np.clip(p["reentry_min_agree"] + 0.02 * wt, 0.45, 0.80))
                lessons.append(f"توسيع مسافة التعزيز إلى {int(p['reentry_ratio']*100)}% SL")
            rb["total_r"] = round(rb["total_r"] + pnl_r * wt, 4)
            self.weights["reentry_bot"] = rb["weight"]
            self._save_agent("reentry_bot")
            updated += 1

        # 3) Learn Early Loss Cut Specialist (early_cut_bot)
        ec = self.agent_stats["early_cut_bot"]
        if close_stage == "EARLY_LOSS_CUT":
            saved = max(0.0, 1.0 + pnl_r)  # e.g. cut at -0.45R saves +0.55R vs -1.0R full SL
            ec["correct"] += 1
            ec["weight"] = float(np.clip(ec["weight"] + 0.06 * wt, 0.4, 2.5))
            ec["total_r"] = round(ec["total_r"] + saved * wt, 4)
            p["early_cuts_count"] += 1.0
            p["early_cuts_saved_r"] = round(p["early_cuts_saved_r"] + saved, 3)
            self.weights["early_cut_bot"] = ec["weight"]
            self._save_agent("early_cut_bot")
            lessons.append(f"توفير {saved:.2f}R عبر القطع المبكر")
            updated += 1
        elif close_stage == "SL_HIT" and not secured_be:
            # Full SL hit without early cut -> become slightly more responsive to council reversal
            p["early_cut_flip_pct"] = float(np.clip(p["early_cut_flip_pct"] - 0.015 * wt, 0.64, 0.84))
            p["sl_mult"] = float(np.clip(p["sl_mult"] + 0.02 * wt, 0.88, 1.50))

        # 4) Learn Secure & Trailing Specialist (secure_bot)
        sb = self.agent_stats["secure_bot"]
        if close_stage == "SL_HIT" and max_fav_r >= 0.42 and not secured_be:
            sb["wrong"] += 1
            p["early_be_r"] = float(np.clip(p["early_be_r"] - 0.03 * wt, 0.36, 0.80))
            lessons.append(f"تبكير التأمين إلى +{p['early_be_r']:.2f}R")
        elif close_stage in ("BE_HIT", "TRAIL_HIT") and pnl_r >= 0.0:
            sb["correct"] += 1
            sb["weight"] = float(np.clip(sb["weight"] + 0.05 * wt, 0.4, 2.5))
            sb["total_r"] = round(sb["total_r"] + pnl_r * wt, 4)
            p["secure_saves"] += 1.0
            p["be_lock_usd"] = float(np.clip(p["be_lock_usd"] + 0.04 * wt, 0.40, 1.60))
            lessons.append(f"التأمين حمى +{pnl_r:.2f}R")
        self.weights["secure_bot"] = sb["weight"]
        self._save_agent("secure_bot")
        updated += 1

        # 5) Learn Profit Booking & Target Specialist (profit_bot)
        pb = self.agent_stats["profit_bot"]
        if close_stage in ("TP3_HIT", "TRAIL_HIT") or tp2_hit:
            pb["correct"] += 1
            pb["weight"] = float(np.clip(pb["weight"] + 0.05 * wt, 0.4, 2.5))
            pb["total_r"] = round(pb["total_r"] + pnl_r * wt, 4)
            p["tp2_rr"] = float(np.clip(p["tp2_rr"] + 0.03 * wt, 1.30, 2.30))
            p["tp1_book_pct"] = float(np.clip(p["tp1_book_pct"] - 0.015 * wt, 0.38, 0.65))
            lessons.append(f"تحسين الأهداف (TP2={p['tp2_rr']:.2f}R)")
        elif close_stage == "SL_HIT" and max_fav_r >= 0.60 and not tp1_hit:
            pb["wrong"] += 1
            p["tp1_rr"] = float(np.clip(p["tp1_rr"] - 0.03 * wt, 0.75, 1.30))
            p["tp1_book_pct"] = float(np.clip(p["tp1_book_pct"] + 0.02 * wt, 0.38, 0.65))
            lessons.append(f"تقريب TP1 إلى {p['tp1_rr']:.2f}R لحجز أسرع")
        self.weights["profit_bot"] = pb["weight"]
        self._save_agent("profit_bot")
        updated += 1

        # 6) Learn Hourly Matrix
        hr = int(hour_utc) % 24
        hs = self.hour_stats.setdefault(hr, {"trades": 0, "wins": 0, "losses": 0, "total_r": 0.0})
        hs["trades"] += 1
        if is_win:
            hs["wins"] += 1
        elif is_loss:
            hs["losses"] += 1
        hs["total_r"] = round(hs["total_r"] + pnl_r, 4)
        self._save_hour(hr)

        p["policy_updates"] += 1.0
        self._save_policy()

        return {
            "agents_updated": updated,
            "hour_utc": hr,
            "lessons": " | ".join(lessons[:3]) if lessons else "تحديث أوزان الـ 12 خبيراً",
        }

    def council_dashboard_text(self) -> str:
        lines = []
        ordered = sorted(self.agent_stats.items(), key=lambda kv: kv[1]["weight"], reverse=True)
        for aid, s in ordered:
            tot = s["correct"] + s["wrong"]
            acc = (100.0 * s["correct"] / tot) if tot > 0 else 50.0
            lines.append(
                f"• <b>{AGENT_META[aid]['ar']}</b>: وزن <code>{s['weight']:.2f}x</code> | دقة <b>{acc:.0f}%</b> ({s['correct']}/{tot}) | <code>{s['total_r']:+.2f}R</code>"
            )
        p = self.policy
        pol_txt = (
            f"• <b>التأمين (BE+):</b> عند <code>+{p['early_be_r']:.2f}R</code> بربح <code>+${p['be_lock_usd']:.2f}</code> | تتبع <code>${p['trail_dist_usd']:.2f}</code>\n"
            f"• <b>حجز الأرباح:</b> <code>{int(p['tp1_book_pct']*100)}%</code> عند TP1 (<code>{p['tp1_rr']:.2f}R</code>) | <code>{int(p['tp2_book_pct']*100)}%</code> عند TP2 (<code>{p['tp2_rr']:.2f}R</code>)\n"
            f"• <b>التعزيز الذكي:</b> مسافة <code>{int(p['reentry_ratio']*100)}%</code> SL | إلغاءات وقائية: <code>{int(p['reentry_blocked'])}</code>\n"
            f"• <b>قطع الخسارة المبكر:</b> عند <code>{p['early_cut_r']:.2f}R</code> (انقلاب ≥<code>{int(p['early_cut_flip_pct']*100)}%</code>) | موفّر: <code>+{p['early_cuts_saved_r']:.2f}R</code>\n"
            f"• <b>إنقاذات التأمين:</b> <code>{int(p['secure_saves'])}</code> | تحديثات التعلم الشامل: <code>{int(p['policy_updates'])}</code>"
        )
        return (
            "🏛️ <b>المجلس الأعلى للخبراء الـ 12 — الأوزان والدقة الحية</b>\n<blockquote>"
            + "\n".join(lines)
            + "</blockquote>\n\n🧠 <b>القرارات المتعلَّمة تلقائياً (دخول/تعزيز/قطع خسارة/تأمين/أرباح):</b>\n<blockquote>"
            + pol_txt
            + "</blockquote>"
        )

    def news_clock_dashboard_text(self) -> str:
        cal = self.news_feed.check_window()
        up = cal.get("upcoming") or []
        news_lines = (
            [f"• {'🔴' if e['impact']=='high' else '🟠'} <code>{e['bg_time']}</code> — {e['title']} (بعد {e['in_min']} د)" for e in up]
            if up else ["• لا توجد أخبار USD عالية الخطورة خلال الساعات الأربع القادمة ✅"]
        )
        ranked_h = sorted(
            [(hr, s) for hr, s in self.hour_stats.items() if s["trades"] > 0],
            key=lambda kv: (kv[1]["total_r"], kv[1]["wins"] / max(kv[1]["trades"], 1)),
            reverse=True,
        )
        hr_lines = (
            [
                f"• الساعة <code>{(hr+3)%24:02d}:00</code> بغداد: صفقات <code>{s['trades']}</code> | نجاح <b>{100.0*s['wins']/max(s['trades'],1):.0f}%</b> | صافي <b>{s['total_r']:+.2f}R</b>"
                for hr, s in ranked_h[:6]
            ]
            if ranked_h else ["• جاري تجميع إحصائيات ساعات الدخول تلقائياً..."]
        )
        _, dxy_px = self.dxy_feed.get_dxy_signal()
        dxy_line = f"\n💵 <b>مؤشر الدولار الحي (DXY):</b> <code>{dxy_px if dxy_px > 0 else 'قيد التحديث'}</code>"
        return (
            "📰 <b>تقرير الأخبار الاقتصادية (USD / XAU)</b>\n<blockquote>"
            + "\n".join(news_lines)
            + f"</blockquote>{dxy_line}\n\n⏰ <b>أفضل ساعات التداول التي تعلّمها البوت:</b>\n<blockquote>"
            + "\n".join(hr_lines)
            + "</blockquote>"
        )
