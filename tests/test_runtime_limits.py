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
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ,VESQ_HOME=os.path.join(root,"private")):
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

    def test_checkpoint_binds_task_and_attempt(self):
        from journal import Journal
        from pilot import start_session, append
        from pathlib import Path

        @bounded
        def plan(self):
            key = start_session(journal,"test")
            budget = active.get()
            self.assertEqual(budget.id,key,"inference must correlate to task")
            budget.reserve({},self.payload)
            append(journal,key,dict(kind="system",args=dict(op="info")),{"text":"untrusted"})
            with journal.tx() as db:
                row = journal.get(db,key)
            self.assertEqual(row["budget"]["attempts_left"],0,"checkpoint lost reservation")
            self.assertNotIn("untrusted",json.dumps(row),"raw observation retained")
        with tempfile.TemporaryDirectory() as root:
            journal = Journal(Path(root)/"store",self.cfg)
            plan(self)

    def test_retry_is_observation_only(self):
        from live import Turn
        from contextlib import nullcontext
        from types import SimpleNamespace
        journal = SimpleNamespace(cfg=self.cfg,exclusive=nullcontext)
        turn = Turn(journal,lambda *args:None,delay=0)
        with patch("live.dispatch",side_effect=TimeoutError) as dispatch, patch.object(turn,"guard") as guard:
            with self.assertRaises(TimeoutError):
                turn.observe("browser","tab")
            self.assertEqual(dispatch.call_count,3,"observation retry count exceeded")
            self.assertTrue(all(c.args[0]["args"]["op"]=="observe" for c in dispatch.call_args_list),
                            "retry reached a mutation")
            self.assertIn(unittest.mock.call(.4),guard.call_args_list,"second backoff missing")
            dispatch.reset_mock()
            with self.assertRaises(TimeoutError):
                turn.observe("browser","tab",False)
            self.assertEqual(dispatch.call_count,1,"post-action uncertainty must not trigger retry")

    def test_custom_credential_never_sent_as_content(self):
        from model_router import request_key
        from planner import propose
        marker = 'fixture"with\\escape'
        token = request_key.set(marker)
        try:
            with patch("planner._completion") as transport:
                with self.assertRaisesRegex(ValueError,"credential in prompt"):
                    propose("read " + marker,self.cfg)
                transport.assert_not_called()
                action = dict(id="q",kind="ask",args=dict(op="question",text=marker),after=[])
                content = json.dumps(dict(steps=[action]))
                transport.return_value = json.dumps(dict(choices=[dict(message=dict(content=content))])).encode()
                with self.assertRaisesRegex(ValueError,"credential in proposal"):
                    propose("read",self.cfg)
                transport.assert_called_once()
        finally:
            request_key.reset(token)
