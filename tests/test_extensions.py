import os
import subprocess
import sys
import threading
import time
import unittest
from extensions import execute, drain


class Extensions(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()

    def run_child(self, source, timeout=3):
        child = subprocess.Popen([sys.executable, "-c", source], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE)
        return drain(child, self.stop, time.monotonic()+timeout)

    @unittest.skipIf(os.name=="nt","POSIX Docker stream reader unavailable on Windows")
    def test_process(self):
        result = self.run_child('import sys;print(1);print(2,file=sys.stderr);sys.exit(7)')
        self.assertEqual((result["stdout"], result["stderr"], result["exit"]), ("1\n", "2\n", 7))
        self.assertEqual(self.run_child('print("a"*80000)')["error"], "output limit")
        self.assertEqual(self.run_child('import time;time.sleep(10)', .2)["error"], "timeout")
        threading.Timer(.1, self.stop.set).start()
        self.assertEqual(self.run_child('import time;time.sleep(10)')["error"], "cancelled")

    def test_scopes(self):
        cfg = {"skills": {"x": {"kind": "skill", "args": {}}},
               "mcp": {"a": {"url": "http://example.invalid", "tools": ["read"]}}}
        self.assertEqual(execute("skill", {"op":"list"}, cfg, self.stop)["skills"], ["x"])
        for kind, args in [
            ("skill", dict(op="run", name="x")),
            ("skill", dict(op="run", name="x", args={})),
            ("mcp", dict(op="call", server="a", tool="write")),
            ("mcp", dict(op="list", server="a")),
            ("terminal", dict(argv=["/bin/true"]))]:
            self.assertFalse(execute(kind, args, cfg, self.stop)["ok"])

    @unittest.skipUnless(os.getenv("VESQ_TEST_IMAGE"), "requires local digest-pinned Docker image")
    def test_boundary(self):
        cfg = {"image": os.environ["VESQ_TEST_IMAGE"]}
        for command, ok in [("echo ok > local && cat local", True),
                            ("echo no > /tmp/out", False), ("echo no > ../out", False),
                            ("ln -s /tmp/out local && echo no > local", False)]:
            result = execute("terminal", {"argv":["/bin/sh","-c",command]}, cfg, self.stop)
            self.assertEqual(result.get("ok"), ok, result)
            if ok:
                self.assertEqual(result["stdout"], "ok\n")
            else:
                self.assertIn("Read-only", result["stderr"])

    @unittest.skipUnless(os.getenv("VESQ_TEST_MCP"), "requires trusted MCP server with echo")
    def test_echo(self):
        cfg = {"mcp":{"a":{"url":os.environ["VESQ_TEST_MCP"],"tools":["echo"]}}}
        tools = execute("mcp", dict(op="list",server="a"), cfg, self.stop)
        self.assertEqual([t["name"] for t in tools["tools"]], ["echo"])
        result = execute("mcp", dict(op="call",server="a",tool="echo",
                         arguments={"message":"vesq-probe"}), cfg, self.stop)
        self.assertTrue(result["ok"])
        self.assertIn("vesq-probe",result["result"]["content"][0]["text"])
