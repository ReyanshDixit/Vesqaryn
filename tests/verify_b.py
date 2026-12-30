"""Branch B uses the real operator pipeline and a disposable child-side mock."""
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from threading import Thread
from unittest.mock import patch

import channel
from journal import Journal, digest, uid
from live import Turn, unresolved
from planner import DEFAULT

OUT = Path("docs/verification/B")
APP = "dev.vesq.Mock"
STEPS = [dict(op="text",text="C"), dict(op="key",code=123), dict(op="text",text="B")]
EXPECTED = [("A","AC"),("AC","AC"),("AC","ABC")]


def save(name, **fields):
    files = ["live.py","channel.py","orchestrator.py","journal.py","native/Desktop.swift",
             "tests/verify_b.py","tests/verify_b_helper.py","tests/verify_b_frame.swift"]
    fields.update(command="VESQ_VERIFY=B sh check.sh", revision=digest({x:Path(x).read_text() for x in files}),
                  trace_id="B-"+uid(), host=platform.system()+" "+platform.machine())
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/name).write_text(json.dumps(fields,indent=2)+"\n")


class Aqua(unittest.TestCase):
    def test_live_preflight(self):
        self.assertTrue(Path("native/desktop").is_file(), "B live precondition requires built helper")
        probe = subprocess.run(["native/desktop"],input=b'{"op":"health"}',capture_output=True,timeout=10)
        r = json.loads(probe.stdout)
        filtered = {k:r.get(k) for k in ("ok","error","screenRecording","accessibility")}
        reason = r.get("error") or "Manual verification of isolated unlocked TextEdit required"
        save("health.json", preconditions="Unlocked console and TCC grants", assertions=filtered,
             exit_code=probe.returncode, verdict="blocked", remaining_risk=reason,
             postconditions="Health probe only. No screenshots or input.")
        self.assertNotIn("screens",r,"B health must never capture pixels")
        self.assertTrue(r["ok"],"B live requires an unlocked Aqua session, got "+reason)
        self.assertTrue(r["screenRecording"] and r["accessibility"], "B live requires Screen Recording and Accessibility")
        # A successful preflight by itself must never count as an input test.
        self.fail("B live requires manually approved TextEdit evidence per docs/verification/B/README.md")

    def test_synthetic_vision(self):
        self.assertEqual(platform.system(),"Darwin","B Vision precondition requires macOS")
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d)/"vision"
            frame = Path(d)/"fixture.png"
            env = dict(os.environ, CLANG_MODULE_CACHE_PATH=str(Path(tempfile.gettempdir())/
                       ("vesqaryn-swift-"+str(os.getuid()))))
            subprocess.run(["swiftc","-target",platform.machine()+"-apple-macos14.0",
                            "tests/verify_b_frame.swift","-o",str(binary)],env=env,check=True,timeout=90)
            r = subprocess.run([str(binary),"Hello World",str(frame)],capture_output=True,text=True,timeout=30)
            lines = r.stdout.splitlines()
            self.assertTrue(frame.exists() and frame.read_bytes().startswith(b"\x89PNG"),
                            "B Vision precondition requires synthetic PNG")
            self.assertTrue(lines and lines[0].startswith("permission-probe "),
                            "B independent permission preflight must run")
            good = r.returncode == 0 and lines[1:] == ["Hello World"]
            save("vision.json",preconditions="Synthetic Hello World frame only",
                 assertions="Apple Vision exact match", output=lines,exit_code=r.returncode,
                 verdict="synthetic-only" if good else "blocked",
                 remaining_risk="Permission bits describe test process, not app or native desktop helper",
                 postconditions="No session input or screen reads. Temporary pixels removed.")
            self.assertTrue(good,"B synthetic Vision OCR must return Hello World exactly")

    def test_mock_observe_approve_text_arrow_recheck(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            d = root/"native"
            d.mkdir()
            # Use a private copy of the unmodified RPC server with only native/desktop substituted.
            for p in Path(".").glob("*.py"):
                shutil.copyfile(p,root/p.name)
            helper = d/"desktop"
            helper.write_text("#!"+sys.executable+"\n"+Path("tests/verify_b_helper.py").read_text())
            helper.chmod(0o700)
            state = d/"state.json"
            state.write_text(json.dumps(dict(value="A",cursor=1,calls=[])))
            read = lambda: json.loads(state.read_text())
            cfg = dict(DEFAULT, live_apps=[APP], disposable_target=True,
                       alias="mock",models={"mock":dict(base="http://127.0.0.1:1/v1",model="mock")})
            j = Journal(root/"store",cfg)
            j.live_owner = True
            self.assertFalse(unresolved(j),"B precondition requires clean journal")
            self.assertEqual(read()["calls"],[], "B precondition requires no prior input")
            events = Queue()
            turn = Turn(j,lambda *args: events.put(args),delay=0)

            def proposal(goal, cfg, observation):
                i = len(observation["prior"])
                args = dict(STEPS[i],context=observation["target"]["context"])
                return [dict(kind="desktop",args=args,id="next",after=[])]

            def expect(op):
                while True:
                    phase, detail, *tokens = events.get(timeout=15)
                    if phase != "working":
                        self.assertEqual(phase,op,"B approval sequence invariant: "+detail)
                        return json.loads(detail) if tokens else None, tokens

            msg = dict(kind="desktop",scope=APP,goal="Insert C then move left and insert B",local=False)
            with patch.object(channel,"__file__",str(root/"channel.py")), patch("live.propose",proposal):
                worker = Thread(target=turn.work,args=(msg,),daemon=True)
                worker.start()
                try:
                    for i,(before,after) in enumerate(EXPECTED):
                        _,send = expect("send")
                        turn.answer(dict(op="send",token=send[0]))
                        data,act = expect("act")
                        self.assertEqual(len(read()["calls"]),4*i+1,"B mutation before approval")
                        action = data["exact_action"]["args"]
                        self.assertEqual(action,dict(STEPS[i],context=data["observed"]["context"]),
                                         "B stale or substituted action")
                        turn.answer(dict(op="act",token=act[0]))
                        fresh,verify = expect("verify")
                        self.assertEqual([fresh[k]["ocr"] for k in ("before","after")],[before,after],
                                         "B frame edit distance must equal zero")
                        self.assertTrue(fresh["changed"],"B post-input context must change")
                        self.assertEqual(read()["cursor"],[2,1,2][i],"B cursor movement invariant")
                        turn.answer(dict(op="verify",token=verify[0],more=i<2))
                    expect("completed")
                finally:
                    turn.interrupt()
                    worker.join(10)
            with j.tx() as db:
                t = j.get(db,turn.key)
                events = [x[0] for x in db.execute("SELECT event FROM events WHERE task=? ORDER BY rowid",(turn.key,))]
            s = read()
            self.assertEqual(s["value"],"ABC","B final content must prove left-arrow insertion")
            self.assertEqual([c["args"]["op"] for c in s["calls"]],
                             [x for a in STEPS for x in ("observe","observe",a["op"],"observe")],
                             "B every mutation requires two observations and one fresh recheck")
            self.assertEqual((t["state"],len(t["done"]),t["active"],unresolved(j)),
                             ("completed",3,{},[]),"B journal must close without orphan operations")
            self.assertEqual(events.count("operator_verified"),3,"B every operator verdict must persist")
            self.assertEqual(events.count("approve"),3,"B every effect requires one bound approval")
            save("mock.json",preconditions="Clean disposable ledger, single simulated window, A with caret at 1",
                 verdict="mock-verified",remaining_risk="No physical Aqua, AX, Apple Vision or CGEvents",
                 assertions="Exact bitmap classification, context change and three gated effects",
                 postconditions="ABC at caret 2, completed, no pending dispatch",
                 frames={p.name:p.read_text() for p in sorted(d.glob("*.pbm"))},calls=s["calls"],
                 editor_diff="-A\n+ABC",journal=dict(task=turn.key,revision=t["revision"],done=t["done"],events=events))
