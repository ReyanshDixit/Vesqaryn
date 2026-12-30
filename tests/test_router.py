import json
import unittest

from model_router import check_status, NVIDIA, nvidia, resolve, routing
from planner import DEFAULT, propose, probe


class RouterTests(unittest.TestCase):
    def setUp(self):
        model = dict(DEFAULT["models"]["local"], vision=True, model="eyes")
        self.cfg = dict(DEFAULT, models={"local": DEFAULT["models"]["local"], "eyes": model},
                        routes={"vision": "eyes"})

    def test_retired_endpoint(self):
        with self.assertRaisesRegex(ValueError, "410.*python3 v.py provider nvidia") as error:
            check_status(410, NVIDIA)
        self.assertLess(len(str(error.exception)), 90)
        with self.assertRaisesRegex(ValueError, "410.*base URL"):
            check_status(410, "https://example.org/v1")
        with self.assertRaisesRegex(ValueError, "401.*API key"):
            check_status(401, NVIDIA)
        check_status(200, NVIDIA)

    def test_role_selection(self):
        self.assertEqual(resolve(self.cfg, "planner")[0], "local")
        self.assertEqual(resolve(self.cfg, "vision")[1]["model"], "eyes")
        self.assertEqual(routing(self.cfg)["probe"]["host"], "127.0.0.1")
        self.cfg["routes"]["vision"] = "local"
        with self.assertRaisesRegex(ValueError, "vision disabled"):
            propose("inspect", self.cfg, image="invalid")

    def test_no_fallback(self):
        self.cfg["routes"]["probe"] = "missing"
        with self.assertRaisesRegex(ValueError, "unknown model alias"):
            probe(self.cfg)
        self.cfg["routes"]["planer"] = "eyes"
        with self.assertRaisesRegex(ValueError, "routing role"):
            propose("info",self.cfg)

    def test_credential_binding(self):
        profile = nvidia("text")
        cfg = dict(DEFAULT, models={"local":profile})
        resolve(cfg,"planner")
        for base in ["https://other.example/v1", "https://integrate.api.nvidia.com:444/v1",
                     "https://integrate.api.nvidia.com/v1/redirect",
                     "https://user@integrate.api.nvidia.com/v1", "https://example.org?x",
                     "http://127.0.0.1:8000"]:
            profile["base"] = base
            with self.assertRaises(ValueError):
                resolve(cfg,"planner")

    def test_custom_endpoint_and_redaction(self):
        env = "VESQ_UNIT_ROUTER_PRIVATE"
        base = "https://example.invalid/private-path"
        p = dict(nvidia("text"), key_env=env, base=base)
        cfg = dict(DEFAULT, models={"local":p})
        with self.assertRaisesRegex(ValueError, "credential endpoint"):
            resolve(cfg,"planner")
        cfg["credential_endpoints"] = {env:base}
        result = routing(cfg)
        self.assertEqual(result["planner"]["host"], "example.invalid")
        self.assertNotIn(env, json.dumps(result))
        self.assertNotIn("private-path", json.dumps(result))
