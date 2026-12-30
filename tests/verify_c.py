"""Explicit NVIDIA probe. VESQ_VERIFY=C sh check.sh can consume provider credits."""
import contextlib
import datetime
import http.client
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

import live
import model_router
import v

BASE = "https://integrate.api.nvidia.com/v1"
MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
NAME = "NVIDIA_API_KEY"


def credential(account):
    """Read only a matching noninteractive Vault entry or the permitted environment."""
    status = "not macOS"
    if sys.platform == "darwin":
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            vault = Path("native/Voice.swift").read_text().split("struct Update:")[0]
            (root/"Vault.swift").write_text(vault)
            (root/"main.swift").write_text(Path("tests/verify_c.swift").read_text())
            env = dict(PATH="/usr/bin:/bin", HOME=os.environ["HOME"],
                       CLANG_MODULE_CACHE_PATH=os.path.join(os.getenv("TMPDIR","/tmp"),
                                                            f"vesqaryn-swift-{os.getuid()}"))
            flags = dict(env=env, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, timeout=90)
            build = subprocess.run(["/usr/bin/swiftc",str(root/"Vault.swift"),str(root/"main.swift"),
                                    "-o",str(root/"lookup")], **flags)
            status = "lookup unavailable"
            if not build.returncode:
                r,w = os.pipe()
                with os.fdopen(r,"rb") as reader, os.fdopen(w,"wb") as writer:
                    run = subprocess.run([str(root/"lookup"),account,str(w)], pass_fds=(w,), **flags)
                    writer.close()
                    if run.returncode == 0:
                        return reader.read(), "Live Keychain", "read"
                    status = {2:"item missing",3:"denied or unavailable"}.get(run.returncode,status)
    key = os.environ.get(NAME,"").strip().encode()
    return key, "allowlisted environment" if key else "none", status


def detected(data, key):
    # Scan every contiguous 8-byte fragment in addition to obvious authorization markers.
    return (b"nvapi-" in data.lower() or b"bearer " in data.lower() or
            any(key[i:i+8] in data for i in range(len(key)-7)))


class ProviderAcceptance(unittest.TestCase):
    def test_pinned_provider_no_leak(self):
        cfg = dict(alias="nvidia", models={"nvidia":model_router.nvidia(MODEL)}, seconds=60)
        self.assertEqual(cfg["models"]["nvidia"],dict(base=BASE,key_env=NAME,model=MODEL,
                         allow_remote=True,vision=False), "C1 exact NVIDIA endpoint and key binding required")
        account = live.profile(cfg)["account"]
        key, source, lookup = credential(account)
        self.assertTrue(not key or (len(key)>=30 and key.startswith(b"nvapi-") and
                        all(33<=x<127 for x in key)), "C1 credential format rejected without disclosure")
        trace = dict(trace_id="C-"+uuid.uuid4().hex,utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                     revision=subprocess.check_output(["git","rev-parse","HEAD:model_router.py"],text=True).strip(),
                     command="VESQ_VERIFY=C sh check.sh",credential_source=source,keychain_lookup=lookup,
                     preconditions=["exact pinned NVIDIA profile","empty private journal"],
                     intended_endpoint=BASE+"/chat/completions",model=MODEL,
                     assertions=["C1 pinned profile","C2 journal integrity","C3 credential scan",
                                 "C4 HTTPS and usable provider completion"])
        stats = dict(requests=0, exact_target=False, http_status=None, transport_fault=None)
        def observe(frame,event,arg):
            # Read-only metadata at real transport boundaries. No headers, bodies or values retained.
            if event=="call" and frame.f_code is http.client.HTTPConnection.request.__code__:
                args = frame.f_locals
                conn = args["self"]
                stats["requests"] += 1
                stats["exact_target"] = (isinstance(conn,http.client.HTTPSConnection)
                    and conn.host=="integrate.api.nvidia.com" and conn.port==443
                    and args["method"]=="POST" and args["url"]=="/v1/chat/completions")
            if event=="return" and frame.f_code is http.client.HTTPConnection.getresponse.__code__ and arg:
                stats["http_status"]=arg.status
            if event=="exception" and frame.f_code is model_router.completion.__code__:
                exc = arg[1]
                if isinstance(exc,OSError):
                    stats["transport_fault"]=dict(kind=type(exc).__name__,errno=exc.errno)
            return observe if frame.f_code in (model_router.completion.__code__,
                                                http.client.HTTPConnection.getresponse.__code__) else None

        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home/"config.json").write_text(json.dumps(cfg))
            journal = v.Journal(home,cfg)
            def snapshot():
                with contextlib.closing(sqlite3.connect(journal.db)) as db:
                    return {n:db.execute("SELECT count(*) FROM "+n).fetchone()[0]
                            for n in ("events","tasks","notes")}
            before=snapshot()
            self.assertFalse(any(before.values()),"C1 journal must be empty before probe")
            out,err=io.StringIO(),io.StringIO()
            prior=(v.HOME,sys.argv,sys.gettrace())
            old=os.getenv(NAME)
            result="unclassified"
            try:
                v.HOME=home
                sys.argv=["v.py","provider","test"]
                if key:
                    os.environ[NAME]=key.decode("ascii")
                with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
                    sys.settrace(observe)
                    try:
                        v.cli()
                        if json.loads(out.getvalue())==dict(status="connected",model=MODEL,alias="nvidia"):
                            result="connected"
                    except ValueError as exc:
                        result="missing key" if not key and str(exc)=="provider key missing or invalid" else "provider rejected or unavailable"
            finally:
                v.HOME,sys.argv,prev=prior
                sys.settrace(prev)
                if old is None:
                    os.environ.pop(NAME,None)
                else:
                    os.environ[NAME]=old
            after=snapshot()
            trace.update(request=stats,response=result,journal=dict(before=before,after=after))
            self.assertEqual(before,after,"C2 read-only provider test mutated the journal")
            data=[f.read_bytes() for f in home.rglob("*") if f.is_file()]
            data.extend([out.getvalue().encode(),err.getvalue().encode()])
            self.assertFalse(any(detected(item,key) for item in data),"C3 secret material in journal, config or output")
            ok=(stats["exact_target"] and stats["requests"]==1 and stats["http_status"]==200 and result=="connected")
            trace.update(verdict="live-verified" if ok else "blocked",
                         postconditions=["journal unchanged","no credential markers or matching 8-byte fragments"],
                         remaining_risk="CLI probe only. App Keychain UI and real agent actions not exercised.")
            body=json.dumps(trace,indent=2)+"\n"
            self.assertFalse(detected(body.encode(),key),"C3 credential material in trace")
            path=Path("docs/verification/C/trace.json")
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_text(body)
            if not key:
                self.assertTrue(result=="missing key" and not stats["requests"],"C4 fail closed on missing key")
            self.assertTrue(ok,"C4 pinned NVIDIA HTTPS completion unavailable. Inspect redacted trace.")
