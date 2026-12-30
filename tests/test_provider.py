import json
import unittest
from planner import DEFAULT, decode_response, nvidia, validate, _payload

PLAN = [{"id":"a","kind":"system","args":{"op":"info"},"after":[]}]
BODY = json.dumps({"steps":PLAN})


def parse(text, finish="stop"):
    return decode_response(json.dumps({"choices":[{"message":{"content":text},
                                                   "finish_reason":finish}]}).encode(),DEFAULT)


class ProviderTests(unittest.TestCase):
    def test_qwen(self):
        for text in (BODY, "<think>hidden</think>\n```json\n"+BODY+"\n```"):
            self.assertEqual(parse(text),PLAN)
        payload = _payload("system",DEFAULT,DEFAULT["models"]["local"],None,None)
        self.assertEqual(payload["response_format"]["type"],"json_schema")
        self.assertEqual(payload["temperature"],0)
        array = payload["response_format"]["json_schema"]["schema"]["properties"]["steps"]
        self.assertEqual(set(array["items"]["required"]),set(PLAN[0]))
        self.assertFalse(array["items"]["additionalProperties"])
        self.assertEqual(array["items"]["properties"]["args"]["required"],["op"])
        p = dict(DEFAULT["models"]["local"],structured=False)
        self.assertEqual(_payload("system",DEFAULT,p,None,None)["response_format"],{"type":"json_object"})

    def test_schema_scope(self):
        p = DEFAULT["models"]["local"]
        payload = _payload("inspect",DEFAULT,p,{"scope":"browser"},None)
        arr = payload["response_format"]["json_schema"]["schema"]["properties"]["steps"]
        self.assertEqual(arr["maxItems"],1)
        self.assertEqual(set(arr["items"]["properties"]["kind"]["enum"]),{"browser","ask"})

    def test_reject_ambiguous(self):
        for text in (BODY+BODY, "prefix"+BODY, "", None, "<think>"+BODY,
                     '{"steps":[],"steps":'+json.dumps(PLAN)+'}', '{"done":true}'):
            with self.assertRaises(ValueError):
                parse(text)
        with self.assertRaisesRegex(ValueError,"truncated"):
            parse(BODY,"length")
        with self.assertRaisesRegex(ValueError,"provider returned"):
            decode_response(b"not json",DEFAULT)

    def test_launch(self):
        step = [dict(PLAN[0],kind="launch",args={"op":"open","name":"editor"})]
        cfg = dict(DEFAULT,apps={"editor":"approved"})
        for profile in (cfg,dict(DEFAULT,disposable_target=True)):
            with self.assertRaises(ValueError):
                validate(step,profile)
        self.assertEqual(validate(step,dict(cfg,disposable_target=True)),step)
        observe = [dict(PLAN[0],kind="desktop",args={"op":"observe","capture":True})]
        self.assertEqual(validate(observe,DEFAULT),observe)

    def test_nvidia(self):
        p = nvidia("org/model")
        self.assertEqual(p["key_env"],"NVIDIA_API_KEY")
        self.assertEqual(p["base"],"https://integrate.api.nvidia.com/v1")
        with self.assertRaisesRegex(ValueError,"vision disabled"):
            _payload("inspect",DEFAULT,p,{},"data")
        payload = _payload("inspect",DEFAULT,p,{"label":"untrusted"},None)
        self.assertNotIn("NVIDIA_API_KEY",json.dumps(payload))
        self.assertNotIn("response_format",payload)
