"""Vesqaryn Live. Private stdin/stdout protocol, one task and one pending choice."""
from copy import deepcopy
import json
from runtime_limits import bounded
import os
import queue
import re
import sys
import threading
import time
import unicodedata
from urllib.parse import urlsplit

from journal import Journal, digest, uid
from model_router import resolve, request_key
from pilot import append, bind, current, start_session, verify
from planner import propose, require, validate
from target import dispatch

SECRET = re.compile(r'(?i)\b(?:sk-|nvapi-|gh[pousr]_|github_pat_|AKIA|eyJ)[\w.\-]{5,}|'
                    r'\b(?:bearer|api[ _-]?key|password|secret|token|passcode)\b\s*[:=]?\s*\S+|'
                    r'\b(?:\d[ -]?){13,19}\b|(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+')
UI_PRIVATE = re.compile(
    r'(?i)https?://[^\s<>"]+|\b(?:authorization|cookie|passphrase|access[_ -]?token|'
    r'password|otp|pin|cvv|security code|api[_ -]?key|bearer|secret|token|passcode|verification code)\b[^\n]*|'
    r'\b[a-z0-9_+/=-]{32,}\b|\b(?:\d[ -]?){6,12}\b')
PROTECTED = re.compile(r"(?i)password|passcode|credit.?card|secret|token|otp|\bpin\b|cvv|security.code|one.time.code|api.?key|credential")
OBSERVATION_TTL = 60
BLOCKED = "Reconcile previous effect first"


def clean(text):
    return SECRET.sub("[redacted]", "".join(c if c in "\n\t" or not unicodedata.category(c).startswith("C")
                                              else " " for c in text))


def ui_text(text, limit):
    require(isinstance(text, str) and len(text) <= 8192, "Invalid observation text")
    return clean(UI_PRIVATE.sub("[redacted]", unicodedata.normalize("NFKC", text)))[:limit]


def model_evidence(src):
    if "tab" in src:
        controls = [dict(selector=c["selector"], label=c["label"][:72], role=c["role"][:40], visible=True)
                    for c in src["controls"][:24]]
        return dict(tab=src["tab"], observation=src["observation"],
                    controls=controls, text=src["text"][:512])
    target = dict(context=src["context"], operations=src["operations"])
    if src.get("focused"):
        target["focused"] = src["focused"]
    if src.get("focused", {}).get("name") in (None,"","[redacted]"):
        target["ocr"] = src["ocr"][:512]
    return target


def profile(cfg):
    alias, p = resolve(cfg, "planner")
    u = urlsplit(p["base"])
    require(u.port != 11434 and alias.lower() != "ollama", "Select a non-Ollama planner")
    return dict(provider=p["base"] + "  ·  " + p["model"],
                account=digest([p["base"], p["key_env"]]) if p.get("key_env") else "")


def view(raw, kind, scope):
    if raw.get("ok") is not True:
        missing = [key for key in ("accessibility", "screenRecording", "inputMonitoring", "postEvent")
                   if isinstance(raw.get("missing"), list) and key in raw["missing"]]
        if raw.get("error") == "inactive_or_locked":
            raise ValueError("Desktop inactive or locked. Unlock and observe again")
        permission = {"screen_recording_required":"Screen Recording","accessibility_required":"Accessibility",
                      "post_event_required":"Post Event","input_monitoring_required":"Input Monitoring"}.get(raw.get("error"))
        if permission:
            raise ValueError("Permission required: " + permission)
        if missing:
            raise ValueError("Permission required: " + ", ".join(missing))
        raise ValueError("Observation denied or target unavailable")
    if kind == "desktop":
        require(raw.get("accessibility") and raw.get("screenRecording") and
                raw.get("app") == scope and raw.get("windowID") and
                raw.get("focusState", {}).get("inputAllowed") is True,
                "Check permissions, unlocked session and focused window")
        result = dict(app=scope, windowID=raw["windowID"], context=raw["context"],
                      operations=[x for x in raw["operations"] if x in ("text", "key")],
                      ocr=ui_text(raw["ocr"], 4096))
        nodes = [node for node in raw.get("tree", []) if node.get("focused") is True]
        require(len(nodes) <= 1, "Ambiguous focus")
        if nodes:
            node = nodes[0]
            label = node.get("title") or ""
            require(not PROTECTED.search(node["role"] + " " + label), "Protected target")
            result["focused"] = dict(role=ui_text(node["role"], 40), name=ui_text(label, 80),
                                     enabled=node.get("enabled") is True)
        return result
    require(raw["tab"] == scope and raw["focused"] is True and not raw.get("blocked"),
            "Tab inactive, changed or requires manual review")
    url = urlsplit(raw["url"])
    require(url.scheme in ("http","https") and url.hostname and url.username is None and clean(url.netloc) == url.netloc, "Unsupported origin")
    controls = [dict(selector=c["selector"], label=ui_text(c["label"], 120), visible=True,
                     role=ui_text(c["role"], 50), disabled=False) for c in raw["controls"]
                if c["visible"] and not c["disabled"] and clean(c["selector"]) == c["selector"]
                and not PROTECTED.search(" ".join(c.get(k) or "" for k in ("selector", "label", "type", "role")))
                and (re.fullmatch(r"@[0-9]{1,3}:[a-f0-9]{16}", c["selector"])
                     or ui_text(c["selector"], 129) == c["selector"])][:80]
    return dict(tab=scope, observation=raw["observation"], session=raw["session"],
                origin=url.scheme + "://" + url.netloc, text=ui_text(raw["text"], 4096),
                controls=controls, scrollY=raw["scrollY"])


def checked(plan, source, cfg):
    validate(plan, cfg)
    step = bind(plan, source, cfg, source.get("tab"))
    require("postconditions" not in step, "Live requires a fresh operator review")
    a = step["args"]
    browser = "tab" in source
    require(step["kind"] == ("browser" if browser else "desktop"), "Action outside selected target")
    require(a["op"] in (("click","fill","scroll") if browser else ("key","text")), "Unsupported operation")
    if "text" in a:
        t = a["text"]
        require(t == clean(t) and t.isprintable() and "[redacted]" not in t and
                len(t.encode("utf-16-le")) <= (512 if browser else 40), "Sensitive or unsafe text")
    if "code" in a:
        require(123 <= a["code"] <= 126, "Only arrow keys allowed")
    if "dy" in a:
        require(0 < abs(a["dy"]) <= 800, "Scroll out of bounds")
    return step


def literal(goal, src):
    if "tab" in src:
        require(re.fullmatch(r"(?i)Click #[a-zA-Z_][\w-]{0,127}", goal), "Use Click #buttonID")
        args = dict(op="click", selector=goal[6:], tab=src["tab"], observation=src["observation"])
        kind = "browser"
    else:
        require(goal.lower().startswith("type "), "Use Type followed by short text")
        args = dict(op="text", text=goal[5:], context=src["context"])
        kind = "desktop"
    return [dict(id="literal", after=[], kind=kind, args=args)]


def unresolved(j):
    with j.tx() as db:
        return [row[0] for row in db.execute("""SELECT id FROM tasks WHERE json_extract(body,'$.live')=1
            AND (json_extract(body,'$.state') IN ('review','uncertain')
            OR json_extract(body,'$.active')!='{}')""")]


class Turn:
    def __init__(self, j, emit, delay=4):
        self.j, self.cfg, self.emit, self.delay = j, j.cfg, emit, delay
        self.cancel = threading.Event()
        self.answers = queue.Queue(maxsize=1)
        self.lock = threading.Lock()
        self.token = self.key = ""
        self.window = None
        self.end = time.monotonic() + self.cfg["seconds"]

    def interrupt(self):
        self.cancel.set()
        with self.lock:
            self.token = ""
            if self.key:
                try:
                    self.j.control(self.key, "stop")
                except ValueError:
                    pass  # review, uncertain and completed cannot be cleared by stop

    def guard(self, delay=0):
        if self.cancel.wait(delay) or time.monotonic() >= self.end:
            raise InterruptedError

    def answer(self, msg):
        with self.lock:
            if self.token and self.token == msg.get("token") and not self.cancel.is_set():
                self.token = ""
                self.answers.put_nowait(msg)

    def ask(self, state, data):
        with self.lock:
            self.guard()
            self.token = uid()
            self.emit(state, json.dumps(data, indent=2, ensure_ascii=True), self.token)
        while True:
            self.guard()
            try:
                msg = self.answers.get(timeout=.1)
                self.guard()
                require(msg["op"] == state, "Wrong consent stage")
                return msg
            except queue.Empty:
                continue

    def observe(self, kind, scope, refocus=True):
        self.emit("working", "Switch to the target within 4 seconds. Checking focus and permissions."
                  if refocus else "Rechecking selected target")
        self.guard(self.delay if refocus else .25)
        args = dict(op="observe", tab=scope) if kind=="browser" else dict(op="observe", scope=scope, capture=False)
        step = dict(id="read", kind=kind, args=args, after=[])
        if self.window:
            args["windowID"] = self.window
        validate([step], self.cfg, scoped=True)
        with self.j.exclusive():
            self.guard()
            for attempt in range(3):
                self.guard()
                try:
                    raw = dispatch(step, self.cfg, self.cancel, None)
                    break
                except TimeoutError:
                    if kind != "browser" or not refocus or attempt == 2:
                        raise
                    self.guard(.2 * 2**attempt)
        self.guard()
        src = view(raw, kind, scope)
        if kind == "desktop":
            require(self.window in (None,src["windowID"]), "Window changed")
            self.window = src["windowID"]
        return src

    @bounded
    def run(self, goal, kind, scope, local):
        j = self.j
        require(self.cfg.get("disposable_target") is True, "Enable disposable_target in config first")
        require(kind in ("desktop","browser") and 0 < len(goal.strip()) <= 1500
                and goal == clean(goal), "Check instruction for secrets or invalid text")
        if kind == "desktop":
            allowed = self.cfg.get("live_apps", ["com.apple.TextEdit"])
            require(isinstance(allowed,list) and scope in allowed, "Bundle missing from live_apps")
        require(not unresolved(j), BLOCKED)
        info = {} if local else profile(self.cfg)
        self.key = start_session(j, "Live session")
        with j.tx() as db:
            task = j.get(db, self.key)
            task["live"] = True
            j.save(db, task, "live_started")
        history = []
        identity = None
        for _ in range(self.cfg["steps"]):
            self.guard()
            expires = time.monotonic() + OBSERVATION_TTL
            src = self.observe(kind, scope)
            target = (src.get("session"),src.get("origin"),src.get("windowID"))
            require(identity in (None,target), "Window or origin changed")
            identity = target
            current(j, self.key)
            if local:
                plan = literal(goal, src)
            else:
                target_view = model_evidence(src)
                context = dict(target=target_view, prior=[dict(op=h["op"]) for h in history[-5:]], scope=kind)
                consent = self.ask("send", dict(destination=info["provider"], goal=goal, observation=context))
                route = deepcopy(dict(self.cfg, apps={}))
                require(profile(route) == info, "Planner changed. Review a new request")
                require(time.monotonic() < expires, "Observation expired. Observe again")
                self.emit("working", "Planning one action")
                self.guard()
                token = request_key.set(consent.pop("key", ""))
                try:
                    plan = propose(goal, route, observation=context)
                finally:
                    request_key.reset(token)
            self.guard()
            step = checked(plan, src if local else dict(src, controls=target_view.get("controls", [])), self.cfg)
            signature = {k:v for k,v in step["args"].items() if k not in ("context","observation")}
            require(signature not in history, "Repeated action. Inspect the result")
            self.ask("act", dict(goal=goal, exact_action=step, observed=src))
            require(time.monotonic() < expires, "Observation expired. Observe again")
            before = self.observe(kind, scope)
            require(time.monotonic() < expires, "Observation expired. Observe again")
            require(src == before, "Target changed. Review a fresh observation")
            append(j, self.key, step, src)
            pending = j.run(self.key)
            require(pending["state"] == "approval", "Approval required")
            with self.lock:
                self.guard()
                require(time.monotonic() < expires, "Observation expired. Observe again")
                j.control(self.key, "approve", pending["challenge"])
            self.emit("working", "Executing approved action")
            self.guard()
            require(time.monotonic() < expires, "Observation expired. Observe again")
            result = j.run(self.key)
            self.guard()
            require(result["state"] == "review", "Effect uncertain")
            after = self.observe(kind, scope, False)
            require(target == (after.get("session"),after.get("origin"),after.get("windowID")),
                    "Target changed after input")
            answer = self.ask("verify", dict(action=signature, before=src, after=after,
                                             changed=src != after, task=self.key))
            with self.lock:
                self.guard()
                done = local or not answer.get("more")
                verify(j, self.key, after, done)
            if done:
                return
            history.append(signature)
        raise ValueError("Step budget reached")

    def work(self, msg):
        state, detail = "completed", "Effect confirmed by operator"
        try:
            self.run(msg["goal"],msg["kind"],msg["scope"],msg["local"])
        except InterruptedError:
            state, detail = "paused", "Interrupted or expired. Review and observe again."
        except Exception as e:
            state, detail = "halted", "Check permissions, target, model response and configuration."
            if type(e) is ValueError and len(str(e)) < 90 and clean(str(e)) == str(e):
                detail = str(e)
        finally:
            self.interrupt()
            blocked = unresolved(self.j)
            if blocked:
                state, detail = "review required", BLOCKED + ". Inspect before restarting. Task " + ", ".join(blocked)
            self.emit(state, detail)


def main():
    from v import settings, HOME
    os.umask(0o077)
    j = Journal(HOME, settings())
    j.live_owner = True
    import fcntl
    lease = open(HOME/"live.lock","a")
    fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
    def emit(state, detail, token="", **extra):
        print(json.dumps(dict(state=state, detail=detail, token=token, **extra)), flush=True)
    try:
        info = profile(j.cfg)
    except ValueError:
        info = dict(provider="No compatible planner configured", account="")
    emit("ready", "No capture or listening active", **info)
    worker = None
    try:
        for line in sys.stdin:
            msg = json.loads(line)
            if msg["op"] == "start":
                if worker:
                    worker.join(.2)
                    if worker.is_alive():
                        continue
                turn = Turn(j, emit)
                worker = threading.Thread(target=turn.work, args=(msg,))
                worker.start()
            elif worker:
                if msg["op"] in ("pause","stop","correct"):
                    turn.interrupt()
                else:
                    turn.answer(msg)
            del msg
    finally:
        if worker and worker.is_alive():
            turn.interrupt()
            worker.join()


if __name__ == "__main__":
    main()
