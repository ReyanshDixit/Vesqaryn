import json
import os
import subprocess
import sys
from pathlib import Path


def restricted_decode(raw,cfg,*,native_tools=False,scope=None):
    from planner import validate_model, require
    require(len(raw)<=1048576,"provider response exceeded 1 MiB")
    policy = {k:cfg[k] for k in ("seconds","steps","tokens","deny","tool_profiles","disposable_target") if k in cfg}
    policy["decode_options"] = dict(native_tools=native_tools,scope=scope)
    policy["apps"] = dict.fromkeys(cfg.get("apps",{}))
    policy["skills"] = {k:{"kind":s.get("kind")} for k,s in cfg.get("skills",{}).items()}
    env = {k:os.environ[k] for k in ("SystemRoot","WINDIR") if k in os.environ}
    args = [sys.executable,"-I","-S",str(Path(__file__).resolve())]
    result = subprocess.run(args,input=json.dumps(policy).encode()+b"\n"+raw,env=env,
                            timeout=5,capture_output=True,close_fds=True)
    require(result.returncode==0,"isolated decoder failed")
    data=json.loads(result.stdout)
    require("steps" in data,data.get("error","unexpected agent output"))
    return validate_model(data["steps"],cfg,scope)


if __name__=="__main__":
    if os.name=="posix":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU,(3,3))
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from planner import decode_response
    policy=json.loads(sys.stdin.buffer.readline(1048577))
    try:
        print(json.dumps(dict(steps=decode_response(sys.stdin.buffer.read(1048577),policy,**policy["decode_options"]))))
    except Exception as exc:
        reason=str(exc) if type(exc) is ValueError and len(str(exc))<90 else "agent response invalid"
        print(json.dumps(dict(error=reason)))
