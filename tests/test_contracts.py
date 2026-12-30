import json
import threading
import unittest

from channel import answer, request
from contracts import unpack
from planner import DEFAULT


class Contracts(unittest.TestCase):
    def test_identity(self):
        msg = dict(version=1,ticket="test",operation_id="a"*32,
                   cfg={"steps":1,"seconds":5},
                   step=dict(kind="skill",id="read",args={"op":"list"},after=[]))
        raw = json.loads(answer(json.dumps(msg),"test"))
        self.assertEqual(unpack(raw,"a"*32),dict(ok=True,skills=[]))
        for changed in (dict(operation_id="b"*32),dict(version=True),
                        dict(result={"ok":1}),dict(code="timeout")):
            with self.assertRaises(ValueError):
                unpack(raw | changed,"a"*32)
        msg["cfg"]["models"] = {}
        rejected = json.loads(answer(json.dumps(msg),"test"))
        self.assertEqual(unpack(rejected,"a"*32)["code"],"invalid_request")

    def test_reserved(self):
        step = dict(id="x",kind="mcp",args=dict(op="list",server="s"),after=[])
        cfg = dict(DEFAULT,mcp={"s":{"token_env":"NVIDIA_API_KEY"}})
        with self.assertRaisesRegex(ValueError,"reserved credential"):
            request(step,cfg,threading.Event())
