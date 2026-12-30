import threading
import unittest
from unittest.mock import patch

from accessibility import Accessibility


class SemanticPolicy(unittest.TestCase):
    def setUp(self):
        self.target = Accessibility({"disposable_target":True})
        self.target.system = "Darwin"
        self.cancel = threading.Event()
        self.node = dict(title="editor",role="AXTextArea",enabled=True,node_id="focused",
                         actions=["type_text","scroll","key"])
        self.view = dict(ok=True,focus_fingerprint="f",root_generation="g",nodes=[self.node])
        self.snapshot = patch.object(self.target,"snapshot",return_value=self.view).start()
        self.native = patch("accessibility.native",return_value=dict(ok=True)).start()
        self.addCleanup(patch.stopall)

    def action(self,op="type_text",**args):
        data = self.target.call("snapshot",{},self.cancel)
        self.assertTrue(data["ok"],"snapshot precondition")
        return dict(node_id="focused",state_id=data["state_id"],**args)

    def test_revoked_secure_focus_and_generation(self):
        for change in (dict(ok=False,error="inactive_or_locked"),dict(focus_fingerprint="other"),
                       dict(root_generation="other"),dict(ok=False,error="accessibility_required")):
            args = self.action(text="fixture")
            self.snapshot.return_value = self.view|change
            self.assertFalse(self.target.call("type_text",args,self.cancel)["ok"],"stale action")
            self.snapshot.return_value = self.view
        self.node["title"] = "Password"
        self.assertEqual(self.target.call("snapshot",{},self.cancel)["error"],"sensitive_control","credential disclosure")
        self.native.assert_not_called()

    def test_unicode_combo_scroll_single_use(self):
        for op,fields in [("key",dict(code=123,modifiers=["shift"])),("scroll",dict(dy=1)),
                          ("type_text",dict(text="नमस्ते "*9))]:
            args = self.action(**fields)
            self.assertTrue(self.target.call(op,args,self.cancel)["ok"],"safe input refused")
            self.assertFalse(self.target.call(op,args,self.cancel)["ok"],"replay accepted")
        self.assertEqual(self.native.call_count,3,"one effect per nonce")

    def test_invalidated_cancelled_unsupported(self):
        args = self.action(text="test")
        self.target.invalidate()
        self.assertFalse(self.target.call("type_text",args,self.cancel)["ok"],"lost lease")
        self.assertFalse(self.target.call("drag",{},self.cancel)["ok"],"unbound gesture")
        args = self.action(text="test")
        self.cancel.set()
        self.assertFalse(self.target.call("type_text",args,self.cancel)["ok"],"cancelled input")
        self.native.assert_not_called()
