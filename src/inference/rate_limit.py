"""Process-wide rolling request budgets and bounded HTTP retry delays."""

from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math
from pathlib import Path
import sqlite3
from contextlib import closing
from threading import Lock
import time


class RequestBudget:
    def __init__(self, requests_per_minute, *, clock=time.monotonic, sleep=time.sleep):
        if type(requests_per_minute) is not int or requests_per_minute < 1:
            raise ValueError("requests_per_minute must be a positive integer")
        self.limit = requests_per_minute
        self.clock = clock
        self.sleep = sleep
        self.starts = deque()
        self.lock = Lock()

    def acquire(self, on_wait):
        while True:
            with self.lock:
                now = self.clock()
                while self.starts and now - self.starts[0] >= 60:
                    self.starts.popleft()
                if len(self.starts) < self.limit:
                    self.starts.append(now)
                    return
                delay = 60 - (now - self.starts[0])
            on_wait(delay)
            self.sleep(delay)


_budgets = {}
_lock = Lock()


class SQLiteRequestBudget:
    """Share admission across processes using one local SQLite file."""

    def __init__(self, path, scope, limit):
        if type(limit) is not int or limit < 1:
            raise ValueError("requests_per_minute must be a positive integer")
        self.path, self.scope, self.limit = Path(path), scope, limit

    def reserve(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS quota (scope TEXT, started REAL)")
            now = time.time()
            db.execute(
                "DELETE FROM quota WHERE scope = ? AND started <= ?",
                (self.scope, now - 60),
            )
            count, oldest = db.execute(
                "SELECT count(*), min(started) FROM quota WHERE scope = ?",
                (self.scope,),
            ).fetchone()
            if count >= self.limit:
                return max(0, oldest + 60 - now)
            db.execute("INSERT INTO quota VALUES (?, ?)", (self.scope, now))
            return None

    def acquire(self, on_wait):
        try:
            while (delay := self.reserve()) is not None:
                on_wait(delay)
                time.sleep(delay)
        except sqlite3.Error as exc:
            raise RuntimeError(
                "Shared inference quota database is unavailable"
            ) from exc


def shared_budget(scope, limit):
    with _lock:
        key = (scope, limit)
        if key not in _budgets:
            _budgets[key] = RequestBudget(limit)
        return _budgets[key]


def retry_delay(headers, fallback):
    value = headers.get("Retry-After") if headers else None
    if value is None:
        return fallback
    try:
        seconds = float(value)
    except ValueError:
        try:
            seconds = (
                parsedate_to_datetime(value) - datetime.now(timezone.utc)
            ).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return fallback
    return max(0, seconds) if math.isfinite(seconds) else fallback
