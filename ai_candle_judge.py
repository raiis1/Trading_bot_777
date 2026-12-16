#!/usr/bin/env python3
"""
APEX-DNA Expert 17: AI Candle & Liquidity Trap Judge
Primary: Groq (free fast Llama) | Backup: Google Gemini (free Flash-Lite)
Fallback: Built-in Lightweight Local Candle Micro-Judge (0 ms, offline)
Mode: Boost strong near-miss setups (+8%) & Veto ONLY extreme traps (>=85% risk)
"""
import inspect
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter

BAGHDAD_TZ = timezone(timedelta(hours=3))

# APEX_BUILTIN_ENV_LOADER
def _load_local_env(force: bool = False) -> None:
    env_path = "/home/aliza6746/Trading_bot_777/.env"
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if not s or s.startswith("#") or "=" not in s:
                    continue
                k, v = s.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if force or not os.environ.get(k, "").strip():
                    os.environ[k] = v
    except Exception:
        pass

_load_local_env(force=False)
# APEX_ENV_LIVE_MTIME_SYNC
_ENV_LAST_MTIME = 0.0
def _sync_env_mtime() -> None:
    global _ENV_LAST_MTIME
    p = "/home/aliza6746/Trading_bot_777/.env"
    try:
        mt = os.path.getmtime(p)
        if mt != _ENV_LAST_MTIME:
            _ENV_LAST_MTIME = mt
            _load_local_env(force=True)
    except Exception:
        pass


DB_PATH = os.getenv("DB_PATH", "/home/aliza6746/Trading_bot_777/data/apex_v15.db")
if not os.path.isabs(DB_PATH):
    DB_PATH = os.path.join("/home/aliza6746/Trading_bot_777", DB_PATH)

_LOCAL_LOCK = threading.Lock()
_REENTRY_GUARD = threading.local()
_HOOK_STATUS: Dict[str, Any] = {"installed": False, "method": None, "calls": 0}


def _env_bool(key: str, default: bool = False) -> bool:
    v = str(os.getenv(key, "1" if default else "0")).strip().lower()
    return v in ("1", "true", "yes", "on")


def _env_float(key: str, default: float) -> float:
    try:
        return float(os.getenv(key, str(default)))
    except Exception:
        return default


def _env_int(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except Exception:
        return default


def _extract_json_obj(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"\{[\s\S]*\}", cleaned)
    if m:
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict):
                return obj
        except Exception:
            return None
    return None


def _normalize_candles(raw: Any, limit: int = 18) -> List[Dict[str, float]]:
    if raw is None:
        return []
    rows: List[Any] = []
    try:
        if hasattr(raw, "tail") and hasattr(raw, "to_dict"):
            rows = raw.tail(limit).to_dict("records")
        elif isinstance(raw, (list, tuple)):
            rows = list(raw[-limit:])
        else:
            return []
    except Exception:
        return []

    out: List[Dict[str, float]] = []
    for item in rows:
        try:
            if isinstance(item, dict):
                lk = {str(k).lower(): v for k, v in item.items()}
                o = float(lk.get("o", lk.get("open", 0.0)))
                h = float(lk.get("h", lk.get("high", o)))
                l = float(lk.get("l", lk.get("low", o)))
                c = float(lk.get("c", lk.get("close", o)))
                v = float(lk.get("v", lk.get("volume", lk.get("vol", 0.0))))
            elif isinstance(item, (list, tuple)) and len(item) >= 4:
                off = 1 if len(item) >= 5 and float(item[0]) > 1e8 else 0
                o = float(item[off])
                h = float(item[off + 1])
                l = float(item[off + 2])
                c = float(item[off + 3])
                v = float(item[off + 4]) if len(item) > off + 4 else 0.0
            else:
                continue
            if o > 0 and h > 0 and l > 0 and c > 0:
                out.append({
                    "o": round(o, 2),
                    "h": round(h, 2),
                    "l": round(l, 2),
                    "c": round(c, 2),
                    "v": round(v, 1),
                })
        except Exception:
            continue
    return out


class AICandleJudge17:
    def __init__(self) -> None:
        self._direct_sess = self._make_session(use_tor=False)
        self._tor_sess: Optional[requests.Session] = None
        self._prefer_tor_until: float = 0.0
        self._cache: OrderedDict[str, Tuple[float, Dict[str, Any]]] = OrderedDict()
        self._cache_max = 24
        self._day_key = ""
        self._day_calls = 0
        self._write_count = 0
        self._init_db()

    def _make_session(self, use_tor: bool) -> requests.Session:
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=4, pool_maxsize=6, max_retries=0)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers.update({"User-Agent": "APEX-DNA-Judge17/1.0"})
        if use_tor:
            proxy = os.getenv("TOR_PROXY", "socks5h://127.0.0.1:9050").strip()
            s.proxies.update({"http": proxy, "https": proxy})
        return s

    def _get_tor_session(self) -> requests.Session:
        if self._tor_sess is None:
            self._tor_sess = self._make_session(use_tor=True)
        return self._tor_sess

    def _init_db(self) -> None:
        try:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            conn = sqlite3.connect(DB_PATH, timeout=5.0)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-2000")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS ai_judge_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_baghdad TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    side TEXT NOT NULL,
                    price REAL NOT NULL,
                    orig_score REAL NOT NULL,
                    final_score REAL NOT NULL,
                    action TEXT NOT NULL,
                    trap_risk INTEGER NOT NULL,
                    confidence INTEGER NOT NULL,
                    applied TEXT NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    reason TEXT NOT NULL
                )
                """
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

    def _log_decision(
        self,
        provider: str,
        side: str,
        price: float,
        orig_score: float,
        final_score: float,
        verdict: Dict[str, Any],
        applied: str,
        latency_ms: int,
    ) -> None:
        try:
            now_b = datetime.now(BAGHDAD_TZ).strftime("%Y-%m-%d %I:%M:%S %p")
            conn = sqlite3.connect(DB_PATH, timeout=3.0)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-2000")
            conn.execute(
                """
                INSERT INTO ai_judge_log
                (ts_baghdad, provider, side, price, orig_score, final_score,
                 action, trap_risk, confidence, applied, latency_ms, reason)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_b,
                    provider,
                    side,
                    round(float(price), 2),
                    round(float(orig_score), 2),
                    round(float(final_score), 2),
                    str(verdict.get("action", "PASS")),
                    int(verdict.get("trap_risk", 0)),
                    int(verdict.get("confidence", 0)),
                    applied,
                    int(latency_ms),
                    str(verdict.get("reason", ""))[:180],
                ),
            )
            self._write_count += 1
            if self._write_count % 25 == 0:
                conn.execute(
                    """
                    DELETE FROM ai_judge_log
                    WHERE id NOT IN (
                        SELECT id FROM ai_judge_log ORDER BY id DESC LIMIT 1500
                    )
                    """
                )
            conn.commit()
            conn.close()
        except Exception:
            pass

    def _post_json(self, url: str, headers: Dict[str, str], payload: Dict[str, Any], timeout: float) -> requests.Response:
        tor_mode = os.getenv("AI_USE_TOR", "off").strip().lower()
        use_tor_env = _env_bool("USE_TOR", True)

        if tor_mode == "always" and use_tor_env:
            return self._get_tor_session().post(url, headers=headers, json=payload, timeout=max(timeout, 3.0))

        now = time.time()
        if tor_mode == "auto" and use_tor_env and now < self._prefer_tor_until:
            try:
                return self._get_tor_session().post(url, headers=headers, json=payload, timeout=max(timeout, 2.8))
            except Exception:
                self._prefer_tor_until = 0.0

        try:
            resp = self._direct_sess.post(url, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in (403, 451) and tor_mode == "auto" and use_tor_env:
                self._prefer_tor_until = time.time() + 600
                return self._get_tor_session().post(url, headers=headers, json=payload, timeout=max(timeout, 2.8))
            return resp
        except Exception:
            if tor_mode == "auto" and use_tor_env:
                self._prefer_tor_until = time.time() + 300
                return self._get_tor_session().post(url, headers=headers, json=payload, timeout=max(timeout, 2.8))
            raise

    def _build_prompt(
        self,
        side: str,
        price: float,
        score: float,
        threshold: float,
        m1: List[Dict[str, float]],
        m5: List[Dict[str, float]],
        context_extra: Dict[str, Any],
    ) -> str:
        compact_m1 = [[c["o"], c["h"], c["l"], c["c"]] for c in m1[-15:]]
        compact_m5 = [[c["o"], c["h"], c["l"], c["c"]] for c in m5[-10:]]
        mode_hint = "NEAR_MISS_BOOST_CHECK" if score < threshold else "APPROVED_EXTREME_TRAP_CHECK"
        payload = {
            "symbol": "XAUUSD",
            "mode": mode_hint,
            "side": side,
            "price": round(price, 2),
            "council_score": round(score, 1),
            "threshold": round(threshold, 1),
            "m1_ohlc": compact_m1,
            "m5_ohlc": compact_m5,
            "extra": context_extra,
        }
        return (
            "You are Expert-17, a high-frequency XAU/USD scalping candle & liquidity trap judge. "
            "We want HIGH trade volume (50-75 trades/day) with clean entries. "
            "Rules:\n"
            "1) Output ONLY strict JSON: {\"action\":\"BOOST|PASS|VETO\",\"trap_risk\":0-100,\"confidence\":0-100,\"reason\":\"short max 12 words\"}.\n"
            "2) Return BOOST if momentum/structure on M1+M5 cleanly supports the side with low opposing wicks.\n"
            "3) Return VETO ONLY for an EXTREME obvious trap (trap_risk >= 85: massive rejection wick against side, sharp blow-off exhaustion, or violent reverse engulfing).\n"
            "4) Otherwise return PASS (do NOT over-filter normal setups).\n"
            f"DATA: {json.dumps(payload, separators=(',', ':'))}"
        )

    def _call_groq(self, prompt: str, timeout: float) -> Optional[Dict[str, Any]]:
        api_key = os.getenv("GROQ_API_KEY", "").strip()
        if not api_key:
            return None
        model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
        url = "https://api.groq.com/openai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        body = {
            "model": model,
            "temperature": 0.1,
            "max_tokens": 110,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": "Respond with strict valid JSON only."},
                {"role": "user", "content": prompt},
            ],
        }
        resp = self._post_json(url, headers, body, timeout=timeout)
        if resp.status_code != 200:
            return None
        data = resp.json()
        txt = data["choices"][0]["message"]["content"]
        parsed = _extract_json_obj(txt)
        if parsed:
            parsed["provider"] = f"groq:{model}"
        return parsed

    def _call_gemini(self, prompt: str, timeout: float) -> Optional[Dict[str, Any]]:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            return None
        primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        models = [primary_model]
        backup_m = os.getenv("GEMINI_BACKUP_MODEL", "").strip()
        if backup_m and backup_m != primary_model:
            models.append(backup_m)

        for model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
            body = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": 0.1,
                    "maxOutputTokens": 120,
                    "responseMimeType": "application/json",
                },
            }
            try:
                resp = self._post_json(url, headers, body, timeout=timeout)
                if resp.status_code != 200:
                    continue
                data = resp.json()
                txt = data["candidates"][0]["content"]["parts"][0]["text"]
                parsed = _extract_json_obj(txt)
                if parsed:
                    parsed["provider"] = f"gemini:{model}"
                    return parsed
            except Exception:
                continue
        return None

    def _local_candle_judge(
        self,
        side: str,
        m1: List[Dict[str, float]],
        m5: List[Dict[str, float]],
    ) -> Dict[str, Any]:
        """Lightweight deterministic micro-judge when cloud keys are missing or unreachable."""
        if len(m1) < 5:
            return {
                "action": "PASS",
                "trap_risk": 25,
                "confidence": 55,
                "reason": "insufficient_m1_candles_pass",
                "provider": "local_micro",
            }
        last = m1[-1]
        prev = m1[-2]
        rng = max(last["h"] - last["l"], 0.05)
        body = abs(last["c"] - last["o"])
        upper_wick = last["h"] - max(last["o"], last["c"])
        lower_wick = min(last["o"], last["c"]) - last["l"]
        bull_last = last["c"] > last["o"]
        bear_last = last["c"] < last["o"]

        recent_high = max(c["h"] for c in m1[-10:])
        recent_low = min(c["l"] for c in m1[-10:])
        m5_bull = len(m5) >= 2 and m5[-1]["c"] >= m5[-2]["c"]
        m5_bear = len(m5) >= 2 and m5[-1]["c"] <= m5[-2]["c"]

        if side == "BUY":
            # Extreme trap: huge upper rejection wick at local high or violent bearish engulfing
            if (upper_wick / rng >= 0.65 and last["h"] >= recent_high - 0.15) or (
                bear_last and body > max(abs(prev["c"] - prev["o"]), 0.25) * 1.9 and rng >= 1.8
            ):
                return {
                    "action": "VETO",
                    "trap_risk": 88,
                    "confidence": 82,
                    "reason": "local_extreme_upper_rejection_or_engulf",
                    "provider": "local_micro",
                }
            # Clean bullish boost
            if bull_last and (body / rng >= 0.52) and (upper_wick / rng <= 0.25) and (m5_bull or last["c"] > prev["h"]):
                return {
                    "action": "BOOST",
                    "trap_risk": 22,
                    "confidence": 78,
                    "reason": "local_clean_bullish_impulse_m1_m5",
                    "provider": "local_micro",
                }
        elif side == "SELL":
            if (lower_wick / rng >= 0.65 and last["l"] <= recent_low + 0.15) or (
                bull_last and body > max(abs(prev["c"] - prev["o"]), 0.25) * 1.9 and rng >= 1.8
            ):
                return {
                    "action": "VETO",
                    "trap_risk": 88,
                    "confidence": 82,
                    "reason": "local_extreme_lower_rejection_or_engulf",
                    "provider": "local_micro",
                }
            if bear_last and (body / rng >= 0.52) and (lower_wick / rng <= 0.25) and (m5_bear or last["c"] < prev["l"]):
                return {
                    "action": "BOOST",
                    "trap_risk": 22,
                    "confidence": 78,
                    "reason": "local_clean_bearish_impulse_m1_m5",
                    "provider": "local_micro",
                }

        return {
            "action": "PASS",
            "trap_risk": 35,
            "confidence": 60,
            "reason": "local_normal_structure_pass",
            "provider": "local_micro",
        }

    # APEX_SPREAD_GUARD_V1
    def get_live_spread(self) -> Optional[float]:
        now = time.time()
        cached = getattr(self, "_spread_cache", None)
        if cached and (now - cached[0]) <= 20.0:
            return cached[1]
        try:
            url = "https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD"
            r = self._direct_sess.get(url, timeout=1.2)
            if r.status_code != 200:
                return None
            data = r.json()
            spreads = []
            for item in data if isinstance(data, list) else []:
                for prof in item.get("spreadProfilePrices", []):
                    bid = float(prof.get("bid", 0) or 0)
                    ask = float(prof.get("ask", 0) or 0)
                    if bid > 1000 and ask >= bid:
                        spreads.append(round(ask - bid, 3))
            if spreads:
                sp = min(spreads)
                self._spread_cache = (now, sp)
                return sp
        except Exception:
            pass
        return None

    def judge(
        self,
        side: str,
        price: float,
        score: float,
        threshold: float,
        m1: List[Dict[str, float]],
        m5: List[Dict[str, float]],
        context_extra: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], int]:
        t0 = time.monotonic()
        cache_ttl = _env_int("AI_CACHE_TTL_SEC", 35)
        price_bucket = round(price * 2.0) / 2.0
        mode_tag = "B" if score < threshold else "V"
        ckey = f"{side}:{price_bucket:.1f}:{mode_tag}"

        with _LOCAL_LOCK:
            cached = self._cache.get(ckey)
            if cached and (time.time() - cached[0]) <= cache_ttl:
                return dict(cached[1]), 0

            today = datetime.now(BAGHDAD_TZ).strftime("%Y-%m-%d")
            if today != self._day_key:
                self._day_key = today
                self._day_calls = 0
            max_calls = _env_int("AI_MAX_DAILY_CALLS", 600)
            allow_cloud = self._day_calls < max_calls
            if allow_cloud:
                self._day_calls += 1

        timeout = _env_float("AI_TIMEOUT_SEC", 2.2)
        verdict: Optional[Dict[str, Any]] = None
        prompt = self._build_prompt(side, price, score, threshold, m1, m5, context_extra or {})

        if allow_cloud:
            try:
                verdict = self._call_groq(prompt, timeout=timeout)
            except Exception:
                verdict = None
            if verdict is None:
                try:
                    verdict = self._call_gemini(prompt, timeout=timeout)
                except Exception:
                    verdict = None

        if verdict is None:
            verdict = self._local_candle_judge(side, m1, m5)

        act = str(verdict.get("action", "PASS")).strip().upper()
        if act not in ("BOOST", "PASS", "VETO"):
            act = "PASS"
        try:
            trap_risk = max(0, min(100, int(float(verdict.get("trap_risk", 30)))))
        except Exception:
            trap_risk = 30
        try:
            confidence = max(0, min(100, int(float(verdict.get("confidence", 60)))))
        except Exception:
            confidence = 60

        clean_verdict = {
            "action": act,
            "trap_risk": trap_risk,
            "confidence": confidence,
            "reason": str(verdict.get("reason", "ok"))[:140],
            "provider": str(verdict.get("provider", "unknown")),
        }

        with _LOCAL_LOCK:
            self._cache[ckey] = (time.time(), clean_verdict)
            self._cache.move_to_end(ckey)
            while len(self._cache) > self._cache_max:
                self._cache.popitem(last=False)

        latency_ms = int((time.monotonic() - t0) * 1000)
        return clean_verdict, latency_ms


_JUDGE_SINGLETON: Optional[AICandleJudge17] = None


def get_judge() -> AICandleJudge17:
    global _JUDGE_SINGLETON
    if _JUDGE_SINGLETON is None:
        _JUDGE_SINGLETON = AICandleJudge17()
    return _JUDGE_SINGLETON


def _extract_inputs(orig_fn: Any, args: Tuple[Any, ...], kwargs: Dict[str, Any]) -> Dict[str, Any]:
    bound_map: Dict[str, Any] = {}
    try:
        sig = inspect.signature(orig_fn)
        bound = sig.bind_partial(*args, **kwargs)
        bound_map = dict(bound.arguments)
    except Exception:
        bound_map = dict(kwargs)

    m1_raw = None
    m5_raw = None
    price = 0.0
    extra: Dict[str, Any] = {}

    for k, v in bound_map.items():
        kl = k.lower()
        if kl in ("m1", "candles_m1", "df_m1", "bars_m1") and m1_raw is None:
            m1_raw = v
        elif kl in ("m5", "candles_m5", "df_m5", "bars_m5") and m5_raw is None:
            m5_raw = v
        elif kl in ("price", "spot", "spot_price", "live_price", "close") and isinstance(v, (int, float)):
            price = float(v)
        elif kl in ("regime", "session", "dxy_trend", "dxy_bias", "spread", "atr"):
            if isinstance(v, (str, int, float, bool)):
                extra[kl] = v
        elif isinstance(v, dict):
            if m1_raw is None and "m1" in v:
                m1_raw = v["m1"]
            if m5_raw is None and "m5" in v:
                m5_raw = v["m5"]
            for pk in ("price", "spot", "spot_price", "close"):
                if price <= 0 and isinstance(v.get(pk), (int, float)):
                    price = float(v[pk])
            for ek in ("regime", "rsi", "atr", "dxy_change", "spread"):
                if ek in v and isinstance(v[ek], (str, int, float, bool)):
                    extra[ek] = round(v[ek], 3) if isinstance(v[ek], float) else v[ek]

    # APEX_AI17_CANDLE_CACHE_FALLBACK
    if not m1_raw or not m5_raw:
        for val in list(bound_map.values()):
            if isinstance(val, list) and len(val) >= 5 and isinstance(val[-1], dict):
                lk = {str(k).lower() for k in val[-1].keys()}
                if {"o", "h", "l", "c"}.issubset(lk) or {"open", "high", "low", "close"}.issubset(lk):
                    if m1_raw is None:
                        m1_raw = val
                    elif m5_raw is None:
                        m5_raw = val
    m1 = _normalize_candles(m1_raw, limit=18)
    m5 = _normalize_candles(m5_raw, limit=12)
    if len(m1) < 5 or len(m5) < 3:
        try:
            cpath = "/home/aliza6746/Trading_bot_777/data/m1_warmup_cache.json"
            if os.path.exists(cpath) and (time.time() - os.path.getmtime(cpath)) <= 360:
                with open(cpath, "r", encoding="utf-8", errors="ignore") as cf:
                    cdata = json.load(cf)
                if len(m1) < 5 and isinstance(cdata.get("m1"), list):
                    m1 = _normalize_candles(cdata["m1"], limit=18)
                if len(m5) < 3 and isinstance(cdata.get("m5"), list):
                    m5 = _normalize_candles(cdata["m5"], limit=12)
        except Exception:
            pass
    if price <= 0 and m1:
        price = m1[-1]["c"]
    return {"m1": m1, "m5": m5, "price": price, "extra": extra}


def _find_key(d: Dict[str, Any], candidates: Tuple[str, ...]) -> Optional[str]:
    for c in candidates:
        if c in d:
            return c
    return None


def install_expert_17(council_cls: Any) -> bool:
    if getattr(council_cls, "_apex_expert_17_installed", False):
        return True

    target_name = None
    for name in ("evaluate", "deliberate", "decide", "consult", "analyze", "vote", "assess"):
        if callable(getattr(council_cls, name, None)):
            target_name = name
            break
    if not target_name:
        return False

    orig_fn = getattr(council_cls, target_name)

    def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
        res = orig_fn(self, *args, **kwargs)
        _sync_env_mtime()
        if not _env_bool("AI_JUDGE_ENABLED", True):
            return res
        if getattr(_REENTRY_GUARD, "active", False):
            return res

        _REENTRY_GUARD.active = True
        try:
            _HOOK_STATUS["calls"] = int(_HOOK_STATUS.get("calls", 0)) + 1
            if not isinstance(res, dict):
                return res

            side_k = _find_key(res, ("side", "direction", "signal", "bias", "action"))
            raw_side = str(res.get(side_k, "")).upper().strip() if side_k else ""
            if raw_side in ("BUY", "LONG"):
                side = "BUY"
            elif raw_side in ("SELL", "SHORT"):
                side = "SELL"
            else:
                return res

            score_k = _find_key(res, ("consensus", "score", "confidence", "agreement", "pct", "total_score"))
            if not score_k or not isinstance(res.get(score_k), (int, float)):
                return res

            raw_score = float(res[score_k])
            is_unit_scale = raw_score <= 1.05
            score_100 = raw_score * 100.0 if is_unit_scale else raw_score

            thresh_k = _find_key(res, ("threshold", "min_consensus", "min_score", "required", "cutoff"))
            if thresh_k and isinstance(res.get(thresh_k), (int, float)):
                raw_t = float(res[thresh_k])
                thresh_100 = raw_t * 100.0 if (is_unit_scale and raw_t <= 1.05) else raw_t
            else:
                thresh_100 = _env_float("AI_DEFAULT_THRESHOLD", 60.0)

            ok_k = _find_key(res, ("approved", "allow", "allowed", "ok", "passed", "enter", "valid"))
            is_approved = bool(res[ok_k]) if ok_k else (score_100 >= thresh_100)

            boost_window = _env_float("AI_BOOST_WINDOW", 8.0)
            boost_pts = _env_float("AI_BOOST_POINTS", 8.0)
            veto_risk_min = _env_int("AI_VETO_RISK", 85)
            shadow_mode = _env_bool("AI_SHADOW_MODE", False)

            near_miss = (not is_approved) and (score_100 >= (thresh_100 - boost_window))
            if not is_approved and not near_miss:
                return res

            inp = _extract_inputs(orig_fn, (self,) + args, kwargs)
            judge = get_judge()
            max_sp = _env_float("MAX_SPREAD_USD", 0.70)
            if max_sp > 0:
                live_sp = judge.get_live_spread()
                if live_sp is not None and live_sp > max_sp:
                    final_sp = max(10.0, thresh_100 - 6.0)
                    if is_approved:
                        res[score_k] = round(final_sp / 100.0, 4) if is_unit_scale else round(final_sp, 2)
                        if ok_k:
                            res[ok_k] = False
                    sp_v = {
                        "action": "VETO",
                        "trap_risk": 95,
                        "confidence": 95,
                        "reason": f"high_spread_{live_sp:.2f}_gt_{max_sp:.2f}",
                        "provider": "spread_guard",
                    }
                    res["ai_judge_17"] = {**sp_v, "applied": "SPREAD_GUARD", "latency_ms": 0}
                    judge._log_decision("spread_guard", side, inp["price"], score_100, final_sp, sp_v, "SPREAD_GUARD", 0)
                    return res
            verdict, latency_ms = judge.judge(
                side=side,
                price=inp["price"],
                score=score_100,
                threshold=thresh_100,
                m1=inp["m1"],
                m5=inp["m5"],
                context_extra=inp["extra"],
            )

            final_100 = score_100
            applied = "PASS"

            if near_miss and verdict["action"] == "BOOST" and verdict["confidence"] >= 70 and verdict["trap_risk"] <= 45:
                final_100 = min(99.0, score_100 + boost_pts)
                if shadow_mode:
                    applied = "SHADOW_BOOST"
                else:
                    applied = "BOOST_APPLIED"
                    res[score_k] = round(final_100 / 100.0, 4) if is_unit_scale else round(final_100, 2)
                    if ok_k and final_100 >= thresh_100:
                        res[ok_k] = True
            elif is_approved and verdict["action"] == "VETO" and verdict["trap_risk"] >= veto_risk_min:
                if shadow_mode:
                    applied = "SHADOW_VETO"
                else:
                    applied = "EXTREME_TRAP_VETO"
                    final_100 = max(10.0, thresh_100 - 6.0)
                    res[score_k] = round(final_100 / 100.0, 4) if is_unit_scale else round(final_100, 2)
                    if ok_k:
                        res[ok_k] = False

            res["ai_judge_17"] = {**verdict, "applied": applied, "latency_ms": latency_ms}
            judge._log_decision(
                provider=verdict["provider"],
                side=side,
                price=inp["price"],
                orig_score=score_100,
                final_score=final_100,
                verdict=verdict,
                applied=applied,
                latency_ms=latency_ms,
            )
            return res
        except Exception:
            return res
        finally:
            _REENTRY_GUARD.active = False

    setattr(council_cls, target_name, wrapped)
    setattr(council_cls, "_apex_expert_17_installed", True)
    _HOOK_STATUS["installed"] = True
    _HOOK_STATUS["method"] = target_name
    return True


def get_hook_status() -> Dict[str, Any]:
    return dict(_HOOK_STATUS)


def _run_self_test() -> None:
    _load_local_env(force=True)
    try:
        from dotenv import load_dotenv
        load_dotenv("/home/aliza6746/Trading_bot_777/.env")
    except Exception:
        pass

    sample_m1 = [
        {"o": 2648.1, "h": 2648.9, "l": 2647.8, "c": 2648.7},
        {"o": 2648.7, "h": 2649.6, "l": 2648.5, "c": 2649.5},
        {"o": 2649.5, "h": 2650.4, "l": 2649.4, "c": 2650.2},
        {"o": 2650.2, "h": 2651.1, "l": 2650.1, "c": 2651.0},
        {"o": 2651.0, "h": 2652.0, "l": 2650.9, "c": 2651.9},
    ]
    sample_m5 = [
        {"o": 2646.0, "h": 2649.0, "l": 2645.5, "c": 2648.8},
        {"o": 2648.8, "h": 2652.0, "l": 2648.5, "c": 2651.9},
    ]
    j = get_judge()
    v, ms = j.judge("BUY", 2651.9, 55.0, 60.0, sample_m1, sample_m5, {"regime": "TREND_IMPULSE"})
    print("=== APEX EXPERT 17 SELF-TEST ===")
    print("Groq Key Loaded  :", "YES" if os.getenv("GROQ_API_KEY", "").strip() else "NO (using fallback)")
    print("Gemini Key Loaded:", "YES" if os.getenv("GEMINI_API_KEY", "").strip() else "NO (using fallback)")
    print("Tor Mode         :", os.getenv("AI_USE_TOR", "off"))
    print("Provider Used    :", v.get("provider"))
    print("Latency (ms)     :", ms)
    print("Verdict JSON     :", json.dumps(v, ensure_ascii=False))


if __name__ == "__main__":
    if "--test" in sys.argv:
        _run_self_test()
