"""One operation per private inherited Unix socket. No public listener or persistent token."""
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

LIMIT = 2**22


def receive(sock):
    buf = bytearray()
    while len(buf)<=LIMIT:
        chunk = sock.recv(65536)
        if not chunk:
            return json.loads(buf)
        buf.extend(chunk)
    raise ValueError("message too large")


def serve(sock, ticket, cancel=None):
    try:
        msg = receive(sock)
        if not ticket or not hmac.compare_digest(msg["ticket"],ticket):
            result = {"ok":False,"error":"unauthorized"}
        elif msg["version"]!=1:
            result = {"ok":False,"error":"version"}
        else:
            step, = validate([dict(msg["step"],after=[])],msg["cfg"])
            if step["kind"] not in ("browser","desktop","terminal","mcp","skill"):
                raise ValueError
            result = local(step,msg["cfg"],cancel or threading.Event(),None)
    except Exception as exc:
        result = {"ok":False,"error":type(exc).__name__}
    raw = json.dumps(result).encode()
    sock.sendall(raw if len(raw)<=LIMIT else b'{"ok":false,"error":"response too large"}')


def request(step,cfg,cancel):
    ticket = secrets.token_hex(32)
    env = {"PATH":"/usr/local/bin:/usr/bin:/bin","HOME":os.environ["HOME"]}
    scoped = {k:cfg[k] for k in ("disposable_target","deny","steps","seconds","cdp","skills","image","mcp") if k in cfg}
    item = cfg.get("skills",{}).get(step["args"].get("name"),{}) if step["kind"]=="skill" else step
    if item.get("kind")=="mcp":
        server = cfg["mcp"][item["args"]["server"]]
        if name := server.get("token_env"):
            env[name] = os.environ[name]
    raw = json.dumps(dict(version=1,ticket=ticket,step=step,cfg=scoped)).encode()
    if len(raw)>LIMIT or cancel.is_set():
        raise ValueError("request refused")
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
    with socket.socket(fileno=int(sys.argv[1])) as client:
        client.settimeout(10)
        cancelled = threading.Event()
        signal.signal(signal.SIGTERM,lambda *_: cancelled.set())
        serve(client,sys.stdin.read(65),cancelled)
