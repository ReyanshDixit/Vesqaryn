import base64
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path

from accessibility import native
from journal import uid
from v import settings
from service import TargetService

APP = "com.apple.TextEdit"
OUTPUT = Path("docs/native/B.json")
LINE = "Hello World"
FIXTURE = "\n".join([LINE] * 32)
INSERT = " Café"


def value_hash(text):
    raw = json.dumps({"value":text}, ensure_ascii=False, separators=(",",":")).encode()
    return base64.b64encode(hashlib.sha256(raw).digest()).decode()


def refocus():
    print("Switch to TextEdit. Release modifiers.", flush=True)
    for i in range(5,0,-1):
        print(i,flush=True)
        time.sleep(1)


class RealEditor(unittest.TestCase):
    def save(self):
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",dir=OUTPUT.parent,delete=False) as f:
            json.dump(self.trace,f,indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name,OUTPUT)

    def check(self,success,reason):
        if not success:
            self.trace["reason"] = reason
            self.fail(reason)

    def test_native_editor(self):
        self.trace = dict(trace_id="B-"+uid(),revision=uid(),verdict="blocked",events=[],snapshots=[],
                          command="VESQ_VERIFY=B sh check.sh")
        self.addCleanup(self.save)
        self.check(sys.platform=="darwin","B requires macOS")
        self.check(Path("native/desktop").is_file(),"B requires native helper")
        report = native("preflight",{})
        self.trace["preflight"] = report
        self.check(report.get("ok") is True, "B preflight "+report.get("error","unavailable"))
        self.check(os.getenv("VESQ_EDITOR")=="isolated" and sys.stdin.isatty() and sys.stdout.isatty(),
                   "B requires VESQ_EDITOR=isolated and interactive review")
        print("Use one disposable TextEdit plain text document. Close all other agents.")
        print("32 Hello World lines, no final newline, caret at end, fewer than 20 visible lines.")
        print("Local AX and OCR reads of this window only. No audio or remote inference.")
        self.check(input("Enter observe to permit repeated reads: ")=="observe","B capture consent withheld")
        policy = settings()
        self.check(policy.get("disposable_target") is True and "desktop" not in policy.get("deny",[]),
                   "B requires explicit disposable desktop policy")
        self.check(APP in policy.get("live_apps",[APP]) and "desktop" in policy.get("service_caps",[]),
                   "B needs TextEdit and desktop capability")
        config = dict(policy,service_caps=["desktop"],live_apps=[APP])
        home = Path(os.environ.get("VESQ_HOME",Path.home()/".vesqaryn"))
        self.operations = []
        self.window = None
        with closing(TargetService(home,config)) as self.target:
            self.sid = self.target.call("operator","/session/initiate",dict(capabilities=["desktop"]))["session_id"]
            try:
                self.scenario()
            finally:
                with self.target.store.tx() as db:
                    self.trace["journal"] = db.execute(
                        "SELECT id,request_hash,status,evidence FROM operations WHERE session=? ORDER BY rowid",
                        (self.sid,)).fetchall()
            self.check([x[0] for x in self.trace["journal"]]==self.operations and
                       all(x[2]=="completed" and x[3] for x in self.trace["journal"]),
                       "B trace must cite all durable operations")
            self.target.call("operator","/session/cleanup",dict(session_id=self.sid))
            self.check(not self.target.sessions,"B lease must close")
        self.trace["verdict"] = "live-verified"

    def call(self,op,args):
        epoch = self.target.call("operator","/session/heartbeat",dict(session_id=self.sid))["epoch"]
        body = dict(session_id=self.sid,operation_id=uid(),revision=self.trace["revision"],step=uid(),epoch=epoch,args=args)
        self.operations.append(body["operation_id"])
        path = "/accessibility/"+op
        response = self.target.call("operator",path,body)
        if op!="snapshot":
            self.check(response["status"]=="approval","B mutation must be gated")
            event = dict(op=op,request=body.copy(),binding=response["binding"],status="awaiting approval")
            self.trace["events"].append(event)
            print(json.dumps(event,indent=2))
            nonce = response["nonce"]
            if input("Enter "+nonce+" to approve only this action: ") != nonce:
                self.target.call("operator","/cancel",body)
                self.fail("B action not approved")
            refocus()
            event["status"]="dispatch intent, inspect on interruption"
            self.save()
            response = self.target.call("operator",path,dict(body,nonce=nonce),operator=True)
            event.update(status=response["status"],evidence=response["evidence"])
            self.save()
        self.check(response["status"]=="completed","B blocked or uncertain. Inspect before retry.")
        return response["result"]

    def snapshot(self,expected):
        args = dict(scope=APP,capture=True,stream=len(self.trace["snapshots"])==1)
        if self.window is not None:
            args["windowID"] = self.window
        view = self.call("snapshot",args)
        self.check(view["window"] and self.window in (None,view["window"]),"B exact window binding")
        self.window = view["window"]
        node = view["nodes"][0]
        self.check(view["app"]==APP and node["role"]=="AXTextArea" and node["enabled"],
                   "B requires the disposable foreground TextEdit text area")
        self.check(node["value_hash"]==value_hash(expected),"B AX value mismatch")
        rows = [x.strip() for x in view["ocr"].splitlines() if x.strip() in (LINE,LINE+INSERT)]
        self.check(LINE in rows,"B OCR fixture edit distance must be zero")
        record = {k:view[k] for k in ("state_id","root_generation","focus_fingerprint","tree_hash","screenshot_hash")}
        self.check(all(record.values()),"B snapshot must bind AX tree and pixels")
        snapshots = self.trace["snapshots"]
        if snapshots:
            self.check(record["root_generation"]==snapshots[0]["root_generation"],"B window changed")
            self.check(record["state_id"]!=snapshots[-1]["state_id"],"B observation must be fresh")
        record["node"]={k:node[k] for k in ("node_id","frame","role","enabled","value_hash","selection","visible_range")}
        record["source"]="SCStream" if args["stream"] else "SCScreenshotManager"
        record["ocr_fixture_lines"]=rows
        snapshots.append(record)
        self.save()
        return record

    def scenario(self):
        refocus()
        before = self.snapshot(FIXTURE)
        self.check(before["node"]["selection"]==[len(FIXTURE),0],"B fixture caret must be at end")
        for op in ("type_text","key","move","click","drag","scroll"):
            print("Current AX frame",before["node"]["frame"])
            if op=="type_text":
                params = dict(text=INSERT)
            elif op=="key":
                params = dict(code=123,modifiers=["shift"])
            else:
                names = ["x","y"] + (["toX","toY"] if op=="drag" else [])
                points = input("Inside editor, enter global points for "+op+" "+" ".join(names)+": ")
                params = dict(zip(names,map(int,points.split()),strict=True))
                if op=="scroll":
                    params.update(dy=1)
            self.call(op,dict(params,state_id=before["state_id"],node_id=before["node"]["node_id"]))
            time.sleep(.5)
            after = self.snapshot(FIXTURE+INSERT)
            event = self.trace["events"][-1]
            event["after"]=after["state_id"]
            selected = after["node"]["selection"]
            if op=="type_text":
                self.check(LINE+INSERT in after["ocr_fixture_lines"],"B OCR must confirm injected Unicode")
                self.check(before["node"]["value_hash"]!=after["node"]["value_hash"],"B AX value must change")
                event["editor_diff"] = "-Hello World\n+Hello World Café"
            if op=="key":
                self.check(selected==[len(FIXTURE+INSERT)-1,1],"B shift-left must select final character")
            if op=="click":
                self.check(selected[1]==0 and before["node"]["selection"]!=selected,"B click must place caret")
            if op=="drag":
                self.check(selected[1]>0,"B drag must select text")
            if op=="scroll":
                ranges = [item["node"]["visible_range"] for item in (before,after)]
                self.check(all(len(r)==2 for r in ranges) and ranges[0][0]!=ranges[1][0],
                           "B scroll must change the AX visible character offset")
                self.check(before["screenshot_hash"]!=after["screenshot_hash"],"B scroll must change pixels")
            self.check(input("Enter verified only if you saw the exact "+op+" effect: ")=="verified",
                       "B manual verification missing")
            event["operator_verified"]=True
            self.save()
            before = after
