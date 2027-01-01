import json
import os
import platform
import re
import subprocess
import threading
import time
from copy import deepcopy
from pathlib import Path

from journal import digest, uid
from platforms import state

OBSERVATION_TTL = 30
MAC = Path(__file__).resolve().parent / "native/desktop"
SENSITIVE = re.compile(r"password|passcode|secret|secure|token|credit|credential|otp|card|login|verification|pin|nvapi-|sk-|bearer|submit|purchase|share|send|delete|publish|account",re.I)
FIELDS = {"move":{"x","y"},"click":{"x","y"},"drag":{"x","y","toX","toY"},"press":set(),"focus":set(),"select":set(),"scroll":{"dy"},"key":{"code","modifiers"},
          "set_value":{"text"},"type_text":{"text"}}


def check(test, code):
    if not test:
        raise ValueError(code)


def read_node(system, env):
    if system == "Windows":
        script = """
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$n=[Windows.Automation.AutomationElement]::FocusedElement
$c=$n.Current
if ($c.IsPassword -or !$c.HasKeyboardFocus) {throw 'secure'}
$b=$c.BoundingRectangle
@{owner=$c.ProcessId;title=$c.Name;role=$c.ControlType.ProgrammaticName;enabled=$c.IsEnabled;
  frame=@($b.X,$b.Y,$b.Width,$b.Height);rid=$n.GetRuntimeId()}|ConvertTo-Json -Compress
"""
        exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        node = json.loads(subprocess.run([exe,"-NoProfile","-NonInteractive","-Command",script],
                    capture_output=True,check=True,timeout=6,env={"SystemRoot":os.environ["SystemRoot"]}).stdout)
        check(node.pop("owner")==env["pid"], "focus_changed")
    else:
        check(system=="Linux","unsupported_platform")
        import pyatspi as ax
        desktop = ax.Registry.getDesktop(0)
        todo = [app for app in desktop if app.get_process_id()==env["pid"]]
        visited = 0
        while todo and visited<256:
            item = todo.pop()
            visited += 1
            flags = item.getState()
            if flags.contains(ax.STATE_FOCUSED):
                check(item.getRole()!=ax.ROLE_PASSWORD_TEXT, "sensitive_control")
                rect = item.queryComponent().getExtents(ax.DESKTOP_COORDS)
                node = dict(role=item.getRoleName(),title=item.name,enabled=flags.contains(ax.STATE_ENABLED),
                            frame=[rect.x,rect.y,rect.width,rect.height],rid=item.getIndexInParent())
                break
            todo.extend(item[i] for i in range(min(item.childCount,256-len(todo))))
        else:
            raise ValueError("atspi_focus_unavailable")
    check(state()==env,"focus_changed")
    fingerprint = digest([env,node])
    node.pop("rid")
    node.update(actions=[],node_id="focused",value=None)
    return dict(ok=True,nodes=[node],pid=env["pid"],app=env["app"],window=env["window"],
                root_generation=digest([env["window"],env["pid"]]),focus_fingerprint=fingerprint)


def native(op, args, cancel=None):
    packet = json.dumps(dict(args,op="ax_"+op)).encode()
    end = time.monotonic()+8
    check(not cancel or not cancel.is_set(),"cancelled")
    with subprocess.Popen([MAC],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          env={"PATH":"/usr/bin:/bin","HOME":os.environ["HOME"]}) as child:
        try:
            while time.monotonic()<end:
                check(not cancel or not cancel.is_set(),"cancelled")
                try:
                    output,_ = child.communicate(packet,timeout=.05)
                    check(child.returncode==0 and len(output)<=1048576,"invalid_native_response")
                    check(not cancel or not cancel.is_set(),"cancelled")
                    return json.loads(output)
                except subprocess.TimeoutExpired:
                    packet = None
            raise TimeoutError
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate()


def find_controls(tree, query):
    check(type(query) is dict and query and query.keys() <= {"role","title"} and
          all(type(v) is str and v.isprintable() and 0<len(v)<=128 and v!="[redacted]"
              for v in query.values()),"invalid_query")
    return [item["element_id"] for item in tree if all(item.get(k)==v for k,v in query.items())]


class Accessibility:
    def __init__(self,cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.saved = None
        self.system = platform.system()

    def invalidate(self):
        with self.lock:
            self.saved = None

    def snapshot(self, scope, window=None, cancel=None):
        if self.system=="Darwin":
            return native("snapshot",dict(scope=scope,windowID=window),cancel)
        env = state()
        check(env["app"]==scope,"wrong_application")
        return read_node(self.system,env)

    def call(self,op,args,cancel):
        with self.lock:
            try:
                return self.perform(op,args,cancel)
            except Exception as exc:
                self.invalidate()
                reason = "native_accessibility_unavailable"
                if type(exc) is ValueError and re.fullmatch("[a-z_]{1,64}",str(exc)):
                    reason = str(exc)
                elif isinstance(exc,ImportError):
                    reason = "atspi_unavailable"
                elif isinstance(exc,PermissionError):
                    reason = "session_locked_or_unsupported"
                return dict(ok=False,error=reason)

    def perform(self,op,args,cancel):
        started = time.monotonic()
        if op=="find":
            check(self.system=="Darwin" and type(args) is dict and "query" in args,"invalid_query")
            query = args["query"]
            find_controls([],query)
            result = self.perform("snapshot",{k:v for k,v in args.items() if k!="query"},cancel)
            if result.get("ok"):
                result["matches"] = find_controls(result.get("tree",[]),query)
            return result
        previous = self.saved
        self.invalidate()
        check(not cancel.is_set(),"cancelled")
        check(isinstance(args,dict),"invalid_arguments")
        if op=="preflight":
            check(not args,"invalid_arguments")
            if self.system=="Darwin":
                return native(op,{})
            state()
            if self.system=="Linux":
                import pyatspi
            return dict(ok=True,permissions=dict(session=True),semantic_actions=False)
        allowed = self.cfg.get("live_apps",["com.apple.TextEdit"])
        check(isinstance(allowed,list) and allowed,"no_scope")
        mutation = op in FIELDS
        if mutation:
            check(self.cfg.get("disposable_target") is True,"disposable_required")
            check(previous and previous[0]==args.get("state_id"),"stale_state")
            check(started < previous[8],"expired_observation")
            scope = previous[1]
        else:
            check(op in ("roots","windows","snapshot"),"unsupported_action")
            check(set(args)<=({"scope","capture","stream","windowID"} if op=="snapshot" else {"scope"}),"invalid_arguments")
            check(all(type(args.get(k,False)) is bool for k in ("capture","stream")),"invalid_capture")
            if "windowID" in args:
                check(type(args["windowID"]) is int and 0 < args["windowID"] < 2**32 and args.get("capture"),"invalid_window")
            check(not args.get("stream") or args.get("capture"),"capture_required")
            scope = args.get("scope",allowed[0])
        check(isinstance(scope,str) and scope in allowed,"scope_denied")
        if op=="snapshot" and args.get("capture"):
            check(self.system=="Darwin","capture_unavailable")
            data = native("snapshot",dict(scope=scope,capture=True,stream=args.get("stream",False),windowID=args.get("windowID")),cancel)
            if data.get("ok"):
                check(re.fullmatch("[a-fA-F0-9]{64}",data.get("screenshot_hash","")),"capture_unavailable")
                from live import ui_text
                data["ocr"]=ui_text(data["ocr"],4096)
        else:
            data = self.snapshot(scope,previous[10] if mutation else None,cancel)
        if not data.get("ok"):
            return data
        data = deepcopy(data)
        node, = data["nodes"]
        check(data.get("app",scope)==scope,"wrong_application")
        from live import ui_text
        tree = data.get("tree",[])
        check(type(tree) is list and len(tree)<=256,"invalid_tree")
        for item in tree:
            item["title"] = ui_text(item.get("title",""),128)
            item.pop("value",None)
        node["value"] = None
        check(not SENSITIVE.search(node["role"]+" "+node["title"]),"sensitive_control")
        check(not cancel.is_set(),"cancelled")
        if op in ("roots","windows"):
            return dict(ok=True,**{op:[{k:data[k] for k in ("app","window","root_generation")}]})
        if op=="snapshot":
            node["title"] = ui_text(node["title"],128)
            token = uid()
            expires = started + OBSERVATION_TTL
            remaining = int(1000*(expires-time.monotonic()))
            check(remaining>0,"expired_observation")
            self.saved = (token,scope,data["focus_fingerprint"],data["root_generation"],digest(self.cfg),
                          data.get("tree_hash"),node.get("frame"),data.get("screenshot_hash"),expires,node.get("element_id"),data.get("window"))
            return dict(data,state_id=token,observation_id=token,observed_at_ms=time.time_ns()//1000000,
                        expires_in_ms=remaining,untrusted=True)
        check(previous[2:7]==(data["focus_fingerprint"],data["root_generation"],digest(self.cfg),data.get("tree_hash"),node.get("frame")),"focus_changed")
        check(previous[10]==data.get("window") and previous[9]==node.get("element_id"),"focus_changed")
        check(args.get("node_id") and args["node_id"] in (node["node_id"],previous[9]) and node["enabled"] and op in node["actions"]
              and self.system=="Darwin","unsupported_action")
        fields = FIELDS[op]
        if op=="scroll" and ("x" in args or "y" in args):
            fields = fields | {"x","y"}
        check(set(args)==fields|{"state_id","node_id"},"invalid_arguments")
        if "x" in fields:
            check(previous[7] and previous[5] and previous[6],"retained_capture_required")
            x,y,w,h = previous[6]
            for px,py in ([("x","y"),("toX","toY")] if op=="drag" else [("x","y")]):
                check(type(args[px]) is int and type(args[py]) is int and
                      x<=args[px]<x+w and y<=args[py]<y+h,"outside_control")
        command = {k:args[k] for k in fields}
        if op=="key":
            mods = args["modifiers"]
            check(type(args["code"]) is int and 123<=args["code"]<=126 and isinstance(mods,list)
                  and len(mods)<=2 and set(mods)<={"shift","option"},"invalid_key")
        if "text" in command:
            text = command["text"]
            check(isinstance(text,str) and text.isprintable() and 0<len(text.encode())<=4096
                  and not SENSITIVE.search(text),"invalid_text")
        if op=="scroll":
            check(type(args["dy"]) is int and abs(args["dy"])==1,"invalid_scroll")
        check(not cancel.is_set(),"cancelled")
        remaining = int((previous[8]-time.monotonic())*1000)
        check(remaining>0,"expired_observation")
        command["deadlineMs"] = time.time_ns()//1000000 + remaining
        return native(op,dict(command,scope=scope,context=previous[2],windowID=previous[10]),cancel)
