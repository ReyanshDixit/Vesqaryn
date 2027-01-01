"""Trusted operator extensions. Call only after exact-action authorization."""
import http.client
from mcp_transport import mcp, VERSION
import os
from pathlib import Path
from contextlib import contextmanager
import re
import secrets
import selectors
import subprocess
import tempfile
import threading
import time
import sys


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
    with isolated(image, argv, flags) as (docker, command, options, name):
        if cancel.is_set():
            return {"ok": False, "error": "cancelled"}
        process = subprocess.Popen(command, **options)
        try:
            return dict(drain(process, cancel, time.monotonic() + timeout), sandbox=name)
        finally:
            if process.returncode != 0:
                subprocess.run(docker + ["rm", "-f", name], timeout=5, **options)


@contextmanager
def isolated(image, argv, flags):
    require(re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}", image))
    require(isinstance(argv,list) and argv and all(isinstance(a,str) for a in argv))
    require(argv[0].startswith("/"))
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
        yield docker, command, options, name


@contextmanager
def stdio(server, guard):
    require(sys.platform in ("darwin","linux"))
    with isolated(server["image"], server["argv"], ["-i"]) as (docker, command, options, name):
        guard()
        params = dict(options, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        with subprocess.Popen(command, **params) as proc:
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    proc.kill()
                subprocess.run(docker + ["rm", "-f", name], timeout=5, **options)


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
    except InterruptedError:
        return {"ok":False,"error":"cancelled"}
    except TimeoutError:
        return {"ok":False,"error":"timeout"}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError,
            OSError, RecursionError, subprocess.SubprocessError, http.client.HTTPException) as exc:
        return {"ok": False, "error": "extension rejected or unavailable", "reason": type(exc).__name__}
