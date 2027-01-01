import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest

from journal import uid
from planner import DEFAULT
from service import LIMIT, TargetService, decode, serve_pipe, server


def credential():
    return secrets.token_hex(32)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cfg = dict(DEFAULT, disposable_target=True, service_caps=["terminal","desktop"])
        self.home = self.root / "store"
        self.target = TargetService(self.home,self.cfg)
        self.addCleanup(self.target.close)
        self.assertEqual(self.target.sessions,{}, "D0 each test must start with no leases")

    def start(self,cap="terminal"):
        return self.target.call("operator","/session/initiate",{"capabilities":[cap]})["session_id"]

    def body(self,sid,**kwargs):
        return dict(session_id=sid,revision=uid(),step=uid(),operation_id=uid(),epoch=0,args=kwargs)

    def test_default_inherited_pipe(self):
        secret, operator = credential(), credential()
        out = io.BytesIO()
        with self.assertRaises(PermissionError,msg="D1 wrong ticket must reject before processing any frames"):
            serve_pipe(self.target,io.BytesIO(b"wrong\n"),out,secret,operator)
        self.assertFalse(out.getvalue(),"D1 wrong ticket must not return data")
        home = self.root / "pipe"
        env = {k:v for k,v in os.environ.items()
               if k in ("HOME","PATH","SystemRoot","SYSTEMROOT","TEMP","TMP","USERPROFILE")}
        env.update(VESQ_HOME=str(home),VESQ_TICKET=secret,VESQ_OPERATOR=operator)
        health = b'{"path":"/health","body":{}}\n'
        proc = subprocess.run([sys.executable,"service.py"],env=env,
                              input=secret.encode()+b"\n"+health+b'{bad\n'+health,
                              capture_output=True,timeout=25)
        self.assertEqual(proc.returncode,0,"D1 pipe must terminate cleanly on EOF")
        self.assertFalse(any(k.encode() in proc.stdout+proc.stderr for k in (secret,operator)),
                         "D1 private ticket and operator key must never leave the pipe")
        rows = [decode(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["status"] for r in rows],[200,400,200],
                         "D1 malformed JSON cannot break the admitted channel")
        self.assertTrue({"platform","controllers","permissions","capabilities"} <= rows[0]["body"].keys(),
                        "D1 health must report capabilities and permission information")

    def test_strict_framing(self):
        self.assertEqual(decode(b"{}"),{},"D2 well-formed empty request must parse")
        for bad in (b'{"id":1,"id":2}',b'{"v":NaN}',b"[]",b" "*LIMIT+b"{}"):
            with self.assertRaises(ValueError,msg="D2 duplicate, nonfinite, non-object or oversize request accepted"):
                decode(bad)
        with self.assertRaises(ValueError,msg="D2 malformed operation cannot yield a receipt"):
            self.target.call("operator","/operation/bad",{})
        self.assertFalse(self.target.sessions,"D2 malformed frames must not create leases")

    def test_leases_and_approval(self):
        sid = self.start()
        with self.assertRaises(ValueError,msg="D3 controller must have exactly one lease"):
            self.start()
        body = self.body(sid,argv=["/bin/true"])
        path = "/command/execute"
        challenge = self.target.call("operator",path,body)
        self.assertEqual(challenge["status"],"approval","D3 no preapproval for terminal commands")
        grant = dict(body,nonce=challenge["nonce"])
        with self.assertRaises(ValueError,msg="D3 same principal cannot grant without operator admission"):
            self.target.call("operator",path,grant)
        with self.assertRaises(ValueError,msg="D3 changed arguments must invalidate nonce"):
            self.target.call("operator",path,dict(grant,args={"argv":["/bin/false"]}),True)
        with self.target.lock:
            self.target.sessions[sid]["heartbeat"] -= self.target.ttl+1
        with self.assertRaises(ValueError,msg="D3 expired lease cannot dispatch"):
            self.target.call("operator",path,grant,True)
        self.assertNotEqual(sid,self.start(),"D3 replacement lease must have fresh identity")
        self.assertIsNone(self.target.receipt(body["operation_id"],"operator"),
                          "D3 rejected grant must never produce a dispatch record")

    def test_pending_cancel_and_config_change(self):
        sid = self.start()
        path = "/command/execute"
        body = self.body(sid,argv=["/bin/true"])
        grant = self.target.call("operator",path,body)
        self.assertTrue(self.target.call("operator","/cancel",body)["cancelled"],"pending cancellation")
        with self.assertRaises(ValueError,msg="cancelled nonce must be consumed"):
            self.target.call("operator",path,dict(body,nonce=grant["nonce"]),True)
        grant = self.target.call("operator",path,body)
        (self.home/"config.json").write_text("{}")
        with self.assertRaises(ValueError,msg="changed policy must invalidate pending grants"):
            self.target.call("operator",path,dict(body,nonce=grant["nonce"]),True)
        self.assertFalse(self.target.running,"invalid approvals cannot start workers")

    def test_idempotency_and_restart(self):
        sid = self.start("desktop")
        request = self.body(sid)
        path = "/accessibility/preflight"
        result = self.target.call("operator",path,request)
        self.assertTrue(result["evidence"],"D4 completed or denied preflight requires a durable digest")
        self.assertEqual(self.target.call("operator",path,request),result,
                         "D4 identical replay must return the existing receipt")
        self.assertEqual(self.target.sessions[sid]["epoch"],1,"D4 duplicate must not advance epoch")
        with self.assertRaises(ValueError,msg="D4 same operation ID must reject a different revision"):
            self.target.call("operator",path,dict(request,revision=uid()))
        interrupted = uid()
        with self.target.store.tx() as db:
            db.execute("INSERT INTO operations(id,principal,session,request_hash,status) VALUES(?,?,?,?,?)",
                       (interrupted,"operator",sid,credential(),"running"))
        marker = self.home / "preserved"
        marker.write_bytes(b"applied")
        self.target.close()
        with contextlib.closing(TargetService(self.home,self.cfg)) as restarted:
            self.assertEqual(restarted.sessions,{},"D4 restart must invalidate prior sessions")
            prior = restarted.call("operator","/operation/"+request["operation_id"],{})
            self.assertEqual(prior["evidence"],result["evidence"],"D4 evidence must survive restart")
            self.assertNotIn("result",prior,"D4 stale observation payload must not survive restart")
            recovered = restarted.call("operator","/operation/"+interrupted,{})
            self.assertEqual(recovered["status"],"uncertain","D4 incomplete dispatch cannot be retried")
            decision = dict(operation_id=interrupted,decision="abandon",inspected=True)
            with self.assertRaises(ValueError,msg="D4 uncertain operation requires operator inspection"):
                restarted.call("operator","/reconcile",decision)
            verdict = restarted.call("operator","/reconcile",decision,operator=True)
            self.assertEqual(verdict["status"],"abandoned","D4 abandon cannot retry uncertain effect")
            self.assertEqual(marker.read_bytes(),b"applied","D4 restart must preserve applied changes")

    def test_https_admission(self):
        cert,key = self.root/"server.crt",self.root/"server.key"
        conf = self.root/"tls.cnf"
        conf.write_text("[req]\nprompt=no\ndistinguished_name=dn\nx509_extensions=ext\n"
                        "[dn]\nCN=localhost\n[ext]\nsubjectAltName=IP:127.0.0.1\n"
                        "basicConstraints=critical,CA:FALSE\nsubjectKeyIdentifier=hash\n"
                        "authorityKeyIdentifier=keyid:always\n")
        subprocess.run(["openssl","req","-newkey","rsa:2048","-nodes","-x509","-config",str(conf),
                        "-days","1","-keyout",str(key),"-out",str(cert)],
                       check=True,capture_output=True,timeout=30)
        token, operator = credential(), credential()
        with self.assertRaises(ValueError,msg="D5 remote bind forbidden by local policy"):
            server(self.target,("0.0.0.0",0),cert,key,token,operator)
        params = self.target,("127.0.0.1",0),cert,key,token,operator
        try:
            listener = server(*params)
            tcp = True
            print("D5 TLS loopback listener")
        except PermissionError:
            tcp = False
            print("D5 TCP bind blocked, verifying TLS and HTTP handler via local socket pair")
            listener = server(*params,bind_and_activate=False)
        with listener as daemon:
            workers = []
            def receive(peer):
                with peer:
                    peer.settimeout(5)
                    try:
                        with daemon.tls_context.wrap_socket(peer,server_side=True) as conn:
                            daemon.finish_request(conn,daemon.server_address)
                    except ssl.SSLError:
                        pass
            if tcp:
                workers.append(threading.Thread(target=daemon.serve_forever,daemon=True))
                workers[-1].start()
            def request(auth, trust=True, body=None, size=None):
                ctx = ssl.create_default_context(cafile=str(cert) if trust else None)
                with contextlib.closing(http.client.HTTPSConnection(*daemon.server_address,
                                         context=ctx,timeout=5)) as client:
                    if not tcp:
                        local,peer = socket.socketpair()
                        workers.append(threading.Thread(target=receive,args=(peer,),daemon=True))
                        workers[-1].start()
                        with local:
                            local.settimeout(5)
                            client.sock = ctx.wrap_socket(local,server_hostname="127.0.0.1")
                    headers={"Authorization":"Bearer "+auth}
                    if size:
                        headers["Content-Length"] = str(size)
                    client.request("GET" if body is None else "POST","/health",body,headers)
                    response = client.getresponse()
                    response.read()
                    return response.status
            try:
                with self.assertRaises(ssl.SSLCertVerificationError,msg="D5 untrusted issuer must fail"):
                    request(token,False)
                self.assertEqual(request(credential()),401,"D5 wrong bearer must be denied")
                self.assertEqual(request(token,body=b"{}",size=LIMIT+1),400,"D5 oversize header rejected")
                self.assertEqual(request(token),200,"D5 valid TLS and bearer must reach health")
            finally:
                if tcp:
                    daemon.shutdown()
                for thread in workers:
                    thread.join(5)
            self.assertFalse(any(t.is_alive() for t in workers),"D5 daemon shutdown must release listener")

    def test_stop_revokes_pending(self):
        sid = self.start("desktop")
        session = self.target.sessions[sid]
        session["state"] = uid()
        body = self.body(sid,state_id=session["state"],node_id="focused")
        path = "/accessibility/press"
        pending = self.target.call("operator",path,body)
        self.assertEqual(pending["status"],"approval","Expected pending approval")
        self.target.call("operator","/session/stop",dict(session_id=sid))
        with self.assertRaises(ValueError,msg="Stop must revoke approval"):
            self.target.call("operator",path,dict(body,nonce=pending["nonce"]),True)
        self.assertIsNone(session["state"],"Stop retained stale target")
