from concurrent.futures import ThreadPoolExecutor
import os
import threading
import subprocess
import unittest

from terminal_session import TerminalSession, command, parse_packet, result, LIMIT

CFG = dict(seconds=15, image=os.getenv("VESQ_TEST_IMAGE"))
RUN = dict(op="run",argv=["/bin/true"])


class TerminalProtocol(unittest.TestCase):
    def test_no_fallback(self):
        session = TerminalSession(dict(seconds=10))
        reply = session.execute(RUN,threading.Event())
        self.assertFalse(reply["ok"],"missing digest cannot execute host argv")
        self.assertIsNone(session.process,"no shell on missing boundary")
        session.close()

    def test_validation(self):
        for change in [dict(env={"PATH":"a"}),dict(env={"TZ":"$(date)"}),
                       dict(timeout=-1),dict(timeout=True),dict(argv=["sh"]),
                       dict(argv=["/bin/cd","/work/../tmp"]),dict(argv=["/bin/sh","\n"])]:
            with self.assertRaises(ValueError,msg="terminal capability validation must reject unsafe args"):
                command(RUN|change,CFG,"nonce")
        script,_ = command(dict(op="run",argv=["/bin/echo","a; echo b"]),CFG,"nonce")
        self.assertIn(b"/bin/echo 'a; echo b'",script,
                      "argv must be shell quoted as a single argument")

    def test_markers(self):
        stdout = b"ans\x1eabc:7:1:/work\x1f"
        self.assertIsNone(parse_packet(stdout,b"oops","abc"),"both streams must finish")
        packet = parse_packet(stdout,b"oops\x1eabc\x1f","abc")
        self.assertEqual(packet,(b"ans",b"oops",7,"/work"),"nonce must bind both streams")
        reply = result(*packet)
        self.assertEqual((reply["success"],reply["return_code"]),(False,7),"nonzero status preserved")
        large = result(b"a"*LIMIT,b"b",0,"/work")
        self.assertTrue(large["truncated"] and not large["error"],"shared output cap invariant")

    def test_waiting_cancel(self):
        session = TerminalSession(CFG)
        cancel = threading.Event()
        with session.lock:
            cancel.set()
            reply = session.execute(RUN,cancel)
        self.assertEqual(reply["error"],"cancelled","waiting command must respect cancellation")
        self.assertIsNone(session.process,"cancelled request must not start a shell")
        session.close()


HOSTED = (os.getenv("GITHUB_REPOSITORY") == "ReyanshDixit/Vesqaryn"
          and os.getenv("RUNNER_OS") == "Linux" and os.getenv("RUNNER_ENVIRONMENT") == "github-hosted")


@unittest.skipUnless(HOSTED or CFG["image"],"requires digest-pinned local BusyBox Docker image")
class TerminalDocker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CFG["image"]:
            CFG["image"]="busybox@sha256:5b0da975d434fb4475a57a353c505122dffbe8b066b7414a3a4391e20bc41028"
            subprocess.run(["docker","pull",CFG["image"]],timeout=90,check=True)

    def setUp(self):
        self.session = TerminalSession(CFG)
        self.addCleanup(self.session.close)
        self.stop = threading.Event()

    def invoke(self,*argv,**args):
        return self.session.execute(dict(op="run",argv=list(argv),**args),self.stop)

    def test_persistence_and_reaping(self):
        one = self.invoke("/bin/mkdir","folder",env={"TZ":"UTC"})
        self.assertTrue(one["ok"],"persistent Docker shell must start")
        two = self.invoke("/bin/cd","/work/folder")
        self.assertEqual(two["working_directory"],"/work/folder","cwd must persist")
        three = self.invoke("/bin/sh","-c",'echo "$PWD $TZ"; exit 7')
        self.assertEqual(three["output"],"/work/folder UTC\n","exports and cwd must persist")
        self.assertEqual(three["return_code"],7,"nonzero return must preserve exit code")
        self.assertEqual(one["shell_id"],three["shell_id"],"session shell must not change")
        fork = self.invoke("/bin/sh","-c","setsid sleep 10 & echo $!")
        self.assertTrue(fork["ok"],"detached process cleanup must complete")
        check = self.invoke("/bin/sh","-c",'test ! -d "/proc/$1"',"test",fork["output"].strip())
        self.assertTrue(check["ok"],"detached process must be reaped before next command")

    def test_concurrency(self):
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _:self.invoke("/bin/sh","-c",
                       "mkdir exclusive && sleep 1 && rmdir exclusive"),range(2)))
        self.assertTrue(all(row["ok"] for row in rows),"commands may not overlap")
        self.assertEqual(len({row["shell_id"] for row in rows}),1,"exactly one shell")

    def test_output_limit(self):
        data = self.invoke("/bin/yes")
        self.assertTrue(data["truncated"] and len(data["output"])<=LIMIT,"output must remain bounded")
        self.assertIsNone(self.session.process,"unbounded output must terminate the container client")

    def test_timeout(self):
        self.assertTrue(self.invoke("/bin/true")["ok"],"warm shell precondition")
        data = self.invoke("/bin/sleep","10",timeout=1)
        self.assertEqual(data["error"],"timeout","deadline must interrupt")
        self.assertIsNone(self.session.process,"timeout must close shell")

    def test_cancel(self):
        self.assertTrue(self.invoke("/bin/true")["ok"],"warm shell precondition")
        timer = threading.Timer(.25,self.stop.set)
        timer.start()
        self.addCleanup(timer.cancel)
        data = self.invoke("/bin/sleep","10")
        self.assertEqual(data["error"],"cancelled","cancellation must interrupt")
        self.assertIsNone(self.session.process,"cancellation must close shell")

    def test_async_lease(self):
        import tempfile
        import time
        from journal import uid
        from pathlib import Path
        from service import TargetService
        with tempfile.TemporaryDirectory() as d:
            svc = TargetService(Path(d)/"store",dict(CFG,steps=8,disposable_target=True,service_caps=["terminal"]))
            try:
                sid = svc.call("operator","/session/initiate",dict(capabilities=["terminal"]))["session_id"]
                request = dict(session_id=sid,epoch=0,step=uid(),operation_id=uid(),revision=uid(),
                               args=dict(argv=["/bin/sh","-c","sleep 1; exit 7"]))
                path = "/command/execute-async"
                pending = svc.call("operator",path,request)
                self.assertEqual(pending["status"],"approval","async must require approval")
                grant = dict(request,nonce=pending["nonce"])
                job = svc.call("operator",path,grant,True)
                self.assertEqual(job["status"],"running","async admission must return operation")
                deadline = time.monotonic()+20
                while job["status"]=="running" and time.monotonic()<deadline:
                    time.sleep(.1)
                    job = svc.call("operator","/operation/"+job["operation_id"],{})
                self.assertEqual(job["status"],"completed","nonzero exit must produce a receipt")
                self.assertEqual(job["result"]["return_code"],7,"exit code must survive polling")
                self.assertEqual(svc.call("operator",path,grant,True),job,"operation replay must reuse result")
            finally:
                svc.close()
