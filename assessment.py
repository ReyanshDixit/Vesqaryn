"""Audit correlations, never expose prompts, screenshots, arguments or response bodies."""
from planner import require


def inspect_task(task):
    revision = task["revision"]
    records = {v["step"]:(oid,v) for oid,v in task["evidence"].items()
               if v["revision"]==revision}
    rows = []
    for step in task["plan"]:
        name = step["id"]
        oid,ev = records.get(name,(None,{}))
        result = ev.get("result",{})
        pending = task["active"].get(name) or task.get("lost",{}).get(name)
        if pending:
            oid,ev,result = None,{},{}
        op = pending or ev.get("operation")
        if name in task["done"]:
            state = "verified" if (op and result.get("ok") is True) or (
                step["kind"]=="ask" and "answer" in ev) else "missing_evidence"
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
    require(report["steps"] and all(s["state"]=="verified" for s in report["steps"]),
            "completion blocked by missing evidence")
