"""One operation per inherited socket on POSIX or anonymous stdio pipes on Windows."""
import hmac
import re
import json
import os
import secrets
import socket
import signal
import subprocess
import sys
import threading
import time

from contracts import Request, Fault, check_request, identifier, reply, unpack
from target import local

REQUEST_LIMIT = 4 * 1024 * 1024
LIMIT = 16 * 1024 * 1024


def receive(sock, limit=LIMIT):
    buf = bytearray()
    while len(buf)<=limit:
        chunk = sock.recv(65536)
        if not chunk:
            return json.loads(buf)
        buf.extend(chunk)
    raise ValueError("message too large")


def answer(raw, ticket, cancel=None):
    try:
        msg = json.loads(raw)
        if not ticket or not hmac.compare_digest(msg["ticket"],ticket):
            result = {"ok":False,"error":"unauthorized"}
        elif type(msg["version"]) is not int or msg["version"]!=1:
            result = {"ok":False,"error":"version"}
        elif "operation_id" in msg:
            op = identifier(msg["operation_id"])
            fault = Fault.INVALID
            try:
                step = check_request(msg)
                fault = Fault.TARGET
                data = local(step,msg["cfg"],cancel or threading.Event(),None)
                if data.get("error")=="cancelled":
                    fault = Fault.CANCELLED
                elif data.get("error")=="timeout":
                    fault = Fault.TIMEOUT
                result = reply(op,data,fault)
            except Exception as exc:
                for kind, code in ((TimeoutError, Fault.TIMEOUT),
                                   (InterruptedError, Fault.CANCELLED),
                                   (PermissionError, Fault.DENIED)):
                    if isinstance(exc,kind):
                        fault = code
                result = reply(op,{"ok":False,"error":fault.value},fault)
            raw = json.dumps(result,allow_nan=False).encode()
            if len(raw)>LIMIT:
                return json.dumps(reply(op,{"ok":False,"error":"response too large"},Fault.SIZE)).encode()
            return raw
        elif msg["step"]["kind"]=="skill" and msg["step"]["args"]=={"op":"list"}:
            # Legacy v1 discovery only. Never execute mutations without correlation.
            result = local(msg["step"],msg["cfg"],cancel or threading.Event(),None)
        else:
            result = {"ok":False,"error":"operation ID required"}
    except Exception as exc:
        result = {"ok":False,"error":type(exc).__name__}
    raw = json.dumps(result).encode()
    return raw if len(raw)<=LIMIT else b'{"ok":false,"error":"response too large"}'


def serve(sock, ticket, cancel=None):
    try:
        msg = receive(sock, REQUEST_LIMIT)
    except (ValueError, RecursionError):
        sock.sendall(b'{"ok":false,"error":"invalid request"}')
        return
    sock.sendall(answer(json.dumps(msg),ticket,cancel))


def pipe_request(raw, ticket, env, cancel, seconds):
    # Only the parent has the write end. Neither the key nor the payload is on argv.
    deadline = time.monotonic()+seconds
    data = ticket.encode()+raw
    with subprocess.Popen([sys.executable,__file__,"pipe"], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            while not cancel.is_set() and time.monotonic()<deadline:
                try:
                    body,_ = proc.communicate(data,timeout=.1)
                    if proc.returncode or len(body)>LIMIT:
                        raise ValueError("target response rejected")
                    return json.loads(body)
                except subprocess.TimeoutExpired:
                    data = None
            raise TimeoutError
        finally:
            if proc.poll() is None:
                try:
                    if os.name=="nt":
                        exe = os.path.join(os.environ["SystemRoot"],"System32","taskkill.exe")
                        subprocess.run([exe,"/T","/F","/PID",str(proc.pid)], timeout=4,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                finally:
                    if proc.poll() is None:
                        proc.kill()


def request(step,cfg,cancel,operation_id=None):
    op = identifier(secrets.token_hex(16) if operation_id is None else operation_id)
    ticket = secrets.token_hex(32)
    if os.name=="nt":
        env = {k:os.environ[k] for k in ("SystemRoot","USERPROFILE","TEMP","TMP","PATH")
               if k in os.environ}
    else:
        env = {"PATH":"/usr/local/bin:/usr/bin:/bin","HOME":os.environ["HOME"]}
        if step["kind"] in ("desktop","launch"):
            for key in ("DISPLAY","XAUTHORITY","XDG_SESSION_TYPE","XDG_SESSION_ID",
                        "XDG_RUNTIME_DIR","DBUS_SESSION_BUS_ADDRESS"):
                if key in os.environ:
                    env[key] = os.environ[key]
    scoped = {k:cfg[k] for k in ("disposable_target","deny","steps","seconds") if k in cfg}
    kind,args = step["kind"],step["args"]
    if kind=="browser":
        scoped["cdp"] = cfg.get("cdp","")
    if kind=="launch":
        name = args["name"]
        scoped["apps"] = {name:cfg["apps"][name]}
    if kind=="skill":
        skills = cfg.get("skills",{})
        if args.get("op")=="list":
            scoped["skills"] = dict.fromkeys(skills)
        else:
            name = args["name"]
            skill = skills[name]
            scoped["skills"] = {name:skill}
            kind,args = skill["kind"],skill["args"]
    if kind=="terminal" and "image" in cfg:
        scoped["image"] = cfg["image"]
    if kind=="mcp":
        alias = args["server"]
        server = cfg["mcp"][alias]
        scoped["mcp"] = {alias:server}
        if name := server.get("token_env"):
            reserved = {"NVIDIA_API_KEY","OPENAI_API_KEY"}
            reserved.update(p["key_env"].upper() for p in cfg.get("models",{}).values()
                            if p.get("key_env"))
            if (not re.fullmatch("MCP_[A-Z0-9_]{1,80}",name) or name in reserved or
                    sum(str(entry.get("token_env","")).upper()==name for entry in cfg["mcp"].values())!=1):
                raise ValueError("reserved credential name")
            # Remap to a fixed child variable. Never let config set arbitrary child env.
            if server.get("token_url") != server.get("url") or not server.get("url","").startswith("https://"):
                raise ValueError("unbound MCP credential")
            env["VESQ_MCP_TOKEN"] = os.environ[name]
            scoped["mcp"][alias] = dict(server,token_env="VESQ_MCP_TOKEN")
    packet = Request(version=1,ticket=ticket,operation_id=op,step=dict(step,after=[]),cfg=scoped)
    raw = json.dumps(packet,allow_nan=False).encode()
    if len(raw)>REQUEST_LIMIT or cancel.is_set():
        raise ValueError("request refused")
    if os.name=="nt":
        return unpack(pipe_request(raw,ticket,env,cancel,cfg["seconds"]),op)
    parent,child = socket.socketpair()
    finished = False
    with parent,child,subprocess.Popen([sys.executable,__file__,str(child.fileno())],
            start_new_session=True,pass_fds=(child.fileno(),),stdin=subprocess.PIPE,env=env,
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as proc:
        child.close()
        try:
            proc.stdin.write(ticket.encode())
            proc.stdin.close()
            parent.settimeout(cfg["seconds"])
            parent.sendall(raw)
            parent.shutdown(socket.SHUT_WR)
            deadline = time.monotonic()+cfg["seconds"]
            buf = bytearray()
            parent.settimeout(.1)
            while not cancel.is_set() and time.monotonic()<deadline and len(buf)<=LIMIT:
                try:
                    chunk = parent.recv(65536)
                    if not chunk:
                        reply = json.loads(buf)
                        finished = True
                        return unpack(reply,op)
                    buf.extend(chunk)
                except socket.timeout:
                    continue
            raise TimeoutError
        finally:
            if not finished:
                # Let the Docker runner remove its named container first.
                try:
                    proc.terminate()
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    pass
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass


if __name__=="__main__":
    if sys.argv[1]=="pipe":
        ticket = sys.stdin.buffer.read(64).decode("ascii")
        raw = sys.stdin.buffer.read(REQUEST_LIMIT+1)
        if len(ticket)!=64 or len(raw)>REQUEST_LIMIT:
            sys.exit(2)
        sys.stdout.buffer.write(answer(raw,ticket))
        sys.exit(0)
    with socket.socket(fileno=int(sys.argv[1])) as client:
        client.settimeout(10)
        cancelled = threading.Event()
        signal.signal(signal.SIGTERM,lambda *_: cancelled.set())
        serve(client,sys.stdin.read(65),cancelled)
