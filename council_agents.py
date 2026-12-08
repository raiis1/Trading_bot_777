"""
APEX-DNA v17.0 — مجلس الخبراء السبعة للتداول الذكي (Multi-Agent Specialist Council)
7 Independent Specialist Bots that analyze XAU/USD simultaneously, vote together,
and LEARN individually from every closed trade:
  1. candle    🕯️ خبير الشموع والسلوك السعري (Price Action & Candlestick Patterns)
  2. news      📰 خبير الأخبار والأحداث الاقتصادية (USD Calendar + Volatility Spike Guard)
  3. clock     ⏰ خبير الجلسات ودخول الساعة (Hourly Open/Close + Learned Hour Win-Rate Matrix)
  4. orderflow 🏦 خبير الأوامر المالية والسيولة الذكية (Order Blocks, FVG, Liquidity Sweeps, VWAP)
  5. structure 📐 خبير الهيكلة والاتجاه متعدد الفريمات (1m/5m/15m BOS, CHoCH, S/R)
  6. momentum  📊 خبير الزخم والتذبذب (Bollinger Bands, Stochastic, RSI Divergence)
  7. risk      🛡️ خبير إدارة المخاطر والتأمين الذكي (SL/TP Geometry + Learned BE/Profit-Booking Policy)
"""

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import requests

BG_TZ = timezone(timedelta(hours=3))

AGENT_META = {
    "candle": {"ar": "🕯️ خبير الشموع", "desc": "أنماط الشموع والابتلاع والرفض السعري"},
    "news": {"ar": "📰 خبير الأخبار", "desc": "الأخبار الاقتصادية وحماية الانزلاق"},
    "clock": {"ar": "⏰ خبير دخول الساعة", "desc": "توقيت الجلسات وافتتاح وإغلاق الساعة"},
    "orderflow": {"ar": "🏦 خبير الأوامر المالية", "desc": "كتل الأوامر OB وفجوات FVG والسيولة"},
    "structure": {"ar": "📐 خبير الهيكلة والاتجاه", "desc": "كسر الهيكل BOS/CHoCH وفريمات 1m/5m/15m"},
    "momentum": {"ar": "📊 خبير الزخم والمؤشرات", "desc": "البولنجر والاستوكاستك والـ RSI"},
    "risk": {"ar": "🛡️ خبير المخاطر والتأمين", "desc": "تأمين الصفقة وحجز الأرباح والتتبع الذكي"},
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
    """Fetches high-impact USD/Gold calendar events (cached 30 min) with non-blocking failover."""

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
            r = self.session.get(self.URL, timeout=6)
            if r.status_code != 200:
                return
            raw = r.json()
            parsed = []
            for ev in raw:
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
        upcoming: List[Dict[str, Any]] = []
        imminent_high: Optional[Dict[str, Any]] = None
        just_released: Optional[Dict[str, Any]] = None

        for ev in self.events:
            diff_min = (ev["ts"] - now) / 60.0
            if -15.0 <= diff_min <= 240.0:
                upcoming.append({**ev, "in_min": round(diff_min, 1)})
            if ev["impact"] == "high":
                if -5.0 <= diff_min <= 18.0 and imminent_high is None:
                    imminent_high = {**ev, "in_min": round(diff_min, 1)}
                elif -20.0 <= diff_min < -5.0 and just_released is None:
                    just_released = {**ev, "in_min": round(diff_min, 1)}

        return {
            "imminent_high": imminent_high,
            "just_released": just_released,
            "upcoming": upcoming[:5],
        }


class MultiAgentCouncil:
    """Coordinates 7 specialized agents, aggregates weighted votes, and learns per-agent & per-hour."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.news_feed = EconomicNewsFeed()
        self.weights: Dict[str, float] = {k: 1.0 for k in AGENT_META}
        self.agent_stats: Dict[str, Dict[str, Any]] = {}
        self.hour_stats: Dict[int, Dict[str, Any]] = {}
        self.securing_policy: Dict[str, float] = {
            "early_be_r": 0.55,      # Trigger early Break-Even at +0.55R
            "be_lock_usd": 0.65,     # Lock +$0.65 profit above Entry when securing
            "tp1_book_pct": 0.50,    # Book 50% at TP1
            "tp2_book_pct": 0.30,    # Book 30% at TP2
            "trail_dist_usd": 3.20,  # Trailing stop distance after TP1
            "secure_saves": 0.0,     # Learned count of trades saved by BE/Trailing
            "premature_be": 0.0,     # Learned count of premature BE hits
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
                if aid in AGENT_META:
                    self.weights[aid] = float(wt)
                    self.agent_stats[aid] = {"weight": float(wt), "correct": int(cor), "wrong": int(wrg), "total_r": float(tr)}
            for aid in AGENT_META:
                if aid not in self.agent_stats:
                    self.agent_stats[aid] = {"weight": 1.0, "correct": 0, "wrong": 0, "total_r": 0.0}
                    c.execute("INSERT OR REPLACE INTO agent_stats VALUES (?,?,?,?,?)", (aid, 1.0, 0, 0, 0.0))

            for hr, trd, w, l, tr in c.execute("SELECT hour_utc, trades, wins, losses, total_r FROM hour_stats").fetchall():
                self.hour_stats[int(hr)] = {"trades": int(trd), "wins": int(w), "losses": int(l), "total_r": float(tr)}

            for k, v in c.execute("SELECT k, v FROM securing_policy").fetchall():
                if k in self.securing_policy:
                    self.securing_policy[k] = float(v)
            for k, v in self.securing_policy.items():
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
            for k, v in self.securing_policy.items():
                c.execute("INSERT OR REPLACE INTO securing_policy VALUES (?,?)", (k, round(float(v), 4)))

    # ------------------------------------------------------------------
    # AGENT 1: 🕯️ خبير الشموع والسلوك السعري (Candlestick & Price Action)
    # ------------------------------------------------------------------
    def _agent_candle(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        o, h, l, c = m1["open"], m1["high"], m1["low"], m1["close"]
        o5, h5, l5, c5 = m5["open"], m5["high"], m5["low"], m5["close"]
        score = 0.0
        reasons = []

        # Last closed/current 1m candle anatomy
        rng1 = max(h[-1] - l[-1], 0.05)
        body1 = c[-1] - o[-1]
        up_w1 = h[-1] - max(o[-1], c[-1])
        lo_w1 = min(o[-1], c[-1]) - l[-1]

        # Engulfing on 1m & 5m
        prev_body1 = c[-2] - o[-2]
        if body1 > 0 and prev_body1 < 0 and c[-1] >= o[-2] and o[-1] <= c[-2]:
            score += 0.55
            reasons.append("ابتلاع شرائي 1m")
        elif body1 < 0 and prev_body1 > 0 and c[-1] <= o[-2] and o[-1] >= c[-2]:
            score -= 0.55
            reasons.append("ابتلاع بيعي 1m")

        body5 = c5[-1] - o5[-1]
        prev_body5 = c5[-2] - o5[-2]
        if body5 > 0 and prev_body5 < 0 and c5[-1] >= o5[-2]:
            score += 0.45
            reasons.append("ابتلاع صاعد 5m")
        elif body5 < 0 and prev_body5 > 0 and c5[-1] <= o5[-2]:
            score -= 0.45
            reasons.append("ابتلاع هابط 5m")

        # Pin Bar / Rejection Wick
        if lo_w1 > 1.8 * abs(body1) and lo_w1 / rng1 >= 0.52:
            score += 0.45
            reasons.append("ذيل رفض سفلي (مطرقة)")
        elif up_w1 > 1.8 * abs(body1) and up_w1 / rng1 >= 0.52:
            score -= 0.45
            reasons.append("ذيل رفض علوي (نجمة ساقطة)")

        # Three-candle impulse
        if c[-1] > o[-1] and c[-2] > o[-2] and c[-3] > o[-3]:
            score += 0.30
            reasons.append("3 شموع صاعدة متتالية")
        elif c[-1] < o[-1] and c[-2] < o[-2] and c[-3] < o[-3]:
            score -= 0.30
            reasons.append("3 شموع هابطة متتالية")

        # False breakout / Liquidity Sweep wick
        hi10 = float(np.max(h[-12:-1]))
        lo10 = float(np.min(l[-12:-1]))
        if l[-1] < lo10 and c[-1] > lo10:
            score += 0.50
            reasons.append("كسر قاع وهمي وارتداد")
        elif h[-1] > hi10 and c[-1] < hi10:
            score -= 0.50
            reasons.append("كسر قمة وهمية وهبوط")

        if not reasons:
            bias = float(np.tanh((body1 / rng1) * 1.2 + (body5 / max(h5[-1] - l5[-1], 0.1)) * 0.8))
            score = bias * 0.45
            reasons.append("زخم شموع صاعد" if score >= 0 else "زخم شموع هابط")

        vote = float(np.clip(score, -1.0, 1.0))
        return {"vote": vote, "conf": abs(vote), "reason": " + ".join(reasons[:2])}

    # ------------------------------------------------------------------
    # AGENT 2: 📰 خبير الأخبار والأحداث الاقتصادية (News & Volatility Shock)
    # ------------------------------------------------------------------
    def _agent_news(self, m1: Dict[str, np.ndarray], news_guard: bool) -> Dict[str, Any]:
        cal = self.news_feed.check_window()
        h, l, c = m1["high"], m1["low"], m1["close"]
        atr1 = _atr(h, l, c, 14)
        cur_rng = float(h[-1] - l[-1])
        med_atr = float(max(np.median(atr1[-30:]), 0.35))
        spike_ratio = cur_rng / med_atr

        imminent = cal.get("imminent_high")
        just_rel = cal.get("just_released")

        # Hard news protection window before/during Red-Folder USD News
        if imminent is not None:
            reason = f"⚠️ خبر قوي ({imminent['title']}) خلال {imminent['in_min']} د"
            return {"vote": 0.0, "conf": 0.95, "reason": reason, "veto": news_guard, "news_info": cal}

        # Extreme unexplained Gold news spike (> 3.4x normal candle range)
        if spike_ratio >= 3.4:
            dir_s = 1.0 if c[-1] > c[-2] else -1.0
            reason = f"⚡ قفزة سيولة خبرية ({spike_ratio:.1f}x) — حذر انزلاق"
            return {"vote": dir_s * 0.25, "conf": 0.80, "reason": reason, "veto": news_guard and spike_ratio >= 4.2, "news_info": cal}

        # Post-news clean trend continuation (5-20 min after Red-Folder release)
        if just_rel is not None:
            move = float(c[-1] - c[-6])
            vote = float(np.clip(move / max(med_atr * 3.0, 1.0), -0.85, 0.85))
            return {"vote": vote, "conf": abs(vote), "reason": f"زخم ما بعد خبر {just_rel['title']}", "veto": False, "news_info": cal}

        return {"vote": 0.0, "conf": 0.30, "reason": "أجواء خبرية مستقرة ✅", "veto": False, "news_info": cal}

    # ------------------------------------------------------------------
    # AGENT 3: ⏰ خبير الجلسات ودخول الساعة (Session & Hourly Open/Close)
    # ------------------------------------------------------------------
    def _agent_clock(self, m1: Dict[str, np.ndarray], now_utc: Optional[datetime] = None) -> Dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        hr = now.hour
        mn = now.minute
        c, o = m1["close"], m1["open"]

        # Identify global Gold session
        if 7 <= hr < 12:
            sess_ar = "جلسة لندن"
            sess_boost = 1.15
        elif 12 <= hr < 16:
            sess_ar = "تداخل لندن-نيويورك (ذروة)"
            sess_boost = 1.25
        elif 16 <= hr < 21:
            sess_ar = "جلسة نيويورك"
            sess_boost = 1.05
        else:
            sess_ar = "الجلسة الآسيوية"
            sess_boost = 0.85

        # Hourly Open / Close Dynamics (دخول الساعة وإغلاقها)
        recent_dir = float(np.sign(c[-1] - c[-4])) if abs(c[-1] - c[-4]) > 0.1 else 0.0
        if mn <= 8:
            phase = "دخول الساعة الجديدة"
            # Hourly open sweep/direction
            vote = recent_dir * 0.55 * min(sess_boost, 1.2)
        elif mn >= 54:
            phase = "إغلاق شمعة الساعة (حذر تصفية)"
            vote = -recent_dir * 0.20  # Caution against end-of-hour snapback
        else:
            phase = "منتصف الساعة"
            vote = recent_dir * 0.30 * sess_boost

        # Apply Learned Hourly Win-Rate Memory!
        hs = self.hour_stats.get(hr)
        hr_note = ""
        if hs and hs["trades"] >= 3:
            wr = hs["wins"] / max(hs["trades"], 1)
            if wr >= 0.60:
                vote *= 1.25
                hr_note = f" | ساعة ذهبية ({wr*100:.0f}%)"
            elif wr <= 0.33:
                vote *= 0.45
                hr_note = f" | ساعة حذرة ({wr*100:.0f}%)"

        vote = float(np.clip(vote, -1.0, 1.0))
        return {
            "vote": vote,
            "conf": abs(vote),
            "reason": f"{sess_ar} — {phase}{hr_note}",
            "hour_utc": hr,
            "session_ar": sess_ar,
        }

    # ------------------------------------------------------------------
    # AGENT 4: 🏦 خبير الأوامر المالية والسيولة الذكية (SMC OrderFlow)
    # ------------------------------------------------------------------
    def _agent_orderflow(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        o, h, l, c, v = m1["open"], m1["high"], m1["low"], m1["close"], m1["volume"]
        px = float(c[-1])
        atr1 = float(max(_atr(h, l, c, 14)[-1], 0.35))
        score = 0.0
        reasons = []

        # 1) Fair Value Gap (FVG) detection on last 15 bars of 1m
        bull_fvg, bear_fvg = False, False
        for i in range(-12, -2):
            # Bullish FVG: low[i+2] > high[i], price retesting into gap
            if l[i + 2] > h[i] + 0.15 and h[i] <= px <= l[i + 2] + atr1 * 0.4:
                bull_fvg = True
            # Bearish FVG: high[i+2] < low[i], price retesting into gap
            if h[i + 2] < l[i] - 0.15 and h[i + 2] - atr1 * 0.4 <= px <= l[i]:
                bear_fvg = True

        if bull_fvg:
            score += 0.50
            reasons.append("ملامسة فجوة FVG شرائية")
        if bear_fvg:
            score -= 0.50
            reasons.append("ملامسة فجوة FVG بيعية")

        # 2) Institutional Order Block (OB) detection on 5m
        o5, h5, l5, c5 = m5["open"], m5["high"], m5["low"], m5["close"]
        atr5 = float(max(_atr(h5, l5, c5, 10)[-1], 0.5))
        for i in range(-10, -2):
            # Bullish OB: red candle followed by strong bullish displacement
            if c5[i] < o5[i] and (c5[i + 1] - o5[i + 1]) > atr5 * 1.1:
                if l5[i] - 0.5 <= px <= h5[i] + 0.5:
                    score += 0.55
                    reasons.append("كتلة أوامر شرائية (OB 5m)")
                    break
            # Bearish OB: green candle followed by strong bearish displacement
            if c5[i] > o5[i] and (o5[i + 1] - c5[i + 1]) > atr5 * 1.1:
                if l5[i] - 0.5 <= px <= h5[i] + 0.5:
                    score -= 0.55
                    reasons.append("كتلة أوامر بيعية (OB 5m)")
                    break

        # 3) VWAP & Institutional Volume Delta
        wl = min(60, len(c))
        vwap = float(np.sum(c[-wl:] * v[-wl:]) / max(np.sum(v[-wl:]), 1.0))
        clv = ((c[-5:] - l[-5:]) - (h[-5:] - c[-5:])) / np.maximum(h[-5:] - l[-5:], 0.05)
        v_delta = float(np.sum(clv * v[-5:]) / max(np.sum(v[-5:]), 1.0))
        score += float(np.clip(v_delta * 0.55, -0.45, 0.45))
        if abs(v_delta) >= 0.30:
            reasons.append("ضغط سيولة شرائي" if v_delta > 0 else "ضغط سيولة بيعي")
        if not reasons:
            reasons.append("فوق الـ VWAP" if px >= vwap else "تحت الـ VWAP")
            score += 0.20 if px >= vwap else -0.20

        vote = float(np.clip(score, -1.0, 1.0))
        return {"vote": vote, "conf": abs(vote), "reason": " + ".join(reasons[:2])}

    # ------------------------------------------------------------------
    # AGENT 5: 📐 خبير الهيكلة والاتجاه متعدد الفريمات (1m / 5m / 15m)
    # ------------------------------------------------------------------
    def _agent_structure(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        c1, h1, l1 = m1["close"], m1["high"], m1["low"]
        c5, h5, l5 = m5["close"], m5["high"], m5["low"]
        m15 = _resample_bars(m5, 3)
        c15 = m15["close"]

        e1 = 1.0 if _ema(c1, 8)[-1] > _ema(c1, 21)[-1] else -1.0
        e5 = 1.0 if _ema(c5, 8)[-1] > _ema(c5, 21)[-1] else -1.0
        e15 = 1.0 if _ema(c15, 5)[-1] > _ema(c15, 13)[-1] else -1.0

        score = 0.25 * e1 + 0.40 * e5 + 0.35 * e15
        reasons = []

        # Break of Structure (BOS) on 5m
        prev_hi5 = float(np.max(h5[-15:-3]))
        prev_lo5 = float(np.min(l5[-15:-3]))
        if c5[-1] > prev_hi5:
            score += 0.35
            reasons.append("كسر هيكل صاعد (BOS)")
        elif c5[-1] < prev_lo5:
            score -= 0.35
            reasons.append("كسر هيكل هابط (BOS)")

        if e1 == e5 == e15:
            reasons.append("توافق فريمات 1m+5m+15m " + ("صاعد" if e5 > 0 else "هابط"))
        elif not reasons:
            reasons.append("اتجاه عام صاعد" if score >= 0 else "اتجاه عام هابط")

        vote = float(np.clip(score, -1.0, 1.0))
        return {"vote": vote, "conf": abs(vote), "reason": " + ".join(reasons[:2])}

    # ------------------------------------------------------------------
    # AGENT 6: 📊 خبير الزخم والمؤشرات (Bollinger + Stochastic + RSI)
    # ------------------------------------------------------------------
    def _agent_momentum(self, m1: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h, l, c = m1["high"], m1["low"], m1["close"]
        px = float(c[-1])
        score = 0.0
        reasons = []

        # Bollinger Bands (20, 2)
        w20 = c[-20:]
        mid = float(np.mean(w20))
        std = float(max(np.std(w20), 0.15))
        upper, lower = mid + 2.0 * std, mid - 2.0 * std
        if px <= lower:
            score += 0.45
            reasons.append("ملامسة حد بولنجر السفلي")
        elif px >= upper:
            score -= 0.45
            reasons.append("ملامسة حد بولنجر العلوي")

        # Stochastic (14, 3)
        ks = []
        for idx in range(-4, 0):
            hh = float(np.max(h[idx - 13 : idx + 1] if idx < -1 else h[-14:]))
            ll = float(np.min(l[idx - 13 : idx + 1] if idx < -1 else l[-14:]))
            ks.append(100.0 * (float(c[idx]) - ll) / max(hh - ll, 0.1))
        k_now, k_prev = ks[-1], ks[-2]
        d_now = float(np.mean(ks[-3:]))

        if k_now < 28 and k_now > k_prev and k_now >= d_now:
            score += 0.50
            reasons.append("تقاطع استوكاستك شرائي من تشبع")
        elif k_now > 72 and k_now < k_prev and k_now <= d_now:
            score -= 0.50
            reasons.append("تقاطع استوكاستك بيعي من تشبع")
        else:
            score += 0.25 if k_now > d_now else -0.25

        # RSI(7)
        diff = np.diff(c[-25:], prepend=c[-25])
        ag = _ema(np.where(diff > 0, diff, 0.0), 7)[-1]
        al = _ema(np.where(diff < 0, -diff, 0.0), 7)[-1]
        rsi = 100.0 - 100.0 / (1.0 + ag / max(al, 1e-9))
        if rsi < 30:
            score += 0.25
            reasons.append(f"تشبع بيعي RSI ({rsi:.0f})")
        elif rsi > 70:
            score -= 0.25
            reasons.append(f"تشبع شرائي RSI ({rsi:.0f})")

        if not reasons:
            reasons.append(f"زخم {'إيجابي' if score >= 0 else 'سلبي'} (Stoch {k_now:.0f})")

        vote = float(np.clip(score, -1.0, 1.0))
        return {"vote": vote, "conf": abs(vote), "reason": " + ".join(reasons[:2])}

    # ------------------------------------------------------------------
    # AGENT 7: 🛡️ خبير المخاطر والتأمين الذكي (Risk & Securing Policy)
    # ------------------------------------------------------------------
    def _agent_risk(self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray]) -> Dict[str, Any]:
        h1, l1, c1 = m1["high"], m1["low"], m1["close"]
        h5, l5, c5 = m5["high"], m5["low"], m5["close"]
        a1 = float(max(_atr(h1, l1, c1, 14)[-1], 0.35))
        a5 = float(max(_atr(h5, l5, c5, 10)[-1], 0.5))

        # Detect erratic whipsaw (long wicks on both sides of recent 3 candles)
        wicks = np.mean((h1[-4:] - l1[-4:]) / np.maximum(np.abs(c1[-4:] - m1["open"][-4:]), 0.15))
        choppy = wicks > 4.5
        pol = self.securing_policy

        reason = (
            f"تأمين مبكر عند {pol['early_be_r']:.2f}R (+${pol['be_lock_usd']:.2f}) | "
            f"حجز {int(pol['tp1_book_pct']*100)}% عند TP1"
        )
        if choppy:
            reason = "⚠️ تذبذب ذيول عالي — يفضّل تقليل المخاطرة"

        return {
            "vote": 0.0,
            "conf": 0.70 if not choppy else 0.35,
            "reason": reason,
            "choppy": choppy,
            "eff_atr": float(max(a1 * 2.4, a5 * 1.35)),
            "policy": dict(pol),
        }

    # ------------------------------------------------------------------
    # FULL COUNCIL DELIBERATION (اجتماع وتصويت الخبراء السبعة)
    # ------------------------------------------------------------------
    def deliberate(
        self, m1: Dict[str, np.ndarray], m5: Dict[str, np.ndarray], news_guard: bool = True
    ) -> Dict[str, Any]:
        reports = {
            "candle": self._agent_candle(m1, m5),
            "news": self._agent_news(m1, news_guard),
            "clock": self._agent_clock(m1),
            "orderflow": self._agent_orderflow(m1, m5),
            "structure": self._agent_structure(m1, m5),
            "momentum": self._agent_momentum(m1),
            "risk": self._agent_risk(m1, m5),
        }

        if reports["news"].get("veto"):
            return {
                "veto": True,
                "veto_reason": reports["news"]["reason"],
                "side": None,
                "score": 0.0,
                "agree_count": 0,
                "total_voters": 6,
                "reports": reports,
                "summary_lines": [f"{AGENT_META['news']['ar']}: {reports['news']['reason']}"],
                "policy": reports["risk"]["policy"],
                "hour_utc": reports["clock"]["hour_utc"],
            }

        # Directional weighted consensus across the 6 directional experts
        voters = ("candle", "news", "clock", "orderflow", "structure", "momentum")
        w_sum = 0.0
        v_sum = 0.0
        buy_n = 0
        sell_n = 0

        for aid in voters:
            rep = reports[aid]
            v = float(rep["vote"])
            w = float(self.weights.get(aid, 1.0))
            if abs(v) >= 0.08:
                w_sum += w
                v_sum += w * v
                if v > 0:
                    buy_n += 1
                else:
                    sell_n += 1

        consensus = (v_sum / w_sum) if w_sum > 1e-6 else 0.0
        side = "BUY" if consensus > 0.12 else ("SELL" if consensus < -0.12 else None)
        agree_n = buy_n if side == "BUY" else (sell_n if side == "SELL" else 0)

        # Build concise Arabic Council Summary for Telegram signal
        summary_lines = []
        for aid in ("candle", "orderflow", "structure", "momentum", "clock", "news", "risk"):
            rep = reports[aid]
            v = float(rep["vote"])
            badge = "🟢" if v > 0.10 else ("🔴" if v < -0.10 else "⚪")
            summary_lines.append(f"{badge} {AGENT_META[aid]['ar']}: {rep['reason']}")

        return {
            "veto": False,
            "veto_reason": "",
            "side": side,
            "score": round(consensus, 4),
            "agree_count": agree_n,
            "total_voters": len(voters),
            "reports": reports,
            "summary_lines": summary_lines,
            "policy": reports["risk"]["policy"],
            "hour_utc": reports["clock"]["hour_utc"],
            "choppy": reports["risk"]["choppy"],
        }

    # ------------------------------------------------------------------
    # PER-AGENT, PER-HOUR & SECURING POLICY LEARNING (التعلم من كل صفقة)
    # ------------------------------------------------------------------
    def learn_from_trade(
        self,
        trade_side: str,
        pnl_r: float,
        close_stage: str,
        max_fav_r: float,
        secured_be: bool,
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

        # 1) Update each specialist agent's credibility weight!
        updated_agents = []
        for aid, vote in (council_votes or {}).items():
            if aid not in self.agent_stats or abs(vote) < 0.08:
                continue
            s = self.agent_stats[aid]
            aligned = (vote * trade_dir) > 0
            if (aligned and is_win) or ((not aligned) and is_loss):
                s["correct"] += 1
                s["weight"] = float(np.clip(s["weight"] + 0.05 * wt, 0.35, 2.50))
            elif (aligned and is_loss) or ((not aligned) and is_win):
                s["wrong"] += 1
                s["weight"] = float(np.clip(s["weight"] - 0.05 * wt, 0.35, 2.50))
            if aligned:
                s["total_r"] = round(s["total_r"] + pnl_r * wt, 4)
            self.weights[aid] = s["weight"]
            self._save_agent(aid)
            updated_agents.append(aid)

        # 2) Update Hourly Win-Rate Matrix (تعلّم ساعات الدخول)
        hr = int(hour_utc) % 24
        hs = self.hour_stats.setdefault(hr, {"trades": 0, "wins": 0, "losses": 0, "total_r": 0.0})
        hs["trades"] += 1
        if is_win:
            hs["wins"] += 1
        elif is_loss:
            hs["losses"] += 1
        hs["total_r"] = round(hs["total_r"] + pnl_r, 4)
        self._save_hour(hr)

        # 3) Learn Optimal Securing & Profit-Booking Policy (تعلّم التأمين وحجز الأرباح)
        pol = self.securing_policy
        policy_note = ""
        if close_stage == "SL_HIT" and max_fav_r >= 0.42 and not secured_be:
            # Trade was nicely in profit then reversed into full SL -> learn to secure earlier!
            pol["early_be_r"] = float(np.clip(pol["early_be_r"] - 0.03 * wt, 0.38, 0.80))
            pol["tp1_book_pct"] = float(np.clip(pol["tp1_book_pct"] + 0.02 * wt, 0.40, 0.65))
            policy_note = f"تشديد التأمين المبكر إلى {pol['early_be_r']:.2f}R"
        elif close_stage in ("BE_HIT", "TRAIL_HIT") and pnl_r >= 0.0:
            pol["secure_saves"] += 1.0
            pol["be_lock_usd"] = float(np.clip(pol["be_lock_usd"] + 0.04 * wt, 0.40, 1.50))
            policy_note = f"التأمين حمى الأرباح (+${pol['be_lock_usd']:.2f})"
        elif close_stage == "TP3_HIT" or tp2_hit:
            # Big runner succeeded -> let winners breathe slightly more
            pol["early_be_r"] = float(np.clip(pol["early_be_r"] + 0.015 * wt, 0.38, 0.80))
            pol["tp1_book_pct"] = float(np.clip(pol["tp1_book_pct"] - 0.015 * wt, 0.40, 0.65))
            policy_note = f"تحسين نسبة حجز TP1 إلى {int(pol['tp1_book_pct']*100)}%"

        pol["policy_updates"] += 1.0
        self._save_policy()

        return {
            "agents_updated": len(updated_agents),
            "hour_utc": hr,
            "policy_note": policy_note,
        }

    def council_dashboard_text(self) -> str:
        lines = []
        ordered = sorted(self.agent_stats.items(), key=lambda kv: kv[1]["weight"], reverse=True)
        for aid, s in ordered:
            tot = s["correct"] + s["wrong"]
            acc = (100.0 * s["correct"] / tot) if tot > 0 else 50.0
            lines.append(
                f"• <b>{AGENT_META[aid]['ar']}</b>\n"
                f"   الوزن: <code>{s['weight']:.2f}x</code> | دقة: <b>{acc:.0f}%</b> ({s['correct']}/{tot}) | صافي: <code>{s['total_r']:+.2f}R</code>"
            )
        p = self.securing_policy
        pol_txt = (
            f"• تفعيل التأمين المبكر: عند <code>+{p['early_be_r']:.2f}R</code> (ربح مضمون <code>+${p['be_lock_usd']:.2f}</code>)\n"
            f"• حجز الأرباح عند TP1: <code>{int(p['tp1_book_pct']*100)}%</code> | عند TP2: <code>{int(p['tp2_book_pct']*100)}%</code>\n"
            f"• مسافة التتبع المتحرك (Trailing): <code>${p['trail_dist_usd']:.2f}</code>\n"
            f"• صفقات أنقذها التأمين: <code>{int(p['secure_saves'])}</code> | تحديثات السياسة: <code>{int(p['policy_updates'])}</code>"
        )
        return (
            "🏛️ <b>مجلس الخبراء السبعة — الأوزان والتعلّم الحي</b>\n<blockquote>"
            + "\n".join(lines)
            + "</blockquote>\n\n🛡️ <b>سياسة التأمين وحجز الأرباح المتعلَّمة:</b>\n<blockquote>"
            + pol_txt
            + "</blockquote>"
        )

    def news_clock_dashboard_text(self) -> str:
        cal = self.news_feed.check_window()
        up = cal.get("upcoming") or []
        if up:
            news_lines = [
                f"• {'🔴' if e['impact']=='high' else '🟠'} <code>{e['bg_time']}</code> — {e['title']} (بعد {e['in_min']} د)"
                for e in up
            ]
        else:
            news_lines = ["• لا توجد أخبار USD عالية الخطورة خلال الساعات الأربع القادمة ✅"]

        ranked_h = sorted(
            [(hr, s) for hr, s in self.hour_stats.items() if s["trades"] > 0],
            key=lambda kv: (kv[1]["total_r"], kv[1]["wins"] / max(kv[1]["trades"], 1)),
            reverse=True,
        )
        if ranked_h:
            hr_lines = []
            for hr, s in ranked_h[:6]:
                bg_hr = (hr + 3) % 24
                wr = 100.0 * s["wins"] / max(s["trades"], 1)
                hr_lines.append(
                    f"• الساعة <code>{bg_hr:02d}:00</code> بغداد: صفقات <code>{s['trades']}</code> | نجاح <b>{wr:.0f}%</b> | صافي <b>{s['total_r']:+.2f}R</b>"
                )
        else:
            hr_lines = ["• جاري تجميع إحصائيات ساعات الدخول تلقائياً..."]

        return (
            "📰 <b>تقرير الأخبار الاقتصادية (USD / XAU)</b>\n<blockquote>"
            + "\n".join(news_lines)
            + "</blockquote>\n\n⏰ <b>أفضل ساعات التداول التي تعلّمها البوت:</b>\n<blockquote>"
            + "\n".join(hr_lines)
            + "</blockquote>"
        )
