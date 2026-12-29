"""Policy and durable session checks. Never dispatch a live action."""
import json
from pathlib import Path
import tempfile
import unittest

from journal import Journal, digest
from pilot import append, bind, current, start_session, verify
from planner import DEFAULT


def action(kind, op, **fields):
    return dict(kind=kind, id="proposal", args=dict(op=op, **fields), after=[])


class PilotTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.cfg = dict(DEFAULT, disposable_target=True, apps={"editor":"/example/Editor.app"})
        self.j = Journal(Path(root.name)/"store", self.cfg)
        self.source = dict(context="prior", operations=["move"])
        self.move = action("desktop","move",context="prior",x=7,y=20)
        self.launch = action("launch","open",name="editor")

    def test_browser_binding(self):
        tab = "a"*32
        ref = "b"*64
        control = dict(selector="#go",visible=True,disabled=False)
        view = dict(tab=tab,observation=ref,controls=[control])
        click = action("browser","click",tab=tab,observation=ref,selector="#go")
        self.assertEqual(bind([click],view,self.cfg,tab),click)
        for changed in [dict(tab="c"*32),dict(observation="d"*64),
                        dict(controls=[]),dict(controls=[control | dict(visible=False)]),
                        dict(controls=[control | dict(disabled=True)])]:
            with self.assertRaises(ValueError):
                bind([click],view | changed,self.cfg,tab)
        for step in (self.move,self.launch,action("system","info"),
                     action("browser","open",url="https://example.org")):
            with self.assertRaises(ValueError):
                bind([step],view,self.cfg,tab)

    def test_desktop_scope(self):
        self.assertEqual(bind([self.move],self.source,self.cfg),self.move)
        with self.assertRaises(ValueError):
            bind([self.move],dict(context="new"),self.cfg)
        for proposal in ([self.move,self.move],[],[action("note","read",name="a")],
                         [action("desktop","observe",capture=True)],
                         [action("desktop","text",context="prior",text="no")],
                         [action("terminal","run",argv=["/bin/pwd"])]):
            with self.assertRaises(ValueError):
                bind(proposal,self.source,self.cfg)

    def test_launch_scope(self):
        self.assertEqual(bind([self.launch],self.source,self.cfg),self.launch)
        for config in (dict(disposable_target=False),dict(apps={}),dict(deny=["launch"])):
            with self.assertRaises(ValueError):
                bind([self.launch],self.source,self.cfg | config)
        with self.assertRaises(ValueError):
            bind([action("launch","open",name="editor",argv=["--extra"])],self.source,self.cfg)

    def test_stop_before_proposal(self):
        key = start_session(self.j,"open editor")
        self.assertEqual(current(self.j,key)["state"],"observing")
        self.j.control(key,"stop")
        with self.assertRaises(ValueError):
            append(self.j,key,self.launch,self.source)
        with self.assertRaises(ValueError):
            current(self.j,key)
        self.assertEqual(current(self.j,key,("stopped",))["plan"],[])

    def test_approval_and_observation(self):
        key = start_session(self.j,"open editor")
        append(self.j,key,bind([self.launch],self.source,self.cfg),self.source)
        pending = self.j.run(key)
        self.assertEqual(pending["state"],"approval")
        token = pending["challenge"]
        with self.j.tx() as db:
            payload, = db.execute("SELECT detail FROM events WHERE task=? AND event='proposed'",
                                  (key,)).fetchone()
            self.assertEqual(json.loads(payload)["source"], digest(self.source))
        changed = Journal(self.j.db.parent, self.cfg | dict(apps={"editor":"/different.app"}))
        with self.assertRaises(ValueError):
            changed.control(key,"approve",token)
        with self.assertRaises(ValueError):
            verify(self.j,key,self.source,True)
        self.j.control(key,"approve",token)
        self.j.control(key,"stop")
        self.assertEqual(self.j.run(key)["state"],"stopped")
        with self.j.tx() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE event='dispatched'").fetchone()[0],0)

    def test_interactive_pause_invalidates_dispatch(self):
        key = start_session(self.j,"open editor")
        self.j.control(key,"pause")
        with self.assertRaises(ValueError):
            self.j.control(key,"resume")
        with self.assertRaises(ValueError):
            append(self.j,key,self.launch,self.source)
        self.assertEqual(self.j.control(key,"stop")["state"],"stopped")
