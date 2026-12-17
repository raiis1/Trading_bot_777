#!/usr/bin/env python3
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
