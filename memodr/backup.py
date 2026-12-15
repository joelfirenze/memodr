"""A copy of the brain every day, so a slip or a broken file never costs more than a day.

While Memodr runs, it copies the brain into data/backups/ once a day (the first time it starts that day, then
hourly checks), using SQLite's own backup so the copy is whole even while you write. The newest KEEP copies stay;
older ones are removed. To go back to one: close Memodr, copy the backup over data/memodr.db, start Memodr.
"""
from __future__ import annotations

import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

KEEP = 7


def folder(brain) -> Path:
    return Path(brain.path).resolve().parent / "backups"


def copies(brain) -> list[Path]:
    stem = Path(brain.path).stem
    return sorted(folder(brain).glob(f"{stem}-????-??-??.db"))


def make(brain, today: date | None = None) -> Path | None:
    """Today's copy, unless there already is one. Returns the new file, or None."""
    today = today or date.today()
    f = folder(brain)
    f.mkdir(parents=True, exist_ok=True)
    target = f / f"{Path(brain.path).stem}-{today.isoformat()}.db"
    if target.exists():
        return None
    part = target.with_name(target.name + ".part")
    dest = sqlite3.connect(part)
    try:
        with brain.lock:
            brain.db.backup(dest)
    finally:
        dest.close()
    part.replace(target)
    for old in copies(brain)[:-KEEP]:
        old.unlink()
    return target


def keep_going(brain, every: int = 3600) -> None:
    """For a background thread: make the day's copy, then check again every hour."""
    while True:
        try:
            make(brain)
        except Exception as e:  # a full disk or a locked file shouldn't stop Memodr
            sys.stderr.write(f"  backup skipped: {e}\n")
        time.sleep(every)
