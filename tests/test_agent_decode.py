from agent_decode import restricted_decode
from planner import DEFAULT
import json
import unittest


class Isolated(unittest.TestCase):
    def test_policy(self):
        step=dict(id="host",kind="system",args={"op":"info"},after=[])
        response=json.dumps({"choices":[{"message":{"content":json.dumps({"steps":[step]})}}]}).encode()
        self.assertEqual(restricted_decode(response,DEFAULT),[step],"valid host plan must survive isolation")
        with self.assertRaises(ValueError,msg="denied tool cannot leave the decoder"):
            restricted_decode(response,dict(DEFAULT,deny=["system"]))
        with self.assertRaises(ValueError,msg="unsupported completion must never be evidence"):
            restricted_decode(b'{"done":true}',DEFAULT)
