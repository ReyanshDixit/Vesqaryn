"""Local target adapters. No model-selected binaries, environment or shell."""
from contextlib import closing
import json
import os
import platform
import sqlite3
import subprocess
import time
from pathlib import Path

import extensions

ROOT = Path(__file__).resolve().parent


def local(step, cfg, cancel, db):
    kind, args = step["kind"], step["args"]
    if cancel.is_set():
        raise InterruptedError
    if kind=="system":
        return {"ok":True,"system":platform.system(),"machine":platform.machine(),
                "release":platform.release()}
    if kind=="note":
        with closing(sqlite3.connect(db)) as conn, conn:
            if args["op"]=="create":
                conn.execute("INSERT INTO notes VALUES (?,?)",(args["name"],args["text"]))
            row = conn.execute("SELECT body FROM notes WHERE name=?",(args["name"],)).fetchone()
            return {"ok":bool(row and row[0]==args.get("text",row[0])), "body":row and row[0]}
    if kind=="skill" and args.get("op")=="run":
        skill = cfg["skills"][args["name"]]
        if skill["kind"]=="workspace":
            from workspace_io import perform
            return perform(skill["args"],cancel)
    if kind=="launch":
        from platforms import launch
        return launch(args["name"],cfg,cancel)
    if kind=="desktop" and platform.system()!="Darwin":
        from platforms import desktop
        return desktop(args,cfg,cancel)
    if kind in ("desktop","browser"):
        cmd = [str(ROOT/"native/desktop")] if kind=="desktop" else ["node",str(ROOT/"browser.mjs")]
        env = {"PATH":os.environ.get("PATH",os.defpath),"VESQ_CDP":cfg.get("cdp","")}
        if os.name=="nt":
            env["SystemRoot"] = os.environ["SystemRoot"]
        with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,env=env) as proc:
            try:
                data = json.dumps(args).encode()
                end = time.monotonic()+cfg["seconds"]
                while not cancel.is_set() and time.monotonic()<end:
                    try:
                        raw,_ = proc.communicate(data,timeout=.15)
                        result = json.loads(raw)
                        result["ok"] = proc.returncode==0 and "error" not in result and result.get("ok",True)
                        return result
                    except subprocess.TimeoutExpired:
                        data = None
                raise TimeoutError
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
    return extensions.execute(kind,{k:v for k,v in args.items() if k!="op" or kind!="terminal"},cfg,cancel)


def dispatch(step,cfg,cancel,db,operation_id=None):
    if step["kind"] in ("note","system","ask"):
        return local(step,cfg,cancel,db)
    from channel import request
    return request(step,cfg,cancel,operation_id)
