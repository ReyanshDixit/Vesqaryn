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

    def test_tree_and_capture_binding(self):
        self.node.update(frame=[30,40,300,200],actions=["click","drag","move","scroll"])
        self.view.update(tree_hash="first")
        state = self.action()
        result = self.target.call("click",dict(state,x=60,y=80),self.cancel)
        self.assertEqual(result["error"],"retained_capture_required","AX alone must not authorize a click")
        self.native.return_value = dict(self.view,screenshot_hash="a"*64,ocr="password: SAMPLE")
        snap = self.target.call("snapshot",{"capture":True},self.cancel)
        self.assertEqual(snap["ocr"],"[redacted]","sensitive OCR must be filtered")
        args = dict(state_id=snap["state_id"],node_id="focused",x=60,y=80)
        self.view["tree_hash"]="changed"
        self.assertEqual(self.target.call("click",args,self.cancel)["error"],"focus_changed",
                         "tree change must invalidate the captured target")
        self.assertEqual(self.native.call_count,1,"only capture can reach native helper")

    def test_pointer_endpoints(self):
        self.node.update(frame=[30,40,300,200],actions=["click","drag","move","scroll"])
        self.view.update(tree_hash="first")
        def observe():
            self.native.return_value = dict(self.view,screenshot_hash="a"*64,ocr="Hello World")
            snap = self.target.call("snapshot",{"capture":True},self.cancel)
            self.assertTrue(snap["ok"],"capture precondition")
            return dict(state_id=snap["state_id"],node_id="focused",x=60,y=80)
        bad = self.target.call("drag",dict(observe(),toX=900,toY=120),self.cancel)
        self.assertEqual(bad["error"],"outside_control","drag cannot leave retained frame")
        for op,fields in [("drag",dict(toX=90,toY=110)),("click",{}),("move",{}),("scroll",dict(dy=1))]:
            args = observe() | fields
            self.native.return_value = {"ok":True}
            self.assertTrue(self.target.call(op,args,self.cancel)["ok"],"approved in-bounds target")
            self.assertFalse(self.target.call(op,args,self.cancel)["ok"],"pointer grant must be consumed")
