"""APEX-DNA v17.0 — Central Configuration (7-Agent Council + Adaptive Profit Securing)."""

import os
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

SYMBOL = os.getenv("SYMBOL", "XAU/USD")
DATA_TICKER = os.getenv("DATA_TICKER", "GC=F")
SCAN_INTERVAL_SEC = int(os.getenv("SCAN_INTERVAL_SEC", "15"))

# Realistic Gold (XAU/USD) Risk & Target Calibration
MIN_SL_USD = float(os.getenv("MIN_SL_USD", "5.0"))
MAX_SL_USD = float(os.getenv("MAX_SL_USD", "9.5"))
EARLY_BE_TRIGGER_R = float(os.getenv("EARLY_BE_TRIGGER_R", "0.55"))
BE_PROFIT_LOCK_USD = float(os.getenv("BE_PROFIT_LOCK_USD", "0.60"))
TRAIL_STEP_USD = float(os.getenv("TRAIL_STEP_USD", "2.50"))

# Sequential 1-by-1 High-Frequency Cadence
TARGET_TRADES_MIN = int(os.getenv("TARGET_TRADES_MIN", "35"))
TARGET_TRADES_MAX = int(os.getenv("TARGET_TRADES_MAX", "55"))
MAX_DAILY_TRADES = int(os.getenv("MAX_DAILY_TRADES", "75"))
MAX_OPEN_TRADES = 1
MIN_COOLDOWN_SEC = int(os.getenv("MIN_COOLDOWN_SEC", "20"))
MAX_HOLD_MINUTES = int(os.getenv("MAX_HOLD_MINUTES", "30"))

# Multi-Agent Council & Evolutionary Learning
STRATEGIES_PER_REGIME = int(os.getenv("STRATEGIES_PER_REGIME", "6"))
EVOLVE_EVERY_CLOSES = int(os.getenv("EVOLVE_EVERY_CLOSES", "3"))
ONLINE_LEARN_RATE = float(os.getenv("ONLINE_LEARN_RATE", "0.14"))
LOSS_VETO_SIMILARITY = float(os.getenv("LOSS_VETO_SIMILARITY", "0.94"))
BASE_CONFIDENCE_THR = float(os.getenv("BASE_CONFIDENCE_THR", "0.15"))
MIN_CONFIDENCE_THR = float(os.getenv("MIN_CONFIDENCE_THR", "0.06"))
MAX_CONFIDENCE_THR = float(os.getenv("MAX_CONFIDENCE_THR", "0.38"))
MAX_TRAINING_TRADES = int(os.getenv("MAX_TRAINING_TRADES", "4"))
COUNCIL_MIN_AGREE = int(os.getenv("COUNCIL_MIN_AGREE", "4"))

# Decoupled Relay Bot Bridge
RELAY_URL = os.getenv("RELAY_URL", "http://127.0.0.1:8787/event")
RELAY_CMD_URL = os.getenv("RELAY_CMD_URL", RELAY_URL.rsplit("/", 1)[0] + "/commands")
RELAY_SECRET = os.getenv("RELAY_SECRET", "apex_777_bridge_key")
QUEUE_FILE = Path(os.getenv("QUEUE_FILE", "data/signal_queue.jsonl"))
DB_PATH = Path(os.getenv("DB_PATH", "data/apex_v15.db"))
REPORT_HOUR_BAGHDAD = int(os.getenv("REPORT_HOUR_BAGHDAD", "23"))
