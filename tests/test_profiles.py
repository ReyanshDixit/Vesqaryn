import argparse
import json
import os
from pathlib import Path
import tempfile
import unittest

from planner import DEFAULT
from profiles import register, handle


class ProfileTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.path = self.home/"config.json"
        self.parser = argparse.ArgumentParser()
        register(self.parser.add_subparsers(dest="cmd",required=True))

    def command(self,*values):
        args = self.parser.parse_args(["provider",*values])
        data = json.loads(self.path.read_text()) if self.path.exists() else {}
        return handle(args,self.home,dict(DEFAULT|data,cdp="private-endpoint"))

    def test_preserve_switch_and_hide(self):
        self.path.write_text('{"deny":["terminal"]}')
        marker = "private-test-marker"
        key = "NVIDIA_API_KEY"
        if key in os.environ:
            self.addCleanup(os.environ.__setitem__,key,os.environ[key])
        else:
            self.addCleanup(os.environ.pop,key)
        os.environ[key] = marker
        selected = self.command("nvidia","test/model","--vision")
        self.assertEqual(selected,self.command("list"))
        self.assertTrue(selected["models"]["nvidia"]["key_present"])
        self.assertTrue(selected["models"]["nvidia"]["vision"])
        self.assertNotIn(marker,json.dumps(selected)+self.path.read_text())
        local = self.command("local","qwen3:0.6b")
        self.assertEqual(local["alias"],"local")
        self.assertEqual(self.command("use","nvidia"),selected)
        data = json.loads(self.path.read_text())
        self.assertEqual(data["deny"],["terminal"])
        self.assertNotIn("cdp",data)
        if os.name=="posix":
            self.assertEqual(self.path.stat().st_mode & 0o077,0)

    def test_invalid_no_write(self):
        for values in (("use","unknown"),("nvidia","nvapi-test"),("local","bad model")):
            with self.assertRaises(ValueError):
                self.command(*values)
            self.assertFalse(self.path.exists())
