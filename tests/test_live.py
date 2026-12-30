import json
import tempfile
import threading
import unittest
from pathlib import Path
from queue import Queue

from journal import Journal
from live import Turn, checked, clean, literal, profile, unresolved, view
from model_router import nvidia
from orchestrator import recover
from planner import DEFAULT, validate


class LiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = dict(DEFAULT, disposable_target=True)
        self.j = Journal(Path(folder.name)/"test", self.cfg)
        self.raw = dict(ok=True, app="com.apple.TextEdit", windowID=1, context="window-test",
                        screenRecording=True, accessibility=True, focusState={"inputAllowed":True},
                        operations=["text","key"], ocr="private@example.org")

    def test_permissions_and_target(self):
        for change in [dict(accessibility=False),dict(screenRecording=False),dict(ok=False),
                       dict(app="wrong"),dict(windowID=None),dict(focusState={})]:
            with self.assertRaises(ValueError):
                view(self.raw | change, "desktop", self.raw["app"])

    def test_scoped_read_not_an_ordinary_plan(self):
        step = dict(id="x",kind="desktop",after=[],args=dict(op="observe",scope=self.raw["app"],capture=False))
        with self.assertRaises(ValueError):
            validate([step], self.cfg)
        validate([step],self.cfg,scoped=True)
        step["args"]["capture"] = True
        with self.assertRaises(ValueError):
            validate([step],self.cfg,scoped=True)

    def test_redaction_and_stale_actions(self):
        src = view(self.raw, "desktop", self.raw["app"])
        self.assertEqual(src["ocr"],"[redacted]")
        self.assertNotIn("example",clean("Bearer example"))
        action = literal("type Hello",src)
        checked(action,src,self.cfg)
        for change in [dict(context="stale"),dict(text="sk-123456789"),
                       dict(text="a\nb"),dict(text="\U00010400"*11),dict(text="\u202eabc")]:
            with self.assertRaises(ValueError):
                checked([dict(action[0], args=action[0]["args"] | change)],src,self.cfg)
        with self.assertRaises(ValueError):
            checked([dict(id="evil",kind="terminal",after=[],args=dict(op="run",argv=["echo"]))],src,self.cfg)

    def test_filter_selectors(self):
        raw = dict(ok=True,tab="test",focused=True,url="https://example.org/?private",
                   observation="test",session="session",text="",scrollY=0,
                   controls=[dict(selector="#sk-123456789",visible=True,disabled=False)])
        src = view(raw,"browser","test")
        self.assertEqual(src["controls"],[])
        self.assertNotIn("private",json.dumps(src))

    def test_interrupt_invalidates_consent(self):
        events = Queue()
        turn = Turn(self.j, lambda *args: events.put(args))
        def wait():
            try:
                turn.ask("send",{})
            except InterruptedError:
                events.put("cancelled")
        worker = threading.Thread(target=wait,daemon=True)
        worker.start()
        _,_,nonce = events.get(timeout=2)
        turn.answer(dict(op="send", token="stale"))
        turn.interrupt()
        turn.answer(dict(op="send",token=nonce))
        self.assertEqual(events.get(timeout=2),"cancelled")
        worker.join(2)
        self.assertTrue(turn.answers.empty())

    def test_crash_and_no_replay(self):
        t = self.j.create(literal("Type hello", self.raw))
        t.update(live=True,interactive=True,active={"literal":"orphan"})
        with self.j.tx() as db:
            self.j.save(db,t,"dispatched")
        self.assertEqual(unresolved(self.j),[t["id"]])
        self.assertEqual(recover(self.j)["quarantined"],[t["id"]])
        with self.assertRaises(ValueError):
            self.j.run(t["id"])
        self.j.control(t["id"],"resolve","abandon")
        self.assertFalse(unresolved(self.j))

    def test_profile_binding(self):
        with self.assertRaises(ValueError):
            profile(DEFAULT)
        models = {"nvidia":nvidia("text")}
        first = profile(dict(DEFAULT,models=models,alias="nvidia"))
        custom = dict(base="https://example.org/v1",model="test",allow_remote=True,key_env="CUSTOM_KEY")
        cfg = dict(DEFAULT,models={"custom":custom},alias="custom")
        with self.assertRaises(ValueError):
            profile(cfg)
        cfg["credential_endpoints"] = {"CUSTOM_KEY":custom["base"]}
        self.assertNotEqual(first["account"],profile(cfg)["account"])

    @unittest.skipUnless(__import__("sys").platform == "darwin", "Mac app pipe")
    def test_correction_during_countdown(self):
        import os
        import subprocess
        import sys
        home = self.j.db.parent
        (home/"config.json").write_text('{"disposable_target":true}')
        with subprocess.Popen([sys.executable,"-E","-s","-u","live.py"],
                              env=dict(os.environ,VESQ_HOME=str(home)),
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
            def state():
                return json.loads(child.stdout.readline())["state"]
            self.assertEqual(state(),"ready")
            print(json.dumps(dict(op="start",goal="Type Hello",kind="desktop",
                                  scope="com.apple.TextEdit",local=True)),file=child.stdin,flush=True)
            self.assertEqual(state(),"working")
            print('{"op":"correct"}',file=child.stdin,flush=True)
            self.assertEqual(state(),"paused")
            child.stdin.close()
            child.wait(timeout=10)
        with self.j.tx() as db:
            task = json.loads(db.execute("SELECT body FROM tasks").fetchone()[0])
        self.assertEqual(task["state"],"stopped")
        self.assertEqual(task["plan"],[])
