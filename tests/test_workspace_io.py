import hashlib
import json
import os
from pathlib import Path
import random
import tempfile
import threading
import unittest

from channel import request
from journal import Journal
from planner import DEFAULT
from v import summary
from workspace_io import identity, perform


class CredentialIsolation(unittest.TestCase):
    def test_connector_credentials_never_resolve_as_models(self):
        from model_router import resolve
        endpoint = "https://example.invalid/v1"
        for key in ("MCP_TEST","VESQ_MCP_TOKEN","VESQ_GITHUB_READ_TOKEN"):
            cfg = dict(DEFAULT, alias="custom",
                       models={"custom":{"base":endpoint,"model":"fixture","allow_remote":True,
                                         "key_env":key}},
                       credential_endpoints={key:endpoint}, allowed_endpoints=[endpoint])
            with self.assertRaisesRegex(ValueError,"reserved connector credential"):
                resolve(cfg,"planner")

    def test_destination_and_unique_scope(self):
        step = dict(kind="mcp",id="one",after=[],args=dict(op="list",server="selected"))
        server = dict(url="https://example.invalid/mcp",allow_remote=True,token_env="MCP_TEST",tools=[])
        for entries in [dict(selected=server),dict(selected=server,second=server),
                        dict(selected=dict(server,token_env="OTHER"))]:
            with self.assertRaisesRegex(ValueError,"credential"):
                request(step,dict(DEFAULT,mcp=entries),threading.Event())
        t = dict(id="one",state="approval",revision="two",done=[],active={},plan=[step],challenge="x")
        cfg = dict(DEFAULT,mcp=dict(selected=server,other=dict(url="hidden")))
        preview = json.dumps(summary(t,cfg))
        self.assertIn(server["url"],preview,"selected destination omitted")
        self.assertNotIn("hidden",preview,"unrelated endpoint disclosed")


@unittest.skipUnless(os.name=="posix","workspace requires POSIX")
class Workspace(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base/"workspace"
        self.root.mkdir(mode=0o700)
        self.file = self.root/"result.txt"
        self.grant = dict(identity(self.root),op="create",file=self.file.name,text="safe fixture")
        self.cfg = dict(DEFAULT,skills={"save":dict(kind="workspace",args=self.grant)})
        self.j = Journal(self.base/"store",self.cfg)
        self.cancel = threading.Event()

    def test_review_and_readback(self):
        step = dict(id="write",kind="skill",args=dict(op="run",name="save"),after=[])
        key = self.j.create([step])["id"]
        pending = self.j.run(key)
        self.assertEqual(pending["state"],"approval","missing exact-action approval")
        self.assertFalse(self.file.exists(),"write occurred before approval")
        self.j.control(key,"approve",pending["challenge"])
        result = self.j.run(key)
        self.assertEqual(result["state"],"review","unreviewed effect completed")
        expected = hashlib.sha256(self.grant["text"].encode()).hexdigest()
        self.assertEqual(next(iter(result["evidence"].values()))["result"]["sha256"],expected,"wrong receipt")
        self.j.control(key,"resolve","confirmed")
        self.assertEqual(self.j.run(key)["state"],"completed","review not recorded")
        with self.assertRaises(FileExistsError):
            perform(self.grant,self.cancel)
        read = dict(identity(self.root),op="read",file=self.file.name,sha256=expected)
        self.assertEqual(perform(read,self.cancel)["body"],self.grant["text"],"readback mismatch")
        self.file.write_text("different")
        with self.assertRaisesRegex(ValueError,"digest"):
            perform(read,self.cancel)

    def test_cancel_stale_and_links(self):
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            perform(self.grant,self.cancel)
        self.assertFalse(self.file.exists(),"cancelled operation wrote data")
        self.cancel.clear()
        outside = self.base/"other.txt"
        outside.write_text("external")
        self.file.symlink_to(outside)
        with self.assertRaises(OSError):
            perform(self.grant,self.cancel)
        self.file.unlink()
        os.link(outside,self.file)
        with self.assertRaisesRegex(ValueError,"unsafe"):
            perform(dict(identity(self.root),op="read",file=self.file.name,sha256=""),self.cancel)
        self.root.rename(self.base/"old")
        self.root.mkdir(mode=0o700)
        with self.assertRaisesRegex(ValueError,"changed"):
            perform(self.grant,self.cancel)
        self.assertEqual(outside.read_text(),"external","outside write detected")

    def test_path_property(self):
        rng = random.Random(123)
        for _ in range(150):
            path = rng.choice(["../","/","x/","~","\\",".git/"]) + str(rng.randrange(10000))+".md"
            with self.assertRaisesRegex(ValueError,"filename"):
                perform(dict(self.grant,file=path),self.cancel)
        self.assertEqual(list(self.root.iterdir()),[],"invalid grants created a file")
