"""Per-task reservations and a cross-process inference gate."""
from contextlib import contextmanager, closing
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
import json
import os
import sqlite3
import time
import uuid

active = ContextVar("vesq_run",default=None)


def integer(n, label, minimum=1):
    if type(n) is not int or n < minimum:
        raise ValueError("invalid "+label)
    return n


class Budget:
    def __init__(self,cfg):
        self.started = time.monotonic()
        self.end = self.started + integer(cfg["seconds"],"deadline")
        self.attempts = integer(cfg.get("max_attempts",cfg["steps"]),"attempts")
        self.tokens = integer(cfg.get("max_total_tokens",cfg["steps"]*(cfg["tokens"]+131072)),"token budget")
        self.money = cfg.get("max_cost_microusd")
        if self.money is not None:
            integer(self.money,"cost budget",0)
        self.id = uuid.uuid4().hex
        self.calls = 0

    def remaining(self):
        left = self.end-time.monotonic()
        if left <= 0:
            raise ValueError("task deadline exceeded")
        return left

    def reserve(self,profile,payload):
        self.remaining()
        prompt = len(json.dumps(payload,allow_nan=False).encode()) + 128
        output = integer(payload["max_tokens"],"max tokens")
        amount = prompt+output
        if amount > integer(profile.get("context_window",2**40),"context window"):
            raise ValueError("estimated context window exceeded")
        if not self.attempts or amount>self.tokens:
            raise ValueError("inference attempts or tokens exhausted")
        if self.money is not None:
            price = integer(profile.get("microusd_per_token"),"microusd_per_token",0)
            if payload.get("messages") and any(isinstance(m.get("content"),list) for m in payload["messages"]):
                raise ValueError("image cost unknown under cost cap")
            if price*amount>self.money:
                raise ValueError("cost budget exhausted")
            self.money -= price*amount
        self.tokens -= amount
        self.attempts -= 1
        self.calls += 1


def bounded(fn):
    @wraps(fn)
    def run(*args,**kwargs):
        cfg = args[0].cfg if hasattr(args[0],"cfg") else (args[2] if len(args)>2 else kwargs['cfg'])
        token = active.set(Budget(cfg))
        try:
            return fn(*args,**kwargs)
        finally:
            active.reset(token)
    return run


@contextmanager
def gate(cfg,profile,payload):
    budget = active.get() or Budget(cfg)
    budget.reserve(profile,payload)
    limit = integer(cfg.get("requests_per_minute",30),"requests per minute")
    root = Path(os.environ.get("VESQ_HOME",Path.home()/".vesqaryn"))
    from journal import private_home
    if not private_home(root):
        raise ValueError("private directory required")
    lock = root/"inference.sqlite"
    quota = root/"rate.sqlite"
    if lock.is_symlink() or quota.is_symlink():
        raise ValueError("unsafe inference storage")
    try:
        with closing(sqlite3.connect(lock,timeout=0)) as db:
            db.execute("BEGIN IMMEDIATE")
            with closing(sqlite3.connect(quota,timeout=0)) as q, q:
                q.execute("CREATE TABLE IF NOT EXISTS calls(at REAL, run TEXT, attempt INTEGER)")
                now = time.time()
                q.execute("DELETE FROM calls WHERE at<=?",(now-60,))
                if q.execute("SELECT count(*) FROM calls").fetchone()[0]>=limit:
                    raise ValueError("request rate exhausted")
                q.execute("INSERT INTO calls VALUES(?,?,?)",(now,budget.id,budget.calls))
            yield budget
            budget.remaining()
    except sqlite3.Error:
        raise ValueError("inference busy or quota storage unavailable") from None
