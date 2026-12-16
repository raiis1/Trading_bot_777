#!/usr/bin/env python3
"""
APEX-DNA v40.0 — M15 Structure Bridge, Important Owner DM Alerts,
4-Hour Pulse Digest & Alert Preferences Center (Pure Python / Low RAM).
"""
import datetime
import html
import json
import pathlib
import sqlite3
import threading
import time

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
DATA_DIR = BOT_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

OMEGA_DB = DATA_DIR / "apex_omega.db"
DNA_DB = DATA_DIR / "apex_v15.db"
PRO_DB = DATA_DIR / "apex_pro_stats.db"
LIVE_TELEMETRY_FILE = DATA_DIR / "live_telemetry.json"
WATCHDOG_STATUS_FILE = DATA_DIR / "omega_watchdog_status.json"

BG_TZ = datetime.timezone(datetime.timedelta(hours=3))
_LOCK = threading.RLock()
_ACTIVE_RELAY = None
_COOLDOWNS = {}
_STARTUP_SENT = False

ALERT_META = [
    ("loss_learn", "🧠 تنبيهات الخسائر والتعلّم والتشريح"),
    ("evo_ai", "🧬 تنبيهات تطور الجينات والمحاكاة والأبطال"),
    ("risk_guard", "🛡️ تنبيهات المخاطر والأخبار والسبريد والبيانات"),
    ("big_wins", "🏆 تنبيهات الإنجازات القوية (TP2 / TP3 / +45p)"),
    ("pulse_4h", "⏱️ الملخص الحي التلقائي كل 4 ساعات"),
    ("stranger_alert", "🚨 تنبيه عند دخول شخص غريب للبوت"),
]


def _conn(db_path: pathlib.Path = OMEGA_DB) -> sqlite3.Connection:
    c = sqlite3.connect(str(db_path), timeout=6)
    try:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        c.execute("PRAGMA busy_timeout=5000")
    except Exception:
        pass
    return c


def init_v40_db() -> None:
    try:
        with _LOCK:
            with _conn(OMEGA_DB) as c:
                c.execute(
                    "CREATE TABLE IF NOT EXISTS v40_alert_prefs ("
                    "k TEXT PRIMARY KEY, v TEXT NOT NULL)"
                )
                for k, _ in ALERT_META:
                    c.execute("INSERT OR IGNORE INTO v40_alert_prefs VALUES (?, '1')", (k,))
                c.commit()
    except Exception:
        pass


init_v40_db()


def is_alert_enabled(key: str) -> bool:
    try:
        with _conn(OMEGA_DB) as c:
            row = c.execute("SELECT v FROM v40_alert_prefs WHERE k=?", (key,)).fetchone()
        return True if row is None else (str(row[0]) == "1")
    except Exception:
        return True


def toggle_alert(key: str) -> bool:
    cur = is_alert_enabled(key)
    nv = "0" if cur else "1"
    with _LOCK:
        with _conn(OMEGA_DB) as c:
            c.execute("INSERT OR REPLACE INTO v40_alert_prefs VALUES (?, ?)", (key, nv))
            c.commit()
    return nv == "1"


def set_all_alerts(enable: bool) -> None:
    nv = "1" if enable else "0"
    with _LOCK:
        with _conn(OMEGA_DB) as c:
            for k, _ in ALERT_META:
                c.execute("INSERT OR REPLACE INTO v40_alert_prefs VALUES (?, ?)", (k, nv))
            c.commit()


def _allow_cooldown(key: str, sec: float) -> bool:
    now = time.time()
    with _LOCK:
        last = _COOLDOWNS.get(key, 0.0)
        if (now - last) < sec:
            return False
        _COOLDOWNS[key] = now
        if len(_COOLDOWNS) > 160:
            cutoff = now - 3600.0
            for k in list(_COOLDOWNS.keys()):
                if _COOLDOWNS[k] < cutoff:
                    del _COOLDOWNS[k]
    return True


def emit_engine_alert(category: str, text: str, dedup_key: str = "", cooldown_sec: float = 0.0) -> bool:
    if not is_alert_enabled(category):
        return False
    if dedup_key and cooldown_sec > 0 and (not _allow_cooldown(dedup_key, cooldown_sec)):
        return False
    rel = _ACTIVE_RELAY
    if rel is None:
        return False
    try:
        rel.emit({"type": "OMEGA_ALERT", "category": category, "text": text})
        return True
    except Exception:
        return False


# =====================================================================
# 1. M15 STRUCTURE BRIDGE (ZERO EXTRA API / ZERO EXTRA RAM)
# =====================================================================

def _ema_last(vals: list, span: int) -> float:
    k = 2.0 / (span + 1.0)
    e = float(vals[0])
    for v in vals[1:]:
        e = float(v) * k + e * (1.0 - k)
    return e


def m15_structure_check(m5: dict, side: str, h1_bias: str = "NEUTRAL"):
    """Resample 5m closes -> 15m structure and score M5/M15/H1 confluence."""
    if not isinstance(m5, dict) or side not in ("BUY", "SELL"):
        return 0.0, "NEUTRAL", ""
    try:
        raw_c = m5.get("close")
        if raw_c is None or len(raw_c) < 36:
            return 0.0, "NEUTRAL", ""
        c5 = [float(raw_c[i]) for i in range(max(0, len(raw_c) - 180), len(raw_c))]
        c15 = [c5[i] for i in range(2, len(c5), 3)]
        if (len(c5) - 1) % 3 != 2:
            c15.append(c5[-1])
        if len(c15) < 15:
            return 0.0, "NEUTRAL", ""
        e8 = _ema_last(c15, 8)
        e21 = _ema_last(c15, 21)
        last_c = c15[-1]
        if e8 > e21 and last_c >= e21:
            m15_bias = "BUY"
        elif e8 < e21 and last_c <= e21:
            m15_bias = "SELL"
        else:
            m15_bias = "NEUTRAL"

        if m15_bias == side and h1_bias == side:
            return 2.0, m15_bias, "📐 توافق ثلاثي (M5+M15+H1) (+2%)"
        if m15_bias in ("BUY", "SELL") and m15_bias != side:
            ar_b = "صاعد" if m15_bias == "BUY" else "هابط"
            return -1.0, m15_bias, f"⚠️ فريم 15د (M15) معاكس ({ar_b} | -1%)"
        return 0.0, m15_bias, ""
    except Exception:
        return 0.0, "NEUTRAL", ""


# =====================================================================
# 2. 4-HOUR PULSE DIGEST BUILDER
# =====================================================================

def _read_json(p: pathlib.Path):
    try:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _ram_summary() -> str:
    try:
        mem = {}
        for ln in pathlib.Path("/proc/meminfo").read_text(encoding="utf-8", errors="ignore").splitlines():
            parts = ln.split()
            if len(parts) >= 2:
                mem[parts[0].rstrip(":")] = int(parts[1])
        tot = mem.get("MemTotal", 0) / 1024.0
        avail = mem.get("MemAvailable", 0) / 1024.0
        if tot > 0:
            used = max(0.0, tot - avail)
            pct = 100.0 * used / tot
            return f"{used:.0f}/{tot:.0f} MB ({pct:.0f}%)"
    except Exception:
        pass
    return "-"


def build_4h_pulse_text() -> str:
    now_bg = datetime.datetime.now(BG_TZ)
    today_str = now_bg.strftime("%Y-%m-%d")
    day_tot = day_w = day_l = 0
    day_pips = 0.0
    day_r = 0.0
    try:
        if PRO_DB.exists():
            with _conn(PRO_DB) as c:
                rows = c.execute("SELECT pips, r_mult FROM trades WHERE ts LIKE ?", (today_str + "%",)).fetchall()
            day_tot = len(rows)
            for p_v, r_v in rows:
                pv = float(p_v or 0.0)
                rv = float(r_v or 0.0)
                day_pips += pv
                day_r += rv
                if pv > 0.5:
                    day_w += 1
                elif pv < -0.5:
                    day_l += 1
    except Exception:
        pass

    gen_num, lessons_cnt, daily_r_pol = 1, 0, 0.0
    try:
        if DNA_DB.exists():
            with _conn(DNA_DB) as c:
                r1 = c.execute("SELECT v FROM brain_meta WHERE k='generation'").fetchone()
                if r1:
                    gen_num = int(float(r1[0]))
                tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                if "lesson_journal" in tbls:
                    lessons_cnt = int(c.execute("SELECT COUNT(*) FROM lesson_journal").fetchone()[0])
                if "securing_policy" in tbls:
                    r2 = c.execute("SELECT v FROM securing_policy WHERE k='daily_live_r'").fetchone()
                    if r2:
                        daily_r_pol = float(r2[0])
    except Exception:
        pass

    rej_4h = 0
    top_rej = "-"
    try:
        with _conn(OMEGA_DB) as c:
            since = time.time() - 14400.0
            rej_4h = int(c.execute("SELECT COUNT(*) FROM omega_rejections WHERE ts > ?", (since,)).fetchone()[0])
            r_top = c.execute(
                "SELECT code, COUNT(*) as n FROM omega_rejections WHERE ts > ? GROUP BY code ORDER BY n DESC LIMIT 1",
                (since,),
            ).fetchone()
            if r_top:
                top_rej = f"{r_top[0]} ({r_top[1]})"
    except Exception:
        pass

    lt = _read_json(LIVE_TELEMETRY_FILE)
    wd = _read_json(WATCHDOG_STATUS_FILE)
    sp = float(lt.get("spread_usd") or 0.0)
    lat = float(lt.get("latency_ms") or 0.0)
    wd_r = int(wd.get("restarts") or 0)
    v47_intel_line = ""
    try:
        if DNA_DB.exists():
            with _conn(DNA_DB) as c:
                tbls47 = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                r_pr = c.execute("SELECT v FROM brain_meta WHERE k='proven_genomes'").fetchone()
                n_pr = len(json.loads(r_pr[0])) if r_pr else 0
                cf_str = ""
                if "rejected_trades" in tbls47:
                    rt, rw = c.execute("SELECT COUNT(*), COALESCE(SUM(would_have_won),0) FROM rejected_trades WHERE evaluated=1").fetchone()
                    if int(rt or 0) > 0:
                        cf_str = f" • رفض فائت: <code>{round(100.0*int(rw)/int(rt))}%</code> ({int(rt)})"
                v47_intel_line = f"🧬 <b>ذكاء v47:</b> جينات مثبتة <code>{n_pr}</code>{cf_str}\n"
    except Exception:
        v47_intel_line = ""
    wr = round(100.0 * day_w / max(day_w + day_l, 1), 1)
    dd_lbl = "🛡️ وضع حماية" if daily_r_pol <= -3.5 else "🟢 طبيعي"

    return (
        f"⏱️ <b>الملخص الحي للبوت — {(now_bg.hour % 12 or 12):02d}:{now_bg.minute:02d} {'م' if now_bg.hour >= 12 else 'ص'} بغداد</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"📊 <b>أداء اليوم ({today_str}):</b>\n"
        f"• الصفقات: <code>{day_tot}</code> (✅ {day_w} | ❌ {day_l} | دقة <code>{wr:.0f}%</code>)\n"
        f"• الصافي: <code>{day_pips:+.0f} نقطة</code> (<code>{day_r:+.2f}R</code>) • الحارس: {dd_lbl}\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🧠 <b>الذكاء والتعلّم:</b> الجيل <code>#{gen_num}</code> • الدروس <code>{lessons_cnt}</code>\n"
        f"{v47_intel_line}"
        f"🚫 <b>رفض آخر 4 ساعات:</b> <code>{rej_4h}</code> (أبرز سبب: <code>{html.escape(top_rej)}</code>)\n"
        f"📡 <b>السبريد:</b> <code>${sp:.2f}</code> ({lat:.0f}ms) • 💾 <b>الرام:</b> <code>{_ram_summary()}</code>\n"
        f"🐕 <b>Watchdog:</b> 🟢 شغّال (إنقاذات: <code>{wd_r}</code>)"
    )


# =====================================================================
# 3. ENGINE HOOKS (MAIN, COUNCIL, BRAIN)
# =====================================================================

def attach_main_v40(relay_cls) -> None:
    if getattr(relay_cls, "_v40_attached", False):
        return
    orig_init = relay_cls.__init__
    orig_emit = relay_cls.emit

    def _v40_init(self, *args, **kwargs):
        global _ACTIVE_RELAY
        orig_init(self, *args, **kwargs)
        _ACTIVE_RELAY = self

    def _v40_emit(self, ev, *args, **kwargs):
        global _ACTIVE_RELAY
        _ACTIVE_RELAY = self
        res = orig_emit(self, ev, *args, **kwargs)
        try:
            if isinstance(ev, dict) and str(ev.get("type") or "").upper() == "SIGNAL_OPEN" and not ev.get("is_training"):
                try:
                    import apex_omega_core as _om40
                    _om40.record_live_trade_open()
                except Exception:
                    pass
            if isinstance(ev, dict) and str(ev.get("type") or "").upper() == "TRADE_UPDATE":
                if not ev.get("is_training"):
                    st = str(ev.get("stage") or "").upper()
                    pips = float(ev.get("pnl_pips") if ev.get("pnl_pips") is not None else (ev.get("pips") or ev.get("total_pips") or 0.0))
                    pnl_r = float(ev.get("pnl_r") or ev.get("total_r") or 0.0)
                    tuid = str(ev.get("trade_uid") or "")
                    side_ar = "🟢 شراء" if str(ev.get("side") or "").upper() == "BUY" else "🔴 بيع"
                    px = ev.get("price") or ev.get("exit_price") or ""
                    if st in ("TP2_BOOK", "TP2", "TP3_HIT", "TP3") or (pips >= 45.0 and st in ("TIME_EXIT", "PROFIT_GUARD_EXIT", "TRAIL_STOP", "EXIT_ALL_REENTRY_PROFIT")):
                        emit_engine_alert(
                            "big_wins",
                            (
                                f"🏆 <b>إنجاز صفقة قوية (#{tuid}):</b>\n"
                                f"<blockquote>• الاتجاه: {side_ar} | المرحلة: <code>{st}</code>\n"
                                f"• السعر: <code>{px}</code> | الربح: <code>{pips:+.0f} نقطة</code> (<code>{pnl_r:+.2f}R</code>) ✅</blockquote>"
                            ),
                            dedup_key=f"bigwin:{tuid}:{st}",
                            cooldown_sec=120.0,
                        )
        except Exception:
            pass
        return res

    relay_cls.__init__ = _v40_init
    relay_cls.emit = _v40_emit
    relay_cls._v40_attached = True


def attach_council_v40(council_cls) -> None:
    if getattr(council_cls, "_v40_attached", False):
        return
    orig_delib = council_cls.deliberate

    def _v40_deliberate(self, m1, m5, *args, **kwargs):
        global _STARTUP_SENT
        is_live = bool(kwargs.get("news_guard", True))
        if is_live and (not _STARTUP_SENT) and _ACTIVE_RELAY is not None:
            _STARTUP_SENT = True
            emit_engine_alert(
                "risk_guard",
                "🚀 <b>محرك التداول APEX-DNA OMEGA v40 يعمل الآن بكامل طاقته!</b>\n<blockquote>• جسر فريم 15د (M15) + درع المخاطر + تنبيهات الخاص المهمة: مفعّلة ✅</blockquote>",
                dedup_key="engine_boot",
                cooldown_sec=60.0,
            )

        res = orig_delib(self, m1, m5, *args, **kwargs)
        try:
            if not isinstance(res, dict):
                return res
            if res.get("veto"):
                if is_live:
                    vr = str(res.get("veto_reason") or "")
                    if "سبريد" in vr:
                        emit_engine_alert("risk_guard", f"⚠️ <b>تنبيه درع السبريد:</b>\n<blockquote>{html.escape(vr)}</blockquote>", "spread_veto", 1200.0)
                    elif any(k in vr for k in ("خبر", "أخبار", "News", "CPI", "NFP", "FOMC")):
                        emit_engine_alert("risk_guard", f"📰 <b>تنبيه حارس الأخبار:</b>\n<blockquote>{html.escape(vr)}</blockquote>", "news_veto", 1800.0)
                    elif any(k in vr for k in ("اصطناعية", "قديمة", "انقطاع", "مجمدة")):
                        emit_engine_alert("risk_guard", f"📡 <b>تنبيه جودة البيانات:</b>\n<blockquote>{html.escape(vr)}</blockquote>", "data_veto", 1200.0)
                return res

            side = res.get("side")
            if side in ("BUY", "SELL"):
                h1_b = str(res.get("h1_bias") or "NEUTRAL")
                m15_adj, m15_b, m15_note = m15_structure_check(m5, side, h1_b)
                res["m15_bias"] = m15_b
                if abs(m15_adj) > 0.01:
                    ag = float(res.get("agree_pct") or 0.0)
                    res["agree_pct"] = round(max(0.0, min(99.5, ag + m15_adj)), 1)
                    if m15_note and isinstance(res.get("summary_lines"), list):
                        res["summary_lines"] = [m15_note] + res["summary_lines"]

                if is_live:
                    p = getattr(self, "policy", {}) or {}
                    if float(p.get("daily_live_r", 0.0)) <= -3.5:
                        emit_engine_alert(
                            "risk_guard",
                            f"🧯 <b>تنبيه قاطع حماية رأس المال:</b>\n<blockquote>• وصل صافي اليوم إلى <code>{float(p['daily_live_r']):+.2f}R</code>\n• تم خفض المخاطرة تلقائياً إلى <code>0.35%</code> وتشديد الإجماع إلى <code>82%</code> مع توافق H1 🛡️</blockquote>",
                            "daily_dd_cb",
                            3600.0,
                        )
        except Exception:
            pass
        return res

    council_cls.deliberate = _v40_deliberate
    council_cls._v40_attached = True


def attach_brain_v40(brain_cls) -> None:
    if getattr(brain_cls, "_v40_attached", False):
        return
    orig_evo = getattr(brain_cls, "evolve_regime", None)
    if callable(orig_evo):
        def _v40_evolve_regime(self, *args, **kwargs):
            res = orig_evo(self, *args, **kwargs)
            try:
                reg = args[0] if args else kwargs.get("regime", "")
                gen = int((getattr(self, "meta", {}) or {}).get("generation", 1))
                emit_engine_alert(
                    "evo_ai",
                    f"🧬 <b>تطور جيني جديد (#{gen}):</b>\n<blockquote>• تم تطوير وترقية استراتيجيات نظام <code>{html.escape(str(reg))}</code> تلقائياً بناءً على خبرة السوق ✅</blockquote>",
                    f"evo:{reg}:{gen}",
                    300.0,
                )
            except Exception:
                pass
            return res
        brain_cls.evolve_regime = _v40_evolve_regime

    orig_curr = getattr(brain_cls, "run_curriculum_training", None)
    if callable(orig_curr):
        def _v40_curriculum(self, *args, **kwargs):
            res = orig_curr(self, *args, **kwargs)
            try:
                if isinstance(res, dict) and int(res.get("tested", 0)) > 0:
                    emit_engine_alert(
                        "evo_ai",
                        f"📚 <b>اكتمل التدريب الذاتي بالخلفية:</b>\n<blockquote>• سيناريوهات مختبرة: <code>{res['tested']}</code> (✅ {res['wins']} | ❌ {res['losses']})\n• الجيل الحالي: <code>#{res.get('generation', 1)}</code></blockquote>",
                        "auto_curriculum",
                        1800.0,
                    )
            except Exception:
                pass
            return res
        brain_cls.run_curriculum_training = _v40_curriculum

    brain_cls._v40_attached = True


# =====================================================================
# 4. TELEGRAM ALERTS PREFERENCES UI
# =====================================================================

def render_v40_alerts_center(notice: str = ""):
    note_b = f"\n✨ <i>{html.escape(notice)}</i>\n" if notice else ""
    lines = []
    rows = []
    for k, lbl in ALERT_META:
        on = is_alert_enabled(k)
        lines.append(f"• {lbl}: {'🟢 مفعّل' if on else '⏸️ متوقف'}")
        rows.append([{"text": f"{'🟢' if on else '⏸️'} {lbl}", "callback_data": f"apexui:v40alerts:tog:{k}"}])

    rows.append([
        {"text": "✅ تفعيل الكل", "callback_data": "apexui:v40alerts:all_on"},
        {"text": "⏸️ إيقاف الكل", "callback_data": "apexui:v40alerts:all_off"},
    ])
    rows.append([{"text": "⏱️ إرسال الملخص الحي الآن", "callback_data": "apexui:v40alerts:pulse_now"}])
    rows.append([
        {"text": "🛡️ مركز OMEGA", "callback_data": "apexui:omega"},
        {"text": "👮 الأدمنية", "callback_data": "apexui:admins_v39"},
        {"text": "🏠 الرئيسية", "callback_data": "apexui:home"},
    ])

    txt = (
        "🔔 <b>إعدادات تنبيهات الخاص المهمة — v40</b>\n"
        "━━━━━━━━━━━━━━━━━━━━"
        f"{note_b}\n"
        + "\n".join(lines)
        + "\n━━━━━━━━━━━━━━━━━━━━\n"
        "💡 <i>الصفقات العادية تبقى للقنوات فقط، وهذه اللوحة تتحكم بالتنبيهات المهمة التي تصلك بالخاص.</i>"
    )
    return txt, {"inline_keyboard": rows}

# [APEX_FIX_V40_UNBLOCK_SIGNALS]
