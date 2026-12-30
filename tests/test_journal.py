"""Integration checks against a private disposable SQLite store."""
import inspect
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

from journal import Journal, batch
from planner import DEFAULT, validate, propose


def info(name, *deps):
    return dict(id=name, kind="system", args=dict(op="info"), after=list(deps))


def write(name, text):
    return dict(id=name, kind="note", args=dict(op="create", name=name, text=text), after=[])


class JournalChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)/"store"
        self.cfg = dict(DEFAULT, workers=2)
        self.j = Journal(self.root, self.cfg)

    def test_dependencies_and_limits(self):
        for plan in ([info("a", "b"), info("b", "a")], [info("a", "unknown")],
                     [info("a"), info("a")], [write("../escape", "body")]):
            with self.assertRaises(ValueError):
                validate(plan, self.cfg)
        with self.assertRaises(ValueError):
            validate([info("a"), info("b")], dict(self.cfg, steps=1))
        with self.assertRaises(ValueError):
            validate([info("a")], dict(self.cfg, deny=["system"]))
        for url in ("http://example.invalid", "https://example.invalid"):
            with self.assertRaises(ValueError):
                propose("test", dict(self.cfg, models={"local":{"base":url}}))

    def test_conflicts_and_parallel_reads(self):
        plan = [write("first", "one"), write("second", "two"),
                info("a"), info("b"), info("c"), info("d", "first")]
        task = self.j.create(plan)
        self.assertEqual(batch(task, self.cfg), plan[2:4])
        waiting = self.j.run(task["id"])
        self.assertEqual(waiting["done"], ["a", "b", "c"])
        self.assertEqual(batch(waiting, self.cfg), plan[:1])
        with self.j.tx() as conn:
            groups = [json.loads(d)["operations"] for d, in conn.execute(
                "SELECT detail FROM events WHERE event='dispatched' ORDER BY rowid")]
        self.assertEqual([list(g) for g in groups], [["a","b"], ["c"]])

    def test_real_write_read_and_system(self):
        read = dict(id="read", kind="note", args=dict(op="read", name="memo"), after=["memo"])
        key = self.j.create([info("os"), write("memo", "exact"), read])["id"]
        pending = self.j.run(key)
        self.assertEqual(pending["state"], "approval")
        with self.j.tx() as c:
            self.assertEqual(c.execute("SELECT count(*) FROM notes").fetchone()[0], 0)
        self.j.control(key, "approve", pending["challenge"])
        done = self.j.run(key)
        self.assertEqual(done["state"], "completed")
        evidence = {v["step"]:v["result"] for v in done["evidence"].values()}
        self.assertEqual(evidence["os"]["machine"], platform.machine())
        self.assertEqual(evidence["read"]["body"], "exact")
        self.assertEqual(evidence["memo"], evidence["read"])
        self.assertEqual(self.j.run(key), done)
        duplicate = self.j.create([write("memo", "replace")])["id"]
        self.j.control(duplicate, "approve", self.j.run(duplicate)["challenge"])
        self.assertEqual(self.j.run(duplicate)["state"], "failed")
        with self.j.tx() as c:
            self.assertEqual(c.execute("SELECT body FROM notes").fetchall(), [("exact",)])

    def test_correction_and_config_invalidate_approval(self):
        key = self.j.create([info("os"), write("memo", "old")])["id"]
        previous = self.j.run(key)
        changed = Journal(self.root, dict(self.cfg, cdp="http://127.0.0.1:9222"))
        with self.assertRaises(ValueError):
            changed.control(key, "approve", previous["challenge"])
        self.j.control(key, "replan", ([write("memo", "new")], "correct", previous["revision"]))
        current = self.j.run(key)
        self.assertEqual(current["history"][0]["done"], ["os"])
        self.assertEqual(current["evidence"], previous["evidence"])
        with self.assertRaises(ValueError):
            self.j.control(key, "approve", previous["challenge"])
        self.j.control(key, "approve", current["challenge"])
        self.j.control(key, "pause")
        self.assertEqual(self.j.run(key)["state"], "paused")
        self.j.control(key, "resume")
        self.assertEqual(self.j.run(key)["state"], "approval")
        self.j.control(key, "stop")
        self.assertEqual(self.j.control(key, "stop")["state"], "stopped")
        self.assertEqual(self.j.run(key)["state"], "stopped")
        with self.j.tx() as c:
            self.assertFalse(c.execute("SELECT * FROM notes").fetchall())

    def test_question(self):
        q = dict(id="q", kind="ask", args=dict(op="question", text="Which?"), after=[])
        key = self.j.create([q, info("os","q")])["id"]
        self.assertEqual(self.j.run(key)["state"], "question")
        self.j.control(key,"respond","this machine")
        self.assertEqual(self.j.run(key)["done"], ["q","os"])

    def test_worker_crash_after_effect_before_observation(self):
        key = self.j.create([write("memo","once")])["id"]
        self.j.control(key, "approve", self.j.run(key)["challenge"])
        # Kill a real interpreter on return from dispatch after its SQLite commit.
        child = """
import os,sys,json,threading
from pathlib import Path
from journal import Journal
from target import dispatch
def crash(frame, event, arg):
    if frame.f_code is dispatch.__code__ and event == 'return' and arg and arg.get('ok'):
        os._exit(73)
    return crash
threading.settrace(crash)
Journal(Path(sys.argv[1]), json.loads(sys.argv[2])).run(sys.argv[3])
"""
        p = subprocess.run([sys.executable, "-c", child, str(self.root), json.dumps(self.cfg), key],
                           cwd=Path(inspect.getfile(Journal)).parent, timeout=10)
        self.assertEqual(p.returncode, 73)
        restarted = Journal(self.root, self.cfg)
        from orchestrator import recover
        self.assertEqual(recover(restarted)["quarantined"],[key])
        self.assertEqual(recover(restarted)["quarantined"],[])
        with self.assertRaises(ValueError):
            restarted.control(key,"stop")
        lost = restarted.run(key)
        self.assertEqual(lost["state"], "uncertain")
        self.assertEqual(restarted.run(key), lost)
        with self.assertRaises(ValueError):
            restarted.control(key, "resolve", "confirmed")
        with restarted.tx() as c:
            self.assertEqual(c.execute("SELECT body FROM notes").fetchall(), [("once",)])
            self.assertEqual(c.execute("SELECT count(*) FROM events WHERE event='dispatched'").fetchone()[0], 1)
