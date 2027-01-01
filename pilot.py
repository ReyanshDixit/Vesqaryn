"""Interactive one-step planner. Live observations are never authority."""
from concurrent.futures import ThreadPoolExecutor, wait
import json
from runtime_limits import active, bounded
import sys
import threading
import time

from journal import digest, uid
from planner import propose, require, validate
from model_router import resolve
from target import dispatch


def register(commands):
    sub = commands.add_parser("agent", help="Observe a target and review one action per turn")
    sub.add_argument("goal")
    mode = sub.add_mutually_exclusive_group(required=True)
    mode.add_argument("--desktop",action="store_true")
    mode.add_argument("--tab",help="Dedicated Chromium target ID")
    sub.add_argument("--app",help="Allowlisted macOS bundle ID for focused-window AX and OCR")
    sub.add_argument("--screen",action="store_true",help="Offer the selected macOS window to a vision model")
    sub.add_argument("--until-text",help="Stop when this exact visible browser text is observed")
    sub.add_argument("--focus-delay",type=int,default=5,help="Seconds to refocus the target")


def show(**fields):
    print(json.dumps(fields,ensure_ascii=True),flush=True)


def consent(prompt,word):
    return input(prompt+" ["+word+" / Enter to stop] ").strip()==word


def bind(plan, source, cfg, tab=None):
    require(len(plan)==1 and plan[0]["after"]==[], "one independent step required")
    s, = validate(plan,cfg)
    kind, args = s["kind"],s["args"]
    op = args["op"]
    if kind=="ask":
        return s
    if tab:
        require(kind=="browser" and op in ("click","scroll","fill","navigate"),
                "action outside browser scope")
        require(args["tab"]==tab==source["tab"] and args["observation"]==source["observation"],
                "unbound browser action")
        if "selector" in args:
            require(any(x.get("selector")==args["selector"] and x.get("visible") and
                        not x.get("disabled") for x in source["controls"]), "unknown control")
    elif kind!="launch":
        require(kind=="desktop" and op not in ("observe","health")
                and args["context"]==source["context"], "unbound desktop action")
        if "operations" in source:
            require(op in source["operations"], "unsupported input")
    return s


def observation_args(a,cfg,state):
    if a.tab:
        require(not a.app and not a.screen,"browser observations use DOM only")
        return dict(op="observe",tab=a.tab)
    if not a.app:
        require(not a.screen,"--screen requires --desktop --app BUNDLE_ID")
        return dict(op="observe",capture=False)
    allowed = cfg.get("live_apps",["com.apple.TextEdit"])
    require(sys.platform=="darwin" and isinstance(allowed,list) and a.app in allowed,
            "select an allowed macOS bundle in live_apps")
    args = dict(op="observe",scope=a.app,capture=False)
    if getattr(a,"window_id",None):
        args["windowID"] = a.window_id
    if a.screen and state=="observing":
        args["includePNG"] = True
    return args


def observe(a,cfg,j,key,end,state='observing'):
    from live import view
    args = observation_args(a,cfg,state)
    step = dict(id="view",kind="browser" if a.tab else "desktop",args=args,after=[])
    validate([step],cfg,scoped=bool(a.app))
    if a.focus_delay:
        show(refocus_seconds=a.focus_delay)
        time.sleep(a.focus_delay)
    cancel = threading.Event()
    with j.exclusive(), ThreadPoolExecutor(max_workers=1) as pool:
        current(j,key,(state,))
        require(time.monotonic()<end,"session deadline")
        started = time.monotonic()
        future = pool.submit(dispatch,step,cfg,cancel,None)
        try:
            while wait([future],timeout=.1).not_done:
                current(j,key,(state,))
                require(time.monotonic()<end,"session deadline")
            data = future.result()
            current(j,key,(state,))
        finally:
            cancel.set()
    shots = data.pop("screens",[])
    if a.app or a.tab:
        source = view(data,"browser" if a.tab else "desktop",a.tab or a.app)
        if a.app:
            require(getattr(a,"window_id",None) in (None,source["windowID"]),"window changed")
            a.window_id = source["windowID"]
            if a.screen:
                source["screenshot_hash"] = data["screenshot_hash"]
        elif a.until_text:
            source["condition_met"] = a.until_text in data["text"]
    else:
        require(data.get("ok") is True,"observation unavailable")
        source = {k:data[k] for k in ("operations","context","displays","pointer","x","y","width","height")
                  if k in data}
    image = args.get("includePNG",False)
    require(isinstance(shots,list) and len(shots)==int(image),"unexpected image count")
    if image:
        require(isinstance(shots[0],str) and bool(shots[0]),"selected window image unavailable")
    if state=="observing":
        a.valid_until = started + 30
    return source,shots[0] if image else None


def start_session(j,goal):
    t = dict(id=uid(),revision=uid(),state="observing",interactive=True,plan=[],goal=goal,done=[],
             history=[],active={},approval=None,evidence={})
    with j.tx() as c:
        if active.get():
            active.get().id = t["id"]
        j.save(c,t,"session_started")
    return t["id"]


def current(j,key,states=("observing",)):
    with j.tx() as c:
        t = j.get(c,key)
    require(t["state"] in states and not t["active"],"session state changed")
    return t


def append(j,key,step,source):
    with j.tx() as c:
        t = j.get(c,key)
        require(t["state"]=="observing" and not t["active"],"session interrupted")
        step = dict(step,id=uid(),after=t["done"][-1:])
        t["plan"] = validate(t["plan"]+[step],j.cfg)
        t["state"]="ready"
        t.setdefault("sources",{})[step["id"]] = digest(source)
        budget = active.get()
        if budget:
            budget.remaining()
            require(budget.id == key,"inference session mismatch")
            t["budget"] = dict(attempts_left=budget.attempts,tokens_left=budget.tokens,
                               microusd_left=budget.money,calls=budget.calls)
        j.save(c,t,"proposed",source=digest(source),step=step["id"],budget=t.get("budget"))


def verify(j,key,after,finished):
    with j.tx() as c:
        t = j.get(c,key)
        require(t["state"]=="review" and not t["active"],"session interrupted")
        t["done"].append(t.pop("pending"))
        from assessment import check_completion
        t.setdefault("reviews",{})[t["done"][-1]] = digest(after)
        check_completion(t)
        t["state"]="completed" if finished else "observing"
        j.save(c,t,"operator_verified",source=digest(after),step=t["done"][-1])
        return t["state"]


@bounded
def run(a,j,cfg):
    from live import checked, clean, model_evidence
    require(sys.stdin.isatty() and sys.stdout.isatty(),"interactive terminal required")
    require(0<=a.focus_delay<=60 and a.goal.strip(),"invalid goal or focus delay")
    require(not a.until_text or a.tab,"text condition requires browser")
    require(cfg.get("disposable_target") is True,"configure a disposable target first")
    require(clean(a.goal)==a.goal,"remove sensitive content from goal")
    observation_args(a,cfg,"observing")
    _,p = resolve(cfg,"vision" if a.screen else "planner")
    if p.get("key_env"):
        import os
        secret = os.getenv(p["key_env"],"").strip()
        require(not secret or secret not in a.goal,"credential in goal")
    require(not a.screen or a.desktop and p.get("vision") is True,"enable desktop vision first")
    show(provider=p["base"],model=p["model"],screen=a.screen,tab=a.tab,app=a.app,
         scope="Read the selected target, propose one action at a time and check each result")
    prompt = "Read the chosen app's focused window with AX and local OCR each turn?" if a.app else "Allow local observations for this session?"
    require(consent(prompt,"observe"),"cancelled")
    key = start_session(j,a.goal)
    show(task=key)
    end = time.monotonic()+cfg["seconds"]
    history = []
    last = None
    rejected = False
    try:
        for _ in range(cfg["steps"]):
            require(time.monotonic()<end,"session deadline")
            current(j,key)
            source,image = observe(a,cfg,j,key,end)
            current(j,key)
            show(target=source,provider=p["base"],image_bytes_base64=len(image or ""))
            if a.until_text and source.get("condition_met"):
                with j.tx() as c:
                    t = j.get(c,key)
                    require(t["state"]=="observing","session interrupted")
                    if t["plan"]:
                        from assessment import check_completion
                        check_completion(t)
                    t["state"]="completed"
                    j.save(c,t,"text_observed",source=digest(source),match=digest(a.until_text))
                return dict(id=key,state="completed")
            target = model_evidence(source) if a.tab or a.app else source
            context = dict(target=target,prior=history[-8:],scope="browser" if a.tab else "desktop" if a.app else "desktop or launch")
            if not a.tab and not a.app and "launch" not in cfg.get("deny",[]):
                context["launch_aliases"] = sorted(cfg.get("apps",{}))
            require(bool(image)==a.screen,"image consent mismatch")
            show(outbound=context,provider=p["base"],model=p["model"],goal=a.goal)
            prompt = "Send shown data and UNREDACTED selected window PNG?" if image else "Send shown text only?"
            if not consent(prompt,"send-image" if image else "send"):
                break
            current(j,key)
            require(time.monotonic()<min(end,a.valid_until),"observation expired")
            require(resolve(cfg,"vision" if image else "planner")[1]==p,"provider changed")
            plan = propose(a.goal,cfg,observation=context,image=image)
            del image
            current(j,key)
            try:
                s = bind(plan,target,cfg,a.tab)
                if a.app and s["kind"]!="ask":
                    checked(plan,source,cfg)
            except ValueError:
                if rejected or not consent("Proposal failed target validation. Observe again for a new proposal?","replan"):
                    raise
                rejected = True
                history.append(dict(rejected="Target validation failed. Use current evidence or ask for clarification."))
                continue
            encoded = json.dumps(s,ensure_ascii=False)
            require(clean(encoded)==encoded,"sensitive proposal")
            if s["kind"]=="ask":
                show(question=s["args"]["text"])
                answer = input("Clarify or press Enter to stop: ").strip()
                if not answer:
                    break
                require(clean(answer)==answer,"remove sensitive content from answer")
                history.append(dict(question=s["args"]["text"],answer=answer))
                continue
            signature = digest([s["kind"],s["args"]])
            require(last!=signature,"unchanged action. Inspect before retry")
            last = signature
            require(time.monotonic()<end,"session deadline")
            append(j,key,s,source)
            t = j.run(key)
            require(t["state"]=="approval","approval unavailable")
            show(request=s,app_path=cfg.get("apps",{}).get(s["args"].get("name")),cdp=cfg.get("cdp"))
            if not consent("Execute this exact action?","act"):
                break
            if a.app:
                fresh,_ = observe(a,cfg,j,key,end,"approval")
                require(source==fresh,"window evidence changed")
            elif s["kind"]!="launch" and a.focus_delay:
                show(refocus_seconds=a.focus_delay)
                time.sleep(a.focus_delay)
            require(time.monotonic()<end,"session deadline")
            require(time.monotonic()<a.valid_until,"observation expired")
            j.control(key,"approve",t["challenge"])
            require(time.monotonic()<a.valid_until,"observation expired")
            result = j.run(key)
            if result["state"]!="review":
                return dict(id=key,state=result["state"])
            # Collect independent evidence before asking for a verdict.
            after,post_image = observe(a,cfg,j,key,end,"review")
            if a.tab:
                require(after["session"]==source["session"],"browser session changed")
            show(fresh=after)
            del post_image
            answer = input("Verified effect? Type next, done or Enter to leave in review: ").strip()
            if answer not in ("next","done"):
                return dict(id=key,state="review")
            if answer=="done" and a.until_text:
                require(after.get("condition_met"),"text condition unmet")
            state = verify(j,key,after,answer=="done")
            if state=="completed":
                return dict(id=key,state=state)
            history.append(dict(kind=s["kind"],op=s["args"]["op"],verified_by="operator"))
    finally:
        with j.tx() as c:
            t = j.get(c,key)
            if t["state"] in ("observing","ready","approval") and not t["active"]:
                t.update(state="stopped",approval=None)
                j.save(c,t,"session_ended")
    return dict(id=key,state=t["state"])
