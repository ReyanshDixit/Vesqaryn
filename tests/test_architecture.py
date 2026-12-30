"""End-to-end offline checks for the public CLI, dispatch lock and audit boundary."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

from journal import Journal
from planner import DEFAULT


class Architecture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)/"operator"
        self.env = dict(os.environ, VESQ_HOME=str(self.home), VESQ_CDP="")
        self.named = ("--sandbox","lab")

    def cli(self,*args,expected=0,plain=False):
        command = [sys.executable,"v.py"]
        if not plain:
            command.append("--json")
        p = subprocess.run(command+list(args),cwd=Path(__file__).resolve().parents[1],
                           stdin=subprocess.DEVNULL,env=self.env,timeout=45,
                           capture_output=True,text=True)
        self.assertEqual(p.returncode,expected,p.stderr)
        if plain:
            return p.stdout
        return json.loads(p.stderr if expected else p.stdout)

    def test_routes_audit_and_archive(self):
        routes = self.cli("routes")
        self.assertEqual(routes["planner"]["alias"],"local")
        self.assertEqual(routes["planner"]["host"],"127.0.0.1")
        store = self.cli("sandbox","create","lab")
        self.assertEqual(store["isolation"],"journal-only")
        task = self.cli(*self.named,"execute","info")
        self.assertEqual(task["state"],"completed")
        self.assertEqual(task["results"]["host"]["system"],platform.system())
        report = self.cli(*self.named,"inspect",task["id"])
        row, = report["steps"]
        self.assertEqual(row["state"],"verified")
        self.assertNotIn("result",row)
        self.assertNotIn("args",row)
        events = self.cli(*self.named,"events",task["id"])
        observed, = [e for e in events if e["event"]=="observed"]
        for field in ("operation","observation"):
            self.assertRegex(row[field],r"^[a-f0-9]{32}$")
            self.assertEqual(row[field],observed[field])
        view = self.cli(*self.named,"tui","--once",plain=True)
        for value in ("lab",task["id"],"system.info","verified"):
            self.assertIn(value,view)
        self.assertEqual(self.cli("list"),[])
        archive = self.cli("sandbox","archive","lab")
        self.assertEqual(archive["state"],"archived")
        self.assertEqual(self.cli(*self.named,"list")[0]["id"],task["id"])
        self.assertEqual(self.cli(*self.named,"inspect",task["id"]),report)
        self.assertIn("archived",self.cli(*self.named,"execute","info",expected=1)["error"])

    def test_shared_target_lock(self):
        self.cli("sandbox","create","lab")
        default = Journal(self.home,DEFAULT,lock_root=self.home)
        key = self.cli(*self.named,"start","info")["id"]
        with default.exclusive():
            self.cli(*self.named,"run",key,expected=1)
        self.assertEqual(self.cli(*self.named,"status",key)["state"],"ready")
        self.assertEqual(self.cli(*self.named,"run",key)["state"],"completed")

    def test_no_success_without_evidence(self):
        j = Journal(self.home,DEFAULT)
        task = j.create([dict(id="a",kind="system",args={"op":"info"},after=[])])
        with j.tx() as db:
            task["done"] = ["a"]
            j.save(db,task,"invalid_test_state")
        with self.assertRaisesRegex(ValueError,"missing evidence"):
            j.run(task["id"])
