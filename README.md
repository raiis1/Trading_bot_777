# APEX-DNA v15.0 — Self-Evolving XAU/USD Scalp Engine (30–40 Trades/Day)

## الهيكلية المختصرة (Zero Bloat — 4 ملفات بايثون فقط)
- `config.py` — الإعدادات المركزية وتحميل `.env`.
- `market_feed.py` — سحب بيانات الذهب الحية (`1m` + `5m`) مع إعادة المحاولة تلقائياً.
- `apex_brain.py` — العقل التطوري (`APEX-DNA v15.0`): 16 ميزة كمية، 4 أنظمة سوق، Thompson Sampling بايزي، حلبة ظل (Shadow Arena)، ذاكرة أخطاء تباينية (Contrastive Memory)، وابتكار استراتيجيات جديدة تلقائياً مع منظم وتيرة 30–40 صفقة يومياً.
- `main.py` — حلقة التشغيل وإدارة الصفقات (التعزيز + TP1 وحجز الصفقة BE + TP2/TP3/SL) والتقرير اليومي كل 24 ساعة.
- **`tg_relay_bot.py` (ملف معزول مستقل)** — البوت الوسيط لتليجرام؛ يعمل بمفرده تماماً عبر `Tor` ويستقبل الصفقات عبر HTTP Relay أو ملف الطابور.

## التنصيب على Termux
```bash
pkg update -y && pkg upgrade -y && pkg install -y python tor git
git clone <رابط_مستودعك_على_GitHub> apex_dna_v15 && cd apex_dna_v15
pip install -r requirements.txt
cp .env.example .env
nano .env   # ضع BOT_TOKEN الخاص ببوتك هنا
```

## التشغيل
1. شغّل البوت الوسيط المعزول (في نافذة أو بالخلفية):
```bash
tor > logs/tor.log 2>&1 &
python3 tg_relay_bot.py &
```
2. شغّل محرك التداول:
```bash
bash start_termux.sh
```
