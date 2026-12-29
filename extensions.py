"""Trusted operator extensions. Call only after exact-action authorization."""
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import selectors
import subprocess
import tempfile
import threading
import time
import sys
from urllib.parse import urlsplit


def require(condition):
    if not condition:
        raise ValueError("invalid or disallowed operation")


def drain(process, cancel, deadline, limit=65536):
    """Bound both pipes together, including processes emitting no newlines."""
    data = {process.stdout: bytearray(), process.stderr: bytearray()}
    error = None
    try:
        with selectors.DefaultSelector() as sel:
            for stream in data:
                sel.register(stream, selectors.EVENT_READ)
            while sel.get_map() or process.poll() is None:
                if cancel.is_set() or time.monotonic() >= deadline:
                    error = "cancelled" if cancel.is_set() else "timeout"
                    break
                for key, _ in sel.select(.05):
                    chunk = os.read(key.fd, min(limit + 1, 8192))
                    if not chunk:
                        sel.unregister(key.fileobj)
                    data[key.fileobj].extend(chunk[:limit])
                    limit -= len(chunk)
                    if limit < 0:
                        error = "output limit"
                        break
                if error:
                    break
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        for stream in data:
            stream.close()
    result = dict(zip(("stdout", "stderr"), (x.decode(errors="replace") for x in data.values())))
    if error:
        result["error"] = error
    return dict(result, ok=error is None and process.returncode == 0, exit=process.returncode)


def terminal(args, config, cancel):
    image = config["image"]
    require(re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}", image))
    require(set(args) <= {"argv", "timeout", "env"})
    argv, timeout, env = args["argv"], args.get("timeout", 30), args.get("env", {})
    require(type(timeout) is int and timeout > 0 and isinstance(env, dict))
    require(isinstance(argv, list) and argv and all(isinstance(a, str) for a in argv))
    require(argv[0].startswith("/"))
    flags = []
    for key, value in env.items():
        require(re.fullmatch("[A-Za-z_][A-Za-z_0-9]*", key) and isinstance(value, str))
        flags.extend(["--env", f"{key}={value}"])
    socket = Path("/var/run/docker.sock") if sys.platform=="linux" else Path.home()/".docker/run/docker.sock"
    require(socket.is_socket())
    name = "vesq-" + secrets.token_hex(16)
    with tempfile.TemporaryDirectory() as directory:
        docker = ["docker", "--config", directory, "--host", "unix://" + str(socket)]
        options = dict(env={"PATH": os.defpath + ":/usr/local/bin:" + str(Path.home()/".docker/bin")},
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        volumes = subprocess.run(docker + ["image", "inspect", "--format",
                                 "{{json .Config.Volumes}}", image], timeout=5, **options)
        require(volumes.returncode == 0 and volumes.stdout.strip() in (b"null", b"{}"))
        command = docker + [
            "run", "--name", name, "--rm", "--pull=never", "--read-only",
            "--user=65534:65534", "--network=none", "--ipc=none", "--cap-drop=ALL",
            "--security-opt=no-new-privileges", "--cpus=1", "--memory=256m",
            "--pids-limit=64", "--log-driver=none", "--workdir=/work",
            "--tmpfs=/work:rw,noexec,nosuid,nodev,size=32m,mode=1777",
            *flags, "--entrypoint", argv[0], image, *argv[1:]]
        if cancel.is_set():
            return {"ok": False, "error": "cancelled"}
        process = subprocess.Popen(command, **options)
        try:
            return dict(drain(process, cancel, time.monotonic() + timeout), sandbox=name)
        finally:
            if process.returncode != 0:
                subprocess.run(docker + ["rm", "-f", name], timeout=5, **options)


VERSION = "2025-06-18"


def mcp(args, config, cancel):
    server = config["mcp"][args["server"]]
    allowed = server["tools"]
    require(isinstance(allowed, list) and all(isinstance(t, str) for t in allowed))
    call = args["op"] == "call"
    require(call or args["op"] == "list")
    require(set(args) <= ({"op", "server", "tool", "arguments"} if call else {"op", "server"}))
    if call:
        require(args["tool"] in allowed and isinstance(args.get("arguments", {}), dict))
    url = urlsplit(server["url"])
    require(url.hostname and not (url.username or url.password or url.query or url.fragment))
    require(url.scheme == "https" or (url.scheme == "http" and
            url.hostname in ("127.0.0.1", "::1")))
    transport = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    token = ""
    if "token_env" in server:
        require(url.scheme == "https")
        token = os.environ[server["token_env"]]
        require(token and token.isprintable())
        headers["Authorization"] = "Bearer " + token

    def rpc(method, params, ident=None):
        body = dict(jsonrpc="2.0", method=method, params=params)
        if ident is not None:
            body["id"] = ident
        connection = transport(url.hostname, url.port, timeout=10)
        try:
            require(not cancel.is_set())
            connection.request("POST", url.path or "/", json.dumps(body).encode(), headers)
            response = connection.getresponse()
            if ident is None:
                require(response.status == 202)
                return
            require(response.status == 200 and response.headers.get_content_type() == "application/json")
            if ident == 1 and (session := response.getheader("Mcp-Session-Id")):
                require(re.fullmatch(r"[!-~]{1,512}", session))
                headers["Mcp-Session-Id"] = session
            raw = response.read(1048577)
            require(len(raw) <= 1048576)
            packet = json.loads(raw)
            require(packet["jsonrpc"] == "2.0" and type(packet["id"]) is int
                    and packet["id"] == ident and "error" not in packet)
            result = packet["result"]
            require(isinstance(result, dict))
            for secret in (token, headers.get("Mcp-Session-Id")):
                if secret and json.dumps(secret)[1:-1] in json.dumps(result):
                    raise ValueError("sensitive response")
            return result
        finally:
            connection.close()

    hello = rpc("initialize", dict(protocolVersion=VERSION, capabilities={},
                clientInfo=dict(name="vesqaryn", version="0.1.0")), 1)
    require(hello["protocolVersion"] == VERSION and "tools" in hello["capabilities"])
    headers["MCP-Protocol-Version"] = VERSION
    rpc("notifications/initialized", {})
    if call:
        result = rpc("tools/call", dict(name=args["tool"], arguments=args.get("arguments", {})), 2)
        require(isinstance(result["content"], list))
        return {"ok": result.get("isError", False) is False, "result": result}
    result = rpc("tools/list", {}, 2)
    return {"ok": True, "tools": [t for t in result["tools"] if t["name"] in allowed],
            "more": bool(result.get("nextCursor"))}


def execute(kind: str, args: dict, config: dict, cancel: threading.Event) -> dict:
    if cancel.is_set():
        return {"ok": False, "error": "cancelled"}
    try:
        require(kind not in config.get("deny", []))
        if kind == "skill":
            skills = config.get("skills", {})
            if args == {"op": "list"}:
                return {"ok": True, "skills": sorted(skills)}
            require(set(args) == {"op", "name"} and args["op"] == "run")
            skill = skills[args["name"]]
            kind, args = skill["kind"], skill["args"]
        require(kind in ("terminal", "mcp") and kind not in config.get("deny", []))
        return (terminal if kind == "terminal" else mcp)(args, config, cancel)
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError,
            OSError, RecursionError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        return {"ok": False, "error": "extension rejected or unavailable", "reason": type(exc).__name__}
