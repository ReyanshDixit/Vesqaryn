"""Step scheduling, durable intent and completion assessment."""
import time

from assessment import check_completion, satisfies
from executor import execute_batch
from journal import batch, safe, uid, digest
from planner import validate


def run(store,key):
    with store.exclusive():
        deadline = time.monotonic()+store.cfg["seconds"]
        while True:
            with store.tx() as c:
                t = store.get(c,key)
                if t.get("live") and not getattr(store, "live_owner", False):
                    raise ValueError("Live tasks require their original app session")
                if t["active"]:
                    t.update(state="uncertain",approval=None,lost=t["active"],active={})
                    store.save(c,t,"uncertain")
                    return t
                if t["state"]!="ready":
                    return t
                validate(t["plan"],store.cfg)
                todo = batch(t,store.cfg)
                if not todo:
                    check_completion(t)
                    t["state"]="completed"
                elif time.monotonic()>=deadline:
                    t["state"]="paused"
                    t["approval"]=None
                elif todo[0]["kind"]=="ask":
                    t["state"]="question"
                elif not safe(todo[0]) and t["approval"]!=store.binding(t,todo[0]):
                    t["nonce"] = uid()
                    t.update(state="approval",challenge=store.binding(t,todo[0]),approval=None)
                if t["state"]!="ready":
                    store.save(c,t,t["state"])
                    return t
                approval = t["approval"]
                t.update(active={s["id"]:uid() for s in todo},approval=None)
                store.save(c,t,"dispatched",operations=t["active"])
            jobs,interrupted = execute_batch(store,key,todo,t["active"],deadline)
            with store.tx() as c:
                t = store.get(c,key)
                for s,j in zip(todo,jobs):
                    op = t["active"].pop(s["id"])
                    try:
                        result = j.result()
                    except Exception as exc:
                        result = {"ok":False,"error":type(exc).__name__}
                    # No screenshot bytes in CLI output, notes or durable evidence.
                    if "screens" in result:
                        result["capture_count"] = len(result.pop("screens"))
                    if t.get("live"):
                        result = {"ok":result.get("ok") is True}
                    oid = uid()
                    t.setdefault("citations",{})[s["id"]] = oid
                    t["evidence"][oid] = dict(operation=op,step=s["id"],revision=t["revision"],
                                              at=time.time(),result=result,request=digest(s),approval=approval,
                                              receipt=digest([t["revision"],oid,op,s,result]))
                    store.save(c,t,"observed",operation=op,observation=oid)
                    if t["state"] in ("paused","stopped") or interrupted:
                        if not safe(s):
                            t["state"]="uncertain"
                        elif t["state"]=="ready":
                            t["state"]="paused"
                    elif not satisfies(s,result):
                        t["state"]="failed" if safe(s) or (s["kind"]=="note" and not result.get("ok")) else "uncertain"
                    elif safe(s) or s["kind"]=="note":
                        t["done"].append(s["id"])
                        store.save(c,t,"verified",operation=op,observation=oid)
                    else:
                        t.update(state="review",pending=s["id"])
                if t["state"]=="uncertain":
                    t["unresolved"] = op
                store.save(c,t,t["state"])


def recover(store):
    """Quarantine orphan operations only after acquiring the dispatch owner's lock."""
    recovered = []
    with store.exclusive(), store.tx() as c:
        for key, in c.execute("SELECT id FROM tasks WHERE json_extract(body,'$.active')!='{}'").fetchall():
            task = store.get(c,key)
            if task["active"]:
                task.update(state="uncertain",approval=None,lost=task["active"],active={})
                store.save(c,task,"uncertain",operations=task["lost"])
                recovered.append(key)
    return {"quarantined":recovered}
