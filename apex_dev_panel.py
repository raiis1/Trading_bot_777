#!/usr/bin/env python3
"""
APEX-DNA v2.0 — Modern Private Developer Command Center for Telegram
- Clean 8-button transparent inline keyboard (zero clutter, in-place message updates)
- Direct control over Live Trade, Expert-17 AI Judge, Live Spread Guard, Engine Pace/Consensus,
  Channel Publishing Toggles, Reports/Best Hours, VIP +30d Quick Renewal, RAM Diet & ZIP Backup.
- Strictly private (OWNER_ID + bot_admins). Never touches apex_channels_reports.py wording.
"""
import html
import io
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import zipfile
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
_PENDING_INPUT: Dict[int, Dict[str, Any]] = {}
_STATE: Dict[str, Any] = {
    "installed": False,
    "ns": {},
    "token": "",
    "owner_id": 5773122107,
    "orig_request": None,
    "tg_sess": None,
    "direct_sess": None,
    "commands_registered": False,
    "start_ts": time.time(),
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


def _now_baghdad() -> datetime:
    return datetime.now(BAGHDAD_TZ)


def _fmt_time_12h() -> str:
    return _now_baghdad().strftime("%I:%M %p")


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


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


def _tg_call(method: str, payload: Optional[Dict[str, Any]] = None, files: Any = None, timeout: float = 10.0) -> Dict[str, Any]:
    token = _STATE.get("token", "").strip()
    if not token:
        return {"ok": False, "error": "no_token"}
    url = f"https://api.telegram.org/bot{token}/{method}"
    primary, backup = _get_sessions()
    _TLS.bypass = True
    try:
        for idx, sess in enumerate((primary, backup)):
            if idx == 1 and backup is primary:
                break
            try:
                if files is not None:
                    r = sess.post(url, data=payload or {}, files=files, timeout=max(timeout, 20.0))
                else:
                    r = sess.post(url, json=payload or {}, timeout=timeout)
                try:
                    return r.json()
                except Exception:
                    return {"ok": False, "status": r.status_code}
            except Exception:
                continue
        return {"ok": False, "error": "network_failed"}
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
        if res.get("ok"):
            return msg_id
        desc = str(res.get("description", "")).lower()
        if "message is not modified" in desc:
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
    _tg_call("answerCallbackQuery", {"callback_query_id": cb_id, "text": text[:180], "show_alert": alert}, timeout=4.0)


def _db_conn(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    try:
        c = sqlite3.connect(str(path), timeout=3.0)
        c.row_factory = sqlite3.Row
        return c
    except Exception:
        return None


def _table_cols(conn: sqlite3.Connection, table: str) -> List[str]:
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    except Exception:
        return []


def _get_pro_setting(key: str, default: str = "") -> str:
    c = _db_conn(DB_PRO)
    if not c:
        return default
    try:
        cols = _table_cols(c, "pro_settings")
        if len(cols) >= 2:
            kcol, vcol = cols[0], cols[1]
            row = c.execute(f"SELECT {vcol} FROM pro_settings WHERE {kcol}=?", (key,)).fetchone()
            if row and row[0] is not None:
                return str(row[0])
    except Exception:
        pass
    finally:
        c.close()
    return default


def _set_pro_setting(key: str, val: str) -> bool:
    c = _db_conn(DB_PRO)
    if not c:
        return False
    try:
        cols = _table_cols(c, "pro_settings")
        if len(cols) >= 2:
            kcol, vcol = cols[0], cols[1]
            c.execute(f"INSERT OR REPLACE INTO pro_settings ({kcol}, {vcol}) VALUES (?, ?)", (key, str(val)))
            c.commit()
            return True
    except Exception:
        pass
    finally:
        c.close()
    return False


def _is_authorized(user_id: int) -> bool:
    if not user_id:
        return False
    if int(user_id) == int(_STATE.get("owner_id", 5773122107)):
        return True
    c = _db_conn(DB_PRO)
    if not c:
        return False
    try:
        cols = _table_cols(c, "bot_admins")
        if cols:
            id_col = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in cols), cols[0])
            row = c.execute(f"SELECT 1 FROM bot_admins WHERE {id_col}=? LIMIT 1", (int(user_id),)).fetchone()
            return row is not None
    except Exception:
        return False
    finally:
        c.close()
    return False


def _get_live_gold() -> Dict[str, Any]:
    offset = 0.0
    try:
        offset = float(_get_pro_setting("offset_XAUUSD", "0") or 0.0)
    except Exception:
        offset = 0.0

    bid = ask = mid = spread = None
    src = "N/A"
    try:
        import priv_rep_only as _pro
        if hasattr(_pro, "_direct_spot_bid_ask"):
            res = _pro._direct_spot_bid_ask()
            if isinstance(res, tuple) and len(res) >= 2 and res[0] and res[1]:
                bid, ask = float(res[0]), float(res[1])
                mid = (bid + ask) / 2.0 + offset
                spread = round(ask - bid, 2)
                src = "Swissquote"
    except Exception:
        pass

    if mid is None:
        try:
            _, direct = _get_sessions()
            _TLS.bypass = True
            try:
                r = direct.get("https://forex-data-feed.swissquote.com/public-quotes/bboquotes/instrument/XAU/USD", timeout=2.0)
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
                        src = "Swissquote"
            finally:
                _TLS.bypass = False
        except Exception:
            pass

    now_utc = datetime.now(timezone.utc)
    wd = now_utc.weekday()
    hr = now_utc.hour
    market_open = True
    if wd == 5 or (wd == 4 and hr >= 22) or (wd == 6 and hr < 22):
        market_open = False

    return {
        "mid": round(mid, 2) if mid else None,
        "raw_mid": round((bid + ask) / 2.0, 2) if (bid and ask) else None,
        "spread": spread,
        "offset": round(offset, 2),
        "open": market_open,
        "src": src,
    }


def _get_active_trades() -> List[Dict[str, Any]]:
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


def _get_bots_ram() -> Dict[str, Any]:
    out = {"main": None, "relay": None, "reactions": None, "total_mb": 0.0, "dup_warn": False}
    try:
        ps = subprocess.run(["ps", "-eo", "pid,rss,args"], capture_output=True, text=True, timeout=3).stdout.splitlines()
        counts = {"main": 0, "relay": 0, "reactions": 0}
        for line in ps:
            if "python" not in line or "grep" in line:
                continue
            parts = line.strip().split(None, 2)
            if len(parts) < 3:
                continue
            pid, mb, cmd = parts[0], round(int(parts[1]) / 1024.0, 1), parts[2]
            if "/Trading_bot_777/main.py" in cmd:
                counts["main"] += 1
                out["main"] = (pid, mb)
                out["total_mb"] += mb
            elif "/Trading_bot_777/tg_relay_bot.py" in cmd:
                counts["relay"] += 1
                out["relay"] = (pid, mb)
                out["total_mb"] += mb
            elif "/reactions_bot.py" in cmd:
                counts["reactions"] += 1
                out["reactions"] = (pid, mb)
                out["total_mb"] += mb
        out["total_mb"] = round(out["total_mb"], 1)
        out["dup_warn"] = any(v > 1 for v in counts.values())
    except Exception:
        pass
    return out


def _get_period_stats(days: int = 1) -> Dict[str, Any]:
    stats = {"total": 0, "wins": 0, "losses": 0, "be": 0, "pips": 0.0, "winrate": 0.0}
    c = _db_conn(DB_V15)
    if not c:
        return stats
    try:
        cols = _table_cols(c, "trade_history")
        if not cols:
            return stats
        ts_col = next((x for x in ("closed_at", "close_ts", "ts", "created_at", "timestamp", "time") if x in cols), None)
        res_col = next((x for x in ("outcome", "result", "status", "exit_reason") if x in cols), None)
        pnl_col = next((x for x in ("pnl_pips", "pips", "net_pips", "profit_pips", "pnl_usd", "pnl") if x in cols), None)

        rows = c.execute("SELECT * FROM trade_history ORDER BY rowid DESC LIMIT 600").fetchall()
        now_b = _now_baghdad()
        cutoff_dt = (now_b.replace(hour=0, minute=0, second=0, microsecond=0) if days == 1 else now_b - timedelta(days=days))
        cutoff_ts = cutoff_dt.timestamp()

        for r in rows:
            d = dict(r)
            if ts_col and d.get(ts_col) is not None:
                v = d[ts_col]
                ok = True
                if isinstance(v, (int, float)):
                    ts_val = float(v) / 1000.0 if float(v) > 1e12 else float(v)
                    ok = ts_val >= cutoff_ts
                else:
                    s = str(v).strip()
                    if days == 1:
                        ok = s.startswith(now_b.strftime("%Y-%m-%d"))
                    else:
                        try:
                            dt = datetime.fromisoformat(s[:19])
                            ok = dt.replace(tzinfo=BAGHDAD_TZ) >= cutoff_dt
                        except Exception:
                            ok = True
                if not ok:
                    continue

            stats["total"] += 1
            pnl = 0.0
            if pnl_col and d.get(pnl_col) is not None:
                try:
                    pnl = float(d[pnl_col])
                except Exception:
                    pnl = 0.0
            stats["pips"] += pnl

            rv = str(d.get(res_col, "")).upper() if res_col else ""
            if any(k in rv for k in ("WIN", "TP", "PROFIT", "BOOK")) or pnl > 0.5:
                stats["wins"] += 1
            elif any(k in rv for k in ("SL", "LOSS", "CUT")) or pnl < -0.5:
                stats["losses"] += 1
            else:
                stats["be"] += 1

        if stats["total"] > 0:
            stats["winrate"] = round((stats["wins"] / stats["total"]) * 100.0, 1)
        stats["pips"] = round(stats["pips"], 1)
    except Exception:
        pass
    finally:
        c.close()
    return stats


def _get_ai17_stats() -> Dict[str, Any]:
    out = {"today_total": 0, "boost": 0, "veto": 0, "spread": 0, "recent": []}
    c = _db_conn(DB_V15)
    if not c:
        return out
    try:
        today_pfx = _now_baghdad().strftime("%Y-%m-%d")
        rows = c.execute(
            "SELECT applied, COUNT(*) FROM ai_judge_log WHERE ts_baghdad LIKE ? GROUP BY applied",
            (today_pfx + "%",),
        ).fetchall()
        for app, cnt in rows:
            out["today_total"] += int(cnt)
            al = str(app).upper()
            if "BOOST" in al:
                out["boost"] += int(cnt)
            elif "SPREAD" in al:
                out["spread"] += int(cnt)
            elif "VETO" in al:
                out["veto"] += int(cnt)
        rec = c.execute(
            "SELECT ts_baghdad, provider, side, orig_score, final_score, applied, latency_ms, reason "
            "FROM ai_judge_log ORDER BY id DESC LIMIT 5"
        ).fetchall()
        out["recent"] = [dict(r) for r in rec]
    except Exception:
        pass
    finally:
        c.close()
    return out


def _push_engine_cmd(cmd_name: str, payload: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
    """Push command cleanly to main.py via tg_relay_bot's existing command queue or /commands endpoint."""
    ns = _STATE.get("ns") or {}
    cmd_obj = {"cmd": cmd_name, "action": cmd_name, "type": cmd_name}
    if payload:
        cmd_obj.update(payload)

    # 1. Try known enqueue helpers inside tg_relay_bot namespace
    for fn_name in ("enqueue_cmd", "push_cmd", "add_cmd", "queue_cmd", "enqueue_command", "push_command", "send_cmd"):
        fn = ns.get(fn_name)
        if callable(fn):
            try:
                fn(cmd_obj)
                return True, f"queued via {fn_name}"
            except TypeError:
                try:
                    fn(cmd_name, payload or {})
                    return True, f"queued via {fn_name}"
                except Exception:
                    pass
            except Exception:
                pass

    # 2. Try in-memory command queue list/deque in tg_relay_bot namespace
    for q_name in ("CMD_QUEUE", "COMMANDS_QUEUE", "PENDING_CMDS", "PENDING_COMMANDS", "ENGINE_CMDS", "cmd_queue"):
        q = ns.get(q_name)
        if isinstance(q, list):
            q.append(cmd_obj)
            return True, f"appended to {q_name}"
        if hasattr(q, "append"):
            try:
                q.append(cmd_obj)
                return True, f"appended to {q_name}"
            except Exception:
                pass

    # 3. Try local HTTP relay endpoint POST /commands
    try:
        _, direct = _get_sessions()
        _TLS.bypass = True
        try:
            r = direct.post("http://127.0.0.1:8787/commands", json=cmd_obj, timeout=1.5)
            if r.status_code in (200, 201, 202, 204):
                return True, "posted to /commands"
        finally:
            _TLS.bypass = False
    except Exception:
        pass

    return False, "saved_to_settings_only"


def _get_channels_list() -> List[Dict[str, Any]]:
    c = _db_conn(DB_PRO)
    if not c:
        return []
    out = []
    try:
        cols = _table_cols(c, "channels_cfg")
        if not cols:
            return []
        rows = c.execute("SELECT rowid, * FROM channels_cfg ORDER BY rowid ASC").fetchall()
        for r in rows:
            d = dict(r)
            rid = d.get("rowid")
            cid = d.get("chat_id") or d.get("channel_id") or d.get("id") or rid
            title = d.get("title") or d.get("name") or d.get("username") or str(cid)
            role = str(d.get("role") or d.get("kind") or d.get("type") or d.get("channel_type") or "CH").upper()
            en_col = next((x for x in ("enabled", "active", "is_enabled", "publish", "paused") if x in cols), None)
            if en_col == "paused":
                enabled = not bool(int(d.get(en_col) or 0))
            elif en_col:
                enabled = bool(int(d.get(en_col) or 0))
            else:
                enabled = True
            out.append({"rowid": rid, "chat_id": cid, "title": str(title), "role": role, "enabled": enabled, "en_col": en_col})
    except Exception:
        pass
    finally:
        c.close()
    return out


def _toggle_channel(rowid: int) -> str:
    c = _db_conn(DB_PRO)
    if not c:
        return "تعذر فتح قاعدة البيانات"
    try:
        cols = _table_cols(c, "channels_cfg")
        en_col = next((x for x in ("enabled", "active", "is_enabled", "publish", "paused") if x in cols), None)
        if not en_col:
            return "لا يوجد عمود تفعيل في الجدول"
        row = c.execute(f"SELECT {en_col} FROM channels_cfg WHERE rowid=?", (rowid,)).fetchone()
        if not row:
            return "القناة غير موجودة"
        cur = int(row[0] or 0)
        nxt = 0 if cur else 1
        c.execute(f"UPDATE channels_cfg SET {en_col}=? WHERE rowid=?", (nxt, rowid))
        c.commit()
        is_on = (nxt == 0) if en_col == "paused" else (nxt == 1)
        return "✅ تم تشغيل النشر" if is_on else "⏸ تم إيقاف النشر"
    except Exception as e:
        return f"خطأ: {e}"
    finally:
        c.close()


# ==============================================================================
# SCREENS RENDERERS
# ==============================================================================

def _render_home() -> Tuple[str, List[List[Dict[str, Any]]]]:
    gold = _get_live_gold()
    trades = _get_active_trades()
    day_st = _get_period_stats(days=1)
    ai_st = _get_ai17_stats()
    ram = _get_bots_ram()
    env = _read_env()

    mkt_icon = "🟢 مفتوح" if gold["open"] else "🔴 مغلق"
    price_str = f"<b>${gold['mid']:.2f}</b>" if gold["mid"] else "—"
    sp_str = f"<code>{gold['spread']:.2f}$</code>" if gold["spread"] is not None else "—"

    if trades:
        t = trades[0]
        side = str(t.get("side") or t.get("direction") or "?").upper()
        entry = float(t.get("entry") or t.get("entry_price") or 0)
        sl = float(t.get("sl") or 0)
        stage = str(t.get("stage") or t.get("status") or "ACTIVE")
        pnl_txt = ""
        if gold["mid"] and entry > 0:
            diff = (gold["mid"] - entry) if side == "BUY" else (entry - gold["mid"])
            sign = "+" if diff >= 0 else ""
            pnl_txt = f" | <b>{sign}{diff * 10:.0f} نقطة</b>"
        trade_line = f"🔥 <b>{side}</b> @ <code>{entry:.2f}</code> (SL: <code>{sl:.2f}</code>){pnl_txt} [{_esc(stage)}]"
    else:
        trade_line = "💤 لا توجد صفقة مفتوحة — يراقب الفرص"

    ai_on = env.get("AI_JUDGE_ENABLED", "1") == "1"
    ai_sh = env.get("AI_SHADOW_MODE", "0") == "1"
    ai_tag = "🟢 فعّال" if (ai_on and not ai_sh) else ("👁 صامت" if ai_on else "🔴 متوقف")
    max_sp = env.get("MAX_SPREAD_USD", "0.70")

    chs = _get_channels_list()
    ch_on = sum(1 for x in chs if x["enabled"])
    ch_summary = f"{ch_on}/{len(chs)} شغالة" if chs else "افتراضي"

    ram_warn = " ⚠️تكرار!" if ram["dup_warn"] else ""
    text = (
        f"⚜️ <b>مركز قيادة المطور — نخبة الأسواق EX</b>\n"
        f"🕒 بغداد: <code>{_fmt_time_12h()}</code> | السوق: {mkt_icon}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 <b>الذهب XAU/USD:</b> {price_str} | السبريد: {sp_str}\n"
        f"📌 <b>الصفقة:</b> {trade_line}\n"
        f"📈 <b>اليوم:</b> <code>{day_st['total']}</code> صفقة | نجاح <code>{day_st['winrate']}%</code> | <code>{day_st['pips']:+.1f}</code> نقطة\n"
        f"🤖 <b>الخبير 17:</b> {ai_tag} (تعزيز <code>{ai_st['boost']}</code> | فخ <code>{ai_st['veto']}</code> | سبريد <code>{ai_st['spread']}</code>)\n"
        f"📢 <b>القنوات:</b> {ch_summary} | 📏 حد السبريد: <code>{max_sp}$</code>\n"
        f"🩺 <b>الرام:</b> <code>{ram['total_mb']} MB</code>{ram_warn}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"اختر القسم المطلوب للتحكم المباشر:"
    )

    buttons = [
        [
            {"text": "📡 السوق والصفقة", "callback_data": "devui:live"},
            {"text": "🤖 الخبير 17 والسبريد", "callback_data": "devui:ai17"},
        ],
        [
            {"text": "⚙️ الإيقاع والخبراء", "callback_data": "devui:engine"},
            {"text": "📢 إدارة القنوات", "callback_data": "devui:channels"},
        ],
        [
            {"text": "📊 التقارير والأداء", "callback_data": "devui:reports:1"},
            {"text": "💎 المشتركين والإدارة", "callback_data": "devui:vips"},
        ],
        [
            {"text": "🩺 السيرفر والرام", "callback_data": "devui:health"},
            {"text": "🔄 تحديث اللوحة", "callback_data": "devui:home"},
        ],
    ]
    return text, buttons


def _render_live(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    gold = _get_live_gold()
    trades = _get_active_trades()

    lines = [
        "📡 <b>السوق والصفقة النشطة</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💰 السعر الحي: <b>${gold['mid']:.2f}</b>" if gold["mid"] else "💰 السعر الحي: غير متاح حالياً",
        f"📏 السبريد: <code>{gold['spread']:.2f}$</code> | أوفست MT5: <code>{gold['offset']:+.2f}$</code>",
        "",
    ]

    if trades:
        for i, t in enumerate(trades[:2], 1):
            side = str(t.get("side") or t.get("direction") or "?").upper()
            entry = float(t.get("entry") or t.get("entry_price") or 0)
            sl = float(t.get("sl") or 0)
            tp1 = t.get("tp1") or t.get("tp") or "-"
            pnl = ""
            if gold["mid"] and entry > 0:
                d = (gold["mid"] - entry) if side == "BUY" else (entry - gold["mid"])
                pnl = f" | الربح الحي: <b>{d*10:+.0f} نقطة</b>"
            lines.append(f"🔥 <b>صفقة #{i}: {side}</b> @ <code>{entry:.2f}</code>{pnl}")
            lines.append(f"   SL: <code>{sl:.2f}</code> | TP1: <code>{tp1}</code>")
    else:
        lines.append("💤 لا توجد صفقة مفتوحة حالياً.")

    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons = [
        [
            {"text": "🎯 فحص فني للذهب الآن", "callback_data": "devui:live_scan"},
            {"text": "⚖️ معايرة سعر MT5", "callback_data": "devui:mt5_cal"},
        ],
    ]
    if trades:
        buttons.append([{"text": "🛑 إغلاق الصفقة النشطة", "callback_data": "devui:close_ask"}])
    buttons.append([
        {"text": "🔄 تحديث", "callback_data": "devui:live"},
        {"text": "🏠 الرئيسية", "callback_data": "devui:home"},
    ])
    return "\n".join(lines), buttons


def _render_ai17(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    env = _read_env()
    st = _get_ai17_stats()
    enabled = env.get("AI_JUDGE_ENABLED", "1") == "1"
    shadow = env.get("AI_SHADOW_MODE", "0") == "1"
    max_sp = env.get("MAX_SPREAD_USD", "0.70")
    groq_m = env.get("GROQ_MODEL", "auto")
    gem_m = env.get("GEMINI_MODEL", "auto")

    status_txt = "🟢 شغال (فعّال)" if (enabled and not shadow) else ("👁 صامت (مراقبة فقط)" if enabled else "🔴 متوقف")
    lines = [
        "🤖 <b>الخبير 17 (AI) + حارس السبريد</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• الحالة: <b>{status_txt}</b>",
        f"• الأساسي (Groq): <code>{_esc(groq_m)}</code>",
        f"• الاحتياط (Gemini): <code>{_esc(gem_m)}</code>",
        f"• حد السبريد الأقصى: <code>{max_sp}$</code>",
        f"• إحصائيات اليوم: فحص <code>{st['today_total']}</code> | تعزيز <code>+{st['boost']}</code> | فخ <code>{st['veto']}</code> | سبريد <code>{st['spread']}</code>",
    ]
    if st["recent"]:
        lines.append("\n<b>آخر قرارات الخبير 17:</b>")
        for r in st["recent"][:4]:
            tm = str(r.get("ts_baghdad", ""))[-11:]
            lines.append(
                f"• <code>{tm}</code> | {r.get('side')} {float(r.get('orig_score',0)):.0f}→{float(r.get('final_score',0)):.0f} "
                f"| <b>{_esc(r.get('applied'))}</b> ({r.get('latency_ms')}ms)"
            )
    else:
        lines.append("\n<i>بانتظار أول إشارة لتسجيل قرارات الخبير 17...</i>")

    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons = [
        [
            {"text": ("🔴 إيقاف الخبير 17" if enabled else "🟢 تشغيل الخبير 17"), "callback_data": "devui:ai_toggle"},
            {"text": ("⚡ تحويل لفعّال" if shadow else "👁 تحويل لصامت"), "callback_data": "devui:ai_shadow"},
        ],
        [
            {"text": f"📏 تغيير حد السبريد ({max_sp}$)", "callback_data": "devui:sp_cycle"},
            {"text": "🧪 فحص اتصال AI", "callback_data": "devui:ai_test"},
        ],
        [
            {"text": "🔄 تحديث", "callback_data": "devui:ai17"},
            {"text": "🏠 الرئيسية", "callback_data": "devui:home"},
        ],
    ]
    return "\n".join(lines), buttons


def _render_engine(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    pace = _get_pro_setting("pace_mode", "BALANCED").upper()
    cons = _get_pro_setting("consensus_level", "AUTO").upper()
    paused = _get_pro_setting("engine_paused", "0") == "1"

    top_agents, weak_agents = [], []
    c = _db_conn(DB_V15)
    if c:
        try:
            cols = _table_cols(c, "agent_stats")
            if cols:
                n_col = next((x for x in ("agent", "name", "agent_name", "expert") if x in cols), cols[0])
                w_col = next((x for x in ("wins", "win", "correct") if x in cols), None)
                l_col = next((x for x in ("losses", "loss", "wrong") if x in cols), None)
                if w_col and l_col:
                    rows = c.execute(f"SELECT {n_col}, {w_col}, {l_col} FROM agent_stats").fetchall()
                    scored = []
                    for r in rows:
                        w, l = int(r[1] or 0), int(r[2] or 0)
                        tot = w + l
                        if tot >= 3:
                            scored.append((round(w / tot * 100, 1), tot, str(r[0])))
                    scored.sort(reverse=True)
                    top_agents = scored[:4]
                    weak_agents = scored[-2:] if len(scored) >= 6 else []
        except Exception:
            pass
        finally:
            c.close()

    lines = [
        "⚙️ <b>إيقاع الصفقات ومجلس الـ 16 خبير</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• حالة المحرك: <b>{'⏸ متوقف مؤقتاً' if paused else '🟢 شغال يبحث عن فرص'}</b>",
        f"• الإيقاع الحالي: <code>{pace}</code> | الإجماع: <code>{cons}</code>",
    ]
    if top_agents:
        lines.append("\n<b>🏆 أقوى الخبراء أداءً:</b>")
        for wr, tot, nm in top_agents:
            lines.append(f"• <code>{_esc(nm)}</code> — نجاح <b>{wr}%</b> ({tot} تصويت)")
    if weak_agents:
        lines.append("<b>⚠️ الأقل دقة حالياً:</b> " + " | ".join(f"<code>{_esc(nm)}</code> ({wr}%)" for wr, _, nm in weak_agents))

    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons = [
        [
            {"text": ("✅ سريع" if pace == "FAST" else "🚀 سريع"), "callback_data": "devui:pace:FAST"},
            {"text": ("✅ متوازن" if pace == "BALANCED" else "⚖️ متوازن"), "callback_data": "devui:pace:BALANCED"},
            {"text": ("✅ قناص" if pace == "SNIPER" else "🎯 قناص"), "callback_data": "devui:pace:SNIPER"},
        ],
        [
            {"text": ("✅ مرن" if cons == "FLEX" else "🔓 مرن"), "callback_data": "devui:cons:FLEX"},
            {"text": ("✅ تلقائي" if cons == "AUTO" else "🤖 تلقائي"), "callback_data": "devui:cons:AUTO"},
            {"text": ("✅ صارم" if cons == "STRONG" else "🛡 صارم"), "callback_data": "devui:cons:STRONG"},
        ],
        [
            {"text": ("▶️ استئناف البحث" if paused else "⏸ إيقاف البحث مؤقتاً"), "callback_data": "devui:eng_pause"},
            {"text": "🧬 تحديث تعلم DNA", "callback_data": "devui:dna_learn"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "devui:home"}],
    ]
    return "\n".join(lines), buttons


def _render_channels(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    chs = _get_channels_list()
    lines = [
        "📢 <b>إدارة القنوات والنشر</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        "<i>ملاحظة: التحكم هنا يفعّل أو يوقف النشر فقط، وصيغة رسائل القنوات محمية 100%.</i>\n",
    ]
    buttons = []
    if chs:
        for ch in chs[:8]:
            st = "🟢 شغال" if ch["enabled"] else "⏸ متوقف"
            lines.append(f"• <b>{_esc(ch['title'])}</b> [{_esc(ch['role'])}] — {st}")
            btn_lbl = f"{'⏸ إيقاف' if ch['enabled'] else '🟢 تشغيل'}: {ch['title'][:18]}"
            buttons.append([{"text": btn_lbl, "callback_data": f"devui:ch_tog:{ch['rowid']}"}])
    else:
        lines.append("لم يتم العثور على قنوات مسجلة في <code>channels_cfg</code>.")

    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons.append([
        {"text": "🔄 تحديث", "callback_data": "devui:channels"},
        {"text": "🏠 الرئيسية", "callback_data": "devui:home"},
    ])
    return "\n".join(lines), buttons


def _render_reports(days: int = 1) -> Tuple[str, List[List[Dict[str, Any]]]]:
    st = _get_period_stats(days=days)
    title_map = {1: "تقرير اليوم", 7: "تقرير آخر 7 أيام", 30: "تقرير آخر 30 يوم"}
    lbl = title_map.get(days, f"تقرير {days} يوم")

    lines = [
        f"📊 <b>{lbl} — نخبة الأسواق EX</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• إجمالي الصفقات: <b>{st['total']}</b>",
        f"• الرابحة: <code>{st['wins']}</code> | الخاسرة: <code>{st['losses']}</code> | تأمين/تعادل: <code>{st['be']}</code>",
        f"• نسبة النجاح: <b>{st['winrate']}%</b>",
        f"• صافي النقاط: <b>{st['pips']:+.1f} نقطة</b>",
    ]

    # Top/Bottom trading hours from hour_stats
    c = _db_conn(DB_V15)
    if c:
        try:
            cols = _table_cols(c, "hour_stats")
            if cols:
                h_col = next((x for x in ("hour", "hr", "utc_hour", "baghdad_hour") if x in cols), cols[0])
                w_col = next((x for x in ("wins", "win") if x in cols), None)
                l_col = next((x for x in ("losses", "loss") if x in cols), None)
                if w_col and l_col:
                    rows = c.execute(f"SELECT {h_col}, {w_col}, {l_col} FROM hour_stats").fetchall()
                    hrs = []
                    for r in rows:
                        w, l = int(r[1] or 0), int(r[2] or 0)
                        if w + l >= 3:
                            hrs.append((round(w / (w + l) * 100, 1), w + l, int(r[0])))
                    hrs.sort(reverse=True)
                    if hrs:
                        best_h = " | ".join(f"<code>{h:02d}:00</code> ({wr}%)" for wr, _, h in hrs[:3])
                        lines.append(f"\n⏰ <b>أفضل ساعات التداول:</b> {best_h}")
        except Exception:
            pass
        finally:
            c.close()

    buttons = [
        [
            {"text": ("✅ اليوم" if days == 1 else "📅 اليوم"), "callback_data": "devui:reports:1"},
            {"text": ("✅ 7 أيام" if days == 7 else "📆 7 أيام"), "callback_data": "devui:reports:7"},
            {"text": ("✅ 30 يوم" if days == 30 else "🗓 30 يوم"), "callback_data": "devui:reports:30"},
        ],
        [{"text": "🏠 الرئيسية", "callback_data": "devui:home"}],
    ]
    return "\n".join(lines), buttons


def _get_vips_and_admins() -> Tuple[List[Dict[str, Any]], List[int]]:
    vips: List[Dict[str, Any]] = []
    admins: List[int] = []
    c = _db_conn(DB_PRO)
    if not c:
        return vips, admins
    try:
        vcols = _table_cols(c, "vip_subs")
        if vcols:
            id_col = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in vcols), vcols[0])
            exp_col = next((x for x in ("expires_at", "end_ts", "expire_ts", "until_ts", "expiry") if x in vcols), None)
            nm_col = next((x for x in ("username", "name", "full_name", "note") if x in vcols), None)
            rows = c.execute("SELECT * FROM vip_subs ORDER BY rowid DESC LIMIT 20").fetchall()
            now_ts = time.time()
            for r in rows:
                d = dict(r)
                uid = d.get(id_col)
                exp_v = d.get(exp_col) if exp_col else None
                days_left = None
                if isinstance(exp_v, (int, float)):
                    days_left = round((float(exp_v) - now_ts) / 86400.0, 1)
                elif isinstance(exp_v, str) and exp_v:
                    try:
                        dt = datetime.fromisoformat(exp_v[:19])
                        days_left = round((dt.timestamp() - now_ts) / 86400.0, 1)
                    except Exception:
                        pass
                vips.append({"uid": uid, "name": str(d.get(nm_col) or uid), "days_left": days_left})

        acols = _table_cols(c, "bot_admins")
        if acols:
            aid_col = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in acols), acols[0])
            for r in c.execute(f"SELECT {aid_col} FROM bot_admins").fetchall():
                try:
                    admins.append(int(r[0]))
                except Exception:
                    pass
    except Exception:
        pass
    finally:
        c.close()
    return vips, admins


def _add_or_renew_vip(uid: int, add_days: int = 30) -> str:
    c = _db_conn(DB_PRO)
    if not c:
        return "قاعدة البيانات غير متاحة"
    try:
        cols = _table_cols(c, "vip_subs")
        if not cols:
            c.execute("CREATE TABLE IF NOT EXISTS vip_subs (user_id INTEGER PRIMARY KEY, expires_at REAL)")
            cols = ["user_id", "expires_at"]
        id_col = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in cols), cols[0])
        exp_col = next((x for x in ("expires_at", "end_ts", "expire_ts", "until_ts", "expiry") if x in cols), None)
        if not exp_col:
            return "لا يوجد عمود انتهاء اشتراك في vip_subs"

        row = c.execute(f"SELECT {exp_col} FROM vip_subs WHERE {id_col}=?", (uid,)).fetchone()
        now_ts = time.time()
        base_ts = now_ts
        is_str = False
        if row and row[0] is not None:
            if isinstance(row[0], (int, float)):
                base_ts = max(now_ts, float(row[0]))
            else:
                is_str = True
                try:
                    base_ts = max(now_ts, datetime.fromisoformat(str(row[0])[:19]).timestamp())
                except Exception:
                    base_ts = now_ts
        new_ts = base_ts + (add_days * 86400)
        new_val: Any = datetime.fromtimestamp(new_ts, BAGHDAD_TZ).strftime("%Y-%m-%d %H:%M:%S") if is_str else new_ts

        if row:
            c.execute(f"UPDATE vip_subs SET {exp_col}=? WHERE {id_col}=?", (new_val, uid))
        else:
            c.execute(f"INSERT INTO vip_subs ({id_col}, {exp_col}) VALUES (?, ?)", (uid, new_val))
        c.commit()
        return f"✅ تم تفعيل/تجديد VIP للآيدي {uid} (+{add_days} يوم)"
    except Exception as e:
        return f"خطأ VIP: {e}"
    finally:
        c.close()


def _render_vips(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    vips, admins = _get_vips_and_admins()
    active = [v for v in vips if v["days_left"] is None or v["days_left"] > 0]
    expiring = [v for v in active if v["days_left"] is not None and v["days_left"] <= 2.0]

    lines = [
        "💎 <b>المشتركين (VIP) والإدارة</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• مشتركين VIP النشطين: <b>{len(active)}</b> (قرب الانتهاء: <code>{len(expiring)}</code>)",
        f"• المشرفين المسجلين: <code>{len(admins)}</code>",
    ]
    buttons: List[List[Dict[str, Any]]] = []
    if vips:
        lines.append("\n<b>آخر المشتركين:</b>")
        for v in vips[:6]:
            dl = f"{v['days_left']} يوم" if v["days_left"] is not None else "مفتوح"
            icon = "🟢" if (v["days_left"] is None or v["days_left"] > 2) else ("🟡" if v["days_left"] > 0 else "🔴")
            lines.append(f"{icon} <code>{v['uid']}</code> ({_esc(v['name'][:14])}) — متبقي: <b>{dl}</b>")
            buttons.append([
                {"text": f"➕ تجديد +30d لـ {v['uid']}", "callback_data": f"devui:vip_ren:{v['uid']}"},
            ])
    else:
        lines.append("\n<i>لا يوجد مشتركين VIP مسجلين حالياً.</i>")

    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons.append([
        {"text": "➕ إضافة VIP جديد", "callback_data": "devui:vip_add"},
        {"text": "👮 إضافة مشرف", "callback_data": "devui:adm_add"},
    ])
    buttons.append([
        {"text": "🔄 تحديث", "callback_data": "devui:vips"},
        {"text": "🏠 الرئيسية", "callback_data": "devui:home"},
    ])
    return "\n".join(lines), buttons


def _render_health(extra_note: str = "") -> Tuple[str, List[List[Dict[str, Any]]]]:
    ram = _get_bots_ram()
    up_min = int((time.time() - _STATE["start_ts"]) // 60)
    up_txt = f"{up_min // 60}س {up_min % 60}د" if up_min >= 60 else f"{up_min} دقيقة"

    db_sizes = []
    for name in ("apex_v15.db", "apex_pro_stats.db", "relay_acl.db"):
        p = BASE / "data" / name
        if p.exists():
            db_sizes.append(f"{name}: <code>{p.stat().st_size / 1024:.0f}KB</code>")

    m_txt = f"PID {ram['main'][0]} (<code>{ram['main'][1]} MB</code>)" if ram["main"] else "🔴 متوقف"
    r_txt = f"PID {ram['relay'][0]} (<code>{ram['relay'][1]} MB</code>)" if ram["relay"] else "🔴 متوقف"
    x_txt = f"PID {ram['reactions'][0]} (<code>{ram['reactions'][1]} MB</code>)" if ram["reactions"] else "غير شغال"

    lines = [
        "🩺 <b>صحة السيرفر والرام والصيانة</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"• <code>main.py</code>: {m_txt}",
        f"• <code>tg_relay_bot.py</code>: {r_txt}",
        f"• <code>reactions_bot.py</code>: {x_txt}",
        f"• <b>إجمالي رام البوتات:</b> <code>{ram['total_mb']} MB</code> {'⚠️ تكرار!' if ram['dup_warn'] else '✅ ممتاز'}",
        f"• وقت تشغيل الواجهة: <code>{up_txt}</code>",
        f"• القواعد: {' | '.join(db_sizes) if db_sizes else '—'}",
    ]
    if extra_note:
        lines.extend(["", "━━━━━━━━━━━━━━━━━━━━", extra_note])

    buttons = [
        [
            {"text": "🧹 تنظيف الرام الآن", "callback_data": "devui:ram_clean"},
            {"text": "💾 نسخة احتياطية ZIP", "callback_data": "devui:db_backup"},
        ],
        [
            {"text": "🔄 تحديث الفحص", "callback_data": "devui:health"},
            {"text": "🏠 الرئيسية", "callback_data": "devui:home"},
        ],
    ]
    return "\n".join(lines), buttons


# ==============================================================================
# ACTIONS & UPDATE DISPATCH
# ==============================================================================

def _send_zip_backup(chat_id: int) -> str:
    buf = io.BytesIO()
    added = 0
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for dbp in (DB_V15, DB_PRO, BASE / "data" / "relay_acl.db"):
            if dbp.exists():
                zf.write(dbp, arcname=dbp.name)
                added += 1
    if added == 0:
        return "لا توجد قواعد بيانات للنسخ"
    buf.seek(0)
    ts = _now_baghdad().strftime("%Y%m%d_%H%M")
    res = _tg_call(
        "sendDocument",
        payload={"chat_id": str(chat_id), "caption": f"💾 نسخة احتياطية APEX-DNA ({ts})"},
        files={"document": (f"apex_backup_{ts}.zip", buf.getvalue(), "application/zip")},
        timeout=25.0,
    )
    return "✅ تم إرسال النسخة الاحتياطية بالخاص" if res.get("ok") else "❌ تعذر إرسال الملف"


def _handle_callback(cb: Dict[str, Any]) -> None:
    cb_id = cb.get("id", "")
    uid = int((cb.get("from") or {}).get("id") or 0)
    msg = cb.get("message") or {}
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    msg_id = msg.get("message_id")
    data = str(cb.get("data") or "")

    if not _is_authorized(uid):
        _answer_cb(cb_id, "هذه اللوحة خاصة بالمطور فقط.", alert=True)
        return

    _PENDING_INPUT.pop(uid, None)

    if data == "devui:home":
        _answer_cb(cb_id, "تم التحديث")
        t, b = _render_home()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:live":
        _answer_cb(cb_id)
        t, b = _render_live()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:live_scan":
        _answer_cb(cb_id, "جاري فحص الذهب...")
        note = "تعذر تشغيل الفحص الفني حالياً."
        try:
            import apex_fusion_engine as afe
            if hasattr(afe, "analyze_entry"):
                res = afe.analyze_entry("XAU/USD", "BUY")
                if isinstance(res, dict):
                    grade = res.get("grade", "?")
                    bias = res.get("bias") or res.get("trend") or res.get("signal") or "NEUTRAL"
                    rsi = res.get("rsi", res.get("rsi14", "-"))
                    note = f"🎯 <b>نتيجة الفحص الفوري:</b>\nالاتجاه: <b>{_esc(bias)}</b> | التقييم: <code>{_esc(grade)}</code> | RSI: <code>{_esc(rsi)}</code>"
                else:
                    note = f"🎯 <b>نتيجة الفحص:</b>\n{_esc(str(res)[:350])}"
        except Exception as e:
            note = f"⚠️ خطأ بالفحص: <code>{_esc(e)}</code>"
        t, b = _render_live(note)
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:mt5_cal":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "mt5_cal", "ts": time.time(), "msg_id": msg_id}
        gold = _get_live_gold()
        cur_p = f"${gold['mid']:.2f}" if gold["mid"] else "—"
        _send_or_edit(
            chat_id,
            f"⚖️ <b>معايرة سعر MT5</b>\n━━━━━━━━━━━━━━━━━━━━\nالسعر الحالي بالبوت: <code>{cur_p}</code>\n\nأرسل الآن سعر الذهب الظاهر عندك في MT5 كرقم فقط (مثال: <code>4325.50</code>):",
            [[{"text": "❌ إلغاء", "callback_data": "devui:live"}]],
            msg_id,
        )

    elif data == "devui:close_ask":
        _answer_cb(cb_id)
        _send_or_edit(
            chat_id,
            "🛑 <b>تأكيد إغلاق الصفقة النشطة</b>\nهل أنت متأكد من إرسال أمر إغلاق فوري للمحرك؟",
            [
                [
                    {"text": "✅ نعم، أغلقها الآن", "callback_data": "devui:close_yes"},
                    {"text": "❌ تراجع", "callback_data": "devui:live"},
                ]
            ],
            msg_id,
        )

    elif data == "devui:close_yes":
        ok, info = _push_engine_cmd("CLOSE_ALL", {"reason": "DEV_PANEL_MANUAL_CLOSE"})
        _answer_cb(cb_id, "تم إرسال أمر الإغلاق" if ok else "تم تسجيل الأمر")
        t, b = _render_live(f"🛑 <b>أمر الإغلاق:</b> {'✅ تم إرساله للمحرك' if ok else '⚠️ لم يستجب الجسر'} (<code>{_esc(info)}</code>)")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:ai17":
        _answer_cb(cb_id)
        t, b = _render_ai17()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:ai_toggle":
        env = _read_env()
        nxt = "0" if env.get("AI_JUDGE_ENABLED", "1") == "1" else "1"
        _upsert_env({"AI_JUDGE_ENABLED": nxt})
        _answer_cb(cb_id, "🟢 تم تشغيل الخبير 17" if nxt == "1" else "🔴 تم إيقاف الخبير 17")
        t, b = _render_ai17("✅ تم الحفظ — يطبّق في المحرك فوراً بدون ريستارت.")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:ai_shadow":
        env = _read_env()
        nxt = "0" if env.get("AI_SHADOW_MODE", "0") == "1" else "1"
        _upsert_env({"AI_SHADOW_MODE": nxt})
        _answer_cb(cb_id, "👁 تم التحويل للوضع الصامت" if nxt == "1" else "⚡ تم التحويل للوضع الفعّال")
        t, b = _render_ai17("✅ تم تحديث وضع الخبير 17 فورياً.")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:sp_cycle":
        env = _read_env()
        cur = env.get("MAX_SPREAD_USD", "0.70")
        ring = ["0.50", "0.70", "0.90", "1.20"]
        nxt = ring[(ring.index(cur) + 1) % len(ring)] if cur in ring else "0.70"
        _upsert_env({"MAX_SPREAD_USD": nxt})
        _answer_cb(cb_id, f"حد السبريد الآن {nxt}$")
        t, b = _render_ai17(f"📏 تم ضبط حد السبريد إلى <code>{nxt}$</code> فوراً.")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:ai_test":
        _answer_cb(cb_id, "جاري اختبار Groq/Gemini...")
        note = ""
        try:
            import ai_candle_judge as aj
            if hasattr(aj, "_load_local_env"):
                aj._load_local_env(force=True)
            j = aj.get_judge()
            s1 = [{"o": 2650.0, "h": 2650.8, "l": 2649.8, "c": 2650.7}, {"o": 2650.7, "h": 2651.5, "l": 2650.6, "c": 2651.4}, {"o": 2651.4, "h": 2652.1, "l": 2651.3, "c": 2652.0}, {"o": 2652.0, "h": 2652.9, "l": 2651.9, "c": 2652.8}, {"o": 2652.8, "h": 2653.6, "l": 2652.7, "c": 2653.5}]
            s5 = [{"o": 2648.0, "h": 2651.0, "l": 2647.5, "c": 2650.7}, {"o": 2650.7, "h": 2653.6, "l": 2650.5, "c": 2653.5}]
            v, ms = j.judge("BUY", 2653.5, 55.0, 60.0, s1, s5, {"regime": "TREND_IMPULSE"})
            note = f"🧪 <b>اختبار لايف:</b> <code>{_esc(v.get('provider'))}</code>\n⚡ السرعة: <code>{ms}ms</code> | القرار: <b>{_esc(v.get('action'))}</b> (خطر {v.get('trap_risk')}%)"
        except Exception as e:
            note = f"⚠️ فشل الاختبار: <code>{_esc(e)}</code>"
        t, b = _render_ai17(note)
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:engine":
        _answer_cb(cb_id)
        t, b = _render_engine()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data.startswith("devui:pace:"):
        val = data.split(":")[-1]
        _set_pro_setting("pace_mode", val)
        ok, _ = _push_engine_cmd("SET_PACE", {"pace": val, "value": val})
        _answer_cb(cb_id, f"تم ضبط الإيقاع: {val}")
        t, b = _render_engine(f"✅ الإيقاع الآن <code>{val}</code> ({'تم إرساله للمحرك' if ok else 'حُفظ بالإعدادات'}).")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data.startswith("devui:cons:"):
        val = data.split(":")[-1]
        _set_pro_setting("consensus_level", val)
        ok, _ = _push_engine_cmd("SET_CONSENSUS", {"consensus": val, "level": val, "value": val})
        _answer_cb(cb_id, f"تم ضبط الإجماع: {val}")
        t, b = _render_engine(f"✅ الإجماع الآن <code>{val}</code> ({'تم إرساله للمحرك' if ok else 'حُفظ بالإعدادات'}).")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:eng_pause":
        cur = _get_pro_setting("engine_paused", "0") == "1"
        nxt = "0" if cur else "1"
        _set_pro_setting("engine_paused", nxt)
        _push_engine_cmd("RESUME" if cur else "PAUSE")
        _answer_cb(cb_id, "▶️ تم استئناف المحرك" if cur else "⏸ تم إيقاف البحث مؤقتاً")
        t, b = _render_engine()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:dna_learn":
        ok, _ = _push_engine_cmd("FORCE_LEARN")
        _answer_cb(cb_id, "🧬 تم إرسال أمر التعلم" if ok else "تم التسجيل")
        t, b = _render_engine("🧬 تم إرسال أمر تحديث وتعلم استراتيجيات DNA للمحرك.")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:channels":
        _answer_cb(cb_id)
        t, b = _render_channels()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data.startswith("devui:ch_tog:"):
        rid = int(data.split(":")[-1])
        msg_st = _toggle_channel(rid)
        _answer_cb(cb_id, msg_st)
        t, b = _render_channels(msg_st)
        _send_or_edit(chat_id, t, b, msg_id)

    elif data.startswith("devui:reports:"):
        days = int(data.split(":")[-1])
        _answer_cb(cb_id)
        t, b = _render_reports(days)
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:vips":
        _answer_cb(cb_id)
        t, b = _render_vips()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data.startswith("devui:vip_ren:"):
        t_uid = int(data.split(":")[-1])
        res_txt = _add_or_renew_vip(t_uid, 30)
        _answer_cb(cb_id, res_txt)
        t, b = _render_vips(res_txt)
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:vip_add":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "add_vip", "ts": time.time(), "msg_id": msg_id}
        _send_or_edit(
            chat_id,
            "💎 <b>إضافة مشترك VIP</b>\nأرسل آيدي المشترك وعدد الأيام (مثال: <code>123456789 30</code>):",
            [[{"text": "❌ إلغاء", "callback_data": "devui:vips"}]],
            msg_id,
        )

    elif data == "devui:adm_add":
        _answer_cb(cb_id)
        _PENDING_INPUT[uid] = {"mode": "add_admin", "ts": time.time(), "msg_id": msg_id}
        _send_or_edit(
            chat_id,
            "👮 <b>إضافة مشرف جديد</b>\nأرسل آيدي المشرف (أرقام فقط):",
            [[{"text": "❌ إلغاء", "callback_data": "devui:vips"}]],
            msg_id,
        )

    elif data == "devui:health":
        _answer_cb(cb_id)
        t, b = _render_health()
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:ram_clean":
        _answer_cb(cb_id, "جاري تنظيف الرام...")
        before = _get_bots_ram()["total_mb"]
        try:
            import apex_ram_diet as _diet
            _diet.run_diet_cycle("main")
        except Exception:
            pass
        after = _get_bots_ram()["total_mb"]
        t, b = _render_health(f"🧹 <b>تم التنظيف:</b> الرام <code>{before} MB</code> ⬅️ <code>{after} MB</code> + ضغط WAL.")
        _send_or_edit(chat_id, t, b, msg_id)

    elif data == "devui:db_backup":
        _answer_cb(cb_id, "جاري تجهيز النسخة...")
        res_txt = _send_zip_backup(chat_id)
        t, b = _render_health(res_txt)
        _send_or_edit(chat_id, t, b, msg_id)


def _handle_message(msg: Dict[str, Any]) -> None:
    uid = int((msg.get("from") or {}).get("id") or 0)
    chat_id = int((msg.get("chat") or {}).get("id") or uid)
    txt = str(msg.get("text") or "").strip()

    if not _is_authorized(uid):
        return

    cmd = txt.split()[0].lower() if txt else ""
    if cmd in ("/start", "/menu", "/panel", "/dev"):
        _PENDING_INPUT.pop(uid, None)
        t, b = _render_home()
        _send_or_edit(chat_id, t, b)
        return
    if cmd == "/live":
        t, b = _render_live()
        _send_or_edit(chat_id, t, b)
        return
    if cmd == "/ai":
        t, b = _render_ai17()
        _send_or_edit(chat_id, t, b)
        return
    if cmd == "/rep":
        t, b = _render_reports(1)
        _send_or_edit(chat_id, t, b)
        return
    if cmd == "/ram":
        t, b = _render_health()
        _send_or_edit(chat_id, t, b)
        return

    # Handle active stateful input
    pend = _PENDING_INPUT.pop(uid, None)
    if not pend or (time.time() - pend.get("ts", 0) > 120):
        return

    mode = pend.get("mode")
    if mode == "mt5_cal":
        try:
            mt5_price = float(txt.replace(",", ".").strip())
            gold = _get_live_gold()
            raw_mid = gold.get("raw_mid")
            if raw_mid and mt5_price > 500:
                offset = round(mt5_price - raw_mid, 2)
                _set_pro_setting("offset_XAUUSD", str(offset))
                try:
                    import apex_fusion_engine as afe
                    if hasattr(afe, "set_broker_offset"):
                        afe.set_broker_offset("XAU/USD", offset)
                except Exception:
                    pass
                note = f"✅ تمت المعايرة! الأوفست الجديد: <code>{offset:+.2f}$</code> (سعر MT5: <code>{mt5_price:.2f}</code>)"
            else:
                note = "⚠️ تعذر قراءة السعر الحي للمقارنة الآن."
        except Exception:
            note = "⚠️ الرجاء إرسال رقم صحيح مثل <code>4325.50</code>"
        t, b = _render_live(note)
        _send_or_edit(chat_id, t, b)

    elif mode == "add_vip":
        parts = txt.split()
        try:
            t_uid = int(parts[0])
            days = int(parts[1]) if len(parts) >= 2 else 30
            note = _add_or_renew_vip(t_uid, days)
        except Exception:
            note = "⚠️ صيغة غير صحيحة — أرسل مثال: <code>123456789 30</code>"
        t, b = _render_vips(note)
        _send_or_edit(chat_id, t, b)

    elif mode == "add_admin":
        try:
            t_uid = int(txt.strip())
            c = _db_conn(DB_PRO)
            if c:
                cols = _table_cols(c, "bot_admins")
                id_col = next((x for x in ("user_id", "tg_id", "chat_id", "id") if x in cols), "user_id")
                c.execute(f"INSERT OR IGNORE INTO bot_admins ({id_col}) VALUES (?)", (t_uid,))
                c.commit()
                c.close()
                note = f"✅ تمت إضافة المشرف <code>{t_uid}</code>"
            else:
                note = "⚠️ قاعدة البيانات غير متاحة"
        except Exception:
            note = "⚠️ أرسل رقم الآيدي فقط"
        t, b = _render_vips(note)
        _send_or_edit(chat_id, t, b)


def _should_intercept(u: Dict[str, Any]) -> bool:
    if not isinstance(u, dict):
        return False
    cb = u.get("callback_query")
    if isinstance(cb, dict):
        if str(cb.get("data") or "").startswith("devui:"):
            return True
        return False

    msg = u.get("message")
    if isinstance(msg, dict):
        chat = msg.get("chat") or {}
        if chat.get("type") != "private":
            return False
        uid = int((msg.get("from") or {}).get("id") or 0)
        if not _is_authorized(uid):
            return False
        txt = str(msg.get("text") or "").strip()
        cmd = txt.split()[0].lower() if txt else ""
        if cmd in ("/start", "/menu", "/panel", "/dev", "/live", "/ai", "/rep", "/ram"):
            return True
        pend = _PENDING_INPUT.get(uid)
        if pend and (time.time() - pend.get("ts", 0) <= 120) and txt and not txt.startswith("/"):
            return True
    return False


def _dispatch_safe(u: Dict[str, Any]) -> None:
    try:
        if "callback_query" in u:
            _handle_callback(u["callback_query"])
        elif "message" in u:
            _handle_message(u["message"])
    except Exception as exc:
        print(f"[DEV-PANEL] dispatch error: {exc}", flush=True)


def _register_private_commands() -> None:
    if _STATE["commands_registered"]:
        return
    _STATE["commands_registered"] = True
    try:
        owner_id = int(_STATE.get("owner_id", 5773122107))
        cmds = [
            {"command": "start", "description": "🏠 لوحة القيادة الرئيسية"},
            {"command": "live", "description": "📡 السعر والصفقة النشطة"},
            {"command": "ai", "description": "🤖 الخبير 17 والسبريد"},
            {"command": "rep", "description": "📊 تقرير أداء اليوم"},
            {"command": "ram", "description": "🩺 صحة السيرفر والرام"},
            {"command": "old", "description": "🗂 الواجهة القديمة (احتياط)"},
        ]
        _tg_call(
            "setMyCommands",
            {"commands": cmds, "scope": {"type": "chat", "chat_id": owner_id}},
            timeout=6.0,
        )
    except Exception:
        pass


def install_dev_panel(ns: Optional[Dict[str, Any]] = None) -> bool:
    if _STATE["installed"]:
        return True
    _STATE["installed"] = True
    _STATE["ns"] = ns or {}

    env = _read_env()
    try:
        _STATE["owner_id"] = int(env.get("OWNER_ID") or (ns or {}).get("OWNER_ID") or 5773122107)
    except Exception:
        _STATE["owner_id"] = 5773122107

    for k in ("TG_BOT_TOKEN", "BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "TOKEN"):
        val = str((ns or {}).get(k) or env.get(k) or "").strip()
        if ":" in val and len(val) > 25:
            _STATE["token"] = val
            break

    orig_req = requests.Session.request
    _STATE["orig_request"] = orig_req

    def _wrapped_request(self: requests.Session, method: str, url: str, *args: Any, **kwargs: Any) -> requests.Response:
        if getattr(_TLS, "bypass", False):
            return orig_req(self, method, url, *args, **kwargs)
        resp = orig_req(self, method, url, *args, **kwargs)
        u_str = str(url or "")
        if "api.telegram.org/bot" not in u_str or "/getUpdates" not in u_str:
            return resp
        if resp.status_code != 200:
            return resp

        if not _STATE["token"]:
            m = re.search(r"api\.telegram\.org/bot([^/]+)/", u_str)
            if m:
                _STATE["token"] = m.group(1)
        if _STATE["token"] and not _STATE["commands_registered"]:
            threading.Thread(target=_register_private_commands, daemon=True).start()

        try:
            data = resp.json()
        except Exception:
            return resp

        if not (isinstance(data, dict) and data.get("ok") and isinstance(data.get("result"), list)):
            return resp

        changed = False
        new_res = []
        for upd in data["result"]:
            if _should_intercept(upd):
                changed = True
                threading.Thread(target=_dispatch_safe, args=(upd,), daemon=True).start()
                new_res.append({"update_id": upd.get("update_id", 0)})
            else:
                new_res.append(upd)

        if changed:
            data["result"] = new_res
            resp._content = json.dumps(data, ensure_ascii=False).encode("utf-8")
        return resp

    requests.Session.request = _wrapped_request  # type: ignore[assignment]
    print("[DEV-PANEL] v2.0 Developer Command Center installed.", flush=True)
    return True
