import json
import os
import tempfile
import unittest
from unittest.mock import patch

from model_router import resolve
from planner import DEFAULT, _payload, validate
from runtime_limits import active, bounded, gate, Budget


class Limits(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(DEFAULT, max_attempts=1, requests_per_minute=2)
        self.payload = dict(max_tokens=10,messages=[])

    def test_exhaustion_and_reset(self):
        @bounded
        def run(self):
            budget = active.get()
            budget.reserve({},self.payload)
            with self.assertRaisesRegex(ValueError,"attempts"):
                budget.reserve({},self.payload)
            self.assertEqual(budget.calls,1,"failed reservations cannot authorize a request")
        run(self)
        self.assertIsNone(active.get(),"budget leaked across sessions")

    def test_limits_before_dispatch(self):
        for options,profile,error in [
            (dict(max_cost_microusd=0),dict(microusd_per_token=1),"cost budget"),
            (dict(max_cost_microusd=10),{},"microusd_per_token"),
            (dict(max_total_tokens=10),{},"tokens"),
            ({},dict(context_window=10),"context window")]:
            budget = Budget(self.cfg | options)
            with self.assertRaisesRegex(ValueError,error):
                budget.reserve(profile,self.payload)
            self.assertEqual(budget.calls,0,"invalid request reserved a call")
        budget.end = 0
        with self.assertRaisesRegex(ValueError,"deadline"):
            budget.reserve({},self.payload)

    def test_exclusive_and_rolling_quota(self):
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,VESQ_HOME=root):
            def enter():
                return gate(self.cfg,{},self.payload)
            with enter():
                with self.assertRaisesRegex(ValueError,"busy"):
                    with enter():
                        self.fail("concurrent inference acquired a second lease")
            with enter():
                pass
            with self.assertRaisesRegex(ValueError,"rate exhausted"):
                with enter():
                    self.fail("quota failed across sessions")

    def test_graph_depth_and_authority(self):
        step = dict(id="a",args=dict(op="info"),kind="system",after=[])
        cfg = dict(self.cfg,max_depth=1,allowed_endpoints=[],apps={"hidden_editor":"/private"})
        self.assertEqual(validate([step],cfg),[step],"single root must remain valid")
        with self.assertRaisesRegex(ValueError,"depth"):
            validate([step,dict(step,id="b",after=["a"])],cfg)
        with self.assertRaisesRegex(ValueError,"allowlisted"):
            resolve(cfg,"planner")
        body = _payload("read",cfg,cfg["models"]["local"],{"scope":"browser"},None)
        self.assertNotIn("hidden_editor",json.dumps(body),"browser plan leaked app aliases")
