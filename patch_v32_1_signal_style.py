#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v32.1 — Exact Custom Signal Card Style + Institutional Channel Updates
- Formats new BUY/SELL channel signals into the exact requested clean template:
    🟢GOLD BUY NOW🟢 / 🔴GOLD SELL NOW🔴
- Keeps all v32 bilingual blockquote trade status updates (Breakeven, Book, TP1-3, Close, SL).
- Strictly preserves apex_channels_reports.py (SHA-256 verified before & after).
- Zero new dependencies, ~0.2 MB RAM, ignores private developer DMs & reports.
"""

import hashlib
import py_compile
import shutil
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups" / f"v32_1_signal_style_{time.strftime('%Y%m%d_%H%M%S')}"
ARCHIVE_DIR = BASE_DIR / "backups" / "archived_old_scripts"
PROTECTED_FILE = BASE_DIR / "apex_channels_reports.py"
UI_MARKER = "# === APEX_UI_V32_HOOK ==="


def sha256_file(path: Path) -> str:
    if not path.exists():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


UI_FORMATTER_CODE = r'''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX-DNA v32.1 Channel Formatter (Pure Stdlib, Zero Bloat)
1. Formats new BUY/SELL signals to exact custom GOLD BUY/SELL NOW card.
2. Upgrades short trade status replies to bilingual <blockquote> cards.
"""

import html
import re

SKIP_KEYWORDS = (
    "تقرير", "ختام", "ملخص", "إحصائيات", "احصائيات", "اشتراك",
    "الدعم", "نخبة", "تواصل", "السوق مغلق", "سجل", "لوحة",
)


def _strip_markup(text: str) -> str:
    s = re.sub(r"<[^>]+>", " ", text)
    s = html.unescape(s)
    s = s.replace("*", " ").replace("`", " ").replace("_", " ")
    return re.sub(r"[ \t]+", " ", s)


def _extract_pips(text: str):
    m = re.search(r"([+-]?\s*\d+(?:\.\d+)?)\s*(?:نقطة|نقطه|نقاط|pips?)\b", text, re.IGNORECASE)
    return m.group(1).replace(" ", "") if m else None


def _extract_price(text: str):
    m = re.search(r"\b(\d{4}(?:\.\d{1,2})?)\b", text)
    return m.group(1) if m else None


def _fmt_signed(val: str, default_sign: str = "+") -> str:
    if not val:
        return ""
    v = val.strip()
    return v if v[0] in ("+", "-") else f"{default_sign}{v}"


def _format_new_signal(raw: str):
    """Detects a new XAU/USD signal and converts it to the exact custom template."""
    if "GOLD BUY NOW" in raw or "GOLD SELL NOW" in raw:
        return None
    if not any(k in raw for k in ("توصية جديدة", "NEW SIGNAL", "إشارة جديدة", "صفقة جديدة")):
        return None
    if any(k in raw for k in ("تم إغلاق", "تقرير", "ختام", "ملخص")):
        return None

    clean = _strip_markup(raw)

    # Detect direction (prioritize Arabic header so BUY/SELL beats any WAIT mismatch)
    side = None
    first_chunk = "\n".join(clean.splitlines()[:8])
    if "شراء" in first_chunk:
        side = "BUY"
    elif "بيع" in first_chunk:
        side = "SELL"
    elif re.search(r"\bBUY\b", clean, re.IGNORECASE):
        side = "BUY"
    elif re.search(r"\bSELL\b", clean, re.IGNORECASE):
        side = "SELL"
    if not side:
        return None

    # Extract Entry, Re-entry, SL
    m_entry = re.search(r"(?:نقطة\s*الدخول|الدخول|Entry)\s*[:：\-]?\s*(\d{3,5}(?:\.\d{1,3})?)", clean, re.IGNORECASE)
    m_re = re.search(r"(?:نقطة\s*التعزيز|التعزيز|Re-?entry)\s*[:：\-]?\s*(\d{3,5}(?:\.\d{1,3})?)", clean, re.IGNORECASE)
    m_sl = re.search(r"(?:وقف\s*الخسارة|وقف\s*الخساره|Stop\s*Loss|\bSL\b)\s*[:：\-]?\s*(\d{3,5}(?:\.\d{1,3})?)", clean, re.IGNORECASE)

    # Extract TPs (deduplicated in order across bilingual blocks)
    tp_matches = re.findall(r"\bTP\s*[1-5]?\s*[:：\-]?\s*(\d{3,5}(?:\.\d{1,3})?)", clean, re.IGNORECASE)
    tps = []
    for val in tp_matches:
        if val not in tps:
            tps.append(val)

    if not (m_entry and m_sl and tps):
        return None

    entry = m_entry.group(1)
    reentry = m_re.group(1) if m_re else None
    sl = m_sl.group(1)

    header = "🟢GOLD BUY NOW🟢" if side == "BUY" else "🔴GOLD SELL NOW🔴"
    entry_block = [f"✅ نقطة الدخول {entry}"]
    if reentry:
        entry_block.append(f"✅ نقطة التعزيز  {reentry}")

    tp_block = [f"TP  {tp}" for tp in tps[:4]]

    return (
        f"{header}\n\n"
        + "\n".join(entry_block)
        + "\n\n"
        + "\n".join(tp_block)
        + f"\n\n⛔️SL {sl}"
    )


def format_channel_message(raw_text: str):
    """
    Returns (new_text, True) if transformed, else (raw_text, False).
    """
    if not isinstance(raw_text, str):
        return raw_text, False
    raw = raw_text.strip()
    if not raw or "GOLD BUY NOW" in raw or "GOLD SELL NOW" in raw:
        return raw_text, False

    # 1. Exact custom New Signal card (runs before blockquote/length guards)
    sig_card = _format_new_signal(raw)
    if sig_card:
        return sig_card, True

    # 2. Never reformat existing blockquotes, long messages, or reports/announcements
    low = raw.lower()
    if "<blockquote" in low or len(raw) > 260:
        return raw_text, False
    if any(k in raw for k in SKIP_KEYWORDS):
        return raw_text, False

    pips = _extract_pips(raw)
    price = _extract_price(raw)

    # 3. Stop Loss Hit
    if (
        any(k in raw for k in ("وقف الخسارة", "ضرب الستوب", "الستوب", "خسارة"))
        or re.search(r"\b(?:sl\s*hit|stop\s*loss)\b", low)
    ) and not any(k in raw for k in ("انقل", "بدون مخاطرة", "نقطة الدخول")):
        sp = _fmt_signed(pips, "-") if pips else ""
        ar_tag = f" — {html.escape(sp)} نقطة" if sp else " — وقف الخسارة"
        en_tag = f" — {html.escape(sp)} PIPS" if sp else ""
        ar_extra = f"\n• النتيجة: <code>{html.escape(sp)}</code> نقطة" if sp else ""
        en_extra = f"\n• Result: <code>{html.escape(sp)}</code> pips" if sp else ""
        return (
            f"🔻 <b>إغلاق الصفقة | XAU/USD{ar_tag}</b>\n"
            f"<blockquote>• تم تفعيل وقف الخسارة لحماية الحساب{ar_extra}\n"
            f"• نلتزم بإدارة المخاطر والتعويض بالفرصة القادمة</blockquote>\n\n"
            f"🔻 <b>STOP LOSS HIT | XAU/USD{en_tag}</b>\n"
            f"<blockquote>• Protective stop triggered{en_extra}\n"
            f"• Risk controlled — onto the next setup</blockquote>"
        ), True

    # 4. Targets Hit (TP3 / TP2 / TP1)
    if "tp3" in low or "الهدف الثالث" in raw or "كامل الأهداف" in raw or "الهدف النهائي" in raw:
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_p = f" (<code>{html.escape(sp)}</code> نقطة)" if sp else ""
        en_p = f" (<code>{html.escape(sp)}</code> pips)" if sp else ""
        return (
            f"🏆 <b>تحقق الهدف النهائي | XAU/USD — TP3</b>\n"
            f"<blockquote>• تم تحقيق كامل الأهداف بنجاح{ar_p}\n"
            f"• إغلاق كامل على ربح — بالعافية للجميع</blockquote>\n\n"
            f"🏆 <b>FULL TARGET | XAU/USD — TP3 SMASHED</b>\n"
            f"<blockquote>• All targets achieved cleanly{en_p}\n"
            f"• Full close in profit</blockquote>"
        ), True

    if "tp2" in low or "الهدف الثاني" in raw:
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_p = f" (<code>{html.escape(sp)}</code> نقطة)" if sp else ""
        en_p = f" (<code>{html.escape(sp)}</code> pips)" if sp else ""
        return (
            f"🎯 <b>تحقق الهدف الثاني | XAU/USD — TP2</b>\n"
            f"<blockquote>• تم ضرب الهدف الثاني بنجاح{ar_p}\n"
            f"• ارفع التأمين لحماية الأرباح المتراكمة</blockquote>\n\n"
            f"🎯 <b>TP2 HIT | XAU/USD — TARGET REACHED</b>\n"
            f"<blockquote>• Second target smashed cleanly{en_p}\n"
            f"• Trail stop to lock in profits</blockquote>"
        ), True

    if "tp1" in low or "الهدف الأول" in raw or "الهدف الاول" in raw:
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_p = f" (<code>{html.escape(sp)}</code> نقطة)" if sp else ""
        en_p = f" (<code>{html.escape(sp)}</code> pips)" if sp else ""
        return (
            f"🎯 <b>تحقق الهدف الأول | XAU/USD — TP1</b>\n"
            f"<blockquote>• تم ضرب الهدف الأول بنجاح{ar_p}\n"
            f"• احجز جزءاً من الأرباح وأمّن المتبقي على الدخول</blockquote>\n\n"
            f"🎯 <b>TP1 HIT | XAU/USD — TARGET REACHED</b>\n"
            f"<blockquote>• First target smashed cleanly{en_p}\n"
            f"• Book partials &amp; move SL to breakeven</blockquote>"
        ), True

    # 5. Closed at Breakeven
    if any(k in raw for k in ("إغلاق", "اغلاق", "خروج", "closed")) and any(
        k in low for k in ("تعادل", "دخول", "breakeven", "0 نقطة", "0 pip")
    ):
        return (
            "⚖️ <b>إغلاق على تعادل | XAU/USD — خروج آمن</b>\n"
            "<blockquote>• تم إغلاق الصفقة على نقطة الدخول\n"
            "• رأس المال محمي بالكامل (0 مخاطرة)</blockquote>\n\n"
            "⚖️ <b>CLOSED AT BREAKEVEN | XAU/USD</b>\n"
            "<blockquote>• Position closed safely at entry\n"
            "• Capital fully protected (0 risk)</blockquote>"
        ), True

    # 6. Closed in Profit
    if any(k in low for k in ("إغلاق", "اغلاق", "مغلق", "closed")) and any(
        k in low for k in ("ربح", "profit", "✅", "💰", "+")
    ):
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_hdr = f" — {html.escape(sp)} نقطة" if sp else " — ربح صافي"
        en_hdr = f" — {html.escape(sp)} PIPS" if sp else ""
        ar_line2 = f"• النتيجة الصافية: <code>{html.escape(sp)}</code> نقطة" if sp else "• تم جني الأرباح وإنهاء المتابعة"
        en_line2 = f"• Net Result: <code>{html.escape(sp)}</code> pips" if sp else "• Profits locked &amp; trade completed"
        return (
            f"✅ <b>إغلاق على ربح | XAU/USD{ar_hdr}</b>\n"
            f"<blockquote>• تم تأمين وإغلاق الصفقة بنجاح\n"
            f"{ar_line2}</blockquote>\n\n"
            f"✅ <b>CLOSED IN PROFIT | XAU/USD{en_hdr}</b>\n"
            f"<blockquote>• Position secured and closed cleanly\n"
            f"{en_line2}</blockquote>"
        ), True

    # 7. Re-entry Activated
    if any(k in low for k in ("تعزيز", "re-entry", "reentry")):
        pr_ar = f" عند <code>{html.escape(price)}</code>" if price else ""
        pr_en = f" at <code>{html.escape(price)}</code>" if price else ""
        return (
            f"⚡ <b>تفعيل التعزيز | XAU/USD — دخول ثانٍ</b>\n"
            f"<blockquote>• تم تفعيل أمر التعزيز بنجاح{pr_ar}\n"
            f"• التزم بنفس وقف الخسارة والأهداف</blockquote>\n\n"
            f"⚡ <b>RE-ENTRY ACTIVE | XAU/USD</b>\n"
            f"<blockquote>• Re-entry order triggered cleanly{pr_en}\n"
            f"• Maintain original SL &amp; targets</blockquote>"
        ), True

    # 8. Partial Profit / Book (احجز)
    if re.search(r"(?:^|[\s🔥✅💎💰⚡])(?:احجز|إحجز|حجز|جني)(?:$|[\s🔥✅💎💰⚡!.,])", raw) or any(
        k in low for k in ("partial", "book profit", "take partial")
    ):
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_p = f" (<code>{html.escape(sp)}</code> نقطة)" if sp else ""
        en_p = f" (<code>{html.escape(sp)}</code> pips)" if sp else ""
        return (
            f"💎 <b>حجز أرباح | XAU/USD — جني جزئي</b>\n"
            f"<blockquote>• احجز جزءاً من الأرباح الآن{ar_p}\n"
            f"• أمّن المتبقي على الدخول واستمر للأهداف</blockquote>\n\n"
            f"💎 <b>PARTIAL PROFIT | XAU/USD — BOOK NOW</b>\n"
            f"<blockquote>• Secure partial profits now{en_p}\n"
            f"• Keep the rest risk-free for targets</blockquote>"
        ), True

    # 9. Breakeven / Secure (امن)
    if re.search(r"(?:^|[\s🔥✅🛡⚡])(?:أمن|امن|تأمين|تامين)(?:$|[\s🔥✅🛡⚡!.,])", raw) or any(
        k in low for k in ("breakeven", "break even", "risk free", "secure")
    ):
        sp = _fmt_signed(pips, "+") if pips else ""
        ar_p = f"\n• الربح الجاري: <code>{html.escape(sp)}</code> نقطة" if sp else ""
        en_p = f"\n• Running: <code>{html.escape(sp)}</code> pips" if sp else ""
        return (
            f"🛡 <b>تأمين الصفقة | XAU/USD — دخول آمن</b>\n"
            f"<blockquote>• انقل وقف الخسارة إلى نقطة الدخول{ar_p}\n"
            f"• الصفقة الآن بدون مخاطرة</blockquote>\n\n"
            f"🛡 <b>BREAKEVEN | XAU/USD — RISK FREE</b>\n"
            f"<blockquote>• Move Stop Loss to Entry{en_p}\n"
            f"• Trade is now risk-free</blockquote>"
        ), True

    return raw_text, False


def install_telegram_channel_formatter():
    """Wraps requests.Session.request once to format outgoing channel sendMessage payloads."""
    try:
        import requests
    except Exception:
        return

    sess_cls = requests.Session
    if getattr(sess_cls, "_apex_ui_v32_wrapped", False):
        return

    orig_request = sess_cls.request

    def _wrapped_request(self, method, url, *args, **kwargs):
        try:
            u = str(url or "")
            if "api.telegram.org/bot" in u and "/sendMessage" in u:
                for key in ("json", "data"):
                    payload = kwargs.get(key)
                    if isinstance(payload, dict) and "text" in payload and "chat_id" in payload:
                        cid = str(payload.get("chat_id", "")).strip()
                        # Channels/groups ONLY (-100... or @channel), NEVER private developer DMs
                        if cid.startswith("-") or cid.startswith("@"):
                            new_text, changed = format_channel_message(payload.get("text"))
                            if changed:
                                updated = dict(payload)
                                updated["text"] = new_text
                                updated["parse_mode"] = "HTML"
                                kwargs[key] = updated
                        break
        except Exception:
            pass
        return orig_request(self, method, url, *args, **kwargs)

    sess_cls.request = _wrapped_request
    sess_cls._apex_ui_v32_wrapped = True
'''

RELAY_HOOK = """

# === APEX_UI_V32_HOOK ===
try:
    from apex_ui_formatter import install_telegram_channel_formatter
    install_telegram_channel_formatter()
except Exception:
    pass
"""


def backup_file(path: Path):
    if path.exists():
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, BACKUP_DIR / path.name)


def rollback():
    print("!!! Rolling back from backup...", flush=True)
    if BACKUP_DIR.exists():
        for f in BACKUP_DIR.iterdir():
            if f.is_file():
                shutil.copy2(f, BASE_DIR / f.name)
    print("Rollback completed.", flush=True)


def main():
    before_hash = sha256_file(PROTECTED_FILE)
    print(f"[GUARD] apex_channels_reports.py SHA-256 BEFORE: {before_hash[:16]}...")

    try:
        # 1. Update apex_ui_formatter.py
        ui_path = BASE_DIR / "apex_ui_formatter.py"
        if ui_path.exists():
            backup_file(ui_path)
        ui_path.write_text(UI_FORMATTER_CODE.lstrip(), encoding="utf-8")
        print("[UPDATED] apex_ui_formatter.py (v32.1 exact GOLD BUY/SELL NOW card)")

        # 2. Ensure tg_relay_bot.py has hook
        relay_path = BASE_DIR / "tg_relay_bot.py"
        if relay_path.exists():
            text = relay_path.read_text(encoding="utf-8")
            if UI_MARKER not in text:
                backup_file(relay_path)
                if 'if __name__ == "__main__":' in text:
                    parts = text.rsplit('if __name__ == "__main__":', 1)
                    new_text = parts[0].rstrip() + "\n" + RELAY_HOOK.strip() + '\n\nif __name__ == "__main__":' + parts[1]
                elif "if __name__ == '__main__':" in text:
                    parts = text.rsplit("if __name__ == '__main__':", 1)
                    new_text = parts[0].rstrip() + "\n" + RELAY_HOOK.strip() + "\n\nif __name__ == '__main__':" + parts[1]
                else:
                    new_text = text.rstrip() + "\n" + RELAY_HOOK.strip() + "\n"
                relay_path.write_text(new_text, encoding="utf-8")
                print("[PATCHED] tg_relay_bot.py hook installed")
            else:
                print("[OK] tg_relay_bot.py hook already active.")

        # 3. Compile check
        for fname in ("apex_ui_formatter.py", "tg_relay_bot.py"):
            fp = BASE_DIR / fname
            if fp.exists():
                py_compile.compile(str(fp), doraise=True)
        print("[VERIFY] py_compile passed 100%.")

        # 4. SHA-256 verification on protected channel file
        after_hash = sha256_file(PROTECTED_FILE)
        print(f"[GUARD] apex_channels_reports.py SHA-256 AFTER : {after_hash[:16]}...")
        assert before_hash == after_hash, "CRITICAL: Protected channel file changed!"
        print("[GUARD] ✅ apex_channels_reports.py 100% UNTOUCHED.")

        # 5. Archive previous v32 patch file
        old_p = BASE_DIR / "patch_v32_channel_ui.py"
        if old_p.exists():
            ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_p), str(ARCHIVE_DIR / old_p.name))

        # 6. Live self-test & preview
        sys.path.insert(0, str(BASE_DIR))
        import importlib
        import apex_ui_formatter as auf
        importlib.reload(auf)

        sample_sell = (
            "🔴 توصية جديدة | XAU/USD — بيع\n"
            "<blockquote>• الدخول: <code>3681.19</code>\n"
            "• التعزيز: <code>3684.18</code>\n"
            "• وقف الخسارة: <code>3686.17</code>\n"
            "• الأهداف: | TP1 <code>3676.46</code> | TP2 <code>3671.04</code> | TP3 <code>3667.24</code></blockquote>\n\n"
            "🔴 NEW SIGNAL | XAU/USD — WAIT\n"
            "<blockquote>• Entry: 3681.19\n• Re-entry: 3684.18\n• Stop Loss: 3686.17\n"
            "• Targets: TP1 3676.46 | TP2 3671.04 | TP3 3667.24</blockquote>"
        )
        sample_buy = (
            "🟢 توصية جديدة | XAU/USD — شراء\n"
            "<blockquote>• الدخول: 3679.52\n• التعزيز: 3676.02\n"
            "• وقف الخسارة: 3673.49\n• الأهداف: | TP1 3685.11 | TP2 3691.76 | TP3 3695.56</blockquote>"
        )
        out_buy, ok_b = auf.format_channel_message(sample_buy)
        out_sell, ok_s = auf.format_channel_message(sample_sell)
        assert ok_b and ok_s, "Signal formatting self-test failed!"
        assert "🟢GOLD BUY NOW🟢" in out_buy and "🔴GOLD SELL NOW🔴" in out_sell
        print("\n--- BUY PREVIEW ---\n" + out_buy)
        print("\n--- SELL PREVIEW ---\n" + out_sell + "\n-------------------")

    except Exception as e:
        print(f"[ERROR] Patch failed: {e}", flush=True)
        rollback()
        sys.exit(1)

    print("\n✅ APEX-DNA v32.1 Signal Style installed cleanly!")


if __name__ == "__main__":
    main()
