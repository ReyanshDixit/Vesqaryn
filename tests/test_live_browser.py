"""Disposable real Chromium test. Only the approvals are supplied by the test."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest

from journal import Journal
from live import Turn, unresolved
from planner import DEFAULT
from target import dispatch


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"""<title>Test</title>
        <button id="go" onclick="this.innerText='Count '+(++window.count)">Go</button>
        <button id="change" onclick="this.innerText='Updated'">Change</button>
        <p>private@example.org</p><script>window.count=0</script>""")


@unittest.skipUnless(os.getenv("VESQ_TEST_CDP"), "requires disposable Chromium")
class LiveBrowser(unittest.TestCase):
    def invoke(self, op, **args):
        step = dict(kind="browser", id="test", after=[], args=dict(op=op, **args))
        value = dispatch(step, self.cfg, Event(), None)
        self.assertTrue(value["ok"], value.get("error"))
        return value

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = dict(DEFAULT, disposable_target=True, cdp=os.environ["VESQ_TEST_CDP"], seconds=45)
        self.j = Journal(Path(folder.name), self.cfg)
        self.j.live_owner = True
        server = HTTPServer(("127.0.0.1", 0), Page)
        self.addCleanup(server.server_close)
        Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.tab = self.invoke("open", url=f"http://127.0.0.1:{server.server_port}/")["tab"]
        self.addCleanup(self.close_tab)
        self.events = Queue()
        self.turn = Turn(self.j, lambda *args: self.events.put(args), delay=0)
        msg = dict(kind="browser", goal="Click #go", scope=self.tab, local=True)
        self.worker = Thread(target=self.turn.work, args=(msg,))
        self.worker.start()
        self.addCleanup(self.worker.join, 10)
        self.addCleanup(self.turn.interrupt)

    def close_tab(self):
        self.invoke("close", tab=self.tab, observation=self.read()["observation"])

    def read(self):
        return self.invoke("observe", tab=self.tab)

    def expect(self, state):
        while True:
            event = self.events.get(timeout=30)
            if event[0] != "working":
                self.assertEqual(event[0], state, event[1])
                return event[1:]

    def test_act_recheck(self):
        preview, token = self.expect("act")
        self.assertNotIn("private@example.org", preview)
        self.assertIn("[redacted]", preview)
        self.assertNotIn("Count", self.read()["text"])
        self.turn.answer(dict(op="act", token=token))
        evidence, confirmation = self.expect("verify")
        result = json.loads(evidence)
        self.assertTrue(result["changed"])
        self.assertNotIn("Count", result["before"]["text"])
        self.assertIn("Count 1", result["after"]["text"])
        self.turn.answer(dict(op="verify", token=confirmation))
        self.expect("completed")
        self.assertIn("Count 1", self.read()["text"])
        self.assertFalse(unresolved(self.j))
        self.assertNotIn(b"private@example.org", self.j.db.read_bytes())

    def test_cancel_rejects_old_approval(self):
        _, token = self.expect("act")
        self.turn.interrupt()
        self.turn.answer(dict(op="act", token=token))
        self.expect("paused")
        self.assertNotIn("Count", self.read()["text"])

    def test_stale_target(self):
        _, token = self.expect("act")
        self.invoke("click", tab=self.tab, selector="#change", observation=self.read()["observation"])
        self.turn.answer(dict(op="act", token=token))
        self.assertIn("Target changed", self.expect("halted")[0])
        self.assertNotIn("Count", self.read()["text"])

    def test_interrupted_review_requires_reconciliation(self):
        _, token = self.expect("act")
        self.turn.answer(dict(op="act", token=token))
        self.expect("verify")
        self.turn.interrupt()
        self.expect("review required")
        self.assertEqual(unresolved(self.j), [self.turn.key])
        self.assertIn("Count 1", self.read()["text"])
        self.j.control(self.turn.key, "resolve", "abandon")
        self.assertFalse(unresolved(self.j))
        self.assertIn("Count 1", self.read()["text"])
