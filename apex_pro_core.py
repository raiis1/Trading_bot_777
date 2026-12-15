#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v28.0 OMNI-ROYAL EDITION
Complete Fusion: APEX-DNA v19 (Genetics, Self-Evolution, Force-Evolve, 16-Expert Council,
Training & Mock Signals, Live Trade Controls, Pace & Consensus) + Day-Trader Institutional Suite
+ Royal Admin (Lock, Force-Sub, Admins, VIP Signals, Broadcast, MT5 Calibration, DB Backup)
Developer & Technical Analyst: @QQCQQC | Official Channel: @I6IlIl
"""
import os
import re
import sys
import json
import time
import html
import socket
import inspect
import sqlite3
import pathlib
import datetime
import threading
import traceback
from collections import deque
import requests

HOME = pathlib.Path.home()
BOT_DIR = HOME / "Trading_bot_777"
if str(BOT_DIR) not in sys.path:
    sys.path.insert(0, str(BOT_DIR))

import apex_fusion_engine as FUSION

ENGINE_LOG = BOT_DIR / "logs" / "engine.log"
QUEUE_PATH = BOT_DIR / "data" / "signal_queue.jsonl"
DB_PATH = BOT_DIR / "data" / "apex_pro_stats.db"
DNA_DB_PATH = BOT_DIR / "data" / "apex_v15.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

BRAND_NAME = "نخبة الأسواق EX"
DEV_USERNAME = "QQCQQC"
DEV_HANDLE = "@QQCQQC"
DEFAULT_CHANNEL = "@I6IlIl"

BAGHDAD_TZ = datetime.timezone(datetime.timedelta(hours=3))
TOR_PROXIES = {
    "http": "socks5h://127.0.0.1:9050",
    "https": "socks5h://127.0.0.1:9050",
}

_ORIG_REQ = requests.Session.request
_TLS = threading.local()
_LOCK = threading.Lock()
_DEDUP_CACHE = {}
_PENDING_INPUT = {}
_MANUAL_DRAFTS = {}
_EXTRA_CMDS = []
_EXTRA_CMDS_LOCK = threading.Lock()

STATE = {
    "installed": False,
    "token": "",
    "channel_id": DEFAULT_CHANNEL,
    "bot_username": "",
    "owners": set(),
    "admins": set(),
    "acl": None,
    "ns": {},
    "cmd_mode": "unknown",
    "cmd_pusher": None,
    "cmd_list": None,
    "cmd_lock": None,
    "orig_broadcast": None,
    "start_ts": time.time(),
    "last_daily_date": "",
    "last_main_alert": 0.0,
}


# =====================================================================
# 1) SQLITE DATABASE + LIVE APEX-DNA ENGINE READER
# =====================================================================
def _db():
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            tuid TEXT PRIMARY KEY, ts TEXT, date_str TEXT, symbol TEXT,
            side TEXT, entry REAL, close_px REAL, pips REAL, r_mult REAL,
            status TEXT, reason TEXT
        )
    """)
    conn.execute("CREATE TABLE IF NOT EXISTS pro_settings (k TEXT PRIMARY KEY, v TEXT)")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bot_users (
            user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '', first_name TEXT DEFAULT '',
            joined_at TEXT NOT NULL, last_seen TEXT NOT NULL, is_banned INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bot_admins (
            user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '',
            added_by INTEGER DEFAULT 0, added_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS vip_subs (
            user_id INTEGER PRIMARY KEY, username TEXT DEFAULT '',
            expires_at TEXT DEFAULT '', added_by INTEGER DEFAULT 0,
            added_at TEXT NOT NULL, note TEXT DEFAULT ''
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sent_signal_msgs (
            tuid TEXT NOT NULL, chat_id TEXT NOT NULL, msg_id INTEGER NOT NULL,
            PRIMARY KEY (tuid, chat_id)
        )
    """)
    conn.commit()
    return conn


def now_baghdad() -> datetime.datetime:
    return datetime.datetime.now(BAGHDAD_TZ)


def now_str() -> str:
    return now_baghdad().strftime("%Y-%m-%d %H:%M:%S")


def get_setting(k: str, default: str = "") -> str:
    try:
        with _db() as c:
            row = c.execute("SELECT v FROM pro_settings WHERE k=?", (k,)).fetchone()
            return row[0] if row else default
    except Exception:
        return default


def set_setting(k: str, v: str):
    try:
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO pro_settings(k, v) VALUES(?, ?)", (k, str(v)))
            c.commit()
    except Exception:
        pass


def is_channel_enabled() -> bool:
    v = get_setting("channel_enabled", "")
    if v in ("0", "1"):
        return v == "1"
    acl = STATE.get("acl")
    if acl and hasattr(acl, "get_setting"):
        try:
            return str(acl.get_setting("channel_enabled", "1")) == "1"
        except Exception:
            pass
    return True


def set_channel_enabled(enabled: bool):
    val = "1" if enabled else "0"
    set_setting("channel_enabled", val)
    acl = STATE.get("acl")
    if acl and hasattr(acl, "set_setting"):
        try:
            acl.set_setting("channel_enabled", val)
        except Exception:
            pass


def _find_dna_db():
    if DNA_DB_PATH.exists():
        return DNA_DB_PATH
    for p in sorted((BOT_DIR / "data").glob("*.db")):
        if p.name != "apex_pro_stats.db":
            return p
    return None


def read_dna_snapshot() -> dict:
    """Reads live generation, genomes, council & engine switches directly from apex_v15.db."""
    snap = {
        "ok": False,
        "generation": 1,
        "invented": 0,
        "online_updates": 0,
        "forced_trains": 0,
        "vetoed": 0,
        "stealth_mode": False,
        "auto_bg_train": True,
        "quality_gate": True,
        "news_guard": True,
        "pace_key": "FAST",
        "cons_key": "AUTO",
        "genome_count": 0,
        "exp_count": 0,
        "top_genomes": [],
    }
    dbp = _find_dna_db()
    if not dbp or not dbp.exists():
        return snap
    try:
        with sqlite3.connect(str(dbp), timeout=5) as c:
            tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            meta_tbl = next((t for t in ("brain_meta", "meta", "apex_meta") if t in tbls), None)
            if meta_tbl:
                for k, v in c.execute(f"SELECT * FROM {meta_tbl}").fetchall():
                    try:
                        val = json.loads(v)
                    except Exception:
                        val = v
                    if k == "generation": snap["generation"] = int(val)
                    elif k == "invented_count": snap["invented"] = int(val)
                    elif k == "online_updates": snap["online_updates"] = int(val)
                    elif k == "forced_trains": snap["forced_trains"] = int(val)
                    elif k == "vetoed_count": snap["vetoed"] = int(val)
                    elif k in ("stealth_mode", "auto_bg_train", "quality_gate", "news_guard"):
                        snap[k] = bool(val)
                    elif k in ("pace_key", "cons_key"):
                        snap[k] = str(val)
            if "genomes" in tbls:
                grows = c.execute("SELECT payload FROM genomes").fetchall()
                snap["genome_count"] = len(grows)
                parsed = []
                for (pl,) in grows:
                    try:
                        d = json.loads(pl)
                        tr = int(d.get("trades", 0))
                        wn = int(d.get("wins", 0))
                        wr = (wn / tr * 100.0) if tr > 0 else 0.0
                        parsed.append({
                            "name": d.get("arabic_name") or d.get("genome_id", "جين"),
                            "regime": d.get("regime", ""),
                            "gen": int(d.get("generation", 1)),
                            "trades": tr,
                            "wr": wr,
                            "total_r": float(d.get("total_r", 0.0)),
                        })
                    except Exception:
                        pass
                parsed.sort(key=lambda x: (x["total_r"], x["wr"], x["trades"]), reverse=True)
                snap["top_genomes"] = parsed[:5]
            if "experience_memory" in tbls:
                snap["exp_count"] = c.execute("SELECT COUNT(*) FROM experience_memory").fetchone()[0]
        snap["ok"] = True
    except Exception:
        pass
    return snap


# --- Engine Command Bridge (tg_relay_bot.py <-> main.py /commands) ---
def _discover_cmd_bridge(ns: dict):
    # 1) Check direct functions in tg_relay_bot.py
    for fname in ("queue_engine_cmd", "push_command", "enqueue_command", "add_command", "queue_command",
                  "push_cmd", "enqueue_cmd", "add_cmd", "queue_cmd"):
        fn = ns.get(fname)
        if callable(fn):
            STATE["cmd_pusher"] = fn
            STATE["cmd_mode"] = f"fn:{fname}"
            return

    # 2) Check ACL methods
    acl = ns.get("ACL")
    if acl is not None:
        for mname in ("push_command", "enqueue_command", "add_command", "queue_command",
                      "push_cmd", "enqueue_cmd", "add_cmd", "queue_cmd"):
            fn = getattr(acl, mname, None)
            if callable(fn):
                STATE["cmd_pusher"] = fn
                STATE["cmd_mode"] = f"ACL.{mname}"
                return

    # 3) Check list/deque in tg_relay_bot.py globals
    for k, v in ns.items():
        ku = k.upper()
        if any(w in ku for w in ("CMD", "COMMAND")) and isinstance(v, (list, deque)):
            STATE["cmd_list"] = v
            STATE["cmd_mode"] = f"list:{k}"
            for lk, lv in ns.items():
                if "LOCK" in lk.upper() and ("CMD" in lk.upper() or "COMMAND" in lk.upper()):
                    STATE["cmd_lock"] = lv
            return

    # 4) Hook BaseHTTPRequestHandler subclass's /commands GET response as universal fallback
    for k, v in list(ns.items()):
        if isinstance(v, type) and hasattr(v, "do_GET") and hasattr(v, "wfile"):
            orig_get = v.do_GET
            def _wrapped_get(self, _orig=orig_get):
                if getattr(self, "path", "").startswith("/commands"):
                    orig_write = self.wfile.write
                    buf = bytearray()
                    def _cap(b):
                        buf.extend(b)
                        return len(b)
                    self.wfile.write = _cap
                    try:
                        _orig(self)
                    finally:
                        self.wfile.write = orig_write
                    with _EXTRA_CMDS_LOCK:
                        extra = list(_EXTRA_CMDS)
                        _EXTRA_CMDS.clear()
                    if extra:
                        try:
                            raw = bytes(buf)
                            if b"\r\n\r\n" in raw:
                                hdr, body = raw.split(b"\r\n\r\n", 1)
                                data = json.loads(body.decode("utf-8", "ignore"))
                                if isinstance(data, dict) and isinstance(data.get("commands"), list):
                                    data["commands"].extend(extra)
                                    nb = json.dumps(data, ensure_ascii=False).encode("utf-8")
                                    nh = re.sub(rb"Content-Length:\s*\d+", f"Content-Length: {len(nb)}".encode(), hdr, flags=re.I)
                                    orig_write(nh + b"\r\n\r\n" + nb)
                                    return
                            else:
                                data = json.loads(raw.decode("utf-8", "ignore"))
                                if isinstance(data, dict) and isinstance(data.get("commands"), list):
                                    data["commands"].extend(extra)
                                    orig_write(json.dumps(data, ensure_ascii=False).encode("utf-8"))
                                    return
                        except Exception:
                            pass
                    orig_write(bytes(buf))
                    return
                return _orig(self)
            v.do_GET = _wrapped_get
            STATE["cmd_mode"] = f"http_hook:{k}"
            return


def push_engine_cmd(action: str, chat_id: int) -> bool:
    act = str(action).upper().strip()
    cid = int(chat_id)
    payload = {"action": act, "chat_id": cid, "ts": time.time()}
    fn = STATE.get("cmd_pusher")
    if callable(fn):
        try:
            sig = inspect.signature(fn)
            params = [p for p in sig.parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
            if len(params) >= 2:
                fn(act, cid)
            elif len(params) == 1:
                fn(payload if "dict" in str(params[0].annotation).lower() or "cmd" in params[0].name.lower() else act)
            else:
                fn()
            return True
        except Exception:
            try:
                fn(act, cid)
                return True
            except Exception:
                try:
                    fn(payload)
                    return True
                except Exception:
                    pass
    lst = STATE.get("cmd_list")
    if lst is not None:
        try:
            lk = STATE.get("cmd_lock")
            if lk:
                with lk:
                    lst.append(payload)
            else:
                lst.append(payload)
            return True
        except Exception:
            pass
    with _EXTRA_CMDS_LOCK:
        _EXTRA_CMDS.append(payload)
    return True


# --- Role & Membership Helpers ---
def get_owner_ids() -> set:
    ids = set(STATE["owners"])
    saved = get_setting("owner_id", "")
    if saved.isdigit():
        ids.add(int(saved))
    return ids


def is_owner(uid: int, username: str = "") -> bool:
    if (username or "").lstrip("@").lower() == DEV_USERNAME.lower():
        if uid and str(uid) != get_setting("owner_id", ""):
            set_setting("owner_id", str(uid))
            STATE["owners"].add(int(uid))
        return True
    return int(uid) in get_owner_ids()


def is_admin(uid: int, username: str = "") -> bool:
    if is_owner(uid, username) or int(uid) in STATE["admins"]:
        return True
    try:
        with _db() as c:
            return bool(c.execute("SELECT 1 FROM bot_admins WHERE user_id=?", (int(uid),)).fetchone())
    except Exception:
        return False


def get_vip_info(uid: int):
    try:
        with _db() as c:
            row = c.execute("SELECT expires_at, note FROM vip_subs WHERE user_id=?", (int(uid),)).fetchone()
        if not row:
            return {"active": False, "expires_at": "", "days_left": 0}
        exp = (row[0] or "").strip()
        if not exp or exp.upper() == "LIFETIME":
            return {"active": True, "expires_at": "LIFETIME", "days_left": None}
        exp_dt = datetime.datetime.strptime(exp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BAGHDAD_TZ)
        rem = (exp_dt - now_baghdad()).total_seconds()
        if rem <= 0:
            return {"active": False, "expires_at": exp, "days_left": 0}
        return {"active": True, "expires_at": exp, "days_left": max(1, int(rem // 86400) + 1)}
    except Exception:
        return {"active": False, "expires_at": "", "days_left": 0}


def is_vip(uid: int, username: str = "") -> bool:
    return is_admin(uid, username) or get_vip_info(uid)["active"]


def is_banned(uid: int, username: str = "") -> bool:
    if is_owner(uid, username):
        return False
    try:
        with _db() as c:
            r = c.execute("SELECT is_banned FROM bot_users WHERE user_id=?", (int(uid),)).fetchone()
            return bool(r and r[0])
    except Exception:
        return False


def upsert_user(uid: int, username: str = "", first_name: str = "") -> bool:
    if not uid:
        return False
    uname = (username or "").lstrip("@")
    fname = (first_name or "")[:64]
    ts = now_str()
    try:
        with _db() as c:
            ex = c.execute("SELECT 1 FROM bot_users WHERE user_id=?", (int(uid),)).fetchone()
            if ex:
                c.execute("UPDATE bot_users SET username=?, first_name=?, last_seen=? WHERE user_id=?", (uname, fname, ts, int(uid)))
                c.commit()
                return False
            c.execute("INSERT INTO bot_users(user_id, username, first_name, joined_at, last_seen, is_banned) VALUES(?,?,?,?,?,0)",
                      (int(uid), uname, fname, ts, ts))
            c.commit()
            return True
    except Exception:
        return False


def add_vip_user(uid: int, days: int = 30, added_by: int = 0, username: str = "", note: str = "") -> str:
    exp = "LIFETIME" if days <= 0 else (now_baghdad() + datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    uname = (username or "").lstrip("@")
    if not uname:
        try:
            with _db() as c:
                r = c.execute("SELECT username FROM bot_users WHERE user_id=?", (int(uid),)).fetchone()
                if r and r[0]:
                    uname = r[0]
        except Exception:
            pass
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO vip_subs(user_id, username, expires_at, added_by, added_at, note) VALUES(?,?,?,?,?,?)",
                  (int(uid), uname, exp, int(added_by), now_str(), note[:60]))
        c.commit()
    return exp


def remove_vip_user(uid: int) -> bool:
    with _db() as c:
        cur = c.execute("DELETE FROM vip_subs WHERE user_id=?", (int(uid),))
        c.commit()
        return cur.rowcount > 0


def list_active_vip_ids() -> list:
    out = []
    now_dt = now_baghdad()
    try:
        with _db() as c:
            rows = c.execute("SELECT user_id, expires_at FROM vip_subs").fetchall()
        for uid, exp in rows:
            if not exp or exp.upper() == "LIFETIME":
                out.append(int(uid))
            else:
                try:
                    dt = datetime.datetime.strptime(exp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BAGHDAD_TZ)
                    if dt > now_dt:
                        out.append(int(uid))
                except Exception:
                    out.append(int(uid))
    except Exception:
        pass
    return out


def promote_admin(uid: int, added_by: int = 0, username: str = ""):
    uname = (username or "").lstrip("@")
    if not uname:
        try:
            with _db() as c:
                r = c.execute("SELECT username FROM bot_users WHERE user_id=?", (int(uid),)).fetchone()
                if r and r[0]:
                    uname = r[0]
        except Exception:
            pass
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO bot_admins(user_id, username, added_by, added_at) VALUES(?,?,?,?)",
                  (int(uid), uname, int(added_by), now_str()))
        c.commit()


def demote_admin(uid: int) -> bool:
    with _db() as c:
        cur = c.execute("DELETE FROM bot_admins WHERE user_id=?", (int(uid),))
        c.commit()
        return cur.rowcount > 0


def set_ban_user(uid: int, banned: bool):
    with _db() as c:
        ex = c.execute("SELECT 1 FROM bot_users WHERE user_id=?", (int(uid),)).fetchone()
        if ex:
            c.execute("UPDATE bot_users SET is_banned=? WHERE user_id=?", (1 if banned else 0, int(uid)))
        else:
            c.execute("INSERT INTO bot_users(user_id, username, first_name, joined_at, last_seen, is_banned) VALUES(?,?,?,?,?,?)",
                      (int(uid), "", "", now_str(), now_str(), 1 if banned else 0))
        c.commit()


def resolve_target_user(msg: dict):
    fwd = msg.get("forward_from")
    if isinstance(fwd, dict) and fwd.get("id"):
        return int(fwd["id"]), (fwd.get("username") or "")
    forig = msg.get("forward_origin")
    if isinstance(forig, dict):
        su = forig.get("sender_user")
        if isinstance(su, dict) and su.get("id"):
            return int(su["id"]), (su.get("username") or "")
    txt = (msg.get("text") or msg.get("caption") or "").strip()
    m_id = re.search(r"\b(\d{5,15})\b", txt)
    if m_id:
        uid = int(m_id.group(1))
        uname = ""
        try:
            with _db() as c:
                r = c.execute("SELECT username FROM bot_users WHERE user_id=?", (uid,)).fetchone()
                if r and r[0]:
                    uname = r[0]
        except Exception:
            pass
        return uid, uname
    m_un = re.search(r"@([A-Za-z0-9_]{3,32})", txt)
    if m_un:
        u_q = m_un.group(1).lower()
        try:
            with _db() as c:
                r = c.execute("SELECT user_id, username FROM bot_users WHERE LOWER(username)=?", (u_q,)).fetchone()
                if r:
                    return int(r[0]), (r[1] or u_q)
        except Exception:
            pass
    return None, ""


def save_signal_msg(tuid: str, chat_id, msg_id: int):
    if not tuid or not msg_id:
        return
    try:
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO sent_signal_msgs(tuid, chat_id, msg_id) VALUES(?,?,?)",
                      (str(tuid), str(chat_id), int(msg_id)))
            c.commit()
    except Exception:
        pass


def get_signal_msg(tuid: str, chat_id):
    if not tuid:
        return None
    try:
        with _db() as c:
            r = c.execute("SELECT msg_id FROM sent_signal_msgs WHERE tuid=? AND chat_id=?",
                          (str(tuid), str(chat_id))).fetchone()
            return int(r[0]) if r else None
    except Exception:
        return None


def sync_engine_log():
    if not ENGINE_LOG.exists():
        return
    try:
        import hashlib as _hl
        sz = ENGINE_LOG.stat().st_size
        with open(ENGINE_LOG, "rb") as f:
            if sz > 131072:
                f.seek(sz - 131072)
            raw = f.read().decode("utf-8", "ignore")
        lines = raw.splitlines()[-300:]
    except Exception:
        return
    pat = re.compile(
        r"\[CLOSE\]\s+([A-Z0-9_]+)\s+(BUY|SELL)\s+@\s*([0-9.]+)\s*\(([+-]?[0-9.]+)\s*pips\s*\|\s*([+-]?[0-9.]+)R\)(?:\s*\|\s*(.*))?",
        re.I,
    )
    today = now_baghdad().strftime("%Y-%m-%d")
    ts_now = now_str()
    try:
        with _db() as c:
            existing_sigs = {
                (r[0], round(float(r[1] or 0.0), 2), round(float(r[2] or 0.0), 1), r[3])
                for r in c.execute("SELECT side, close_px, pips, status FROM trades WHERE date_str=?", (today,)).fetchall()
            }
            rows = []
            for line in lines:
                m = pat.search(line)
                if not m:
                    continue
                status, side, px, pips, r_mult, reason = m.groups()
                fp = _hl.sha1(line.strip().encode("utf-8", "ignore")).hexdigest()[:14]
                tuid = f"eng_{fp}"
                if c.execute("SELECT 1 FROM trades WHERE tuid=?", (tuid,)).fetchone():
                    continue
                sig = (side.upper(), round(float(px), 2), round(float(pips), 1), status.upper())
                if sig in existing_sigs:
                    continue
                existing_sigs.add(sig)
                rows.append((tuid, ts_now, today, "XAUUSD", side.upper(), 0.0,
                             float(px), float(pips), float(r_mult), status.upper(), (reason or "").strip()))
            if rows:
                c.executemany("INSERT OR IGNORE INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
                c.commit()
    except Exception:
        pass


def record_trade_event(ev: dict):
    try:
        if ev.get("is_training") or ev.get("is_test"):
            return
        pips = ev.get("pips") if ev.get("pips") is not None else ev.get("pnl_pips")
        r_mult = ev.get("r") if ev.get("r") is not None else (ev.get("r_mult") if ev.get("r_mult") is not None else ev.get("pnl_r"))
        etype = str(ev.get("type") or ev.get("event_type") or ev.get("event") or "").upper()
        status = str(ev.get("status") or ev.get("close_reason") or ev.get("reason") or etype).upper()
        if pips is None and r_mult is None:
            return
        if "OPEN" in etype and pips is None:
            return
        now_dt = now_baghdad()
        tuid = str(ev.get("trade_uid") or ev.get("tuid") or ev.get("trade_id") or ev.get("id") or f"live_{int(time.time())}")
        side = str(ev.get("side") or ev.get("direction") or ev.get("action") or "XAU").upper()
        sym = str(ev.get("symbol") or ev.get("pair") or "XAUUSD").upper()
        entry = float(ev.get("entry") or ev.get("entry_price") or 0.0)
        close_px = float(ev.get("close_price") or ev.get("price") or 0.0)
        with _db() as c:
            c.execute("INSERT OR REPLACE INTO trades VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (tuid, now_dt.strftime("%Y-%m-%d %H:%M:%S"), now_dt.strftime("%Y-%m-%d"),
                       sym, side, entry, close_px, float(pips or 0.0), float(r_mult or 0.0),
                       status, str(ev.get("note") or ev.get("reason") or "")))
            c.commit()
    except Exception:
        pass


def fetch_stats(today_only: bool = False) -> dict:
    sync_engine_log()
    today = now_baghdad().strftime("%Y-%m-%d")
    try:
        with _db() as c:
            rows = c.execute(
                "SELECT pips, r_mult, status FROM trades WHERE date_str=?" if today_only else "SELECT pips, r_mult, status FROM trades",
                (today,) if today_only else (),
            ).fetchall()
    except Exception:
        rows = []
    total = len(rows)
    wins = sum(1 for p, r, _ in rows if p > 2 or r > 0.05)
    losses = sum(1 for p, r, _ in rows if p < -2 or r < -0.05)
    be = max(0, total - wins - losses)
    net_pips = sum(p for p, _, _ in rows)
    net_r = sum(r for _, r, _ in rows)
    best_pips = max((p for p, _, _ in rows), default=0.0)
    decided = wins + losses
    win_rate = (wins / decided * 100.0) if decided > 0 else (100.0 if wins > 0 else 0.0)
    return {"total": total, "wins": wins, "be": be, "losses": losses,
            "win_rate": win_rate, "net_pips": net_pips, "net_r": net_r, "best_pips": best_pips}


# =====================================================================
# 2) RESILIENT TOR TELEGRAM API LAYER
# =====================================================================
_TG_POOL = None
_TG_POOL_LOCK = threading.Lock()


def _get_tg_sess():
    global _TG_POOL
    if _TG_POOL is None:
        with _TG_POOL_LOCK:
            if _TG_POOL is None:
                from requests.adapters import HTTPAdapter
                s = requests.Session()
                ad = HTTPAdapter(pool_connections=6, pool_maxsize=12)
                s.mount("https://", ad)
                _TG_POOL = s
    return _TG_POOL


def pro_tg_api(method: str, payload: dict = None, timeout: int = 22, retries: int = 3) -> dict:
    tok = STATE["token"]
    if not tok:
        return {"ok": False, "error": "NO_TOKEN"}
    url = f"https://api.telegram.org/bot{tok}/{method}"
    payload = dict(payload or {})
    sess = _get_tg_sess()
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            resp = _ORIG_REQ(sess, "POST", url, json=payload, proxies=TOR_PROXIES, timeout=timeout)
            data = resp.json()
            if data.get("ok"):
                return data
            code = data.get("error_code", 0)
            desc = str(data.get("description", ""))
            if code == 400 and "message is not modified" in desc.lower():
                return {"ok": True, "unchanged": True}
            if code == 429:
                wait = int((data.get("parameters") or {}).get("retry_after", 3))
                time.sleep(min(wait + 1, 15))
                continue
            if code == 400 and "parse entities" in desc.lower() and payload.get("parse_mode"):
                payload.pop("parse_mode", None)
                if "text" in payload:
                    payload["text"] = re.sub(r"<[^>]+>", "", str(payload["text"]))
                continue
            return data
        except Exception as ex:
            last_err = str(ex)
            time.sleep(min(2 * attempt, 6))
    return {"ok": False, "error": last_err}


def pro_tg_send_file(chat_id, file_path: pathlib.Path, caption: str = "") -> dict:
    tok = STATE["token"]
    if not tok or not file_path.exists():
        return {"ok": False, "error": "NO_FILE"}
    url = f"https://api.telegram.org/bot{tok}/sendDocument"
    sess = _get_tg_sess()
    try:
        with open(file_path, "rb") as f:
            resp = _ORIG_REQ(
                sess, "POST", url,
                data={"chat_id": str(chat_id), "caption": caption, "parse_mode": "HTML"},
                files={"document": (file_path.name, f)},
                proxies=TOR_PROXIES, timeout=35,
            )
            return resp.json()
    except Exception as ex:
        return {"ok": False, "error": str(ex)}


def ensure_bot_identity():
    if STATE["bot_username"]:
        return STATE["bot_username"]
    r = pro_tg_api("getMe", timeout=15, retries=2)
    if r.get("ok"):
        STATE["bot_username"] = (r.get("result") or {}).get("username", "")
    return STATE["bot_username"]


def register_start_only_menu():
    cmds = [{"command": "start", "description": f"🏛️ فتح لوحة {BRAND_NAME} الشاملة"}]
    pro_tg_api("setMyCommands", {"commands": cmds}, timeout=15, retries=2)


def check_channel_member(uid: int) -> bool:
    r = pro_tg_api("getChatMember", {"chat_id": STATE["channel_id"], "user_id": int(uid)}, timeout=10, retries=1)
    if not r.get("ok"):
        return True
    return (r.get("result") or {}).get("status", "") in ("creator", "administrator", "member", "restricted")


def _send_html(chat_id, text, reply_markup=None, reply_to=None):
    p = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        p["reply_markup"] = reply_markup
    if reply_to:
        p["reply_to_message_id"] = int(reply_to)
    return pro_tg_api("sendMessage", p)


def _edit_or_send(chat_id, msg_id, text, reply_markup=None):
    if msg_id:
        p = {"chat_id": chat_id, "message_id": msg_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if reply_markup:
            p["reply_markup"] = reply_markup
        r = pro_tg_api("editMessageText", p, retries=2)
        if r.get("ok"):
            return r
    return _send_html(chat_id, text, reply_markup=reply_markup)


def _clear_legacy_keyboard(chat_id):
    try:
        r = pro_tg_api("sendMessage", {"chat_id": chat_id, "text": "🏛️", "reply_markup": {"remove_keyboard": True}}, timeout=8, retries=1)
        mid = (r.get("result") or {}).get("message_id") if r.get("ok") else None
        if mid:
            pro_tg_api("deleteMessage", {"chat_id": chat_id, "message_id": mid}, timeout=6, retries=1)
    except Exception:
        pass


# =====================================================================
# 3) CLASSIC BILINGUAL BLOCKQUOTE SIGNAL CARDS + COPYRIGHT (@QQCQQC / @I6IlIl)
# =====================================================================
def _session_bilingual():
    code, _ = FUSION.current_session_info()
    ar_map = {"ASIA": "الجلسة الآسيوية 🌏", "LONDON": "جلسة لندن 🇬🇧", "OVERLAP": "تداخل لندن–نيويورك 🔥", "NY": "جلسة نيويورك 🇺🇸", "LATE_NY": "إغلاق نيويورك 🌙"}
    en_map = {"ASIA": "Asian Session 🌏", "LONDON": "London Session 🇬🇧", "OVERLAP": "London–NY Overlap 🔥", "NY": "New York Session 🇺🇸", "LATE_NY": "Late NY Session 🌙"}
    return ar_map.get(code, "تداول مباشر"), en_map.get(code, "Live Session")


def signal_inline_keyboard():
    uname = ensure_bot_identity()
    ch_clean = STATE["channel_id"].lstrip("@")
    rows = []
    if uname:
        rows.append([
            {"text": "🧮 حاسبة اللوت", "url": f"https://t.me/{uname}?start=calc"},
            {"text": "📊 الإحصائيات", "url": f"https://t.me/{uname}?start=stats"},
        ])
    rows.append([
        {"text": f"👨‍💻 المحلل {DEV_HANDLE}", "url": f"https://t.me/{DEV_USERNAME}"},
        {"text": f"📢 القناة {STATE['channel_id']}", "url": f"https://t.me/{ch_clean}"},
    ])
    return {"inline_keyboard": rows}


def _fnum(v):
    try:
        return None if (v is None or v == "") else float(v)
    except Exception:
        return None


def _tuid_of(ev: dict) -> str:
    return str(ev.get("trade_uid") or ev.get("tuid") or ev.get("trade_id") or ev.get("id") or ev.get("trade_num") or "")


def build_pro_signal_card(ev: dict):
    if not isinstance(ev, dict):
        return None, False
    etype = str(ev.get("type") or ev.get("event_type") or ev.get("event") or "").upper()
    if etype in ("LAB_REPORT", "DAILY_REPORT", "HEARTBEAT", "STATUS"):
        return None, False

    side = str(ev.get("side") or ev.get("direction") or ev.get("action") or "").upper()
    sym = FUSION.norm_symbol(str(ev.get("symbol") or ev.get("pair") or ev.get("asset") or "XAUUSD"))
    _, (_, ar_sym, pip_mult, _) = FUSION.sym_info(sym)
    tuid = _tuid_of(ev)
    entry = _fnum(ev.get("entry") or ev.get("entry_price") or ev.get("price"))
    sl = _fnum(ev.get("sl") or ev.get("stop_loss"))
    tp1 = _fnum(ev.get("tp1") or ev.get("tp") or ev.get("take_profit"))
    tp2 = _fnum(ev.get("tp2"))
    tp3 = _fnum(ev.get("tp3"))
    cons = _fnum(ev.get("council_agree_pct") or ev.get("consensus") or ev.get("cons") or ev.get("confidence") or ev.get("score"))
    pips = _fnum(ev.get("pips") if ev.get("pips") is not None else ev.get("pnl_pips"))
    r_mult = _fnum(ev.get("r") if ev.get("r") is not None else (ev.get("r_mult") if ev.get("r_mult") is not None else ev.get("pnl_r")))
    status = str(ev.get("status") or ev.get("close_reason") or ev.get("reason") or "").strip()
    note = str(ev.get("note") or ev.get("comment") or "").strip()
    gen = ev.get("generation")
    strat_name = str(ev.get("strategy_name") or ev.get("arabic_name") or "").strip()
    t_str = now_baghdad().strftime("%H:%M UTC+3")
    id_badge = f"  <code>#{html.escape(tuid)}</code>" if tuid and len(tuid) <= 14 else ""

    footer = (
        f"👨‍💻 <b>المبرمج والمحلل الفني:</b> {DEV_HANDLE}\n"
        f"📢 <b>القناة الرسمية:</b> {STATE['channel_id']}  •  🕒 <code>{t_str}</code>"
    )

    # A) TRADE UPDATE / CLOSE CARD
    is_update = ("UPDATE" in etype or "CLOSE" in etype or "EXIT" in etype or "HIT" in etype or (pips is not None and sl is None))
    if is_update and (pips is not None or r_mult is not None or status):
        p_val, r_val = pips or 0.0, r_mult or 0.0
        st_up = status.upper()
        if "BE" in st_up or "SECURE" in st_up or "تأمين" in status:
            hdr_ar, hdr_en, ic = "تأمين الدخول", "BREAKEVEN SECURED", "🛡️"
        elif p_val > 0 or r_val > 0 or "TP" in st_up:
            hdr_ar, hdr_en, ic = "تحديث ربح", "PROFIT UPDATE", "✅"
        elif p_val < 0 or r_val < 0 or "SL" in st_up or "LOSS" in st_up:
            hdr_ar, hdr_en, ic = "إغلاق حماية", "RISK EXIT", "🔒"
        else:
            hdr_ar, hdr_en, ic = "تحديث صفقة", "TRADE UPDATE", "📌"

        side_ar = "شراء (BUY) 🟢" if side == "BUY" else ("بيع (SELL) 🔴" if side == "SELL" else side or sym)
        side_en = "BUY 🟢" if side == "BUY" else ("SELL 🔴" if side == "SELL" else side or sym)
        ar_lines = ["<b>📋 تحديث الصفقة (عربي):</b>", f"• الاتجاه: <b>{side_ar}</b>"]
        en_lines = ["<b>📋 Trade Update (EN):</b>", f"• Action: <b>{side_en}</b>"]
        if entry:
            px_s = FUSION.fmt_px(entry, sym)
            ar_lines.append(f"• السعر: <code>{px_s}</code>")
            en_lines.append(f"• Price: <code>{px_s}</code>")
        if pips is not None or r_mult is not None:
            ar_lines.append(f"• النتيجة: <code>{p_val:+.1f} pips</code>  |  <code>{r_val:+.2f}R</code>")
            en_lines.append(f"• Result: <code>{p_val:+.1f} pips</code>  |  <code>{r_val:+.2f}R</code>")
        if status:
            ar_lines.append(f"• الحالة: {html.escape(status)}")
            en_lines.append(f"• Status: {html.escape(status)}")
        if note and note != status:
            ar_lines.append(f"• ملاحظة: {html.escape(note)}")
            en_lines.append(f"• Note: {html.escape(note)}")

        st_today = fetch_stats(today_only=True)
        if st_today["total"] > 0:
            ar_lines.append(f"• حصيلة اليوم: <code>{st_today['net_pips']:+.0f} pips</code> (دقة <code>{st_today['win_rate']:.0f}%</code>)")
            en_lines.append(f"• Today Net: <code>{st_today['net_pips']:+.0f} pips</code> (Win <code>{st_today['win_rate']:.0f}%</code>)")

        text = (
            f"{ic} <b>{hdr_en} | {sym} — {hdr_ar}</b>{id_badge}\n"
            f"🏛️ <b>{BRAND_NAME}  •  APEX-DNA</b>\n\n"
            f"<blockquote>" + "\n".join(ar_lines) + "</blockquote>\n\n"
            f"<blockquote>" + "\n".join(en_lines) + "</blockquote>\n\n"
            f"{footer}"
        )
        return text, False

    # B) NEW SIGNAL CARD (Classic BUY/SELL Top + AR Blockquote + EN Blockquote + Copyright)
    if side in ("BUY", "SELL") and entry and sl:
        sl_pips = abs(entry - sl) * pip_mult
        is_buy = side == "BUY"
        top_title = (
            f"🟢 <b>BUY  |  {sym}  —  شراء {html.escape(ar_sym.split()[0])}</b>{id_badge}"
            if is_buy else
            f"🔴 <b>SELL  |  {sym}  —  بيع {html.escape(ar_sym.split()[0])}</b>{id_badge}"
        )
        tag = ""
        if ev.get("is_test"):
            tag = "🧪 <i>[صفقة وهمية للتأكد / MOCK TEST SIGNAL]</i>\n"
        elif ev.get("is_training"):
            tag = "🧬 <i>[صفقة تدريبية للمختبر / LAB TRAINING SIGNAL]</i>\n"
        sess_ar, sess_en = _session_bilingual()

        ex = FUSION.build_exit_plan(side, entry, sl, sym)
        tp1_u = tp1 or (ex["tp1"] if ex.get("ok") else None)
        tp2_u = tp2 or (ex["tp2"] if ex.get("ok") else None)
        tp3_u = tp3 or (ex["tp3"] if ex.get("ok") else None)

        grade_s = ""
        try:
            ea = FUSION.analyze_entry(sym, intended_side=side)
            if ea.get("ok"):
                grade_s = f"Grade {ea['grade']} ({ea['quality']}%)"
        except Exception:
            pass

        e_s, sl_s = FUSION.fmt_px(entry, sym), FUSION.fmt_px(sl, sym)
        ar_lines = [
            "<b>📋 تفاصيل الصفقة (عربي):</b>",
            f"• الاتجاه: <b>{'شراء (BUY) 🟢' if is_buy else 'بيع (SELL) 🔴'}</b>",
            f"• نقطة الدخول: <code>{e_s}</code>",
            f"• وقف الخسارة (SL): <code>{sl_s}</code> <i>({sl_pips:.0f} pips)</i>",
        ]
        en_lines = [
            "<b>📋 Signal Details (EN):</b>",
            f"• Action: <b>{'BUY 🟢' if is_buy else 'SELL 🔴'}</b>",
            f"• Entry Price: <code>{e_s}</code>",
            f"• Stop Loss (SL): <code>{sl_s}</code> <i>({sl_pips:.0f} pips)</i>",
        ]
        for tpv, ar_l, en_l in (
            (tp1_u, "الهدف الأول (TP1)", "Take Profit 1 (TP1)"),
            (tp2_u, "الهدف الثاني (TP2)", "Take Profit 2 (TP2)"),
            (tp3_u, "الهدف الثالث (TP3)", "Take Profit 3 (TP3)"),
        ):
            if tpv:
                pp = abs(tpv - entry) * pip_mult
                rr = (pp / sl_pips) if sl_pips > 0 else 0.0
                ts = FUSION.fmt_px(tpv, sym)
                ar_lines.append(f"• {ar_l}: <code>{ts}</code> <i>(+{pp:.0f}p | 1:{rr:.1f})</i>")
                en_lines.append(f"• {en_l}: <code>{ts}</code> <i>(+{pp:.0f}p | 1:{rr:.1f})</i>")

        if cons is not None:
            c_pct = cons * 100.0 if cons <= 1.0 else cons
            ar_lines.append(f"• إجماع الخبراء الـ16: <code>{c_pct:.1f}%</code>" + (f" | <code>{grade_s}</code>" if grade_s else ""))
            en_lines.append(f"• 16-Expert Consensus: <code>{c_pct:.1f}%</code>" + (f" | <code>{grade_s}</code>" if grade_s else ""))
        elif grade_s:
            ar_lines.append(f"• جودة التوقيت: <code>{grade_s}</code>")
            en_lines.append(f"• Entry Quality: <code>{grade_s}</code>")

        if gen or strat_name:
            g_ar = f"{html.escape(strat_name)} " if strat_name else ""
            g_num = f"(جيل {gen})" if gen else ""
            ar_lines.append(f"• الجين المختار: <code>{g_ar}{g_num}</code>".strip())
            en_lines.append(f"• APEX-DNA Genome: <code>Gen {gen or '-'}</code>")

        ar_lines.append(f"• الجلسة: {sess_ar}")
        en_lines.append(f"• Session: {sess_en}")
        if note:
            ar_lines.append(f"• ملاحظة: {html.escape(note)}")
            en_lines.append(f"• Note: {html.escape(note)}")
        ar_lines.append("• الإدارة: مخاطرة 0.5%–1% وتأمين الدخول عند TP1")
        en_lines.append("• Risk: 0.5%–1% &amp; move SL to BE at TP1")

        text = (
            f"{tag}{top_title}\n"
            f"🏛️ <b>{BRAND_NAME}  •  APEX-DNA</b>\n\n"
            f"<blockquote>" + "\n".join(ar_lines) + "</blockquote>\n\n"
            f"<blockquote>" + "\n".join(en_lines) + "</blockquote>\n\n"
            f"{footer}"
        )
        return text, True

    return None, False


def dispatch_signal_card(ev: dict, to_channel: bool = True, to_vips: bool = True, already_sent: set = None) -> dict:
    already_sent = already_sent or set()
    card_html, is_open = build_pro_signal_card(ev)
    if not card_html:
        return {"ok": False, "ch_ok": False, "vip_sent": 0}
    tuid = _tuid_of(ev)
    kb = signal_inline_keyboard() if is_open else None
    ch_ok = False
    vip_sent = 0

    if to_channel and is_channel_enabled():
        ch_key = STATE["channel_id"].lower()
        if ch_key not in already_sent:
            rep = get_signal_msg(tuid, STATE["channel_id"]) if not is_open else None
            r = _send_html(STATE["channel_id"], card_html, reply_markup=kb, reply_to=rep)
            if r.get("ok"):
                ch_ok = True
                already_sent.add(ch_key)
                mid = (r.get("result") or {}).get("message_id")
                if is_open and mid:
                    save_signal_msg(tuid, STATE["channel_id"], mid)

    if to_vips:
        recipients = list(dict.fromkeys(list_active_vip_ids() + list(get_owner_ids())))
        for uid in recipients:
            uk = str(uid)
            if uk in already_sent or is_banned(uid):
                continue
            rep = get_signal_msg(tuid, uk) if not is_open else None
            r = _send_html(uid, card_html, reply_markup=kb, reply_to=rep)
            if r.get("ok"):
                vip_sent += 1
                already_sent.add(uk)
                mid = (r.get("result") or {}).get("message_id")
                if is_open and mid:
                    save_signal_msg(tuid, uk, mid)
            time.sleep(0.05)

    return {"ok": True, "ch_ok": ch_ok, "vip_sent": vip_sent}


# =====================================================================
# 4) OMNI-ROYAL INLINE VIEWS (BIG, ORGANIZED, COMPLETE MENU)
# =====================================================================
def _find_pid(substr: str):
    for e in os.listdir("/proc"):
        if not e.isdigit():
            continue
        try:
            cmd = pathlib.Path(f"/proc/{e}/cmdline").read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
            if substr in cmd and "python" in cmd and "/bin/bash" not in cmd:
                return int(e)
        except Exception:
            pass
    return None


def _tor_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 9050), 2):
            return True
    except Exception:
        return False


def _ch_url() -> str:
    return f"https://t.me/{STATE['channel_id'].lstrip('@')}"


def _user_rank_badge(uid: int, username: str = "") -> str:
    if is_owner(uid, username):
        return "👑 المالك الأساسي"
    if is_admin(uid, username):
        return "👮 مشرف (أدمن)"
    vi = get_vip_info(uid)
    if vi["active"]:
        rem = "دائم ♾️" if vi["days_left"] is None else f"متبقي {vi['days_left']} يوم"
        return f"💎 مشترك VIP ({rem})"
    return "👤 عضو"


def view_locked(uid: int, first_name: str = ""):
    text = (
        f"🔒 <b>البوت مغلق حالياً — {BRAND_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"أهلاً <b>{html.escape(first_name or 'بك')}</b>، الوصول للبوت والتوصيات الخاصة مخصص حالياً لمشتركي VIP فقط.\n\n"
        f"🆔 <b>معرّفك (اضغط للنسخ وأرسله للتفعيل):</b>\n<code>{uid}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👨‍💻 <b>المبرمج والمحلل الفني:</b> {DEV_HANDLE}\n"
        f"📢 <b>القناة الرسمية:</b> {STATE['channel_id']}"
    )
    kb = {"inline_keyboard": [
        [{"text": f"👨‍💻 تواصل للتفعيل ({DEV_HANDLE})", "url": f"https://t.me/{DEV_USERNAME}"}],
        [{"text": f"📢 القناة الرسمية ({STATE['channel_id']})", "url": _ch_url()}],
        [{"text": "🔄 تحققت من التفعيل — دخول", "callback_data": "apexui:home"}],
    ]}
    return text, kb


def view_force_sub(first_name: str = ""):
    text = (
        f"📢 <b>اشتراك إجباري — {BRAND_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"أهلاً <b>{html.escape(first_name or 'بك')}</b> ✨\n"
        f"اشترك أولاً في القناة الرسمية {STATE['channel_id']} ثم اضغط على زر التحقق بالأسفل."
    )
    kb = {"inline_keyboard": [
        [{"text": f"📢 اشترك في {STATE['channel_id']}", "url": _ch_url()}],
        [{"text": "✅ تحققت من الاشتراك", "callback_data": "apexui:home"}],
    ]}
    return text, kb


def view_home(uid: int, username: str = "", first_name: str = ""):
    px = FUSION.fetch_last_price("XAUUSD")
    px_str = f"<code>{px:.2f}</code>" if px else "<code>جارٍ التحديث...</code>"
    _, sess_lbl = FUSION.current_session_info()
    day_s = fetch_stats(today_only=True)
    rg = FUSION.evaluate_risk_gate()
    dna = read_dna_snapshot()
    eng_up = bool(_find_pid("Trading_bot_777/main.py"))
    ch_on = is_channel_enabled()
    rank = _user_rank_badge(uid, username)
    greet = f"👤 <b>{html.escape(first_name)}</b> • {rank}\n" if first_name else f"الرتبة: {rank}\n"

    pace_ar = {"FAST": "⚡ سريع", "BALANCED": "⚖️ متوازن", "SNIPER": "🎯 قناص"}.get(dna["pace_key"], dna["pace_key"])
    cons_ar = {"AUTO": "🤖 تلقائي", "FLEX": "62%", "STRONG": "70%", "STRICT": "78%"}.get(dna["cons_key"], dna["cons_key"])

    text = (
        f"🏛️ <b>{BRAND_NAME}  |  APEX-DNA v28 OMNI-ROYAL</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{greet}"
        f"🥇 <b>الذهب الحي (XAUUSD):</b> {px_str}  •  {sess_lbl}\n"
        f"🧬 <b>المختبر الجيني:</b> جيل <code>#{dna['generation']}</code> | ابتكارات <code>{dna['invented']}</code> | جينات <code>{dna['genome_count']}</code>\n"
        f"⚙️ <b>المحرك:</b> {'🟢 نشط' if eng_up else '🔴 متوقف'} ({pace_ar} • إجماع {cons_ar}) | 📢 <b>البث:</b> {'🟢' if ch_on else '⏸️'}\n"
        f"🛡️ <b>درع المخاطر:</b> {rg['badge']}\n"
        f"📈 <b>حصيلة اليوم:</b> <code>{day_s['net_pips']:+.0f} pips</code> | <b>دقة:</b> <code>{day_s['win_rate']:.0f}%</code> ({day_s['total']} صفقات)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👇 <i>كل أدوات التداول والجينات والتحكم في متناول يدك:</i>\n"
        f"👨‍💻 {DEV_HANDLE}  •  📢 {STATE['channel_id']}  •  🕒 <code>{now_baghdad().strftime('%H:%M UTC+3')}</code>"
    )

    adm = is_admin(uid, username)
    rows = []
    if adm:
        rows.extend([
            [
                {"text": "🧬 المختبر الجيني والتطوير", "callback_data": "apexui:dna"},
                {"text": "🏛️ مجلس الخبراء الـ 16", "callback_data": "apexui:council"},
            ],
            [
                {"text": "🧪 صفقة وهمية وتدريبية", "callback_data": "apexui:sim_menu"},
                {"text": "⚡ التحكم بالصفقة الحية", "callback_data": "apexui:live_ctl"},
            ],
            [
                {"text": "⚙️ الوتيرة والإجماع", "callback_data": "apexui:pace_menu"},
                {"text": "✍️ نشر صفقة يدوية", "callback_data": "apexui:ask:manual_sig"},
            ],
        ])
    rows.extend([
        [
            {"text": "📡 الماسح الذكي (8 أسواق)", "callback_data": "apexui:scan"},
            {"text": "🎯 تحليل دخول الذهب", "callback_data": "apexui:entry:XAUUSD"},
        ],
        [
            {"text": "📰 رادار الأخبار والسيولة", "callback_data": "apexui:news"},
            {"text": "🛡️ درع المخاطر", "callback_data": "apexui:risk"},
        ],
        [
            {"text": "🧮 حاسبة اللوت", "callback_data": "apexui:calc"},
            {"text": "🧭 مهندس الخروج", "callback_data": "apexui:exit"},
        ],
        [
            {"text": "🔔 التنبيهات السعرية", "callback_data": "apexui:alerts"},
            {"text": "⏳ آلة الزمن (باكتيست)", "callback_data": "apexui:bt_menu"},
        ],
        [
            {"text": "📊 إحصائيات الأداء", "callback_data": "apexui:stats"},
            {"text": "📋 التقرير اليومي", "callback_data": "apexui:daily"},
        ],
    ])
    if adm:
        rows.append([
            {"text": "💎 إدارة VIP", "callback_data": "apexui:vips"},
            {"text": "👑 الإدارة والقفل والأدمن", "callback_data": "apexui:admin"},
        ])
    rows.append([
        {"text": "🔄 تحديث اللوحة", "callback_data": "apexui:home"},
        {"text": f"👨‍💻 {DEV_HANDLE}", "url": f"https://t.me/{DEV_USERNAME}"},
        {"text": f"📢 {STATE['channel_id']}", "url": _ch_url()},
    ])
    return text, {"inline_keyboard": rows}


# --- 1) DNA & SELF-EVOLUTION LAB VIEW ---
def view_dna_lab(notice: str = ""):
    d = read_dna_snapshot()
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    top_lines = []
    for i, g in enumerate(d["top_genomes"][:4], 1):
        top_lines.append(f"  {i}. <b>{html.escape(g['name'])}</b> (جيل {g['gen']}) | دقة <code>{g['wr']:.0f}%</code> | <code>{g['total_r']:+.2f}R</code>")
    top_blk = "\n".join(top_lines) if top_lines else "  <i>جارٍ تجميع بيانات الجينات...</i>"

    txt = (
        "🧬 <b>المختبر الجيني والتطوير الذاتي — APEX-DNA Lab</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"🌱 <b>الجيل الحالي:</b> <code>#{d['generation']}</code>  •  🧪 <b>الابتكارات:</b> <code>{d['invented']}</code>\n"
        f"🧬 <b>عدد الجينات النشطة:</b> <code>{d['genome_count']}</code>  •  🧠 <b>ذاكرة التجارب:</b> <code>{d['exp_count']}</code>\n"
        f"🔄 <b>تحديثات حية:</b> <code>{d['online_updates']}</code>  •  🛡️ <b>فيتو الخسائر:</b> <code>{d['vetoed']}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🧬 <b>التدريب الخلفي التلقائي:</b> {'🟢 مفعّل' if d['auto_bg_train'] else '⏸️ متوقف'}  •  "
        f"🕵️ <b>التعليم السري:</b> {'🟢 مفعّل' if d['stealth_mode'] else '⏸️ متوقف'}\n"
        f"🛡️ <b>فلتر النضج:</b> {'🟢 مفعّل' if d['quality_gate'] else '⏸️ متوقف'}  •  "
        f"📰 <b>حارس الأخبار:</b> {'🟢 مفعّل' if d['news_guard'] else '🔓 متوقف'}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🏆 <b>أقوى الجينات حالياً:</b>\n<blockquote>{top_blk}</blockquote>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "⚡ تطوير وتعلّم إجباري الآن", "callback_data": "apexui:eng:FORCE_EVOLVE"},
            {"text": "🧠 تدريب عميق من الذاكرة", "callback_data": "apexui:eng:DEEP_REPLAY"},
        ],
        [
            {"text": f"🧬 تدريب ذاتي خلفي: {'🟢' if d['auto_bg_train'] else '⏸️'}", "callback_data": "apexui:eng:TOGGLE_BG_TRAIN"},
            {"text": f"🕵️ تعليم سري: {'🟢' if d['stealth_mode'] else '⏸️'}", "callback_data": "apexui:eng:TOGGLE_STEALTH"},
        ],
        [
            {"text": f"🛡️ فلتر النضج: {'🟢' if d['quality_gate'] else '⏸️'}", "callback_data": "apexui:eng:TOGGLE_QUALITY_GATE"},
            {"text": f"📰 حارس أخبار المحرك: {'🟢' if d['news_guard'] else '🔓'}", "callback_data": "apexui:eng:TOGGLE_NEWS_GUARD"},
        ],
        [
            {"text": "🏆 تقرير أقوى الجينات", "callback_data": "apexui:eng:REQUEST_STRATEGIES"},
            {"text": "🧹 تنظيف ذاكرة الخسائر", "callback_data": "apexui:eng:RESET_LOSS_MEMORY"},
        ],
        [
            {"text": "🔄 تحديث المختبر", "callback_data": "apexui:dna"},
            {"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"},
        ],
    ]}
    return txt, kb


# --- 2) 16-EXPERT SUPREME COUNCIL VIEW ---
def view_council(notice: str = ""):
    d = read_dna_snapshot()
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    txt = (
        "🏛️ <b>المجلس الأعلى للخبراء الـ 16 — Supreme Council</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        "يضم المحرك 11 خبيراً اتجاهياً (الشموع، السيولة، البنية، الزخم، DXY، الدعوم والمقاومات، الدايفرجنس، التقلب، مصائد السيولة، الأخبار، الساعة الذهبية) + 5 خبراء إدارة مخاطر وخروج وتأمين.\n\n"
        f"🧬 <b>الجيل الحالي:</b> <code>#{d['generation']}</code> | 🗳️ <b>الإجماع:</b> <code>{d['cons_key']}</code>\n"
        "👇 <i>اطلب التقارير الحية مباشرة من المحرك:</i>"
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🏛️ لوحة وأوزان الخبراء الـ 16", "callback_data": "apexui:eng:REQUEST_COUNCIL"},
            {"text": "⏰ ساعة الأخبار والسيولة", "callback_data": "apexui:eng:REQUEST_NEWS_CLOCK"},
        ],
        [
            {"text": "🏆 أقوى استراتيجيات المختبر", "callback_data": "apexui:eng:REQUEST_STRATEGIES"},
            {"text": "📑 التقرير الشامل للمحرك", "callback_data": "apexui:eng:REQUEST_REPORT"},
        ],
        [
            {"text": "🧬 المختبر الجيني", "callback_data": "apexui:dna"},
            {"text": "⚙️ الوتيرة والإجماع", "callback_data": "apexui:pace_menu"},
        ],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


# --- 3) MOCK, TEST & TRAINING SIGNALS VIEW ---
def view_sim_menu(notice: str = ""):
    px = FUSION.fetch_last_price("XAUUSD")
    px_s = f"<code>{px:.2f}</code>" if px else "<code>السعر الحي</code>"
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    txt = (
        "🧪 <b>مركز الصفقات الوهمية والتدريبية واليدوية</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"🥇 <b>سعر الذهب الحي الآن:</b> {px_s}\n\n"
        "• <b>الصفقات الوهمية:</b> للتأكد الفوري من التنسيق والبث بالخاص أو بالقناة <code>@I6IlIl</code>.\n"
        "• <b>الصفقات التدريبية (محرك):</b> تجبر <code>main.py</code> على فتح صفقة تدريبية فورية لتعليم الجينات والخبراء الـ 16.\n"
        "• <b>النشر اليدوي:</b> تكتب دخولك وستوبك وينشرها البوت بالاقتباسين وبحقوقك."
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🧪 صفقة وهمية BUY (خاص)", "callback_data": "apexui:mock:BUY:priv"},
            {"text": "🧪 صفقة وهمية SELL (خاص)", "callback_data": "apexui:mock:SELL:priv"},
        ],
        [
            {"text": "🚀 صفقة وهمية BUY (بوت + قناة)", "callback_data": "apexui:mock:BUY:dual"},
            {"text": "🚀 صفقة وهمية SELL (بوت + قناة)", "callback_data": "apexui:mock:SELL:dual"},
        ],
        [
            {"text": "🤖 صفقة تدريبية ذكية (مجلس)", "callback_data": "apexui:eng:FORCE_TRAIN_AUTO"},
        ],
        [
            {"text": "🟢 تدريبية شراء (محرك)", "callback_data": "apexui:eng:FORCE_TRAIN_BUY"},
            {"text": "🔴 تدريبية بيع (محرك)", "callback_data": "apexui:eng:FORCE_TRAIN_SELL"},
        ],
        [
            {"text": "✍️ نشر صفقة يدوية منسّقة", "callback_data": "apexui:ask:manual_sig"},
        ],
        [
            {"text": "⚡ التحكم بالصفقة الحية", "callback_data": "apexui:live_ctl"},
            {"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"},
        ],
    ]}
    return txt, kb


# --- 4) LIVE TRADE CONTROL VIEW ---
def view_live_ctl(notice: str = ""):
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    last_eng = ""
    if ENGINE_LOG.exists():
        ls = ENGINE_LOG.read_text("utf-8", "ignore").splitlines()[-4:]
        if ls:
            last_eng = "\n".join(f"• <code>{html.escape(x[:88])}</code>" for x in ls)
    txt = (
        "⚡ <b>التحكم المباشر بالصفقة الحية المفتوحة</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        "أرسل أوامر فورية لمحرك التداول <code>main.py</code> لإدارة الصفقة المفتوحة حالياً:\n\n"
        + (f"📜 <b>آخر حركة في المحرك:</b>\n<blockquote>{last_eng}</blockquote>" if last_eng else "")
    )
    kb = {"inline_keyboard": [
        [
            {"text": "🛡️ تأمين الصفقة (BE)", "callback_data": "apexui:eng:FORCE_SECURE_LIVE"},
            {"text": "💰 حجز ربح جزئي", "callback_data": "apexui:eng:FORCE_BOOK_LIVE"},
        ],
        [
            {"text": "🛑 إغلاق إجباري للصفقة الحية", "callback_data": "apexui:eng:FORCE_CLOSE_LIVE"},
        ],
        [
            {"text": "📑 تقرير المحرك الآن", "callback_data": "apexui:eng:REQUEST_REPORT"},
            {"text": "🔄 تحديث", "callback_data": "apexui:live_ctl"},
        ],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


# --- 5) PACE & 16-EXPERT CONSENSUS VIEW ---
def view_pace_menu(notice: str = ""):
    d = read_dna_snapshot()
    pk, ck = d["pace_key"], d["cons_key"]
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    txt = (
        "⚙️ <b>ضبط وتيرة الصفقات وإجماع الخبراء الـ 16</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"🚀 <b>الوتيرة الحالية:</b> <code>{pk}</code>\n"
        f"🗳️ <b>مستوى الإجماع الحالي:</b> <code>{ck}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "اختر الوتيرة ومستوى الإجماع المناسبين لحالة السوق الآن:"
    )
    kb = {"inline_keyboard": [
        [
            {"text": ("✅ " if pk == "FAST" else "⚡ ") + "سريع (45-55)", "callback_data": "apexui:eng:SET_PACE_FAST"},
            {"text": ("✅ " if pk == "BALANCED" else "⚖️ ") + "متوازن (30-45)", "callback_data": "apexui:eng:SET_PACE_BALANCED"},
            {"text": ("✅ " if pk == "SNIPER" else "🎯 ") + "قناص (18-28)", "callback_data": "apexui:eng:SET_PACE_SNIPER"},
        ],
        [
            {"text": ("✅ " if ck == "AUTO" else "🤖 ") + "تلقائي ذكي", "callback_data": "apexui:eng:SET_CONS_AUTO"},
            {"text": ("✅ " if ck == "FLEX" else "🗳️ ") + "مرن 62%", "callback_data": "apexui:eng:SET_CONS_FLEX"},
        ],
        [
            {"text": ("✅ " if ck == "STRONG" else "🗳️ ") + "قوي 70%", "callback_data": "apexui:eng:SET_CONS_STRONG"},
            {"text": ("✅ " if ck == "STRICT" else "🏛️ ") + "صارم 78%", "callback_data": "apexui:eng:SET_CONS_STRICT"},
        ],
        [
            {"text": "🔄 تحديث", "callback_data": "apexui:pace_menu"},
            {"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"},
        ],
    ]}
    return txt, kb


# --- 6) ROYAL ADMIN, VIP, ADMINS, USERS ---
def view_admin(uid: int, username: str = "", notice: str = ""):
    ch_on = is_channel_enabled()
    locked = get_setting("bot_locked", "0") == "1"
    fsub = get_setting("force_sub", "0") == "1"
    dl_on = get_setting("daily_auto", "1") == "1"
    nj_on = get_setting("notify_joins", "1") == "1"
    eng_pid = _find_pid("Trading_bot_777/main.py")
    off = FUSION.get_broker_offset("XAUUSD") if hasattr(FUSION, "get_broker_offset") else 0.0
    with _db() as c:
        u_cnt = c.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]
        a_cnt = c.execute("SELECT COUNT(*) FROM bot_admins").fetchone()[0]
    v_cnt = len(list_active_vip_ids())

    note_blk = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    txt = (
        f"👑 <b>مركز الإدارة والقفل والتحكم الكامل — {BRAND_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_blk}\n"
        f"🔒 <b>حالة البوت:</b> {'🔴 مقفول (VIP فقط)' if locked else '🟢 مفتوح للجميع'}\n"
        f"📢 <b>بث القناة ({STATE['channel_id']}):</b> {'🟢 مفعّل' if ch_on else '🔴 متوقف'}\n"
        f"📌 <b>الاشتراك الإجباري:</b> {'🟢 مفعّل' if fsub else '⏸️ متوقف'}  •  📋 <b>التقرير التلقائي:</b> {'🟢' if dl_on else '⏸️'}\n"
        f"⚙️ <b>المحرك:</b> {'🟢 PID=' + str(eng_pid) if eng_pid else '🔴 متوقف'}  •  ⚖️ <b>معايرة MT5:</b> <code>{off:+.2f}</code>\n"
        f"🔗 <b>جسر الأوامر:</b> <code>{STATE['cmd_mode']}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 <b>الأعضاء:</b> <code>{u_cnt}</code>  •  💎 <b>VIP:</b> <code>{v_cnt}</code>  •  👮 <b>الأدمن:</b> <code>{a_cnt}</code>"
    )
    rows = [
        [
            {"text": f"🔒 قفل البوت: {'🔴 مقفول' if locked else '🟢 مفتوح'}", "callback_data": "apexui:tog_lock"},
            {"text": f"📢 بث القناة: {'🟢' if ch_on else '🔴'}", "callback_data": "apexui:tog_ch"},
        ],
        [
            {"text": f"📌 اشتراك إجباري: {'🟢' if fsub else '⏸️'}", "callback_data": "apexui:tog_fsub"},
            {"text": f"📩 صفقات بالخاص: {'🟢' if get_setting('private_signals','0')=='1' else '🔕'}", "callback_data": "apexui:tog_priv_sig"},
        ],
        [
            {"text": "💎 إدارة VIP التوصيات", "callback_data": "apexui:vips"},
            {"text": "👮 إدارة الأدمن", "callback_data": "apexui:admins"} if is_owner(uid, username) else {"text": "👥 الأعضاء والحظر", "callback_data": "apexui:users"},
        ],
        [
            {"text": "👥 الأعضاء والحظر", "callback_data": "apexui:users"},
            {"text": "📣 إذاعة للجميع", "callback_data": "apexui:ask:bc_all"},
        ],
        [
            {"text": "⚖️ معايرة سعر الذهب MT5", "callback_data": "apexui:ask:cal_mt5"},
            {"text": f"🔔 إشعار دخول: {'🟢' if nj_on else '⏸️'}", "callback_data": "apexui:tog_nj"},
        ],
        [
            {"text": "🩺 صحة السيرفر", "callback_data": "apexui:health"},
            {"text": "💾 نسخة احتياطية DB", "callback_data": "apexui:backup"},
        ],
        [
            {"text": "📢 نشر التقرير اليومي الآن", "callback_data": "apexui:post_daily"},
            {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
        ],
    ]
    return txt, {"inline_keyboard": rows}


def view_vips(notice: str = ""):
    now_dt = now_baghdad()
    with _db() as c:
        rows = c.execute("SELECT user_id, username, expires_at FROM vip_subs ORDER BY added_at DESC LIMIT 18").fetchall()
    lines = ["💎 <b>إدارة مشتركي التوصيات الخاصة (VIP)</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if notice:
        lines.append(f"✨ <i>{html.escape(notice)}</i>\n")
    kb_rows = []
    active_cnt = 0
    if rows:
        del_row = []
        for uid, uname, exp in rows:
            if not exp or exp.upper() == "LIFETIME":
                rem_s = "دائم ♾️"; active_cnt += 1
            else:
                try:
                    dt = datetime.datetime.strptime(exp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BAGHDAD_TZ)
                    dleft = int((dt - now_dt).total_seconds() // 86400) + 1
                    rem_s = f"{dleft} يوم" if dleft > 0 else "منتهي ❌"
                    if dleft > 0: active_cnt += 1
                except Exception:
                    rem_s = exp[:10]
            u_lbl = f"@{uname}" if uname else f"<code>{uid}</code>"
            lines.append(f"• {u_lbl} (<code>{uid}</code>) — <b>{rem_s}</b>")
            kb_rows.append([
                {"text": f"➕30د ({uid})", "callback_data": f"apexui:setvip:{uid}:30"},
                {"text": f"🗑️ حذف ({uid})", "callback_data": f"apexui:delvip:{uid}"},
            ])
        lines.append(f"\n📊 <b>النشطون:</b> <code>{active_cnt}</code>")
    else:
        lines.append("<i>لا يوجد مشتركون VIP حالياً — أضف مشتركاً لتصله التوصيات بالخاص تلقائياً.</i>")
    kb_rows.append([
        {"text": "➕ تفعيل VIP لشخص", "callback_data": "apexui:ask:add_vip"},
        {"text": "📣 إذاعة للـ VIP فقط", "callback_data": "apexui:ask:bc_vip"},
    ])
    kb_rows.append([
        {"text": "👑 الإدارة", "callback_data": "apexui:admin"},
        {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
    ])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


def view_admins(notice: str = ""):
    with _db() as c:
        rows = c.execute("SELECT user_id, username, added_at FROM bot_admins ORDER BY added_at DESC").fetchall()
    lines = ["👮 <b>إدارة الأدمن والمشرفين (حصري للمالك)</b>", "━━━━━━━━━━━━━━━━━━━━", f"👑 <b>المالك الأساسي:</b> {DEV_HANDLE}"]
    if notice:
        lines.append(f"\n✨ <i>{html.escape(notice)}</i>")
    kb_rows = []
    if rows:
        lines.append("\n📋 <b>الأدمن المرفوعون:</b>")
        r_btns = []
        for uid, uname, _ in rows:
            u_lbl = f"@{uname}" if uname else f"<code>{uid}</code>"
            lines.append(f"• {u_lbl} (<code>{uid}</code>)")
            r_btns.append({"text": f"⬇️ تنزيل {uid}", "callback_data": f"apexui:deladm:{uid}"})
            if len(r_btns) == 2:
                kb_rows.append(r_btns); r_btns = []
        if r_btns:
            kb_rows.append(r_btns)
    else:
        lines.append("\n<i>لا يوجد مشرفون مضافون بعد.</i>")
    kb_rows.append([{"text": "⬆️ ترقية أدمن جديد", "callback_data": "apexui:ask:add_adm"}])
    kb_rows.append([{"text": "👑 الإدارة", "callback_data": "apexui:admin"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


def view_users(notice: str = ""):
    with _db() as c:
        tot = c.execute("SELECT COUNT(*) FROM bot_users").fetchone()[0]
        banned = c.execute("SELECT COUNT(*) FROM bot_users WHERE is_banned=1").fetchone()[0]
        recent = c.execute("SELECT user_id, username, first_name, is_banned FROM bot_users ORDER BY last_seen DESC LIMIT 12").fetchall()
    lines = ["👥 <b>دليل الأعضاء والحظر</b>", "━━━━━━━━━━━━━━━━━━━━", f"📊 <b>الإجمالي:</b> <code>{tot}</code>  •  🚫 <b>المحظورون:</b> <code>{banned}</code>"]
    if notice:
        lines.append(f"✨ <i>{html.escape(notice)}</i>")
    if recent:
        lines.append("\n🕒 <b>آخر الأعضاء:</b>")
        for uid, uname, fname, isb in recent:
            st = "🚫" if isb else ("💎" if is_vip(uid, uname) else "👤")
            lines.append(f"{st} {('@'+uname) if uname else html.escape(fname or 'User')} — <code>{uid}</code>")
    kb = {"inline_keyboard": [
        [{"text": "🚫 حظر عضو", "callback_data": "apexui:ask:ban"}, {"text": "✅ فك حظر", "callback_data": "apexui:ask:unban"}],
        [{"text": "👑 الإدارة", "callback_data": "apexui:admin"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return "\n".join(lines), kb


# --- 7) INSTITUTIONAL TOOLS VIEWS ---
def view_entry(sym: str = "XAUUSD"):
    k = FUSION.norm_symbol(sym)
    txt = FUSION.format_entry_report(k)
    kb = {"inline_keyboard": [
        [{"text": ("✅ " if k == s else "") + s, "callback_data": f"apexui:entry:{s}"} for s in ("XAUUSD", "XAGUSD", "DXY")],
        [{"text": ("✅ " if k == s else "") + s, "callback_data": f"apexui:entry:{s}"} for s in ("EURUSD", "BTCUSD", "NAS100")],
        [{"text": "🔄 تحديث", "callback_data": f"apexui:entry:{k}"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_scan():
    txt = FUSION.format_scanner_report()
    kb = {"inline_keyboard": [
        [{"text": "🎯 الذهب", "callback_data": "apexui:entry:XAUUSD"}, {"text": "💵 الدولار", "callback_data": "apexui:entry:DXY"}, {"text": "₿ بيتكوين", "callback_data": "apexui:entry:BTCUSD"}],
        [{"text": "🔄 إعادة المسح", "callback_data": "apexui:scan"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_news(uid: int, uname: str = ""):
    txt = FUSION.format_news_report()
    rows = [[{"text": "🛡️ درع المخاطر", "callback_data": "apexui:risk"}, {"text": "🎯 تحليل الذهب", "callback_data": "apexui:entry:XAUUSD"}]]
    if is_admin(uid, uname):
        rows.append([{"text": "⏰ ساعة الأخبار والسيولة (مجلس الـ 16)", "callback_data": "apexui:eng:REQUEST_NEWS_CLOCK"}])
    rows.append([{"text": "🔄 تحديث", "callback_data": "apexui:news"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return txt, {"inline_keyboard": rows}


def view_risk(uid: int, username: str = ""):
    txt = FUSION.format_risk_report().replace(
        "💡 لتعديل حد الخسارة اليومي أرسل: <code>/risk set 3.0</code>",
        "⚙️ <i>اضبط سقف الخسارة اليومي مباشرة من الأزرار:</i>",
    )
    rows = []
    if is_admin(uid, username):
        cur = FUSION.get_risk_rules().get("max_daily_loss_r", 2.5)
        rows.append([{"text": ("✅ " if abs(cur - v) < 0.05 else "") + f"{v:.1f}R", "callback_data": f"apexui:setrisk:{v}"} for v in (1.5, 2.0, 2.5, 3.0, 4.0)])
    rows.append([{"text": "🔄 تحديث", "callback_data": "apexui:risk"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return txt, {"inline_keyboard": rows}


def view_calc_menu():
    txt = "🧮 <b>حاسبة الميزانية واللوت الذكية — XAUUSD &amp; Forex</b>\n━━━━━━━━━━━━━━━━━━━━\nاختر قالباً جاهزاً أو اضغط <b>إدخال مخصص</b>:"
    kb = {"inline_keyboard": [
        [{"text": "💵 $500 • ستوب 50p", "callback_data": "apexui:calc_p:500:1:50:XAUUSD"}, {"text": "💵 $1,000 • ستوب 80p", "callback_data": "apexui:calc_p:1000:1:80:XAUUSD"}],
        [{"text": "💰 $2,500 • ستوب 80p", "callback_data": "apexui:calc_p:2500:1:80:XAUUSD"}, {"text": "💎 $5,000 • ستوب 80p", "callback_data": "apexui:calc_p:5000:1:80:XAUUSD"}],
        [{"text": "✏️ إدخال مخصص (رصيد / مخاطرة / ستوب)", "callback_data": "apexui:ask:calc"}],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_exit_menu():
    px = FUSION.fetch_last_price("XAUUSD")
    txt = f"🧭 <b>مهندس الخروج والأهداف الديناميكية</b>\n━━━━━━━━━━━━━━━━━━━━\n🥇 سعر الذهب الآن: <code>{px:.2f}</code>\n\nاختر بناء خطة فورية على السعر الحي أو أدخل صفقتك يدوياً:" if px else "🧭 <b>مهندس الخروج</b>"
    kb = {"inline_keyboard": [
        [{"text": "🟢 خطة شراء (حي)", "callback_data": "apexui:exit_live:BUY"}, {"text": "🔴 خطة بيع (حي)", "callback_data": "apexui:exit_live:SELL"}],
        [{"text": "✏️ إدخال صفقة مخصصة", "callback_data": "apexui:ask:exit"}],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_exit_live(side: str):
    ea = FUSION.analyze_entry("XAUUSD")
    px = ea["price"] if ea.get("ok") else (FUSION.fetch_last_price("XAUUSD") or 3725.0)
    atr = ea["atr"] if (ea.get("ok") and ea.get("atr", 0) > 1.0) else 6.0
    sl_dist = max(4.0, min(14.0, round(atr * 1.4, 2)))
    sl = (px - sl_dist) if side == "BUY" else (px + sl_dist)
    txt = FUSION.format_exit_plan_text(f"{side} {px:.2f} {sl:.2f} XAUUSD")
    kb = {"inline_keyboard": [
        [{"text": "🟢 شراء حي", "callback_data": "apexui:exit_live:BUY"}, {"text": "🔴 بيع حي", "callback_data": "apexui:exit_live:SELL"}],
        [{"text": "✏️ مخصص", "callback_data": "apexui:ask:exit"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_alerts(chat_id: int):
    px = FUSION.fetch_last_price("XAUUSD")
    with _db() as c:
        rows = c.execute("SELECT id, symbol, op, target, note FROM price_alerts WHERE chat_id=? AND triggered=0 ORDER BY id DESC LIMIT 10", (int(chat_id),)).fetchall()
    lines = ["🔔 <b>مركز التنبيهات السعرية الفورية</b>", "━━━━━━━━━━━━━━━━━━━━", f"🥇 <b>الذهب الآن:</b> <code>{px:.2f}</code>" if px else "🥇 <b>الذهب:</b> جارٍ التحديث"]
    kb_rows = []
    if rows:
        lines.append("📋 <b>تنبيهاتك النشطة:</b>")
        del_row = []
        for aid, sym, op, tgt, note in rows:
            lines.append(f"{'📈' if op == '>' else '📉'} <code>#{aid}</code> | <b>{sym}</b> <code>{op} {FUSION.fmt_px(tgt, sym)}</code>" + (f" — {html.escape(note)}" if note else ""))
            del_row.append({"text": f"🗑️ #{aid}", "callback_data": f"apexui:delal:{aid}"})
            if len(del_row) == 3:
                kb_rows.append(del_row); del_row = []
        if del_row:
            kb_rows.append(del_row)
    else:
        lines.append("🔕 <i>لا توجد تنبيهات نشطة — أضف تنبيهاً بضغطة زر:</i>")
    kb_rows.append([{"text": f"{'📈' if d>0 else '📉'} {d:+d}$", "callback_data": f"apexui:qal:{d}"} for d in (10, -10, 20, -20)])
    kb_rows.append([{"text": "➕ تنبيه مخصص (أي زوج وسعر)", "callback_data": "apexui:ask:alert"}])
    kb_rows.append([{"text": "🔄 تحديث", "callback_data": "apexui:alerts"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return "\n".join(lines), {"inline_keyboard": kb_rows}


def view_bt_menu():
    txt = "⏳ <b>آلة الزمن — اختبار الاستراتيجية (Backtest)</b>\n━━━━━━━━━━━━━━━━━━━━\nاختر السوق والمدة لتشغيل محاكاة تاريخية:"
    kb = {"inline_keyboard": [
        [{"text": "🥇 ذهب 7 أيام", "callback_data": "apexui:bt:7:XAUUSD"}, {"text": "🥇 ذهب 14 يوم", "callback_data": "apexui:bt:14:XAUUSD"}, {"text": "🥇 ذهب 30 يوم", "callback_data": "apexui:bt:30:XAUUSD"}],
        [{"text": "💶 يورو 14 يوم", "callback_data": "apexui:bt:14:EURUSD"}, {"text": "₿ بيتكوين 14 يوم", "callback_data": "apexui:bt:14:BTCUSD"}, {"text": "📈 ناسداك 14 يوم", "callback_data": "apexui:bt:14:NAS100"}],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


def view_stats(uid: int = 0, uname: str = ""):
    all_s, day_s = fetch_stats(False), fetch_stats(True)
    txt = (
        f"📊 <b>إحصائيات الأداء — {BRAND_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📅 <b>اليوم ({now_baghdad().strftime('%Y-%m-%d')}):</b>\n"
        f"• الصفقات: <code>{day_s['total']}</code> (✅ {day_s['wins']} | 🛡️ {day_s['be']} | ❌ {day_s['losses']})\n"
        f"• الدقة: <code>{day_s['win_rate']:.1f}%</code> | الصافي: <code>{day_s['net_pips']:+.1f}p</code> (<code>{day_s['net_r']:+.2f}R</code>)\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "🏆 <b>التراكمي:</b>\n"
        f"• الإجمالي: <code>{all_s['total']}</code> (✅ {all_s['wins']} | 🛡️ {all_s['be']} | ❌ {all_s['losses']})\n"
        f"• الدقة: <code>{all_s['win_rate']:.1f}%</code> | الصافي: <code>{all_s['net_pips']:+.1f}p</code> (<code>{all_s['net_r']:+.2f}R</code>)\n"
        f"• أفضل صفقة: <code>+{all_s['best_pips']:.1f} pips</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👨‍💻 {DEV_HANDLE}  •  📢 {STATE['channel_id']}"
    )
    rows = [[{"text": "📋 التقرير اليومي", "callback_data": "apexui:daily"}, {"text": "🛡️ درع المخاطر", "callback_data": "apexui:risk"}]]
    if is_admin(uid, uname):
        rows.append([{"text": "📑 التقرير الشامل من محرك DNA", "callback_data": "apexui:eng:REQUEST_REPORT"}])
    rows.append([{"text": "🔄 تحديث", "callback_data": "apexui:stats"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return txt, {"inline_keyboard": rows}


def build_daily_digest() -> str:
    d = fetch_stats(today_only=True)
    return (
        f"🏛️ <b>التقرير اليومي — {BRAND_NAME}</b>\n"
        f"📅 <code>{now_baghdad().strftime('%Y-%m-%d')}</code>\n\n"
        "<blockquote><b>📊 ملخص الأداء اليومي:</b>\n"
        f"• إجمالي الصفقات: <code>{d['total']}</code>\n"
        f"• رابحة: <code>{d['wins']}</code> ✅ | تأمين: <code>{d['be']}</code> 🛡️ | وقف: <code>{d['losses']}</code> ❌\n"
        f"• نسبة الدقة: <code>{d['win_rate']:.1f}%</code>\n"
        f"• صافي النقاط: <code>{d['net_pips']:+.1f} pips</code>  |  <code>{d['net_r']:+.2f}R</code>\n"
        f"• أقوى صفقة: <code>+{d['best_pips']:.1f} pips</code></blockquote>\n\n"
        f"👨‍💻 <b>المبرمج والمحلل الفني:</b> {DEV_HANDLE}\n"
        f"📢 <b>القناة الرسمية:</b> {STATE['channel_id']}"
    )


def view_daily(uid: int, username: str = ""):
    rows = []
    if is_admin(uid, username):
        rows.append([{"text": f"📢 نشر التقرير الآن في {STATE['channel_id']}", "callback_data": "apexui:post_daily"}])
    rows.append([{"text": "🔄 تحديث", "callback_data": "apexui:daily"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return build_daily_digest(), {"inline_keyboard": rows}


def _telemetry_health_line() -> str:
    try:
        tp = BOT_DIR / "data" / "live_telemetry.json"
        if tp.exists():
            td = json.loads(tp.read_text(encoding="utf-8"))
            sp = float(td.get("spread_usd", 0.0))
            lat = float(td.get("latency_ms", 0.0))
            return f"📊 <b>السبريد الحي:</b> <code>${sp:.2f}</code> ({sp*10:.1f}p)  •  ⚡ <b>الاستجابة:</b> <code>{lat:.0f} ms</code>\n"
    except Exception:
        pass
    return ""


def view_health():
    main_pid = _find_pid("Trading_bot_777/main.py")
    tor_ok = _tor_open()
    up_mins = int((time.time() - STATE["start_ts"]) // 60)
    q_sz = QUEUE_PATH.stat().st_size if QUEUE_PATH.exists() else 0
    mem_str = "N/A"
    try:
        mi = dict(l.split(":", 1) for l in pathlib.Path("/proc/meminfo").read_text().splitlines() if ":" in l)
        tot = int(mi["MemTotal"].split()[0]) / 1024
        avail = int(mi["MemAvailable"].split()[0]) / 1024
        mem_str = f"{tot-avail:.0f}/{tot:.0f} MB ({(tot-avail)/tot*100:.0f}%)"
    except Exception:
        pass
    _, sess_lbl = FUSION.current_session_info()
    txt = (
        "🩺 <b>مراقب صحة السيرفر والمنظومة (v28 OMNI-ROYAL)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"⚙️ <b>محرك الصفقات (main.py):</b> {'🟢 شغال PID=' + str(main_pid) if main_pid else '🔴 متوقف'}\n"
        f"📡 <b>بوت التوصيات (v28):</b> 🟢 شغال PID={os.getpid()}\n"
        f"🔗 <b>جسر الأوامر:</b> <code>{STATE['cmd_mode']}</code>\n"
        f"🧅 <b>بوابة Tor (9050):</b> {'🟢 متصلة' if tor_ok else '🔴 مغلقة'}\n"
        f"📢 <b>القناة:</b> <code>{STATE['channel_id']}</code> ({'🟢' if is_channel_enabled() else '⏸️'})\n"
        f"💾 <b>الرام:</b> <code>{mem_str}</code>  •  📦 <code>{q_sz:,} B</code>  •  ⏱️ <code>{up_mins} د</code>\n"
        + _telemetry_health_line()
        + f"🌐 {sess_lbl}"
    )
    kb = {"inline_keyboard": [
        [{"text": "🔄 فحص جديد", "callback_data": "apexui:health"}, {"text": "👑 الإدارة", "callback_data": "apexui:admin"}],
        [{"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return txt, kb


# =====================================================================
# 5) UPDATE ROUTER (START-ONLY + ALL CALLBACKS + INTERACTIVE INPUT)
# =====================================================================
def _get_pending(cid: int):
    st = _PENDING_INPUT.get(int(cid))
    if not st:
        return None
    if time.time() - st["ts"] > 300:
        _PENDING_INPUT.pop(int(cid), None)
        return None
    return st


def _is_pro_update(u: dict) -> bool:
    if not isinstance(u, dict):
        return False
    cb = u.get("callback_query")
    if isinstance(cb, dict):
        d = str(cb.get("data", ""))
        if d.startswith("apexui:") or d.startswith("apexpro:"):
            return True
    msg = u.get("message")
    if isinstance(msg, dict) and (msg.get("chat") or {}).get("type") == "private":
        return True
    return False


def _access_gate(uid: int, username: str, first_name: str):
    if is_owner(uid, username) or is_admin(uid, username):
        return True, "", None
    if is_banned(uid, username):
        return False, "🚫 <b>تم تقييد وصولك لهذا البوت.</b>", None
    if get_setting("bot_locked", "0") == "1" and not is_vip(uid, username):
        t, kb = view_locked(uid, first_name)
        return False, t, kb
    if get_setting("force_sub", "0") == "1" and not check_channel_member(uid):
        t, kb = view_force_sub(first_name)
        return False, t, kb
    return True, "", None


def _parse_manual_signal(txt: str):
    m = re.search(r"\b(BUY|SELL)\b", txt, re.I)
    if not m:
        return None
    side = m.group(1).upper()
    nums = [float(x) for x in re.findall(r"\b\d+(?:\.\d+)?\b", txt)]
    if len(nums) < 2:
        return None
    sym = "XAUUSD"
    for tok in txt.split():
        if re.fullmatch(r"[A-Za-z]{3,8}[0-9]*", tok) and tok.upper() not in ("BUY", "SELL"):
            sym = FUSION.norm_symbol(tok)
            break
    ev = {"type": "TRADE_OPEN", "symbol": sym, "side": side, "trade_id": f"EX{int(time.time()) % 10000}", "entry": nums[0], "sl": nums[1]}
    if len(nums) >= 3: ev["tp1"] = nums[2]
    if len(nums) >= 4: ev["tp2"] = nums[3]
    if len(nums) >= 5: ev["tp3"] = nums[4]
    return ev


def _handle_pending_input(cid: int, uid: int, uname: str, msg: dict, st: dict):
    _PENDING_INPUT.pop(int(cid), None)
    txt = (msg.get("text") or msg.get("caption") or "").strip()
    if txt.lower() in ("الغاء", "إلغاء", "cancel"):
        t, kb = view_home(uid, uname)
        _send_html(cid, t, kb)
        return
    mode = st["mode"]
    if mode == "calc":
        _send_html(cid, FUSION.format_budget_calc(txt), {"inline_keyboard": [[{"text": "🔁 حساب آخر", "callback_data": "apexui:ask:calc"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
    elif mode == "exit":
        _send_html(cid, FUSION.format_exit_plan_text(txt), {"inline_keyboard": [[{"text": "🔁 صفقة أخرى", "callback_data": "apexui:ask:exit"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
    elif mode == "alert":
        _send_html(cid, FUSION.add_price_alert(cid, txt), {"inline_keyboard": [[{"text": "🔔 تنبيهاتي", "callback_data": "apexui:alerts"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
    elif mode == "cal_mt5" and is_admin(uid, uname):
        if txt.lower() in ("0", "reset", "تصفير"):
            FUSION.set_broker_offset("XAUUSD", 0.0)
            t, kb = view_admin(uid, uname, "تم تصفير فرق معايرة MT5 (0.00) ✅")
            _send_html(cid, t, kb)
            return
        m_num = re.search(r"([0-9]+(?:\.[0-9]+)?)", txt)
        if not m_num:
            _send_html(cid, "❌ أرسل السعر الرقمي الظاهر في MT5 مثل: <code>3724.80</code>", {"inline_keyboard": [[{"text": "🔁 إعادة", "callback_data": "apexui:ask:cal_mt5"}, {"text": "👑 الإدارة", "callback_data": "apexui:admin"}]]})
            return
        ok, raw_px, off = FUSION.calibrate_to_mt5("XAUUSD", float(m_num.group(1)))
        t, kb = view_admin(uid, uname, f"تمت المعايرة مع MT5 ✅ (السبوت {raw_px:.2f} | الفرق {off:+.2f})" if ok else "⚠️ تعذر جلب السبوت للمعايرة")
        _send_html(cid, t, kb)
    elif mode == "add_vip" and is_admin(uid, uname):
        t_uid, t_un = resolve_target_user(msg)
        if not t_uid:
            _send_html(cid, "❌ أرسل آيدي المستخدم أو وجّه رسالة منه.", {"inline_keyboard": [[{"text": "🔁 إعادة", "callback_data": "apexui:ask:add_vip"}, {"text": "🔙 VIP", "callback_data": "apexui:vips"}]]})
            return
        u_lbl = f"@{t_un}" if t_un else f"<code>{t_uid}</code>"
        kb = {"inline_keyboard": [
            [{"text": "⏳ 7 أيام", "callback_data": f"apexui:setvip:{t_uid}:7"}, {"text": "📅 30 يوم", "callback_data": f"apexui:setvip:{t_uid}:30"}, {"text": "♾️ دائم", "callback_data": f"apexui:setvip:{t_uid}:0"}],
            [{"text": "❌ إلغاء", "callback_data": "apexui:vips"}],
        ]}
        _send_html(cid, f"💎 <b>تفعيل VIP لـ {u_lbl} (<code>{t_uid}</code>)</b>\nاختر مدة الاشتراك:", kb)
    elif mode == "add_adm" and is_owner(uid, uname):
        t_uid, t_un = resolve_target_user(msg)
        if not t_uid:
            _send_html(cid, "❌ أرسل الآيدي الرقمي أو وجّه رسالة منه.", {"inline_keyboard": [[{"text": "🔁 إعادة", "callback_data": "apexui:ask:add_adm"}, {"text": "🔙 الأدمن", "callback_data": "apexui:admins"}]]})
            return
        promote_admin(t_uid, added_by=uid, username=t_un)
        _send_html(t_uid, f"👮 <b>تمت ترقيتك إلى أدمن في بوت {BRAND_NAME}!</b>\nاضغط /start لفتح لوحة الإدارة.")
        t, kb = view_admins(f"تمت ترقية {t_uid} إلى أدمن ✅")
        _send_html(cid, t, kb)
    elif mode in ("ban", "unban") and is_admin(uid, uname):
        t_uid, _ = resolve_target_user(msg)
        if not t_uid or is_owner(t_uid):
            _send_html(cid, "❌ معرّف غير صالح.", {"inline_keyboard": [[{"text": "🔙 الأعضاء", "callback_data": "apexui:users"}]]})
            return
        set_ban_user(t_uid, banned=(mode == "ban"))
        t, kb = view_users(f"تم {'حظر' if mode == 'ban' else 'فك حظر'} {t_uid} ✅")
        _send_html(cid, t, kb)
    elif mode in ("bc_all", "bc_vip") and is_admin(uid, uname):
        if not txt:
            return
        if mode == "bc_vip":
            targets = list_active_vip_ids()
            hdr = f"💎 <b>رسالة خاصة لمشتركي VIP — {BRAND_NAME}</b>"
        else:
            with _db() as c:
                targets = [r[0] for r in c.execute("SELECT user_id FROM bot_users WHERE is_banned=0").fetchall()]
            hdr = f"📣 <b>تعميم من إدارة {BRAND_NAME}</b>"
        body = f"{hdr}\n━━━━━━━━━━━━━━━━━━━━\n{html.escape(txt)}\n━━━━━━━━━━━━━━━━━━━━\n👨‍💻 {DEV_HANDLE} • 📢 {STATE['channel_id']}"
        ok_n = 0
        for tid in targets:
            if _send_html(tid, body).get("ok"):
                ok_n += 1
            time.sleep(0.05)
        t, kb = view_admin(uid, uname, f"أُرسلت الإذاعة إلى {ok_n}/{len(targets)} مستخدم ✅")
        _send_html(cid, t, kb)
    elif mode == "manual_sig" and is_admin(uid, uname):
        ev = _parse_manual_signal(txt)
        if not ev:
            _send_html(cid, "❌ الصيغة غير صحيحة. مثال: <code>BUY 3725.5 3717.5</code>", {"inline_keyboard": [[{"text": "🔁 إعادة", "callback_data": "apexui:ask:manual_sig"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
            return
        _MANUAL_DRAFTS[int(cid)] = ev
        card, _ = build_pro_signal_card(ev)
        kb = {"inline_keyboard": [
            [{"text": f"🚀 نشر في القناة ({STATE['channel_id']}) + VIP", "callback_data": "apexui:pubsig:both"}],
            [{"text": "💎 للـ VIP فقط", "callback_data": "apexui:pubsig:vip"}, {"text": "📢 للقناة فقط", "callback_data": "apexui:pubsig:ch"}],
            [{"text": "❌ إلغاء", "callback_data": "apexui:sim_menu"}],
        ]}
        _send_html(cid, "👁️ <b>معاينة الصفقة قبل البث:</b>\n━━━━━━━━━━━━━━━━━━━━\n" + card, kb)


def _safe_handle_ui(u: dict):
    try:
        cb = u.get("callback_query")
        if isinstance(cb, dict):
            data = str(cb.get("data", ""))
            frm = cb.get("from") or {}
            uid, uname, fname = int(frm.get("id", 0)), (frm.get("username") or ""), (frm.get("first_name") or "")
            msg_obj = cb.get("message") or {}
            cid, mid, cb_id = int((msg_obj.get("chat") or {}).get("id", uid)), msg_obj.get("message_id"), cb.get("id")

            upsert_user(uid, uname, fname)
            if data.startswith("apexpro:"):
                data = data.replace("apexpro:", "apexui:", 1)

            allowed, blk_t, blk_kb = _access_gate(uid, uname, fname)
            if not allowed:
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 الوصول مقيّد", "show_alert": True})
                _edit_or_send(cid, mid, blk_t, blk_kb)
                return

            _PENDING_INPUT.pop(cid, None)

            if data in ("apexui:home", "apexui:cancel"):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_home(uid, uname, fname)
                _edit_or_send(cid, mid, t, kb)

            # --- DNA / COUNCIL / LIVE / SIM / PACE ROUTES ---
            elif data == "apexui:dna" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_dna_lab()
                _edit_or_send(cid, mid, t, kb)

            elif data == "apexui:council" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_council()
                _edit_or_send(cid, mid, t, kb)

            elif data == "apexui:sim_menu" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_sim_menu()
                _edit_or_send(cid, mid, t, kb)

            elif data == "apexui:live_ctl" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_live_ctl()
                _edit_or_send(cid, mid, t, kb)

            elif data == "apexui:pace_menu" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_pace_menu()
                _edit_or_send(cid, mid, t, kb)

            elif data.startswith("apexui:eng:") and is_admin(uid, uname):
                act = data.split(":", 2)[2]
                push_engine_cmd(act, cid)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚡ أُرسل الأمر ({act}) للمحرك — يصلك التقرير خلال ثوانٍ!"})
                if act.startswith("SET_PACE_") or act.startswith("SET_CONS_"):
                    t, kb = view_pace_menu(f"تم إرسال أمر ({act}) للمحرك — سيتحدث خلال ثوانٍ ✅")
                    _edit_or_send(cid, mid, t, kb)
                elif act in ("FORCE_EVOLVE", "DEEP_REPLAY", "TOGGLE_BG_TRAIN", "TOGGLE_STEALTH", "TOGGLE_QUALITY_GATE", "TOGGLE_NEWS_GUARD", "RESET_LOSS_MEMORY"):
                    t, kb = view_dna_lab(f"أُرسل أمر ({act}) للمختبر الجيني — يصلك التقرير فوراً ⚡")
                    _edit_or_send(cid, mid, t, kb)
                elif act.startswith("FORCE_TRAIN_"):
                    t, kb = view_sim_menu(f"أُرسل أمر صفقة تدريبية ({act}) للمحرك — ستصلك فوراً 🧪")
                    _edit_or_send(cid, mid, t, kb)
                elif act in ("FORCE_SECURE_LIVE", "FORCE_BOOK_LIVE", "FORCE_CLOSE_LIVE"):
                    t, kb = view_live_ctl(f"أُرسل أمر ({act}) للصفقة الحية ✅")
                    _edit_or_send(cid, mid, t, kb)

            elif data.startswith("apexui:mock:") and is_admin(uid, uname):
                _, _, side, scope = data.split(":")
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🧪 جارٍ بث صفقة وهمية {side}..."})
                px = FUSION.fetch_last_price("XAUUSD") or 3725.50
                sgn = 1.0 if side == "BUY" else -1.0
                sample = {
                    "type": "TRADE_OPEN", "symbol": "XAUUSD", "side": side,
                    "trade_id": f"MOCK{int(time.time())%1000}",
                    "entry": px, "sl": px - sgn * 7.5,
                    "tp1": px + sgn * 7.5, "tp2": px + sgn * 15.0, "tp3": px + sgn * 24.0,
                    "consensus": 94.6, "generation": read_dna_snapshot()["generation"], "is_test": True,
                }
                if scope == "priv":
                    card, _ = build_pro_signal_card(sample)
                    _send_html(cid, card, reply_markup=signal_inline_keyboard())
                    t, kb = view_sim_menu(f"أُرسلت صفقة وهمية {side} للخاص فقط ✅")
                    _edit_or_send(cid, mid, t, kb)
                else:
                    res = dispatch_signal_card(sample, to_channel=True, to_vips=True)
                    t, kb = view_sim_menu(f"صفقة وهمية {side}: القناة={'✅' if res['ch_ok'] else '❌'} | الخاص/VIP={res['vip_sent']}")
                    _edit_or_send(cid, mid, t, kb)

            # --- INSTITUTIONAL TOOLS ROUTES ---
            elif data == "apexui:scan":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "📡 جارٍ المسح..."})
                _edit_or_send(cid, mid, "⏳ <b>جارٍ مسح 8 أسواق وفحص ترابط الذهب مع DXY...</b>")
                t, kb = view_scan()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:entry"):
                sym = data.split(":")[2] if len(data.split(":")) >= 3 else "XAUUSD"
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🎯 تحليل {sym}..."})
                _edit_or_send(cid, mid, f"⏳ <b>جارٍ تحليل {html.escape(sym)}...</b>")
                t, kb = view_entry(sym)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:news":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "📰 جلب الأخبار..."})
                _edit_or_send(cid, mid, "⏳ <b>جارٍ مسح أخبار الذهب والفيدرالي...</b>")
                t, kb = view_news(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:risk":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_risk(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:setrisk:") and is_admin(uid, uname):
                val = float(data.split(":")[2])
                FUSION.set_risk_rule("max_daily_loss_r", val)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"✅ السقف الآن {val:.1f}R"})
                t, kb = view_risk(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:calc":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_calc_menu()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:calc_p:"):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                _, _, bal, pct, sl, sym = data.split(":")
                txt = FUSION.format_budget_calc(f"{bal} {pct} {sl} {sym}")
                _edit_or_send(cid, mid, txt, {"inline_keyboard": [[{"text": "🧮 قوالب أخرى", "callback_data": "apexui:calc"}, {"text": "✏️ مخصص", "callback_data": "apexui:ask:calc"}], [{"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
            elif data == "apexui:exit":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_exit_menu()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:exit_live:"):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_exit_live(data.split(":")[2])
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:alerts":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_alerts(cid)
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:qal:"):
                delta = float(data.split(":")[2])
                px = FUSION.fetch_last_price("XAUUSD")
                if not px:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ تعذر جلب السعر", "show_alert": True})
                    return
                tgt = round(px + delta, 1)
                FUSION.add_price_alert(cid, f"XAUUSD {'>' if delta > 0 else '<'} {tgt} سريع {delta:+.0f}$")
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🔔 تنبيه عند {tgt}"})
                t, kb = view_alerts(cid)
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:delal:"):
                FUSION.delete_price_alert(cid, data.split(":")[2])
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑️ تم الحذف"})
                t, kb = view_alerts(cid)
                _edit_or_send(cid, mid, t, kb)
            elif data in ("apexui:bt_menu", "apexui:backtest"):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_bt_menu()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:bt:"):
                _, _, days, sym = data.split(":")
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⏳ باكتيست {sym}..."})
                _edit_or_send(cid, mid, f"⏳ <b>جارٍ اختبار {sym} لآخر {days} يوم...</b>")
                txt = FUSION.run_timemachine(f"{days} {sym}")
                _edit_or_send(cid, mid, txt, {"inline_keyboard": [[{"text": "⏳ تجربة أخرى", "callback_data": "apexui:bt_menu"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}]]})
            elif data == "apexui:stats":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_stats(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:daily":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_daily(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:health":
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_health()
                _edit_or_send(cid, mid, t, kb)

            # --- ADMIN ROUTES ---
            elif data == "apexui:admin" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_admin(uid, uname)
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_lock" and is_admin(uid, uname):
                nv = "0" if get_setting("bot_locked", "0") == "1" else "1"
                set_setting("bot_locked", nv)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 مقفول (VIP فقط)" if nv == "1" else "🔓 مفتوح للجميع"})
                t, kb = view_admin(uid, uname, "تم قفل البوت (VIP فقط) 🔒" if nv == "1" else "تم فتح البوت للجميع 🔓")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_ch" and is_admin(uid, uname):
                ns = not is_channel_enabled()
                set_channel_enabled(ns)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🟢 البث مفعّل" if ns else "⏸️ البث متوقف"})
                t, kb = view_admin(uid, uname, "تم تحديث بث القناة ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_fsub" and is_admin(uid, uname):
                nv = "0" if get_setting("force_sub", "0") == "1" else "1"
                set_setting("force_sub", nv)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم التحديث"})
                t, kb = view_admin(uid, uname, "تم تحديث الاشتراك الإجباري ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_priv_sig" and is_admin(uid, uname):
                nv = "0" if get_setting("private_signals", "0") == "1" else "1"
                set_setting("private_signals", nv)
                acl_obj = STATE.get("acl")
                if acl_obj and hasattr(acl_obj, "set_setting"):
                    try:
                        acl_obj.set_setting("private_signals", nv)
                    except Exception:
                        pass
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🟢 الصفقات بالخاص: مفعّلة" if nv == "1" else "🔕 الصفقات بالخاص: متوقفة (للقنوات فقط)"})
                t, kb = view_admin(uid, uname, "تم تفعيل الصفقات بالخاص 🟢" if nv == "1" else "تم إيقاف الصفقات بالخاص — البث للقنوات فقط 🔕")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_daily" and is_admin(uid, uname):
                nv = "0" if get_setting("daily_auto", "1") == "1" else "1"
                set_setting("daily_auto", nv)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم التحديث"})
                t, kb = view_admin(uid, uname, "تم تحديث التقرير التلقائي ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:tog_nj" and is_admin(uid, uname):
                nv = "0" if get_setting("notify_joins", "1") == "1" else "1"
                set_setting("notify_joins", nv)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم التحديث"})
                t, kb = view_admin(uid, uname, "تم تحديث إشعارات الدخول ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:vips" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_vips()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:setvip:") and is_admin(uid, uname):
                _, _, t_uid_s, days_s = data.split(":")
                t_uid, days = int(t_uid_s), int(days_s)
                exp = add_vip_user(t_uid, days=days, added_by=uid)
                dur_ar = "دائم ♾️" if exp == "LIFETIME" else f"{days} يوم (حتى {exp[:10]})"
                _send_html(t_uid, f"💎 <b>مبروك! تم تفعيل اشتراكك في VIP — {BRAND_NAME}</b>\n⏳ المدة: <code>{dur_ar}</code>\n👨‍💻 {DEV_HANDLE} • 📢 {STATE['channel_id']}",
                           {"inline_keyboard": [[{"text": "🏛️ فتح البوت", "callback_data": "apexui:home"}]]})
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"💎 فُعّل VIP ({dur_ar})"})
                t, kb = view_vips(f"تم تفعيل VIP لـ {t_uid} ({dur_ar}) ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:delvip:") and is_admin(uid, uname):
                t_uid = int(data.split(":")[2])
                remove_vip_user(t_uid)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑️ تم الإلغاء"})
                t, kb = view_vips(f"أُلغي VIP لـ {t_uid}")
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:qban:") and is_admin(uid, uname):
                t_uid = int(data.split(":")[2])
                if not is_owner(t_uid):
                    set_ban_user(t_uid, True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🚫 حُظر {t_uid}"})
            elif data == "apexui:admins" and is_owner(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_admins()
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:deladm:") and is_owner(uid, uname):
                t_uid = int(data.split(":")[2])
                demote_admin(t_uid)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⬇️ تم التنزيل"})
                t, kb = view_admins(f"تم تنزيل {t_uid} من الإدارة ✅")
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:users" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_users()
                _edit_or_send(cid, mid, t, kb)
            elif data == "apexui:backup" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "💾 جارٍ إرسال النسختين..."})
                pro_tg_send_file(cid, DB_PATH, f"💾 <b>نسخة الإحصائيات والـ VIP والقنوات — {BRAND_NAME}</b>\n🕒 <code>{now_str()}</code>")
                dna_p = _find_dna_db()
                if dna_p and dna_p.exists():
                    pro_tg_send_file(cid, dna_p, f"🧬 <b>نسخة العقل الجيني والخبراء الـ 16 — APEX-DNA</b>\n🕒 <code>{now_str()}</code>")
            elif data == "apexui:post_daily" and is_admin(uid, uname):
                r = _send_html(STATE["channel_id"], build_daily_digest())
                ok = bool(r.get("ok"))
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم النشر!" if ok else "❌ فشل", "show_alert": not ok})
                t, kb = view_admin(uid, uname, f"نُشر التقرير في {STATE['channel_id']} ✅" if ok else f"فشل: {r.get('description', '')}")
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:pubsig:") and is_admin(uid, uname):
                scope = data.split(":")[2]
                ev = _MANUAL_DRAFTS.pop(cid, None)
                if not ev:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ انتهت المسودة", "show_alert": True})
                    return
                res = dispatch_signal_card(ev, to_channel=(scope in ("both", "ch")), to_vips=(scope in ("both", "vip")))
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🚀 تم البث بنجاح!"})
                t, kb = view_sim_menu(f"نُشرت الصفقة اليدوية ✅ (القناة={'✅' if res['ch_ok'] else '—'} | VIP={res['vip_sent']})")
                _edit_or_send(cid, mid, t, kb)
            elif data.startswith("apexui:ask:"):
                mode = data.split(":")[2]
                if mode in ("add_vip", "ban", "unban", "bc_all", "bc_vip", "manual_sig", "cal_mt5") and not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⛔ للمشرفين فقط", "show_alert": True})
                    return
                if mode == "add_adm" and not is_owner(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⛔ للمالك فقط", "show_alert": True})
                    return
                _PENDING_INPUT[cid] = {"mode": mode, "ts": time.time()}
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                prompts = {
                    "calc": "✏️ <b>حساب لوت مخصص</b>\nأرسل: <code>الرصيد المخاطرة% نقاط_الستوب [الزوج]</code>\n📌 مثال: <code>1500 1 60</code>",
                    "exit": "✏️ <b>خطة خروج مخصصة</b>\nأرسل: <code>الاتجاه سعر_الدخول سعر_الستوب</code>\n📌 مثال: <code>BUY 3725.5 3717.5</code>",
                    "alert": "➕ <b>تنبيه سعري مخصص</b>\nأرسل: <code>الزوج > السعر ملاحظة</code>\n📌 مثال: <code>XAUUSD > 3750 اختراق</code>",
                    "add_vip": "💎 <b>تفعيل VIP</b>\nأرسل آيدي المستخدم أو @معرفه أو وجّه رسالة منه:",
                    "add_adm": "👮 <b>ترقية أدمن</b>\nأرسل آيدي المستخدم أو @معرفه أو وجّه رسالة منه:",
                    "ban": "🚫 <b>حظر عضو</b>\nأرسل آيدي المستخدم أو @معرفه أو وجّه رسالة منه:",
                    "unban": "✅ <b>فك حظر</b>\nأرسل آيدي المستخدم أو @معرفه:",
                    "bc_all": "📣 <b>إذاعة للجميع</b>\nاكتب رسالتك الآن:",
                    "bc_vip": "💎 <b>إذاعة للـ VIP</b>\nاكتب رسالتك الآن:",
                    "cal_mt5": "⚖️ <b>معايرة سعر الذهب مع MT5</b>\nأرسل سعر الذهب الظاهر الآن في MT5 (مثل <code>3724.80</code>) أو <code>0</code> للتصفير:",
                    "manual_sig": "✍️ <b>نشر صفقة يدوية</b>\nأرسل: <code>BUY 3725.5 3717.5</code> (أو أضف الأهداف TP1 TP2 TP3):",
                }
                back = "apexui:admin" if mode in ("add_vip", "add_adm", "ban", "unban", "bc_all", "bc_vip", "cal_mt5") else ("apexui:sim_menu" if mode == "manual_sig" else "apexui:home")
                _edit_or_send(cid, mid, prompts.get(mode, "أرسل البيانات:"), {"inline_keyboard": [[{"text": "❌ إلغاء", "callback_data": back}]]})
            return

        # PRIVATE MESSAGES
        msg = u.get("message") or {}
        cid = int((msg.get("chat") or {}).get("id", 0))
        frm = msg.get("from") or {}
        uid, uname, fname = int(frm.get("id", 0)), (frm.get("username") or ""), (frm.get("first_name") or "")
        if not cid or not uid:
            return

        is_new = upsert_user(uid, uname, fname)
        if is_new and not is_owner(uid, uname) and get_setting("notify_joins", "1") == "1":
            u_s = f"@{uname}" if uname else "بدون معرف"
            note_txt = f"🆕 <b>عضو جديد دخل البوت!</b>\n👤 {html.escape(fname)}\n🔗 {u_s} | 🆔 <code>{uid}</code>"
            n_kb = {"inline_keyboard": [
                [{"text": "💎 VIP 30 يوم", "callback_data": f"apexui:setvip:{uid}:30"}, {"text": "♾️ VIP دائم", "callback_data": f"apexui:setvip:{uid}:0"}],
                [{"text": "🚫 حظر", "callback_data": f"apexui:qban:{uid}"}],
            ]}
            for oid in get_owner_ids():
                _send_html(oid, note_txt, n_kb)

        allowed, blk_t, blk_kb = _access_gate(uid, uname, fname)
        if not allowed:
            _send_html(cid, blk_t, blk_kb)
            return

        txt = (msg.get("text") or "").strip()
        base = txt.split()[0].lower().split("@")[0] if txt else ""
        rest = txt[len(txt.split()[0]):].strip().lower() if txt else ""

        if base in ("/start", "/pro", "/menu", "/help"):
            _PENDING_INPUT.pop(cid, None)
            _clear_legacy_keyboard(cid)
            if rest.startswith("calc"): t, kb = view_calc_menu()
            elif rest.startswith("stats"): t, kb = view_stats(uid, uname)
            elif rest.startswith("scan"): t, kb = view_scan()
            else: t, kb = view_home(uid, uname, fname)
            _send_html(cid, t, kb)
            return

        st = _get_pending(cid)
        if st:
            _handle_pending_input(cid, uid, uname, msg, st)
            return

        t, kb = view_home(uid, uname, fname)
        _send_html(cid, t, kb)
    except Exception:
        print("[APEX_V28_UI_ERR]", traceback.format_exc(), flush=True)


# =====================================================================
# 6) BACKGROUND SCHEDULER (Alerts + Daily Digest + Watchdog)
# =====================================================================
def _pro_scheduler():
    time.sleep(5)
    ensure_bot_identity()
    register_start_only_menu()
    sync_engine_log()
    tick = 0
    while True:
        try:
            for al in FUSION.poll_triggered_alerts():
                dir_ar = "اخترق أعلى" if al["op"] == ">" else "كسر أسفل"
                nt = f"\n📝 <b>ملاحظة:</b> {html.escape(al['note'])}" if al["note"] else ""
                msg = (
                    f"🚨 <b>تنبيه سعري فوري — #{al['id']}</b>\n━━━━━━━━━━━━━━━━━━━━\n"
                    f"💎 <code>{al['symbol']}</code> <b>{dir_ar}</b> <code>{FUSION.fmt_px(al['target'], al['symbol'])}</code>\n"
                    f"💰 <b>الحالي:</b> <code>{FUSION.fmt_px(al['price'], al['symbol'])}</code>{nt}\n"
                    f"👨‍💻 {DEV_HANDLE} • 🕒 <code>{now_baghdad().strftime('%H:%M UTC+3')}</code>"
                )
                _send_html(al["chat_id"], msg, {"inline_keyboard": [[{"text": f"🎯 تحليل {al['symbol']}", "callback_data": f"apexui:entry:{al['symbol']}"}, {"text": "🏠 اللوحة", "callback_data": "apexui:home"}]]})

            now_dt = now_baghdad()
            today = now_dt.strftime("%Y-%m-%d")
            if now_dt.hour == 23 and now_dt.minute >= 55 and get_setting("daily_auto", "1") == "1" and STATE["last_daily_date"] != today and get_setting("last_daily_sent", "") != today:
                d = fetch_stats(today_only=True)
                if d["total"] > 0 and _send_html(STATE["channel_id"], build_daily_digest()).get("ok"):
                    STATE["last_daily_date"] = today
                    set_setting("last_daily_sent", today)

            if tick % 4 == 0 and not _find_pid("Trading_bot_777/main.py") and (time.time() - STATE["last_main_alert"] > 1800):
                STATE["last_main_alert"] = time.time()
                for oid in get_owner_ids():
                    _send_html(oid, "⚠️ <b>تنبيه مراقب النظام:</b> محرك الصفقات <code>main.py</code> متوقف حالياً!")
            if tick % 4 == 0:
                try:
                    mi = dict(l.split(":", 1) for l in pathlib.Path("/proc/meminfo").read_text().splitlines() if ":" in l)
                    tot_mb = int(mi["MemTotal"].split()[0]) / 1024.0
                    avail_mb = int(mi["MemAvailable"].split()[0]) / 1024.0
                    used_pct = (tot_mb - avail_mb) / max(tot_mb, 1.0) * 100.0
                    if used_pct >= 88.0:
                        import gc as _gc
                        with FUSION._CACHE_LOCK:
                            FUSION._CACHE.clear()
                        with _LOCK:
                            _DEDUP_CACHE.clear()
                        _gc.collect()
                    st_self = pathlib.Path("/proc/self/status").read_text(errors="ignore")
                    rss_mb = next((int(x.split()[1]) / 1024.0 for x in st_self.splitlines() if x.startswith("VmRSS:")), 0.0)
                    if (avail_mb < 160.0 or rss_mb > 300.0) and (time.time() - STATE.get("last_ram_alert", 0.0) > 1800):
                        STATE["last_ram_alert"] = time.time()
                        for oid in get_owner_ids():
                            _send_html(oid, f"🧠 <b>تنبيه حارس الرام (خاص):</b> المتاح الفعلي <code>{avail_mb:.0f} MB</code> | استهلاك البوت <code>{rss_mb:.0f} MB</code> — تم تنظيف الكاش ✅")
                except Exception:
                    pass
            if tick % 80 == 2:
                try:
                    now_dt_v = now_baghdad()
                    with _db() as c:
                        vrows = c.execute("SELECT user_id, username, expires_at FROM vip_subs").fetchall()
                    for vuid, vun, vexp in vrows:
                        if not vexp or vexp.upper() == "LIFETIME":
                            continue
                        try:
                            edt = datetime.datetime.strptime(vexp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=BAGHDAD_TZ)
                        except Exception:
                            continue
                        rem_h = (edt - now_dt_v).total_seconds() / 3600.0
                        ulbl = f"@{vun}" if vun else f"<code>{vuid}</code>"
                        if 0 < rem_h <= 24.0:
                            nk = f"vip_warn24_{vuid}_{vexp[:10]}"
                            if get_setting(nk, "") != "1":
                                set_setting(nk, "1")
                                for oid in get_owner_ids():
                                    _send_html(oid, f"⏳ <b>تذكير VIP (خاص):</b> اشتراك {ulbl} (<code>{vuid}</code>) ينتهي خلال <code>{rem_h:.0f} ساعة</code>.")
                        elif rem_h <= 0:
                            nk = f"vip_exp_{vuid}_{vexp[:10]}"
                            if get_setting(nk, "") != "1":
                                set_setting(nk, "1")
                                for oid in get_owner_ids():
                                    _send_html(oid, f"🔔 <b>انتهى اشتراك VIP (خاص):</b> {ulbl} (<code>{vuid}</code>) — يمكنك التجديد له أو إزالته من لوحة VIP.")
                except Exception:
                    pass
            if tick % 120 == 5:
                try:
                    with _db() as c:
                        c.execute("DELETE FROM sent_signal_msgs WHERE rowid NOT IN (SELECT rowid FROM sent_signal_msgs ORDER BY rowid DESC LIMIT 600)")
                        c.commit()
                except Exception:
                    pass
            tick += 1
        except Exception:
            pass
        time.sleep(45)


# =====================================================================
# 7) RUNTIME INSTALLER INTO tg_relay_bot.py
# =====================================================================
def install(ns: dict):
    if STATE["installed"]:
        return
    STATE["installed"] = True
    STATE["ns"] = ns

    tok = ns.get("BOT_TOKEN") or ns.get("TOKEN") or ns.get("TG_TOKEN") or os.getenv("BOT_TOKEN", "")
    if not tok:
        bp = HOME / "tg_relay_bot.py"
        if bp.exists():
            m = re.search(r"(\d{8,}:[A-Za-z0-9_-]{30,})", bp.read_text("utf-8", "ignore"))
            if m:
                tok = m.group(1)
    STATE["token"] = str(tok).strip()
    STATE["channel_id"] = str(ns.get("CHANNEL_ID") or os.getenv("CHANNEL_ID") or DEFAULT_CHANNEL).strip()
    STATE["acl"] = ns.get("ACL")

    for k in ("OWNER_ID", "OWNERS"):
        v = ns.get(k)
        if isinstance(v, int) and v > 0: STATE["owners"].add(v)
        elif isinstance(v, str) and v.isdigit(): STATE["owners"].add(int(v))
        elif isinstance(v, (list, set, tuple)):
            for x in v:
                if str(x).isdigit(): STATE["owners"].add(int(x))
    for k in ("ADMIN_ID", "ADMIN_IDS"):
        v = ns.get(k)
        if isinstance(v, int) and v > 0: STATE["admins"].add(v)
        elif isinstance(v, str) and v.isdigit(): STATE["admins"].add(int(v))
        elif isinstance(v, (list, set, tuple)):
            for x in v:
                if str(x).isdigit(): STATE["admins"].add(int(x))

    _discover_cmd_bridge(ns)

    def _hooked_request(self, method, url, *args, **kwargs):
        resp = _ORIG_REQ(self, method, url, *args, **kwargs)
        try:
            if "/getUpdates" in str(url) and getattr(resp, "status_code", 0) == 200:
                data = resp.json()
                if isinstance(data, dict) and data.get("ok") and isinstance(data.get("result"), list):
                    changed = False
                    new_res = []
                    for u in data["result"]:
                        if _is_pro_update(u):
                            threading.Thread(target=_safe_handle_ui, args=(u,), daemon=True).start()
                            new_res.append({"update_id": u["update_id"]})
                            changed = True
                        else:
                            new_res.append(u)
                    if changed:
                        data["result"] = new_res
                        resp._content = json.dumps(data, ensure_ascii=False).encode("utf-8")
                        resp._content_consumed = True
        except Exception:
            pass
        return resp

    requests.Session.request = _hooked_request

    orig_broadcast = ns.get("broadcast_dual")
    STATE["orig_broadcast"] = orig_broadcast
    if callable(orig_broadcast):
        def _pro_broadcast_dual(*args, **kwargs):
            ev = args[0] if args else kwargs.get('ev')
            force = bool(kwargs.get('force', args[1] if len(args) > 1 else False))
            is_priv_only = isinstance(ev, dict) and (
                bool(ev.get("is_training")) or bool(ev.get("private_only")) or str(ev.get("type", "")).upper() == "LAB_REPORT"
            )
            if isinstance(ev, dict) and not is_priv_only:
                if not force:
                    key = (_tuid_of(ev), str(ev.get("type") or ev.get("event_type") or ""), str(ev.get("side") or ""),
                           str(ev.get("entry") or ""), str(ev.get("pips") or ""), str(ev.get("status") or ""))
                    now_ts = time.time()
                    with _LOCK:
                        for dk in list(_DEDUP_CACHE.keys()):
                            if now_ts - _DEDUP_CACHE[dk] > 180:
                                _DEDUP_CACHE.pop(dk, None)
                        if any(key) and key in _DEDUP_CACHE and (now_ts - _DEDUP_CACHE[key] < 90):
                            return {"ok": True, "skipped": "duplicate"}
                        _DEDUP_CACHE[key] = now_ts
                record_trade_event(ev)

            _TLS.current_ev = ev if isinstance(ev, dict) else None
            _TLS.sent_chats = set()
            try:
                res = orig_broadcast(*args, **kwargs)
                if isinstance(ev, dict) and not is_priv_only:
                    dispatch_signal_card(ev, to_channel=True, to_vips=True, already_sent=_TLS.sent_chats)
                return res
            finally:
                _TLS.current_ev = None
                _TLS.sent_chats = None

        ns["broadcast_dual"] = _pro_broadcast_dual

    orig_tg_send = ns.get("tg_send")
    if callable(orig_tg_send):
        def _pro_tg_send(chat_id, text, *args, **kwargs):
            ev = getattr(_TLS, "current_ev", None)
            sent_set = getattr(_TLS, "sent_chats", None)
            c_key = str(chat_id).strip().lower()
            is_channel = c_key == STATE["channel_id"].lower()
            if is_channel and not is_channel_enabled():
                if sent_set is not None:
                    sent_set.add(c_key)
                return {"ok": True, "skipped": "channel_disabled"}

            reply_to = kwargs.get("reply_to") or kwargs.get("reply_to_message_id")
            if ev is not None:
                card_html, is_open = build_pro_signal_card(ev)
                if card_html:
                    tuid = _tuid_of(ev)
                    if not reply_to and not is_open:
                        reply_to = get_signal_msg(tuid, str(chat_id))
                    kb = signal_inline_keyboard() if is_open else None
                    res = _send_html(chat_id, card_html, reply_markup=kb, reply_to=reply_to)
                    if res.get("ok"):
                        if sent_set is not None:
                            sent_set.add(c_key)
                        mid = (res.get("result") or {}).get("message_id")
                        if is_open and mid:
                            save_signal_msg(tuid, str(chat_id), mid)
                        return res

            for _ in range(2):
                res = orig_tg_send(chat_id, text, *args, **kwargs)
                if isinstance(res, dict) and res.get("ok"):
                    if sent_set is not None:
                        sent_set.add(c_key)
                    return res
                time.sleep(2)
            return res

        ns["tg_send"] = _pro_tg_send

    threading.Thread(target=_pro_scheduler, daemon=True).start()
    print(f"👑 APEX-DNA v28.0 OMNI-ROYAL ACTIVE | BRIDGE={STATE['cmd_mode']} | DEV={DEV_HANDLE} | CH={STATE['channel_id']}", flush=True)

# [APEX_CLEAN_CARD_START]
def signal_inline_keyboard():
    """إلغاء جميع الأزرار الشفافة من منشورات الصفقات في القناة."""
    return None

def build_pro_signal_card(ev: dict):
    if not isinstance(ev, dict):
        return None, False
    etype = str(ev.get("type") or ev.get("event_type") or ev.get("event") or "").upper()
    if etype in ("LAB_REPORT", "DAILY_REPORT", "HEARTBEAT", "STATUS"):
        return None, False

    side = str(ev.get("side") or ev.get("direction") or ev.get("action") or "").upper()
    sym = FUSION.norm_symbol(str(ev.get("symbol") or ev.get("pair") or ev.get("asset") or "XAUUSD"))
    entry = _fnum(ev.get("entry") or ev.get("entry_price") or ev.get("price"))
    sl = _fnum(ev.get("sl") or ev.get("stop_loss"))
    tp1 = _fnum(ev.get("tp1") or ev.get("tp") or ev.get("take_profit"))
    tp2 = _fnum(ev.get("tp2"))
    tp3 = _fnum(ev.get("tp3"))
    reentry = _fnum(ev.get("reentry") or ev.get("add") or ev.get("dca"))
    pips = _fnum(ev.get("pips") if ev.get("pips") is not None else ev.get("pnl_pips"))
    r_mult = _fnum(ev.get("r") if ev.get("r") is not None else (ev.get("r_mult") if ev.get("r_mult") is not None else ev.get("pnl_r")))
    status = str(ev.get("status") or ev.get("close_reason") or ev.get("reason") or "").strip()

    footer = f"👨‍💻 {DEV_HANDLE}\n📢 {STATE['channel_id']}"

    # 1) تحديث / إغلاق الصفقة (مختصر ونظيف)
    is_update = ("UPDATE" in etype or "CLOSE" in etype or "EXIT" in etype or "HIT" in etype or (pips is not None and sl is None))
    if is_update and (pips is not None or r_mult is not None or status):
        p_val = pips or 0.0
        st_up = status.upper()
        if "BE" in st_up or "SECURE" in st_up or "تأمين" in status:
            title = f"🛡️ <b>تأمين الدخول • {sym}</b>"
        elif p_val > 0 or (r_mult or 0) > 0 or "TP" in st_up:
            title = f"✅ <b>تحقق ربح • {sym}</b>"
        elif p_val < 0 or (r_mult or 0) < 0 or "SL" in st_up or "LOSS" in st_up:
            title = f"🔒 <b>إغلاق الصفقة • {sym}</b>"
        else:
            title = f"📌 <b>تحديث الصفقة • {sym}</b>"

        s_ar = "شراء 🟢" if side == "BUY" else ("بيع 🔴" if side == "SELL" else sym)
        s_en = "BUY 🟢" if side == "BUY" else ("SELL 🔴" if side == "SELL" else sym)
        ar = [f"• الاتجاه: <b>{s_ar}</b>"]
        en = [f"• Action: <b>{s_en}</b>"]
        if entry:
            px_s = FUSION.fmt_px(entry, sym)
            ar.append(f"• السعر: <code>{px_s}</code>")
            en.append(f"• Price: <code>{px_s}</code>")
        if pips is not None:
            ar.append(f"• النتيجة: <code>{p_val:+.0f} pips</code>")
            en.append(f"• Result: <code>{p_val:+.0f} pips</code>")

        text = (
            f"{title}\n\n"
            f"<blockquote>" + "\n".join(ar) + "</blockquote>\n\n"
            f"<blockquote>" + "\n".join(en) + "</blockquote>\n\n"
            f"{footer}"
        )
        return text, False

    # 2) صفقة جديدة (صغيرة ومرتبة: الدخول + التعزيز + الستوب + الأهداف + الحقوق فقط)
    if side in ("BUY", "SELL") and entry and sl:
        is_buy = side == "BUY"
        tag = " <i>(تجريبية)</i>" if ev.get("is_test") else (" <i>(تدريبية)</i>" if ev.get("is_training") else "")
        title = f"🟢 <b>BUY • {sym}</b>{tag}" if is_buy else f"🔴 <b>SELL • {sym}</b>{tag}"

        if reentry is None:
            reentry = (entry + sl) / 2.0

        ex = FUSION.build_exit_plan(side, entry, sl, sym)
        tp1_u = tp1 or (ex["tp1"] if ex.get("ok") else None)
        tp2_u = tp2 or (ex["tp2"] if ex.get("ok") else None)
        tp3_u = tp3 or (ex["tp3"] if ex.get("ok") else None)

        ar = [
            f"• الدخول: <code>{FUSION.fmt_px(entry, sym)}</code>",
            f"• التعزيز: <code>{FUSION.fmt_px(reentry, sym)}</code>",
            f"• الستوب: <code>{FUSION.fmt_px(sl, sym)}</code>",
        ]
        en = [
            f"• Entry: <code>{FUSION.fmt_px(entry, sym)}</code>",
            f"• Add: <code>{FUSION.fmt_px(reentry, sym)}</code>",
            f"• SL: <code>{FUSION.fmt_px(sl, sym)}</code>",
        ]
        for idx, tpv in enumerate((tp1_u, tp2_u, tp3_u), 1):
            if tpv:
                ts = FUSION.fmt_px(tpv, sym)
                ar.append(f"• هدف {idx}: <code>{ts}</code>")
                en.append(f"• TP {idx}: <code>{ts}</code>")

        text = (
            f"{title}\n\n"
            f"<blockquote>" + "\n".join(ar) + "</blockquote>\n\n"
            f"<blockquote>" + "\n".join(en) + "</blockquote>\n\n"
            f"{footer}"
        )
        return text, True

    return None, False
# [APEX_CLEAN_CARD_END]

# [APEX_V29_PRO_START]
import apex_channels_reports as CHM

_PENDING_INVITE_SLOT = {}
_V29_SCHED_STARTED = False
_V29_ORIG_CHANNEL_ID = ""

def _send_to_channel(cfg: dict, text: str, reply_to=None):
    cid = (cfg.get("chat_id") or "").strip()
    if not cid:
        return {"ok": False, "error": "NO_CHANNEL_SET"}
    p = {
        "chat_id": cid,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if cfg.get("protect_content"):
        p["protect_content"] = True
    if cfg.get("silent_mode"):
        p["disable_notification"] = True
    if reply_to:
        p["reply_to_message_id"] = int(reply_to)
    return pro_tg_api("sendMessage", p, timeout=22, retries=3)


def signal_inline_keyboard():
    return None


def build_pro_signal_card(ev: dict, cfg: dict = None):
    return CHM.format_signal_for_channel(ev, cfg or CHM.get_channel_cfg("public"), FUSION)


def is_channel_enabled() -> bool:
    return bool(CHM.get_channel_cfg("public").get("enabled", True))


def set_channel_enabled(enabled: bool):
    CHM.update_channel_cfg("public", enabled=bool(enabled))
    val = "1" if enabled else "0"
    set_setting("channel_enabled", val)
    acl = STATE.get("acl")
    if acl and hasattr(acl, "set_setting"):
        try:
            acl.set_setting("channel_enabled", val)
        except Exception:
            pass


def dispatch_signal_card(ev: dict, to_channel: bool = True, to_vips: bool = True, already_sent: set = None, only_slot: str = "") -> dict:
    already_sent = already_sent if already_sent is not None else set()
    tuid = _tuid_of(ev) or f"sig_{int(time.time())}"
    pub_ok, vip_ch_ok, vip_usr_sent = False, False, 0

    slots_to_run = [only_slot] if only_slot in ("public", "vip") else (["public", "vip"] if to_channel else [])
    for slot in slots_to_run:
        cfg = CHM.get_channel_cfg(slot)
        cid = (cfg.get("chat_id") or "").strip()
        if not cid or not cfg.get("enabled", True):
            continue
        ck = f"slot:{slot}"
        if ck in already_sent or cid.lower() in already_sent:
            continue
        card_html, is_open = CHM.format_signal_for_channel(ev, cfg, FUSION)
        if not card_html:
            continue
        rep = get_signal_msg(tuid, cid) if not is_open else None
        r = _send_to_channel(cfg, card_html, reply_to=rep)
        if r.get("ok"):
            already_sent.add(ck)
            already_sent.add(cid.lower())
            mid = (r.get("result") or {}).get("message_id")
            if is_open and mid:
                save_signal_msg(tuid, cid, mid)
                CHM.save_last_published(slot, tuid, cid, mid, ev)
            if slot == "public":
                pub_ok = True
            else:
                vip_ch_ok = True

    if to_vips and not only_slot:
        vip_cfg = CHM.get_channel_cfg("vip")
        if not vip_cfg.get("chat_id"):
            vip_cfg = CHM.get_channel_cfg("public")
        card_html, is_open = CHM.format_signal_for_channel(ev, vip_cfg, FUSION)
        if card_html:
            allow_owner_dm = (get_setting("private_signals", "0") == "1")
            owner_set = set() if allow_owner_dm else get_owner_ids()
            recipients = [u for u in list_active_vip_ids() if u not in owner_set]
            if allow_owner_dm:
                recipients = list(dict.fromkeys(recipients + list(get_owner_ids())))
            for uid in recipients:
                uk = str(uid)
                if uk in already_sent or is_banned(uid):
                    continue
                rep = get_signal_msg(tuid, uk) if not is_open else None
                r = _send_html(uid, card_html, reply_to=rep)
                if r.get("ok"):
                    vip_usr_sent += 1
                    already_sent.add(uk)
                    mid = (r.get("result") or {}).get("message_id")
                    if is_open and mid:
                        save_signal_msg(tuid, uk, mid)
                time.sleep(0.05)

    return {"ok": True, "ch_ok": pub_ok, "vip_ch_ok": vip_ch_ok, "vip_sent": vip_usr_sent}


def publish_period_report(period: str = "daily", target: str = "both") -> dict:
    sync_engine_log()
    slots = ["public", "vip"] if target == "both" else ([target] if target in ("public", "vip") else [])
    res = {"public": False, "vip": False, "errors": []}
    for slot in slots:
        cfg = CHM.get_channel_cfg(slot)
        cid = (cfg.get("chat_id") or "").strip()
        if not cid:
            res["errors"].append(f"{slot}: غير مربوطة")
            continue
        txt = CHM.build_period_report_text(period, cfg)
        r = _send_to_channel(cfg, txt)
        if r.get("ok"):
            res[slot] = True
        else:
            res["errors"].append(f"{slot}: {r.get('description') or r.get('error')}")
    return res


def _verify_and_save_channel(slot: str, chat_id: str, invite_link: str = "", fallback_title: str = "") -> tuple:
    r = pro_tg_api("getChat", {"chat_id": chat_id}, timeout=12, retries=2)
    if not r.get("ok"):
        desc = r.get("description") or r.get("error") or "تعذر الوصول للقناة"
        return False, f"تعذر ربط القناة ({desc}). تأكد أن البوت مضاف <b>أدمن</b> داخل القناة."
    ch = r.get("result") or {}
    real_id = str(ch.get("id") or chat_id)
    un = (ch.get("username") or "").strip()
    title = (ch.get("title") or fallback_title or real_id).strip()
    save_id = f"@{un}" if un else real_id
    inv = invite_link or (f"https://t.me/{un}" if un else (ch.get("invite_link") or ""))

    tok = STATE.get("token", "")
    bot_id = tok.split(":")[0] if ":" in tok else ""
    perm_warn = ""
    if bot_id:
        rm = pro_tg_api("getChatMember", {"chat_id": save_id, "user_id": int(bot_id)}, timeout=10, retries=1)
        if rm.get("ok"):
            mr = rm.get("result") or {}
            st = mr.get("status", "")
            if st not in ("administrator", "creator"):
                return False, f"البوت موجود في <b>{html.escape(title)}</b> لكنه ليس أدمن. ارفعه أدمن بصلاحية نشر الرسائل وأعد المحاولة."
            if mr.get("can_post_messages") is False:
                perm_warn = " (⚠️ فعّل صلاحية نشر الرسائل للبوت)"

    CHM.update_channel_cfg(slot, chat_id=save_id, title=title, invite_link=inv, enabled=True)
    CHM.record_discovered_chat(real_id, title=title, username=un, chat_type=ch.get("type", "channel"))
    if slot == "public":
        STATE["channel_id"] = save_id
    return True, f"تم ربط <b>{html.escape(title)}</b> (<code>{html.escape(save_id)}</code>) بنجاح ✅{perm_warn}"


def view_channels_center(notice: str = ""):
    pub = CHM.get_channel_cfg("public")
    vip = CHM.get_channel_cfg("vip")
    disc = CHM.list_discovered_chats(6)

    pub_id = pub["chat_id"] or "غير مربوطة"
    vip_id = vip["chat_id"] or "غير مربوطة بعد"
    vip_ttl = vip["title"] if vip["chat_id"] else "—"
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""

    txt = (
        f"📢 <b>مركز إدارة القنوات (العامة + VIP) — {BRAND_NAME}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"🌐 <b>القناة العامة:</b> <code>{html.escape(pub_id)}</code>\n"
        f"   • الصفقات: {'🟢' if pub['enabled'] else '🔴'} | التقارير: {'🟢' if pub['reports_enabled'] else '🔴'} | معرفي: {'🟢' if pub['show_dev'] else '🔴'} | إنجليزي: {'🟢' if pub['show_en'] else '🔴'}\n\n"
        f"💎 <b>قناة VIP الخاصة:</b> <b>{html.escape(vip_ttl)}</b> (<code>{html.escape(vip_id)}</code>)\n"
        f"   • الصفقات: {'🟢' if vip['enabled'] else '🔴'} | التقارير: {'🟢' if vip['reports_enabled'] else '🔴'} | معرفي: {'🟢' if vip['show_dev'] else '🔴'} | حماية النسخ: {'🛡️' if vip['protect_content'] else '🔓'}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>يقبل أي قناة عامة أو خاصة عبر: @المعرف، رابط القناة، رابط رسالة t.me/c/، الآيدي -100، أو توجيه رسالة منها!</i>"
    )
    rows = [
        [
            {"text": "🌐 إعدادات القناة العامة", "callback_data": "apexui:chcfg:public"},
            {"text": "💎 إعدادات قناة VIP", "callback_data": "apexui:chcfg:vip"},
        ],
        [
            {"text": "➕ ربط / تغيير قناة VIP", "callback_data": "apexui:ask:set_ch_vip"},
            {"text": "🔄 تغيير القناة العامة", "callback_data": "apexui:ask:set_ch_public"},
        ],
        [{"text": "⚡ تحديث / حذف آخر صفقة منشورة", "callback_data": "apexui:lastsig"}],
        [{"text": "📊 مركز التقارير (يومي/أسبوعي/شهري)", "callback_data": "apexui:rep:daily"}],
    ]
    unlinked = [d for d in disc if d["chat_id"] not in (pub["chat_id"], vip["chat_id"]) and (f"@{d['username']}" if d["username"] else "") not in (pub["chat_id"], vip["chat_id"])]
    if unlinked:
        d0 = unlinked[0]
        rows.append([{"text": f"⚡ ربط فوري كـ VIP: {d0['title'][:24]}", "callback_data": f"apexui:binddisc:vip:{d0['chat_id']}"}])
    rows.append([{"text": "👑 لوحة الإدارة", "callback_data": "apexui:admin"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return txt, {"inline_keyboard": rows}


def view_channel_settings(slot: str, notice: str = ""):
    slot = "vip" if slot == "vip" else "public"
    cfg = CHM.get_channel_cfg(slot)
    hdr = "💎 إعدادات قناة VIP الخاصة" if slot == "vip" else "🌐 إعدادات القناة العامة"
    cid = cfg["chat_id"] or "غير مربوطة"
    dev_show = (cfg.get("dev_handle") or DEV_HANDLE) if cfg["show_dev"] else "مخفي 🔴"
    cf_show = cfg["custom_footer"] if cfg["custom_footer"] else "لا يوجد"
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""

    txt = (
        f"⚙️ <b>{hdr}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"📌 <b>القناة:</b> <b>{html.escape(cfg['title'] or cid)}</b> (<code>{html.escape(cid)}</code>)\n"
        f"📡 <b>بث الصفقات:</b> {'🟢 مفعّل' if cfg['enabled'] else '🔴 معطّل'}  •  📊 <b>التقارير:</b> {'🟢 مفعّل' if cfg['reports_enabled'] else '🔴 معطّل'}\n"
        f"👨‍💻 <b>معرف المبرمج:</b> <code>{html.escape(dev_show)}</code>  •  📢 <b>معرف القناة:</b> {'🟢 ظاهر' if cfg['show_channel'] else '🔴 مخفي'}\n"
        f"➕ <b>التعزيز:</b> {'🟢 ظاهر' if cfg['show_reentry'] else '🔴 مخفي'}  •  🌐 <b>الإنجليزي:</b> {'🟢 ظاهر' if cfg['show_en'] else '🔴 مخفي'}  •  🎯 <b>الأهداف:</b> <code>{cfg['tp_count']}</code>\n"
        f"🛡️ <b>منع النسخ والتحويل:</b> {'🟢 مفعّل' if cfg['protect_content'] else '🔓 متوقف'}  •  🔕 <b>صامت:</b> {'🟢' if cfg['silent_mode'] else '🔴'}\n"
        f"📝 <b>تذييل مخصص:</b> <code>{html.escape(cf_show[:60])}</code>"
    )
    rows = [
        [
            {"text": f"📡 الصفقات: {'🟢' if cfg['enabled'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:enabled"},
            {"text": f"📊 التقارير: {'🟢' if cfg['reports_enabled'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:reports_enabled"},
        ],
        [
            {"text": f"👨‍💻 معرفي: {'🟢' if cfg['show_dev'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:show_dev"},
            {"text": f"📢 معرف القناة: {'🟢' if cfg['show_channel'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:show_channel"},
        ],
        [
            {"text": f"➕ التعزيز: {'🟢' if cfg['show_reentry'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:show_reentry"},
            {"text": f"🌐 الإنجليزي: {'🟢' if cfg['show_en'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:show_en"},
        ],
        [
            {"text": f"🎯 الأهداف: {cfg['tp_count']}", "callback_data": f"apexui:chtog:{slot}:tp_count"},
            {"text": f"🛡️ منع النسخ: {'🟢' if cfg['protect_content'] else '🔓'}", "callback_data": f"apexui:chtog:{slot}:protect_content"},
            {"text": f"🔕 صامت: {'🟢' if cfg['silent_mode'] else '🔴'}", "callback_data": f"apexui:chtog:{slot}:silent_mode"},
        ],
        [
            {"text": "✏️ تخصيص معرفي", "callback_data": f"apexui:ask:ch_dev_{slot}"},
            {"text": "📝 تذييل مخصص", "callback_data": f"apexui:ask:ch_ftr_{slot}"},
        ],
        [
            {"text": "🧪 فحص صفقة هنا", "callback_data": f"apexui:chtest:{slot}"},
            {"text": "🔄 تغيير القناة", "callback_data": f"apexui:ask:set_ch_{slot}"},
        ],
    ]
    if slot == "vip" and cfg["chat_id"]:
        rows.append([
            {"text": "🔗 رابط دعوة VIP لمرة واحدة", "callback_data": "apexui:vip_inv"},
            {"text": "🗑️ فصل قناة VIP", "callback_data": "apexui:chclear:vip"},
        ])
    rows.append([{"text": "🔙 مركز القنوات", "callback_data": "apexui:channels"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}])
    return txt, {"inline_keyboard": rows}


def _rep_dest_label(dest: str) -> str:
    return {
        "vip": "💎 القناة الخاصة (VIP) فقط",
        "public": "🌐 القناة العامة فقط",
        "both": "🚀 القناتين (العامة + VIP)",
    }.get(dest, "🚀 القناتين (العامة + VIP)")


def view_reports_center(period: str = "daily", uid: int = 0, uname: str = "", notice: str = ""):
    sync_engine_log()
    period = period if period in ("daily", "weekly", "monthly") else "daily"
    pub_cfg = CHM.get_channel_cfg("public")
    vip_cfg = CHM.get_channel_cfg("vip")
    cur_dest = get_setting(f"rep_dest_{period}", "both")
    prev_cfg = vip_cfg if (cur_dest == "vip" and vip_cfg.get("chat_id")) else pub_cfg
    rep_txt = CHM.build_period_report_text(period, prev_cfg)

    all_auto = get_setting("reports_master", "1") == "1"
    p_meta = [
        ("daily", "📅 التقرير اليومي", get_setting("daily_auto", "1") == "1" and all_auto, get_setting("rep_dest_daily", "both")),
        ("weekly", "📆 التقرير الأسبوعي", get_setting("weekly_auto", "1") == "1" and all_auto, get_setting("rep_dest_weekly", "both")),
        ("monthly", "🗓️ التقرير الشهري", get_setting("monthly_auto", "1") == "1" and all_auto, get_setting("rep_dest_monthly", "both")),
    ]
    cur_on = get_setting(f"{period}_auto", "1") == "1" and all_auto
    per_ar = {"daily": "اليومي", "weekly": "الأسبوعي", "monthly": "الشهري"}[period]
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""

    sched_lines = [
        f"• <b>{lbl}:</b> {'🟢 مفعّل' if on else '⏸️ متوقف'} ← <b>{_rep_dest_label(dst)}</b>"
        for _, lbl, on, dst in p_meta
    ]
    vip_warn = ""
    if not vip_cfg.get("chat_id") and any(d in ("vip", "both") for _, _, _, d in p_meta):
        vip_warn = "\n⚠️ <i>ملاحظة: قناة VIP غير مربوطة بعد — اربطها من إدارة القنوات.</i>"

    txt = (
        f"{rep_txt}\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        "⚙️ <b>وجهة وجدول التقارير التلقائية:</b>\n"
        + "\n".join(sched_lines)
        + vip_warn
    )

    rows = [
        [
            {"text": ("✅ 📅 " if period == "daily" else "📅 ") + "اليومي", "callback_data": "apexui:rep:daily"},
            {"text": ("✅ 📆 " if period == "weekly" else "📆 ") + "الأسبوعي", "callback_data": "apexui:rep:weekly"},
            {"text": ("✅ 🗓️ " if period == "monthly" else "🗓️ ") + "شهري", "callback_data": "apexui:rep:monthly"},
        ]
    ]
    if is_admin(uid, uname):
        rows.extend([
            [
                {"text": ("✅ " if cur_dest == "vip" else "") + f"💎 {per_ar}: الخاصة فقط", "callback_data": f"apexui:repdest:{period}:vip"},
                {"text": ("✅ " if cur_dest == "public" else "") + f"🌐 {per_ar}: العامة فقط", "callback_data": f"apexui:repdest:{period}:public"},
            ],
            [
                {"text": ("✅ " if cur_dest == "both" else "") + f"🚀 {per_ar}: القناتين معاً", "callback_data": f"apexui:repdest:{period}:both"},
                {"text": f"🤖 تلقائي {per_ar}: {'🟢 مفعّل' if cur_on else '⏸️ متوقف'}", "callback_data": f"apexui:reptog:{period}_auto:{period}"},
            ],
            [
                {"text": "💎 الكل للخاصة فقط", "callback_data": "apexui:repdest_all:vip"},
                {"text": "🌐 الكل للعامة فقط", "callback_data": "apexui:repdest_all:public"},
                {"text": "🚀 الكل للاثنتين", "callback_data": "apexui:repdest_all:both"},
            ],
            [
                {"text": f"📤 نشر {per_ar} الآن ({_rep_dest_label(cur_dest).split('(')[0].strip()})", "callback_data": f"apexui:pubrep:{period}:{cur_dest}"},
            ],
        ])
        if not vip_cfg.get("chat_id"):
            rows.append([{"text": "➕ ربط قناة VIP الخاصة الآن", "callback_data": "apexui:ask:set_ch_vip"}])
    rows.append([
        {"text": "📢 إدارة القنوات", "callback_data": "apexui:channels"},
        {"text": "🔄 تحديث", "callback_data": f"apexui:rep:{period}"},
        {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
    ])
    return txt, {"inline_keyboard": rows}


def view_last_signal_ctrl(notice: str = ""):
    lp = CHM.get_last_published()
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    lines = ["⚡ <b>التحكم الفوري بآخر صفقة منشورة بالقنوات</b>", "━━━━━━━━━━━━━━━━━━━━"]
    if note_b:
        lines.append(note_b)
    if not lp:
        lines.append("<i>لم يتم نشر أي صفقة بعد منذ التشغيل.</i>")
    else:
        for sl, nm in (("public", "🌐 القناة العامة"), ("vip", "💎 قناة VIP")):
            it = lp.get(sl)
            if it:
                ev = it.get("ev") or {}
                lines.append(f"• {nm}: <b>{ev.get('side','')} {ev.get('symbol','')}</b> @ <code>{ev.get('entry','')}</code> (<code>{it.get('ts','')}</code>)")
    lines.append("\n👇 <i>اضغط لإرسال رد فوري (Reply) على نفس الصفقة بالقناتين أو حذفها:</i>")
    kb = {"inline_keyboard": [
        [
            {"text": "✅ ضرب هدف 1", "callback_data": "apexui:qrep:TP1"},
            {"text": "✅ ضرب هدف 2", "callback_data": "apexui:qrep:TP2"},
            {"text": "🏆 ضرب هدف 3", "callback_data": "apexui:qrep:TP3"},
        ],
        [
            {"text": "🛡️ تأمين الدخول (BE)", "callback_data": "apexui:qrep:BE"},
            {"text": "🔒 إغلاق الصفقة", "callback_data": "apexui:qrep:CLOSE"},
        ],
        [{"text": "🗑️ حذف آخر صفقة من القنوات", "callback_data": "apexui:dellast"}],
        [{"text": "🔙 مركز القنوات", "callback_data": "apexui:channels"}, {"text": "🏠 الرئيسية", "callback_data": "apexui:home"}],
    ]}
    return "\n".join(lines), kb


_v28_view_home = view_home
def view_home(uid: int, username: str = "", first_name: str = ""):
    txt, kb = _v28_view_home(uid, username, first_name)
    vip_cfg = CHM.get_channel_cfg("vip")
    if vip_cfg.get("chat_id"):
        txt = txt.replace(
            "━━━━━━━━━━━━━━━━━━━━\n👇",
            f"💎 <b>قناة VIP:</b> <b>{html.escape(vip_cfg['title'][:22])}</b> ({'🟢' if vip_cfg['enabled'] else '⏸️'})\n━━━━━━━━━━━━━━━━━━━━\n👇",
            1,
        )
    rows = kb.get("inline_keyboard") or []
    for r in rows:
        for b in r:
            if b.get("callback_data") == "apexui:daily":
                b["text"] = "📊 التقارير (يومي/أسبوعي/شهري)"
                b["callback_data"] = "apexui:rep:daily"
    if is_admin(uid, username):
        rows.insert(0, [
            {"text": "📢 إدارة القنوات (العامة + VIP)", "callback_data": "apexui:channels"},
            {"text": "⚡ تحديث آخر صفقة", "callback_data": "apexui:lastsig"},
        ])
    return txt, {"inline_keyboard": rows}


_v28_is_pro_update = _is_pro_update
def _is_pro_update(u: dict) -> bool:
    if isinstance(u, dict) and (u.get("my_chat_member") or u.get("channel_post")):
        return True
    return _v28_is_pro_update(u)


_v28_safe_handle_ui = _safe_handle_ui
def _safe_handle_ui(u: dict):
    try:
        mcm = u.get("my_chat_member")
        if isinstance(mcm, dict):
            ch = mcm.get("chat") or {}
            ncm = mcm.get("new_chat_member") or {}
            if ch.get("id") and ch.get("type") in ("channel", "supergroup"):
                cid_s = str(ch["id"])
                title = ch.get("title") or cid_s
                un = ch.get("username") or ""
                CHM.record_discovered_chat(cid_s, title=title, username=un, chat_type=ch.get("type", "channel"))
                if ncm.get("status") in ("administrator", "creator"):
                    auto_slot = next((sl for sl in ("vip", "public") if _PENDING_INVITE_SLOT.get(sl)), "")
                    if auto_slot:
                        inv = _PENDING_INVITE_SLOT.pop(auto_slot, "")
                        ok, msg_s = _verify_and_save_channel(auto_slot, cid_s, invite_link=inv, fallback_title=title)
                        for oid in get_owner_ids():
                            _send_html(oid, f"⚡ <b>ربط تلقائي للقناة ({'VIP' if auto_slot=='vip' else 'العامة'}):</b>\n{msg_s}",
                                       {"inline_keyboard": [[{"text": "⚙️ إعدادات القناة", "callback_data": f"apexui:chcfg:{auto_slot}"}]]})
                    else:
                        for oid in get_owner_ids():
                            _send_html(
                                oid,
                                f"🆕 <b>تمت إضافة البوت كأدمن في قناة جديدة!</b>\n"
                                f"📌 <b>الاسم:</b> {html.escape(title)}\n🆔 <b>الآيدي:</b> <code>{cid_s}</code>\n\nاختر تعيينها بضغطة زر:",
                                {"inline_keyboard": [[
                                    {"text": "💎 تعيينها قناة VIP", "callback_data": f"apexui:binddisc:vip:{cid_s}"},
                                    {"text": "🌐 تعيينها العامة", "callback_data": f"apexui:binddisc:public:{cid_s}"},
                                ]]},
                            )
            return

        cpost = u.get("channel_post")
        if isinstance(cpost, dict):
            ch = cpost.get("chat") or {}
            if ch.get("id"):
                CHM.record_discovered_chat(str(ch["id"]), title=ch.get("title") or "", username=ch.get("username") or "", chat_type="channel")
            return

        cb = u.get("callback_query")
        if isinstance(cb, dict):
            data = str(cb.get("data", ""))
            frm = cb.get("from") or {}
            uid, uname, fname = int(frm.get("id", 0)), (frm.get("username") or ""), (frm.get("first_name") or "")
            msg_obj = cb.get("message") or {}
            cid, mid, cb_id = int((msg_obj.get("chat") or {}).get("id", uid)), msg_obj.get("message_id"), cb.get("id")

            if data == "apexui:channels" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_channels_center()
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:chcfg:") and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_channel_settings(data.split(":")[2])
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:chtog:") and is_admin(uid, uname):
                _, _, slot, flag = data.split(":")
                CHM.toggle_channel_flag(slot, flag)
                if slot == "public" and flag == "enabled":
                    set_channel_enabled(CHM.get_channel_cfg("public")["enabled"])
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم التحديث"})
                t, kb = view_channel_settings(slot, "تم حفظ الإعداد ✅")
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:binddisc:") and is_admin(uid, uname):
                _, _, slot, target_cid = data.split(":", 3)
                inv = _PENDING_INVITE_SLOT.pop(slot, "")
                ok, msg_s = _verify_and_save_channel(slot, target_cid, invite_link=inv)
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم الربط!" if ok else "❌ تعذر", "show_alert": not ok})
                t, kb = view_channel_settings(slot, re.sub(r"<[^>]+>", "", msg_s))
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:chtest:") and is_admin(uid, uname):
                slot = data.split(":")[2]
                cfg = CHM.get_channel_cfg(slot)
                if not cfg.get("chat_id"):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ اربط القناة أولاً!", "show_alert": True})
                    return
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🧪 جارٍ إرسال صفقة فحص..."})
                px = FUSION.fetch_last_price("XAUUSD") or 3725.50
                sample = {"type": "TRADE_OPEN", "symbol": "XAUUSD", "side": "BUY", "trade_id": f"TST{int(time.time())%1000}",
                          "entry": px, "sl": px - 7.5, "tp1": px + 7.5, "tp2": px + 15.0, "tp3": px + 24.0, "is_test": True}
                res = dispatch_signal_card(sample, to_channel=True, to_vips=False, only_slot=slot)
                ok = res["ch_ok"] if slot == "public" else res["vip_ch_ok"]
                t, kb = view_channel_settings(slot, "أُرسلت صفقة الفحص للقناة ✅" if ok else "فشل الإرسال — تأكد أن البوت أدمن ومفعّل البث ❌")
                _edit_or_send(cid, mid, t, kb); return

            if data == "apexui:vip_inv" and is_admin(uid, uname):
                vcfg = CHM.get_channel_cfg("vip")
                if not vcfg.get("chat_id"):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ اربط قناة VIP أولاً", "show_alert": True}); return
                r = pro_tg_api("createChatInviteLink", {"chat_id": vcfg["chat_id"], "member_limit": 1, "name": f"VIP_{int(time.time())%10000}"}, timeout=12, retries=2)
                if r.get("ok"):
                    lnk = (r.get("result") or {}).get("invite_link", "")
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔗 تم توليد رابط الدعوة!"})
                    _send_html(cid, f"🔗 <b>رابط دخول خاص لقناة VIP (صالح لشخص واحد فقط):</b>\n\n<code>{html.escape(lnk)}</code>")
                else:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "❌ فعّل صلاحية (دعوة المستخدمين) للبوت بالقناة", "show_alert": True})
                return

            if data.startswith("apexui:chclear:") and is_admin(uid, uname):
                if data.split(":")[2] == "vip":
                    CHM.update_channel_cfg("vip", chat_id="", title="قناة VIP الخاصة", invite_link="")
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🗑️ تم فصل قناة VIP"})
                    t, kb = view_channels_center("تم فصل قناة VIP الخاصة ✅")
                    _edit_or_send(cid, mid, t, kb)
                return

            if data.startswith("apexui:rep:"):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_reports_center(data.split(":")[2], uid, uname)
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:pubrep:") and is_admin(uid, uname):
                _, _, period, target = data.split(":")
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "📢 جارٍ نشر التقرير..."})
                res = publish_period_report(period, target)
                st_txt = f"النشر: العامة={'✅' if res['public'] else '—'} | VIP={'✅' if res['vip'] else '—'}"
                if res["errors"]:
                    st_txt += " | " + res["errors"][0][:45]
                t, kb = view_reports_center(period, uid, uname, st_txt)
                _edit_or_send(cid, mid, t, kb); return

            # [V43_2_NATIVE_DECOUPLE]
            if data.startswith("apexui:chtest:"):
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 للمطور والإدارة فقط.", "show_alert": True})
                    return
                _v43_handle_chtest_independent(data, cb_id)
                return
            if data.startswith("apexui:pubset:"):
                _v43_mark_pubset(data)
            elif data.startswith("apexui:") and ("public" in data or "vip" in data) and ("v42sl" not in data) and ("chtest" not in data):
                _v43_mark_ch_edit(data)

            # [V42_NATIVE_SL_TOGGLE]
            if data.startswith("apexui:v42sl:tog:"):
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 للمطور والإدارة فقط.", "show_alert": True})
                    return
                try:
                    import apex_v42_channel_clean as _v42u
                    slot42 = data.split(":")[-1]
                    hid42 = _v42u.toggle_sl_hidden(slot42)
                    toast42 = "⛔️ تم إخفاء تحديثات الستوب من القناة 🔴" if hid42 else "⛔️ تم تفعيل تحديثات الستوب في القناة 🟢"
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": toast42[:180]})
                    if slot42 in ("public", "vip") and callable(globals().get("view_channel_cfg")):
                        t42, kb42 = view_channel_cfg(slot42)
                    else:
                        t42, kb42 = view_publish_control(toast42)
                    _edit_or_send(cid, mid, t42, kb42)
                except Exception as _e42:
                    print(f"[V42_SL_UI_ERR] {_e42}", flush=True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚠️ خطأ: {_e42}"[:180], "show_alert": True})
                return

            # [V40_NATIVE_ALERTS_UI]
            if data == "apexui:v40alerts" or data.startswith("apexui:v40alerts:") or data.startswith("apexui:v40addadm:"):
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 هذه الصلاحية للمطور فقط.", "show_alert": True})
                    return
                try:
                    import apex_v40_alerts as _v40u
                    if data.startswith("apexui:v40addadm:"):
                        if not _v39_is_owner(uid, uname):
                            pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 للمطور فقط.", "show_alert": True}); return
                        tid40 = int(data.split(":")[-1])
                        msg40 = _v39_add_admin(tid40)
                        pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم رفعه أدمن بنجاح"})
                        t, kb = view_admins_v39(msg40)
                        _edit_or_send(cid, mid, t, kb); return
                    notice40 = ""
                    if data.startswith("apexui:v40alerts:tog:"):
                        k40 = data.split(":")[-1]
                        st40 = _v40u.toggle_alert(k40)
                        notice40 = "تم تفعيل التنبيه 🟢" if st40 else "تم إيقاف التنبيه ⏸️"
                    elif data == "apexui:v40alerts:all_on":
                        _v40u.set_all_alerts(True); notice40 = 'تم تفعيل جميع تنبيهات الخاص المهمة 🟢'
                    elif data == "apexui:v40alerts:all_off":
                        _v40u.set_all_alerts(False); notice40 = 'تم إيقاف تنبيهات الخاص مؤقتاً ⏸️'
                    elif data == "apexui:v40alerts:pulse_now":
                        _v40_raw_tg_send('sendMessage', {'chat_id': cid, 'text': _v40u.build_4h_pulse_text(), 'parse_mode': 'HTML'})
                        notice40 = 'تم إرسال الملخص الحي الآن ✅'
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": notice40[:180]} if notice40 else {"callback_query_id": cb_id})
                    t, kb = _v40u.render_v40_alerts_center(notice40)
                    _edit_or_send(cid, mid, t, kb)
                except Exception as _e40:
                    print(f"[V40_ALERTS_UI_ERR] {_e40}", flush=True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚠️ خطأ: {_e40}"[:180], "show_alert": True})
                return

            # [V39_NATIVE_ADMINS]
            if data == "apexui:admins_v39" or data.startswith("apexui:admins_v39:"):
                try:
                    t, kb, toast = _v39_handle_admin_callback(data, uid, uname)
                    if t is None:
                        pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": toast[:180], "show_alert": True})
                    else:
                        pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": toast[:180]} if toast else {"callback_query_id": cb_id})
                        _edit_or_send(cid, mid, t, kb)
                except Exception as _e39:
                    print(f"[V39_ADMINS_ERR] {_e39}", flush=True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚠️ خطأ: {_e39}"[:180], "show_alert": True})
                return

            # [V38_NATIVE_OMEGA]
            if data == "apexui:omega" or data.startswith("apexui:omega:"):
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 هذه الصلاحية للمطور والإدارة فقط.", "show_alert": True})
                    return
                try:
                    import apex_omega_core as _om38
                    t, kb, toast = _om38.handle_omega_callback(data)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": toast[:180]} if toast else {"callback_query_id": cb_id})
                    _edit_or_send(cid, mid, t, kb)
                except Exception as _e38:
                    print(f"[V38_OMEGA_UI_ERR] {_e38}", flush=True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚠️ خطأ: {_e38}"[:180], "show_alert": True})
                return

            # [V37_NATIVE_PUBCTRL]
            if data == "apexui:pubctrl" or data.startswith("apexui:pubset:"):
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 هذه الصلاحية للمطور والإدارة فقط.", "show_alert": True})
                    return
                try:
                    notice = ""
                    if data.startswith("apexui:pubset:"):
                        notice = _v37_apply_pub_action(data.split(":", 2)[2])
                        pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": notice[:180]})
                    else:
                        pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                    t, kb = view_publish_control(notice)
                    _edit_or_send(cid, mid, t, kb)
                except Exception as _e37:
                    print(f"[V37_PUBCTRL_ERR] {_e37}", flush=True)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"⚠️ خطأ: {_e37}"[:180], "show_alert": True})
                return

            if data.startswith("apexui:repdest:") and is_admin(uid, uname):
                _, _, period, dest = data.split(":")
                if period in ("daily", "weekly", "monthly") and dest in ("vip", "public", "both"):
                    set_setting(f"rep_dest_{period}", dest)
                    set_setting(f"{period}_auto", "1")
                    set_setting("reports_master", "1")
                    all_d = [get_setting(f"rep_dest_{p}", "both") for p in ("daily", "weekly", "monthly")]
                    CHM.update_channel_cfg("public", reports_enabled=any(x in ("public", "both") for x in all_d))
                    CHM.update_channel_cfg("vip", reports_enabled=any(x in ("vip", "both") for x in all_d))
                    per_ar = {"daily": "اليومي", "weekly": "الأسبوعي", "monthly": "الشهري"}[period]
                    lbl = _rep_dest_label(dest)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"✅ {per_ar}: {lbl}"})
                    t, kb = view_reports_center(period, uid, uname, f"تم ضبط التقرير {per_ar} ← {lbl} ✅")
                    _edit_or_send(cid, mid, t, kb)
                return

            if data.startswith("apexui:repdest_all:") and is_admin(uid, uname):
                dest = data.split(":")[2]
                if dest in ("vip", "public", "both"):
                    for p_k in ("daily", "weekly", "monthly"):
                        set_setting(f"rep_dest_{p_k}", dest)
                        set_setting(f"{p_k}_auto", "1")
                    set_setting("reports_master", "1")
                    CHM.update_channel_cfg("public", reports_enabled=(dest in ("public", "both")))
                    CHM.update_channel_cfg("vip", reports_enabled=(dest in ("vip", "both")))
                    lbl = _rep_dest_label(dest)
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"✅ الكل: {lbl}"})
                    t, kb = view_reports_center("daily", uid, uname, f"تم ضبط جميع التقارير (يومي/أسبوعي/شهري) ← {lbl} ✅")
                    _edit_or_send(cid, mid, t, kb)
                return

            if data.startswith("apexui:reptog:") and is_admin(uid, uname):
                _, _, key, period = data.split(":")
                nv = "0" if get_setting(key, "1") == "1" else "1"
                set_setting(key, nv)
                if nv == "1":
                    set_setting("reports_master", "1")
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "✅ تم التحديث"})
                t, kb = view_reports_center(period, uid, uname, "تم تحديث حالة النشر التلقائي ✅")
                _edit_or_send(cid, mid, t, kb); return

            if data == "apexui:lastsig" and is_admin(uid, uname):
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_last_signal_ctrl()
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:qrep:") and is_admin(uid, uname):
                kind = data.split(":")[2]
                lp = CHM.get_last_published()
                if not lp:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "⚠️ لا توجد صفقة منشورة", "show_alert": True}); return
                sent_n = 0
                for sl, it in lp.items():
                    ev0 = it.get("ev") or {}
                    sym, side = ev0.get("symbol") or "XAUUSD", ev0.get("side") or "BUY"
                    entry = _fnum(ev0.get("entry")) or 0.0
                    px_now = FUSION.fetch_last_price(sym) or entry
                    _, (_, _, pm, _) = FUSION.sym_info(sym)
                    diff_pips = ((px_now - entry) if side == "BUY" else (entry - px_now)) * pm if entry else 0.0
                    u_ev = {"type": "TRADE_UPDATE", "symbol": sym, "side": side, "price": px_now, "status": kind, "pips": diff_pips if kind != "BE" else 0.0}
                    cfg = CHM.get_channel_cfg(sl)
                    txt_u, _ = CHM.format_signal_for_channel(u_ev, cfg, FUSION)
                    if txt_u and _send_to_channel(cfg, txt_u, reply_to=it.get("msg_id")).get("ok"):
                        sent_n += 1
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"✅ أُرسل تحديث ({kind}) لـ {sent_n} قناة"})
                t, kb = view_last_signal_ctrl(f"أُرسل رد ({kind}) على آخر صفقة في {sent_n} قناة ✅")
                _edit_or_send(cid, mid, t, kb); return

            if data == "apexui:dellast" and is_admin(uid, uname):
                lp = CHM.get_last_published()
                del_n = sum(1 for _, it in lp.items() if pro_tg_api("deleteMessage", {"chat_id": it["chat_id"], "message_id": int(it["msg_id"])}, timeout=10, retries=1).get("ok"))
                pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": f"🗑️ حُذف من {del_n} قناة"})
                t, kb = view_last_signal_ctrl(f"تم حذف آخر صفقة من {del_n} قناة ✅")
                _edit_or_send(cid, mid, t, kb); return

            if data.startswith("apexui:ask:") and is_admin(uid, uname):
                mode = data.split(":")[2]
                if mode in ("set_ch_vip", "set_ch_public", "ch_dev_public", "ch_dev_vip", "ch_ftr_public", "ch_ftr_vip"):
                    _PENDING_INPUT[cid] = {"mode": mode, "ts": time.time()}
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                    p_map = {
                        "set_ch_vip": (
                            "💎 <b>ربط قناة VIP (عامة أو خاصة)</b>\n━━━━━━━━━━━━━━━━━━━━\n"
                            "ارفع البوت <b>أدمن</b> داخل القناة، ثم أرسل هنا:\n"
                            "• رابط القناة أو معرّفها (<code>@channel</code> أو <code>https://t.me/...</code>)\n"
                            "• أو رابط منشور منها (<code>https://t.me/c/...</code>) أو آيديها (<code>-100...</code>)\n"
                            "• أو <b>وجّه أي رسالة واحدة من القناة</b> إلى هنا ✨"
                        ),
                        "set_ch_public": "🌐 <b>تغيير القناة العامة (عامة أو خاصة)</b>\nارفع البوت <b>أدمن</b> فيها ثم أرسل رابطها أو معرّفها أو وجّه رسالة منها:",
                        "ch_dev_public": "✏️ <b>تخصيص معرف المبرمج للقناة العامة</b>\nأرسل المعرف الجديد (مثل <code>@QQCQQC</code>) أو <code>مسح</code> للافتراضي:",
                        "ch_dev_vip": "✏️ <b>تخصيص معرف المبرمج لقناة VIP</b>\nأرسل المعرف الجديد (مثل <code>@QQCQQC</code>) أو <code>مسح</code> للافتراضي:",
                        "ch_ftr_public": "📝 <b>تذييل مخصص للقناة العامة</b>\nأرسل السطر الإضافي أسفل الصفقات، أو أرسل <code>مسح</code> لحذفه:",
                        "ch_ftr_vip": "📝 <b>تذييل مخصص لقناة VIP</b>\nأرسل السطر الإضافي أسفل الصفقات، أو أرسل <code>مسح</code> لحذفه:",
                    }
                    back = "apexui:channels" if mode.startswith("set_ch_") else ("apexui:chcfg:vip" if mode.endswith("_vip") else "apexui:chcfg:public")
                    _edit_or_send(cid, mid, p_map[mode], {"inline_keyboard": [[{"text": "❌ إلغاء", "callback_data": back}]]}); return

        msg = u.get("message")
        if isinstance(msg, dict) and (msg.get("chat") or {}).get("type") == "private":
            cid = int((msg.get("chat") or {}).get("id", 0))
            frm = msg.get("from") or {}
            uid, uname = int(frm.get("id", 0)), (frm.get("username") or "")
            st = _get_pending(cid)
            if st and is_admin(uid, uname):
                mode = st["mode"]
                txt = (msg.get("text") or msg.get("caption") or "").strip()
                if mode in ("set_ch_vip", "set_ch_public"):
                    _PENDING_INPUT.pop(cid, None)
                    slot = "vip" if mode == "set_ch_vip" else "public"
                    if txt.lower() in ("الغاء", "إلغاء", "cancel"):
                        t, kb = view_channels_center(); _send_html(cid, t, kb); return
                    parsed = CHM.parse_channel_input(msg)
                    if parsed["kind"] == "chat_id":
                        ok, msg_s = _verify_and_save_channel(slot, parsed["chat_id"], invite_link=parsed.get("invite_link", ""), fallback_title=parsed.get("title", ""))
                        if ok:
                            t, kb = view_channel_settings(slot, re.sub(r"<[^>]+>", "", msg_s)); _send_html(cid, t, kb)
                        else:
                            _send_html(cid, f"❌ {msg_s}", {"inline_keyboard": [[{"text": "🔁 محاولة أخرى", "callback_data": f"apexui:ask:{mode}"}, {"text": "🔙 القنوات", "callback_data": "apexui:channels"}]]})
                        return
                    elif parsed["kind"] == "invite_only":
                        inv = parsed["invite_link"]
                        _PENDING_INVITE_SLOT[slot] = inv
                        CHM.update_channel_cfg(slot, invite_link=inv)
                        disc = CHM.list_discovered_chats(6)
                        pub_c, vip_c = CHM.get_channel_cfg("public")["chat_id"], CHM.get_channel_cfg("vip")["chat_id"]
                        cands = [d for d in disc if d["chat_id"] not in (pub_c, vip_c)]
                        if len(cands) == 1:
                            ok, msg_s = _verify_and_save_channel(slot, cands[0]["chat_id"], invite_link=inv, fallback_title=cands[0]["title"])
                            if ok:
                                _PENDING_INVITE_SLOT.pop(slot, None)
                                t, kb = view_channel_settings(slot, re.sub(r"<[^>]+>", "", msg_s)); _send_html(cid, t, kb); return
                        kb_r = [[{"text": f"⚡ ربط: {d['title'][:28]}", "callback_data": f"apexui:binddisc:{slot}:{d['chat_id']}"}] for d in cands[:4]]
                        kb_r.append([{"text": "🔁 توجيه رسالة من القناة", "callback_data": f"apexui:ask:{mode}"}, {"text": "🔙 القنوات", "callback_data": "apexui:channels"}])
                        _send_html(
                            cid,
                            f"✅ <b>تم حفظ رابط القناة الخاصة:</b> <code>{html.escape(inv)}</code>\n\n"
                            "📌 <b>لإكمال الربط تلقائياً:</b>\n"
                            "1️⃣ ارفع البوت <b>أدمن</b> داخل القناة (وسيرتبط تلقائياً فور إضافته!)\n"
                            "2️⃣ أو اخترها من الأزرار بالأسفل أو <b>وجّه أي رسالة واحدة منها</b> هنا.",
                            {"inline_keyboard": kb_r},
                        ); return
                    else:
                        _send_html(cid, "❌ أرسل معرّف القناة أو رابطها أو وجّه رسالة منها.", {"inline_keyboard": [[{"text": "🔁 إعادة", "callback_data": f"apexui:ask:{mode}"}, {"text": "🔙 القنوات", "callback_data": "apexui:channels"}]]})
                        return

                elif mode in ("ch_dev_public", "ch_dev_vip", "ch_ftr_public", "ch_ftr_vip"):
                    _PENDING_INPUT.pop(cid, None)
                    slot = "vip" if mode.endswith("_vip") else "public"
                    val = "" if txt.lower() in ("مسح", "حذف", "clear", "none", "0") else txt[:120]
                    field = "dev_handle" if mode.startswith("ch_dev_") else "custom_footer"
                    CHM.update_channel_cfg(slot, **{field: val})
                    t, kb = view_channel_settings(slot, "تم حفظ التخصيص ✅")
                    _send_html(cid, t, kb); return

        _v28_safe_handle_ui(u)
    except Exception:
        print("[APEX_V29_UI_ERR]", traceback.format_exc(), flush=True)


def _v29_reports_scheduler():
    time.sleep(15)
    while True:
        try:
            now_dt = now_baghdad()
            today = now_dt.strftime("%Y-%m-%d")
            # Prevent legacy v28 scheduler from double-sending or sending when disabled
            if get_setting("reports_master", "1") != "1":
                STATE["last_daily_date"] = today
                time.sleep(60)
                continue
            if now_dt.hour == 23 and now_dt.minute >= 54:
                if get_setting("daily_auto", "1") == "1" and get_setting("v29_daily_sent", "") != today:
                    if CHM.fetch_period_stats("daily")["total"] > 0:
                        publish_period_report("daily", get_setting("rep_dest_daily", "both"))
                        set_setting("v29_daily_sent", today)
                        set_setting("last_daily_sent", today)
                        STATE["last_daily_date"] = today
                wk_key = now_dt.strftime("%Y-W%W")
                if now_dt.weekday() == 4 and get_setting("weekly_auto", "1") == "1" and get_setting("v29_weekly_sent", "") != wk_key:
                    if CHM.fetch_period_stats("weekly")["total"] > 0:
                        publish_period_report("weekly", get_setting("rep_dest_weekly", "both"))
                        set_setting("v29_weekly_sent", wk_key)
                tomorrow = now_dt + datetime.timedelta(days=1)
                mo_key = now_dt.strftime("%Y-%m")
                if tomorrow.day == 1 and get_setting("monthly_auto", "1") == "1" and get_setting("v29_monthly_sent", "") != mo_key:
                    if CHM.fetch_period_stats("monthly")["total"] > 0:
                        publish_period_report("monthly", get_setting("rep_dest_monthly", "both"))
                        set_setting("v29_monthly_sent", mo_key)
        except Exception:
            pass
        time.sleep(55)


_v28_install = install
def install(ns: dict):
    global _V29_SCHED_STARTED, _V29_ORIG_CHANNEL_ID
    _v28_install(ns)
    _V29_ORIG_CHANNEL_ID = str(ns.get("CHANNEL_ID") or STATE.get("channel_id") or "@I6IlIl").strip().lower()
    pub = CHM.get_channel_cfg("public")
    if pub.get("chat_id"):
        STATE["channel_id"] = pub["chat_id"]

    # Upgrade tg_send wrapper so Public Channel uses its own per-channel settings + protect_content + last_published
    prev_tg_send = ns.get("tg_send")
    if callable(prev_tg_send):
        def _v29_tg_send(chat_id, text, *args, **kwargs):
            ev = getattr(_TLS, "current_ev", None)
            sent_set = getattr(_TLS, "sent_chats", None)
            c_key = str(chat_id).strip().lower()
            pub_cfg = CHM.get_channel_cfg("public")
            pub_cid = (pub_cfg.get("chat_id") or "").strip()
            if ev is not None and c_key in (_V29_ORIG_CHANNEL_ID, pub_cid.lower()):
                if sent_set is not None:
                    sent_set.add("slot:public")
                    if pub_cid:
                        sent_set.add(pub_cid.lower())
                if not pub_cid or not pub_cfg.get("enabled", True):
                    return {"ok": False, "skipped": "public_disabled"}
                card_html, is_open = CHM.format_signal_for_channel(ev, pub_cfg, FUSION)
                if card_html:
                    tuid = _tuid_of(ev) or f"sig_{int(time.time())}"
                    rep = kwargs.get("reply_to") or kwargs.get("reply_to_message_id")
                    if not rep and not is_open:
                        rep = get_signal_msg(tuid, pub_cid)
                    res = _send_to_channel(pub_cfg, card_html, reply_to=rep)
                    if res.get("ok"):
                        mid = (res.get("result") or {}).get("message_id")
                        if is_open and mid:
                            save_signal_msg(tuid, pub_cid, mid)
                            CHM.save_last_published("public", tuid, pub_cid, mid, ev)
                    return res
            return prev_tg_send(chat_id, text, *args, **kwargs)
        ns["tg_send"] = _v29_tg_send

    # Ensure getUpdates receives my_chat_member & channel_post for instant private channel discovery
    prev_req = requests.Session.request
    def _v29_req(self, method, url, *args, **kwargs):
        if "/getUpdates" in str(url):
            au = ["message", "callback_query", "channel_post", "my_chat_member"]
            if isinstance(kwargs.get("json"), dict):
                kwargs["json"].setdefault("allowed_updates", au)
            elif isinstance(kwargs.get("params"), dict):
                kwargs["params"].setdefault("allowed_updates", json.dumps(au))
            else:
                kwargs["params"] = {"allowed_updates": json.dumps(au)}
        return prev_req(self, method, url, *args, **kwargs)
    requests.Session.request = _v29_req

    orig_owner_fmt = ns.get("fmt_owner_detailed")
    if callable(orig_owner_fmt) and not getattr(orig_owner_fmt, "_v31_lot_wrapped", False):
        def _v31_fmt_owner_detailed(ev):
            res = orig_owner_fmt(ev)
            try:
                if res and isinstance(ev, dict) and str(ev.get("type", "")).upper() == "SIGNAL_OPEN":
                    entry = float(ev.get("entry") or 0.0)
                    sl = float(ev.get("sl") or 0.0)
                    rpct = float(ev.get("risk_pct") or 1.0)
                    if entry > 0 and sl > 0 and abs(entry - sl) > 0:
                        bal = FUSION.get_risk_rules().get("default_balance", 1000.0)
                        sl_pips = abs(entry - sl) * 10.0
                        risk_usd = bal * (rpct / 100.0)
                        lot = max(0.01, round(risk_usd / (sl_pips * 10.0), 2))
                        lot_line = f"• اللوت المقترح (MT5): <code>{lot:.2f} Lot</code> (رصيد <code>${bal:,.0f}</code> • ستوب <code>{sl_pips:.0f}p</code>)\n"
                        res = res.replace("• الأهداف:", lot_line + "• الأهداف:", 1)
            except Exception:
                pass
            return res
        _v31_fmt_owner_detailed._v31_lot_wrapped = True
        ns["fmt_owner_detailed"] = _v31_fmt_owner_detailed

    if not _V29_SCHED_STARTED:
        _V29_SCHED_STARTED = True
        threading.Thread(target=_v29_reports_scheduler, daemon=True).start()
    print(f"💎 APEX-DNA v29.0 DUAL-CHANNEL & REPORTS ACTIVE | PUB={pub.get('chat_id')} | VIP={CHM.get_channel_cfg('vip').get('chat_id') or 'UNSET'}", flush=True)
# [APEX_V29_PRO_END]

# [APEX_UPGRADE_V30]

# [APEX_UPGRADE_V31_DAY1]

# [APEX_UPGRADE_V32_DAY2]

# [APEX_UPGRADE_V36_ELITE]
def _v36_institutional_kpis() -> str:
    try:
        with _db() as c:
            rows = c.execute("SELECT ts, pips, r_mult FROM trades").fetchall()
        if not rows:
            return ""
        gw = sum(float(p) for _, p, _ in rows if float(p or 0) > 0)
        gl = abs(sum(float(p) for _, p, _ in rows if float(p or 0) < 0))
        pf = (gw / gl) if gl > 0 else gw
        exp_p = sum(float(p or 0) for _, p, _ in rows) / max(len(rows), 1)
        sess_map = {"آسيا": 0.0, "لندن": 0.0, "التداخل": 0.0, "نيويورك": 0.0}
        for ts_s, p_v, _ in rows:
            try:
                hr_bg = int(str(ts_s).split()[1].split(":")[0])
                hr_utc = (hr_bg - 3) % 24
                sk = "آسيا" if hr_utc < 7 else ("لندن" if hr_utc < 12 else ("التداخل" if hr_utc < 16 else "نيويورك"))
                sess_map[sk] += float(p_v or 0.0)
            except Exception:
                pass
        best_s, best_v = max(sess_map.items(), key=lambda kv: kv[1])
        return (
            f"• عامل الربح (PF): <code>{pf:.2f}</code> | متوسط الصفقة: <code>{exp_p:+.1f}p</code>\n"
            f"• أقوى جلسة: <b>{best_s}</b> (<code>{best_v:+.0f} pips</code>)\n"
        )
    except Exception:
        return ""

def _v36_extra_health_lines() -> str:
    lines = []
    try:
        dbp = _find_dna_db()
        if dbp and dbp.exists():
            with sqlite3.connect(str(dbp), timeout=3) as c:
                r = c.execute("SELECT v FROM securing_policy WHERE k='daily_live_r'").fetchone()
                if r:
                    dr = float(r[0])
                    st_dd = "🛡️ وضع حماية رأس المال" if dr <= -3.5 else "🟢 طبيعي"
                    lines.append(f"🧯 <b>حارس التراجع اليومي:</b> <code>{dr:+.2f}R</code> ({st_dd})")
    except Exception:
        pass
    try:
        import subprocess as _sp36
        rev = _sp36.check_output(["git", "-C", str(BOT_DIR), "rev-parse", "--short", "HEAD"], timeout=2).decode().strip()
        lines.append(f"🐙 <b>مزامنة GitHub:</b> <code>#{rev}</code> ✅")
    except Exception:
        pass
    return ("\n".join(lines) + "\n") if lines else ""

if not getattr(view_stats, '_v36_wrapped', False):
    _v36_orig_view_stats = view_stats
    def view_stats(uid: int = 0, uname: str = ""):
        txt, kb = _v36_orig_view_stats(uid, uname)
        kpi = _v36_institutional_kpis()
        if kpi and "عامل الربح" not in txt:
            if "• أفضل صفقة:" in txt:
                txt = txt.replace("• أفضل صفقة:", kpi + "• أفضل صفقة:", 1)
            else:
                txt = txt + "\n" + kpi.rstrip("\n")
        return txt, kb
    view_stats._v36_wrapped = True

if not getattr(view_health, '_v36_wrapped', False):
    _v36_orig_view_health = view_health
    def view_health():
        txt, kb = _v36_orig_view_health()
        extra = _v36_extra_health_lines()
        if extra and "حارس التراجع اليومي" not in txt:
            if "🌐 " in txt:
                txt = txt.replace("🌐 ", extra + "🌐 ", 1)
            else:
                txt = txt + "\n" + extra.rstrip("\n")
        return txt, kb
    view_health._v36_wrapped = True

def _v36_auto_maint_loop():
    while True:
        time.sleep(1800)
        try:
            with _db() as c:
                c.execute("PRAGMA optimize")
                c.commit()
            if ENGINE_LOG.exists() and ENGINE_LOG.stat().st_size > 2097152:
                tail_lines = ENGINE_LOG.read_text("utf-8", "ignore").splitlines()[-1500:]
                ENGINE_LOG.write_text("\n".join(tail_lines) + "\n", encoding="utf-8")
        except Exception:
            pass

threading.Thread(target=_v36_auto_maint_loop, daemon=True).start()

# [APEX_UPGRADE_V37_PUBLISH_CTRL]
_V37_TLS = threading.local()
_V37_NS = {}

def _v37_pub_flags():
    m_on = get_setting("pub_master", "1") == "1"
    p_on = m_on and (get_setting("pub_public", "1") == "1")
    v_on = m_on and (get_setting("pub_vip", "1") == "1")
    return m_on, p_on, v_on

def _v37_sync_relay_flags():
    m_on, p_on, _ = _v37_pub_flags()
    try:
        st = _V37_NS.get("ST")
        if isinstance(st, dict):
            st["paused"] = (not m_on)
        acl = _V37_NS.get("ACL") or STATE.get("acl")
        if acl and hasattr(acl, "set_setting"):
            acl.set_setting("channel_enabled", "1" if p_on else "0")
    except Exception:
        pass

def _v37_home_btn_label() -> str:
    m_on, p_on, v_on = _v37_pub_flags()
    if not m_on:
        return "📡 التحكم بالنشر • 🛑 متوقف بالكامل"
    if p_on and v_on:
        return "📡 التحكم بالنشر • 🟢 القناتين نشطة"
    if v_on and not p_on:
        return "📡 التحكم بالنشر • 💎 الخاصة فقط"
    if p_on and not v_on:
        return "📡 التحكم بالنشر • 🌐 العامة فقط"
    return "📡 التحكم بالنشر • ⏸️ القناتين متوقفة"

def _v37_inject_kb(payload):
    if not isinstance(payload, dict):
        return payload
    rm = payload.get("reply_markup")
    if not isinstance(rm, dict):
        return payload
    kb = rm.get("inline_keyboard")
    if not isinstance(kb, list) or not kb:
        return payload
    cbs = {b.get("callback_data", "") for row in kb if isinstance(row, list) for b in row if isinstance(b, dict)}
    if "apexui:pubctrl" in cbs:
        return payload
    is_home = ("apexui:dna" in cbs) and any(k in cbs for k in ("apexui:stats", "apexui:channels", "apexui:admin", "apexui:health"))
    is_ch = ("apexui:home" in cbs) and any(k in cbs for k in ("apexui:ask:set_ch_public", "apexui:ask:set_ch_vip"))
    if not (is_home or is_ch):
        return payload
    btn_row = [{"text": _v37_home_btn_label(), "callback_data": "apexui:pubctrl"}]
    new_kb = list(kb)
    if is_home:
        new_kb.insert(1, btn_row)
    else:
        new_kb.insert(max(len(new_kb) - 1, 0), btn_row)
    new_pl = dict(payload)
    new_rm = dict(rm)
    new_rm["inline_keyboard"] = new_kb
    new_pl["reply_markup"] = new_rm
    return new_pl

def view_publish_control(notice: str = ""):
    m_on, p_on, v_on = _v37_pub_flags()
    pub_cfg = CHM.get_channel_cfg("public") or {}
    vip_cfg = CHM.get_channel_cfg("vip") or {}
    pub_cid = str(pub_cfg.get("chat_id") or STATE.get("channel_id") or "غير مربوطة")
    vip_cid = str(vip_cfg.get("chat_id") or "غير مربوطة")
    brand = globals().get("BRAND_NAME", "APEX-DNA")
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    if not m_on:
        m_lbl = "🛑 متوقف بالكامل (عامة + VIP + مشتركين)"
    elif p_on and v_on:
        m_lbl = "🟢 نشط في القناتين (العامة + VIP)"
    elif v_on:
        m_lbl = "💎 نشط في القناة الخاصة (VIP) فقط"
    elif p_on:
        m_lbl = "🌐 نشط في القناة العامة فقط"
    else:
        m_lbl = "⏸️ القناتين متوقفتان مؤقتاً"
    dm_lbl = "🟢 مفعّل" if m_on else "🛑 متوقف"
    txt = (
        f"📡 <b>مركز التحكم بالنشر — {brand}</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"🎛️ <b>الحالة الآن:</b> <b>{m_lbl}</b>\n\n"
        f"• 🌐 <b>القناة العامة:</b> {'🟢 شغّال' if p_on else '⏸️ متوقف'}  (<code>{html.escape(pub_cid)}</code>)\n"
        f"• 💎 <b>القناة الخاصة (VIP):</b> {'🟢 شغّال' if v_on else '⏸️ متوقف'}  (<code>{html.escape(vip_cid)}</code>)\n"
        f"• 👥 <b>بث المشتركين:</b> {dm_lbl}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>إيقاف النشر يوقف إرسال الصفقات والتحديثات فقط، بينما يبقى الذكاء الاصطناعي يعمل ويتعلّم في الخلفية.</i>"
    )
    kb = {"inline_keyboard": [
        [{"text": ("🌐 القناة العامة: 🟢 شغّال — اضغط للإيقاف" if p_on else "🌐 القناة العامة: ⏸️ متوقف — اضغط للتشغيل"), "callback_data": "apexui:pubset:tog_public"}],
        [{"text": ("💎 القناة الخاصة (VIP): 🟢 شغّال — اضغط للإيقاف" if v_on else "💎 القناة الخاصة (VIP): ⏸️ متوقف — اضغط للتشغيل"), "callback_data": "apexui:pubset:tog_vip"}],
        [
            {"text": ("✅ " if (p_on and v_on) else "") + "تشغيل القناتين معاً", "callback_data": "apexui:pubset:both_on"},
            {"text": ("✅ " if (m_on and not p_on and not v_on) else "") + "⏸️ إيقاف القناتين معاً", "callback_data": "apexui:pubset:both_off"},
        ],
        [
            {"text": ("✅ " if (v_on and not p_on) else "") + "💎 الخاصة فقط", "callback_data": "apexui:pubset:only_vip"},
            {"text": ("✅ " if (p_on and not v_on) else "") + "🌐 العامة فقط", "callback_data": "apexui:pubset:only_public"},
        ],
        [{"text": ("🛑 إيقاف النشر بالكامل (الكل)" if m_on else "🚀 إعادة تشغيل النشر بالكامل"), "callback_data": ("apexui:pubset:master_off" if m_on else "apexui:pubset:master_on")}],
        [
            {"text": "📢 إدارة القنوات", "callback_data": "apexui:channels"},
            {"text": "🔄 تحديث", "callback_data": "apexui:pubctrl"},
            {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
        ],
    ]}
    return txt, kb

def _v37_apply_pub_action(act: str) -> str:
    m_on, p_on, v_on = _v37_pub_flags()
    if act == "tog_public":
        if p_on:
            set_setting("pub_public", "0")
            msg = "⏸️ تم إيقاف النشر في القناة العامة"
        else:
            set_setting("pub_master", "1"); set_setting("pub_public", "1")
            msg = "🟢 تم تشغيل النشر في القناة العامة"
    elif act == "tog_vip":
        if v_on:
            set_setting("pub_vip", "0")
            msg = "⏸️ تم إيقاف النشر في القناة الخاصة (VIP)"
        else:
            set_setting("pub_master", "1"); set_setting("pub_vip", "1")
            msg = "🟢 تم تشغيل النشر في القناة الخاصة (VIP)"
    elif act == "both_on":
        set_setting("pub_master", "1"); set_setting("pub_public", "1"); set_setting("pub_vip", "1")
        msg = "✅ تم تشغيل النشر في القناتين معاً (العامة + VIP)"
    elif act == "both_off":
        set_setting("pub_master", "1"); set_setting("pub_public", "0"); set_setting("pub_vip", "0")
        msg = "⏸️ تم إيقاف النشر في القناتين معاً"
    elif act == "only_vip":
        set_setting("pub_master", "1"); set_setting("pub_public", "0"); set_setting("pub_vip", "1")
        msg = "💎 تم تحويل النشر إلى القناة الخاصة (VIP) فقط"
    elif act == "only_public":
        set_setting("pub_master", "1"); set_setting("pub_public", "1"); set_setting("pub_vip", "0")
        msg = "🌐 تم تحويل النشر إلى القناة العامة فقط"
    elif act == "master_off":
        set_setting("pub_master", "0"); set_setting("pub_public", "0"); set_setting("pub_vip", "0")
        msg = "🛑 تم إيقاف النشر بالكامل"
    elif act == "master_on":
        set_setting("pub_master", "1"); set_setting("pub_public", "1"); set_setting("pub_vip", "1")
        msg = "🚀 تم إعادة تشغيل النشر بالكامل"
    else:
        msg = "✅ تم التحديث"
    _v37_sync_relay_flags()
    return msg

if callable(globals().get("publish_period_report")) and not getattr(publish_period_report, "_v37_wrapped", False):
    _v37_orig_pub_rep = publish_period_report
    def publish_period_report(*args, **kwargs):
        _V37_TLS.in_report = True
        try:
            return _v37_orig_pub_rep(*args, **kwargs)
        finally:
            _V37_TLS.in_report = False
    publish_period_report._v37_wrapped = True

if callable(globals().get("_send_to_channel")) and not getattr(_send_to_channel, "_v37_wrapped", False):
    _v37_orig_send_ch = _send_to_channel
    def _send_to_channel(cfg, *args, **kwargs):
        if not getattr(_V37_TLS, "in_report", False):
            m_on, p_on, v_on = _v37_pub_flags()
            if not m_on:
                return {"ok": True, "skipped": "pub_master_off"}
            slot = str((cfg or {}).get("slot") or "").lower()
            cid_s = str((cfg or {}).get("chat_id") or "").strip()
            pub_cid = str((CHM.get_channel_cfg("public") or {}).get("chat_id") or "").strip()
            vip_cid = str((CHM.get_channel_cfg("vip") or {}).get("chat_id") or "").strip()
            if not slot:
                if vip_cid and cid_s == vip_cid: slot = "vip"
                elif pub_cid and cid_s == pub_cid: slot = "public"
            if slot == "public" and not p_on:
                return {"ok": True, "skipped": "pub_public_off"}
            if slot == "vip" and not v_on:
                return {"ok": True, "skipped": "pub_vip_off"}
        return _v37_orig_send_ch(cfg, *args, **kwargs)
    _send_to_channel._v37_wrapped = True

if callable(globals().get("pro_tg_api")) and not getattr(pro_tg_api, "_v37_wrapped", False):
    _v37_orig_pro_tg_api = pro_tg_api
    def pro_tg_api(method, payload=None, *args, **kwargs):
        if method in ("sendMessage", "editMessageText") and isinstance(payload, dict):
            payload = _v37_inject_kb(payload)
        return _v37_orig_pro_tg_api(method, payload, *args, **kwargs)
    pro_tg_api._v37_wrapped = True

def _v37_hook_runtime(ns):
    _V37_NS.clear()
    _V37_NS.update(ns)
    _v37_sync_relay_flags()
    orig_hc = ns.get("handle_callback")
    if callable(orig_hc) and not getattr(orig_hc, "_v37_wrapped", False):
        def _v37_handle_callback(cb):
            data = str((cb or {}).get("data") or "")
            if False and (data == "apexui:pubctrl" or data.startswith("apexui:pubset:")):
                cb_id = (cb or {}).get("id", "")
                frm = (cb or {}).get("from") or {}
                uid = int(frm.get("id", 0)); uname = str(frm.get("username") or "")
                msg = (cb or {}).get("message") or {}
                cid = int((msg.get("chat") or {}).get("id", 0)); mid = int(msg.get("message_id", 0))
                if not is_admin(uid, uname):
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": "🔒 هذه الصلاحية للمطور والإدارة فقط.", "show_alert": True})
                    return
                notice = ""
                if data.startswith("apexui:pubset:"):
                    notice = _v37_apply_pub_action(data.split(":", 2)[2])
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id, "text": notice[:180]})
                else:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb_id})
                t, kb = view_publish_control(notice)
                _edit_or_send(cid, mid, t, kb)
                return
            return orig_hc(cb)
        _v37_handle_callback._v37_wrapped = True
        ns["handle_callback"] = _v37_handle_callback
    orig_de = ns.get("dispatch_event")
    if callable(orig_de) and not getattr(orig_de, "_v37_wrapped", False):
        def _v37_dispatch_event(ev):
            etype = str((ev or {}).get("type", "")).upper()
            if etype in ("SIGNAL_OPEN", "TRADE_UPDATE"):
                m_on, p_on, _ = _v37_pub_flags()
                _v37_sync_relay_flags()
                if not m_on:
                    return {"ok": True, "skipped": "pub_master_off"}
                _V37_TLS.in_signal = True
                try:
                    return orig_de(ev)
                finally:
                    _V37_TLS.in_signal = False
            return orig_de(ev)
        _v37_dispatch_event._v37_wrapped = True
        ns["dispatch_event"] = _v37_dispatch_event
    orig_tc = ns.get("tg_call")
    if callable(orig_tc) and not getattr(orig_tc, "_v37_wrapped", False):
        def _v37_tg_call(method, data=None, *args, **kwargs):
            if method in ("sendMessage", "editMessageText") and isinstance(data, dict):
                data = _v37_inject_kb(data)
            return orig_tc(method, data, *args, **kwargs)
        _v37_tg_call._v37_wrapped = True
        ns["tg_call"] = _v37_tg_call

if callable(globals().get("install")) and not getattr(install, "_v37_wrapped", False):
    _v37_orig_install = install
    def install(ns):
        res = _v37_orig_install(ns)
        _v37_hook_runtime(ns)
        return res
    install._v37_wrapped = True

# [APEX_UPGRADE_V38_OMEGA]
try:
    import apex_omega_core as _om38_ui
    if callable(globals().get("_v37_inject_kb")) and not getattr(_v37_inject_kb, "_v38_wrapped", False):
        _v38_orig_inj = _v37_inject_kb
        def _v37_inject_kb(payload):
            return _om38_ui.inject_omega_home_button(_v38_orig_inj(payload))
        _v37_inject_kb._v38_wrapped = True
    elif callable(globals().get("pro_tg_api")) and not getattr(pro_tg_api, "_v38_wrapped", False):
        _v38_orig_ptg = pro_tg_api
        def pro_tg_api(method, payload=None, *args, **kwargs):
            if method in ("sendMessage", "editMessageText") and isinstance(payload, dict):
                payload = _om38_ui.inject_omega_home_button(payload)
            return _v38_orig_ptg(method, payload, *args, **kwargs)
        pro_tg_api._v38_wrapped = True
    if callable(globals().get("install")) and not getattr(install, "_v38_wrapped", False):
        _v38_orig_install = install
        def install(ns):
            res = _v38_orig_install(ns)
            orig_de = ns.get("dispatch_event")
            if callable(orig_de) and not getattr(orig_de, "_v38_dedup", False):
                def _v38_dedup_dispatch(ev):
                    if _om38_ui.is_duplicate_event(ev):
                        return {"ok": True, "dedup_skipped": True}
                    return orig_de(ev)
                _v38_dedup_dispatch._v38_dedup = True
                ns["dispatch_event"] = _v38_dedup_dispatch
            return res
        install._v38_wrapped = True
except Exception as _e38_pc:
    print(f"[OMEGA_PROCORE_WARN] {_e38_pc}", flush=True)


# [APEX_UPGRADE_V39_OWNER_DM]
_V39_LOCK = threading.RLock()
_V39_WAIT_ADMIN = {}
_V39_SEEN_UPDATES = set()
_V39_SEEN_MSGS = set()
_V39_MIN_OFFSET = 0
_V39_NS_REF = {}
_V39_BG_TZ = datetime.timezone(datetime.timedelta(hours=3))

_V39_HIDE_CBS = {
    "apexui:vips",
    "apexui:vip",
    "apexui:vip_list",
    "apexui:users",
    "apexui:tog_fsub",
    "apexui:tog_priv_sig",
    "apexui:broadcast",
    "apexui:ask:broadcast",
    "apexui:ask:add_vip",
    "apexui:ask:addvip",
    "apexui:ask:set_fsub",
}
_V39_HIDE_PREFIXES = (
    "apexui:setvip:",
    "apexui:delvip:",
    "apexui:vip_",
    "apexui:fsub",
)


def _v39_omega_db_path():
    p = BOT_DIR / "data" / "apex_omega.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _v39_init_admins_db():
    try:
        with sqlite3.connect(str(_v39_omega_db_path()), timeout=6) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute(
                "CREATE TABLE IF NOT EXISTS v39_admins ("
                "user_id INTEGER PRIMARY KEY, label TEXT DEFAULT '', added_bg TEXT DEFAULT '')"
            )
            c.execute(
                "CREATE TABLE IF NOT EXISTS v39_removed_admins ("
                "user_id INTEGER PRIMARY KEY, removed_bg TEXT DEFAULT '')"
            )
            c.commit()
    except Exception:
        pass


_v39_init_admins_db()


def _v39_dev_handle() -> str:
    h = str(globals().get("DEV_HANDLE") or "@QQCQQC").strip()
    return h if h.startswith("@") else ("@" + h)


def _v39_owner_ids() -> set:
    out = set()
    try:
        fn = globals().get("get_owner_ids")
        if callable(fn):
            for x in fn():
                out.add(int(x))
    except Exception:
        pass
    try:
        oid = _V39_NS_REF.get("OWNER_ID") or os.getenv("OWNER_ID") or "5773122107"
        out.add(int(str(oid).strip()))
    except Exception:
        out.add(5773122107)
    return out


def _v39_is_owner(uid: int, uname: str = "") -> bool:
    try:
        if int(uid) in _v39_owner_ids():
            return True
    except Exception:
        pass
    dev_u = _v39_dev_handle().lstrip("@").lower()
    if uname and str(uname).lstrip("@").lower() == dev_u:
        return True
    return False


def _v39_list_admins() -> list:
    items = {}
    removed = set()
    try:
        with sqlite3.connect(str(_v39_omega_db_path()), timeout=5) as c:
            for r in c.execute("SELECT user_id FROM v39_removed_admins").fetchall():
                removed.add(int(r[0]))
            for uid_r, lbl, added in c.execute(
                "SELECT user_id, label, added_bg FROM v39_admins ORDER BY added_bg DESC"
            ).fetchall():
                items[int(uid_r)] = {"user_id": int(uid_r), "label": str(lbl or ""), "added_bg": str(added or "")}
    except Exception:
        pass
    # Also include any existing bot_admins not removed
    try:
        with _db() as c:
            cols = [r[1] for r in c.execute("PRAGMA table_info(bot_admins)").fetchall()]
            id_col = next((k for k in ("user_id", "uid", "id") if k in cols), None)
            if id_col:
                for row in c.execute(f"SELECT {id_col} FROM bot_admins").fetchall():
                    aid = int(row[0])
                    if aid not in removed and aid not in _v39_owner_ids() and aid not in items:
                        items[aid] = {"user_id": aid, "label": "", "added_bg": ""}
    except Exception:
        pass
    # Also include ACL admins if present
    try:
        acl = _V39_NS_REF.get("ACL") or STATE.get("acl")
        if acl and hasattr(acl, "list_role"):
            for a in acl.list_role("admin"):
                aid = int(a.get("user_id") or 0)
                if aid > 0 and aid not in removed and aid not in _v39_owner_ids() and aid not in items:
                    items[aid] = {"user_id": aid, "label": str(a.get("username") or ""), "added_bg": ""}
    except Exception:
        pass
    return list(items.values())


def _v39_add_admin(target_uid: int, label: str = "") -> str:
    target_uid = int(target_uid)
    now_bg = datetime.datetime.now(_V39_BG_TZ).strftime("%Y-%m-%d %H:%M")
    with sqlite3.connect(str(_v39_omega_db_path()), timeout=6) as c:
        c.execute("DELETE FROM v39_removed_admins WHERE user_id=?", (target_uid,))
        c.execute(
            "INSERT OR REPLACE INTO v39_admins (user_id, label, added_bg) VALUES (?,?,?)",
            (target_uid, str(label or "")[:40], now_bg),
        )
        c.commit()
    try:
        with _db() as c:
            cols = [r[1] for r in c.execute("PRAGMA table_info(bot_admins)").fetchall()]
            id_col = next((k for k in ("user_id", "uid", "id") if k in cols), None)
            if id_col:
                c.execute(f"INSERT OR IGNORE INTO bot_admins ({id_col}) VALUES (?)", (target_uid,))
                c.commit()
    except Exception:
        pass
    try:
        acl = _V39_NS_REF.get("ACL") or STATE.get("acl")
        if acl and hasattr(acl, "set_role"):
            acl.set_role(target_uid, "admin", label or "")
    except Exception:
        pass
    return f"✅ تم رفع الأدمن (<code>{target_uid}</code>) بنجاح."


def _v39_del_admin(target_uid: int) -> str:
    target_uid = int(target_uid)
    if target_uid in _v39_owner_ids():
        return "⚠️ لا يمكن إزالة المطور الأساسي."
    now_bg = datetime.datetime.now(_V39_BG_TZ).strftime("%Y-%m-%d %H:%M")
    with sqlite3.connect(str(_v39_omega_db_path()), timeout=6) as c:
        c.execute("DELETE FROM v39_admins WHERE user_id=?", (target_uid,))
        c.execute("INSERT OR REPLACE INTO v39_removed_admins (user_id, removed_bg) VALUES (?,?)", (target_uid, now_bg))
        c.commit()
    try:
        with _db() as c:
            cols = [r[1] for r in c.execute("PRAGMA table_info(bot_admins)").fetchall()]
            id_col = next((k for k in ("user_id", "uid", "id") if k in cols), None)
            if id_col:
                c.execute(f"DELETE FROM bot_admins WHERE {id_col}=?", (target_uid,))
                c.commit()
    except Exception:
        pass
    try:
        acl = _V39_NS_REF.get("ACL") or STATE.get("acl")
        if acl:
            if hasattr(acl, "remove_user"):
                acl.remove_user(target_uid)
            elif hasattr(acl, "set_role"):
                acl.set_role(target_uid, "user", "")
    except Exception:
        pass
    return f"🗑️ تم حذف الأدمن (<code>{target_uid}</code>) وإلغاء صلاحياته."


def _v39_is_authorized(uid: int, uname: str = "") -> bool:
    try:
        uid_i = int(uid)
    except Exception:
        return False
    if _v39_is_owner(uid_i, uname):
        return True
    return any(int(a["user_id"]) == uid_i for a in _v39_list_admins())


# Override is_admin so removed admins lose access immediately and added admins gain access everywhere
if callable(globals().get("is_admin")) and not getattr(is_admin, "_v39_wrapped", False):
    _v39_orig_is_admin = is_admin
    def is_admin(uid: int = 0, uname: str = "") -> bool:
        return _v39_is_authorized(uid, uname)
    is_admin._v39_wrapped = True


# Disable private VIP DM subscribers completely (VIP Channel remains 100% active)
if callable(globals().get("list_active_vip_ids")) and not getattr(list_active_vip_ids, "_v39_wrapped", False):
    def list_active_vip_ids():
        return []
    list_active_vip_ids._v39_wrapped = True


def _v39_stranger_reply(chat_id: int) -> None:
    dev_h = _v39_dev_handle()
    dev_u = dev_h.lstrip("@")
    txt = (
        "🔒 <b>عذراً، هذا البوت مخصص فقط للمطور والإدارة.</b>\n\n"
        f"👨‍💻 <b>معرّف المطور:</b> {html.escape(dev_h)}"
    )
    kb = {"inline_keyboard": [[{"text": f"👨‍💻 التواصل مع المطور {dev_h}", "url": f"https://t.me/{dev_u}"}]]}
    try:
        pro_tg_api("sendMessage", {"chat_id": int(chat_id), "text": txt, "parse_mode": "HTML", "reply_markup": kb})
    except Exception:
        pass


def view_admins_v39(notice: str = ""):
    dev_h = _v39_dev_handle()
    admins = _v39_list_admins()
    note_b = f"\n✨ <i>{notice}</i>\n" if notice else ""
    if admins:
        a_lines = []
        for idx, a in enumerate(admins, 1):
            lbl = f" ({html.escape(a['label'])})" if a.get("label") else ""
            a_lines.append(f"  {idx}. <code>{a['user_id']}</code>{lbl}")
        a_blk = "\n".join(a_lines)
    else:
        a_blk = "  <i>لا يوجد أدمنية مرفوعون حالياً غير المطور.</i>"

    txt = (
        "👮 <b>إدارة الأدمنية وقفل الخاص — للمطور فقط</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        f"👑 <b>المطور الأساسي:</b> {html.escape(dev_h)}\n"
        "🔒 <b>حالة الخاص:</b> <b>مقفل للغرباء (بدون اشتراكات)</b>\n"
        "🔔 <b>إشعارات الخاص:</b> <b>المهم فقط (التعلّم، الخسائر، التقارير، الطوارئ)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"👮 <b>الأدمنية الحاليون ({len(admins)}):</b>\n<blockquote>{a_blk}</blockquote>\n"
        "💡 <i>يمكنك أيضاً استخدام: <code>/addadmin الآيدي</code> أو <code>/deladmin الآيدي</code></i>"
    )
    rows = [[{"text": "➕ رفع أدمن جديد", "callback_data": "apexui:admins_v39:add"}]]
    for a in admins[:10]:
        aid = a["user_id"]
        rows.append([{"text": f"🗑️ حذف الأدمن ({aid})", "callback_data": f"apexui:admins_v39:del:{aid}"}])
    rows.append([
        {"text": "🔄 تحديث", "callback_data": "apexui:admins_v39"},
        {"text": "🏠 القائمة الرئيسية", "callback_data": "apexui:home"},
    ])
    return txt, {"inline_keyboard": rows}


def _v39_handle_admin_callback(data: str, uid: int, uname: str):
    if not _v39_is_owner(uid, uname):
        return None, None, "🔒 إدارة الأدمنية مخصصة للمطور فقط."
    if data == "apexui:admins_v39":
        _V39_WAIT_ADMIN.pop(int(uid), None)
        t, kb = view_admins_v39()
        return t, kb, ""
    if data == "apexui:admins_v39:add":
        _V39_WAIT_ADMIN[int(uid)] = time.time()
        txt = (
            "➕ <b>رفع أدمن جديد</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "أرسل الآن <b>رقم الآيدي (ID)</b> للشخص الذي تريد رفعه أدمن، "
            "أو <b>أعد توجيه رسالة منه</b> هنا مباشرة.\n\n"
            "💡 مثال: <code>123456789</code>"
        )
        kb = {"inline_keyboard": [[{"text": "❌ إلغاء والعودة", "callback_data": "apexui:admins_v39:cancel"}]]}
        return txt, kb, "أرسل الآيدي أو وجّه رسالة من الشخص الآن"
    if data == "apexui:admins_v39:cancel":
        _V39_WAIT_ADMIN.pop(int(uid), None)
        t, kb = view_admins_v39("تم إلغاء الإضافة.")
        return t, kb, "تم الإلغاء"
    if data.startswith("apexui:admins_v39:del:"):
        try:
            tid = int(data.split(":")[-1])
            msg = _v39_del_admin(tid)
        except Exception:
            msg = "⚠️ تعذّر قراءة الآيدي."
        t, kb = view_admins_v39(msg)
        return t, kb, "تم تحديث الأدمنية ✅"
    t, kb = view_admins_v39()
    return t, kb, ""


def _v39_handle_owner_dm_command(msg: dict) -> bool:
    """Handle owner /addadmin, /deladmin, /admins and interactive waiting-for-admin-ID input."""
    if not isinstance(msg, dict):
        return False
    chat = msg.get("chat") or {}
    if str(chat.get("type") or "") != "private":
        return False
    frm = msg.get("from") or {}
    uid = int(frm.get("id") or 0)
    uname = str(frm.get("username") or "")
    cid = int(chat.get("id") or uid)
    txt = str(msg.get("text") or "").strip()

    if not _v39_is_owner(uid, uname):
        return False

    # 1) Direct commands
    low = txt.lower()
    if low.startswith("/addadmin"):
        parts = txt.split()
        nums = re.findall(r"\d{5,15}", txt)
        if not nums:
            pro_tg_api("sendMessage", {"chat_id": cid, "text": "⚠️ اكتب الأمر مع الآيدي هكذا:\n<code>/addadmin 123456789</code>", "parse_mode": "HTML"})
            return True
        tid = int(nums[0])
        lbl = parts[2] if len(parts) >= 3 else ""
        res_m = _v39_add_admin(tid, lbl)
        t, kb = view_admins_v39(res_m)
        pro_tg_api("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return True

    if low.startswith("/deladmin"):
        nums = re.findall(r"\d{5,15}", txt)
        if not nums:
            pro_tg_api("sendMessage", {"chat_id": cid, "text": "⚠️ اكتب الأمر مع الآيدي هكذا:\n<code>/deladmin 123456789</code>", "parse_mode": "HTML"})
            return True
        res_m = _v39_del_admin(int(nums[0]))
        t, kb = view_admins_v39(res_m)
        pro_tg_api("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return True

    if low in ("/admins", "/admin"):
        t, kb = view_admins_v39()
        pro_tg_api("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
        return True

    # 2) Interactive waiting for admin ID (after pressing ➕ رفع أدمن جديد)
    ts_w = _V39_WAIT_ADMIN.get(uid)
    if ts_w and (time.time() - ts_w) <= 300.0:
        if low in ("إلغاء", "الغاء", "cancel", "/cancel"):
            _V39_WAIT_ADMIN.pop(uid, None)
            t, kb = view_admins_v39("تم إلغاء رفع الأدمن.")
            pro_tg_api("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
            return True
        target_uid = 0
        lbl = ""
        fwd = msg.get("forward_from") or {}
        if isinstance(fwd, dict) and fwd.get("id"):
            target_uid = int(fwd["id"])
            lbl = str(fwd.get("username") or fwd.get("first_name") or "")
        else:
            nums = re.findall(r"\d{5,15}", txt)
            if nums:
                target_uid = int(nums[0])
        if target_uid > 0:
            _V39_WAIT_ADMIN.pop(uid, None)
            res_m = _v39_add_admin(target_uid, lbl)
            t, kb = view_admins_v39(res_m)
            pro_tg_api("sendMessage", {"chat_id": cid, "text": t, "parse_mode": "HTML", "reply_markup": kb})
            return True
        if not txt.startswith("/"):
            pro_tg_api("sendMessage", {"chat_id": cid, "text": "⚠️ لم أجد آيدي رقمي صحيح. أرسل الآيدي بالأرقام أو أعد توجيه رسالة من الشخص (أو اكتب إلغاء).", "parse_mode": "HTML"})
            return True
    elif ts_w:
        _V39_WAIT_ADMIN.pop(uid, None)

    return False


def _v39_filter_updates_list(updates: list) -> list:
    global _V39_MIN_OFFSET
    if not isinstance(updates, list) or not updates:
        return updates
    kept = []
    for u in updates:
        if not isinstance(u, dict):
            kept.append(u)
            continue
        uid_upd = int(u.get("update_id") or 0)
        if uid_upd > 0:
            if uid_upd in _V39_SEEN_UPDATES:
                _V39_MIN_OFFSET = max(_V39_MIN_OFFSET, uid_upd + 1)
                continue
        # Check private message
        msg = u.get("message") or u.get("edited_message")
        if isinstance(msg, dict):
            chat = msg.get("chat") or {}
            if str(chat.get("type") or "") == "private":
                frm = msg.get("from") or {}
                uid = int(frm.get("id") or 0)
                uname = str(frm.get("username") or "")
                cid = int(chat.get("id") or uid)
                if not _v39_is_authorized(uid, uname):
                    if uid_upd > 0:
                        _V39_SEEN_UPDATES.add(uid_upd)
                        _V39_MIN_OFFSET = max(_V39_MIN_OFFSET, uid_upd + 1)
                    _v39_stranger_reply(cid)
                    continue
                if _v39_handle_owner_dm_command(msg):
                    if uid_upd > 0:
                        _V39_SEEN_UPDATES.add(uid_upd)
                        _V39_MIN_OFFSET = max(_V39_MIN_OFFSET, uid_upd + 1)
                    continue
        # Check private callback query
        cb = u.get("callback_query")
        if isinstance(cb, dict):
            frm = cb.get("from") or {}
            uid = int(frm.get("id") or 0)
            uname = str(frm.get("username") or "")
            cmsg = cb.get("message") or {}
            chat = cmsg.get("chat") or {}
            if str(chat.get("type") or "private") == "private" and not _v39_is_authorized(uid, uname):
                if uid_upd > 0:
                    _V39_SEEN_UPDATES.add(uid_upd)
                    _V39_MIN_OFFSET = max(_V39_MIN_OFFSET, uid_upd + 1)
                dev_h = _v39_dev_handle()
                try:
                    pro_tg_api("answerCallbackQuery", {"callback_query_id": cb.get("id", ""), "text": f"🔒 البوت مخصص للمطور ({dev_h}) والإدارة فقط.", "show_alert": True})
                except Exception:
                    pass
                cid = int(chat.get("id") or uid)
                if cid > 0:
                    _v39_stranger_reply(cid)
                continue
        kept.append(u)
    if len(_V39_SEEN_UPDATES) > 400:
        _V39_SEEN_UPDATES.clear()
    return kept


def _v39_clean_dm_kb(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return payload
    rm = payload.get("reply_markup")
    if not isinstance(rm, dict):
        return payload
    kb = rm.get("inline_keyboard")
    if not isinstance(kb, list) or not kb:
        return payload
    # Only touch DM keyboards (never touch channel messages!)
    cid_s = str(payload.get("chat_id") or "").strip()
    if cid_s.startswith("@") or cid_s.startswith("-100"):
        return payload

    new_kb = []
    all_cbs = set()
    for row in kb:
        if not isinstance(row, list):
            continue
        new_row = []
        for btn in row:
            if not isinstance(btn, dict):
                continue
            cb = str(btn.get("callback_data") or "")
            if cb in _V39_HIDE_CBS or any(cb.startswith(p) for p in _V39_HIDE_PREFIXES):
                continue
            new_row.append(btn)
            if cb:
                all_cbs.add(cb)
        if new_row:
            new_kb.append(new_row)

    # Inject clean Admin Management button in Home / Admin panel
    is_home_or_admin = ("apexui:dna" in all_cbs) or ("apexui:health" in all_cbs and "apexui:home" in all_cbs)
    if is_home_or_admin and "apexui:admins_v39" not in all_cbs:
        ins_row = [{"text": "👮 إدارة الأدمنية (قفل الخاص)", "callback_data": "apexui:admins_v39"}]
        if "apexui:omega" in all_cbs and len(new_kb) >= 3:
            new_kb.insert(3, ins_row)
        else:
            new_kb.insert(max(len(new_kb) - 1, 0), ins_row)

    new_pl = dict(payload)
    new_rm = dict(rm)
    new_rm["inline_keyboard"] = new_kb
    new_pl["reply_markup"] = new_rm
    return new_pl


def _v39_should_block_dm_noise(method: str, payload: dict) -> bool:
    if method != "sendMessage" or not isinstance(payload, dict):
        return False
    cid_s = str(payload.get("chat_id") or "").strip()
    if not cid_s or cid_s.startswith("@") or cid_s.startswith("-100"):
        return False
    try:
        cid_i = int(cid_s)
    except Exception:
        return False
    txt = str(payload.get("text") or "")
    # Never send VIP expiry/subscription DMs to anyone
    if any(k in txt for k in ("ينتهي اشتراك", "تجديد الاشتراك", "انتهى اشتراك", "اشتراكك في VIP")):
        return True
    # Block unauthorized strangers from receiving anything except our official lock notice
    if not _v39_is_authorized(cid_i, ""):
        if "مخصص فقط للمطور" not in txt:
            return True
    return False


# Wrap keyboard cleaner into existing v37/v38 chain
if callable(globals().get("_v37_inject_kb")) and not getattr(_v37_inject_kb, "_v39_wrapped", False):
    _v39_orig_inj = _v37_inject_kb
    def _v37_inject_kb(payload):
        return _v39_clean_dm_kb(_v39_orig_inj(payload))
    _v37_inject_kb._v39_wrapped = True


# Wrap pro_tg_api to enforce DM noise filter + clean keyboards + getUpdates guard
if callable(globals().get("pro_tg_api")) and not getattr(pro_tg_api, "_v39_wrapped", False):
    _v39_orig_ptg = pro_tg_api
    def pro_tg_api(method, payload=None, *args, **kwargs):
        global _V39_MIN_OFFSET
        if method == "getUpdates" and isinstance(payload, dict) and _V39_MIN_OFFSET > 0:
            payload = dict(payload)
            payload["offset"] = max(int(payload.get("offset") or 0), _V39_MIN_OFFSET)
        if isinstance(payload, dict):
            if _v39_should_block_dm_noise(method, payload):
                return {"ok": True, "v39_dm_filtered": True}
            if method in ("sendMessage", "editMessageText"):
                payload = _v39_clean_dm_kb(payload)
        res = _v39_orig_ptg(method, payload, *args, **kwargs)
        if method == "getUpdates" and isinstance(res, dict) and isinstance(res.get("result"), list):
            res = dict(res)
            res["result"] = _v39_filter_updates_list(res["result"])
        return res
    pro_tg_api._v39_wrapped = True


# Wrap publish_period_report so Owner ALWAYS gets Daily/Weekly/Monthly reports in DM while channels keep working
if callable(globals().get("publish_period_report")) and not getattr(publish_period_report, "_v39_wrapped", False):
    _v39_orig_pub_rep = publish_period_report
    def publish_period_report(period: str = "daily", target: str = "both"):
        res = _v39_orig_pub_rep(period, target)
        try:
            now_d = datetime.datetime.now(_V39_BG_TZ)
            pkey = now_d.strftime("%Y-%m-%d") if period == "daily" else (now_d.strftime("%Y-W%W") if period == "weekly" else now_d.strftime("%Y-%m"))
            skey = f"v39_owner_rep_{period}"
            if get_setting(skey, "") != pkey:
                rep_txt = CHM.build_period_report_text(period, CHM.get_channel_cfg("public"))
                if rep_txt:
                    for oid in _v39_owner_ids():
                        pro_tg_api("sendMessage", {"chat_id": int(oid), "text": rep_txt, "parse_mode": "HTML"})
                    set_setting(skey, pkey)
        except Exception:
            pass
        return res
    publish_period_report._v39_wrapped = True


# Force DM-quiet defaults and hook runtime handlers inside tg_relay_bot.py
if callable(globals().get("install")) and not getattr(install, "_v39_wrapped", False):
    _v39_orig_install = install
    def install(ns):
        res = _v39_orig_install(ns)
        _V39_NS_REF.clear()
        _V39_NS_REF.update(ns)
        # Lock private DM signals & force-sub OFF permanently
        try:
            set_setting("private_signals", "0")
            set_setting("notify_owner_training", "0")
            set_setting("fsub_enabled", "0")
            set_setting("force_sub", "0")
            acl = ns.get("ACL") or STATE.get("acl")
            if acl and hasattr(acl, "set_setting"):
                acl.set_setting("private_signals", "0")
                acl.set_setting("notify_owner_training", "0")
        except Exception:
            pass

        # Hook ns["tg_call"] (primary polling & sending bridge in tg_relay_bot.py)
        orig_tc = ns.get("tg_call")
        if callable(orig_tc) and not getattr(orig_tc, "_v39_wrapped", False):
            def _v39_tg_call(method, data=None, *args, **kwargs):
                global _V39_MIN_OFFSET
                if method == "getUpdates" and isinstance(data, dict) and _V39_MIN_OFFSET > 0:
                    data = dict(data)
                    data["offset"] = max(int(data.get("offset") or 0), _V39_MIN_OFFSET)
                if isinstance(data, dict):
                    if _v39_should_block_dm_noise(method, data):
                        return {"ok": True, "v39_dm_filtered": True}
                    if method in ("sendMessage", "editMessageText"):
                        data = _v39_clean_dm_kb(data)
                out = orig_tc(method, data, *args, **kwargs)
                if method == "getUpdates" and isinstance(out, dict) and isinstance(out.get("result"), list):
                    out = dict(out)
                    out["result"] = _v39_filter_updates_list(out["result"])
                return out
            _v39_tg_call._v39_wrapped = True
            ns["tg_call"] = _v39_tg_call

        # Secondary belt-and-suspenders guard on message & callback handlers in ns
        for hname in ("handle_message", "process_message", "on_message", "handle_text", "handle_command"):
            orig_h = ns.get(hname)
            if callable(orig_h) and not getattr(orig_h, "_v39_wrapped", False):
                def _make_msg_guard(fn):
                    def _guarded(msg, *args, **kwargs):
                        if isinstance(msg, dict):
                            chat = msg.get("chat") or {}
                            if str(chat.get("type") or "") == "private":
                                frm = msg.get("from") or {}
                                uid = int(frm.get("id") or 0)
                                uname = str(frm.get("username") or "")
                                cid = int(chat.get("id") or uid)
                                mid = int(msg.get("message_id") or 0)
                                mkey = (cid, mid)
                                if not _v39_is_authorized(uid, uname):
                                    if mkey not in _V39_SEEN_MSGS:
                                        _V39_SEEN_MSGS.add(mkey)
                                        _v39_stranger_reply(cid)
                                    return None
                                if _v39_handle_owner_dm_command(msg):
                                    return None
                        return fn(msg, *args, **kwargs)
                    _guarded._v39_wrapped = True
                    return _guarded
                ns[hname] = _make_msg_guard(orig_h)

        orig_cb = ns.get("handle_callback")
        if callable(orig_cb) and not getattr(orig_cb, "_v39_wrapped", False):
            def _v39_guarded_cb(cb, *args, **kwargs):
                if isinstance(cb, dict):
                    frm = cb.get("from") or {}
                    uid = int(frm.get("id") or 0)
                    uname = str(frm.get("username") or "")
                    cmsg = cb.get("message") or {}
                    chat = cmsg.get("chat") or {}
                    if str(chat.get("type") or "private") == "private" and not _v39_is_authorized(uid, uname):
                        dev_h = _v39_dev_handle()
                        try:
                            pro_tg_api("answerCallbackQuery", {"callback_query_id": cb.get("id", ""), "text": f"🔒 البوت مخصص للمطور ({dev_h}) والإدارة فقط.", "show_alert": True})
                        except Exception:
                            pass
                        cid = int(chat.get("id") or uid)
                        if cid > 0:
                            _v39_stranger_reply(cid)
                        return None
                return orig_cb(cb, *args, **kwargs)
            _v39_guarded_cb._v39_wrapped = True
            ns["handle_callback"] = _v39_guarded_cb

        return res
    install._v39_wrapped = True



# [APEX_UPGRADE_V40_DM_ALERTS]
_V40_STRANGER_REPLY_CD = {}
_V40_STRANGER_NOTIFY_CD = {}
_V40_PULSE_STARTED = False


def _v40_raw_tg_send(method: str, payload: dict):
    """Send directly via original unwrapped pro_tg_api so lock notices & owner alerts are NEVER filtered."""
    fn = globals().get("_v39_orig_ptg") or globals().get("pro_tg_api")
    if callable(fn):
        return fn(method, payload)
    return {"ok": False, "error": "no_tg_api"}


def _v40_stranger_reply(chat_id: int, frm: dict = None, user_text: str = "") -> None:
    try:
        cid = int(chat_id)
    except Exception:
        return
    if cid <= 0:
        return
    now = time.time()
    last_r = _V40_STRANGER_REPLY_CD.get(cid, 0.0)
    if (now - last_r) < 3.5:
        return
    _V40_STRANGER_REPLY_CD[cid] = now
    if len(_V40_STRANGER_REPLY_CD) > 300:
        _V40_STRANGER_REPLY_CD.clear()

    dev_h = _v39_dev_handle()
    dev_u = dev_h.lstrip("@")
    txt = (
        "🔒 <b>عذراً، هذا البوت مخصص فقط للمطور.</b>\n\n"
        f"👨‍💻 <b>معرّف المطور:</b> {html.escape(dev_h)}"
    )
    kb = {"inline_keyboard": [[{"text": f"👨‍💻 التواصل مع المطور {dev_h}", "url": f"https://t.me/{dev_u}"}]]}
    try:
        res = _v40_raw_tg_send("sendMessage", {"chat_id": cid, "text": txt, "parse_mode": "HTML", "reply_markup": kb})
        print(f"[V40_STRANGER_REPLY] cid={cid} ok={res.get('ok')} desc={res.get('description', '')}", flush=True)
    except Exception as _ex:
        print(f"[V40_STRANGER_ERR] cid={cid} err={_ex}", flush=True)

    # Notify owner once per hour per stranger with 1-tap Promote Admin button
    try:
        import apex_v40_alerts as _v40a
        if _v40a.is_alert_enabled("stranger_alert"):
            last_n = _V40_STRANGER_NOTIFY_CD.get(cid, 0.0)
            if (now - last_n) >= 3600.0:
                _V40_STRANGER_NOTIFY_CD[cid] = now
                fn_s = html.escape(str((frm or {}).get("first_name") or "مستخدم"))
                un_s = str((frm or {}).get("username") or "").strip()
                un_lbl = f"@{html.escape(un_s)}" if un_s else "بدون معرف"
                ut_lbl = html.escape(str(user_text or "/start")[:80])
                ntxt = (
                    "🚨 <b>محاولة دخول شخص غريب للبوت:</b>\n"
                    f"<blockquote>• الاسم: <b>{fn_s}</b> ({un_lbl})\n"
                    f"• الآيدي: <code>{cid}</code>\n"
                    f"• الرسالة: <code>{ut_lbl}</code>\n"
                    "• الإجراء: تم الرد عليه تلقائياً بأن البوت مخصص للمطور فقط 🔒</blockquote>"
                )
                nkb = {"inline_keyboard": [[{"text": f"➕ رفعه أدمن ({cid})", "callback_data": f"apexui:v40addadm:{cid}"}]]}
                for oid in _v39_owner_ids():
                    _v40_raw_tg_send("sendMessage", {"chat_id": int(oid), "text": ntxt, "parse_mode": "HTML", "reply_markup": nkb})
    except Exception:
        pass


def _v40_intercept_update(u: dict) -> bool:
    """Intercept ANY incoming private Telegram update before legacy handlers run."""
    if not isinstance(u, dict):
        return False
    try:
        # 1) Private message / edited_message
        msg = u.get("message") or u.get("edited_message")
        if isinstance(msg, dict):
            chat = msg.get("chat") or {}
            if str(chat.get("type") or "") == "private":
                frm = msg.get("from") or {}
                uid = int(frm.get("id") or 0)
                uname = str(frm.get("username") or "")
                cid = int(chat.get("id") or uid)
                utxt = str(msg.get("text") or "")
                if not _v39_is_authorized(uid, uname):
                    _v40_stranger_reply(cid, frm=frm, user_text=utxt)
                    return True
                if _v39_handle_owner_dm_command(msg):
                    return True
                return False

        # 2) Private callback query
        cb = u.get("callback_query")
        if isinstance(cb, dict):
            frm = cb.get("from") or {}
            uid = int(frm.get("id") or 0)
            uname = str(frm.get("username") or "")
            cmsg = cb.get("message") or {}
            chat = cmsg.get("chat") or {}
            if str(chat.get("type") or "private") == "private" and not _v39_is_authorized(uid, uname):
                dev_h = _v39_dev_handle()
                try:
                    _v40_raw_tg_send("answerCallbackQuery", {
                        "callback_query_id": cb.get("id", ""),
                        "text": f"🔒 هذا البوت مخصص فقط للمطور ({dev_h}).",
                        "show_alert": True,
                    })
                except Exception:
                    pass
                cid = int(chat.get("id") or uid)
                if cid > 0:
                    _v40_stranger_reply(cid, frm=frm, user_text=str(cb.get("data") or "button"))
                return True
    except Exception as _ex:
        print(f"[V40_INTERCEPT_ERR] {_ex}", flush=True)
    return False


# Upgrade Layer-2 DM blocker so ANY blocked reply to a stranger ALWAYS sends the lock message instead of silence
def _v39_should_block_dm_noise(method: str, payload: dict) -> bool:
    if method != "sendMessage" or not isinstance(payload, dict):
        return False
    cid_s = str(payload.get("chat_id") or "").strip()
    if not cid_s or cid_s.startswith("@") or cid_s.startswith("-100"):
        return False
    try:
        cid_i = int(cid_s)
    except Exception:
        return False
    txt = str(payload.get("text") or "")
    if any(k in txt for k in ("ينتهي اشتراك", "تجديد الاشتراك", "انتهى اشتراك", "اشتراكك في VIP")):
        return True
    if not _v39_is_authorized(cid_i, ""):
        if "مخصص فقط للمطور" not in txt:
            _v40_stranger_reply(cid_i)
            return True
    return False


def _v40_inject_alerts_btn(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return payload
    rm = payload.get("reply_markup")
    if not isinstance(rm, dict):
        return payload
    kb = rm.get("inline_keyboard")
    if not isinstance(kb, list) or not kb:
        return payload
    cid_s = str(payload.get("chat_id") or "").strip()
    if cid_s.startswith("@") or cid_s.startswith("-100"):
        return payload
    cbs = {b.get("callback_data", "") for row in kb if isinstance(row, list) for b in row if isinstance(b, dict)}
    if "apexui:v40alerts" in cbs:
        return payload
    if ("apexui:omega:rejects" in cbs) or ("apexui:admins_v39:add" in cbs):
        new_kb = list(kb)
        new_kb.insert(max(len(new_kb) - 1, 0), [{"text": "🔔 تنبيهات الخاص المهمة", "callback_data": "apexui:v40alerts"}])
        new_pl = dict(payload)
        new_rm = dict(rm)
        new_rm["inline_keyboard"] = new_kb
        new_pl["reply_markup"] = new_rm
        return new_pl
    return payload


if callable(globals().get("_v37_inject_kb")) and not getattr(_v37_inject_kb, "_v40_wrapped", False):
    _v40_orig_inj = _v37_inject_kb
    def _v37_inject_kb(payload):
        return _v40_inject_alerts_btn(_v40_orig_inj(payload))
    _v37_inject_kb._v40_wrapped = True


def _v40_handle_omega_alert_event(ev: dict) -> None:
    try:
        import apex_v40_alerts as _v40a
        cat = str(ev.get("category") or "risk_guard")
        if not _v40a.is_alert_enabled(cat):
            return
        txt = str(ev.get("text") or "").strip()
        if not txt:
            return
        for oid in _v39_owner_ids():
            _v40_raw_tg_send("sendMessage", {"chat_id": int(oid), "text": txt, "parse_mode": "HTML"})
    except Exception as _ex:
        print(f"[V40_ALERT_SEND_ERR] {_ex}", flush=True)


def _v40_pulse_loop() -> None:
    while True:
        time.sleep(300)
        try:
            import apex_v40_alerts as _v40a
            if not _v40a.is_alert_enabled("pulse_4h"):
                continue
            now_ts = time.time()
            last_p = float(get_setting("v40_last_pulse_ts", "0") or 0.0)
            if (now_ts - last_p) >= 14400.0:
                txt = _v40a.build_4h_pulse_text()
                for oid in _v39_owner_ids():
                    _v40_raw_tg_send("sendMessage", {"chat_id": int(oid), "text": txt, "parse_mode": "HTML"})
                set_setting("v40_last_pulse_ts", str(int(now_ts)))
        except Exception:
            pass


if callable(globals().get("install")) and not getattr(install, "_v40_wrapped", False):
    _v40_orig_install = install
    def install(ns):
        global _V40_PULSE_STARTED
        res = _v40_orig_install(ns)
        # Export direct incoming-update guard into tg_relay_bot.py globals
        ns["_v40_intercept_update"] = _v40_intercept_update

        # Also wrap any tg_relay_bot.py polling/update function names dynamically
        for fname in ("handle_update", "process_update", "dispatch_update"):
            ofn = ns.get(fname)
            if callable(ofn) and not getattr(ofn, "_v40_wrapped", False):
                def _make_upd_wrap(fn):
                    def _wrapped(u, *args, **kwargs):
                        if _v40_intercept_update(u):
                            return None
                        return fn(u, *args, **kwargs)
                    _wrapped._v40_wrapped = True
                    return _wrapped
                ns[fname] = _make_upd_wrap(ofn)

        # Route OMEGA_ALERT directly to Owner DM (never paused, never hits channels)
        orig_de = ns.get("dispatch_event")
        if callable(orig_de) and not getattr(orig_de, "_v40_wrapped", False):
            def _v40_dispatch_event(ev):
                if isinstance(ev, dict) and str(ev.get("type") or "").upper() == "OMEGA_ALERT":
                    _v40_handle_omega_alert_event(ev)
                    return {"ok": True, "v40_owner_alert": True}
                return orig_de(ev)
            _v40_dispatch_event._v40_wrapped = True
            ns["dispatch_event"] = _v40_dispatch_event

        if not _V40_PULSE_STARTED:
            _V40_PULSE_STARTED = True
            threading.Thread(target=_v40_pulse_loop, daemon=True).start()
        return res
    install._v40_wrapped = True


# [APEX_UPGRADE_V42_CLEAN_CHANNELS]
def _v42_slot_from_chat(chat_id_str: str) -> str:
    cid_s = str(chat_id_str or "").strip()
    try:
        pub_cid = str((CHM.get_channel_cfg("public") or {}).get("chat_id") or STATE.get("channel_id") or "").strip()
        vip_cid = str((CHM.get_channel_cfg("vip") or {}).get("chat_id") or "").strip()
        if vip_cid and cid_s == vip_cid:
            return "vip"
        if pub_cid and cid_s == pub_cid:
            return "public"
    except Exception:
        pass
    return "public"


def _v42_inject_sl_buttons(payload: dict) -> dict:
    if not isinstance(payload, dict):
        return payload
    rm = payload.get("reply_markup")
    if not isinstance(rm, dict):
        return payload
    kb = rm.get("inline_keyboard")
    if not isinstance(kb, list) or not kb:
        return payload
    cid_s = str(payload.get("chat_id") or "").strip()
    if cid_s.startswith("@") or cid_s.startswith("-100"):
        return payload

    cbs = {b.get("callback_data", "") for row in kb if isinstance(row, list) for b in row if isinstance(b, dict)}
    if any(c.startswith("apexui:v42sl:") for c in cbs):
        return payload

    try:
        import apex_v42_channel_clean as _v42
    except Exception:
        return payload

    if "apexui:channels" in cbs and ("apexui:ask:set_ch_public" in cbs or "apexui:ask:set_ch_vip" in cbs):
        slot = "vip" if "apexui:ask:set_ch_vip" in cbs else "public"
        hid = _v42.is_sl_hidden(slot)
        btn = [{
            "text": ("⛔️ تحديثات الستوب: 🔴 مخفي" if hid else "⛔️ تحديثات الستوب: 🟢 شغّال"),
            "callback_data": f"apexui:v42sl:tog:{slot}",
        }]
        new_kb = list(kb)
        new_kb.insert(1, btn)
        new_pl = dict(payload)
        new_rm = dict(rm)
        new_rm["inline_keyboard"] = new_kb
        new_pl["reply_markup"] = new_rm
        return new_pl

    if any(c.startswith("apexui:pubset:") for c in cbs):
        any_hid = _v42.are_any_sl_hidden()
        btn = [{
            "text": ("⛔️ تحديثات الستوب بالقنوات: 🔴 مخفي — اضغط للإظهار" if any_hid else "⛔️ تحديثات الستوب بالقنوات: 🟢 ظاهرة — اضغط للإخفاء"),
            "callback_data": "apexui:v42sl:tog:all",
        }]
        new_kb = list(kb)
        new_kb.insert(max(len(new_kb) - 1, 0), btn)
        new_pl = dict(payload)
        new_rm = dict(rm)
        new_rm["inline_keyboard"] = new_kb
        new_pl["reply_markup"] = new_rm
        return new_pl

    return payload


if callable(globals().get("_v37_inject_kb")) and not getattr(_v37_inject_kb, "_v42_wrapped", False):
    _v42_orig_inj = _v37_inject_kb
    def _v37_inject_kb(payload):
        return _v42_inject_sl_buttons(_v42_orig_inj(payload))
    _v37_inject_kb._v42_wrapped = True


if callable(globals().get("_send_to_channel")) and not getattr(_send_to_channel, "_v42_wrapped", False):
    _v42_orig_send_ch = _send_to_channel
    def _send_to_channel(cfg, *args, **kwargs):
        try:
            import apex_v42_channel_clean as _v42
            slot = str((cfg or {}).get("slot") or "").lower().strip()
            if not slot:
                slot = _v42_slot_from_chat(str((cfg or {}).get("chat_id") or ""))
            rep_id = kwargs.get("reply_to_message_id") or kwargs.get("reply_to")
            if rep_id is None:
                for val in args:
                    if isinstance(val, int) and val > 0:
                        rep_id = val
                        break

            new_args = list(args)
            new_kwargs = dict(kwargs)
            transformed = False
            for idx, val in enumerate(new_args):
                if isinstance(val, str) and len(val.strip()) >= 3:
                    ntxt, changed = _v42.transform_channel_text(val, slot, reply_id=rep_id)
                    if changed:
                        if ntxt is None:
                            return {"ok": True, "skipped": "v42_filtered_or_dedup"}
                        new_args[idx] = ntxt
                        transformed = True
                        break
            if (not transformed) and isinstance(new_kwargs.get("text"), str):
                ntxt, changed = _v42.transform_channel_text(new_kwargs["text"], slot, reply_id=rep_id)
                if changed:
                    if ntxt is None:
                        return {"ok": True, "skipped": "v42_filtered_or_dedup"}
                    new_kwargs["text"] = ntxt

            _v42.set_in_channel_send(True)
            try:
                return _v42_orig_send_ch(cfg, *new_args, **new_kwargs)
            finally:
                _v42.set_in_channel_send(False)
        except Exception:
            return _v42_orig_send_ch(cfg, *args, **kwargs)
    _send_to_channel._v42_wrapped = True


def _v42_filter_channel_payload(method: str, payload):
    if method == "sendMessage" and isinstance(payload, dict):
        cid_s = str(payload.get("chat_id") or "").strip()
        if cid_s.startswith("-100") or cid_s.startswith("@"):
            try:
                import apex_v42_channel_clean as _v42
                if not _v42.is_in_channel_send():
                    slot = _v42_slot_from_chat(cid_s)
                    rep_id = payload.get("reply_to_message_id")
                    ntxt, changed = _v42.transform_channel_text(str(payload.get("text") or ""), slot, reply_id=rep_id)
                    if changed:
                        if ntxt is None:
                            return None, True
                        new_pl = dict(payload)
                        new_pl["text"] = ntxt
                        return new_pl, False
            except Exception:
                pass
    return payload, False


if callable(globals().get("pro_tg_api")) and not getattr(pro_tg_api, "_v42_wrapped", False):
    _v42_orig_ptg = pro_tg_api
    def pro_tg_api(method, payload=None, *args, **kwargs):
        payload, skip = _v42_filter_channel_payload(method, payload)
        if skip:
            return {"ok": True, "skipped": "v42_filtered_or_dedup"}
        return _v42_orig_ptg(method, payload, *args, **kwargs)
    pro_tg_api._v42_wrapped = True


if callable(globals().get("install")) and not getattr(install, "_v42_wrapped", False):
    _v42_orig_install = install
    def install(ns):
        res = _v42_orig_install(ns)

        # Seal direct tg_call("sendMessage") path in tg_relay_bot.py
        orig_tc = ns.get("tg_call")
        if callable(orig_tc) and not getattr(orig_tc, "_v42_wrapped", False):
            def _v42_tg_call(method, data=None, *args, **kwargs):
                data, skip = _v42_filter_channel_payload(method, data)
                if skip:
                    return {"ok": True, "skipped": "v42_filtered_or_dedup"}
                return orig_tc(method, data, *args, **kwargs)
            _v42_tg_call._v42_wrapped = True
            ns["tg_call"] = _v42_tg_call

        orig_de = ns.get("dispatch_event")
        if callable(orig_de) and not getattr(orig_de, "_v42_wrapped", False):
            def _v42_dispatch_event(ev):
                try:
                    import apex_v42_channel_clean as _v42
                    _v42.set_event_ctx(ev)
                except Exception:
                    _v42 = None
                try:
                    out = orig_de(ev)
                finally:
                    if _v42 is not None:
                        _v42.set_event_ctx(None)
                try:
                    if _v42 is not None and isinstance(ev, dict) and str(ev.get("type") or "").upper() == "TRADE_UPDATE":
                        dm_txt = _v42.format_dev_trade_dm(ev)
                        if dm_txt and _v42.should_send_dev_dm(ev):
                            send_fn = globals().get("_v40_raw_tg_send") or pro_tg_api
                            for oid in _v39_owner_ids():
                                send_fn("sendMessage", {"chat_id": int(oid), "text": dm_txt, "parse_mode": "HTML"})
                except Exception as _ex42:
                    print(f"[V42_DEV_DM_ERR] {_ex42}", flush=True)
                return out
            _v42_dispatch_event._v42_wrapped = True
            ns["dispatch_event"] = _v42_dispatch_event
        return res
    install._v42_wrapped = True

# [APEX_FIX_V43_2_DECOUPLE]
import json as _v43_json
import os as _v43_os
import pathlib as _v43_pl
import sqlite3 as _v43_sql
import threading as _v43_th
import requests as _v43_req
from requests.adapters import HTTPAdapter as _v43_HTTPAdapter

_V43_TLS = _v43_th.local()
_V43_SESS = None


def _v43_mark_pubset(data):
    _V43_TLS.pubset_data = str(data or "")


def _v43_mark_ch_edit(data):
    d = str(data or "").lower()
    if "vip" in d:
        _V43_TLS.ch_edit_slot = "vip"
    elif "public" in d:
        _V43_TLS.ch_edit_slot = "public"


def _v43_get_token_and_proxy():
    tok = str(
        globals().get("BOT_TOKEN")
        or globals().get("TG_TOKEN")
        or globals().get("TOKEN")
        or _v43_os.getenv("TELEGRAM_BOT_TOKEN")
        or _v43_os.getenv("BOT_TOKEN")
        or _v43_os.getenv("TG_TOKEN")
        or ""
    ).strip()
    ut = str(_v43_os.getenv("USE_TOR") or "").strip().lower()
    prx = str(_v43_os.getenv("TOR_PROXY") or "").strip()
    env_p = _v43_pl.Path.home() / "Trading_bot_777" / ".env"
    if env_p.exists():
        for ln in env_p.read_text("utf-8", "ignore").splitlines():
            ln = ln.strip()
            if (not ln) or ln.startswith("#") or ("=" not in ln):
                continue
            k, v = ln.split("=", 1)
            k = k.strip()
            v = v.split("#", 1)[0].strip().strip('"').strip("'")
            if (not tok) and k in ("TELEGRAM_BOT_TOKEN", "BOT_TOKEN", "TG_TOKEN"):
                tok = v
            elif (not ut) and k == "USE_TOR":
                ut = v.lower()
            elif (not prx) and k == "TOR_PROXY":
                prx = v
    if not prx:
        prx = "socks5h://127.0.0.1:9050"
    use_tor = (ut in ("1", "true", "yes", "on")) or (ut == "")
    return tok, (prx if use_tor else "")


def _v43_direct_tg_send(payload):
    global _V43_SESS
    tok, prx = _v43_get_token_and_proxy()
    if not tok:
        return {"ok": False, "description": "missing bot token"}
    if _V43_SESS is None:
        s = _v43_req.Session()
        ad = _v43_HTTPAdapter(pool_connections=2, pool_maxsize=4)
        s.mount("https://", ad)
        s.mount("http://", ad)
        if prx:
            s.proxies = {"http": prx, "https": prx}
        _V43_SESS = s
    try:
        url = "https://api.telegram.org/bot" + tok + "/sendMessage"
        r = _V43_SESS.post(url, json=payload, timeout=18)
        return r.json()
    except Exception as ex:
        return {"ok": False, "description": str(ex)}


def _v43_handle_chtest_independent(data, cb_id):
    parts = str(data or "").split(":")
    slot = parts[2] if len(parts) >= 3 and parts[2] in ("public", "vip") else "public"
    cfg = CHM.get_channel_cfg(slot) or {}
    tcid = str(cfg.get("chat_id") or "").strip()
    if not tcid:
        pro_tg_api(
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "⚠️ اربط القناة أولاً!", "show_alert": True},
        )
        return
    px = 3700.0
    try:
        lt = _v43_pl.Path.home() / "Trading_bot_777" / "data" / "live_telemetry.json"
        if lt.exists():
            v = float(_v43_json.loads(lt.read_text("utf-8", "ignore")).get("price") or 0.0)
            if v > 1000.0:
                px = round(v, 2)
    except Exception:
        pass
    ev = {
        "type": "SIGNAL_OPEN",
        "trade_uid": "TEST",
        "side": "BUY",
        "symbol": "XAU/USD",
        "entry": px,
        "reentry": round(px - 3.2, 2),
        "tp1": round(px + 5.8, 2),
        "tp2": round(px + 11.5, 2),
        "tp3": round(px + 17.5, 2),
        "sl": round(px - 6.5, 2),
        "confidence": 85.0,
        "agree_pct": 85.0,
        "is_test": True,
    }
    try:
        fus = globals().get("FUS") or __import__("apex_fusion_engine")
        txt = CHM.format_signal_for_channel(ev, cfg, fus)
    except Exception as ex:
        pro_tg_api(
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": ("⚠️ خطأ تنسيق: " + str(ex))[:180], "show_alert": True},
        )
        return
    pl = {
        "chat_id": tcid,
        "text": txt,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
        "protect_content": bool(cfg.get("protect_content")),
        "disable_notification": bool(cfg.get("silent_mode")),
    }
    res = _v43_direct_tg_send(pl)
    lbl = "VIP الخاصة" if slot == "vip" else "العامة"
    if isinstance(res, dict) and res.get("ok"):
        pro_tg_api(
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": "✅ تم إرسال الفحص إلى قناة " + lbl + " فقط (مستقل عن النشر)"},
        )
    else:
        desc = str((res or {}).get("description") or "فشل الإرسال")
        pro_tg_api(
            "answerCallbackQuery",
            {"callback_query_id": cb_id, "text": ("⚠️ فشل الفحص: " + desc)[:180], "show_alert": True},
        )


def _v43_sync_pub_to_channels(pdata):
    pd = str(pdata or "").lower()
    dbp = str(_v43_pl.Path.home() / "Trading_bot_777" / "data" / "apex_pro_stats.db")
    with _v43_sql.connect(dbp, timeout=6) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        ps = dict(c.execute("SELECT k, v FROM pro_settings").fetchall())
        stop_cmds = (
            "apexui:pubset:off",
            "apexui:pubset:stop",
            "apexui:pubset:none",
            "apexui:pubset:both_off",
            "apexui:pubset:all_off",
            "apexui:pubset:pause",
            "apexui:pubset:pause_all",
            "apexui:pubset:kill",
            "apexui:pubset:master_off",
        )
        is_stop = (
            (pd in stop_cmds)
            or (pd.endswith(":0") and ("public" not in pd) and ("vip" not in pd))
            or (
                str(ps.get("pub_master", "1")) == "0"
                and ("tog" not in pd)
                and ("public" not in pd)
                and ("vip" not in pd)
                and ("only" not in pd)
                and ("on" not in pd)
                and (":1" not in pd)
            )
        )
        if is_stop:
            p_on, v_on, m_on = False, False, False
        else:
            p_on = str(ps.get("pub_public", "0")) == "1"
            v_on = str(ps.get("pub_vip", "0")) == "1"
            m_on = p_on or v_on
        pairs = (
            ("pub_public", "1" if p_on else "0"),
            ("pub_vip", "1" if v_on else "0"),
            ("pub_master", "1" if m_on else "0"),
            ("channel_enabled", "1" if m_on else "0"),
        )
        for k, v in pairs:
            c.execute("INSERT OR REPLACE INTO pro_settings (k, v) VALUES (?, ?)", (k, v))
        c.execute("UPDATE channels_cfg SET enabled=? WHERE slot=?", (1 if p_on else 0, "public"))
        c.execute("UPDATE channels_cfg SET enabled=? WHERE slot=?", (1 if v_on else 0, "vip"))
        c.commit()


def _v43_sync_channel_to_pub(slot):
    sl = "vip" if str(slot or "").lower() == "vip" else "public"
    dbp = str(_v43_pl.Path.home() / "Trading_bot_777" / "data" / "apex_pro_stats.db")
    with _v43_sql.connect(dbp, timeout=6) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        row = c.execute("SELECT enabled FROM channels_cfg WHERE slot=?", (sl,)).fetchone()
        en = bool(row and int(row[0] or 0) == 1)
        ps = dict(c.execute("SELECT k, v FROM pro_settings").fetchall())
        p_on = en if sl == "public" else (str(ps.get("pub_public", "0")) == "1")
        v_on = en if sl == "vip" else (str(ps.get("pub_vip", "0")) == "1")
        m_on = p_on or v_on
        pairs = (
            ("pub_public", "1" if p_on else "0"),
            ("pub_vip", "1" if v_on else "0"),
            ("pub_master", "1" if m_on else "0"),
            ("channel_enabled", "1" if m_on else "0"),
        )
        for k, v in pairs:
            c.execute("INSERT OR REPLACE INTO pro_settings (k, v) VALUES (?, ?)", (k, v))
        c.commit()


def _v43_flush_pending_sync():
    pd = getattr(_V43_TLS, "pubset_data", None)
    if pd:
        _V43_TLS.pubset_data = None
        try:
            _v43_sync_pub_to_channels(pd)
        except Exception as ex:
            print("[V43_2_SYNC_PUB_ERR]", ex, flush=True)
    sl = getattr(_V43_TLS, "ch_edit_slot", None)
    if sl in ("public", "vip"):
        _V43_TLS.ch_edit_slot = None
        try:
            _v43_sync_channel_to_pub(sl)
        except Exception as ex:
            print("[V43_2_SYNC_CH_ERR]", ex, flush=True)


def _v43_make_sync_wrap(orig_fn):
    def _wrapped(*args, **kwargs):
        _v43_flush_pending_sync()
        return orig_fn(*args, **kwargs)
    _wrapped._v43_2_wrapped = True
    return _wrapped


for _v43_fn_name in list(globals().keys()):
    _v43_fn = globals().get(_v43_fn_name)
    if callable(_v43_fn) and (not getattr(_v43_fn, "_v43_2_wrapped", False)):
        if _v43_fn_name in ("view_publish_control", "_edit_or_send", "_v37_inject_kb") or (
            _v43_fn_name.startswith("view_") and ("ch" in _v43_fn_name or "pub" in _v43_fn_name)
        ):
            globals()[_v43_fn_name] = _v43_make_sync_wrap(_v43_fn)

# [APEX_FIX_V43_3_TIME_12H]
import re as _v43_3_re

_V43_3_T24_RE = _v43_3_re.compile(r"(?<![:\d/.])([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d))?(?!\s*[صم]|[:\d.])")


def _v43_3_to_12h(txt):
    if not isinstance(txt, str) or ":" not in txt:
        return txt
    def _sub(m):
        h = int(m.group(1))
        mi = m.group(2)
        se = m.group(3)
        suf = "م" if h >= 12 else "ص"
        h12 = h % 12
        if h12 == 0:
            h12 = 12
        if se is not None:
            return f"{h12:02d}:{mi}:{se} {suf}"
        return f"{h12:02d}:{mi} {suf}"
    return _V43_3_T24_RE.sub(_sub, txt)


def _v43_3_wrap_private_time(method, payload):
    if method in ("sendMessage", "editMessageText") and isinstance(payload, dict):
        cid_s = str(payload.get("chat_id") or "").strip()
        if cid_s and (not cid_s.startswith("-100")) and (not cid_s.startswith("@")):
            txt = payload.get("text")
            if isinstance(txt, str) and ":" in txt:
                ntxt = _v43_3_to_12h(txt)
                if ntxt != txt:
                    new_pl = dict(payload)
                    new_pl["text"] = ntxt
                    return new_pl
    return payload


if callable(globals().get("pro_tg_api")) and not getattr(pro_tg_api, "_v43_3_t12", False):
    _v43_3_orig_ptg = pro_tg_api
    def pro_tg_api(method, payload=None, *args, **kwargs):
        payload = _v43_3_wrap_private_time(method, payload)
        return _v43_3_orig_ptg(method, payload, *args, **kwargs)
    pro_tg_api._v43_3_t12 = True


if callable(globals().get("install")) and not getattr(install, "_v43_3_t12", False):
    _v43_3_orig_install = install
    def install(ns):
        res = _v43_3_orig_install(ns)
        orig_tc = ns.get("tg_call")
        if callable(orig_tc) and not getattr(orig_tc, "_v43_3_t12", False):
            def _v43_3_tg_call(method, data=None, *args, **kwargs):
                data = _v43_3_wrap_private_time(method, data)
                return orig_tc(method, data, *args, **kwargs)
            _v43_3_tg_call._v43_3_t12 = True
            ns["tg_call"] = _v43_3_tg_call
        return res
    install._v43_3_t12 = True
