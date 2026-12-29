"""One operation per inherited socket on POSIX or anonymous stdio pipes on Windows."""
import hmac
import json
import os
import secrets
import socket
import signal
import subprocess
import sys
import threading
import time

from planner import validate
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
        elif msg["version"]!=1:
            result = {"ok":False,"error":"version"}
        else:
            step, = validate([dict(msg["step"],after=[])],msg["cfg"])
            if step["kind"] not in ("browser","desktop","terminal","mcp","skill","launch"):
                raise ValueError
            result = local(step,msg["cfg"],cancel or threading.Event(),None)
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


def request(step,cfg,cancel):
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
    scoped = {k:cfg[k] for k in ("apps","disposable_target","deny","steps","seconds","cdp","skills","image","mcp") if k in cfg}
    item = cfg.get("skills",{}).get(step["args"].get("name"),{}) if step["kind"]=="skill" else step
    if item.get("kind")=="mcp":
        server = cfg["mcp"][item["args"]["server"]]
        if name := server.get("token_env"):
            env[name] = os.environ[name]
    raw = json.dumps(dict(version=1,ticket=ticket,step=step,cfg=scoped)).encode()
    if len(raw)>REQUEST_LIMIT or cancel.is_set():
        raise ValueError("request refused")
    if os.name=="nt":
        return pipe_request(raw,ticket,env,cancel,cfg["seconds"])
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
                        return reply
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
