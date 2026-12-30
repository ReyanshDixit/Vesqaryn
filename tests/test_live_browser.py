"""Disposable real Chromium test. Only the approvals are supplied by the test."""
import json
import os
import socket
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
import unittest

from journal import Journal, digest
from live import Turn, unresolved
from planner import DEFAULT
from target import dispatch


class Page(BaseHTTPRequestHandler):
    timeout = 10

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


@unittest.skipUnless(os.getenv("VESQ_TEST_CDP"), "requires loopback browser environment")
class FixtureConcurrency(unittest.TestCase):
    def test_idle_preconnect_does_not_block_navigation(self):
        accepted = Event()

        class Probe(Page):
            def setup(self):
                super().setup()
                accepted.set()

        with ThreadingHTTPServer(("127.0.0.1", 0), Probe) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with socket.create_connection(server.server_address, timeout=3):
                    self.assertTrue(accepted.wait(3), "Fixture must accept idle preconnect first")
                    client = HTTPConnection(*server.server_address, timeout=3)
                    try:
                        client.request("GET", "/")
                        response = client.getresponse()
                        self.assertEqual(response.status, 200, "Idle socket blocked navigation")
                        self.assertIn(b'id="go"', response.read(), "Fixture must serve the click target")
                    except TimeoutError:
                        self.fail("Idle preconnect must not starve navigation")
                    finally:
                        client.close()
            finally:
                server.shutdown()
                worker.join(3)
            self.assertFalse(worker.is_alive(), "Fixture shutdown must finish with no active server")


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
        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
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

    def journal_trace(self):
        with self.j.tx() as db:
            task = self.j.get(db, self.turn.key)
            rows = db.execute("SELECT event,detail FROM events WHERE task=? ORDER BY rowid",
                              (task["id"],)).fetchall()
        events = [(name,json.loads(raw)) for name,raw in rows]
        self.assertTrue(events and all(e["revision"] == task["revision"] for _,e in events),
                        "D1 journal events must bind to the same task revision")
        return task, events

    def snapshot(self, src, go, change="Change"):
        controls = [(c["selector"],c["label"]) for c in src["controls"] if c["visible"]]
        self.assertEqual(controls, [("#go",go),("#change",change)],
                         "D2 visible DOM buttons must match exactly and be unique")
        self.assertEqual(src["tab"], self.tab, "D2 tab identity must remain bound")
        self.assertRegex(src["observation"], "^[a-f0-9]{64}$",
                         "D2 each snapshot must have a valid CDP observation ID")
        return dict(observation=src["observation"], visible_buttons=controls)

    def test_act_recheck(self):
        preview, token = self.expect("act")
        self.assertNotIn("private@example.org", preview)
        self.assertIn("[redacted]", preview)
        prior = json.loads(preview)
        before = self.snapshot(prior["observed"],"Go")
        bound = dict(op="click",selector="#go",observation=before["observation"],tab=self.tab)
        self.assertEqual(prior["exact_action"]["args"],bound,
                         "D3 approved click must bind to the original selector and observation")
        self.assertEqual(self.snapshot(self.read(),"Go"),before,
                         "D3 target cannot change before grant")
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
        self.assertEqual(result["before"],prior["observed"],"D4 approved source must survive dispatch")
        after = self.snapshot(result["after"],"Count 1")
        self.assertNotEqual(before["observation"],after["observation"],
                            "D4 click must yield a new DOM fingerprint")
        self.assertEqual(self.snapshot(self.read(),"Count 1"),after,
                         "D4 independent CDP recheck must confirm exactly one click")
        task, events = self.journal_trace()
        names = ["proposed","approval","approve","dispatched","observed","review","operator_verified"]
        self.assertEqual([name for name,_ in events if name in names],names,
                         "D5 dispatch requires one approval, one result and one verification")
        details = dict(events)
        self.assertEqual([s["args"] for s in task["plan"]],[bound],
                         "D5 journal plan must match operator preview")
        step = task["plan"][0]
        self.assertEqual(details["approve"]["decision"],self.j.binding(task,step),
                         "D5 approval must authenticate the persisted plan revision")
        oid = details["observed"]["observation"]
        operation = details["observed"]["operation"]
        self.assertEqual(details["dispatched"]["operations"],{step["id"]:operation},
                         "D5 operation ID must match sole dispatched step")
        self.assertEqual(task["evidence"][oid]["operation"],operation,
                         "D5 journal evidence must link to dispatched operation")
        hashes = [details[k]["source"] for k in ("proposed","operator_verified")]
        self.assertEqual(hashes,[digest(result[k]) for k in ("before","after")],
                         "D5 journal source hashes must match both observed DOM views")
        print("VESQ_D_TRACE="+json.dumps(dict(trace_id=task["id"], revision=task["revision"],
              operation=operation, evidence_id=oid, step=step["id"], events=names,
              before=before, approved=bound, after=after, source_hashes=hashes,
              rechecked=True),separators=(",",":")),flush=True)

    def test_cancel_rejects_old_approval(self):
        _, token = self.expect("act")
        self.turn.interrupt()
        self.turn.answer(dict(op="act", token=token))
        self.expect("paused")
        self.assertNotIn("Count", self.read()["text"])

    def test_stale_target(self):
        preview, token = self.expect("act")
        before = self.snapshot(json.loads(preview)["observed"],"Go")
        self.invoke("click", tab=self.tab, selector="#change", observation=self.read()["observation"])
        self.turn.answer(dict(op="act", token=token))
        self.assertIn("Target changed", self.expect("halted")[0])
        self.assertNotIn("Count", self.read()["text"])

        after = self.snapshot(self.read(),"Go","Updated")
        self.assertNotEqual(before["observation"],after["observation"],
                            "D6 fixture must invalidate the original observation")
        task, events = self.journal_trace()
        self.assertFalse(any(n=="dispatched" for n,_ in events) or task["evidence"],
                         "D6 stale observation must never authorize dispatch")
        print("VESQ_D_TRACE="+json.dumps(dict(trace_id=task["id"], revision=task["revision"],
              before=before, after=after, rejected_selector="#go", dispatches=0,
              reason="Target changed"),separators=(",",":")),flush=True)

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


@unittest.skipUnless(os.getenv("VESQ_TEST_CDP"), "requires disposable Chromium")
class BrowserLease(unittest.TestCase):
    def test_session_lifecycle(self):
        from journal import uid
        from service import TargetService
        with TemporaryDirectory() as d:
            cfg = dict(DEFAULT, disposable_target=True, service_caps=["browser"],
                       cdp=os.environ["VESQ_TEST_CDP"])
            svc = TargetService(Path(d)/"store",cfg)
            server = ThreadingHTTPServer(("127.0.0.1",0),Page)
            Thread(target=server.serve_forever,daemon=True).start()
            try:
                call = lambda path,body,grant=False: svc.call("operator",path,body,grant)
                sid = call("/session/initiate",dict(capabilities=["browser"]))["session_id"]
                revision = uid()
                def effect(op,epoch,**args):
                    path = "/browser/"+op
                    body = dict(session_id=sid,epoch=epoch,revision=revision,step=uid(),
                                operation_id=uid(),args=args)
                    pending = call(path,body)
                    self.assertEqual(pending["status"],"approval","browser action needs exact grant")
                    grant = dict(body,nonce=pending["nonce"])
                    receipt = call(path,grant,True)
                    self.assertEqual(receipt["status"],"completed","controller action failed")
                    self.assertEqual(call(path,grant,True),receipt,"duplicate operation changed effect")
                    return receipt["result"]
                start = effect("open",0,url=f"http://127.0.0.1:{server.server_port}/")
                tab = start["tab"]
                self.assertIn("Go",start["text"],"fixture must be visible before dispatch")
                after = effect("click",1,tab=tab,selector="#go",observation=start["observation"])
                self.assertIn("Count 1",after["text"],"leased action must click once")
                with self.assertRaisesRegex(ValueError,"stale observation"):
                    effect("click",2,tab=tab,selector="#go",observation=start["observation"])
                self.assertTrue(effect("close",2,tab=tab,observation=after["observation"])["closed"],
                                "tab must close before lease release")
                call("/session/cleanup",dict(session_id=sid))
                self.assertNotIn(sid,svc.sessions,"cleanup must invalidate session")
            finally:
                server.shutdown()
                server.server_close()
                svc.close()
