"""Vesqaryn operator."""
import argparse
import profiles
import pilot
import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path

from journal import Journal, batch
from planner import DEFAULT, propose, require
from target import ROOT

HOME = Path(os.getenv("VESQ_HOME",Path.home()/".vesqaryn"))


def settings():
    path = HOME/"config.json"
    cfg = DEFAULT | (json.loads(path.read_text()) if path.exists() else {})
    cfg["cdp"] = os.getenv("VESQ_CDP",cfg.get("cdp",""))
    for k in ("workers","tokens","steps","seconds"):
        require(type(cfg[k]) is int and cfg[k]>0,"invalid budget")
    return cfg


def summary(t,cfg):
    out = {k:t[k] for k in ("id","state","revision","done","active")}
    if t["state"] in ("approval","question"):
        s = batch(t,cfg)[0]
        out["requested"] = s
        if t["state"]=="approval":
            out["challenge"] = t["challenge"]
            out["target"] = {k:cfg.get(k) for k in ("image","mcp","skills","cdp","apps")}
    return out


def listing(j):
    with j.tx() as c:
        return [dict(id=i,state=s,verified=n) for i,s,n in c.execute(
            "SELECT id,json_extract(body,'$.state'),json_array_length(body,'$.done') FROM tasks ORDER BY rowid")]


def cli():
    parser = argparse.ArgumentParser(description="Vesqaryn · local task operator")
    parser.add_argument("--json",action="store_true")
    commands = parser.add_subparsers(dest="cmd",required=True)
    profiles.register(commands)
    pilot.register(commands)
    for cmd in "list tui doctor config".split():
        commands.add_parser(cmd)
    for cmd in "status result events logs pause stop resume run approve respond resolve replan".split():
        sub = commands.add_parser(cmd)
        sub.add_argument("task")
        if cmd in ("approve","respond","resolve","replan"):
            sub.add_argument("value")
    commands.add_parser("start",help="info, @plan.json or a model instruction").add_argument("value")
    commands.add_parser("execute",help="Plan and run until completion or review").add_argument("value")
    lite = commands.add_parser("lite",help="create and run one reviewed step")
    lite.add_argument("kind")
    lite.add_argument("args",type=json.loads)
    a = parser.parse_args()
    cfg = settings()
    j = Journal(HOME,cfg)
    cmd = a.cmd
    if cmd=="provider":
        out = profiles.handle(a,HOME,cfg)
        if not a.json and a.provider_action!="test":
            print(f"Active provider {out['alias']}. No request sent or task started.",file=sys.stderr)
            print("Test inference: python3 v.py provider test (may use provider credits)",file=sys.stderr)
            print("Local system info: python3 v.py execute info",file=sys.stderr)
    elif cmd=="agent":
        out = pilot.run(a,j,cfg)
    elif cmd=="doctor":
        out = dict(platform=platform.platform(),python=platform.python_version(),
                   mac_helper_built=(ROOT/"native/desktop").exists(),cdp_configured=bool(cfg["cdp"]),
                   executables={k:bool(shutil.which(k)) for k in ("node","ollama","docker")})
    elif cmd=="config":
        out = {k:v for k,v in cfg.items() if k!="models"}
        out["models"] = {n:{k:v for k,v in m.items() if k in ("model","vision","key_env","allow_remote","json_mode")} for n,m in cfg["models"].items()}
    elif cmd=="list":
        out = listing(j)
    elif cmd=="tui":
        require(sys.stdout.isatty(),"terminal required")
        while True:
            print("\033[2J\033[HVESQARYN   /   local queue     Ctrl-C to exit\n")
            print("TASK                              STATE           VERIFIED STEPS")
            for r in listing(j):
                print("{id}  {state:16}{verified}".format(**r))
            time.sleep(1)
    elif cmd=="lite":
        t = j.create([dict(id="direct",kind=a.kind,args=a.args,after=[])])
        result = j.run(t["id"])
        out = summary(result,cfg) if result["state"]=="approval" else result
    elif cmd in ("start","replan","execute"):
        if cmd=="replan":
            with j.tx() as c:
                prior = j.get(c,a.task)
            if prior["state"]=="ready":
                prior = j.control(a.task,"pause")
            require(prior["state"] in ("paused","failed","question","approval") and not prior["active"],
                    "resolve or wait for active effect before correction")
        if a.value.strip().lower().rstrip(".") in ("info","report my system information","show system info"):
            plan = [dict(id="host",kind="system",args={"op":"info"},after=[])]
        elif a.value.startswith("@"):
            plan = json.loads(Path(a.value[1:]).read_text())
        else:
            plan = propose(a.value,cfg)
        t = j.create(plan,a.value) if cmd!="replan" else j.control(
            a.task,cmd,(plan,a.value,prior["revision"]))
        if cmd=="execute":
            t = j.run(t["id"])
        out = summary(t,cfg)
        if cmd=="execute":
            out["results"] = {e["step"]:e["result"] for e in t["evidence"].values() if "result" in e}
        if not a.json and t["state"]=="ready":
            print(f"Plan saved. Run with python3 v.py run {t['id']}",file=sys.stderr)
        if not a.json and t["state"]=="approval":
            print("Paused. Review the exact request and target before approving.",file=sys.stderr)
    elif cmd in ("events","logs"):
        with j.tx() as c:
            out = [dict(at=at,event=e,**json.loads(d)) for at,e,d in c.execute(
                "SELECT at,event,detail FROM events WHERE task=? ORDER BY rowid",(a.task,))]
    elif cmd in ("status","result"):
        with j.tx() as c:
            t = j.get(c,a.task)
        out = t if cmd=="result" else summary(t,cfg)
    else:
        t = j.run(a.task) if cmd=="run" else j.control(a.task,cmd,getattr(a,"value",None))
        out = summary(t,cfg)
    print(json.dumps(out,indent=None if a.json else 2,ensure_ascii=True))
    if cmd=="execute" and out["state"] in ("uncertain","failed","stopped"):
        sys.exit(1)


if __name__=="__main__":
    os.umask(0o077)
    try:
        cli()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:
        reason = str(exc) if type(exc) is ValueError and len(str(exc))<90 else type(exc).__name__
        print(json.dumps(dict(error=reason)),file=sys.stderr)
        sys.exit(1)
