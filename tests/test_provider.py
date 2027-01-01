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
        variants = array["items"]["oneOf"]
        system = next(v for v in variants if v["properties"]["kind"]["enum"] == ["system"])
        self.assertEqual(set(system["required"]),set(PLAN[0]))
        self.assertFalse(system["additionalProperties"])
        args = system["properties"]["args"]
        self.assertEqual(args["required"],["op"])
        self.assertEqual(args["properties"],{"op":{"type":"string","enum":["info"]}})
        self.assertFalse(args["additionalProperties"])
        for kind, op, fields in [("browser","click",{"op","tab","observation","selector"}),
                                 ("note","create",{"op","name","text"})]:
            variant = next(v for v in variants if v["properties"]["kind"]["enum"] == [kind]
                           and v["properties"]["args"]["properties"]["op"]["enum"] == [op])
            self.assertEqual(set(variant["properties"]["args"]["required"]),fields)
            self.assertFalse(variant["properties"]["args"]["additionalProperties"])
        with self.assertRaises(ValueError):
            parse(json.dumps({"steps":[dict(PLAN[0], args={"op":"info","extra":"no"})]}))
        p = dict(DEFAULT["models"]["local"],structured=False)
        self.assertEqual(_payload("system",DEFAULT,p,None,None)["response_format"],{"type":"json_object"})

    def test_schema_scope(self):
        p = DEFAULT["models"]["local"]
        payload = _payload("inspect",DEFAULT,p,{"scope":"browser"},None)
        arr = payload["response_format"]["json_schema"]["schema"]["properties"]["steps"]
        self.assertEqual(arr["maxItems"],1)
        self.assertEqual({v["properties"]["kind"]["enum"][0] for v in arr["items"]["oneOf"]},{"browser","ask"})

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

    def test_model_scope_and_manual_contract(self):
        terminal = dict(PLAN[0],kind="terminal",args=dict(op="run",argv=["echo","ok"]))
        self.assertEqual(validate([terminal],DEFAULT),[terminal],"manual terminal contract changed")
        for step in (terminal,dict(PLAN[0],postconditions={"system":"fake"}),
                     dict(PLAN[0],kind="desktop",args=dict(op="observe",capture=True))):
            with self.assertRaises(ValueError,msg="model escaped allowlist"):
                parse(json.dumps({"steps":[step]}))
        payload = _payload("info",DEFAULT,DEFAULT["models"]["local"],None,None)
        self.assertNotIn('"terminal"',json.dumps(payload),"manual operation advertised to model")

    def test_native_plan(self):
        from agent_decode import restricted_decode
        profile = dict(DEFAULT["models"]["local"],native_tools=True)
        payload = _payload("info",DEFAULT,profile,None,None)
        self.assertNotIn("response_format",payload,"conflicting decoding modes")
        self.assertFalse(payload["parallel_tool_calls"],"parallel proposals enabled")
        name = payload["tool_choice"]["function"]["name"]
        self.assertEqual(name,"vesqaryn_plan","tool not pinned")
        fn = dict(name=name,arguments=BODY)
        call = dict(id="call_A",type="function",function=fn)
        msg = dict(role="assistant",content=None,tool_calls=[call])

        def raw(message):
            return json.dumps(dict(choices=[dict(message=message,finish_reason="tool_calls")])).encode()

        self.assertEqual(restricted_decode(raw(msg),DEFAULT,native_tools=True),PLAN,
                         "isolated native plan decode failed")
        with self.assertRaisesRegex(ValueError,"outside model scope"):
            restricted_decode(raw(msg),DEFAULT,native_tools=True,scope="browser")
        with self.assertRaises(ValueError,msg="unexpected tool mode switch"):
            restricted_decode(raw(msg),DEFAULT)
        for bad in (dict(call,extra=True),dict(call,function=dict(fn,extra=True)),
                    dict(call,function=dict(fn,name="shell")),
                    dict(call,function=dict(fn,arguments='{"steps":[],"steps":[]}')),
                    dict(call,function=dict(fn,arguments="x"*1048576))):
            with self.assertRaises(ValueError,msg="invalid native tool accepted"):
                restricted_decode(raw(dict(msg,tool_calls=[bad])),DEFAULT,native_tools=True)
        for bad in (dict(msg,content=BODY),dict(msg,tool_calls=[call,call]),dict(msg,refusal="no")):
            with self.assertRaises(ValueError,msg="ambiguous native tool accepted"):
                restricted_decode(raw(bad),DEFAULT,native_tools=True)
