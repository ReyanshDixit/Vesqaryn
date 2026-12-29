import json
import os
import secrets
import threading
import unittest

from channel import pipe_request, request, REQUEST_LIMIT, LIMIT
from planner import DEFAULT


class TransportTests(unittest.TestCase):
    def test_stdio(self):
        step = dict(kind="skill",id="a",args={"op":"list"},after=[])
        token = secrets.token_hex(32)
        data = json.dumps(dict(version=1,ticket=token,step=step,cfg=DEFAULT)).encode()
        env = {k:os.environ[k] for k in ("SystemRoot","TEMP","PATH","HOME") if k in os.environ}
        self.assertEqual(pipe_request(data,token,env,threading.Event(),10),
                         {"ok":True,"skills":[]})
        self.assertEqual(pipe_request(data,"0"*64,env,threading.Event(),10),
                         {"ok":False,"error":"unauthorized"})

    def test_sizes(self):
        self.assertEqual(LIMIT,16*1024*1024)
        self.assertEqual(REQUEST_LIMIT,4*1024*1024)
        with self.assertRaisesRegex(ValueError,"request refused"):
            request(dict(kind="desktop",args=dict(op="text",text="a"*REQUEST_LIMIT)),
                    DEFAULT,threading.Event())
