import os
import re
import secrets
import selectors
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from extensions import require


LIMIT = 65536
ENV = {"LANG", "LC_ALL", "TERM", "TZ"}
SHELL = 'read -r init < /proc/1/comm || exit 121; case "$init" in docker-init|tini|tini-static) :;; *) exit 121;; esac; [ "$PPID" = 1 ] || exit 121; while IFS= read -r vesq_line; do eval "$vesq_line"; done'
WATCH = """
import os, subprocess, sys, time
os.read(0,1)
if os.getppid()!=int(sys.argv[1]):
    for _ in range(3):
        if subprocess.run(sys.argv[2:],stdin=subprocess.DEVNULL,timeout=8).returncode==0:
            break
        time.sleep(1)
"""


def command(args, cfg, nonce):
    require(isinstance(args, dict) and set(args) <= {"op","argv","env","timeout"})
    require(args.get("op") == "run" and "terminal" not in cfg.get("deny", []))
    argv = args.get("argv")
    require(type(argv) is list and 0 < len(argv) <= 256 and
            all(type(v) is str and v.isprintable() for v in argv))
    require(argv[0].startswith("/") and sum(len(v.encode()) for v in argv) <= 16384)
    timeout = args.get("timeout", min(30,cfg["seconds"]))
    require(type(timeout) is int and 0 < timeout <= cfg["seconds"])
    exports = args.get("env",{})
    require(type(exports) is dict and exports.keys() <= ENV.intersection(cfg.get("terminal_env",ENV)))
    prefix = ""
    for key,value in sorted(exports.items()):
        require(type(value) is str and re.fullmatch(r"[a-zA-Z0-9_+./:-]{1,80}",value))
        prefix += "export " + key + "=" + shlex.quote(value) + "; "
    if argv[0] == "/bin/cd":
        require(len(argv) == 2 and re.fullmatch(r"/work(?:/[a-zA-Z0-9_.-]+)*",argv[1])
                and not any(x in (".","..") for x in argv[1].split("/")))
        action = 'p=$(cd -P ' + shlex.quote(argv[1]) + ' && pwd -P) && case "$p" in /work|/work/*) cd -P "$p";; *) false;; esac'
    else:
        action = "(exec " + shlex.join(argv) + ") </dev/null"
    footer = (
        '; vesq_rc=$?; vesq_left=50; '
        'while :; do vesq_busy=0; '
        'for f in /proc/[0-9]*; do case "$f" in /proc/1|/proc/$$) continue;; esac; '
        'if test -d "$f"; then vesq_busy=1; kill -9 "${f##*/}" 2>/dev/null || :; fi; done; '
        'test "$vesq_busy" = 1 || break; vesq_left=$((vesq_left-1)); '
        'test "$vesq_left" -gt 0 || exit 123; /bin/sleep 0.02; done; '
        'printf "\\036' + nonce + ':%s:%s:%s\\037" "$vesq_rc" "$$" "$PWD"; '
        'printf "\\036' + nonce + '\\037" >&2\n'
    )
    return (prefix + action + footer).encode(),timeout


def parse_packet(out, err, nonce):
    tag = b"\x1e" + nonce.encode()
    if not err.endswith(tag+b"\x1f") or not out.endswith(b"\x1f") or tag not in out:
        return None
    data, meta = out[:-1].rsplit(tag,1)
    fields = meta.split(b":",3)
    require(len(fields)==4 and fields[0]==b"" and fields[1].isdigit()
            and int(fields[1])<=255 and fields[2].isdigit() and int(fields[2])>0)
    cwd = fields[3].decode()
    require(cwd.isprintable() and (cwd=="/work" or cwd.startswith("/work/")))
    return data, err[:-len(tag)-1], int(fields[1]), cwd


def result(stdout=b"", stderr=b"", code=None, cwd=None, reason=None):
    output = stdout[:LIMIT]
    error = stderr[:LIMIT-len(output)]
    cut = len(stdout)+len(stderr)>LIMIT or reason=="output limit"
    ok = reason is None and code==0
    return dict(ok=ok, success=ok, output=output.decode(errors="replace"),
                error=reason or error.decode(errors="replace"),return_code=code,
                working_directory=cwd,truncated=cut)


class TerminalSession:
    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.process = self.watch = self.tmp = None
        self.name = "vesq-" + secrets.token_hex(16)
        self.docker = None

    def _start(self):
        image = self.cfg.get("image")
        require(type(image) is str and re.fullmatch(r"[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}",image))
        require(sys.platform in ("darwin","linux"))
        sock = Path("/var/run/docker.sock") if sys.platform=="linux" else Path.home()/".docker/run/docker.sock"
        require(sock.is_socket())
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {"PATH":os.defpath+":/usr/local/bin:"+str(Path.home()/".docker/bin")}
        self.docker = ["docker","--config",self.tmp.name,"--host","unix://"+str(sock)]
        volumes = subprocess.run(self.docker+["image","inspect","--format","{{json .Config.Volumes}}",image],
                                 stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                 timeout=5,env=self.env)
        require(volumes.returncode==0 and volumes.stdout.strip() in (b"null",b"{}"))
        self.watch = subprocess.Popen([sys.executable,"-I","-c",WATCH,str(os.getpid()),*self.docker,
                                       "rm","-f",self.name],stdin=subprocess.PIPE,env=self.env,
                                      stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
        cmd = self.docker + [
            "run","--init","--name",self.name,"--rm","-i","--pull=never","--read-only",
            "--user=65534:65534","--network=none","--ipc=none","--cap-drop=ALL",
            "--security-opt=no-new-privileges","--cpus=1","--memory=256m",
            "--pids-limit=64","--log-driver=none","--workdir=/work",
            "--tmpfs=/work:rw,noexec,nosuid,nodev,size=32m,mode=1777",
            "--entrypoint","/bin/sh",image,"-c",SHELL]
        self.process = subprocess.Popen(cmd,env=self.env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE,start_new_session=True,bufsize=0)

    def _shutdown(self):
        self.closed.set()
        proc = self.process
        self.process = None
        if proc:
            proc.stdin.close()
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.wait()
            proc.stdout.close()
            proc.stderr.close()
        if self.watch:
            try:
                subprocess.run(self.docker+["rm","-f",self.name],env=self.env,timeout=8,
                               stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            finally:
                self.watch.stdin.close()
                self.watch.wait(timeout=10)
                self.watch = None
        if self.tmp:
            self.tmp.cleanup()
            self.tmp = None

    def close(self):
        self.closed.set()
        with self.lock:
            self._shutdown()

    def execute(self, args, cancel):
        nonce = secrets.token_hex(24)
        script, timeout = command(args,self.cfg,nonce)
        deadline = time.monotonic()+timeout
        while not self.lock.acquire(timeout=.05):
            if cancel.is_set() or self.closed.is_set():
                return result(reason="cancelled")
            if time.monotonic()>=deadline:
                return result(reason="queue timeout")
        try:
            if self.closed.is_set() or cancel.is_set():
                return result(reason="cancelled")
            if self.process is None:
                self._start()
            return self._command(script, nonce, deadline, cancel)
        except (OSError, ValueError, subprocess.SubprocessError):
            self._shutdown()
            return result(reason="terminal unavailable or uncertain")
        finally:
            self.lock.release()

    def _command(self, script, nonce, deadline, cancel):
        proc = self.process
        streams = [bytearray(),bytearray()]
        with selectors.DefaultSelector() as poll:
            for i,pipe in enumerate([proc.stdout,proc.stderr,proc.stdin]):
                os.set_blocking(pipe.fileno(),False)
                poll.register(pipe, selectors.EVENT_WRITE if i==2 else selectors.EVENT_READ, i)
            while True:
                if cancel.is_set() or self.closed.is_set():
                    reason = "cancelled"
                    break
                if time.monotonic()>=deadline:
                    reason = "timeout"
                    break
                if proc.poll() is not None or self.watch.poll() is not None:
                    raise BrokenPipeError
                for event,_ in poll.select(.05):
                    if event.data == 2:
                        if cancel.is_set() or self.closed.is_set() or time.monotonic()>=deadline:
                            continue
                        script = script[os.write(event.fd,script):]
                        if not script:
                            poll.unregister(event.fileobj)
                    else:
                        data = os.read(event.fd,8192)
                        if not data:
                            raise BrokenPipeError
                        streams[event.data].extend(data)
                packet = parse_packet(*streams,nonce)
                if packet and not cancel.is_set() and not self.closed.is_set() and time.monotonic()<deadline:
                    reply = result(*packet)
                    reply["shell_id"] = self.name
                    return reply
                if sum(map(len,streams)) > LIMIT+8192:
                    reason = "output limit"
                    break
        self._shutdown()
        return result(*streams,reason=reason)
