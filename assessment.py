"""Audit correlations, never expose prompts, screenshots, arguments or response bodies."""
from planner import require
from journal import digest, safe


def satisfies(step, result):
    if result.get("ok") is not True:
        return False
    expected = dict(step.get("postconditions",{}))
    if step["kind"]=="note":
        if not isinstance(result.get("body"),str):
            return False
        if step["args"]["op"]=="create" and result["body"]!=step["args"]["text"]:
            return False
    if step["kind"]=="system" and not all(result.get(k) for k in ("system","machine","release")):
        return False
    return all(type(result.get(k)) is type(v) and result[k]==v for k,v in expected.items())



def inspect_task(task):
    revision = task["revision"]
    records = {v["step"]:(oid,v) for oid,v in task["evidence"].items()
               if v["revision"]==revision}
    rows = []
    for step in task["plan"]:
        name = step["id"]
        oid,ev = records.get(name,(None,{}))
        citation = task.get("citations",{}).get(name)
        if citation:
            oid,ev = citation,task["evidence"].get(citation,{})
        result = ev.get("result",{})
        pending = task["active"].get(name) or task.get("lost",{}).get(name)
        if pending:
            oid,ev,result = None,{},{}
        op = pending or ev.get("operation")
        if name in task["done"]:
            bound = citation and ev.get("revision")==revision and ev.get("step")==name
            if step["kind"]=="ask":
                proof = ev.get("answer")
            else:
                proof = (op and ev.get("request")==digest(step) and satisfies(step,result)
                         and ev.get("receipt")==digest([revision,oid,op,step,result])
                         and (safe(step) or ev.get("approval"))
                         and (safe(step) or step["kind"]=="note" or task.get("reviews",{}).get(name)))
            state = "verified" if bound and proof else "missing_evidence"
        elif name in task["active"]:
            state = "dispatched"
        elif name in task.get("lost",{}):
            state = "uncertain"
        elif oid and task["state"]=="uncertain" and task.get("unresolved")==op:
            state = "uncertain"
        elif oid:
            state = "observed" if result.get("ok") else "error"
        elif not set(step["after"]).issubset(task["done"]):
            state = "blocked"
        else:
            state = "waiting"
        rows.append(dict(step=name,kind=step["kind"],op=step["args"]["op"],
                         after=step["after"],state=state,operation=op,observation=oid))
    return dict(id=task["id"],revision=revision,state=task["state"],steps=rows)


def check_completion(task):
    report = inspect_task(task)
    ops = [s["operation"] for s in report["steps"] if s["operation"]]
    require(report["steps"] and not task["active"] and len(ops)==len(set(ops))
            and sorted(task["done"])==sorted(s["step"] for s in report["steps"])
            and all(s["state"]=="verified" for s in report["steps"]),
            "completion blocked by missing evidence")
