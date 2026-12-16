#!/usr/bin/env python3
"""
APEX-DNA Low-RAM Diet Guard (Zero external dependencies)
- Tightens Python GC thresholds
- Calls glibc malloc_trim(0) every 8 min to return freed arenas to ChromeOS
- Runs SQLite WAL passive checkpoint + shrink_memory
- Caps oversized .log files (>512 KB -> keep last 128 KB)
"""
import ctypes
import gc
import os
import sqlite3
import threading
import time
from pathlib import Path

BASE = Path("/home/aliza6746/Trading_bot_777")
_STARTED = False
_LOCK = threading.Lock()
_LIBC = None

# APEX_SINGLE_INSTANCE_LOCK_V1
import errno
import fcntl
import sys

_INSTANCE_LOCKS = {}


def enforce_single_instance(proc_tag: str) -> None:
    expected = {"main": "main.py", "relay": "tg_relay_bot.py"}.get(proc_tag)
    if not expected:
        return
    running_script = os.path.basename(sys.argv[0] or "")
    if running_script != expected:
        return
    if proc_tag in _INSTANCE_LOCKS:
        return
    lock_dir = BASE / "data"
    lock_dir.mkdir(parents=True, exist_ok=True)
    lock_path = lock_dir / f".lock_{proc_tag}.pid"
    fp = open(lock_path, "a+")
    try:
        fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EAGAIN, errno.EACCES):
            print(f"[APEX-LOCK] Duplicate {expected} detected — exiting immediately.", flush=True)
            os._exit(0)
        raise
    fp.seek(0)
    fp.truncate()
    fp.write(f"{os.getpid()}\n")
    fp.flush()
    _INSTANCE_LOCKS[proc_tag] = fp



def _malloc_trim() -> None:
    global _LIBC
    try:
        if _LIBC is None:
            _LIBC = ctypes.CDLL("libc.so.6")
        _LIBC.malloc_trim(0)
    except Exception:
        pass


def _trim_large_logs(max_bytes: int = 524288, keep_bytes: int = 131072) -> None:
    scan_dirs = [BASE, BASE / "logs"]
    for d in scan_dirs:
        if not d.exists():
            continue
        try:
            for p in d.glob("*.log"):
                if p.is_file() and p.stat().st_size > max_bytes:
                    with p.open("rb") as f:
                        f.seek(-keep_bytes, os.SEEK_END)
                        tail = f.read()
                    nl = tail.find(b"\n")
                    if nl != -1:
                        tail = tail[nl + 1:]
                    with p.open("wb") as f:
                        f.write(tail)
        except Exception:
            pass


def _checkpoint_dbs() -> None:
    for db_name in ("apex_v15.db", "apex_pro_stats.db", "relay_acl.db"):
        db_path = BASE / "data" / db_name
        if not db_path.exists():
            continue
        try:
            conn = sqlite3.connect(str(db_path), timeout=2.0)
            conn.execute("PRAGMA cache_size=-2000")
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
            conn.execute("PRAGMA shrink_memory")
            conn.close()
        except Exception:
            pass


def run_diet_cycle(proc_tag: str = "bot") -> None:
    try:
        gc.collect()
        _malloc_trim()
        if proc_tag == "main":
            _checkpoint_dbs()
            _trim_large_logs()
    except Exception:
        pass


def start_ram_diet(proc_tag: str = "bot") -> None:
    enforce_single_instance(proc_tag)
    global _STARTED
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True

    try:
        gc.set_threshold(400, 8, 8)
    except Exception:
        pass

    try:
        interval = max(180, int(os.getenv("RAM_DIET_INTERVAL_SEC", "480")))
    except Exception:
        interval = 480

    def _loop() -> None:
        time.sleep(90)
        while True:
            run_diet_cycle(proc_tag)
            time.sleep(interval)

    t = threading.Thread(target=_loop, name=f"ram_diet_{proc_tag}", daemon=True)
    t.start()
