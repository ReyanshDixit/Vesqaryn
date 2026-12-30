import argparse
from pathlib import Path
import sqlite3
import tempfile
import unittest

from journal import Journal
from planner import DEFAULT
from sandboxes import handle, register, resolve


class SandboxTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name) / "home"
        self.parser = argparse.ArgumentParser()
        register(self.parser.add_subparsers())

    def command(self, *args):
        return handle(self.parser.parse_args(["sandbox", *args]), self.home, DEFAULT)

    def test_lifecycle(self):
        self.assertEqual(resolve(self.home, None), self.home)
        for name in ("a", "b"):
            self.command("create", name)
        with self.assertRaises(ValueError):
            self.command("create", "a")
        self.assertEqual(len(self.command("list")["sandboxes"]), 2)
        a = Journal(resolve(self.home, "a"), DEFAULT)
        plan = [dict(id="info", kind="system", args={"op":"info"}, after=[])]
        t = a.create(plan)
        self.assertEqual(self.command("status", "b")["tasks"], {})
        with self.assertRaises(ValueError):
            self.command("archive", "a")
        a.run(t["id"])
        archived = self.command("archive", "a")
        self.assertEqual(archived["tasks"], {"completed":1})
        self.assertEqual(archived, self.command("archive", "a"))
        with self.assertRaises(ValueError):
            resolve(self.home, "a")
        self.assertEqual(resolve(self.home, "a", inspect_only=True), a.db.parent)
        with self.assertRaises(sqlite3.IntegrityError):
            a.create(plan)
        with a.tx() as c:
            self.assertEqual(a.get(c,t["id"])["state"],"completed")

    def test_traversal(self):
        for name in ("../escape", "CON", "a/b", "default", "aux", "foo.", "a"*49):
            with self.assertRaises(ValueError):
                self.command("create", name)
        self.command("create", "real")
        path = self.home / "sandboxes"
        (path / "linked").symlink_to(path / "real", target_is_directory=True)
        with self.assertRaises(ValueError):
            resolve(self.home,"linked")
        (path / "real" / "tasks.lock").symlink_to(self.home / "outside")
        with self.assertRaises(ValueError):
            self.command("archive","real")
