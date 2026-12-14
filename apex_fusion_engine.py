#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-ULTIMATE v25.0 FUSION ENGINE
Unified Institutional Modules merged into Trading_bot_777:
1. MarketDataClient (Live Yahoo Intraday + Cache + Direct/Tor Fallback)
2. EntryTimingEngine (VWAP + ORB + EMA 9/21/50 + RSI14 + ATR14 + RVOL + Grade)
3. RiskGateEngine (Daily Drawdown Guard + Consecutive Loss Cooldown + Pre-Trade Gate)
4. ExitManagerEngine (Multi-Stage Partial TP + BE + ATR Trailing + Time-Stop)
5. BudgetSizerEngine (Multi-Asset Lot Sizer + Split Entry + Risk Budget)
6. NewsRadarEngine (Live Gold/Fed/Macro RSS + Sentiment + High-Impact Shield)
7. MultiMarketScanner (8-Market Parallel Momentum & Gold-DXY Correlation Scanner)
8. PriceAlertsEngine (SQLite Smart Price Alerts Watcher)
9. TimeMachineBacktester (Walk-Forward Intraday Strategy Simulator)
"""
import os
import re
import math
import time
import html
import json
import sqlite3
import pathlib
import datetime
import threading
import statistics
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

HOME = pathlib.Path.home()
BOT_DIR = HOME / "Trading_bot_777"
DATA_DIR = BOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "apex_pro_stats.db"
ENGINE_LOG = BOT_DIR / "logs" / "engine.log"

BAGHDAD_TZ = datetime.timezone(datetime.timedelta(hours=3))
TOR_PROXIES = {
    "http": "socks5h://127.0.0.1:9050",
    "https": "socks5h://127.0.0.1:9050",
}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "application/json, application/xml, text/xml, */*",
}

SYMBOL_MAP = {
    "XAUUSD": ("GC=F", "الذهب XAUUSD", 10.0, 10.0),
    "GOLD": ("GC=F", "الذهب XAUUSD", 10.0, 10.0),
    "XAGUSD": ("SI=F", "الفضة XAGUSD", 100.0, 50.0),
    "DXY": ("DX-Y.NYB", "مؤشر الدولار DXY", 100.0, 10.0),
    "EURUSD": ("EURUSD=X", "اليورو/دولار", 10000.0, 10.0),
    "GBPUSD": ("GBPUSD=X", "الباوند/دولار", 10000.0, 10.0),
    "USDJPY": ("USDJPY=X", "الدولار/ين", 100.0, 6.7),
    "BTCUSD": ("BTC-USD", "بيتكوين BTCUSD", 1.0, 1.0),
    "NAS100": ("^NDX", "ناسداك NAS100", 1.0, 1.0),
}

WATCHLIST = ["XAUUSD", "XAGUSD", "DXY", "EURUSD", "GBPUSD", "USDJPY", "BTCUSD", "NAS100"]

_HTTP_ORIG = requests.Session.request
_CACHE = {}
_CACHE_LOCK = threading.Lock()


def now_baghdad() -> datetime.datetime:
    return datetime.datetime.now(BAGHDAD_TZ)


def norm_symbol(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9]", "", (raw or "XAUUSD").upper())
    aliases = {
        "XAU": "XAUUSD", "GC": "XAUUSD", "GCF": "XAUUSD", "GOLD": "XAUUSD",
        "XAG": "XAGUSD", "SILVER": "XAGUSD", "SI": "XAGUSD",
        "EUR": "EURUSD", "GBP": "GBPUSD", "JPY": "USDJPY",
        "BTC": "BTCUSD", "BTCUSDT": "BTCUSD",
        "NAS": "NAS100", "US100": "NAS100", "NDX": "NAS100",
        "USDX": "DXY", "DX": "DXY",
    }
    return aliases.get(s, s if s in SYMBOL_MAP else "XAUUSD")


def sym_info(sym: str):
    k = norm_symbol(sym)
    return k, SYMBOL_MAP.get(k, (k, k, 10.0, 10.0))


def fmt_px(px: float, sym: str = "XAUUSD") -> str:
    k = norm_symbol(sym)
    if k in ("EURUSD", "GBPUSD"):
        return f"{px:.5f}"
    if k in ("USDJPY", "DXY", "XAGUSD"):
        return f"{px:.3f}"
    return f"{px:.2f}"


def current_session_info():
    h = datetime.datetime.now(datetime.timezone.utc).hour
    if 0 <= h < 7:
        return "ASIA", "🌏 الجلسة الآسيوية | Asian Session"
    if 7 <= h < 12:
        return "LONDON", "🇬🇧 جلسة لندن | London Session"
    if 12 <= h < 16:
        return "OVERLAP", "🔥 تداخل لندن–نيويورك | LDN–NY Overlap"
    if 16 <= h < 21:
        return "NY", "🇺🇸 جلسة نيويورك | New York Session"
    return "LATE_NY", "🌙 إغلاق نيويورك | Late NY"


_POOLED_SESS = None
_POOLED_LOCK = threading.Lock()


def _get_pooled_sess():
    global _POOLED_SESS
    if _POOLED_SESS is None:
        with _POOLED_LOCK:
            if _POOLED_SESS is None:
                from requests.adapters import HTTPAdapter
                s = requests.Session()
                ad = HTTPAdapter(pool_connections=10, pool_maxsize=16)
                s.mount("http://", ad)
                s.mount("https://", ad)
                _POOLED_SESS = s
    return _POOLED_SESS


def _cache_prune(store: dict, max_items: int = 80, max_age: int = 600):
    now_t = time.time()
    if len(store) > max_items:
        for ck in list(store.keys()):
            if now_t - store[ck][0] > max_age:
                store.pop(ck, None)
        while len(store) > max_items:
            oldest = min(store.items(), key=lambda kv: kv[1][0])[0]
            store.pop(oldest, None)


def _http_get(url: str, timeout: int = 9):
    sess = _get_pooled_sess()
    try:
        r = _HTTP_ORIG(sess, "GET", url, headers=HEADERS, timeout=timeout)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    try:
        r = _HTTP_ORIG(sess, "GET", url, headers=HEADERS, proxies=TOR_PROXIES, timeout=timeout + 5)
        if r.status_code == 200:
            return r
    except Exception:
        pass
    return None


def _init_fusion_db():
    with sqlite3.connect(str(DB_PATH), timeout=15) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("""
            CREATE TABLE IF NOT EXISTS price_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                symbol TEXT NOT NULL,
                op TEXT NOT NULL,
                target REAL NOT NULL,
                note TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                triggered INTEGER DEFAULT 0,
                triggered_at TEXT DEFAULT ''
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS risk_rules (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL
            )
        """)
        defaults = {
            "max_daily_loss_r": "2.5",
            "max_consec_losses": "3",
            "max_daily_trades": "12",
            "cooldown_min": "20",
            "default_balance": "1000",
            "default_risk_pct": "1.0",
        }
        for k, v in defaults.items():
            c.execute("INSERT OR IGNORE INTO risk_rules(k, v) VALUES(?, ?)", (k, v))
        c.commit()


_init_fusion_db()


# =====================================================================
# 1) LIVE MARKET DATA CLIENT (Yahoo Chart JSON + TTL Cache)
# =====================================================================
def fetch_candles(sym: str = "XAUUSD", interval: str = "15m", rng: str = "5d", ttl: int = 35):
    k, (ticker, _, _, _) = sym_info(sym)
    ckey = f"c:{ticker}:{interval}:{rng}"
    now_t = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(ckey)
        if hit and (now_t - hit[0] < ttl):
            return hit[1]

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?interval={interval}&range={rng}"
    r = _http_get(url, timeout=8)
    if not r:
        url2 = f"https://query2.finance.yahoo.com/v8/finance/chart/{ticker}?interval={interval}&range={rng}"
        r = _http_get(url2, timeout=8)
    if not r:
        return []

    try:
        j = r.json()
        res = (j.get("chart") or {}).get("result") or []
        if not res:
            return []
        block = res[0]
        ts_list = block.get("timestamp") or []
        q = ((block.get("indicators") or {}).get("quote") or [{}])[0]
        opens = q.get("open") or []
        highs = q.get("high") or []
        lows = q.get("low") or []
        closes = q.get("close") or []
        vols = q.get("volume") or []
        candles = []
        for i in range(len(ts_list)):
            o, h, l, c = opens[i], highs[i], lows[i], closes[i]
            if None in (o, h, l, c):
                continue
            v = vols[i] if i < len(vols) and vols[i] is not None else 0.0
            candles.append({
                "ts": int(ts_list[i]),
                "o": float(o), "h": float(h), "l": float(l), "c": float(c),
                "v": float(v),
            })
        if candles:
            with _CACHE_LOCK:
                _CACHE[ckey] = (now_t, candles)
        return candles
    except Exception:
        return []


def fetch_last_price(sym: str = "XAUUSD"):
    cs = fetch_candles(sym, interval="5m", rng="1d", ttl=20)
    if not cs:
        cs = fetch_candles(sym, interval="15m", rng="5d", ttl=30)
    return cs[-1]["c"] if cs else None


# =====================================================================
# TECHNICAL INDICATORS CORE (Pure Python — Zero Heavy Dependencies)
# =====================================================================
def calc_ema(vals, period: int):
    if not vals:
        return []
    k = 2.0 / (period + 1.0)
    out = [vals[0]]
    for x in vals[1:]:
        out.append(x * k + out[-1] * (1.0 - k))
    return out


def calc_rsi(closes, period: int = 14) -> float:
    if len(closes) < period + 2:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
    if avg_l == 0:
        return 100.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def calc_atr(candles, period: int = 14) -> float:
    if len(candles) < 3:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["h"], candles[i]["l"], candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return 0.0
    if len(trs) <= period:
        return sum(trs) / len(trs)
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def calc_session_vwap_orb(candles):
    if not candles:
        return 0.0, 0.0, 0.0
    last_day = datetime.datetime.fromtimestamp(candles[-1]["ts"], datetime.timezone.utc).date()
    day_cs = [
        c for c in candles
        if datetime.datetime.fromtimestamp(c["ts"], datetime.timezone.utc).date() == last_day
    ]
    if len(day_cs) < 4:
        day_cs = candles[-24:]

    pv, vv = 0.0, 0.0
    for c in day_cs:
        tp = (c["h"] + c["l"] + c["c"]) / 3.0
        vol = c["v"] if c["v"] > 0 else 1.0
        pv += tp * vol
        vv += vol
    vwap = pv / vv if vv > 0 else day_cs[-1]["c"]

    orb_slice = day_cs[:min(4, len(day_cs))]
    orb_h = max(c["h"] for c in orb_slice)
    orb_l = min(c["l"] for c in orb_slice)
    return vwap, orb_h, orb_l


# =====================================================================
# 2) ENTRY TIMING ENGINE (Merged from trader-entry)
# =====================================================================
def analyze_entry(sym: str = "XAUUSD", intended_side: str = "") -> dict:
    k, (_, ar_name, pip_mult, _) = sym_info(sym)
    cs = fetch_candles(k, interval="15m", rng="5d", ttl=30)
    if len(cs) < 15:
        return {"ok": False, "symbol": k, "error": "بيانات السوق غير متوفرة حالياً"}

    closes = [c["c"] for c in cs]
    vols = [c["v"] for c in cs]
    px = closes[-1]
    prev_px = closes[-2]
    ema9 = calc_ema(closes, 9)[-1]
    ema21 = calc_ema(closes, 21)[-1]
    ema50 = calc_ema(closes, 50)[-1] if len(closes) >= 50 else ema21
    rsi = calc_rsi(closes, 14)
    atr = calc_atr(cs, 14)
    vwap, orb_h, orb_l = calc_session_vwap_orb(cs)

    valid_vols = [v for v in vols[-21:-1] if v > 0]
    rvol = (vols[-1] / (sum(valid_vols) / len(valid_vols))) if (valid_vols and vols[-1] > 0) else 1.0
    vwap_dist_atr = (px - vwap) / atr if atr > 0 else 0.0

    # Directional Score (-100 to +100)
    score = 0
    if ema9 > ema21:
        score += 25
    else:
        score -= 25
    if ema21 > ema50:
        score += 20
    else:
        score -= 20
    if px > vwap:
        score += 20
    else:
        score -= 20
    if px > orb_h:
        score += 15
    elif px < orb_l:
        score -= 15
    if rsi > 55:
        score += 10
    elif rsi < 45:
        score -= 10
    if px > prev_px:
        score += 10
    else:
        score -= 10

    if score >= 35:
        bias = "BUY"
        bias_ar = "🟢 زخم صاعد (BUY)"
    elif score <= -35:
        bias = "SELL"
        bias_ar = "🔴 زخم هابط (SELL)"
    else:
        bias = "NEUTRAL"
        bias_ar = "⚪ عرضي / تذبذب"

    # Evaluate Entry Quality Grade for intended_side (or detected bias)
    side = intended_side.upper() if intended_side.upper() in ("BUY", "SELL") else (bias if bias != "NEUTRAL" else "BUY")
    q = 50
    notes = []
    if side == "BUY":
        if ema9 > ema21 > ema50:
            q += 20; notes.append("ترتيب متوسطات صاعد")
        if px >= vwap and vwap_dist_atr <= 1.8:
            q += 15; notes.append("فوق VWAP بمنطقة صحية")
        elif vwap_dist_atr > 2.4:
            q -= 15; notes.append("ممتد بعيداً فوق VWAP")
        if px > orb_h:
            q += 10; notes.append("اختراق ORB علوي")
        if 45 <= rsi <= 68:
            q += 10
        elif rsi > 74:
            q -= 15; notes.append("تشبع شرائي RSI")
    else:
        if ema9 < ema21 < ema50:
            q += 20; notes.append("ترتيب متوسطات هابط")
        if px <= vwap and vwap_dist_atr >= -1.8:
            q += 15; notes.append("أسفل VWAP بمنطقة صحية")
        elif vwap_dist_atr < -2.4:
            q -= 15; notes.append("ممتد بعيداً أسفل VWAP")
        if px < orb_l:
            q += 10; notes.append("كسر ORB سفلي")
        if 32 <= rsi <= 55:
            q += 10
        elif rsi < 26:
            q -= 15; notes.append("تشبع بيعي RSI")

    if rvol >= 1.25:
        q += 8; notes.append(f"سيولة عالية RVOL {rvol:.1f}x")

    # DXY inverse check for Gold
    dxy_note = ""
    if k == "XAUUSD":
        dxy_cs = fetch_candles("DXY", interval="15m", rng="2d", ttl=45)
        if len(dxy_cs) >= 10:
            dxy_chg = (dxy_cs[-1]["c"] - dxy_cs[-6]["c"]) / dxy_cs[-6]["c"] * 100.0
            if side == "BUY" and dxy_chg < -0.04:
                q += 7; dxy_note = f"الدولار DXY هابط ({dxy_chg:+.2f}%) يدعم الشراء ✅"
            elif side == "SELL" and dxy_chg > 0.04:
                q += 7; dxy_note = f"الدولار DXY صاعد ({dxy_chg:+.2f}%) يدعم البيع ✅"
            elif (side == "BUY" and dxy_chg > 0.08) or (side == "SELL" and dxy_chg < -0.08):
                q -= 8; dxy_note = f"تحذير: DXY معاكس ({dxy_chg:+.2f}%) ⚠️"
            else:
                dxy_note = f"الدولار DXY مستقر ({dxy_chg:+.2f}%)"

    q = max(10, min(100, q))
    if q >= 85:
        grade = "A+"
    elif q >= 72:
        grade = "A"
    elif q >= 58:
        grade = "B"
    else:
        grade = "C"

    atr_pips = atr * pip_mult
    chg_24 = ((px - cs[0]["o"]) / cs[0]["o"] * 100.0) if cs[0]["o"] else 0.0
    return {
        "ok": True,
        "symbol": k,
        "ar_name": ar_name,
        "price": px,
        "ema9": ema9, "ema21": ema21, "ema50": ema50,
        "rsi": rsi, "atr": atr, "atr_pips": atr_pips,
        "vwap": vwap, "vwap_dist_atr": vwap_dist_atr,
        "orb_h": orb_h, "orb_l": orb_l,
        "rvol": rvol, "score": score,
        "bias": bias, "bias_ar": bias_ar,
        "quality": q, "grade": grade,
        "notes": notes, "dxy_note": dxy_note,
        "chg_pct": chg_24,
    }


def format_entry_report(sym: str = "XAUUSD") -> str:
    a = analyze_entry(sym)
    if not a.get("ok"):
        return f"⚠️ تعذر تحليل {html.escape(sym)}: {a.get('error')}"
    k = a["symbol"]
    orb_state = "اختراق علوي 🟢" if a["price"] > a["orb_h"] else ("كسر سفلي 🔴" if a["price"] < a["orb_l"] else "داخل النطاق ⚪")
    vwap_state = "فوق VWAP 🟢" if a["price"] >= a["vwap"] else "تحت VWAP 🔴"
    notes_str = " • ".join(a["notes"][:4]) if a["notes"] else "حركة متوازنة"
    dxy_line = f"\n💵 <b>ترابط الدولار:</b> {a['dxy_note']}" if a["dxy_note"] else ""
    return (
        f"🎯 <b>تحليل توقيت الدخول — {html.escape(a['ar_name'])}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>السعر الحي:</b> <code>{fmt_px(a['price'], k)}</code>  |  <b>التقييم:</b> <code>Grade {a['grade']} ({a['quality']}/100)</code>\n"
        f"🧭 <b>الاتجاه اللحظي:</b> {a['bias_ar']} (Score: <code>{a['score']:+d}</code>)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>VWAP الجلسة:</b> <code>{fmt_px(a['vwap'], k)}</code> ({vwap_state} | <code>{a['vwap_dist_atr']:+.2f} ATR</code>)\n"
        f"📦 <b>نطاق ORB:</b> <code>{fmt_px(a['orb_l'], k)}</code> — <code>{fmt_px(a['orb_h'], k)}</code> ({orb_state})\n"
        f"📈 <b>المتوسطات:</b> EMA9=<code>{fmt_px(a['ema9'], k)}</code> | EMA21=<code>{fmt_px(a['ema21'], k)}</code>\n"
        f"⚡ <b>الزخم والذبذبة:</b> RSI14=<code>{a['rsi']:.1f}</code> | ATR14=<code>{a['atr_pips']:.0f} pips</code> | RVOL=<code>{a['rvol']:.2f}x</code>"
        f"{dxy_line}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🧠 <b>القراءة:</b> {html.escape(notes_str)}\n"
        f"🕒 <code>{now_baghdad().strftime('%H:%M UTC+3')}</code> • <i>APEX Entry Engine</i>"
    )


# =====================================================================
# 3) PRE-TRADE RISK GATE ENGINE (Merged from trader-risk)
# =====================================================================
def get_risk_rules() -> dict:
    out = {
        "max_daily_loss_r": 2.5,
        "max_consec_losses": 3,
        "max_daily_trades": 12,
        "cooldown_min": 20,
        "default_balance": 1000.0,
        "default_risk_pct": 1.0,
    }
    try:
        with sqlite3.connect(str(DB_PATH), timeout=10) as c:
            for k, v in c.execute("SELECT k, v FROM risk_rules").fetchall():
                if k in out:
                    out[k] = float(v)
    except Exception:
        pass
    return out


def set_risk_rule(k: str, v: float):
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        c.execute("INSERT OR REPLACE INTO risk_rules(k, v) VALUES(?, ?)", (k, str(v)))
        c.commit()


def evaluate_risk_gate() -> dict:
    rules = get_risk_rules()
    today = now_baghdad().strftime("%Y-%m-%d")
    rows = []
    try:
        with sqlite3.connect(str(DB_PATH), timeout=10) as c:
            rows = c.execute(
                "SELECT ts, pips, r_mult, status FROM trades WHERE date_str=? ORDER BY ts ASC",
                (today,),
            ).fetchall()
    except Exception:
        pass

    total = len(rows)
    net_r = sum(float(r[2] or 0.0) for r in rows)
    net_pips = sum(float(r[1] or 0.0) for r in rows)
    consec_losses = 0
    for r in reversed(rows):
        if float(r[2] or 0.0) < -0.05 or float(r[1] or 0.0) < -2:
            consec_losses += 1
        else:
            break

    reasons = []
    status = "PASS"
    badge = "🟢 PASS (آمن للتداول)"
    if net_r <= -rules["max_daily_loss_r"]:
        status = "BLOCK"
        badge = "🔴 BLOCK (وصلت حد الخسارة اليومي)"
        reasons.append(f"تجاوز حد السحب اليومي ({net_r:.2f}R / -{rules['max_daily_loss_r']:.1f}R)")
    elif consec_losses >= int(rules["max_consec_losses"]):
        status = "BLOCK"
        badge = "🔴 BLOCK (خسائر متتالية — تبريد إجباري)"
        reasons.append(f"{consec_losses} خسائر متتالية (الحد الأقصى {int(rules['max_consec_losses'])})")
    elif total >= int(rules["max_daily_trades"]):
        status = "CAUTION"
        badge = "🟡 CAUTION (كثرة صفقات اليوم)"
        reasons.append(f"عدد صفقات اليوم مرتفع ({total}/{int(rules['max_daily_trades'])})")
    elif net_r <= -(rules["max_daily_loss_r"] * 0.65):
        status = "CAUTION"
        badge = "🟡 CAUTION (اقتربت من الحد اليومي)"
        reasons.append("خفّض حجم المخاطرة إلى النصف (0.5%)")

    news = fetch_gold_news(limit=5)
    if news.get("high_impact"):
        if status == "PASS":
            status = "CAUTION"
            badge = "🟡 CAUTION (خبر اقتصادي عالي التأثير)"
        reasons.append("أخبار ماكرو قوية نشطة — انتبه للسبريد والانزلاق")

    rem_r = max(0.0, rules["max_daily_loss_r"] + net_r)
    return {
        "status": status,
        "badge": badge,
        "today_trades": total,
        "net_r": net_r,
        "net_pips": net_pips,
        "consec_losses": consec_losses,
        "remaining_r": rem_r,
        "rules": rules,
        "reasons": reasons or ["كل فلاتر المخاطر والانضباط خضراء ✅"],
    }


def format_risk_report() -> str:
    g = evaluate_risk_gate()
    r = g["rules"]
    rs = "\n".join(f"• {html.escape(x)}" for x in g["reasons"])
    return (
        "🛡️ <b>درع المخاطر قبل الصفقة — APEX Risk Gate</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🚦 <b>القرار الفوري:</b> {g['badge']}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📉 <b>صافي اليوم:</b> <code>{g['net_r']:+.2f}R</code> (<code>{g['net_pips']:+.1f} pips</code>)\n"
        f"🔋 <b>رصيد المخاطرة المتبقي اليوم:</b> <code>{g['remaining_r']:.2f}R</code> من <code>{r['max_daily_loss_r']:.1f}R</code>\n"
        f"🔢 <b>صفقات اليوم:</b> <code>{g['today_trades']} / {int(r['max_daily_trades'])}</code>\n"
        f"⛓️ <b>خسائر متتالية حالية:</b> <code>{g['consec_losses']} / {int(r['max_consec_losses'])}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📋 <b>التوصية التنفيذية:</b>\n{rs}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 لتعديل حد الخسارة اليومي أرسل: <code>/risk set 3.0</code>"
    )


# =====================================================================
# 4) DYNAMIC EXIT & TRADE MANAGER (Merged from trader-exit)
# =====================================================================
def build_exit_plan(side: str, entry: float, sl: float, sym: str = "XAUUSD") -> dict:
    k, (_, ar_name, pip_mult, _) = sym_info(sym)
    side = side.upper()
    risk = abs(entry - sl)
    if risk <= 0:
        return {"ok": False, "error": "مسافة الستوب يجب أن تكون أكبر من صفر"}
    sign = 1.0 if side == "BUY" else -1.0
    sl_pips = risk * pip_mult
    tp1 = entry + sign * (risk * 1.0)
    tp2 = entry + sign * (risk * 2.0)
    tp3 = entry + sign * (risk * 3.2)
    be_px = entry + sign * (2.0 / pip_mult)
    trail_dist = risk * 0.75
    sess_code, _ = current_session_info()
    time_stop_min = 35 if sess_code in ("OVERLAP", "NY", "LONDON") else 55
    return {
        "ok": True, "symbol": k, "ar_name": ar_name, "side": side,
        "entry": entry, "sl": sl, "sl_pips": sl_pips,
        "be_px": be_px, "tp1": tp1, "tp2": tp2, "tp3": tp3,
        "trail_pips": trail_dist * pip_mult,
        "time_stop_min": time_stop_min,
    }


def format_exit_plan_text(args_text: str = "") -> str:
    m = re.search(r"\b(BUY|SELL)\b\s+([0-9.]+)\s+([0-9.]+)(?:\s+([A-Za-z0-9]+))?", args_text, re.I)
    if not m:
        return (
            "🧭 <b>مهندس الخروج وإدارة الصفقة (Dynamic Exit)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "أرسل الاتجاه وسعر الدخول والستوب ليحسب لك خطة الأهداف والتأمين:\n"
            "<code>/exit BUY 3725.5 3717.5</code>\n"
            "<code>/exit SELL 3730 3738 XAUUSD</code>"
        )
    side, entry, sl, sym = m.group(1).upper(), float(m.group(2)), float(m.group(3)), m.group(4) or "XAUUSD"
    p = build_exit_plan(side, entry, sl, sym)
    if not p.get("ok"):
        return f"⚠️ {p.get('error')}"
    k = p["symbol"]
    return (
        f"🧭 <b>خطة الخروج المؤسسية — {p['side']} {k}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🎯 <b>الدخول:</b> <code>{fmt_px(p['entry'], k)}</code> | 🛑 <b>الستوب:</b> <code>{fmt_px(p['sl'], k)}</code> (<code>{p['sl_pips']:.0f} pips</code>)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🥇 <b>المرحلة 1 (1.0R) — <code>{fmt_px(p['tp1'], k)}</code>:</b>\n"
        f"   • أغلق <code>40%</code> من العقد وحرّك الستوب للتأمين <code>{fmt_px(p['be_px'], k)}</code>\n"
        f"🥈 <b>المرحلة 2 (2.0R) — <code>{fmt_px(p['tp2'], k)}</code>:</b>\n"
        f"   • أغلق <code>40%</code> وفعّل ملاحقة ربح <code>{p['trail_pips']:.0f} pips</code>\n"
        f"🥉 <b>المرحلة 3 (3.2R) — <code>{fmt_px(p['tp3'], k)}</code>:</b>\n"
        "   • اترك <code>20%</code> Runner لاصطياد الامتداد\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"⏱️ <b>وقف الوقت (Time-Stop):</b> إذا بقيت الصفقة عالقة دون حركة واضحة لمدة <code>{p['time_stop_min']} دقيقة</code> قلّص المخاطرة."
    )


# =====================================================================
# 5) RISK BUDGET & MULTI-ASSET LOT SIZER (Merged from trader-budget)
# =====================================================================
def format_budget_calc(args_text: str = "") -> str:
    tokens = (args_text or "").split()
    nums = [float(x) for x in re.findall(r"[0-9]+(?:\.[0-9]+)?", args_text or "")]
    sym = "XAUUSD"
    for t in tokens:
        if re.fullmatch(r"[A-Za-z]{3,8}[0-9]*", t) and not t.isdigit():
            sym = norm_symbol(t)
            break

    rules = get_risk_rules()
    if len(nums) >= 3:
        bal, rpct, sl_pips = nums[0], nums[1], nums[2]
    elif len(nums) == 1:
        bal, rpct, sl_pips = rules["default_balance"], rules["default_risk_pct"], nums[0]
    else:
        return (
            "🧮 <b>حاسبة الميزانية واللوت الذكية (Multi-Asset Budget)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "الصيغة: <code>/calc الرصيد المخاطرة% نقاط_الستوب [الزوج]</code>\n\n"
            "📌 <b>أمثلة جاهزة:</b>\n"
            "• ذهب (رصيد 1000$، مخاطرة 1%، ستوب 80 نقطة):\n  <code>/calc 1000 1 80</code>\n"
            "• يورو/دولار (رصيد 500$، مخاطرة 1%، ستوب 25 نقطة):\n  <code>/calc 500 1 25 EURUSD</code>\n"
            "• حساب سريع للذهب بـ 60 نقطة ستوب:\n  <code>/calc 60</code>"
        )

    k, (_, ar_name, _, pip_val_per_lot) = sym_info(sym)
    if bal <= 0 or rpct <= 0 or sl_pips <= 0:
        return "⚠️ أدخل أرقاماً موجبة صحيحة."
    risk_usd = bal * (rpct / 100.0)
    raw_lot = risk_usd / (sl_pips * pip_val_per_lot)
    rec_lot = max(0.01, math.floor(raw_lot * 100.0) / 100.0)
    half_lot = max(0.01, round(rec_lot / 2.0, 2))
    daily_cap_usd = risk_usd * rules["max_daily_loss_r"]
    g = evaluate_risk_gate()
    rem_usd = max(0.0, g["remaining_r"] * risk_usd)
    return (
        f"🧮 <b>حاسبة الميزانية واللوت — {html.escape(ar_name)}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>رأس المال:</b> <code>${bal:,.2f}</code> | <b>المخاطرة:</b> <code>{rpct:.2f}%</code> (<code>${risk_usd:,.2f}</code>)\n"
        f"🛑 <b>مسافة الستوب:</b> <code>{sl_pips:.0f} pips</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"✅ <b>اللوت الموصى به (MT5):</b> <code>{rec_lot:.2f} Lot</code> <i>(الدقيق: {raw_lot:.3f})</i>\n"
        f"🔀 <b>خطة الدخول المقسّم:</b> <code>{half_lot:.2f}</code> ماركت + <code>{half_lot:.2f}</code> أمر معلق\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🛡️ <b>سقف الخسارة اليومي ({rules['max_daily_loss_r']:.1f}R):</b> <code>${daily_cap_usd:,.2f}</code>\n"
        f"🔋 <b>الميزانية المتبقية اليوم:</b> <code>${rem_usd:,.2f}</code> ({g['badge']})"
    )


# =====================================================================
# 6) LIVE NEWS & MACRO CATALYST RADAR (Merged from trader-news)
# =====================================================================
BULL_KW = ("rate cut", "dovish", "war", "conflict", "tension", "safe haven", "safe-haven",
           "gold rallies", "gold jumps", "gold surges", "gold climbs", "gold rises", "dollar falls", "dollar weakens", "record high")
BEAR_KW = ("rate hike", "hawkish", "gold falls", "gold drops", "gold slips", "gold slides",
           "dollar surges", "dollar rallies", "yields jump", "strong jobs", "hotter inflation")
HIGH_IMPACT_KW = ("fomc", "cpi", "nfp", "powell", "payroll", "interest rate", "fed ", "federal reserve", "pce", "gdp", "tariff", "central bank")


def fetch_gold_news(limit: int = 7) -> dict:
    now_t = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get("gold_news")
        if hit and (now_t - hit[0] < 300):
            return hit[1]

    feeds = [
        "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F,DX-Y.NYB&region=US&lang=en-US",
        "https://news.google.com/rss/search?q=gold+price+OR+XAUUSD+OR+federal+reserve&hl=en-US&gl=US&ceid=US:en",
    ]
    items = []
    seen = set()
    for url in feeds:
        r = _http_get(url, timeout=8)
        if not r:
            continue
        try:
            root = ET.fromstring(r.content)
            for it in root.findall(".//item"):
                title = (it.findtext("title") or "").strip()
                pub = (it.findtext("pubDate") or "").strip()
                if not title or title.lower() in seen:
                    continue
                seen.add(title.lower())
                low = title.lower()
                b_hit = any(k in low for k in BULL_KW)
                s_hit = any(k in low for k in BEAR_KW)
                hi = any(k in low for k in HIGH_IMPACT_KW)
                sent = 1 if (b_hit and not s_hit) else (-1 if (s_hit and not b_hit) else 0)
                items.append({"title": title, "pub": pub[:22], "sent": sent, "hi": hi})
                if len(items) >= limit:
                    break
        except Exception:
            pass
        if len(items) >= limit:
            break

    bull_n = sum(1 for x in items if x["sent"] > 0)
    bear_n = sum(1 for x in items if x["sent"] < 0)
    hi_n = sum(1 for x in items if x["hi"])
    if bull_n > bear_n:
        mood = "🟢 إيجابي للذهب (Bullish)"
    elif bear_n > bull_n:
        mood = "🔴 ضاغط على الذهب (Bearish)"
    else:
        mood = "⚪ متوازن / ترقّب (Neutral)"

    out = {"items": items, "bull": bull_n, "bear": bear_n, "high_impact": hi_n >= 2, "hi_count": hi_n, "mood": mood}
    with _CACHE_LOCK:
        _CACHE["gold_news"] = (now_t, out)
    return out


def format_news_report() -> str:
    n = fetch_gold_news(limit=7)
    if not n["items"]:
        return "📰 لم يتم العثور على أخبار حية حالياً (تحقق من الاتصال)."
    shield = "⚠️ <b>درع الأخبار نشط:</b> توجد عناوين فدرالي/ماكرو مؤثرة — التزم بإدارة مخاطر مشددة." if n["high_impact"] else "✅ لا توجد صدمة إخبارية طارئة حالياً."
    lines = [
        "📰 <b>رادار أخبار الذهب والماكرو — APEX News Radar</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"🌡️ <b>المزاج الإخباري:</b> {n['mood']} (🟢 {n['bull']} | 🔴 {n['bear']})",
        f"{shield}",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for it in n["items"][:6]:
        ic = "🟢" if it["sent"] > 0 else ("🔴" if it["sent"] < 0 else "⚪")
        fl = "⚡ " if it["hi"] else ""
        lines.append(f"{ic} {fl}{html.escape(it['title'][:105])}")
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append(f"🕒 <code>{now_baghdad().strftime('%H:%M UTC+3')}</code> • <i>تحديث تلقائي كل 5 دقائق</i>")
    return "\n".join(lines)


# =====================================================================
# 7) MULTI-MARKET MOMENTUM SCANNER (Merged from trader-scanner)
# =====================================================================
def format_scanner_report() -> str:
    results = []
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(analyze_entry, s): s for s in WATCHLIST}
        for f in as_completed(futs):
            try:
                a = f.result()
                if a.get("ok"):
                    results.append(a)
            except Exception:
                pass
    if not results:
        return "📡 تعذر جلب بيانات الماسح حالياً."
    results.sort(key=lambda x: abs(x["score"]), reverse=True)
    by_sym = {x["symbol"]: x for x in results}
    corr_note = ""
    if "XAUUSD" in by_sym and "DXY" in by_sym:
        g_s, d_s = by_sym["XAUUSD"]["score"], by_sym["DXY"]["score"]
        if g_s > 20 and d_s < -20:
            corr_note = "✅ <b>تأكيد مؤسسي:</b> الذهب صاعد والدولار هابط (ترابط مثالي)"
        elif g_s < -20 and d_s > 20:
            corr_note = "✅ <b>تأكيد مؤسسي:</b> الذهب هابط والدولار صاعد (ترابط مثالي)"
        else:
            corr_note = "⚖️ <b>الترابط الذهب/DXY:</b> حركة مستقلة أو متذبذبة حالياً"

    lines = [
        "📡 <b>الماسح الذكي متعدد الأسواق — APEX Scanner</b>",
        "━━━━━━━━━━━━━━━━━━━━",
    ]
    for a in results:
        ic = "🟢" if a["bias"] == "BUY" else ("🔴" if a["bias"] == "SELL" else "⚪")
        lines.append(
            f"{ic} <b>{a['symbol']:<6}</b> <code>{fmt_px(a['price'], a['symbol'])}</code> "
            f"| <code>{a['grade']}</code> | RSI <code>{a['rsi']:.0f}</code> | Sc <code>{a['score']:+d}</code>"
        )
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    if corr_note:
        lines.append(corr_note)
    top = results[0]
    lines.append(f"🏆 <b>أقوى زخم الآن:</b> <code>{top['symbol']}</code> ({top['bias_ar']} — Grade <code>{top['grade']}</code>)")
    lines.append(f"🕒 <code>{now_baghdad().strftime('%H:%M UTC+3')}</code> • للتفاصيل أرسل <code>/entry {top['symbol']}</code>")
    return "\n".join(lines)


# =====================================================================
# 8) SMART PRICE ALERTS ENGINE (Merged from trader-alerts)
# =====================================================================
def add_price_alert(chat_id: int, args_text: str) -> str:
    m = re.search(r"([A-Za-z0-9]+)\s*([<>]|above|below|فوق|تحت)\s*([0-9]+(?:\.[0-9]+)?)(?:\s+(.*))?", args_text or "", re.I)
    if not m:
        return (
            "🔔 <b>نظام التنبيهات السعرية الذكي (APEX Alerts)</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "لإضافة تنبيه فوري عند وصول السعر:\n"
            "• <code>/alert XAUUSD > 3750 اختراق قمة</code>\n"
            "• <code>/alert XAUUSD < 3700 منطقة دعم</code>\n"
            "• <code>/alert BTCUSD > 100000</code>\n\n"
            "📋 لعرض تنبيهاتك: <code>/alerts</code>\n"
            "🗑️ لحذف تنبيه: <code>/delalert رقم_التنبيه</code>"
        )
    sym = norm_symbol(m.group(1))
    op_raw = m.group(2).lower()
    op = ">" if op_raw in (">", "above", "فوق") else "<"
    target = float(m.group(3))
    note = (m.group(4) or "").strip()[:80]
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        cur = c.execute(
            "INSERT INTO price_alerts(chat_id, symbol, op, target, note, created_at) VALUES(?,?,?,?,?,?)",
            (int(chat_id), sym, op, target, note, now_baghdad().strftime("%Y-%m-%d %H:%M")),
        )
        aid = cur.lastrowid
        c.commit()
    cur_px = fetch_last_price(sym)
    px_txt = f"\n💰 السعر الحالي: <code>{fmt_px(cur_px, sym)}</code>" if cur_px else ""
    dir_txt = "أعلى من" if op == ">" else "أقل من"
    return (
        f"✅ <b>تم تفعيل التنبيه رقم #{aid}</b>\n"
        f"🔔 <code>{sym}</code> {dir_txt} <code>{fmt_px(target, sym)}</code>"
        f"{px_txt}"
        + (f"\n📝 ملاحظة: {html.escape(note)}" if note else "")
    )


def list_price_alerts(chat_id: int) -> str:
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        rows = c.execute(
            "SELECT id, symbol, op, target, note FROM price_alerts WHERE chat_id=? AND triggered=0 ORDER BY id DESC",
            (int(chat_id),),
        ).fetchall()
    if not rows:
        return "🔕 لا توجد تنبيهات سعرية نشطة حالياً.\nلإضافة تنبيه: <code>/alert XAUUSD > 3750</code>"
    lines = ["🔔 <b>تنبيهاتك السعرية النشطة:</b>", "━━━━━━━━━━━━━━━━━━━━"]
    for aid, sym, op, tgt, note in rows[:20]:
        ic = "📈" if op == ">" else "📉"
        nt = f" — {html.escape(note)}" if note else ""
        lines.append(f"{ic} <code>#{aid}</code> | <b>{sym}</b> <code>{op} {fmt_px(tgt, sym)}</code>{nt}")
    lines.append("━━━━━━━━━━━━━━━━━━━━")
    lines.append("🗑️ للحذف أرسل: <code>/delalert رقم_التنبيه</code>")
    return "\n".join(lines)


def delete_price_alert(chat_id: int, args_text: str) -> str:
    m = re.search(r"(\d+)", args_text or "")
    if not m:
        return "⚠️ اكتب رقم التنبيه مثل: <code>/delalert 1</code>"
    aid = int(m.group(1))
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        cur = c.execute("DELETE FROM price_alerts WHERE id=? AND chat_id=?", (aid, int(chat_id)))
        c.commit()
    return f"🗑️ تم حذف التنبيه <code>#{aid}</code> ✅" if cur.rowcount else f"❌ لم يتم العثور على التنبيه <code>#{aid}</code>"


def poll_triggered_alerts():
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        rows = c.execute(
            "SELECT id, chat_id, symbol, op, target, note FROM price_alerts WHERE triggered=0"
        ).fetchall()
    if not rows:
        return []
    syms = sorted({r[2] for r in rows})
    prices = {}
    for s in syms:
        px = fetch_last_price(s)
        if px is not None:
            prices[s] = px
    fired = []
    now_s = now_baghdad().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        for aid, cid, sym, op, tgt, note in rows:
            px = prices.get(sym)
            if px is None:
                continue
            hit = (op == ">" and px >= tgt) or (op == "<" and px <= tgt)
            if hit:
                c.execute("UPDATE price_alerts SET triggered=1, triggered_at=? WHERE id=?", (now_s, aid))
                fired.append({
                    "id": aid, "chat_id": cid, "symbol": sym,
                    "op": op, "target": tgt, "price": px, "note": note,
                })
        c.commit()
    return fired


# =====================================================================
# 9) TIME-MACHINE INTRADAY BACKTESTER (Merged from trader-timemachine)
# =====================================================================
def run_timemachine(args_text: str = "") -> str:
    days = 14
    sym = "XAUUSD"
    for t in (args_text or "").split():
        if t.isdigit():
            days = max(3, min(30, int(t)))
        elif re.fullmatch(r"[A-Za-z]{3,8}[0-9]*", t):
            sym = norm_symbol(t)

    k, (_, ar_name, pip_mult, _) = sym_info(sym)
    interval = "15m" if days <= 20 else "1h"
    cs = fetch_candles(k, interval=interval, rng=f"{days}d", ttl=120)
    if len(cs) < 35:
        return f"⏳ بيانات تاريخية غير كافية لاختبار {k} خلال {days} يوماً."

    closes = [c["c"] for c in cs]
    e9 = calc_ema(closes, 9)
    e21 = calc_ema(closes, 21)
    trades = []
    sess_r = {"ASIA": 0.0, "LONDON": 0.0, "NY": 0.0}
    pos = None

    for i in range(35, len(cs)):
        c = cs[i]
        # Rolling VWAP over last 24 bars
        win = cs[i - 24:i + 1]
        pv = sum(((x["h"] + x["l"] + x["c"]) / 3.0) * (x["v"] if x["v"] > 0 else 1.0) for x in win)
        vv = sum((x["v"] if x["v"] > 0 else 1.0) for x in win)
        vwap = pv / vv if vv > 0 else c["c"]
        atr = calc_atr(cs[i - 20:i + 1], 14)
        if atr <= 0:
            continue

        if pos is not None:
            # Check SL / TP1 / TP2
            if pos["side"] == "BUY":
                if not pos["tp1_hit"] and c["h"] >= pos["tp1"]:
                    pos["tp1_hit"] = True
                    pos["sl"] = pos["entry"]  # Breakeven
                if c["l"] <= pos["sl"]:
                    r_res = 0.5 if pos["tp1_hit"] else -1.0
                    trades.append((r_res, r_res * pos["risk"] * pip_mult, pos["sess"]))
                    pos = None
                elif c["h"] >= pos["tp2"]:
                    trades.append((1.5, 1.5 * pos["risk"] * pip_mult, pos["sess"]))
                    pos = None
            else:
                if not pos["tp1_hit"] and c["l"] <= pos["tp1"]:
                    pos["tp1_hit"] = True
                    pos["sl"] = pos["entry"]
                if c["h"] >= pos["sl"]:
                    r_res = 0.5 if pos["tp1_hit"] else -1.0
                    trades.append((r_res, r_res * pos["risk"] * pip_mult, pos["sess"]))
                    pos = None
                elif c["l"] <= pos["tp2"]:
                    trades.append((1.5, 1.5 * pos["risk"] * pip_mult, pos["sess"]))
                    pos = None
            continue

        rsi = calc_rsi(closes[i - 25:i + 1], 14)
        hr = datetime.datetime.fromtimestamp(c["ts"], datetime.timezone.utc).hour
        sess = "ASIA" if hr < 7 else ("LONDON" if hr < 13 else "NY")
        risk = atr * 1.45

        buy_sig = (e9[i - 1] <= e21[i - 1] and e9[i] > e21[i] and c["c"] > vwap and 46 <= rsi <= 68)
        sell_sig = (e9[i - 1] >= e21[i - 1] and e9[i] < e21[i] and c["c"] < vwap and 32 <= rsi <= 54)
        if buy_sig:
            pos = {"side": "BUY", "entry": c["c"], "risk": risk, "sl": c["c"] - risk, "tp1": c["c"] + risk, "tp2": c["c"] + risk * 2.0, "tp1_hit": False, "sess": sess}
        elif sell_sig:
            pos = {"side": "SELL", "entry": c["c"], "risk": risk, "sl": c["c"] + risk, "tp1": c["c"] - risk, "tp2": c["c"] - risk * 2.0, "tp1_hit": False, "sess": sess}

    if not trades:
        return f"⏳ لم تتحقق شروط الدخول الصارمة على {k} خلال آخر {days} يوماً."

    total = len(trades)
    wins = sum(1 for r, _, _ in trades if r > 0)
    losses = sum(1 for r, _, _ in trades if r < 0)
    net_r = sum(r for r, _, _ in trades)
    net_pips = sum(p for _, p, _ in trades)
    gross_w = sum(r for r, _, _ in trades if r > 0)
    gross_l = abs(sum(r for r, _, _ in trades if r < 0))
    pf = (gross_w / gross_l) if gross_l > 0 else gross_w

    eq, peak, max_dd = 0.0, 0.0, 0.0
    for r, _, s in trades:
        eq += r
        peak = max(peak, eq)
        max_dd = max(max_dd, peak - eq)
        sess_r[s] = sess_r.get(s, 0.0) + r
    best_sess = max(sess_r.items(), key=lambda x: x[1])[0]
    wr = wins / total * 100.0
    return (
        f"⏳ <b>آلة الزمن (Backtest) — {html.escape(ar_name)}</b>\n"
        f"📅 <b>المدة:</b> آخر <code>{days} يوم</code> | <b>الفريم:</b> <code>{interval}</code> | <b>الشموع:</b> <code>{len(cs)}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>الصفقات:</b> <code>{total}</code> (✅ {wins} | ❌ {losses})\n"
        f"🎯 <b>نسبة النجاح:</b> <code>{wr:.1f}%</code> | <b>عامل الربح (PF):</b> <code>{pf:.2f}</code>\n"
        f"💎 <b>صافي العائد:</b> <code>{net_r:+.2f}R</code> (<code>{net_pips:+.0f} pips</code>)\n"
        f"📉 <b>أقصى تراجع (Max DD):</b> <code>-{max_dd:.2f}R</code>\n"
        f"🏆 <b>أقوى جلسة:</b> <code>{best_sess}</code> (<code>{sess_r[best_sess]:+.2f}R</code>)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 جرب أيضاً: <code>/backtest 20 XAUUSD</code> أو <code>/backtest 14 BTCUSD</code>"
    )

# [APEX_MULTI_FEED_START]
_MULTI_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}
_LAST_SOURCE = {}

def _m_get(url: str, timeout: int = 6, allow_tor: bool = True):
    sess = _get_pooled_sess()
    try:
        r = _HTTP_ORIG(sess, "GET", url, headers=_MULTI_HEADERS, timeout=timeout)
        if r.status_code == 200 and r.content:
            return r
    except Exception:
        pass
    if allow_tor:
        try:
            r = _HTTP_ORIG(sess, "GET", url, headers=_MULTI_HEADERS, proxies=TOR_PROXIES, timeout=timeout + 5)
            if r.status_code == 200 and r.content:
                return r
        except Exception:
            pass
    return None

def _calc_limit(interval: str, rng: str) -> int:
    md = re.search(r"(\d+)\s*d", rng or "")
    mm = re.search(r"(\d+)\s*mo", rng or "")
    days = int(md.group(1)) if md else (int(mm.group(1)) * 30 if mm else 5)
    per_day = 288 if interval == "5m" else (96 if interval == "15m" else 24)
    return max(90, min(800, days * per_day))

def _parse_yahoo_json(r):
    try:
        j = r.json()
        res = (j.get("chart") or {}).get("result") or []
        if not res:
            return []
        blk = res[0]
        ts = blk.get("timestamp") or []
        q = ((blk.get("indicators") or {}).get("quote") or [{}])[0]
        o, h, l, c, v = q.get("open") or [], q.get("high") or [], q.get("low") or [], q.get("close") or [], q.get("volume") or []
        out = []
        for i in range(len(ts)):
            if i >= len(c) or None in (o[i], h[i], l[i], c[i]):
                continue
            vv = v[i] if i < len(v) and v[i] is not None else 0.0
            out.append({"ts": int(ts[i]), "o": float(o[i]), "h": float(h[i]), "l": float(l[i]), "c": float(c[i]), "v": float(vv)})
        return out
    except Exception:
        return []

def _src_yahoo(sym: str, interval: str, rng: str):
    k, (ticker, _, _, _) = sym_info(sym)
    tickers = ["GC=F", "XAUUSD=X"] if k == "XAUUSD" else (["SI=F", "XAGUSD=X"] if k == "XAGUSD" else [ticker])
    for tk in tickers:
        for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
            r = _m_get(f"https://{host}/v8/finance/chart/{tk}?interval={interval}&range={rng}", timeout=5, allow_tor=False)
            if r:
                cs = _parse_yahoo_json(r)
                if len(cs) >= 15:
                    return cs, f"Yahoo({tk})"
    return [], ""

def _src_okx(sym: str, interval: str, rng: str):
    mp = {"XAUUSD": "XAUT-USDT", "BTCUSD": "BTC-USDT"}
    inst = mp.get(norm_symbol(sym))
    if not inst:
        return [], ""
    bar = "1H" if interval == "1h" else ("5m" if interval == "5m" else "15m")
    lim = min(300, _calc_limit(interval, rng))
    r = _m_get(f"https://www.okx.com/api/v5/market/candles?instId={inst}&bar={bar}&limit={lim}", timeout=6, allow_tor=True)
    if not r:
        return [], ""
    try:
        rows = (r.json().get("data") or [])
        out = []
        for x in reversed(rows):
            out.append({"ts": int(x[0]) // 1000, "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "v": float(x[5])})
        return (out, f"OKX({inst})") if len(out) >= 15 else ([], "")
    except Exception:
        return [], ""

def _src_binance(sym: str, interval: str, rng: str):
    mp = {"XAUUSD": "PAXGUSDT", "BTCUSD": "BTCUSDT", "EURUSD": "EURUSDT"}
    bs = mp.get(norm_symbol(sym))
    if not bs:
        return [], ""
    iv = interval if interval in ("5m", "15m", "1h") else "15m"
    lim = min(1000, _calc_limit(iv, rng))
    r = _m_get(f"https://data-api.binance.vision/api/v3/klines?symbol={bs}&interval={iv}&limit={lim}", timeout=6, allow_tor=True)
    if not r:
        return [], ""
    try:
        rows = r.json()
        if not isinstance(rows, list):
            return [], ""
        out = [{"ts": int(x[0]) // 1000, "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "v": float(x[5])} for x in rows]
        return (out, f"Binance({bs})") if len(out) >= 15 else ([], "")
    except Exception:
        return [], ""

def _src_kraken(sym: str, interval: str, rng: str):
    mp = {"XAUUSD": "PAXGUSD", "BTCUSD": "XBTUSD", "EURUSD": "EURUSD", "GBPUSD": "GBPUSD", "USDJPY": "USDJPY"}
    kp = mp.get(norm_symbol(sym))
    if not kp:
        return [], ""
    iv = 5 if interval == "5m" else (60 if interval == "1h" else 15)
    r = _m_get(f"https://api.kraken.com/0/public/OHLC?pair={kp}&interval={iv}", timeout=6, allow_tor=True)
    if not r:
        return [], ""
    try:
        res = (r.json().get("result") or {})
        rows = next((v for kk, v in res.items() if kk != "last" and isinstance(v, list)), [])
        lim = _calc_limit(interval, rng)
        rows = rows[-lim:]
        out = [{"ts": int(x[0]), "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "v": float(x[6])} for x in rows]
        return (out, f"Kraken({kp})") if len(out) >= 15 else ([], "")
    except Exception:
        return [], ""

def _src_bybit(sym: str, interval: str, rng: str):
    mp = {"XAUUSD": "PAXGUSDT", "BTCUSD": "BTCUSDT"}
    bs = mp.get(norm_symbol(sym))
    if not bs:
        return [], ""
    iv = "5" if interval == "5m" else ("60" if interval == "1h" else "15")
    lim = min(200, _calc_limit(interval, rng))
    r = _m_get(f"https://api.bybit.com/v5/market/kline?category=spot&symbol={bs}&interval={iv}&limit={lim}", timeout=6, allow_tor=True)
    if not r:
        return [], ""
    try:
        rows = ((r.json().get("result") or {}).get("list") or [])
        out = [{"ts": int(x[0]) // 1000, "o": float(x[1]), "h": float(x[2]), "l": float(x[3]), "c": float(x[4]), "v": float(x[5])} for x in reversed(rows)]
        return (out, f"Bybit({bs})") if len(out) >= 15 else ([], "")
    except Exception:
        return [], ""

def _src_stooq(sym: str):
    mp = {
        "XAUUSD": "xauusd", "XAGUSD": "xagusd", "DXY": "dx.f",
        "EURUSD": "eurusd", "GBPUSD": "gbpusd", "USDJPY": "usdjpy",
        "BTCUSD": "btc.v", "NAS100": "^ndq",
    }
    st = mp.get(norm_symbol(sym))
    if not st:
        return [], ""
    r = _m_get(f"https://stooq.com/q/d/l/?s={st}&i=d", timeout=6, allow_tor=True)
    if not r:
        return [], ""
    try:
        lines = [ln.strip() for ln in r.text.splitlines() if ln.strip()]
        if len(lines) < 20 or "Date,Open" not in lines[0]:
            return [], ""
        out = []
        for ln in lines[-120:]:
            if ln.startswith("Date"):
                continue
            p = ln.split(",")
            if len(p) < 5:
                continue
            ts = int(datetime.datetime.strptime(p[0], "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc).timestamp())
            vol = float(p[5]) if len(p) > 5 and p[5] else 100.0
            out.append({"ts": ts, "o": float(p[1]), "h": float(p[2]), "l": float(p[3]), "c": float(p[4]), "v": vol})
        return (out, f"Stooq({st})") if len(out) >= 15 else ([], "")
    except Exception:
        return [], ""

def fetch_candles(sym: str = "XAUUSD", interval: str = "15m", rng: str = "5d", ttl: int = 35):
    k = norm_symbol(sym)
    ckey = f"mf:{k}:{interval}:{rng}"
    now_t = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(ckey)
        if hit and (now_t - hit[0] < ttl):
            return hit[1]

    # أولوية المصادر: سريعة ومضمونة 24/7 للذهب والكريبتو والفوركس
    if k in ("XAUUSD", "BTCUSD"):
        chain = [
            lambda: _src_okx(k, interval, rng),
            lambda: _src_binance(k, interval, rng),
            lambda: _src_kraken(k, interval, rng),
            lambda: _src_bybit(k, interval, rng),
            lambda: _src_yahoo(k, interval, rng),
            lambda: _src_stooq(k),
        ]
    elif k in ("EURUSD", "GBPUSD", "USDJPY"):
        chain = [
            lambda: _src_kraken(k, interval, rng),
            lambda: _src_binance(k, interval, rng),
            lambda: _src_yahoo(k, interval, rng),
            lambda: _src_stooq(k),
        ]
    else:
        chain = [
            lambda: _src_yahoo(k, interval, rng),
            lambda: _src_yahoo(k, "1h", "1mo"),
            lambda: _src_stooq(k),
        ]

    for fn in chain:
        cs, label = fn()
        if cs:
            _LAST_SOURCE[k] = label
            with _CACHE_LOCK:
                _CACHE[ckey] = (now_t, cs)
                _cache_prune(_CACHE, 75, 480)
            return cs
    return []

def fetch_last_price(sym: str = "XAUUSD"):
    cs = fetch_candles(sym, interval="5m", rng="1d", ttl=20)
    if not cs:
        cs = fetch_candles(sym, interval="15m", rng="5d", ttl=30)
    return cs[-1]["c"] if cs else None
# [APEX_MULTI_FEED_END]

# [APEX_SPOT_SYNC_START]
_SPOT_CACHE = {}
_SPOT_SOURCE = {}

def get_broker_offset(sym: str = "XAUUSD") -> float:
    k = norm_symbol(sym)
    try:
        with sqlite3.connect(str(DB_PATH), timeout=10) as c:
            row = c.execute("SELECT v FROM risk_rules WHERE k=?", (f"offset_{k}",)).fetchone()
            return float(row[0]) if row else 0.0
    except Exception:
        return 0.0

def set_broker_offset(sym: str, offset: float):
    k = norm_symbol(sym)
    with sqlite3.connect(str(DB_PATH), timeout=10) as c:
        c.execute("INSERT OR REPLACE INTO risk_rules(k, v) VALUES(?, ?)", (f"offset_{k}", f"{float(offset):.4f}"))
        c.commit()
    with _CACHE_LOCK:
        _CACHE.clear()
        _SPOT_CACHE.clear()

def _spot_swissquote(sym: str):
    mp = {
        "XAUUSD": ("XAU", "USD"),
        "XAGUSD": ("XAG", "USD"),
        "EURUSD": ("EUR", "USD"),
        "GBPUSD": ("GBP", "USD"),
        "USDJPY": ("USD", "JPY"),
    }
    pair = mp.get(norm_symbol(sym))
    if not pair:
        return None, ""
    url = f"https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/{pair[0]}/{pair[1]}"
    r = _m_get(url, timeout=5, allow_tor=True)
    if not r:
        return None, ""
    try:
        data = r.json()
        if isinstance(data, list) and data:
            prices = data[0].get("spreadProfilePrices") or []
            pick = next((x for x in prices if str(x.get("spreadProfile", "")).lower() in ("prime", "standard")), prices[0] if prices else None)
            if pick and pick.get("bid") and pick.get("ask"):
                mid = (float(pick["bid"]) + float(pick["ask"])) / 2.0
                if mid > 0:
                    return mid, "Swissquote-Spot"
    except Exception:
        pass
    return None, ""

def _spot_goldapi(sym: str):
    mp = {"XAUUSD": "XAU", "XAGUSD": "XAG"}
    metal = mp.get(norm_symbol(sym))
    if not metal:
        return None, ""
    r = _m_get(f"https://api.gold-api.com/price/{metal}", timeout=5, allow_tor=True)
    if not r:
        return None, ""
    try:
        px = float((r.json() or {}).get("price") or 0.0)
        if px > 0:
            return px, "GoldAPI-Spot"
    except Exception:
        pass
    return None, ""

def _spot_yahoo_spot(sym: str):
    mp = {
        "XAUUSD": "XAUUSD=X",
        "XAGUSD": "XAGUSD=X",
        "EURUSD": "EURUSD=X",
        "GBPUSD": "GBPUSD=X",
        "USDJPY": "USDJPY=X",
    }
    tk = mp.get(norm_symbol(sym))
    if not tk:
        return None, ""
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        r = _m_get(f"https://{host}/v8/finance/chart/{tk}?interval=1m&range=1d", timeout=4, allow_tor=False)
        if not r:
            continue
        try:
            meta = (((r.json().get("chart") or {}).get("result") or [{}])[0]).get("meta") or {}
            px = float(meta.get("regularMarketPrice") or 0.0)
            if px > 0:
                return px, f"Yahoo({tk})"
        except Exception:
            pass
    return None, ""

def fetch_live_spot(sym: str = "XAUUSD", ttl: int = 5):
    k = norm_symbol(sym)
    now_t = time.time()
    if ttl > 0:
        with _CACHE_LOCK:
            hit = _SPOT_CACHE.get(k)
            if hit and (now_t - hit[0] < ttl):
                return hit[1]
    for fn in (_spot_swissquote, _spot_goldapi, _spot_yahoo_spot):
        px, src_lbl = fn(k)
        if px is not None and px > 0:
            _SPOT_SOURCE[k] = src_lbl
            with _CACHE_LOCK:
                _SPOT_CACHE[k] = (now_t, px)
            return px
    return None

_orig_fetch_candles_spot = fetch_candles

def fetch_candles(sym: str = "XAUUSD", interval: str = "15m", rng: str = "5d", ttl: int = 35):
    k = norm_symbol(sym)
    cs = _orig_fetch_candles_spot(k, interval=interval, rng=rng, ttl=ttl)
    if not cs:
        return []
    raw_spot = fetch_live_spot(k, ttl=5)
    off = get_broker_offset(k)
    shift = off
    if raw_spot is not None:
        diff = raw_spot - cs[-1]["c"]
        if abs(diff) < max(150.0, cs[-1]["c"] * 0.05):
            shift = diff + off
            base_src = _LAST_SOURCE.get(k, "Feed").split("+Spot")[0]
            _LAST_SOURCE[k] = f"{base_src}+Spot({_SPOT_SOURCE.get(k, 'Live')})"
    if abs(shift) < 1e-9:
        return [dict(c) for c in cs]
    return [{**c, "o": c["o"] + shift, "h": c["h"] + shift, "l": c["l"] + shift, "c": c["c"] + shift} for c in cs]

def fetch_last_price(sym: str = "XAUUSD"):
    k = norm_symbol(sym)
    raw_spot = fetch_live_spot(k, ttl=5)
    if raw_spot is not None:
        return raw_spot + get_broker_offset(k)
    cs = fetch_candles(k, interval="5m", rng="1d", ttl=12)
    if not cs:
        cs = fetch_candles(k, interval="15m", rng="5d", ttl=20)
    return cs[-1]["c"] if cs else None

def calibrate_to_mt5(sym: str, mt5_price: float):
    k = norm_symbol(sym)
    raw_px = fetch_live_spot(k, ttl=0)
    if raw_px is None:
        cs = _orig_fetch_candles_spot(k, interval="5m", rng="1d", ttl=0)
        raw_px = cs[-1]["c"] if cs else None
    if raw_px is None:
        return False, 0.0, 0.0
    off = round(float(mt5_price) - float(raw_px), 4)
    set_broker_offset(k, off)
    return True, float(raw_px), off
# [APEX_SPOT_SYNC_END]

# [APEX_UPGRADE_V30]
