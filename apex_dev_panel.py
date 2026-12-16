#!/usr/bin/env python3
"""
APEX-DNA v3.0 — Complete Modern Private Developer Command Center
- 100% inline-button driven (zero slash command clutter; only /start)
- Early hook on requests.Session.request + urllib + apex_pro_core namespace attach
- Never modifies apex_channels_reports.py or public/VIP channel formatting
"""
import html
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from collections import OrderedDict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter

BASE = Path("/home/aliza6746/Trading_bot_777")
ENV_FILE = BASE / ".env"
DB_V15 = BASE / "data" / "apex_v15.db"
DB_PRO = BASE / "data" / "apex_pro_stats.db"
ACTIVE_TRADE_FILE = BASE / "data" / "active_live_trades.json"
BAGHDAD_TZ = timezone(timedelta(hours=3))

_TLS = threading.local()
_LOCK = threading.Lock()
_SEEN_UPDATES: OrderedDict[int, float] = OrderedDict()
_PENDING_INPUT: Dict[int, Dict[str, Any]] = {}
_STATE: Dict[str, Any] = {
    "installed": False,
    "ns": {},
    "token": "",
    "owner_id": 5773122107,
    "tg_sess": None,
    "direct_sess": None,
    "commands_cleaned": False,
    "start_ts": time.time(),
    "getupdates_seen": 0,
}


def _read_env() -> Dict[str, str]:
    out: Dict[str, str] = {}
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def _upsert_env(updates: Dict[str, str]) -> None:
    with _LOCK:
        lines = ENV_FILE.read_text(encoding="utf-8", errors="ignore").splitlines() if ENV_FILE.exists() else []
        out, seen = [], set()
        for line in lines:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k = s.split("=", 1)[0].strip()
                if k in updates:
                    if k not in seen:
                        out.append(f"{k}={updates[k]}")
                        seen.add(k)
                    continue
            out.append(line)
        for k, v in updates.items():
            if k not in seen:
                out.append(f"{k}={v}")
        ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
        for k, v in updates.items():
            os.environ[k] = str(v)


def _discover_token(ns: Optional[Dict[str, Any]] = None) -> str:
    tok_re = re.compile(r"^\d{7,}:[A-Za-z0-9_-]{20,}$")
    env = _read_env()
    for src in (ns or {}, env, dict(os.environ)):
        for k in ("TG_BOT_TOKEN", "BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TELEGRAM_TOKEN", "RELAY_BOT_TOKEN", "TOKEN"):
            v = str(src.get(k, "") or "").strip()
            if tok_re.match(v):
                return v
        for k, v in src.items():
            if "TOKEN" in str(k).upper() and isinstance(v, str) and tok_re.match(v.strip()):
                return v.strip()
    return ""


def _now_b() -> datetime:
    return datetime.now(BAGHDAD_TZ)


def _time_12h() -> str:
    return _now_b().strftime("%I:%M %p")


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _bar(pct: float, width: int = 6) -> str:
    p = max(0.0, min(100.0, float(pct)))
    filled = int(round((p / 100.0) * width))
    return ("🟩" * filled) + ("⬜" * (width - filled))


def _make_sess(use_tor: bool) -> requests.Session:
    s = requests.Session()
    ad = HTTPAdapter(pool_connections=2, pool_maxsize=4, max_retries=0)
    s.mount("https://", ad)
    s.mount("http://", ad)
    if use_tor:
        env = _read_env()
        proxy = env.get("TOR_PROXY", os.getenv("TOR_PROXY", "socks5h://127.0.0.1:9050")).strip()
        s.proxies.update({"http": proxy, "https": proxy})
    return s


def _get_sessions() -> Tuple[requests.Session, requests.Session]:
    if _STATE["direct_sess"] is None:
        _STATE["direct_sess"] = _make_sess(use_tor=False)
    env = _read_env()
    use_tor = str(env.get("USE_TOR", os.getenv("USE_TOR", "1"))).strip().lower() in ("1", "true", "yes", "on")
    if use_tor:
        if _STATE["tg_sess"] is None:
            _STATE["tg_sess"] = _make_sess(use_tor=True)
        return _STATE["tg_sess"], _STATE["direct_sess"]
    return _STATE["direct_sess"], _STATE["direct_sess"]


def _tg_call(method: str, payload: Optional[Dict[str, Any]] = None, files: Any = None, timeout: float = 12.0) -> Dict[str, Any]:
    token = _STATE.get("token", "").strip()
    if not token:
        token = _discover_token(_STATE.get("ns"))
        if token:
            _STATE["token"] = token
    if not token:
        print(f"[DEV-PANEL v3] ERROR: bot token not found for {method}", flush=True)
        return {"ok": False, "error": "no_token"}

    url = f"https://api.telegram.org/bot{token}/{method}"
    primary, backup = _get_sessions()
    _TLS.bypass = True
    try:
        last_err = ""
        for idx, sess in enumerate((primary, backup)):
            if idx == 1 and backup is primary:
                break
            try:
                if files is not None:
                    r = sess.post(url, data=payload or {}, files=files, timeout=max(timeout, 25.0))
                else:
                    r = sess.post(url, json=payload or {}, timeout=timeout)
                try:
                    j = r.json()
                    if not j.get("ok") and "message is not modified" not in str(j.get("description", "")).lower():
                        print(f"[DEV-PANEL v3] TG {method} fail: {j.get('description')}", flush=True)
                    return j
                except Exception:
                    last_err = f"HTTP {r.status_code}"
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                continue
        print(f"[DEV-PANEL v3] TG {method} network error: {last_err}", flush=True)
        return {"ok": False, "error": last_err}
    finally:
        _TLS.bypass = False


def _send_or_edit(chat_id: int, text: str, buttons: List[List[Dict[str, Any]]], msg_id: Optional[int] = None) -> Optional[int]:
    markup = {"inline_keyboard": buttons}
    if msg_id:
        res = _tg_call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": msg_id,
                "text": text,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
                "reply_markup": markup,
            },
        )
        if res.get("ok") or "message is not modified" in str(res.get("description", "")).lower():
            return msg_id
    res2 = _tg_call(
        "sendMessage",
        {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "reply_markup": markup,
        },
    )
    if res2.get("ok") and isinstance(res2.get("result"), dict):
        return res2["result"].get("message_id")
    return None


def _answer_cb(cb_id: str, text: str = "", alert: bool = False) -> None:
    if not cb_id:
        return
    _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:180], "show_alert": alert}, timeout=5.0)


def _db(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    try:
        c = sqlite3.connect(str(path), timeout=3.0)
        c.row_factory = sqlite3.Row
        return c
    except Exception:
        return None


def _cols(c: sqlite3.Connection, table: str) -> List[str]:
    try:
        return [r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception:
        return []


def _get_set(key: str, default: str = "") -> str:
    c = _db(DB_PRO)
    if not c:
        return default
    try:
        cols = _cols(c, "pro_settings")
        if len(cols) >= 2:
            row = c.execute(f"SELECT {cols[1]} FROM pro_settings WHERE {cols[0]}=?", (key,)).fetchone()
            if row and row[0] is not None:
                return str(row[0])
    except Exception:
        pass
    finally:
        c.close()
    return default


def _set_set(key: str, val: str) -> bool:
    c = _db(DB_PRO)
    if not c:
        return False
    try:
        cols = _cols(c, "pro_settings")
        if len(cols) >= 2:
            c.execute(f"INSERT OR REPLACE INTO pro_settings ({cols[0]}, {cols[1]}) VALUES (?, ?)", (key, str(val)))
            c.commit()
            return True
    except Exception:
        pass
    finally:
        c.close()
    return False


def _is_auth(uid: int) -> bool:
    if not uid:
        return False
    if int(uid) == int(_STATE.get("owner_id", 5773122107)):
        return True
    c = _db(DB_PRO)
    if not c:
        return False
    try:
        cols = _cols(c, "bot_admins")
        if cols:
            ic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in cols), cols[0])
            return c.execute(f"SELECT 1 FROM bot_admins WHERE {ic}=? LIMIT 1", (int(uid),)).fetchone() is not None
    except Exception:
        return False
    finally:
        c.close()
    return False


def _live_gold() -> Dict[str, Any]:
    try:
        offset = float(_get_set("offset_XAUUSD", "0") or 0.0)
    except Exception:
        offset = 0.0

    bid = ask = mid = spread = None
    try:
        import priv_rep_only as _pro
        if hasattr(_pro, "_direct_spot_bid_ask"):
            res = _pro._direct_spot_bid_ask()
            if isinstance(res, tuple) and len(res) >= 2 and res[0] and res[1]:
                bid, ask = float(res[0]), float(res[1])
                mid = (bid + ask) / 2.0 + offset
                spread = round(ask - bid, 2)
    except Exception:
        pass

    if mid is None:
        try:
            _, direct = _get_sessions()
            _TLS.bypass = True
            try:
                r = direct.get("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD", timeout=2.2)
                if r.status_code == 200:
                    best = None
                    for item in r.json():
                        for p in item.get("spreadProfilePrices", []):
                            b, a = float(p.get("bid", 0) or 0), float(p.get("ask", 0) or 0)
                            if b > 1000 and a >= b:
                                sp = a - b
                                if best is None or sp < best[2]:
                                    best = (b, a, sp)
                    if best:
                        bid, ask, spread = best[0], best[1], round(best[2], 2)
                        mid = (bid + ask) / 2.0 + offset
            finally:
                _TLS.bypass = False
        except Exception:
            pass

    now_u = datetime.now(timezone.utc)
    wd, hr = now_u.weekday(), now_u.hour
    mkt_open = not (wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22))
    return {
        "mid": round(mid, 2) if mid else None,
        "raw_mid": round((bid + ask) / 2.0, 2) if (bid and ask) else None,
        "spread": spread,
        "offset": round(offset, 2),
        "open": mkt_open,
    }


def _active_trades() -> List[Dict[str, Any]]:
    if not ACTIVE_TRADE_FILE.exists():
        return []
    try:
        data = json.loads(ACTIVE_TRADE_FILE.read_text(encoding="utf-8", errors="ignore"))
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            if "trades" in data and isinstance(data["trades"], list):
                return [x for x in data["trades"] if isinstance(x, dict)]
            if any(k in data for k in ("side", "entry", "entry_price", "sl")):
                return [data]
            return [v for v in data.values() if isinstance(v, dict)]
    except Exception:
        pass
    return []


def _bots_ram() -> Dict[str, Any]:
    out = {"main": None, "relay": None, "reactions": None, "total_mb": 0.0, "dup": False}
    try:
        ps = subprocess.run(["ps", "-eo", "pid,rss,args"], capture_output=True, text=True, timeout=3).stdout.splitlines()
        cnt = {"main": 0, "relay": 0, "reactions": 0}
        for line in ps:
            if "python" not in line or "grep" in line:
                continue
            parts = line.strip().split(None, 2)
            if len(parts) < 3:
                continue
            pid, mb, cmd = parts[0], round(int(parts[1]) / 1024.0, 1), parts[2]
            if "/Trading_bot_777/main.py" in cmd:
                cnt["main"] += 1
                out["main"] = (pid, mb)
                out["total_mb"] += mb
            elif "/Trading_bot_777/tg_relay_bot.py" in cmd:
                cnt["relay"] += 1
                out["relay"] = (pid, mb)
                out["total_mb"] += mb
            elif "/reactions_bot.py" in cmd:
                cnt["reactions"] += 1
                out["reactions"] = (pid, mb)
                out["total_mb"] += mb
        out["total_mb"] = round(out["total_mb"], 1)
        out["dup"] = any(v > 1 for v in cnt.values())
    except Exception:
        pass
    return out


def _period_stats(days: int = 1) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    st = {"total": 0, "wins": 0, "losses": 0, "be": 0, "pips": 0.0, "wr": 0.0}
    recent_closed: List[Dict[str, Any]] = []
    sources = [(DB_V15, "trade_history"), (DB_PRO, "trades")]
    now_b = _now_b()
    cutoff_dt = now_b.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now_b - timedelta(days=days)
    cutoff_ts = cutoff_dt.timestamp()

    for db_path, tbl in sources:
        c = _db(db_path)
        if not c:
            continue
        try:
            cols = _cols(c, tbl)
            if not cols:
                c.close()
                continue
            ts_c = next((x for x in ("closed_at", "close_ts", "ts", "created_at", "timestamp", "time") if x in cols), None)
            res_c = next((x for x in ("outcome", "result", "status", "exit_reason") if x in cols), None)
            pnl_c = next((x for x in ("pnl_pips", "pips", "net_pips", "profit_pips", "pnl_usd", "pnl") if x in cols), None)
            side_c = next((x for x in ("side", "direction") if x in cols), None)
            ent_c = next((x for x in ("entry", "entry_price") if x in cols), None)

            rows = c.execute(f"SELECT * FROM {tbl} ORDER BY rowid DESC LIMIT 600").fetchall()
            c.close()
            if not rows:
                continue

            for r in rows:
                d = dict(r)
                if len(recent_closed) < 8:
                    recent_closed.append({
                        "side": str(d.get(side_c, "?")).upper() if side_c else "?",
                        "entry": d.get(ent_c, "-"),
                        "res": str(d.get(res_c, "-")) if res_c else "-",
                        "pnl": round(float(d.get(pnl_c) or 0), 1) if pnl_c else 0.0,
                        "ts": str(d.get(ts_c, ""))[:16] if ts_c else "",
                    })
                if ts_c and d.get(ts_c) is not None:
                    v = d[ts_c]
                    ok = True
                    if isinstance(v, (int, float)):
                        tv = float(v) / 1000.0 if float(v) > 1e12 else float(v)
                        ok = tv >= cutoff_ts
                    else:
                        sv = str(v).strip()
                        if days == 1:
                            ok = sv.startswith(now_b.strftime("%Y-%m-%d"))
                        else:
                            try:
                                dt = datetime.fromisoformat(sv[:19])
                                ok = dt.replace(tzinfo=BAGHDAD_TZ) >= cutoff_dt
                            except Exception:
                                ok = True
                    if not ok:
                        continue

                st["total"] += 1
                pnl = 0.0
                if pnl_c and d.get(pnl_c) is not None:
                    try:
                        pnl = float(d[pnl_c])
                    except Exception:
                        pnl = 0.0
                st["pips"] += pnl
                rv = str(d.get(res_c, "")).upper() if res_c else ""
                if any(k in rv for k in ("WIN", "TP", "PROFIT", "BOOK")) or pnl > 0.5:
                    st["wins"] += 1
                elif any(k in rv for k in ("SL", "LOSS", "CUT")) or pnl < -0.5:
                    st["losses"] += 1
                else:
                    st["be"] += 1
            break
        except Exception:
            try:
                c.close()
            except Exception:
                pass

    if st["total"] > 0:
        st["wr"] = round((st["wins"] / st["total"]) * 100.0, 1)
    st["pips"] = round(st["pips"], 1)
    return st, recent_closed


def _ai17_stats(limit: int = 5) -> Dict[str, Any]:
    out = {"today": 0, "boost": 0, "veto": 0, "spread": 0, "recent": []}
    c = _db(DB_V15)
    if not c:
        return out
    try:
        pfx = _now_b().strftime("%Y-%m-%d")
        for app, cnt in c.execute("SELECT applied, COUNT(*) FROM ai_judge_log WHERE ts_baghdad LIKE ? GROUP BY applied", (pfx + "%",)).fetchall():
            out["today"] += int(cnt)
            al = str(app).upper()
            if "BOOST" in al:
                out["boost"] += int(cnt)
            elif "SPREAD" in al:
                out["spread"] += int(cnt)
            elif "VETO" in al:
                out["veto"] += int(cnt)
        rec = c.execute(
            "SELECT ts_baghdad, provider, side, orig_score, final_score, applied, latency_ms, reason "
            "FROM ai_judge_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out["recent"] = [dict(r) for r in rec]
    except Exception:
        pass
    finally:
        c.close()
    return out


def _push_cmd(cmd: str, payload: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    ns = _STATE.get("ns") or {}
    obj = {"cmd": cmd, "action": cmd, "type": cmd}
    if payload:
        obj.update(payload)

    for fn_name in ("enqueue_cmd", "push_cmd", "add_cmd", "queue_cmd", "enqueue_command", "push_command", "send_cmd"):
        fn = ns.get(fn_name)
        if callable(fn):
            try:
                fn(obj)
                return True, fn_name
            except TypeError:
                try:
                    fn(cmd, payload or {})
                    return True, fn_name
                except Exception:
                    pass
            except Exception:
                pass

    for q_name in ("CMD_QUEUE", "COMMANDS_QUEUE", "PENDING_CMDS", "PENDING_COMMANDS", "ENGINE_CMDS", "cmd_queue"):
        q = ns.get(q_name)
        if hasattr(q, "append"):
            try:
                q.append(obj)
                return True, q_name
            except Exception:
                pass

    try:
        _, direct = _get_sessions()
        _TLS.bypass = True
        try:
            r = direct.post("http://127.0.0.1:8787/commands", json=obj, timeout=1.5)
            if r.status_code in (200, 201, 202, 204):
                return True, "http:/commands"
        finally:
            _TLS.bypass = False
    except Exception:
        pass
    return False, "saved_in_db"


def _channels() -> List[Dict[str, Any]]:
    c = _db(DB_PRO)
    if not c:
        return []
    out = []
    try:
        cols = _cols(c, "channels_cfg")
        if not cols:
            return []
        en_c = next((x for x in ("enabled", "active", "is_enabled", "publish", "paused") if x in cols), None)
        for r in c.execute("SELECT rowid, * FROM channels_cfg ORDER BY rowid ASC").fetchall():
            d = dict(r)
            rid = d["rowid"]
            cid = d.get("chat_id") or d.get("channel_id") or d.get("id") or rid
            title = str(d.get("title") or d.get("name") or d.get("username") or cid)
            role = str(d.get("role") or d.get("kind") or d.get("type") or d.get("channel_type") or "CH").upper()
            if en_c == "paused":
                en = not bool(int(d.get(en_c) or 0))
            elif en_c:
                en = bool(int(d.get(en_c) or 0))
            else:
                en = True
            out.append({"rowid": rid, "cid": cid, "title": title, "role": role, "enabled": en})
    except Exception:
        pass
    finally:
        c.close()
    return out


def _toggle_channel(rid: int) -> str:
    c = _db(DB_PRO)
    if not c:
        return "تعذر فتح القاعدة"
    try:
        cols = _cols(c, "channels_cfg")
        en_c = next((x for x in ("enabled", "active", "is_enabled", "publish", "paused") if x in cols), None)
        if not en_c:
            return "لا يوجد عمود تفعيل"
        row = c.execute(f"SELECT {en_c} FROM channels_cfg WHERE rowid=?", (rid,)).fetchone()
        if not row:
            return "القناة غير موجودة"
        nxt = 0 if int(row[0] or 0) else 1
        c.execute(f"UPDATE channels_cfg SET {en_c}=? WHERE rowid=?", (nxt, rid))
        c.commit()
        on = (nxt == 0) if en_c == "paused" else (nxt == 1)
        return "🟢 تم تشغيل النشر للقناة" if on else "⏸ تم إيقاف النشر للقناة"
    except Exception as e:
        return f"خطأ: {e}"
    finally:
        c.close()


def _vips_admins() -> Tuple[List[Dict[str, Any]], List[int]]:
    vips, admins = [], []
    c = _db(DB_PRO)
    if not c:
        return vips, admins
    try:
        vc = _cols(c, "vip_subs")
        if vc:
            ic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in vc), vc[0])
            ec = next((x for x in ("expires_at", "end_ts", "expire_ts", "until_ts", "expiry") if x in vc), None)
            nc = next((x for x in ("username", "name", "full_name", "note") if x in vc), None)
            now_t = time.time()
            for r in c.execute("SELECT * FROM vip_subs ORDER BY rowid DESC LIMIT 20").fetchall():
                d = dict(r)
                ev = d.get(ec) if ec else None
                dl = None
                if isinstance(ev, (int, float)):
                    dl = round((float(ev) - now_t) / 86400.0, 1)
                elif isinstance(ev, str) and ev:
                    try:
                        dl = round((datetime.fromisoformat(ev[:19]).timestamp() - now_t) / 86400.0, 1)
                    except Exception:
                        pass
                vips.append({"uid": d.get(ic), "name": str(d.get(nc) or d.get(ic)), "days": dl})
        ac = _cols(c, "bot_admins")
        if ac:
            aic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in ac), ac[0])
            for r in c.execute(f"SELECT {aic} FROM bot_admins").fetchall():
                try:
                    admins.append(int(r[0]))
                except Exception:
                    pass
    except Exception:
        pass
    finally:
        c.close()
    return vips, admins


def _vip_upsert(uid: int, add_days: int = 30) -> str:
    c = _db(DB_PRO)
    if not c:
        return "القاعدة غير متاحة"
    try:
        vc = _cols(c, "vip_subs")
        if not vc:
            c.execute("CREATE TABLE IF NOT EXISTS vip_subs (user_id INTEGER PRIMARY KEY, expires_at REAL)")
            vc = ["user_id", "expires_at"]
        ic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in vc), vc[0])
        ec = next((x for x in ("expires_at", "end_ts", "expire_ts", "until_ts", "expiry") if x in vc), None)
        if not ec:
            return "لا يوجد عمود انتهاء"
        row = c.execute(f"SELECT {ec} FROM vip_subs WHERE {ic}=?", (uid,)).fetchone()
        now_t = time.time()
        base_t, is_str = now_t, False
        if row and row[0] is not None:
            if isinstance(row[0], (int, float)):
                base_t = max(now_t, float(row[0]))
            else:
                is_str = True
                try:
                    base_t = max(now_t, datetime.fromisoformat(str(row[0])[:19]).timestamp())
                except Exception:
                    base_t = now_t
        new_t = base_t + add_days * 86400
        val: Any = datetime.fromtimestamp(new_t, BAGHDAD_TZ).strftime("%Y-%m-%d %H:%M:%S") if is_str else new_t
        if row:
            c.execute(f"UPDATE vip_subs SET {ec}=? WHERE {ic}=?", (val, uid))
        else:
            c.execute(f"INSERT INTO vip_subs ({ic}, {ec}) VALUES (?, ?)", (uid, val))
        c.commit()
        return f"✅ تم تفعيل/تجديد VIP للآيدي {uid} (+{add_days} يوم)"
    except Exception as e:
        return f"خطأ: {e}"
    finally:
        c.close()


def _vip_delete(uid: int) -> str:
    c = _db(DB_PRO)
    if not c:
        return "القاعدة غير متاحة"
    try:
        vc = _cols(c, "vip_subs")
        if vc:
            ic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in vc), vc[0])
            c.execute(f"DELETE FROM vip_subs WHERE {ic}=?", (uid,))
            c.commit()
            return f"🗑 تم حذف VIP للآيدي {uid}"
        return "الجدول غير موجود"
    except Exception as e:
        return f"خطأ: {e}"
    finally:
        c.close()


def _add_price_alert(target_price: float, cur_price: Optional[float]) -> str:
    c = _db(DB_PRO)
    if not c:
        return "القاعدة غير متاحة"
    try:
        cols = _cols(c, "price_alerts")
        direction = "ABOVE" if (not cur_price or target_price >= cur_price) else "BELOW"
        if not cols:
            c.execute(
                "CREATE TABLE IF NOT EXISTS price_alerts "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT, target_price REAL, direction TEXT, chat_id INTEGER, active INTEGER DEFAULT 1, created_at REAL)"
            )
            cols = _cols(c, "price_alerts")
        ins_cols, ins_vals = [], []
        mapping = {
            "symbol": "XAU/USD",
            "pair": "XAU/USD",
            "target_price": target_price,
            "price": target_price,
            "target": target_price,
            "direction": direction,
            "cond": direction,
            "chat_id": int(_STATE["owner_id"]),
            "user_id": int(_STATE["owner_id"]),
            "active": 1,
            "enabled": 1,
            "triggered": 0,
            "created_at": time.time(),
        }
        for col in cols:
            if col in mapping:
                ins_cols.append(col)
                ins_vals.append(mapping[col])
        if ins_cols:
            ph = ",".join("?" for _ in ins_cols)
            c.execute(f"INSERT INTO price_alerts ({','.join(ins_cols)}) VALUES ({ph})", ins_vals)
            c.commit()
            arrow = "⬆️ صعوداً إلى" if direction == "ABOVE" else "⬇️ هبوطاً إلى"
            return f"🔔 تم ضبط تنبيه الذهب {arrow} <b>${target_price:.2f}</b>"
        return "تعذر مطابقة أعمدة price_alerts"
    except Exception as e:
        return f"خطأ بالتنبيه: {e}"
    finally:
        c.close()


def _get_gold_news_lines() -> List[str]:
    try:
        import apex_fusion_engine as afe
        if hasattr(afe, "fetch_gold_news"):
            res = afe.fetch_gold_news()
            if isinstance(res, str) and res.strip():
                return [res.strip()[:1200]]
            if isinstance(res, list) and res:
                return [f"• {_esc(str(x)[:120])}" for x in res[:8]]
    except Exception:
        pass

    try:
        primary, backup = _get_sessions()
        _TLS.bypass = True
        try:
            data = None
            for s in (backup, primary):
                try:
                    r = s.get("https://nfs.faireconomy.media/ff_calendar_thisweek.json", timeout=4.0)
                    if r.status_code == 200:
                        data = r.json()
                        break
                except Exception:
                    continue
        finally:
            _TLS.bypass = False
        if isinstance(data, list):
            today_str = _now_b().strftime("%Y-%m-%d")
            lines = []
            for ev in data:
                if str(ev.get("country", "")).upper() != "USD":
                    continue
                imp = str(ev.get("impact", "")).capitalize()
                if imp not in ("High", "Medium"):
                    continue
                dt_raw = str(ev.get("date", ""))
                try:
                    dt = datetime.fromisoformat(dt_raw.replace("Z", "+00:00")).astimezone(BAGHDAD_TZ)
                    if dt.strftime("%Y-%m-%d") != today_str:
                        continue
                    tm = dt.strftime("%I:%M %p")
                except Exception:
                    continue
                ic = "🔴" if imp == "High" else "🟠"
                lines.append(f"{ic} <code>{tm}</code> — <b>{_esc(ev.get('title', ''))}</b> (توقع: {_esc(ev.get('forecast') or '-')})")
            if lines:
                return lines[:10]
            return ["✅ لا توجد أخبار دولار قوية (High/Medium) متبقية لهذا اليوم."]
    except Exception:
        pass
    return ["⚠️ تعذر جلب مفكرة الأخبار حالياً."]


# ==============================================================================
# SCREENS (ALL TRANSPARENT INLINE BUTTONS — ZERO SLASH CLUTTER)
# ==============================================================================

def _screen_home() -> Tuple[str, List[List[Dict[str, Any]]]]:
    g = _live_gold()
    tr = _active_trades()
    day_st, _ = _period_stats(1)
    ai = _ai17_stats(3)
    ram = _bots_ram()
    env = _read_env()
    paused = _get_set("engine_paused", "0") == "1"

    mkt = "🟢 مفتوح" if g["open"] else "🔴 مغلق"
    p_txt = f"<b>${g['mid']:.2f}</b>" if g["mid"] else "—"
    sp_txt = f"<code>{g['spread']:.2f}$</code>" if g["spread"] is not None else "—"

    if tr:
        t = tr[0]
        side = str(t.get("side") or t.get("direction") or "?").upper()
        ent = float(t.get("entry") or t.get("entry_price") or 0)
        sl = float(t.get("sl") or 0)
        pnl = ""
        if g["mid"] and ent > 0:
            diff = (g["mid"] - ent) if side == "BUY" else (ent - g["mid"])
            pnl = f" | <b>{diff*10:+.0f} نقطة</b>"
        tr_line = f"🔥 <b>{side}</b> @ <code>{ent:.2f}</code> (SL <code>{sl:.2f}</code>){pnl}"
    else:
        tr_line = "💤 لا توجد صفقة مفتوحة — رصد مستمر"

    ai_on = env.get("AI_JUDGE_ENABLED", "1") == "1"
    ai_sh = env.get("AI_SHADOW_MODE", "0") == "1"
    ai_badge = "🟢 فعّال" if (ai_on and not ai_sh) else ("👁 صامت" if ai_on else "🔴 متوقف")
    eng_badge = "⏸ متوقف" if paused else "🟢 شغال"
    max_sp = env.get("MAX_SPREAD_USD", "0.70")

    text = (
        f"⚜️ <b>نخبة الأسواق EX — غرفة قيادة المطور</b>\n"
        f"🕒 بغداد <code>{_time_12h()}</code> | السوق: {mkt}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>الذهب XAU/USD:</b> {p_txt} | السبريد: {sp_txt} (حد <code>{max_sp}$</code>)\n"
        f"📌 <b>الصفقة:</b> {tr_line}\n"
        f"📊 <b>اليوم:</b> <code>{day_st['total']}</code> صفقة | نجاح <b>{day_st['wr']}%</b> | <code>{day_st['pips']:+.1f}</code> نقطة\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"⚙️ المحرك: {eng_badge} | 🤖 الخبير 17: {ai_badge} (<code>+{ai['boost']}</code> / <code>🛡{ai['veto']}</code>)\n"
        f"🩺 الرام: <code>{ram['total_mb']} MB</code> {'⚠️تكرار!' if ram['dup'] else '✅ مستقر'}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"<i>التحكم بالكامل عبر الأزرار الشفافة بالأسفل:</i>"
    )

    btns = [
        [
            {"text": "📡 السوق والصفقة الحية", "callback_data": "dp:live"},
            {"text": "🎯 فحص الذهب الآن", "callback_data": "dp:scan"},
        ],
        [
            {"text": "🤖 الخبير 17 والسبريد", "callback_data": "dp:ai17"},
            {"text": "⚙️ المحرك والخبراء", "callback_data": "dp:engine"},
        ],
        [
            {"text": "📊 التقارير والساعات", "callback_data": "dp:rep:1"},
            {"text": "📢 القنوات والـ VIP", "callback_data": "dp:biz"},
        ],
        [
            {"text": "🧮 أدوات وأخبار الذهب", "callback_data": "dp:tools"},
            {"text": "🩺 السيرفر والنسخ", "callback_data": "dp:health"},
        ],
        [
            {"text": "🔄 تحديث حي", "callback_data": "dp:home"},
            {"text": ("▶️ استئناف البحث" if paused else "⏸ إيقاف البحث"), "callback_data": "dp:home_pause"},
        ],
    ]
    return text, btns


def _screen_live(note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    g = _live_gold()
    tr = _active_trades()
    lines = [
        "📡 <b>السوق والصفقة الحية</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 السعر الحي: <b>${g['mid']:.2f}</b>" if g["mid"] else "💰 السعر الحي: غير متاح",
        f"📏 السبريد: <code>{g['spread']:.2f}$</code> | أوفست MT5: <code>{g['offset']:+.2f}$</code>",
        "",
    ]
    if tr:
        for i, t in enumerate(tr[:2], 1):
            side = str(t.get("side") or t.get("direction") or "?").upper()
            ent = float(t.get("entry") or t.get("entry_price") or 0)
            sl = float(t.get("sl") or 0)
            tp1 = t.get("tp1") or t.get("tp") or "-"
            stg = t.get("stage") or t.get("status") or "ACTIVE"
            pnl = ""
            if g["mid"] and ent > 0:
                d = (g["mid"] - ent) if side == "BUY" else (ent - g["mid"])
                pnl = f" | <b>{d*10:+.0f} نقطة</b>"
            lines.append(f"🔥 <b>صفقة #{i} ({side})</b> @ <code>{ent:.2f}</code>{pnl}")
            lines.append(f"   SL: <code>{sl:.2f}</code> | TP1: <code>{tp1}</code> | المرحلة: <code>{_esc(stg)}</code>")
    else:
        lines.append("💤 لا توجد صفقة مفتوحة حالياً.")

    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])

    btns = [
        [
            {"text": "🎯 فحص فني فوري", "callback_data": "dp:scan"},
            {"text": "⚖️ معايرة سعر MT5", "callback_data": "dp:mt5_cal"},
        ],
    ]
    if tr:
        btns.append([
            {"text": "🛡 تأمين الصفقة الآن", "callback_data": "dp:sec_now"},
            {"text": "🛑 إغلاق الصفقة", "callback_data": "dp:close_ask"},
        ])
    btns.append([
        {"text": "🔔 إضافة تنبيه سعري", "callback_data": "dp:alert_add"},
        {"text": "🔄 تحديث", "callback_data": "dp:live"},
    ])
    btns.append([{"text": "🏠 الرئيسية", "callback_data": "dp:home"}])
    return "\n".join(lines), btns


def _screen_scan(ai_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    g = _live_gold()
    env = _read_env()
    max_sp = float(env.get("MAX_SPREAD_USD", "0.70") or 0.70)
    sp_ok = "✅ مناسب للسكالبينج" if (g["spread"] is not None and g["spread"] <= max_sp) else "⚠️ سبريد مرتفع حالياً"

    lines = [
        "🎯 <b>الفحص الفني الفوري للذهب (XAU/USD)</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 السعر: <b>${g['mid']:.2f}</b> | السبريد: <code>{g['spread']}$</code> ({sp_ok})" if g["mid"] else "💰 السعر: غير متاح",
    ]
    try:
        import apex_fusion_engine as afe
        if hasattr(afe, "analyze_entry"):
            rb = afe.analyze_entry("XAU/USD", "BUY")
            rs = afe.analyze_entry("XAU/USD", "SELL")
            if isinstance(rb, dict) and isinstance(rs, dict):
                sb = rb.get("score", rb.get("confidence", "-"))
                ss = rs.get("score", rs.get("confidence", "-"))
                gb = rb.get("grade", "-")
                gs = rs.get("grade", "-")
                rsi = rb.get("rsi", rb.get("rsi14", "-"))
                atr = rb.get("atr", rb.get("atr14", "-"))
                vwap = rb.get("vwap", "-")
                bias = rb.get("bias") or rb.get("trend") or ("BUY" if str(sb) > str(ss) else "SELL")
                lines.extend([
                    f"🧭 الاتجاه العام: <b>{_esc(bias)}</b>",
                    f"📈 قوة الشراء (BUY): <code>{_esc(sb)}</code> (تقييم <b>{_esc(gb)}</b>)",
                    f"📉 قوة البيع (SELL): <code>{_esc(ss)}</code> (تقييم <b>{_esc(gs)}</b>)",
                    f"📐 المؤشرات: RSI <code>{_esc(rsi)}</code> | ATR <code>{_esc(atr)}</code> | VWAP <code>{_esc(vwap)}</code>",
                ])
            else:
                lines.append(f"📋 التقرير:\n{_esc(str(rb)[:380])}")
    except Exception as e:
        lines.append(f"⚠️ تعذر الفحص الفني: <code>{_esc(e)}</code>")

    if ai_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", ai_note])

    btns = [
        [
            {"text": "🧪 رأي الخبير 17 الآن", "callback_data": "dp:scan_ai"},
            {"text": "📰 أخبار اليوم", "callback_data": "dp:news"},
        ],
        [
            {"text": "🔄 إعادة الفحص", "callback_data": "dp:scan"},
            {"text": "🏠 الرئيسية", "callback_data": "dp:home"},
        ],
    ]
    return "\n".join(lines), btns


def _screen_ai17(limit: int = 5, note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    env = _read_env()
    st = _ai17_stats(limit)
    on = env.get("AI_JUDGE_ENABLED", "1") == "1"
    sh = env.get("AI_SHADOW_MODE", "0") == "1"
    sp = env.get("MAX_SPREAD_USD", "0.70")
    gm = env.get("GROQ_MODEL", "auto")
    mm = env.get("GEMINI_MODEL", "auto")

    badge = "🟢 فعّال (يعزز ويمنع الفخاخ)" if (on and not sh) else ("👁 صامت (مراقبة فقط)" if on else "🔴 متوقف")
    lines = [
        "🤖 <b>الخبير 17 (AI) وحارس السبريد</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• الحالة: <b>{badge}</b>",
        f"• الأساسي: <code>{_esc(gm)}</code>",
        f"• الاحتياط: <code>{_esc(mm)}</code>",
        f"• حد السبريد: <code>{sp}$</code>",
        f"• اليوم: فحص <code>{st['today']}</code> | تعزيز <code>+{st['boost']}</code> | فخ <code>{st['veto']}</code> | سبريد <code>{st['spread']}</code>",
    ]
    if st["recent"]:
        lines.append(f"\n<b>آخر {len(st['recent'])} قرارات مسجلة:</b>")
        for r in st["recent"]:
            tm = str(r.get("ts_baghdad", ""))[-11:]
            lines.append(
                f"• <code>{tm}</code> {r.get('side')} {float(r.get('orig_score',0)):.0f}→{float(r.get('final_score',0)):.0f} "
                f"| <b>{_esc(r.get('applied'))}</b> ({r.get('latency_ms')}ms)"
            )
    else:
        lines.append("\n<i>جاهز — بانتظار أول صفقة لتسجيل قرارات الخبير 17.</i>")

    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])

    btns = [
        [
            {"text": ("🔴 إيقاف الخبير 17" if on else "🟢 تشغيل الخبير 17"), "callback_data": "dp:ai_tog"},
            {"text": ("⚡ تحويل لفعّال" if sh else "👁 تحويل لصامت"), "callback_data": "dp:ai_sh"},
        ],
        [
            {"text": f"📏 حد السبريد ({sp}$)", "callback_data": "dp:sp_cyc"},
            {"text": "🧪 اختبار سرعة AI", "callback_data": "dp:ai_test"},
        ],
        [
            {"text": "📜 آخر 10 قرارات", "callback_data": "dp:ai17_10"},
            {"text": "🔄 تحديث", "callback_data": "dp:ai17"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "dp:home"}],
    ]
    return "\n".join(lines), btns


def _screen_engine(show_all: bool = False, note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    pace = _get_set("pace_mode", "BALANCED").upper()
    cons = _get_set("consensus_level", "AUTO").upper()
    paused = _get_set("engine_paused", "0") == "1"

    scored = []
    genomes_cnt = 0
    c = _db(DB_V15)
    if c:
        try:
            gcols = _cols(c, "genomes")
            if gcols:
                genomes_cnt = int(c.execute("SELECT COUNT(*) FROM genomes").fetchone()[0])
            ac = _cols(c, "agent_stats")
            if ac:
                nc = next((x for x in ("agent", "name", "agent_name", "expert") if x in ac), ac[0])
                wc = next((x for x in ("wins", "win", "correct") if x in ac), None)
                lc = next((x for x in ("losses", "loss", "wrong") if x in ac), None)
                if wc and lc:
                    for r in c.execute(f"SELECT {nc}, {wc}, {lc} FROM agent_stats").fetchall():
                        w, l = int(r[1] or 0), int(r[2] or 0)
                        t = w + l
                        wr = round(w / t * 100, 1) if t > 0 else 0.0
                        scored.append((wr, t, str(r[0])))
                    scored.sort(reverse=True)
        except Exception:
            pass
        finally:
            c.close()

    lines = [
        "⚙️ <b>محرك التداول ومجلس الـ 16 خبير + DNA</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• المحرك: <b>{'⏸ متوقف مؤقتاً' if paused else '🟢 شغال يبحث عن فرص'}</b>",
        f"• الإيقاع: <code>{pace}</code> | الإجماع: <code>{cons}</code> | جينات DNA: <code>{genomes_cnt}</code>",
    ]
    if scored:
        show_list = scored if show_all else scored[:5]
        lines.append(f"\n<b>{'📋 ترتيب كل الخبراء:' if show_all else '🏆 أقوى 5 خبراء حالياً:'}</b>")
        for wr, t, nm in show_list:
            lines.append(f"• <code>{_esc(nm):14s}</code> {_bar(wr, 5)} <b>{wr}%</b> ({t})")

    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])

    btns = [
        [
            {"text": ("✅ سريع" if pace == "FAST" else "🚀 سريع"), "callback_data": "dp:pace:FAST"},
            {"text": ("✅ متوازن" if pace == "BALANCED" else "⚖️ متوازن"), "callback_data": "dp:pace:BALANCED"},
            {"text": ("✅ قناص" if pace == "SNIPER" else "🎯 قناص"), "callback_data": "dp:pace:SNIPER"},
        ],
        [
            {"text": ("✅ مرن" if cons == "FLEX" else "🔓 مرن"), "callback_data": "dp:cons:FLEX"},
            {"text": ("✅ تلقائي" if cons == "AUTO" else "🤖 تلقائي"), "callback_data": "dp:cons:AUTO"},
            {"text": ("✅ صارم" if cons == "STRONG" else "🛡 صارم"), "callback_data": "dp:cons:STRONG"},
        ],
        [
            {"text": ("▶️ استئناف" if paused else "⏸ إيقاف مؤقت"), "callback_data": "dp:eng_pause"},
            {"text": "🧬 تحفيز تعلم DNA", "callback_data": "dp:dna_learn"},
        ],
        [
            {"text": ("📉 عرض المختصر" if show_all else "📋 كل الـ 16 خبير"), "callback_data": ("dp:engine" if show_all else "dp:engine_all")},
            {"text": "🏠 الرئيسية", "callback_data": "dp:home"},
        ],
    ]
    return "\n".join(lines), btns


def _screen_reports(days: int = 1, show_trades: bool = False) -> Tuple[str, List[List[Dict[str, Any]]]]:
    st, recent = _period_stats(days)
    lbl = {1: "اليوم", 7: "آخر 7 أيام", 30: "آخر 30 يوم"}.get(days, f"{days} يوم")

    lines = [
        f"📊 <b>تقرير الأداء — {lbl}</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• إجمالي الصفقات: <b>{st['total']}</b>",
        f"• ربح: <code>{st['wins']}</code> | خسارة: <code>{st['losses']}</code> | تأمين/تعادل: <code>{st['be']}</code>",
        f"• نسبة النجاح: {_bar(st['wr'], 6)} <b>{st['wr']}%</b>",
        f"• صافي النقاط: <b>{st['pips']:+.1f} نقطة</b>",
    ]

    c = _db(DB_V15)
    if c:
        try:
            hc = _cols(c, "hour_stats")
            if hc:
                h_col = next((x for x in ("hour", "hr", "utc_hour", "baghdad_hour") if x in hc), hc[0])
                w_col = next((x for x in ("wins", "win") if x in hc), None)
                l_col = next((x for x in ("losses", "loss") if x in hc), None)
                if w_col and l_col:
                    hrs = []
                    for r in c.execute(f"SELECT {h_col}, {w_col}, {l_col} FROM hour_stats").fetchall():
                        w, l = int(r[1] or 0), int(r[2] or 0)
                        if w + l >= 3:
                            hrs.append((round(w / (w + l) * 100, 1), w + l, int(r[0])))
                    hrs.sort(reverse=True)
                    if hrs:
                        lines.append("\n⏰ <b>أفضل ساعات التداول:</b> " + " | ".join(f"<code>{h:02d}:00</code> ({wr}%)" for wr, _, h in hrs[:3]))
                        if len(hrs) >= 5:
                            lines.append("⚠️ <b>أضعف الساعات:</b> " + " | ".join(f"<code>{h:02d}:00</code> ({wr}%)" for wr, _, h in hrs[-2:]))
        except Exception:
            pass
        finally:
            c.close()

    if show_trades and recent:
        lines.append("\n<b>📜 آخر 8 صفقات مغلقة:</b>")
        for r in recent[:8]:
            ic = "🟢" if r["pnl"] > 0 else ("🔴" if r["pnl"] < 0 else "⚪️")
            lines.append(f"{ic} <b>{r['side']}</b> @ <code>{r['entry']}</code> | <code>{r['pnl']:+.1f}</code> | {_esc(r['res'])}")

    btns = [
        [
            {"text": ("✅ اليوم" if days == 1 else "📅 اليوم"), "callback_data": "dp:rep:1"},
            {"text": ("✅ 7 أيام" if days == 7 else "📆 7 أيام"), "callback_data": "dp:rep:7"},
            {"text": ("✅ 30 يوم" if days == 30 else "🗓 30 يوم"), "callback_data": "dp:rep:30"},
        ],
        [
            {"text": ("📊 إخفاء السجل" if show_trades else "📜 آخر 8 صفقات"), "callback_data": f"dp:rep_tr:{days}:{0 if show_trades else 1}"},
            {"text": "🏠 الرئيسية", "callback_data": "dp:home"},
        ],
    ]
    return "\n".join(lines), btns


def _screen_biz(mode: str = "hub", note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    chs = _channels()
    vips, admins = _vips_admins()
    ch_on = sum(1 for x in chs if x["enabled"])
    v_act = [v for v in vips if v["days"] is None or v["days"] > 0]
    v_exp = [v for v in v_act if v["days"] is not None and v["days"] <= 2.0]

    btns: List[List[Dict[str, Any]]] = []
    if mode == "channels":
        lines = [
            "📢 <b>التحكم بنشر القنوات</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            "<i>إيقاف أو تشغيل النشر فقط — صيغة رسائل القنوات محمية 100%.</i>\n",
        ]
        if chs:
            for ch in chs[:8]:
                st = "🟢 شغال" if ch["enabled"] else "⏸ متوقف"
                lines.append(f"• <b>{_esc(ch['title'])}</b> [{_esc(ch['role'])}] — {st}")
                btns.append([{"text": f"{'⏸ إيقاف' if ch['enabled'] else '🟢 تشغيل'}: {ch['title'][:20]}", "callback_data": f"dp:ch_tog:{ch['rowid']}"}])
        else:
            lines.append("لا توجد قنوات مسجلة في <code>channels_cfg</code>.")
        if note:
            lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])
        btns.append([{"text": "🔙 رجوع للقنوات والـ VIP", "callback_data": "dp:biz"}, {"text": "🏠 الرئيسية", "callback_data": "dp:home"}])
        return "\n".join(lines), btns

    if mode == "vips":
        lines = [
            "💎 <b>إدارة مشتركين VIP والمشرفين</b>",
            "━━━━━━━━━━━━━━━━━━━━",
            f"• النشطين: <b>{len(v_act)}</b> | قرب الانتهاء: <code>{len(v_exp)}</code> | المشرفين: <code>{len(admins)}</code>\n",
        ]
        if vips:
            for v in vips[:6]:
                dl = f"{v['days']} يوم" if v["days"] is not None else "مفتوح"
                ic = "🟢" if (v["days"] is None or v["days"] > 2) else ("🟡" if v["days"] > 0 else "🔴")
                lines.append(f"{ic} <code>{v['uid']}</code> ({_esc(v['name'][:14])}) — متبقي: <b>{dl}</b>")
                btns.append([
                    {"text": f"➕ +30 يوم ({v['uid']})", "callback_data": f"dp:vip_ren:{v['uid']}"},
                    {"text": "🗑 حذف", "callback_data": f"dp:vip_del:{v['uid']}"},
                ])
        else:
            lines.append("<i>لا يوجد مشتركين VIP حالياً.</i>")
        if note:
            lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])
        btns.append([{"text": "➕ إضافة VIP جديد", "callback_data": "dp:vip_add"}, {"text": "👮 إضافة مشرف", "callback_data": "dp:adm_add"}])
        btns.append([{"text": "🔙 رجوع", "callback_data": "dp:biz"}, {"text": "🏠 الرئيسية", "callback_data": "dp:home"}])
        return "\n".join(lines), btns

    # Default hub
    lines = [
        "📢 <b>مركز القنوات والـ VIP والإدارة</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• القنوات الشغالة: <b>{ch_on}</b> من <code>{len(chs)}</code>",
        f"• مشتركين VIP النشطين: <b>{len(v_act)}</b> (قرب الانتهاء: <code>{len(v_exp)}</code>)",
        f"• المشرفين المعتمدين: <code>{len(admins)}</code>",
    ]
    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])
    btns = [
        [
            {"text": "📢 التحكم بالقنوات", "callback_data": "dp:biz_ch"},
            {"text": "💎 إدارة مشتركين VIP", "callback_data": "dp:biz_vip"},
        ],
        [
            {"text": "➕ إضافة VIP سريع", "callback_data": "dp:vip_add"},
            {"text": "👮 إضافة مشرف", "callback_data": "dp:adm_add"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "dp:home"}],
    ]
    return "\n".join(lines), btns


def _screen_tools(note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    g = _live_gold()
    lines = [
        "🧮 <b>أدوات التداول والأخبار اليومية</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 سعر الذهب الحالي: <b>${g['mid']:.2f}</b> | أوفست MT5: <code>{g['offset']:+.2f}$</code>" if g["mid"] else "💰 الذهب: غير متاح",
        "اختر الأداة المطلوبة:",
    ]
    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])
    btns = [
        [
            {"text": "🧮 حاسبة اللوت والمخاطر", "callback_data": "dp:lot_calc"},
            {"text": "📰 أخبار الذهب اليوم", "callback_data": "dp:news"},
        ],
        [
            {"text": "🔔 إضافة تنبيه سعري", "callback_data": "dp:alert_add"},
            {"text": "⚖️ معايرة سعر MT5", "callback_data": "dp:mt5_cal"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "dp:home"}],
    ]
    return "\n".join(lines), btns


def _screen_health(note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    ram = _bots_ram()
    up_m = int((time.time() - _STATE["start_ts"]) // 60)
    up_s = f"{up_m // 60}س {up_m % 60}د" if up_m >= 60 else f"{up_m} دقيقة"

    dbs = []
    for nm in ("apex_v15.db", "apex_pro_stats.db", "relay_acl.db"):
        p = BASE / "data" / nm
        if p.exists():
            dbs.append(f"{nm}: <code>{p.stat().st_size / 1024:.0f}KB</code>")

    m_s = f"PID {ram['main'][0]} (<code>{ram['main'][1]} MB</code>)" if ram["main"] else "🔴 متوقف"
    r_s = f"PID {ram['relay'][0]} (<code>{ram['relay'][1]} MB</code>)" if ram["relay"] else "🔴 متوقف"
    x_s = f"PID {ram['reactions'][0]} (<code>{ram['reactions'][1]} MB</code>)" if ram["reactions"] else "غير شغال"

    lines = [
        "🩺 <b>صحة السيرفر والرام والنسخ الاحتياطي</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• <code>main.py</code>: {m_s}",
        f"• <code>tg_relay_bot.py</code>: {r_s}",
        f"• <code>reactions_bot.py</code>: {x_s}",
        f"• <b>إجمالي الرام:</b> <code>{ram['total_mb']} MB</code> {'⚠️ تكرار!' if ram['dup'] else '✅ ممتاز'}",
        f"• مدة التشغيل: <code>{up_s}</code> | حماية القنوات: ✅ محمي",
        f"• القواعد: {' | '.join(dbs) if dbs else '—'}",
    ]
    if note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", note])
    btns = [
        [
            {"text": "🧹 تنظيف الرام الآن", "callback_data": "dp:ram_clean"},
            {"text": "💾 نسخة احتياطية ZIP", "callback_data": "dp:backup"},
        ],
        [
            {"text": "🔄 تحديث", "callback_data": "dp:health"},
            {"text": "🏠 الرئيسية", "callback_data": "dp:home"},
        ],
    ]
    return "\n".join(lines), btns


def _send_backup_zip(chat_id: int) -> str:
    buf = io.BytesIO()
    n = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in (DB_V15, DB_PRO, BASE / "data" / "relay_acl.db"):
            if p.exists():
                zf.write(p, arcname=p.name)
                n += 1
    if not n:
        return "لا توجد قواعد بيانات"
    buf.seek(0)
    ts = _now_b().strftime("%Y%m%d_%H%M")
    r = _tg_call(
        "sendDocument",
        payload={"chat_id": str(chat_id), "caption": f"💾 نسخة احتياطية APEX-DNA ({ts})"},
        files={"document": (f"apex_backup_{ts}.zip", buf.getvalue(), "application/zip")},
        timeout=25.0,
    )
    return "✅ تم إرسال النسخة الاحتياطية بالخاص" if r.get("ok") else "❌ فشل إرسال الملف"


# ==============================================================================
# CALLBACK & MESSAGE ROUTING
# ==============================================================================

def _handle_cb(cb: Dict[str, Any]) -> None:
    cb_id = cb.get("id", "")
    uid = int((cb.get("from") or {}).get("id") or 0)
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    mid = msg.get("message_id")
    data = str(cb.get("data") or "")

    if not _is_auth(uid):
        _answer_cb(cb_id, "لوحة خاصة بالمطور فقط.", alert=True)
        return

    _PENDING_INPUT.pop(uid, None)

    # Smoothly upgrade any tap on an old button to the new Home panel
    if not data.startswith("dp:"):
        _answer_cb(cb_id, "تم التحديث للواجهة الجديدة v3.0")
        t, b = _screen_home()
        _send_or_edit(chat_id, t, b, mid)
        return

    if data == "dp:home":
        _answer_cb(cb_id, "تم التحديث")
        t, b = _screen_home()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:home_pause":
        cur = _get_set("engine_paused", "0") == "1"
        _set_set("engine_paused", "0" if cur else "1")
        _push_cmd("RESUME" if cur else "PAUSE")
        _answer_cb(cb_id, "▶️ تم استئناف البحث" if cur else "⏸ تم إيقاف البحث مؤقتاً")
        t, b = _screen_home()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:live":
        _answer_cb(cb_id)
        t, b = _screen_live()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:sec_now":
        ok, info = _push_cmd("SECURE_NOW", {"reason": "DEV_PANEL_SECURE"})
        _answer_cb(cb_id, "🛡 تم إرسال أمر التأمين" if ok else "تم التسجيل")
        t, b = _screen_live(f"🛡 <b>أمر التأمين:</b> {'✅ وصل للمحرك' if ok else '⚠️ تم الحفظ'} (<code>{_esc(info)}</code>)")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:close_ask":
        _answer_cb(cb_id)
        _send_or_edit(
            chat_id,
            "🛑 <b>تأكيد إغلاق الصفقة النشطة</b>\nهل أنت متأكد من إغلاق الصفقة المفتوحة الآن؟",
            [[{"text": "✅ نعم، أغلق الآن", "callback_data": "dp:close_yes"}, {"text": "❌ تراجع", "callback_data": "dp:live"}]],
            mid,
        )

    elif data == "dp:close_yes":
        ok, info = _push_cmd("CLOSE_ALL", {"reason": "DEV_PANEL_CLOSE"})
        _answer_cb(cb_id, "🛑 تم إرسال أمر الإغلاق" if ok else "تم التسجيل")
        t, b = _screen_live(f"🛑 <b>أمر الإغلاق:</b> {'✅ وصل للمحرك' if ok else '⚠️ لم يستجب الجسر'} (<code>{_esc(info)}</code>)")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:scan":
        _answer_cb(cb_id, "جاري فحص الذهب...")
        t, b = _screen_scan()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:scan_ai":
        _answer_cb(cb_id, "جاري استشارة الخبير 17...")
        note = ""
        try:
            import ai_candle_judge as aj
            if hasattr(aj, "_load_local_env"):
                aj._load_local_env(force=True)
            g = _live_gold()
            px = g["mid"] or 2650.0
            m1, m5 = [], []
            try:
                import apex_fusion_engine as afe
                if hasattr(afe, "fetch_candles"):
                    c1 = afe.fetch_candles("XAU/USD", "1m", 15)
                    c5 = afe.fetch_candles("XAU/USD", "5m", 10)
                    m1 = aj._normalize_candles(c1, 15)
                    m5 = aj._normalize_candles(c5, 10)
            except Exception:
                pass
            if len(m1) < 5:
                m1 = [{"o": px - 1.2, "h": px - 0.5, "l": px - 1.5, "c": px - 0.6},
                      {"o": px - 0.6, "h": px - 0.1, "l": px - 0.8, "c": px - 0.2},
                      {"o": px - 0.2, "h": px + 0.3, "l": px - 0.4, "c": px + 0.1},
                      {"o": px + 0.1, "h": px + 0.5, "l": px - 0.1, "c": px + 0.2},
                      {"o": px + 0.2, "h": px + 0.4, "l": px - 0.2, "c": px}]
            v, ms = aj.get_judge().judge("BUY", px, 58.0, 60.0, m1, m5, {"source": "manual_scan"})
            note = (
                f"🤖 <b>رأي الخبير 17 ({_esc(v.get('provider'))} | {ms}ms):</b>\n"
                f"• القرار: <b>{_esc(v.get('action'))}</b> | خطورة الفخ: <code>{v.get('trap_risk')}%</code> | ثقة: <code>{v.get('confidence')}%</code>\n"
                f"• السبب: <i>{_esc(v.get('reason'))}</i>"
            )
        except Exception as e:
            note = f"⚠️ خطأ بالخبير 17: <code>{_esc(e)}</code>"
        t, b = _screen_scan(note)
        _send_or_edit(chat_id, t, b, mid)

    elif data in ("dp:ai17", "dp:ai17_10"):
        _answer_cb(cb_id)
        t, b = _screen_ai17(limit=10 if data == "dp:ai17_10" else 5)
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_tog":
        env = _read_env()
        nxt = "0" if env.get("AI_JUDGE_ENABLED", "1") == "1" else "1"
        _upsert_env({"AI_JUDGE_ENABLED": nxt})
        _answer_cb(cb_id, "🟢 تم تشغيل الخبير 17" if nxt == "1" else "🔴 تم إيقاف الخبير 17")
        t, b = _screen_ai17(5, "✅ تم الحفظ — يطبّق بالمحرك فوراً بدون ريستارت.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_sh":
        env = _read_env()
        nxt = "0" if env.get("AI_SHADOW_MODE", "0") == "1" else "1"
        _upsert_env({"AI_SHADOW_MODE": nxt})
        _answer_cb(cb_id, "👁 تم التحويل لصامت" if nxt == "1" else "⚡ تم التحويل لفعّال")
        t, b = _screen_ai17(5, "✅ تم تحديث الوضع فورياً.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:sp_cyc":
        env = _read_env()
        cur = env.get("MAX_SPREAD_USD", "0.70")
        ring = ["0.50", "0.70", "0.90", "1.20"]
        nxt = ring[(ring.index(cur) + 1) % len(ring)] if cur in ring else "0.70"
        _upsert_env({"MAX_SPREAD_USD": nxt})
        _answer_cb(cb_id, f"حد السبريد الآن {nxt}$")
        t, b = _screen_ai17(5, f"📏 تم ضبط حد السبريد إلى <code>{nxt}$</code> فوراً.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ai_test":
        _answer_cb(cb_id, "جاري اختبار سرعة AI...")
        note = ""
        try:
            import ai_candle_judge as aj
            if hasattr(aj, "_load_local_env"):
                aj._load_local_env(force=True)
            s1 = [{"o": 2650.0, "h": 2650.8, "l": 2649.8, "c": 2650.7}, {"o": 2650.7, "h": 2651.5, "l": 2650.6, "c": 2651.4},
                  {"o": 2651.4, "h": 2652.1, "l": 2651.3, "c": 2652.0}, {"o": 2652.0, "h": 2652.9, "l": 2651.9, "c": 2652.8},
                  {"o": 2652.8, "h": 2653.6, "l": 2652.7, "c": 2653.5}]
            s5 = [{"o": 2648.0, "h": 2651.0, "l": 2647.5, "c": 2650.7}, {"o": 2650.7, "h": 2653.6, "l": 2650.5, "c": 2653.5}]
            v, ms = aj.get_judge().judge("BUY", 2653.5, 55.0, 60.0, s1, s5, {"regime": "TREND_IMPULSE"})
            note = f"🧪 <b>نجح الاختبار:</b> <code>{_esc(v.get('provider'))}</code>\n⚡ السرعة: <code>{ms}ms</code> | القرار: <b>{_esc(v.get('action'))}</b> (خطر {v.get('trap_risk')}%)"
        except Exception as e:
            note = f"⚠️ خطأ: <code>{_esc(e)}</code>"
        t, b = _screen_ai17(5, note)
        _send_or_edit(chat_id, t, b, mid)

    elif data in ("dp:engine", "dp:engine_all"):
        _answer_cb(cb_id)
        t, b = _screen_engine(show_all=(data == "dp:engine_all"))
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:pace:"):
        val = data.split(":")[-1]
        _set_set("pace_mode", val)
        ok, _ = _push_cmd("SET_PACE", {"pace": val, "value": val})
        _answer_cb(cb_id, f"الإيقاع الآن: {val}")
        t, b = _screen_engine(False, f"✅ تم ضبط الإيقاع إلى <code>{val}</code> ({'وصل للمحرك' if ok else 'حُفظ بالإعدادات'}).")
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:cons:"):
        val = data.split(":")[-1]
        _set_set("consensus_level", val)
        ok, _ = _push_cmd("SET_CONSENSUS", {"consensus": val, "level": val, "value": val})
        _answer_cb(cb_id, f"الإجماع الآن: {val}")
        t, b = _screen_engine(False, f"✅ تم ضبط الإجماع إلى <code>{val}</code> ({'وصل للمحرك' if ok else 'حُفظ بالإعدادات'}).")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:eng_pause":
        cur = _get_set("engine_paused", "0") == "1"
        _set_set("engine_paused", "0" if cur else "1")
        _push_cmd("RESUME" if cur else "PAUSE")
        _answer_cb(cb_id, "▶️ تم استئناف المحرك" if cur else "⏸ تم إيقاف البحث مؤقتاً")
        t, b = _screen_engine()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:dna_learn":
        _push_cmd("FORCE_LEARN")
        _answer_cb(cb_id, "🧬 تم إرسال أمر التعلم")
        t, b = _screen_engine(False, "🧬 تم إرسال أمر تحفيز التعلم العميق لجينات DNA.")
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:rep:"):
        days = int(data.split(":")[-1])
        _answer_cb(cb_id)
        t, b = _screen_reports(days, False)
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:rep_tr:"):
        parts = data.split(":")
        days, sh = int(parts[2]), bool(int(parts[3]))
        _answer_cb(cb_id)
        t, b = _screen_reports(days, sh)
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:biz":
        _answer_cb(cb_id)
        t, b = _screen_biz("hub")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:biz_ch":
        _answer_cb(cb_id)
        t, b = _screen_biz("channels")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:biz_vip":
        _answer_cb(cb_id)
        t, b = _screen_biz("vips")
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:ch_tog:"):
        rid = int(data.split(":")[-1])
        st_m = _toggle_channel(rid)
        _answer_cb(cb_id, st_m)
        t, b = _screen_biz("channels", st_m)
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:vip_ren:"):
        t_uid = int(data.split(":")[-1])
        msg_r = _vip_upsert(t_uid, 30)
        _answer_cb(cb_id, msg_r)
        t, b = _screen_biz("vips", msg_r)
        _send_or_edit(chat_id, t, b, mid)

    elif data.startswith("dp:vip_del:"):
        t_uid = int(data.split(":")[-1])
        msg_r = _vip_delete(t_uid)
        _answer_cb(cb_id, msg_r)
        t, b = _screen_biz("vips", msg_r)
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:vip_add":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "vip_add", "ts": time.time()}
        _send_or_edit(
            chat_id,
            "💎 <b>إضافة مشترك VIP جديد</b>\nأرسل الآن: <code>آيدي_المشترك عدد_الأيام</code>\nمثال: <code>123456789 30</code>",
            [[{"text": "❌ إلغاء", "callback_data": "dp:biz_vip"}]],
            mid,
        )

    elif data == "dp:adm_add":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "adm_add", "ts": time.time()}
        _send_or_edit(
            chat_id,
            "👮 <b>إضافة مشرف جديد</b>\nأرسل الآن آيدي المشرف (أرقام فقط):",
            [[{"text": "❌ إلغاء", "callback_data": "dp:biz_vip"}]],
            mid,
        )

    elif data == "dp:tools":
        _answer_cb(cb_id)
        t, b = _screen_tools()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:news":
        _answer_cb(cb_id, "جاري جلب الأخبار...")
        nlines = _get_gold_news_lines()
        t, b = _screen_tools("📰 <b>أخبار الدولار والذهب اليوم (توقيت بغداد):</b>\n" + "\n".join(nlines))
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:lot_calc":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "lot_calc", "ts": time.time()}
        _send_or_edit(
            chat_id,
            "🧮 <b>حاسبة اللوت وإدارة المخاطر للذهب</b>\nأرسل الآن رصيد حسابك بالدولار (مثال: <code>500</code> أو <code>1000</code>):",
            [[{"text": "❌ إلغاء", "callback_data": "dp:tools"}]],
            mid,
        )

    elif data == "dp:alert_add":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "alert_add", "ts": time.time()}
        g = _live_gold()
        cur = f"${g['mid']:.2f}" if g["mid"] else "—"
        _send_or_edit(
            chat_id,
            f"🔔 <b>إضافة تنبيه سعري للذهب</b>\nالسعر الحالي: <code>{cur}</code>\n\nأرسل السعر المستهدف كرقم فقط (مثال: <code>4350</code>):",
            [[{"text": "❌ إلغاء", "callback_data": "dp:tools"}]],
            mid,
        )

    elif data == "dp:mt5_cal":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "mt5_cal", "ts": time.time()}
        g = _live_gold()
        cur = f"${g['mid']:.2f}" if g["mid"] else "—"
        _send_or_edit(
            chat_id,
            f"⚖️ <b>معايرة سعر الذهب مع MT5</b>\nالسعر بالبوت الآن: <code>{cur}</code>\n\nأرسل السعر الظاهر عندك في MT5 كرقم فقط:",
            [[{"text": "❌ إلغاء", "callback_data": "dp:live"}]],
            mid,
        )

    elif data == "dp:health":
        _answer_cb(cb_id)
        t, b = _screen_health()
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:ram_clean":
        _answer_cb(cb_id, "جاري تنظيف الرام...")
        b_mb = _bots_ram()["total_mb"]
        try:
            import apex_ram_diet as _diet
            _diet.run_diet_cycle("main")
        except Exception:
            pass
        a_mb = _bots_ram()["total_mb"]
        t, b = _screen_health(f"🧹 <b>تم التنظيف:</b> <code>{b_mb} MB</code> ⬅️ <code>{a_mb} MB</code> + ضغط WAL.")
        _send_or_edit(chat_id, t, b, mid)

    elif data == "dp:backup":
        _answer_cb(cb_id, "جاري تجهيز الملف...")
        msg_b = _send_backup_zip(chat_id)
        t, b = _screen_health(msg_b)
        _send_or_edit(chat_id, t, b, mid)


def _handle_msg(msg: Dict[str, Any]) -> None:
    uid = int((msg.get("from") or {}).get("id") or 0)
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    txt = str(msg.get("text") or "").strip()
    if not _is_auth(uid):
        return

    # Any slash command simply opens the clean unified button panel (zero slash clutter)
    if txt.startswith("/"):
        _PENDING_INPUT.pop(uid, None)
        t, b = _screen_home()
        _send_or_edit(chat_id, t, b)
        return

    pend = _PENDING_INPUT.pop(uid, None)
    if not pend or (time.time() - pend.get("ts", 0) > 180):
        return

    mode = pend.get("mode")
    if mode == "mt5_cal":
        try:
            mp = float(txt.replace(",", ".").strip())
            g = _live_gold()
            if g["raw_mid"] and mp > 500:
                off = round(mp - g["raw_mid"], 2)
                _set_set("offset_XAUUSD", str(off))
                try:
                    import apex_fusion_engine as afe
                    if hasattr(afe, "set_broker_offset"):
                        afe.set_broker_offset("XAU/USD", off)
                except Exception:
                    pass
                note = f"✅ تمت المعايرة بنجاح! الأوفست الجديد: <code>{off:+.2f}$</code>"
            else:
                note = "⚠️ تعذر قراءة السعر الحي الآن."
        except Exception:
            note = "⚠️ أرسل رقم صحيح مثل <code>4325.50</code>"
        t, b = _screen_live(note)
        _send_or_edit(chat_id, t, b)

    elif mode == "lot_calc":
        try:
            bal = float(txt.replace(",", ".").replace("$", "").strip())
            if bal <= 0:
                raise ValueError("bad")
            sl_usd = 6.0  # standard APEX gold SL ~60 pips ($6)
            lines = [f"🧮 <b>خطة اللوت لرصيد ${bal:,.0f} (ستوب افتراضي {sl_usd}$):</b>"]
            for label, pct in (("🛡 محافظ (1%)", 0.01), ("⚖️ متوازن (2%)", 0.02), ("🚀 هجومي (3%)", 0.03)):
                risk_usd = bal * pct
                lot = max(0.01, round(risk_usd / (sl_usd * 100.0), 2))
                re_lot = round(lot * 2.0, 2)
                lines.append(f"• {label}: دخول <b>{lot:.2f}</b> | تعزيز (دبل): <code>{re_lot:.2f}</code> (مخاطرة ${risk_usd:.1f})")
            note = "\n".join(lines)
        except Exception:
            note = "⚠️ أرسل رقم الرصيد فقط مثل <code>500</code> أو <code>1000</code>"
        t, b = _screen_tools(note)
        _send_or_edit(chat_id, t, b)

    elif mode == "alert_add":
        try:
            tp = float(txt.replace(",", ".").strip())
            if tp < 500:
                raise ValueError("bad")
            g = _live_gold()
            note = _add_price_alert(tp, g["mid"])
        except Exception:
            note = "⚠️ أرسل سعر صحيح مثل <code>4350</code>"
        t, b = _screen_tools(note)
        _send_or_edit(chat_id, t, b)

    elif mode == "vip_add":
        parts = txt.split()
        try:
            t_uid = int(parts[0])
            days = int(parts[1]) if len(parts) >= 2 else 30
            note = _vip_upsert(t_uid, days)
        except Exception:
            note = "⚠️ الصيغة: <code>آيدي عدد_الأيام</code> (مثال: <code>123456789 30</code>)"
        t, b = _screen_biz("vips", note)
        _send_or_edit(chat_id, t, b)

    elif mode == "adm_add":
        try:
            t_uid = int(txt.strip())
            c = _db(DB_PRO)
            if c:
                ac = _cols(c, "bot_admins")
                ic = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in ac), "user_id")
                c.execute(f"INSERT OR IGNORE INTO bot_admins ({ic}) VALUES (?)", (t_uid,))
                c.commit()
                c.close()
                note = f"✅ تمت إضافة المشرف <code>{t_uid}</code>"
            else:
                note = "⚠️ القاعدة غير متاحة"
        except Exception:
            note = "⚠️ أرسل رقم الآيدي فقط"
        t, b = _screen_biz("vips", note)
        _send_or_edit(chat_id, t, b)


def _should_intercept(u: Dict[str, Any]) -> bool:
    if not isinstance(u, dict):
        return False
    cb = u.get("callback_query")
    if isinstance(cb, dict):
        uid = int((cb.get("from") or {}).get("id") or 0)
        chat_type = ((cb.get("message") or {}).get("chat") or {}).get("type", "private")
        data = str(cb.get("data") or "")
        if data.startswith("dp:"):
            return True
        if chat_type == "private" and _is_auth(uid):
            return True
        return False

    msg = u.get("message")
    if isinstance(msg, dict):
        chat = msg.get("chat") or {}
        if chat.get("type") != "private":
            return False
        uid = int((msg.get("from") or {}).get("id") or 0)
        if not _is_auth(uid):
            return False
        txt = str(msg.get("text") or "").strip()
        if txt.startswith("/"):
            return True
        pend = _PENDING_INPUT.get(uid)
        if pend and (time.time() - pend.get("ts", 0) <= 180) and txt:
            return True
    return False


def _dispatch_update(u: Dict[str, Any]) -> None:
    try:
        if "callback_query" in u:
            _handle_cb(u["callback_query"])
        elif "message" in u:
            _handle_msg(u["message"])
    except Exception as exc:
        print(f"[DEV-PANEL v3] dispatch error: {exc}", flush=True)


def _clean_slash_commands() -> None:
    if _STATE["commands_cleaned"]:
        return
    _STATE["commands_cleaned"] = True
    try:
        owner_id = int(_STATE.get("owner_id", 5773122107))
        _tg_call(
            "setMyCommands",
            {
                "commands": [{"command": "start", "description": "🏠 فتح لوحة قيادة المطور"}],
                "scope": {"type": "chat", "chat_id": owner_id},
            },
            timeout=6.0,
        )
    except Exception:
        pass


def attach_namespace(ns: Optional[Dict[str, Any]] = None) -> None:
    if isinstance(ns, dict):
        _STATE["ns"] = ns
        if not _STATE["token"]:
            tok = _discover_token(ns)
            if tok:
                _STATE["token"] = tok


def install_dev_panel(ns: Optional[Dict[str, Any]] = None) -> bool:
    attach_namespace(ns)
    if _STATE["installed"]:
        return True
    _STATE["installed"] = True

    env = _read_env()
    try:
        _STATE["owner_id"] = int(env.get("OWNER_ID") or (ns or {}).get("OWNER_ID") or 5773122107)
    except Exception:
        _STATE["owner_id"] = 5773122107

    if not _STATE["token"]:
        _STATE["token"] = _discover_token(ns)

    orig_req = requests.Session.request

    def _wrapped_request(self: requests.Session, method: str, url: str, *args: Any, **kwargs: Any) -> requests.Response:
        if getattr(_TLS, "bypass", False):
            return orig_req(self, method, url, *args, **kwargs)

        resp = orig_req(self, method, url, *args, **kwargs)
        u_str = str(url or "")
        if "api.telegram.org/bot" not in u_str or "/getUpdates" not in u_str or resp.status_code != 200:
            return resp

        _STATE["getupdates_seen"] += 1
        if not _STATE["token"]:
            m = re.search(r"api\.telegram\.org/bot([^/]+)/", u_str)
            if m:
                _STATE["token"] = m.group(1)
        if _STATE["token"] and not _STATE["commands_cleaned"]:
            threading.Thread(target=_clean_slash_commands, daemon=True).start()

        try:
            data = resp.json()
        except Exception:
            return resp

        if not (isinstance(data, dict) and data.get("ok") and isinstance(data.get("result"), list)):
            return resp

        changed = False
        new_res = []
        for upd in data["result"]:
            uid_num = int(upd.get("update_id") or 0)
            if _should_intercept(upd):
                changed = True
                with _LOCK:
                    already = uid_num in _SEEN_UPDATES
                    if not already and uid_num:
                        _SEEN_UPDATES[uid_num] = time.time()
                        while len(_SEEN_UPDATES) > 150:
                            _SEEN_UPDATES.popitem(last=False)
                if not already:
                    threading.Thread(target=_dispatch_update, args=(upd,), daemon=True).start()
                new_res.append({"update_id": uid_num})
            else:
                new_res.append(upd)

        if changed:
            data["result"] = new_res
            resp._content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        return resp

    requests.Session.request = _wrapped_request  # type: ignore[assignment]
    print(f"[DEV-PANEL v3] ACTIVE & LISTENING (owner={_STATE['owner_id']}, token={'YES' if _STATE['token'] else 'AUTO'})", flush=True)
    return True


if __name__ == "__main__":
    if "--send-home" in sys.argv:
        env = _read_env()
        _STATE["owner_id"] = int(env.get("OWNER_ID") or 5773122107)
        _STATE["token"] = _discover_token()
        _clean_slash_commands()
        t, b = _screen_home()
        mid = _send_or_edit(_STATE["owner_id"], t, b)
        print("SENT_HOME_MSG_ID:", mid)
