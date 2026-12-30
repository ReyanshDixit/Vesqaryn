import json, os, platform, subprocess, sys, tempfile, unittest
from pathlib import Path


class QuickCommands(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env = dict(os.environ, VESQ_HOME=str(Path(folder.name) / "private"))
        self.env.pop("NVIDIA_API_KEY", None)

    def invoke(self, *args, error=False):
        p = subprocess.run([sys.executable, "v.py", "--json", *args],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=30, env=self.env)
        self.assertEqual(p.returncode, int(error), p.stderr)
        return json.loads(p.stderr if error else p.stdout)

    def test_select_list_probe(self):
        self.invoke("provider", "nvidia", "nvidia/nemotron-3-ultra-550b-a55b")
        cfg = self.invoke("provider", "list")
        self.assertEqual(cfg["alias"], "nvidia")
        self.assertIs(cfg["models"]["nvidia"]["key_present"], False)
        self.assertIn("key", self.invoke("provider", "test", error=True)["error"].lower())
        self.assertEqual(self.invoke("list"), [])

    def test_execute_host(self):
        result = self.invoke("execute", "info")
        self.assertEqual(result["state"], "completed")
        self.assertIn(platform.system(), json.dumps(result["results"]))
        self.assertEqual(self.invoke("status", result["id"])["state"], "completed")

    def test_approval(self):
        t = self.invoke("execute", "@examples/plan.json")
        self.assertEqual(t["state"], "approval")
        self.assertEqual(t["requested"]["kind"], "note")
        self.assertTrue(t["challenge"])
        self.assertEqual(t["done"], ["host"])
        self.invoke("approve", t["id"], "wrong", error=True)
        self.assertEqual(self.invoke("status", t["id"])["state"], "approval")
        self.invoke("stop", t["id"])
        self.assertEqual(self.invoke("run", t["id"])["state"], "stopped")
