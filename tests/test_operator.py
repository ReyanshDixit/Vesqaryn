"""Drive actual operator processes without a server, secrets or desktop permission."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from journal import Journal
from planner import DEFAULT


class OperatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"store"
        self.env = dict(os.environ,VESQ_HOME=str(self.root))
        self.env.pop("NVIDIA_API_KEY",None)

    def operator(self,*args,error=False):
        p = subprocess.run([sys.executable,"v.py","--json",*args],
                           env=self.env,capture_output=True,text=True,
                           stdin=subprocess.DEVNULL,timeout=30)
        self.assertEqual(p.returncode,1 if error else 0,p.stderr)
        return json.loads(p.stderr if error else p.stdout)

    def test_exact_previous_command(self):
        self.operator("provider","nvidia","nvidia/nemotron-3-ultra-550b-a55b")
        self.assertIn("key missing",self.operator("start","Propose a one step plan",error=True)["error"])
        t = self.operator("start","Report my system information")
        self.assertEqual(t["state"],"ready")
        self.assertEqual(self.operator("run",t["id"])["state"],"completed")
        result = self.operator("result",t["id"])
        self.assertTrue(next(iter(result["evidence"].values()))["result"]["system"])

    def test_noninteractive_denial(self):
        out = self.operator("agent","Open my editor","--desktop",error=True)
        self.assertIn("interactive",out["error"])
        self.assertEqual(self.operator("list"),[])

    def test_invalid_desktop_context(self):
        cfg = dict(DEFAULT,disposable_target=True)
        j = Journal(self.root,cfg)
        # Invalid context always fails before input, including on a real unlocked session.
        plan = [dict(id="denied",kind="desktop",args=dict(op="move",context="invalid",x=-1,y=-1),after=[])]
        task = j.create(plan)["id"]
        self.assertEqual(j.run(task)["state"],"approval")
        j.control(task,"stop")
        self.assertEqual(j.run(task)["state"],"stopped")
