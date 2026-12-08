"""Centralized configuration for APEX-DNA v15.0 Trading Engine."""

import os
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_dotenv()

# Market Settings
SYMBOL = os.getenv("SYMBOL", "XAU/USD")
DATA_TICKER = os.getenv("DATA_TICKER", "GC=F")
SCAN_INTERVAL_SEC = int(os.getenv("SCAN_INTERVAL_SEC", "30"))

# High-Frequency Adaptive Scalp Targets (30-40 trades/day)
TARGET_TRADES_MIN = int(os.getenv("TARGET_TRADES_MIN", "30"))
TARGET_TRADES_MAX = int(os.getenv("TARGET_TRADES_MAX", "40"))
MAX_DAILY_TRADES = int(os.getenv("MAX_DAILY_TRADES", "42"))
MAX_OPEN_TRADES = int(os.getenv("MAX_OPEN_TRADES", "3"))
MIN_COOLDOWN_SEC = int(os.getenv("MIN_COOLDOWN_SEC", "180"))  # 3 min min gap between entries
MAX_HOLD_MINUTES = int(os.getenv("MAX_HOLD_MINUTES", "45"))

# Evolution & Scientific Learning Parameters
STRATEGIES_PER_REGIME = int(os.getenv("STRATEGIES_PER_REGIME", "6"))
EVOLVE_EVERY_CLOSES = int(os.getenv("EVOLVE_EVERY_CLOSES", "8"))
LOSS_VETO_SIMILARITY = float(os.getenv("LOSS_VETO_SIMILARITY", "0.93"))
BASE_CONFIDENCE_THR = float(os.getenv("BASE_CONFIDENCE_THR", "0.24"))
MIN_CONFIDENCE_THR = float(os.getenv("MIN_CONFIDENCE_THR", "0.10"))
MAX_CONFIDENCE_THR = float(os.getenv("MAX_CONFIDENCE_THR", "0.48"))

# Decoupled Relay Bot Connection (No Telegram Token needed in engine!)
RELAY_URL = os.getenv("RELAY_URL", "http://127.0.0.1:8787/event")
RELAY_SECRET = os.getenv("RELAY_SECRET", "apex_v15_secret_change_me")
QUEUE_FILE = Path(os.getenv("QUEUE_FILE", "data/signal_queue.jsonl"))

# Persistence & Reports
DB_PATH = Path(os.getenv("DB_PATH", "data/apex_v15.db"))
REPORT_HOUR_BAGHDAD = int(os.getenv("REPORT_HOUR_BAGHDAD", "23"))
