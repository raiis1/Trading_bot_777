#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v29.0 CHANNELS, CUSTOM FORMATTING & MULTI-PERIOD REPORTS ENGINE
Developer: @QQCQQC | Default Public Channel: @I6IlIl
"""
import re
import json
import html
import sqlite3
import pathlib
import datetime

HOME = pathlib.Path.home()
BOT_DIR = HOME / "Trading_bot_777"
DB_PATH = BOT_DIR / "data" / "apex_pro_stats.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
BAGHDAD_TZ = datetime.timezone(datetime.timedelta(hours=3))

DEFAULT_DEV = "@QQCQQC"
DEFAULT_PUBLIC_CH = "@I6IlIl"
BRAND_NAME = "نخبة الأسواق EX"


def now_bg() -> datetime.datetime:
    return datetime.datetime.now(BAGHDAD_TZ)


def _conn():
    c = sqlite3.connect(str(DB_PATH), timeout=15)
    c.execute("""
        CREATE TABLE IF NOT EXISTS channels_cfg (
            slot TEXT PRIMARY KEY,
            chat_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            invite_link TEXT DEFAULT '',
            enabled INTEGER DEFAULT 1,
            reports_enabled INTEGER DEFAULT 1,
            show_dev INTEGER DEFAULT 1,
            show_channel INTEGER DEFAULT 1,
            show_reentry INTEGER DEFAULT 1,
            show_en INTEGER DEFAULT 1,
            tp_count INTEGER DEFAULT 3,
            protect_content INTEGER DEFAULT 0,
            silent_mode INTEGER DEFAULT 0,
            dev_handle TEXT DEFAULT '',
            ch_label TEXT DEFAULT '',
            custom_footer TEXT DEFAULT ''
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS discovered_chats (
            chat_id TEXT PRIMARY KEY,
            title TEXT DEFAULT '',
            username TEXT DEFAULT '',
            chat_type TEXT DEFAULT 'channel',
            discovered_at TEXT NOT NULL
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS last_published_signal (
            slot TEXT PRIMARY KEY,
            tuid TEXT DEFAULT '',
            chat_id TEXT DEFAULT '',
            msg_id INTEGER DEFAULT 0,
            payload_json TEXT DEFAULT '{}',
            ts TEXT DEFAULT ''
        )
    """)
    c.execute(
        "INSERT OR IGNORE INTO channels_cfg(slot, chat_id, title, enabled, reports_enabled, show_dev, show_channel, show_reentry, show_en, tp_count, protect_content) "
        "VALUES('public', ?, 'القناة العامة', 1, 1, 1, 1, 1, 1, 3, 0)",
        (DEFAULT_PUBLIC_CH,),
    )
    c.execute(
        "INSERT OR IGNORE INTO channels_cfg(slot, chat_id, title, enabled, reports_enabled, show_dev, show_channel, show_reentry, show_en, tp_count, protect_content) "
        "VALUES('vip', '', 'قناة VIP الخاصة', 1, 1, 1, 0, 1, 1, 3, 1)",
    )
    c.commit()
    return c


_conn().close()

CFG_COLS = (
    "slot", "chat_id", "title", "invite_link", "enabled", "reports_enabled",
    "show_dev", "show_channel", "show_reentry", "show_en", "tp_count",
    "protect_content", "silent_mode", "dev_handle", "ch_label", "custom_footer",
)


def get_channel_cfg(slot: str) -> dict:
    slot = "vip" if slot == "vip" else "public"
    with _conn() as c:
        row = c.execute(f"SELECT {','.join(CFG_COLS)} FROM channels_cfg WHERE slot=?", (slot,)).fetchone()
    if not row:
        return {k: "" for k in CFG_COLS}
    d = dict(zip(CFG_COLS, row))
    for bk in ("enabled", "reports_enabled", "show_dev", "show_channel", "show_reentry", "show_en", "protect_content", "silent_mode"):
        d[bk] = bool(d[bk])
    d["tp_count"] = max(1, min(3, int(d.get("tp_count") or 3)))
    return d


def update_channel_cfg(slot: str, **kwargs) -> dict:
    slot = "vip" if slot == "vip" else "public"
    valid = {k: v for k, v in kwargs.items() if k in CFG_COLS and k != "slot"}
    if not valid:
        return get_channel_cfg(slot)
    sets = ", ".join(f"{k}=?" for k in valid)
    vals = [int(v) if isinstance(v, bool) else v for v in valid.values()] + [slot]
    with _conn() as c:
        c.execute(f"UPDATE channels_cfg SET {sets} WHERE slot=?", vals)
        c.commit()
    return get_channel_cfg(slot)


def toggle_channel_flag(slot: str, flag: str) -> dict:
    cur = get_channel_cfg(slot)
    if flag == "tp_count":
        nxt = 1 if cur["tp_count"] >= 3 else cur["tp_count"] + 1
        return update_channel_cfg(slot, tp_count=nxt)
    if flag in cur and isinstance(cur[flag], bool):
        return update_channel_cfg(slot, **{flag: not cur[flag]})
    return cur


def record_discovered_chat(chat_id, title: str = "", username: str = "", chat_type: str = "channel"):
    if not chat_id:
        return
    with _conn() as c:
        c.execute(
            "INSERT OR REPLACE INTO discovered_chats(chat_id, title, username, chat_type, discovered_at) VALUES(?,?,?,?,?)",
            (str(chat_id), (title or "")[:80], (username or "").lstrip("@"), chat_type or "channel", now_bg().strftime("%Y-%m-%d %H:%M:%S")),
        )
        c.commit()


def list_discovered_chats(limit: int = 8) -> list:
    with _conn() as c:
        rows = c.execute(
            "SELECT chat_id, title, username, chat_type FROM discovered_chats ORDER BY discovered_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [{"chat_id": r[0], "title": r[1] or r[0], "username": r[2], "type": r[3]} for r in rows]


def save_last_published(slot: str, tuid: str, chat_id: str, msg_id: int, ev: dict):
    try:
        clean_ev = {k: ev.get(k) for k in ("symbol", "side", "entry", "sl", "tp1", "tp2", "tp3", "reentry", "trade_id", "trade_uid") if ev.get(k) is not None}
        with _conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO last_published_signal(slot, tuid, chat_id, msg_id, payload_json, ts) VALUES(?,?,?,?,?,?)",
                (slot, str(tuid), str(chat_id), int(msg_id), json.dumps(clean_ev, ensure_ascii=False), now_bg().strftime("%Y-%m-%d %H:%M:%S")),
            )
            c.commit()
    except Exception:
        pass


def get_last_published(slot: str = None) -> dict:
    with _conn() as c:
        if slot:
            r = c.execute("SELECT slot, tuid, chat_id, msg_id, payload_json, ts FROM last_published_signal WHERE slot=?", (slot,)).fetchone()
            if not r:
                return {}
            return {"slot": r[0], "tuid": r[1], "chat_id": r[2], "msg_id": r[3], "ev": json.loads(r[4] or "{}"), "ts": r[5]}
        rows = c.execute("SELECT slot, tuid, chat_id, msg_id, payload_json, ts FROM last_published_signal").fetchall()
        return {
            r[0]: {"slot": r[0], "tuid": r[1], "chat_id": r[2], "msg_id": r[3], "ev": json.loads(r[4] or "{}"), "ts": r[5]}
            for r in rows
        }


def parse_channel_input(msg: dict) -> dict:
    fchat = msg.get("forward_from_chat")
    if isinstance(fchat, dict) and fchat.get("id"):
        cid = str(fchat["id"])
        un = fchat.get("username") or ""
        return {"kind": "chat_id", "chat_id": f"@{un}" if un else cid, "raw_id": cid, "title": fchat.get("title") or cid, "invite_link": ""}
    forig = msg.get("forward_origin")
    if isinstance(forig, dict):
        ch = forig.get("chat") or forig.get("sender_chat")
        if isinstance(ch, dict) and ch.get("id"):
            cid = str(ch["id"])
            un = ch.get("username") or ""
            return {"kind": "chat_id", "chat_id": f"@{un}" if un else cid, "raw_id": cid, "title": ch.get("title") or cid, "invite_link": ""}

    txt = (msg.get("text") or msg.get("caption") or "").strip()
    if not txt:
        return {"kind": "invalid"}

    m_c = re.search(r"t\.me/c/(\d+)", txt, re.I)
    if m_c:
        return {"kind": "chat_id", "chat_id": f"-100{m_c.group(1)}", "title": "", "invite_link": ""}

    m_inv = re.search(r"(https?://)?t\.me/(?:\+|joinchat/)([A-Za-z0-9_-]+)", txt, re.I)
    if m_inv:
        full_link = m_inv.group(0)
        if not full_link.startswith("http"):
            full_link = "https://" + full_link
        return {"kind": "invite_only", "invite_link": full_link}

    m_num = re.search(r"(-100\d{6,15})", txt)
    if m_num:
        return {"kind": "chat_id", "chat_id": m_num.group(1), "title": "", "invite_link": ""}

    m_pub = re.search(r"(?:https?://)?t\.me/([A-Za-z][A-Za-z0-9_]{3,31})(?:/\d+)?", txt, re.I)
    if m_pub:
        u = m_pub.group(1)
        if u.lower() not in ("c", "joinchat", "addlist", "s"):
            return {"kind": "chat_id", "chat_id": f"@{u}", "title": "", "invite_link": f"https://t.me/{u}"}

    m_at = re.search(r"@([A-Za-z][A-Za-z0-9_]{3,31})", txt)
    if m_at:
        u = m_at.group(1)
        return {"kind": "chat_id", "chat_id": f"@{u}", "title": "", "invite_link": f"https://t.me/{u}"}

    return {"kind": "invalid"}


def build_channel_footer(cfg: dict) -> str:
    parts = []
    if cfg.get("show_dev", True):
        dev = (cfg.get("dev_handle") or DEFAULT_DEV).strip()
        if dev:
            parts.append(f"👨‍💻 {html.escape(dev)}")
    if cfg.get("show_channel", True):
        lbl = (cfg.get("ch_label") or "").strip()
        if not lbl:
            cid = (cfg.get("chat_id") or "").strip()
            lbl = cid if cid.startswith("@") else (cfg.get("title") or "")
        if lbl:
            parts.append(f"📢 {html.escape(lbl)}")
    cf = (cfg.get("custom_footer") or "").strip()
    if cf:
        parts.append(html.escape(cf))
    return "\n".join(parts)


def _fnum(v):
    try:
        return None if (v is None or v == "") else float(v)
    except Exception:
        return None


def format_signal_for_channel(ev: dict, cfg: dict, fusion_mod):
    if not isinstance(ev, dict):
        return None, False
    etype = str(ev.get("type") or ev.get("event_type") or ev.get("event") or "").upper()
    if etype in ("LAB_REPORT", "DAILY_REPORT", "HEARTBEAT", "STATUS"):
        return None, False

    side = str(ev.get("side") or ev.get("direction") or ev.get("action") or "").upper()
    sym = fusion_mod.norm_symbol(str(ev.get("symbol") or ev.get("pair") or ev.get("asset") or "XAUUSD"))
    entry = _fnum(ev.get("entry") or ev.get("entry_price") or ev.get("price"))
    sl = _fnum(ev.get("sl") or ev.get("stop_loss"))
    tp1 = _fnum(ev.get("tp1") or ev.get("tp") or ev.get("take_profit"))
    tp2 = _fnum(ev.get("tp2"))
    tp3 = _fnum(ev.get("tp3"))
    reentry = _fnum(ev.get("reentry") or ev.get("add") or ev.get("dca"))
    pips = _fnum(ev.get("pips") if ev.get("pips") is not None else ev.get("pnl_pips"))
    r_mult = _fnum(ev.get("r") if ev.get("r") is not None else (ev.get("r_mult") if ev.get("r_mult") is not None else ev.get("pnl_r")))
    status = str(ev.get("status") or ev.get("stage") or ev.get("close_reason") or ev.get("reason") or "").strip()

    footer = build_channel_footer(cfg)
    show_en = cfg.get("show_en", True)

    is_update = ("UPDATE" in etype or "CLOSE" in etype or "EXIT" in etype or "HIT" in etype or (pips is not None and sl is None))
    if is_update and (pips is not None or r_mult is not None or status):
        p_val = pips or 0.0
        st_up = status.upper()
        if "BE" in st_up or "SECURE" in st_up or "تأمين" in status:
            title = f"🛡️ <b>تأمين الدخول • {sym}</b>"
        elif "TP3" in st_up:
            title = f"🏆 <b>تحقق الهدف الثالث • {sym}</b>"
        elif "TP2" in st_up:
            title = f"✅ <b>تحقق الهدف الثاني • {sym}</b>"
        elif "TP1" in st_up or "TP" in st_up or p_val > 0 or (r_mult or 0) > 0:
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
            px_s = fusion_mod.fmt_px(entry, sym)
            ar.append(f"• السعر: <code>{px_s}</code>")
            en.append(f"• Price: <code>{px_s}</code>")
        if pips is not None:
            ar.append(f"• النتيجة: <code>{p_val:+.0f} pips</code>")
            en.append(f"• Result: <code>{p_val:+.0f} pips</code>")

        blocks = [title, "<blockquote>" + "\n".join(ar) + "</blockquote>"]
        if show_en:
            blocks.append("<blockquote>" + "\n".join(en) + "</blockquote>")
        if footer:
            blocks.append(footer)
        return "\n\n".join(blocks), False

    if side in ("BUY", "SELL") and entry and sl:
        is_buy = side == "BUY"
        tag = " <i>(تجريبية)</i>" if ev.get("is_test") else (" <i>(تدريبية)</i>" if ev.get("is_training") else "")
        title = f"🟢 <b>BUY • {sym}</b>{tag}" if is_buy else f"🔴 <b>SELL • {sym}</b>{tag}"

        if reentry is None:
            reentry = (entry + sl) / 2.0

        ex = fusion_mod.build_exit_plan(side, entry, sl, sym)
        tp_list = [
            tp1 or (ex["tp1"] if ex.get("ok") else None),
            tp2 or (ex["tp2"] if ex.get("ok") else None),
            tp3 or (ex["tp3"] if ex.get("ok") else None),
        ][:int(cfg.get("tp_count") or 3)]

        ar = [f"• الدخول: <code>{fusion_mod.fmt_px(entry, sym)}</code>"]
        en = [f"• Entry: <code>{fusion_mod.fmt_px(entry, sym)}</code>"]
        if cfg.get("show_reentry", True):
            ar.append(f"• التعزيز: <code>{fusion_mod.fmt_px(reentry, sym)}</code>")
            en.append(f"• Add: <code>{fusion_mod.fmt_px(reentry, sym)}</code>")
        ar.append(f"• الستوب: <code>{fusion_mod.fmt_px(sl, sym)}</code>")
        en.append(f"• SL: <code>{fusion_mod.fmt_px(sl, sym)}</code>")

        for idx, tpv in enumerate(tp_list, 1):
            if tpv:
                ts = fusion_mod.fmt_px(tpv, sym)
                ar.append(f"• هدف {idx}: <code>{ts}</code>")
                en.append(f"• TP {idx}: <code>{ts}</code>")

        blocks = [title, "<blockquote>" + "\n".join(ar) + "</blockquote>"]
        if show_en:
            blocks.append("<blockquote>" + "\n".join(en) + "</blockquote>")
        if footer:
            blocks.append(footer)
        return "\n\n".join(blocks), True

    return None, False


def fetch_period_stats(period: str = "daily") -> dict:
    now_dt = now_bg()
    today_str = now_dt.strftime("%Y-%m-%d")
    if period == "weekly":
        start_str = (now_dt - datetime.timedelta(days=6)).strftime("%Y-%m-%d")
        label_ar, label_en = "التقرير الأسبوعي (آخر 7 أيام)", "Weekly Report (7D)"
        range_lbl = f"{start_str} ← {today_str}"
    elif period == "monthly":
        start_str = (now_dt - datetime.timedelta(days=29)).strftime("%Y-%m-%d")
        label_ar, label_en = "التقرير الشهري (آخر 30 يوماً)", "Monthly Report (30D)"
        range_lbl = f"{start_str} ← {today_str}"
    else:
        period = "daily"
        start_str = today_str
        label_ar, label_en = "التقرير اليومي", "Daily Report"
        range_lbl = today_str

    rows = []
    try:
        with _conn() as c:
            if period == "daily":
                rows = c.execute("SELECT date_str, pips, r_mult, status FROM trades WHERE date_str=?", (today_str,)).fetchall()
            else:
                rows = c.execute("SELECT date_str, pips, r_mult, status FROM trades WHERE date_str>=?", (start_str,)).fetchall()
    except Exception:
        rows = []

    total = len(rows)
    wins = sum(1 for _, p, r, _ in rows if p > 2 or r > 0.05)
    losses = sum(1 for _, p, r, _ in rows if p < -2 or r < -0.05)
    be = max(0, total - wins - losses)
    net_pips = sum(float(p or 0.0) for _, p, _, _ in rows)
    net_r = sum(float(r or 0.0) for _, _, r, _ in rows)
    best_pips = max((float(p or 0.0) for _, p, _, _ in rows), default=0.0)
    gross_pips = sum(float(p or 0.0) for _, p, _, _ in rows if float(p or 0.0) > 0)
    avg_pips = (net_pips / total) if total > 0 else 0.0
    active_days = len({d for d, _, _, _ in rows if d})
    decided = wins + losses
    win_rate = (wins / decided * 100.0) if decided > 0 else (100.0 if wins > 0 else 0.0)
    return {
        "period": period, "label_ar": label_ar, "label_en": label_en, "range_lbl": range_lbl,
        "total": total, "wins": wins, "be": be, "losses": losses,
        "win_rate": win_rate, "net_pips": net_pips, "gross_pips": gross_pips,
        "net_r": net_r, "best_pips": best_pips, "avg_pips": avg_pips, "active_days": active_days,
    }


def build_period_report_text(period: str = "daily", cfg: dict = None) -> str:
    d = fetch_period_stats(period)
    cfg = cfg or get_channel_cfg("public")
    icon = {"daily": "📅", "weekly": "📆", "monthly": "🗓️"}.get(d["period"], "📊")

    ar_lines = [
        f"• إجمالي الصفقات: <code>{d['total']}</code>",
        f"• رابحة: <code>{d['wins']}</code> ✅ | تأمين: <code>{d['be']}</code> 🛡️ | وقف: <code>{d['losses']}</code> ❌",
        f"• نسبة النجاح: <code>{d['win_rate']:.1f}%</code>",
        f"• إجمالي نقاط الربح: <code>+{d['gross_pips']:.0f} pips</code>",
        f"• صافي النقاط: <code>{d['net_pips']:+.0f} pips</code>  (<code>{d['net_r']:+.2f}R</code>)",
        f"• أقوى صفقة: <code>+{d['best_pips']:.0f} pips</code>",
    ]
    if d["period"] != "daily":
        ar_lines.append(f"• أيام النشاط: <code>{d['active_days']}</code> | المتوسط: <code>{d['avg_pips']:+.1f}p</code>")

    blocks = [
        f"{icon} <b>{d['label_ar']} — {BRAND_NAME}</b>\n🕒 <code>{d['range_lbl']}</code>",
        "<blockquote>" + "\n".join(ar_lines) + "</blockquote>",
    ]
    if cfg.get("show_en", True):
        en_lines = [
            f"• Total Trades: <code>{d['total']}</code> (✅ {d['wins']} | 🛡️ {d['be']} | ❌ {d['losses']})",
            f"• Accuracy: <code>{d['win_rate']:.1f}%</code>",
            f"• Net Pips: <code>{d['net_pips']:+.0f} pips</code>  |  <code>{d['net_r']:+.2f}R</code>",
            f"• Best Trade: <code>+{d['best_pips']:.0f} pips</code>",
        ]
        blocks.append("<blockquote>" + "\n".join(en_lines) + "</blockquote>")

    footer = build_channel_footer(cfg)
    if footer:
        blocks.append(footer)
    return "\n\n".join(blocks)

# [APEX_HUMAN_STYLE_START]
_HUMAN_ASSET = {
    "XAUUSD": "GOLD",
    "XAGUSD": "SILVER",
    "BTCUSD": "BTC",
    "NAS100": "NASDAQ",
    "DXY": "DXY",
}

def _human_px(val: float, sym: str, fusion_mod) -> str:
    s = fusion_mod.fmt_px(val, sym)
    return s[:-3] if s.endswith(".00") else s

def build_channel_footer(cfg: dict) -> str:
    parts = []
    if cfg.get("show_dev", True):
        dev = (cfg.get("dev_handle") or DEFAULT_DEV).strip()
        if dev:
            parts.append(html.escape(dev))
    if cfg.get("show_channel", True):
        lbl = (cfg.get("ch_label") or "").strip()
        if not lbl:
            cid = (cfg.get("chat_id") or "").strip()
            lbl = cid if cid.startswith("@") else (cfg.get("title") or "")
        if lbl:
            parts.append(html.escape(lbl))
    lines = []
    if parts:
        lines.append(" • ".join(parts))
    cf = (cfg.get("custom_footer") or "").strip()
    if cf:
        lines.append(html.escape(cf))
    return "\n".join(lines)


def _fmt_reentry_breakdown_ar(ev: dict, p_val: float) -> str:
    if not ev.get("had_reentry"):
        return ""
    mp = _fnum(ev.get("main_pips"))
    rp = _fnum(ev.get("reentry_pips"))
    if mp is None or rp is None:
        return ""
    mi, ri = int(round(mp)), int(round(rp))
    if mi >= 0 and ri >= 0:
        return f" (الرئيسية <code>+{mi}</code> • التعزيز <code>+{ri}</code>)"
    if ri > 0 and mi < 0 and p_val > 0:
        return f" (التعزيز <code>+{ri}</code> • الرئيسية <code>{mi}</code>)"
    return f" (الرئيسية <code>{mi:+d}</code> • التعزيز <code>{ri:+d}</code>)"


def _fmt_reentry_breakdown_en(ev: dict, p_val: float) -> str:
    if not ev.get("had_reentry"):
        return ""
    mp = _fnum(ev.get("main_pips"))
    rp = _fnum(ev.get("reentry_pips"))
    if mp is None or rp is None:
        return ""
    mi, ri = int(round(mp)), int(round(rp))
    return f" (Main <code>{mi:+d}p</code> • Add <code>{ri:+d}p</code>)"


def format_signal_for_channel(ev: dict, cfg: dict, fusion_mod):
    if not isinstance(ev, dict):
        return None, False
    etype = str(ev.get("type") or ev.get("event_type") or ev.get("event") or "").upper()
    if etype in ("LAB_REPORT", "DAILY_REPORT", "HEARTBEAT", "STATUS"):
        return None, False

    sym = fusion_mod.norm_symbol(str(ev.get("symbol") or ev.get("pair") or ev.get("asset") or "XAUUSD"))
    asset = _HUMAN_ASSET.get(sym, sym)
    side = str(ev.get("side") or ev.get("direction") or ev.get("action") or "").upper()
    entry = _fnum(ev.get("entry") or ev.get("entry_price") or ev.get("price"))
    sl = _fnum(ev.get("sl") or ev.get("stop_loss"))
    tp1 = _fnum(ev.get("tp1") or ev.get("tp") or ev.get("take_profit"))
    tp2 = _fnum(ev.get("tp2"))
    tp3 = _fnum(ev.get("tp3"))
    reentry = _fnum(ev.get("reentry") or ev.get("add") or ev.get("dca"))
    pips = _fnum(ev.get("pips") if ev.get("pips") is not None else ev.get("pnl_pips"))
    r_mult = _fnum(ev.get("r") if ev.get("r") is not None else (ev.get("r_mult") if ev.get("r_mult") is not None else ev.get("pnl_r")))
    stage = str(ev.get("stage") or ev.get("status") or ev.get("close_reason") or ev.get("reason") or "").strip()
    show_en = cfg.get("show_en", True)

    is_update = ("UPDATE" in etype or "CLOSE" in etype or "EXIT" in etype or "HIT" in etype or (pips is not None and sl is None))

    if is_update:
        px = _fnum(ev.get("price") or ev.get("entry") or ev.get("close_price"))
        new_sl = _fnum(ev.get("new_sl"))
        p_val = float(pips or 0.0)
        st_up = stage.upper()
        hint = str(ev.get("hint", "hold"))
        had_re = bool(ev.get("had_reentry", False))
        bd_ar = _fmt_reentry_breakdown_ar(ev, p_val)
        bd_en = _fmt_reentry_breakdown_en(ev, p_val)

        px_s = _human_px(px, sym, fusion_mod) if px else ""
        sl_s = _human_px(new_sl, sym, fusion_mod) if new_sl else px_s
        move_verb = "ارفع" if side == "BUY" else ("نزّل" if side == "SELL" else "حرّك")

        p_tag_ar = f" <code>+{abs(p_val):.0f}</code> نقطة" if p_val > 2 else ""
        p_tag_en = f" <code>+{abs(p_val):.0f}</code>p" if p_val > 2 else ""
        at_ar = f" (<code>{px_s}</code>)" if px_s else ""
        at_en = f" (<code>{px_s}</code>)" if px_s else ""
        sl_ar = f" <code>{sl_s}</code>" if new_sl else ""
        sl_en = f" <code>{sl_s}</code>" if new_sl else ""

        if "REENTRY_VETO" in st_up:
            ar = "🚫 ألغِ التعزيز — نكتفي بالدخول الأول"
            en = "🚫 Cancel re-entry — keep entry 1 only"

        elif "QUICK_PROFIT" in st_up:
            if hint == "exit":
                ar = f"💰 ربح{p_tag_ar}{at_ar} — احجز وأمّن{sl_ar} أو خروج بالكامل"
                en = f"💰 Profit{p_tag_en}{at_en} — book &amp; SL{sl_en} or full exit"
            else:
                ar = f"✅ ربح{p_tag_ar}{at_ar} — احجز وأمّن{sl_ar} واستمر أو خروج بالكامل"
                en = f"✅ Profit{p_tag_en}{at_en} — book, SL{sl_en} &amp; hold or full exit"

        elif "PROFIT_GUARD_EXIT" in st_up:
            ar = f"✅ خرجت بأمان على ربح{p_tag_ar}{bd_ar}{at_ar} — خروج بالكامل"
            en = f"✅ Safe full exit in profit{p_tag_en}{bd_en}{at_en}"

        elif "CLOSE_ENTRY_KEEP_ADD" in st_up:
            ar = f"🛡️ أغلق الدخول الأول{at_ar} وبقّي التعزيز مأمّن{sl_ar}"
            en = f"🛡️ Close entry 1{at_en} &amp; keep re-entry secured{sl_en}"

        elif "CLOSE_ADD_KEEP_ENTRY" in st_up:
            ar = f"💰 أغلق التعزيز على ربح{p_tag_ar}{at_ar} وبقّي الدخول الأول"
            en = f"💰 Close re-entry in profit{p_tag_en}{at_en} &amp; keep entry 1"

        elif "REENTRY_PROFIT_EXIT" in st_up:
            ar = f"✅ عزّزت وخرجت بأمان بربح{p_tag_ar}{bd_ar}{at_ar} — خروج بالكامل"
            en = f"✅ Re-entry safe exit in profit{p_tag_en}{bd_en}{at_en}"

        elif "REENTRY_PROFIT" in st_up:
            if hint == "exit":
                ar = f"💰 كلها على ربح{p_tag_ar}{at_ar} — خروج بالكامل أو احجز وأمّن{sl_ar}"
                en = f"💰 All in profit{p_tag_en}{at_en} — full exit or book &amp; SL{sl_en}"
            else:
                ar = f"✅ كلها على ربح{p_tag_ar}{at_ar} — احجز وأمّن{sl_ar} واستمر أو خروج بالكامل"
                en = f"✅ All in profit{p_tag_en}{at_en} — book, SL{sl_en} &amp; hold or full exit"

        elif "REENTRY" in st_up or "ADD" in st_up or "تعزيز" in stage:
            ar = f"✅ تفعّل التعزيز{at_ar}"
            en = f"✅ Re-entry active{at_en}"

        elif st_up in ("EARLY_SECURE", "BE", "SECURE") or ("SECURE" in st_up and "HIT" not in st_up) or "تأمين" in stage:
            be_at = f" على <code>{sl_s}</code>" if sl_s else ""
            be_en = f" at <code>{sl_s}</code>" if sl_s else ""
            pre_ar = f"ربح{p_tag_ar} — " if p_val > 2 else ""
            pre_en = f"Profit{p_tag_en} — " if p_val > 2 else ""
            ar = f"🛡️ {pre_ar}احجز وأمّن{be_at} واستمر أو خروج بالكامل"
            en = f"🛡️ {pre_en}Book &amp; secure{be_en}, hold or full exit"

        elif "TRAIL_UPDATE" in st_up:
            tr_ar = f" إلى <code>{sl_s}</code>" if sl_s else ""
            tr_en = f" to <code>{sl_s}</code>" if sl_s else ""
            ar = f"🔒 {move_verb} الستوب{tr_ar} واستمر أو خروج بالكامل"
            en = f"🔒 Move SL{tr_en} &amp; hold or full exit"

        elif "DYNAMIC_BOOK" in st_up:
            ar = f"💰 ربح{p_tag_ar}{at_ar} — احجز وأمّن{sl_ar} واستمر أو خروج بالكامل"
            en = f"💰 Profit{p_tag_en}{at_en} — book, SL{sl_en} &amp; hold or full exit"

        elif "TP1" in st_up:
            ar = f"🔥 هدف 1 تم{p_tag_ar}{at_ar} — احجز وأمّن{sl_ar} واستمر أو خروج بالكامل"
            en = f"🔥 TP1 hit{p_tag_en}{at_en} — book, SL{sl_en} &amp; hold or full exit"

        elif "TP2" in st_up:
            ar = f"🔥🔥 هدف 2 تم{p_tag_ar}{at_ar} — احجز والستوب{sl_ar} واستمر أو خروج بالكامل"
            en = f"🔥🔥 TP2 hit{p_tag_en}{at_en} — book, SL{sl_en} &amp; hold or full exit"

        elif "TP3" in st_up:
            if had_re and bd_ar:
                ar = f"🔥🔥🔥 كملت كل الأهداف — ربح{p_tag_ar}{bd_ar}{at_ar} 💰"
                en = f"🔥🔥🔥 All TPs hit — profit{p_tag_en}{bd_en}{at_en} 💰"
            else:
                ar = f"🔥🔥🔥 ضربت كل الأهداف{p_tag_ar}{at_ar} — خروج بالكامل 💰"
                en = f"🔥🔥🔥 All TPs hit{p_tag_en}{at_en} — full exit 💰"

        elif any(k in st_up for k in ("CLOSE", "HIT", "CUT", "EXIT", "SL", "LOSS")) or pips is not None:
            if p_val > 2 or (pips is None and (r_mult or 0) > 0.05):
                if had_re and bd_ar:
                    ar = f"✅ خرجت بأمان بعد التعزيز بربح{p_tag_ar}{bd_ar}{at_ar} 💰"
                    en = f"✅ Safe exit after re-entry{p_tag_en}{bd_en}{at_en} 💰"
                elif "BE" in st_up or "TRAIL" in st_up:
                    ar = f"🛡️ خرجت بأمان على ربح{p_tag_ar}{at_ar} ✅"
                    en = f"🛡️ Safe exit in profit{p_tag_en}{at_en} ✅"
                else:
                    ar = f"✅ خروج بالكامل بأمان على ربح{p_tag_ar}{at_ar}"
                    en = f"✅ Safe full exit in profit{p_tag_en}{at_en}"
            elif p_val < -2 or (pips is None and (r_mult or 0) < -0.05):
                loss_det = f" (<code>{px_s}</code> • <code>-{abs(p_val):.0f}</code> نقطة)" if px_s else f" (<code>-{abs(p_val):.0f}</code> نقطة)"
                loss_det_en = f" (<code>{px_s}</code> • <code>-{abs(p_val):.0f}</code>p)" if px_s else f" (<code>-{abs(p_val):.0f}</code>p)"
                if "EARLY_LOSS_CUT" in st_up:
                    ar = f"⚠️ خروج بالكامل الآن{loss_det} — نعوضها بالجاية"
                    en = f"⚠️ Full exit now{loss_det_en}"
                else:
                    ar = f"⛔️ ستوب{loss_det} — معوضة إن شاء الله"
                    en = f"⛔️ SL hit{loss_det_en}"
            else:
                if had_re:
                    ar = f"🛡️ عزّزت وخرجت بأمان على التأمين{at_ar} — صفر خسارة ✅"
                    en = f"🛡️ Safe exit at breakeven after re-entry{at_en} — zero loss ✅"
                else:
                    ar = f"🛡️ خرجت بأمان على التأمين{at_ar} — صفر خسارة ✅"
                    en = f"🛡️ Safe exit at breakeven{at_en} — zero loss ✅"
        else:
            ar = "📌 تحديث على الصفقة"
            en = "📌 Trade update"

        return (f"{ar}\n{en}" if show_en else ar), False

    if side in ("BUY", "SELL") and entry and sl:
        is_buy = side == "BUY"
        ic = "🟢" if is_buy else "🔻"
        tag = " (تجربة)" if ev.get("is_test") else (" (تدريب)" if ev.get("is_training") else "")
        title = f"{ic}<b>{asset} {side} NOW</b>{ic}{tag}"

        if reentry is None:
            reentry = (entry + sl) / 2.0

        ex = fusion_mod.build_exit_plan(side, entry, sl, sym)
        tp_list = [
            tp1 or (ex["tp1"] if ex.get("ok") else None),
            tp2 or (ex["tp2"] if ex.get("ok") else None),
            tp3 or (ex["tp3"] if ex.get("ok") else None),
        ][:int(cfg.get("tp_count") or 3)]

        entry_lines = [f"✅ نقطة الدخول <code>{_human_px(entry, sym, fusion_mod)}</code>"]
        if cfg.get("show_reentry", True):
            entry_lines.append(f"✅ نقطة التعزيز  <code>{_human_px(reentry, sym, fusion_mod)}</code>")

        tp_lines = [f"TP  <code>{_human_px(tpv, sym, fusion_mod)}</code>" for tpv in tp_list if tpv]
        sl_line = f"⛔️SL <code>{_human_px(sl, sym, fusion_mod)}</code>"

        blocks = [title, "\n".join(entry_lines)]
        if tp_lines:
            blocks.append("\n".join(tp_lines))
        blocks.append(sl_line)

        footer = build_channel_footer(cfg)
        if footer:
            blocks.append(footer)
        return "\n\n".join(blocks), True

    return None, False


def _fetch_breakdown_period(period: str = "daily") -> dict:
    now_dt = now_bg()
    today_str = now_dt.strftime("%Y-%m-%d")
    if period == "weekly":
        start_str = (now_dt - datetime.timedelta(days=6)).strftime("%Y-%m-%d")
    elif period == "monthly":
        start_str = (now_dt - datetime.timedelta(days=29)).strftime("%Y-%m-%d")
    else:
        start_str = today_str
        period = "daily"

    rows = []
    try:
        with _conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS trade_breakdown ("
                "trade_uid TEXT PRIMARY KEY, date_str TEXT NOT NULL, symbol TEXT DEFAULT 'XAUUSD', "
                "side TEXT DEFAULT '', stage TEXT DEFAULT '', had_reentry INTEGER DEFAULT 0, "
                "was_secured INTEGER DEFAULT 0, main_pips REAL DEFAULT 0.0, reentry_pips REAL DEFAULT 0.0, "
                "total_pips REAL DEFAULT 0.0, pnl_r REAL DEFAULT 0.0, ts TEXT NOT NULL)"
            )
            if period == "daily":
                rows = c.execute(
                    "SELECT had_reentry, was_secured, main_pips, reentry_pips, total_pips, pnl_r, stage, date_str FROM trade_breakdown WHERE date_str=?",
                    (today_str,),
                ).fetchall()
            else:
                rows = c.execute(
                    "SELECT had_reentry, was_secured, main_pips, reentry_pips, total_pips, pnl_r, stage, date_str FROM trade_breakdown WHERE date_str>=?",
                    (start_str,),
                ).fetchall()
    except Exception:
        rows = []

    if not rows:
        return {"count": 0}

    total = len(rows)
    wins = sum(1 for _, _, _, _, tp, r, _, _ in rows if tp > 2 or r > 0.05)
    losses = sum(1 for _, _, _, _, tp, r, _, _ in rows if tp < -2 or r < -0.05)
    be = max(0, total - wins - losses)
    re_cnt = sum(1 for hr, _, _, _, _, _, _, _ in rows if hr)
    main_net = sum(float(mp) for _, _, mp, _, _, _, _, _ in rows)
    re_net = sum(float(rp) for hr, _, _, rp, _, _, _, _ in rows if hr)
    net_pips = sum(float(tp) for _, _, _, _, tp, _, _, _ in rows)
    best_pips = max((float(tp) for _, _, _, _, tp, _, _, _ in rows), default=0.0)
    return {
        "count": total, "wins": wins, "be": be, "losses": losses,
        "re_cnt": re_cnt, "main_net": main_net, "re_net": re_net,
        "net_pips": net_pips, "best_pips": best_pips,
    }


def build_period_report_text(period: str = "daily", cfg: dict = None) -> str:
    d = fetch_period_stats(period)
    bd = _fetch_breakdown_period(period)
    cfg = cfg or get_channel_cfg("public")
    title_map = {
        "daily": "📊 حصيلة اليوم",
        "weekly": "📊 حصيلة الأسبوع",
        "monthly": "📊 حصيلة الشهر",
    }
    hdr = f"<b>{title_map.get(d['period'], '📊 حصيلة الصفقات')}</b> ({d['range_lbl']})"

    if bd["count"] >= d["total"] and bd["count"] > 0:
        total, wins, be, losses = bd["count"], bd["wins"], bd["be"], bd["losses"]
        net_pips, best_pips = bd["net_pips"], bd["best_pips"]
    else:
        total, wins, be, losses = d["total"], d["wins"], d["be"], d["losses"]
        net_pips, best_pips = d["net_pips"], d["best_pips"]

    safe_cnt = wins + be
    safe_rate = (safe_cnt / total * 100.0) if total > 0 else 0.0

    lines = []
    if total > 0 and losses == 0:
        lines.append(f"🛡️ <b>كلها خرجت بأمان (0 خسارة)</b> • ربح <code>{net_pips:+.0f}</code> نقطة ✅")
    elif total > 0:
        lines.append(f"🛡️ خروج بأمان (ربح + تأمين): <code>{safe_cnt}</code> من <code>{total}</code> (<code>{safe_rate:.1f}%</code>)")

    lines.extend([
        f"✅ صفقات رابحة: <code>{wins}</code>",
        f"🛡️ خروج تأمين (صفر خسارة): <code>{be}</code>",
    ])
    if losses > 0:
        lines.append(f"⛔️ ستوب: <code>{losses}</code>")

    lines.append(f"🔥 إجمالي النقاط: <code>{net_pips:+.0f}</code> نقطة")

    if bd["count"] > 0 and bd["re_cnt"] > 0:
        lines.append(f"• من الصفقات الرئيسية: <code>{bd['main_net']:+.0f}</code> نقطة")
        lines.append(f"• من التعزيز ({bd['re_cnt']} صفقات): <code>{bd['re_net']:+.0f}</code> نقطة")

    lines.append(f"🏆 أقوى صفقة: <code>+{best_pips:.0f}</code> نقطة")

    blocks = [hdr, "\n".join(lines)]
    footer = build_channel_footer(cfg)
    if footer:
        blocks.append(footer)
    return "\n\n".join(blocks)
# [APEX_HUMAN_STYLE_END]
