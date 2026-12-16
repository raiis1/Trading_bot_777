#!/usr/bin/env python3
"""
APEX-DNA v47.0 — Crash-Safe Trade Journal (JSONL Auto-Rotating) & Versioned Feature Store.
Pure Python / Low RAM for 24/7 Chromebook Linux.
"""
import json
import pathlib
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

BOT_DIR = pathlib.Path.home() / "Trading_bot_777"
DEFAULT_JOURNAL = BOT_DIR / "logs" / "trade_journal.jsonl"
DEFAULT_DB = BOT_DIR / "data" / "apex_v15.db"


class TradeJournal:
    """Append-only crash-safe trade lifecycle journal with automatic 1 MB rotation."""

    def __init__(self, path: pathlib.Path = DEFAULT_JOURNAL, max_bytes: int = 1048576) -> None:
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.max_bytes = int(max_bytes)
        self._lock = threading.Lock()

    def _rotate_if_needed(self) -> None:
        try:
            if self.path.exists() and self.path.stat().st_size > self.max_bytes:
                lines = self.path.read_text("utf-8", "ignore").splitlines()[-500:]
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
                tmp.replace(self.path)
        except Exception:
            pass

    def _append(self, rec: Dict[str, Any]) -> None:
        try:
            with self._lock:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                self._rotate_if_needed()
        except Exception:
            pass

    def log_send(self, oid: str, data: Dict[str, Any]) -> None:
        slim = {
            k: data.get(k)
            for k in ("side", "entry", "sl", "tp1", "strategy_id", "regime", "council_agree_pct")
            if k in data
        }
        self._append({"op": "SEND", "oid": str(oid), "data": slim, "ts": round(time.time(), 2)})

    def log_confirm(self, oid: str, broker_id: str = "LIVE_PAPER") -> None:
        self._append({"op": "CONFIRMED", "oid": str(oid), "broker_id": str(broker_id), "ts": round(time.time(), 2)})

    def log_close(self, oid: str, pnl_r: float, pnl_pips: int = 0, stage: str = "") -> None:
        self._append({
            "op": "CLOSE",
            "oid": str(oid),
            "pnl_r": round(float(pnl_r), 4),
            "pnl_pips": int(pnl_pips),
            "stage": str(stage),
            "ts": round(time.time(), 2),
        })

    def recover_unconfirmed(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        sent: Dict[str, Dict[str, Any]] = {}
        done = set()
        try:
            for ln in self.path.read_text("utf-8", "ignore").splitlines()[-1000:]:
                if not ln.strip():
                    continue
                try:
                    e = json.loads(ln)
                except Exception:
                    continue
                op = e.get("op")
                oid = str(e.get("oid") or "")
                if not oid:
                    continue
                if op == "SEND":
                    sent[oid] = e
                elif op in ("CONFIRMED", "CLOSE"):
                    done.add(oid)
        except Exception:
            return []
        return [ev for oid, ev in sent.items() if oid not in done]


class FeatureStore:
    """Versioned 16-feature trade snapshot store backed by SQLite WAL (bounded to 1,000 rows)."""

    VERSION = "v47_16f"
    N_FEATURES = 16

    def __init__(self, db_path: pathlib.Path = DEFAULT_DB) -> None:
        self.db_path = pathlib.Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._inserts = 0
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path), timeout=8)
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA synchronous=NORMAL")
        return c

    def _init_db(self) -> None:
        with self._conn() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS feature_snapshots ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, trade_id TEXT, version TEXT, "
                "vec_json TEXT, regime TEXT, ts TEXT)"
            )
            c.commit()

    def snapshot(self, trade_id: str, vec: Any, regime: str) -> None:
        try:
            vlist = [round(float(x), 5) for x in (vec.tolist() if hasattr(vec, "tolist") else vec)]
            ts = datetime.now(timezone.utc).isoformat()
            with self._conn() as c:
                c.execute(
                    "INSERT INTO feature_snapshots (trade_id, version, vec_json, regime, ts) VALUES (?,?,?,?,?)",
                    (str(trade_id), self.VERSION, json.dumps(vlist), str(regime), ts),
                )
                self._inserts += 1
                if self._inserts % 50 == 0:
                    c.execute(
                        "DELETE FROM feature_snapshots WHERE id NOT IN "
                        "(SELECT id FROM feature_snapshots ORDER BY id DESC LIMIT 1000)"
                    )
                c.commit()
        except Exception:
            pass

    def replay(self, trade_id: str) -> Optional[Dict[str, Any]]:
        try:
            with self._conn() as c:
                row = c.execute(
                    "SELECT version, vec_json, regime, ts FROM feature_snapshots WHERE trade_id=? ORDER BY id DESC LIMIT 1",
                    (str(trade_id),),
                ).fetchone()
            if not row:
                return None
            return {"version": row[0], "vec": json.loads(row[1]), "regime": row[2], "ts": row[3]}
        except Exception:
            return None
