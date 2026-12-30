import json
import os
import platform
import re
import subprocess
import threading
from pathlib import Path

from journal import digest, uid
from platforms import state

MAC = Path(__file__).resolve().parent / "native/desktop"
SENSITIVE = re.compile(r"password|passcode|secret|secure|token|credit|credential|otp|card|login|verification|pin|nvapi-|sk-|bearer|submit|purchase|share|send|delete|publish|account",re.I)
FIELDS = {"press":set(),"focus":set(),"select":set(),"scroll":{"dy"},"key":{"code","modifiers"},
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
    return dict(ok=True,nodes=[node],app=env["app"],window=env["window"],
                root_generation=digest([env["window"],env["pid"]]),focus_fingerprint=fingerprint)


def native(op, args):
    cmd = dict(args,op="ax_"+op)
    result = subprocess.run([MAC],input=json.dumps(cmd).encode(),timeout=8,capture_output=True,
                            check=True,env={"PATH":"/usr/bin:/bin","HOME":os.environ["HOME"]})
    return json.loads(result.stdout)


class Accessibility:
    def __init__(self,cfg):
        self.cfg = cfg
        self.lock = threading.RLock()
        self.saved = None
        self.system = platform.system()

    def invalidate(self):
        with self.lock:
            self.saved = None

    def snapshot(self, scope):
        if self.system=="Darwin":
            return native("snapshot",dict(scope=scope))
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
            scope = previous[1]
        else:
            check(op in ("roots","windows","snapshot"),"unsupported_action")
            check(set(args)<={"scope"},"invalid_arguments")
            scope = args.get("scope",allowed[0])
        check(isinstance(scope,str) and scope in allowed,"scope_denied")
        data = self.snapshot(scope)
        if not data.get("ok"):
            return data
        node, = data["nodes"]
        check(not SENSITIVE.search(node["role"]+" "+node["title"]),"sensitive_control")
        check(not cancel.is_set(),"cancelled")
        if op in ("roots","windows"):
            return dict(ok=True,**{op:[{k:data[k] for k in ("app","window","root_generation")}]})
        if op=="snapshot":
            node["title"] = node["title"][:128]
            token = uid()
            self.saved = token,scope,data["focus_fingerprint"],data["root_generation"],digest(self.cfg)
            return dict(data,state_id=token)
        check(previous[2:]==(data["focus_fingerprint"],data["root_generation"],digest(self.cfg)),"focus_changed")
        check(args.get("node_id")==node["node_id"] and node["enabled"] and op in node["actions"]
              and self.system=="Darwin","unsupported_action")
        check(set(args)==FIELDS[op]|{"state_id","node_id"},"invalid_arguments")
        command = {k:args[k] for k in FIELDS[op]}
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
        return native(op,dict(command,scope=scope,context=previous[2]))
