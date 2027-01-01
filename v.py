"""Vesqaryn operator."""
import argparse
import profiles
import pilot
import json
import os
import platform
import shutil
import sys
import console_ui
import sandboxes
from assessment import inspect_task
from model_router import routing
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
    require(cfg['workers'] <= 32,'worker cap exceeded')
    return cfg


def summary(t,cfg):
    out = {k:t[k] for k in ("id","state","revision","done","active")}
    if t["state"] in ("approval","question"):
        s = batch(t,cfg)[0]
        out["requested"] = s
        if t["state"]=="approval":
            out["challenge"] = t["challenge"]
            kind,args = s["kind"],s["args"]
            target = {}
            if kind=="skill":
                skill = cfg["skills"][args["name"]]
                kind,args = skill["kind"],skill["args"]
                from mcp_transport import public_data
                public_data(skill)
                target["resolved"] = skill
            if kind=="mcp":
                server = cfg["mcp"][args["server"]]
                from mcp_transport import preview
                target["mcp"] = preview(server)
                target["credential"] = bool(server.get("token_env"))
            if kind in ("terminal","launch","browser","desktop"):
                target.update({k:cfg.get(k) for k in ("image","cdp","apps")})
            out["target"] = target
    return out


def listing(j):
    with j.tx() as c:
        return [dict(id=i,state=s,verified=n) for i,s,n in c.execute(
            "SELECT id,json_extract(body,'$.state'),json_array_length(body,'$.done') FROM tasks ORDER BY rowid")]


def cli():
    parser = argparse.ArgumentParser(description="Vesqaryn · local task operator")
    parser.add_argument("--json",action="store_true")
    parser.add_argument("--sandbox",help="named private task store")
    commands = parser.add_subparsers(dest="cmd",required=True)
    import repo_review
    repo_review.register(commands)
    commands.add_parser("workspace-id",help="identify a private POSIX workspace without granting access").add_argument("directory")
    sandboxes.register(commands)
    commands.add_parser("recover",help="quarantine orphan operations without replay")
    commands.add_parser("routes",help="show effective model routing without sending requests")
    commands.add_parser("inspect",help="redacted step, operation and evidence map").add_argument("task")
    commands.add_parser("tui",help="live task controls").add_argument("--once",action="store_true")
    profiles.register(commands)
    pilot.register(commands)
    for cmd in "list doctor config".split():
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
    cmd = a.cmd
    require(not a.sandbox or cmd not in ("sandbox","provider","config","routes"),
            "sandbox management and provider configuration are global")
    read_only = cmd in ("status","result","inspect","list","logs","events")
    store = sandboxes.resolve(HOME,a.sandbox,inspect_only=read_only)
    j = Journal(store,cfg,lock_root=HOME)
    if cmd=="repo":
        out = repo_review.handle(a,cfg)
    elif cmd=="workspace-id":
        from workspace_io import identity
        out = identity(a.directory)
    elif cmd=="sandbox":
        out = sandboxes.handle(a,HOME,cfg)
    elif cmd=="recover":
        from orchestrator import recover
        out = recover(j)
    elif cmd=="routes":
        out = routing(cfg)
    elif cmd=="inspect":
        with j.tx() as c:
            out = inspect_task(j.get(c,a.task))
    elif cmd=="provider":
        out = profiles.handle(a,HOME,cfg)
        if a.provider_action=="test" and isinstance(cfg.get("routes"),dict):
            out["role"]="probe"
        if not a.json and a.provider_action!="test":
            if cfg.get("routes"):
                print("Explicit routes override the default. Check python3 v.py routes.",file=sys.stderr)
            print(f"Default provider {out['alias']}. No request sent or task started.",file=sys.stderr)
            print("Test inference: python3 v.py provider test (may use provider credits)",file=sys.stderr)
            print("Local system info: python3 v.py execute info",file=sys.stderr)
    elif cmd=="agent":
        out = pilot.run(a,j,cfg)
    elif cmd=="doctor":
        out = dict(platform=platform.platform(),python=platform.python_version(),
                   mac_helper_built=(ROOT/"native/desktop").exists(),cdp_configured=bool(cfg["cdp"]),
                   executables={k:bool(shutil.which(k)) for k in ("node","ollama","docker")})
    elif cmd=="config":
        out = {k:v for k,v in cfg.items() if k in ("alias","routes","steps","seconds","workers","tokens","deny","disposable_target")}
        out["models"] = {n:{k:v for k,v in m.items() if k in ("model","vision","key_env","allow_remote","json_mode")} for n,m in cfg["models"].items()}
    elif cmd=="list":
        out = listing(j)
    elif cmd=="tui":
        require(not a.json,"use --json list or --json inspect")
        return console_ui.watch(j,a.sandbox or "default",a.once)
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
            from model_router import resolve, _endpoint
            from live import clean
            require(clean(a.value)==a.value,"remove sensitive content from goal")
            _, profile = resolve(cfg,"planner")
            if "key_env" in profile:
                require(os.environ.get(profile["key_env"],"").strip(),"provider key missing or invalid")
            if _endpoint(profile["base"]).hostname not in ("127.0.0.1","localhost","::1") or profile.get("microusd_per_token"):
                aliases = [] if "launch" in cfg.get("deny",[]) else sorted(cfg.get("apps",{}))
                require(sys.stdin.isatty() and pilot.consent(
                    f"Send goal and launch aliases {json.dumps(aliases)} to {profile['base']} ({profile['model']})? Credits may apply.","send"),"remote inference not authorized")
            plan = propose(a.value,cfg)
            proposal = json.dumps(plan,ensure_ascii=False)
            require(clean(proposal)==proposal,"sensitive proposal")
        t = j.create(plan,a.value) if cmd!="replan" else j.control(
            a.task,cmd,(plan,a.value,prior["revision"]))
        if cmd=="execute":
            t = j.run(t["id"])
        out = summary(t,cfg)
        if cmd=="execute":
            out["results"] = {e["step"]:e["result"] for e in t["evidence"].values() if "result" in e}
        if not a.json and t["state"]=="ready":
            prefix = f"--sandbox {a.sandbox} " if a.sandbox else ""
            print(f"Plan saved. Run with python3 v.py {prefix}run {t['id']}",file=sys.stderr)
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
