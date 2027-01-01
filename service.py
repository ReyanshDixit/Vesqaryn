import argparse
import hmac
import http.server
import json
import os
import platform
import ssl
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from contracts import identifier
from journal import Journal, digest, uid
from planner import require, validate, _unique
from target import dispatch

LIMIT = 262144
TOOLS = {"browser", "desktop", "terminal"}
READ = {"roots", "windows", "find", "snapshot", "state", "preflight"}


def decode(raw):
    require(0 < len(raw) <= LIMIT, "invalid size")
    data = json.loads(raw, object_pairs_hook=_unique, parse_float=lambda _: require(False), parse_constant=lambda _: require(False))
    require(type(data) is dict, "invalid request")
    return data


class TargetService:
    def __init__(self, root, cfg):
        self.cfg = cfg
        self.store = Journal(root, cfg)
        self.owner = self.store.exclusive()
        self.owner.__enter__()
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.sessions = {}
        self.pending = {}
        self.results = {}
        self.running = {}
        self.closed = False
        self.ttl = cfg.get("lease_seconds", 120)
        self.caps = set(cfg.get("service_caps", [])) - set(cfg.get("deny", []))
        require(self.caps <= TOOLS and type(self.ttl) is int and 1 <= self.ttl <= 3600)
        with self.store.tx() as c:
            c.execute("CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, principal TEXT, session TEXT, request_hash TEXT, status TEXT, evidence TEXT)")
            c.execute("UPDATE operations SET status='uncertain' WHERE status='running'")
        self.shutdown = threading.Event()
        threading.Thread(target=self.watch, daemon=True).start()

    def watch(self):
        while not self.shutdown.wait(.25):
            with self.lock:
                self.expire()

    def expire(self):
        for sid, s in list(self.sessions.items()):
            if time.monotonic() - s["heartbeat"] >= self.ttl:
                self.drop(sid)

    def drop(self, sid):
        s = self.sessions.pop(sid)
        s["cancel"].set()
        for oid, (owner, event) in self.running.items():
            if owner == sid:
                event.set()
        for oid in s["ids"]:
            self.results.pop(oid, None)
        for k, item in list(self.pending.items()):
            if item[0] == sid:
                self.pending.pop(k)
        if s.get("ax"):
            s["ax"].invalidate()
        if s.get("shell"):
            s["shell"].close()

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self.shutdown.set()
            for sid in list(self.sessions):
                self.drop(sid)
        self.pool.shutdown(wait=True)
        self.owner.__exit__(None, None, None)

    def start(self, principal, caps):
        require(type(caps) is list and caps and set(caps) <= self.caps, "capability denied")
        require(not any(set(caps).intersection(s["caps"]) for s in self.sessions.values())
                and not self.running, "lease busy")
        sid = uid()
        self.sessions[sid] = dict(principal=principal, caps=caps, heartbeat=time.monotonic(),
                                  created=time.time(), epoch=0, state=None, ids=set(), cancel=threading.Event())
        return dict(session_id=sid, capabilities=caps, lease_seconds=self.ttl, epoch=0)

    def receipt(self, oid, principal):
        with self.store.tx() as c:
            row = c.execute("SELECT session,request_hash,status,evidence FROM operations WHERE id=? AND principal=?",
                            (oid, principal)).fetchone()
        if row:
            sid, fingerprint, status, evidence = row
            result = dict(operation_id=oid,status=status,evidence=evidence)
            if oid in self.results and sid in self.sessions and self.sessions[sid]["epoch"] == self.results[oid][0]:
                result["result"] = self.results[oid][1]
            return fingerprint, result
        return None

    def call(self, principal, path, body, operator=False):
        with self.lock:
            require(not self.closed and principal and type(path) is str and type(body) is dict)
            self.expire()
            if path == "/reconcile":
                require(operator and body.get("decision")=="abandon" and body.get("inspected") is True)
                oid = identifier(body["operation_id"])
                with self.store.tx() as c:
                    match = c.execute("UPDATE operations SET status='abandoned' WHERE id=? AND principal=? AND status='uncertain'", (oid,principal))
                    require(match.rowcount==1, "expected uncertain operation")
                self.results.pop(oid,None)
                return dict(status="abandoned",operation_id=oid)
            if path == "/health":
                permissions = {"status":"disabled"}
                if "desktop" in self.caps:
                    from accessibility import Accessibility
                    permissions = Accessibility(self.cfg).call("preflight",{},threading.Event())
                return dict(platform=platform.system(), architecture=platform.machine(),
                            capabilities=sorted(self.caps), controllers={x:1 for x in TOOLS},
                            permissions=permissions, sessions=len(self.sessions))
            if path.startswith("/operation/"):
                oid = identifier(path[11:])
                record = self.receipt(oid, principal)
                require(record, "unknown operation")
                return record[1]
            if path == "/session/initiate":
                return self.start(principal, body["capabilities"])
            sid = identifier(body["session_id"])
            s = self.sessions.get(sid)
            require(s and s["principal"] == principal, "lease expired")
            if path == "/session/heartbeat":
                s["heartbeat"] = time.monotonic()
                return dict(epoch=s["epoch"])
            if path == "/session/stop":
                self.pending.pop(sid,None)
                s["epoch"] += 1
                s["state"] = None
                for owner,signal in self.running.values():
                    if owner==sid:
                        signal.set()
                return dict(stopped=True,epoch=s["epoch"])
            if path == "/session/cleanup":
                require(not s.get("tab") or s.get("blocked"),"approve browser close first")
                self.drop(sid)
                return dict(closed=True)
            oid = identifier(body["operation_id"])
            if path == "/cancel":
                pending = self.pending.get(sid)
                if pending and pending[3] == oid:
                    del self.pending[sid]
                    return dict(cancelled=True)
                require(oid in self.running and self.running[oid][0] == sid)
                self.running[oid][1].set()
                return dict(cancelling=True)
            require(self.store.snapshot==self.store.config_digest(),"config changed")
            require(set(body) <= {"operation_id","session_id","revision","step","args","epoch","nonce"})
            revision = identifier(body["revision"])
            step = identifier(body["step"])
            args = body["args"]
            require(type(args) is dict and type(body["epoch"]) is int)
            fingerprint = digest([principal,path,{k:v for k,v in body.items() if k!="nonce"},self.cfg])
            prior = self.receipt(oid, principal)
            if prior:
                require(prior[0] == fingerprint, "operation conflict")
                return prior[1]
            require(s["epoch"] == body["epoch"] and not s.get("blocked"), "stale epoch or unresolved effect")
            family, op = path.strip("/").split("/")
            kind = {"command":"terminal","accessibility":"desktop","browser":"browser"}[family]
            require(kind in s["caps"] and kind not in self.cfg.get("deny",[]))
            require(not any(owner==sid for owner,_ in self.running.values()), "session busy")
            require("op" not in args)
            if kind == "terminal":
                require(op in ("execute","execute-async"))
                args = {"timeout":min(30,self.cfg["seconds"]),**args}
                validate([dict(id=step,kind=kind,args=dict(args,op="run"),after=[])],self.cfg)
            elif kind == "browser":
                require(op in ("open","state","click","fill","select","scroll","navigate","close"))
                if op == "open":
                    require(not s.get("tab"))
                else:
                    require(s.get("tab") and s["tab"] == args["tab"])
                    if op != "state":
                        require(s["state"] and args["observation"] == s["state"] and
                                time.monotonic()<s.get("valid_until",0),"stale observation")
                validate([dict(id=step,kind=kind,args=dict(args,op="observe" if op=="state" else op),after=[])],self.cfg)
            else:
                require(op in {"roots","windows","find","snapshot","preflight","press","move","click","set_value","focus","select","scroll","drag","key","type_text"})
                if op not in READ:
                    require(s["state"] and args.get("state_id")==s["state"],"stale observation")
            if op not in READ:
                with self.store.tx() as c:
                    require(not c.execute("SELECT 1 FROM operations WHERE status='uncertain' LIMIT 1").fetchone(),
                            "inspect unresolved operation first")
                require(self.cfg.get("disposable_target") is True)
                if "nonce" not in body:
                    nonce = uid()
                    self.pending[sid] = (sid, fingerprint, nonce, oid)
                    return dict(status="approval",nonce=nonce,binding=fingerprint,epoch=s["epoch"])
                require(operator, "operator approval required")
                require(self.pending.pop(sid,None)==(sid,fingerprint,body["nonce"],oid), "approval mismatch")
            self.pending.pop(sid,None)
            with self.store.tx() as c:
                c.execute("INSERT INTO operations VALUES(?,?,?,?,?,NULL)",(oid,principal,sid,fingerprint,"running"))
            for previous in s["ids"]:
                self.results.pop(previous,None)
            s["ids"] = {oid}
            s["epoch"] += 1
            s["state"] = None
            cancel = threading.Event()
            self.running[oid] = (sid,cancel)
            future = self.pool.submit(self.execute,sid,s,oid,kind,op,args,cancel)
            if op=="execute-async":
                return dict(operation_id=oid,status="running")
        return future.result()

    def execute(self,sid,s,oid,kind,op,args,cancel):
        try:
            require(not cancel.is_set() and self.store.snapshot==self.store.config_digest())
            if kind=="terminal":
                from terminal_session import TerminalSession
                if "shell" not in s:
                    s["shell"] = TerminalSession(self.cfg)
                data = s["shell"].execute(dict(args,op="run"),cancel)
            elif kind=="desktop":
                from accessibility import Accessibility
                if "ax" not in s:
                    s["ax"] = Accessibility(self.cfg)
                data = s["ax"].call(op,args,cancel)
            else:
                action = dict(args,op="observe" if op=="state" else op)
                data = dispatch(dict(id="action",kind=kind,args=action,after=[]),self.cfg,cancel,None,oid)
            require(type(data) is dict and len(json.dumps(data))<=1048576)
        except Exception:
            data = dict(ok=False,error="controller failure")
        with self.lock:
            lost = cancel.is_set() or sid not in self.sessions
            if not lost and kind=="browser" and data.get("ok") and op!="open":
                if data.get("session")!=s.get("browser_id") or data.get("tab")!=s.get("tab"):
                    data = dict(ok=False,error="browser_identity_changed")
            finished = data.get("ok") is True or (kind=="terminal" and type(data.get("return_code")) is int)
            status = "completed" if finished and not lost else "failed" if op in READ else "uncertain"
            if status=="uncertain":
                s["blocked"] = True
            if status=="completed":
                if kind=="browser":
                    s["tab"] = None if op=="close" else data.get("tab")
                    s["browser_id"] = data.get("session")
                    s["valid_until"] = time.monotonic()+30
                    s["state"] = data.get("observation")
                if kind=="desktop":
                    s["state"] = data.get("state_id")
            evidence = digest(data)
            with self.store.tx() as c:
                c.execute("UPDATE operations SET status=?,evidence=? WHERE id=?",(status,evidence,oid))
            self.running.pop(oid)
            if not lost:
                self.results[oid]=(s["epoch"],data)
            elif s.get("shell"):
                s["shell"].close()
            return self.receipt(oid,s["principal"])[1]


def admit(actual, expected):
    return isinstance(actual,str) and isinstance(expected,str) and len(expected)>=32 and actual.isascii() and hmac.compare_digest(actual,expected)


def handle(target, path, body, approved):
    try:
        return 200,target.call("operator",path,body,approved)
    except (ValueError,KeyError,TypeError,IndexError,OverflowError,RecursionError):
        return 400,{"error":"invalid, denied or stale request"}


def server(target, address, cert, key, token, approval, *, bind_and_activate=True):
    require(address[0]=="127.0.0.1" and token!=approval and admit(token,token) and admit(approval,approval))
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert,key)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_GET(self):
            self.respond(False)

        def do_POST(self):
            self.respond(True)

        def respond(self,post):
            status, data = 401,dict(error="unauthorized")
            if admit(self.headers.get("Authorization",""),"Bearer "+token):
                try:
                    require(not self.headers.get("Transfer-Encoding"))
                    require(post or self.path in ("/health","/accessibility/roots","/accessibility/windows") or self.path.startswith("/operation/"))
                    if post:
                        require(len(self.headers.get_all("Content-Length",[]))==1)
                        size = int(self.headers["Content-Length"])
                        require(0<size<=LIMIT)
                        raw=self.rfile.read(size)
                        require(len(raw)==size)
                        body=decode(raw)
                    elif self.path.startswith("/accessibility/"):
                        body=dict(session_id=self.headers["X-Session"],operation_id=self.headers["X-Operation"],
                                  step=self.headers["X-Step"],revision=self.headers["X-Revision"],
                                  epoch=int(self.headers["X-Epoch"]),args={})
                    else:
                        body={}
                    status,data=handle(target,self.path,body,admit(self.headers.get("X-Operator",""),approval))
                except (ValueError,TypeError,RecursionError):
                    status,data=400,dict(error="invalid payload")
            payload=json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    class Listener(http.server.ThreadingHTTPServer):
        def get_request(self):
            conn,client=super().get_request()
            conn.settimeout(8)
            return tls.wrap_socket(conn,server_side=True,do_handshake_on_connect=False),client

    Listener.tls_context = tls
    return Listener(address, Handler, bind_and_activate=bind_and_activate)


def serve_pipe(target, reader, writer, ticket, approval):
    require(ticket!=approval and admit(approval,approval))
    if not admit(reader.readline(130).strip().decode("ascii"),ticket):
        raise PermissionError
    while raw := reader.readline(LIMIT+1):
        if len(raw)>LIMIT or not raw.endswith(b"\n"):
            raise ValueError("framing")
        try:
            msg=decode(raw)
            status,data=handle(target,msg["path"],msg["body"],admit(msg.get("operator",""),approval))
        except (ValueError,TypeError,KeyError,RecursionError):
            status,data=400,dict(error="invalid request")
        writer.write(json.dumps(dict(status=status,body=data)).encode()+b"\n")
        writer.flush()


if __name__=="__main__":
    from v import HOME,settings
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("--bind",choices=["127.0.0.1"])
    p.add_argument("--port",type=int)
    p.add_argument("--cert")
    p.add_argument("--key")
    a=p.parse_args()
    token=os.environ.pop("VESQ_TICKET","")
    approval=os.environ.pop("VESQ_OPERATOR","")
    service=TargetService(HOME,settings())
    try:
        if a.bind:
            require(a.cert and a.key and a.port)
            with server(service,(a.bind,a.port),a.cert,a.key,token,approval) as daemon:
                daemon.serve_forever()
        else:
            require(not (a.cert or a.key or a.port) and not sys.stdin.isatty())
            serve_pipe(service,sys.stdin.buffer,sys.stdout.buffer,token,approval)
    finally:
        service.close()
