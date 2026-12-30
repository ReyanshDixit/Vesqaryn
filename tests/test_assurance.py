import tempfile
import unittest
from pathlib import Path
from copy import deepcopy

from assessment import check_completion
from journal import Journal
from planner import DEFAULT, validate


class Assurance(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.j = Journal(Path(d.name)/"db",dict(DEFAULT,tool_profiles={"notes":["note.create"]}))
        self.step = dict(id="memo",kind="note",tool_profile="notes",after=[],
                         args=dict(op="create",name="memo",text="one"))

    def test_binding(self):
        key = self.j.create([self.step])["id"]
        pending = self.j.run(key)
        challenge = pending["challenge"]
        self.assertEqual(pending["state"],"approval","write requires approval")
        for field,value in [("revision","changed"),("nonce","new"),("sources",{"memo":"other"})]:
            self.assertNotEqual(self.j.binding(pending|{field:value},self.step),challenge,
                                "approval must bind "+field)
        with self.assertRaisesRegex(ValueError,"stale approval"):
            self.j.control(key,"approve","invalid")
        self.j.config_path.write_text("{}")
        with self.assertRaisesRegex(ValueError,"config changed"):
            self.j.control(key,"approve",challenge)
        with self.j.tx() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM notes").fetchone()[0],0,
                             "stale approval cannot dispatch")

    def test_abandon_interrupted_revision(self):
        key = self.j.create([self.step])["id"]
        self.j.control(key,"approve",self.j.run(key)["challenge"])
        with self.j.tx() as db:
            t = self.j.get(db,key)
            t["active"]={"memo":"orphan"}
            self.j.save(db,t,"dispatched")
        self.assertEqual(self.j.run(key)["state"],"uncertain","lost owner requires reconciliation")
        self.j.control(key,"resolve","abandon")
        with self.assertRaisesRegex(ValueError,"already executed"):
            self.j.control(key,"replan",([self.step],"duplicate",t["revision"]))
        replacement = dict(id="read",kind="system",args={"op":"info"},after=[])
        self.j.control(key,"replan",([replacement],"inspect",t["revision"]))
        self.assertEqual(self.j.run(key)["done"],["read"],"fresh revision may inspect only")

    def test_assessment_citations(self):
        key = self.j.create([dict(self.step,postconditions={"body":"one"})])["id"]
        self.j.control(key,"approve",self.j.run(key)["challenge"])
        t = self.j.run(key)
        self.assertEqual(t["state"],"completed","matching readback required")
        for field,value in [("revision","old"),("result",{"ok":True,"done":True}),
                            ("result",{"ok":True,"body":"other"}),("operation","other")]:
            altered = deepcopy(t)
            altered["evidence"][t["citations"]["memo"]][field]=value
            with self.assertRaisesRegex(ValueError,"missing evidence"):
                check_completion(altered)
        self.assertEqual(self.j.run(key),t,"completion must not redispatch")

    def test_profile_and_postcondition(self):
        for change in [dict(tool_profile="other"),dict(postconditions={"done":True}),dict(after=["a","a"])]:
            with self.assertRaises(ValueError,msg="unsupported proof/profile/duplicate edge"):
                validate([self.step|change],self.j.cfg)
        key = self.j.create([dict(self.step,postconditions={"body":"different"})])["id"]
        self.j.control(key,"approve",self.j.run(key)["challenge"])
        self.assertEqual(self.j.run(key)["state"],"uncertain","mismatch after write is not success")
