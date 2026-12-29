"""Untrusted proposals enter through one schema, including direct operator plans."""
import http.client
import json
import os
import re
from graphlib import TopologicalSorter
from urllib.parse import urlsplit
from typing import TypedDict

DEFAULT = {"alias":"local", "models":{"local":{"base":"http://127.0.0.1:11434/v1",
           "model":"qwen3:0.6b"}}, "steps":32, "seconds":120, "tokens":1024, "workers":3}
OPS = {
    "system":{"info":""}, "note":{"create":"name text","read":"name"},
    "browser":{"tabs":"","open":"url","observe":"tab","navigate":"tab observation url",
               "click":"tab observation selector","fill":"tab observation selector text",
               "scroll":"tab observation dy","close":"tab observation"},
    "desktop":{"health":"","observe":"","move":"context x y","click":"context x y",
               "scroll":"context x y dy","drag":"context x y toX toY",
               "key":"context code","text":"context text"},
    "mcp":{"list":"server","call":"server tool arguments"},
    "skill":{"list":"","run":"name"}, "terminal":{"run":"argv"},
    "ask":{"question":"text"}
}


class Step(TypedDict):
    id: str
    kind: str
    args: dict
    after: list[str]


def require(value, reason="invalid plan"):
    if not value:
        raise ValueError(reason)


def validate(plan, cfg) -> list[Step]:
    require(isinstance(plan,list) and 0 < len(plan) <= cfg["steps"], "step budget or shape")
    graph = {}
    for s in plan:
        require(isinstance(s,dict) and set(s)=={"id","kind","args","after"})
        i,k,a,d = (s[key] for key in ("id","kind","args","after"))
        require(isinstance(i,str) and re.fullmatch("[a-zA-Z0-9_-]{1,64}",i) and i not in graph)
        require(isinstance(d,list) and all(isinstance(x,str) for x in d))
        graph[i] = d
        require(len(json.dumps(s))<=65536,"oversize step")
        require(isinstance(a,dict) and k in OPS and a.get("op") in OPS[k], "unsupported action")
        fields = OPS[k][a["op"]].split()
        optional = {"env","timeout"} if k=="terminal" else set()
        require(set(fields) <= a.keys() <= set(fields)|{"op"}|optional)
        for f in fields:
            v = a[f]
            typ = {"arguments":dict,"argv":list}.get(f,int if f in "x y toX toY code dy".split() else str)
            require(type(v) is typ and (typ!=str or v.strip()))
        if k in ("browser","desktop") and a["op"] not in ("tabs","observe","health"):
            require(cfg.get("disposable_target") is True,"mutations require disposable_target opt-in")
        if k=="terminal":
            require(a["argv"] and all(type(x) is str for x in a["argv"]))
            require(type(a.get("timeout",30)) is int and 0<a.get("timeout",30)<=cfg["seconds"])
        if k=="skill" and a["op"]=="run":
            resolved = cfg.get("skills",{}).get(a["name"],{}).get("kind")
            require(resolved in ("terminal","mcp") and resolved not in cfg.get("deny",[]),
                    "unknown or denied skill")
        if k=="note":
            require(re.fullmatch("[A-Za-z0-9_-]{1,80}",a["name"]))
        require(k not in cfg.get("deny",[]),"guardrail denied capability")
    require(all(set(d)<=graph.keys() for d in graph.values()),"unknown dependency")
    list(TopologicalSorter(graph).static_order())
    return plan


def propose(goal, cfg):
    require(0<len(goal)<=16384,"invalid instruction length")
    p = cfg["models"][cfg["alias"]]
    u = urlsplit(p["base"])
    local = u.hostname in ("127.0.0.1","::1","localhost")
    require(not (u.username or u.password or u.query or u.fragment) and
            (u.scheme=="https" or (local and u.scheme=="http")), "unsafe endpoint")
    require(local or p.get("allow_remote") is True, "remote provider disabled")
    client = http.client.HTTPSConnection if u.scheme=="https" else http.client.HTTPConnection
    system = """Return only JSON {"steps":[{"id":"a","kind":"system","args":{"op":"info"},"after":[]}]}.
Use that exact example for host info. Each step needs a unique id and after lists prerequisite IDs.
Allowed kinds map to operations and required argument names. Put op and fields in args.
Never invent observation IDs. Ask a question if missing details. Never assert success.
No markdown. /no_think\n""" + json.dumps(OPS)
    payload = {"model":p["model"],"max_tokens":cfg["tokens"],"stream":False,
               "messages":[{"role":"system","content":system},{"role":"user","content":goal}]}
    headers = {"Content-Type":"application/json"}
    if p.get("key_env"):
        require(u.scheme=="https","credentials require HTTPS")
        headers["Authorization"] = "Bearer " + os.environ[p["key_env"]]
    conn = client(u.hostname,u.port,timeout=cfg["seconds"])
    try:
        conn.request("POST",u.path.rstrip("/")+"/chat/completions",json.dumps(payload),headers)
        response = conn.getresponse()
        require(response.status==200,"provider HTTP %d" % response.status)
        result = json.loads(response.read(1048576))
        require(result.get("usage",{}).get("completion_tokens",0)<=cfg["tokens"],"token budget")
        content = result["choices"][0]["message"]["content"]
        obj = json.loads(content)
        require(set(obj)=={"steps"})
        return validate(obj["steps"],cfg)
    finally:
        conn.close()
