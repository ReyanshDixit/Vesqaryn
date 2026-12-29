"""Single dispatch owner per store, concurrent operator controls, conservative crash recovery."""
import subprocess
import sys

if sys.platform=="win32":
    import msvcrt
else:
    import fcntl
import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager

from planner import require, validate
from target import dispatch


def uid():
    return uuid.uuid4().hex


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,allow_nan=False).encode()).hexdigest()


def safe(s):
    return s["kind"]=="system" or (s["kind"],s["args"]["op"]) in {
        ("note","read"), ("desktop","health"), ("skill","list")}


def batch(t, cfg):
    ready = [s for s in t["plan"] if s["id"] not in t["done"] and set(s["after"])<=set(t["done"])]
    reads = [s for s in ready if safe(s)]
    return reads[:cfg["workers"]] or ready[:1]


def private_home(root):
    if root.is_symlink() or (root.exists() and not root.is_dir()):
        return False
    if os.name!="nt":
        root.mkdir(mode=0o700,parents=True,exist_ok=True)
        return root.stat().st_uid==os.getuid() and root.stat().st_mode & 0o077==0
    # CPython 3.13+ creates mode 0700 directories with user/admin ACLs.
    # For existing stores, reject junctions and access by other principals.
    if root.is_junction() or str(root.absolute()).startswith(chr(92)*2):
        return False
    script = """
$ErrorActionPreference = 'Stop'
try {
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$me = $identity.User.Value
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
$admin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$sid = [Security.Principal.SecurityIdentifier]
# Protect a new directory from broader inherited rules before writing any files.
# Never rewrite permissions on an existing user directory.
if (![System.IO.Directory]::Exists($env:VESQ_STORE_CHECK)) {
    $dacl = [System.Security.AccessControl.DirectorySecurity]::new()
    $dacl.SetSecurityDescriptorSddlForm('D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FA;;;' + $me + ')')
    [void][System.IO.Directory]::CreateDirectory($env:VESQ_STORE_CHECK, $dacl)
}
$acl = [System.IO.Directory]::GetAccessControl($env:VESQ_STORE_CHECK)
$owner = $acl.GetOwner($sid).Value
# An elevated token can create directories owned by BUILTIN Administrators.
if (($owner -ne $me) -and !(($owner -eq 'S-1-5-32-544') -and $admin)) { exit 11 }
$owned = $false
foreach ($rule in $acl.GetAccessRules($true, $true, $sid)) {
  if ($rule.AccessControlType -eq 'Allow') {
    $id = $rule.IdentityReference.Value
    if ($id -notin @($me, 'S-1-5-18', 'S-1-5-32-544')) { exit 12 }
    if ($id -eq $me) { $owned = $true }
  }
}
if (!$owned) { exit 13 }
} catch {
  [Console]::Error.WriteLine($_.Exception.GetType().Name + ' line ' + $_.InvocationInfo.ScriptLineNumber)
  exit 14
}
exit 0
"""
    exe = os.path.join(os.environ["SystemRoot"],"System32","WindowsPowerShell","v1.0","powershell.exe")
    result = subprocess.run([exe,"-NonInteractive","-NoProfile","-Command",script],
                            env=dict(os.environ,VESQ_STORE_CHECK=str(root.absolute())),
                            stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=10)
    if result.returncode:
        reason = {11:"untrusted store owner",12:"store grants another account access",
                  13:"store missing user access"}.get(result.returncode,"store ACL check failed")
        if result.returncode==14:
            diagnostic = result.stderr.decode("ascii","ignore").strip().split()
            if len(diagnostic)==3 and diagnostic[0].isalpha() and diagnostic[-1].isdigit():
                reason += " " + " ".join(diagnostic)
        raise ValueError(reason)
    return True


class Journal:
    def __init__(self, root, cfg):
        require(private_home(root),"private directory required")
        self.db = root/"tasks.sqlite"
        self.cfg = cfg
        with self.tx() as c:
            require(c.execute("PRAGMA user_version").fetchone()[0]<=1,"newer database")
            c.execute("CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,body TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS events(task TEXT,at REAL,event TEXT,detail TEXT)")
            c.execute("CREATE TABLE IF NOT EXISTS notes(name TEXT PRIMARY KEY,body TEXT)")
            c.execute("PRAGMA user_version=1")

    @contextmanager
    def tx(self):
        c = sqlite3.connect(self.db)
        try:
            with c:
                c.execute("BEGIN IMMEDIATE")
                yield c
        finally:
            c.close()

    def get(self, c, key):
        row = c.execute("SELECT body FROM tasks WHERE id=?",(key,)).fetchone()
        require(row,"unknown task")
        return json.loads(row[0])

    def save(self,c,t,event,**detail):
        c.execute("INSERT INTO tasks VALUES (?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body",
                  (t["id"],json.dumps(t)))
        c.execute("INSERT INTO events VALUES (?,?,?,?)",
                  (t["id"],time.time(),event,json.dumps(dict(detail,revision=t["revision"]))))

    def create(self,plan,goal=""):
        t = dict(id=uid(),revision=uid(),state="ready",plan=validate(plan,self.cfg),goal=goal,
                 done=[],history=[],active={},approval=None,evidence={})
        with self.tx() as c:
            self.save(c,t,"requested")
        return t

    def binding(self,t,s):
        return digest([t["id"],t["revision"],t.get("nonce"),s,self.cfg])

    def control(self,key,action,value=None):
        with self.tx() as c:
            t = self.get(c,key)
            state = t["state"]
            if action=="stop" and state=="stopped":
                return t
            require(state not in ("completed","stopped"),"task closed")
            t["approval"] = None
            if action in ("pause","stop"):
                if action=="pause":
                    require(state not in ("uncertain","review","failed","question"),"resolve current state first")
                t["state"] = "paused" if action=="pause" else "stopped"
            elif action=="resume":
                require(not t.get("interactive"),"interactive session paused. Stop and start from fresh observations")
                require(state=="paused" and not t["active"])
                t["state"]="ready"
            elif action=="approve":
                require(state=="approval")
                step = batch(t,self.cfg)[0]
                require(value==self.binding(t,step)==t["challenge"],"stale approval")
                t["approval"]=value
                t["state"]="ready"
            elif action=="respond":
                require(state=="question" and value)
                s = batch(t,self.cfg)[0]
                t["done"].append(s["id"])
                t["evidence"][uid()] = dict(answer=value,step=s["id"],revision=t["revision"])
                t["state"]="ready"
            elif action=="resolve":
                require(state in ("uncertain","review") and value in ("confirmed","abandon"))
                if value=="confirmed":
                    require(not t.get("interactive"),"interactive effect must be verified in-session")
                    require(state=="review","unknown effect requires a new plan")
                    t["done"].append(t["pending"])
                    t["state"]="ready"
                else:
                    t["state"]="failed"
            elif action=="replan":
                require(not t.get("interactive"),"start a fresh interactive session")
                require(not t["active"] and state not in ("uncertain","review"))
                plan,goal,revision = value
                require(revision==t["revision"] and state in ("paused","failed","question","approval"))
                t["history"].append({k:t[k] for k in ("revision","plan","goal","done")})
                verified = {digest([s["kind"],s["args"]]) for h in t["history"]
                            for s in h["plan"] if s["id"] in h["done"] and not safe(s)
                            and s["kind"]!="ask"}
                require(not any(digest([s["kind"],s["args"]]) in verified
                                for s in validate(plan,self.cfg)), "already executed action")
                t.update(plan=plan,revision=uid(),done=[],goal=goal,state="ready")
            else:
                raise ValueError("unknown command")
            self.save(c,t,action,decision=value if action in ("approve","resolve") else None)
            return t

    @contextmanager
    def exclusive(self):
        with open(self.db.with_suffix(".lock"),"a") as lock:
            if os.name=="nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def run(self,key):
        with self.exclusive():
            deadline = time.monotonic()+self.cfg["seconds"]
            while True:
                with self.tx() as c:
                    t = self.get(c,key)
                    if t["active"]:
                        t.update(state="uncertain",approval=None,lost=t["active"],active={})
                        self.save(c,t,"uncertain")
                        return t
                    if t["state"]!="ready":
                        return t
                    validate(t["plan"],self.cfg)
                    todo = batch(t,self.cfg)
                    if not todo:
                        t["state"]="completed"
                    elif time.monotonic()>=deadline:
                        t["state"]="paused"
                        t["approval"]=None
                    elif todo[0]["kind"]=="ask":
                        t["state"]="question"
                    elif not safe(todo[0]) and t["approval"]!=self.binding(t,todo[0]):
                        t["nonce"] = uid()
                        t.update(state="approval",challenge=self.binding(t,todo[0]),approval=None)
                    if t["state"]!="ready":
                        self.save(c,t,t["state"])
                        return t
                    t.update(active={s["id"]:uid() for s in todo},approval=None)
                    self.save(c,t,"dispatched",operations=t["active"])
                cancel = threading.Event()
                with ThreadPoolExecutor(max_workers=len(todo)) as pool:
                    def checked(step):
                        with self.tx() as c:
                            if self.get(c,key)["state"]!="ready":
                                cancel.set()
                        return dispatch(step,self.cfg,cancel,self.db)
                    jobs = [pool.submit(checked,s) for s in todo]
                    while wait(jobs,timeout=.1).not_done:
                        with self.tx() as c:
                            if self.get(c,key)["state"]!="ready" or time.monotonic()>=deadline:
                                cancel.set()
                with self.tx() as c:
                    t = self.get(c,key)
                    for s,j in zip(todo,jobs):
                        op = t["active"].pop(s["id"])
                        try:
                            result = j.result()
                        except Exception as exc:
                            result = {"ok":False,"error":type(exc).__name__}
                        # No screenshot bytes in CLI output, notes or durable evidence.
                        if "screens" in result:
                            result["capture_count"] = len(result.pop("screens"))
                        oid = uid()
                        t["evidence"][oid] = dict(operation=op,step=s["id"],revision=t["revision"],
                                                  at=time.time(),result=result)
                        self.save(c,t,"observed",operation=op,observation=oid)
                        if t["state"] in ("paused","stopped") or cancel.is_set():
                            if not safe(s):
                                t["state"]="uncertain"
                            elif t["state"]=="ready":
                                t["state"]="paused"
                        elif not result.get("ok"):
                            t["state"]="failed" if safe(s) or s["kind"]=="note" else "uncertain"
                        elif safe(s) or s["kind"]=="note":
                            t["done"].append(s["id"])
                            self.save(c,t,"verified",operation=op,observation=oid)
                        else:
                            t.update(state="review",pending=s["id"])
                    self.save(c,t,t["state"])
