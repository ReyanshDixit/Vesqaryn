import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest

from channel import serve, receive, request
from journal import Journal
from planner import DEFAULT, validate, propose
from v import settings


class Protocol(unittest.TestCase):
    def test_negative_wire(self):
        for data,error in [({"version":1,"ticket":"wrong"},"unauthorized"),
                           ({"version":2,"ticket":"one"},"version")]:
            a,b = socket.socketpair()
            with a,b:
                a.sendall(json.dumps(data).encode())
                a.shutdown(socket.SHUT_WR)
                serve(b,"one")
                b.shutdown(socket.SHUT_WR)
                self.assertEqual(receive(a),dict(ok=False,error=error))

    def test_disposable_target(self):
        step = dict(id="open",kind="browser",args={"op":"open","url":"https://example.org"},after=[])
        with self.assertRaises(ValueError):
            validate([step],DEFAULT)
        self.assertEqual(validate([step],dict(DEFAULT,disposable_target=True)),[step])

    def test_child(self):
        step = dict(id="list",kind="skill",args={"op":"list"},after=[])
        cfg = dict(DEFAULT,skills={"inspect":{"kind":"terminal","args":{"argv":["/bin/pwd"]}}})
        self.assertEqual(request(step,cfg,threading.Event()),{"ok":True,"skills":["inspect"]})
        step["args"] = {"op":"run","name":"inspect"}
        cfg["deny"]=["terminal"]
        with self.assertRaises(ValueError):
            validate([step],cfg)
        self.assertFalse(request(step,cfg,threading.Event())["ok"])
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(ValueError):
            request(step,cfg,cancel)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as path:
            def run(*args):
                return json.loads(subprocess.check_output([sys.executable,"v.py","--json",*args],
                    env=dict(os.environ,VESQ_HOME=str(Path(path)/"store"))))
            key = run("start","@examples/plan.json")["id"]
            token = run("run",key)["challenge"]
            run("pause",key)
            run("resume",key)
            new = run("run",key)["challenge"]
            self.assertNotEqual(new,token)
            run("approve",key,new)
            self.assertEqual(run("run",key)["state"],"completed")
            self.assertNotIn("quiet river",json.dumps(run("events",key)))
            self.assertIn("quiet river",json.dumps(run("result",key)))

    @unittest.skipUnless(os.getenv("VESQ_TEST_MODEL"),"requires operator-selected live model")
    def test_live_model(self):
        cfg = dict(settings(),steps=1,workers=1,apps={},skills={},mcp={})
        cfg["seconds"] = min(60,cfg["seconds"])
        cfg["tokens"] = min(1024,cfg["tokens"])
        from model_router import resolve
        self.assertTrue(resolve(cfg,"probe")==resolve(cfg,"planner"),"probe/planner routes differ")
        from planner import probe
        self.assertEqual(probe(cfg)["status"],"connected")
        plan = propose("Report host system info with only one system info step",cfg)
        self.assertTrue(len(plan)==1 and plan[0]["kind"]=="system" and plan[0]["args"]=={"op":"info"}
                        and set(plan[0])=={"kind","id","args","after"},"unexpected provider task")
        with tempfile.TemporaryDirectory() as path:
            j = Journal(Path(path)/"store",cfg)
            result = j.run(j.create(plan)["id"])
            self.assertEqual(result["state"],"completed","model task not completed")
            evidence = next(iter(result["evidence"].values()))
            import platform
            self.assertTrue(evidence["result"]["system"]==platform.system()
                            and evidence["result"]["machine"]==platform.machine(),"host evidence mismatch")
            print(json.dumps(dict(trace_id=result["id"],revision=result["revision"],
                                  receipt=evidence["receipt"],state=result["state"])))
