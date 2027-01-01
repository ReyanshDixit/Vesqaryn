"""One bounded MCP session per approved step, with no redirects or automatic retries."""
from contextlib import nullcontext
import http.client as http_client
import ipaddress
import json
import math
import os
import re
import selectors
import socket
import threading
import time
from urllib.parse import urlsplit

VERSION = "2025-06-18"
LIMIT = 1048576


def check(ok):
    if not ok:
        raise ValueError("MCP policy or protocol violation")


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs))
    return obj


def decode(raw):
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    json.dumps(value, allow_nan=False).encode()
    return value


def validate(schema, value, depth=0):
    check(type(schema) is dict and depth <= 12)
    kind = schema.get("type")
    common = {"type","enum","description","title","default","$schema"}
    if "enum" in schema:
        enum = schema["enum"]
        check(type(enum) is list and any(type(value) is type(x) and value == x for x in enum))
    if kind == "object":
        check(schema.keys() <= common | {"properties","required","additionalProperties"})
        props, needed = schema.get("properties",{}), schema.get("required",[])
        check(type(props) is dict and type(needed) is list and type(value) is dict)
        check(set(needed) <= value.keys() <= props.keys())
        for name, item in value.items():
            validate(props[name], item, depth+1)
    elif kind == "array":
        check(schema.keys() <= common | {"items","minItems","maxItems"})
        check(type(value) is list and schema.get("minItems",0) <= len(value) <= min(256,schema.get("maxItems",256)))
        for item in value:
            validate(schema["items"],item,depth+1)
    elif kind == "string":
        check(schema.keys() <= common | {"minLength","maxLength"})
        check(type(value) is str and schema.get("minLength",0) <= len(value) <= schema.get("maxLength",65536))
    elif kind in ("integer","number"):
        check(schema.keys() <= common | {"minimum","maximum"})
        check(type(value) is int or (kind=="number" and type(value) is float and math.isfinite(value)))
        check(schema.get("minimum",value) <= value <= schema.get("maximum",value))
    else:
        check(schema.keys() <= common)
        check((kind=="boolean" and type(value) is bool) or (kind=="null" and value is None))


def pipe(proc, body, expects, guard, remaining):
    pending = memoryview(body+b"\n")
    line = bytearray()
    with selectors.DefaultSelector() as watch:
        os.set_blocking(proc.stdin.fileno(),False)
        watch.register(proc.stdin, selectors.EVENT_WRITE)
        while pending:
            guard()
            if watch.select(.05):
                pending = pending[os.write(proc.stdin.fileno(),pending):]
        if not expects:
            return
        watch.unregister(proc.stdin)
        watch.register(proc.stdout,selectors.EVENT_READ)
        while len(line) <= remaining:
            guard()
            if watch.select(.05):
                data = os.read(proc.stdout.fileno(),8192)
                check(data)
                line.extend(data)
                if b"\n" in data:
                    check(line.count(b"\n")==1 and line.endswith(b"\n"))
                    return bytes(line)
        check(False)


def public_connection(address, timeout, source_address=None):
    hosts = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    for _,_,_,_,addr in hosts:
        ip = ipaddress.ip_address(addr[0])
        check(ip.is_global and not ip.is_multicast)
    return socket.create_connection(hosts[0][4][:2],timeout,source_address)


def http(server, headers, body, ident, guard, remaining):
    endpoint = server["url"]
    check(endpoint.isascii() and not re.search(r"[\s?#@\\%]",endpoint))
    url = urlsplit(endpoint)
    local = url.hostname in ("127.0.0.1","::1")
    check(url.hostname and url.port != 0 and not url.path.startswith("//"))
    check(url.scheme=="https" or (local and url.scheme=="http"))
    check(local or server.get("allow_remote") is True)
    if "token_env" in server:
        name = server["token_env"]
        check(name=="VESQ_MCP_TOKEN" or re.fullmatch(r"MCP_[A-Z0-9_]+",name))
        check(url.scheme=="https" and server.get("token_url")==endpoint)
        token = os.environ[name]
        check(re.fullmatch(r"[!-~]{1,4096}",token))
        headers["Authorization"] = "Bearer "+token
    cls = http_client.HTTPSConnection if url.scheme=="https" else http_client.HTTPConnection
    conn = cls(url.hostname,url.port,timeout=guard())
    if not local:
        conn._create_connection = public_connection
    done = threading.Event()

    def interrupt():
        while not done.wait(.04):
            try:
                guard()
            except (TimeoutError,InterruptedError):
                if sock:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except (OSError,AttributeError):
                        pass
                return

    try:
        conn.connect()
        guard()
        sock = conn.sock
        watcher = threading.Thread(target=interrupt,daemon=True)
        watcher.start()
        conn.request("POST",url.path or "/",body,headers)
        with conn.getresponse() as response:
            if ident is None:
                check(response.status==202)
                return
            check(response.status==200)
            sid = response.getheader("Mcp-Session-Id")
            if sid is not None:
                check(re.fullmatch(r"[!-~]{1,512}",sid))
                check(ident==1 or sid==headers.get("Mcp-Session-Id"))
                headers["Mcp-Session-Id"] = sid
            mime = response.headers.get_content_type()
            if mime=="application/json":
                raw = response.read(remaining+1)
                check(not response.length)
                return raw
            check(mime=="text/event-stream")
            parts = []
            while remaining>0:
                guard()
                line = response.readline(remaining+1)
                remaining -= len(line)
                check(line and remaining>=0)
                line = line.rstrip(b"\r\n")
                if not line and parts:
                    return b"\n".join(parts)
                if line.startswith(b"data:"):
                    parts.append(line[5:].lstrip())
            check(False)
    finally:
        done.set()
        conn.close()
        guard()


def mcp(args, config, cancel):
    from extensions import stdio
    server = config["mcp"][args["server"]]
    preview(server)
    public_data(args)
    allowed = server["tools"]
    check(type(allowed) is list and all(type(x) is str and x for x in allowed))
    call = args["op"]=="call"
    check(call or args["op"]=="list")
    check(set(args) <= ({"op","server","tool","arguments"} if call else {"op","server"}))
    if call:
        check(args["tool"] in allowed and type(args.get("arguments",{})) is dict)
    timeout = server.get("timeout",10)
    check(type(timeout) in (int,float) and 0<timeout<=60)
    deadline = time.monotonic()+min(timeout,config.get("seconds",60))
    remaining = LIMIT
    headers = {"Content-Type":"application/json","Accept":"application/json, text/event-stream"}

    def guard():
        if cancel.is_set():
            raise InterruptedError
        left = deadline-time.monotonic()
        if left <= 0:
            raise TimeoutError
        return left

    def rpc(method, params, ident=None):
        nonlocal remaining
        guard()
        msg = dict(jsonrpc="2.0",method=method,params=params)
        if ident is not None:
            msg["id"] = ident
        body = json.dumps(msg,allow_nan=False).encode()
        check(len(body)<=65536)
        raw = (pipe(proc,body,ident is not None,guard,remaining) if proc else
               http(server,headers,body,ident,guard,remaining))
        guard()
        if ident is None:
            return
        remaining -= len(raw)
        check(remaining>=0)
        packet = decode(raw)
        check(type(packet) is dict and set(packet)=={"jsonrpc","id","result"})
        check(packet["jsonrpc"]=="2.0" and type(packet["id"]) is int and packet["id"]==ident)
        result = packet["result"]
        check(type(result) is dict)
        public_data(result)
        encoded = json.dumps(result)
        for secret in (headers.get("Mcp-Session-Id"),headers.get("Authorization","")[7:]):
            if secret:
                check(json.dumps(secret)[1:-1] not in encoded)
        return result

    stream = server.get("transport","http")
    check(stream in ("http","stdio"))
    if stream=="stdio":
        check(set(server)<={"transport","image","argv","tools","timeout"})
    else:
        check(set(server)<={"transport","url","tools","timeout","allow_remote","token_env","token_url"})
    guard()
    with stdio(server,guard) if stream=="stdio" else nullcontext() as proc:
        hello = rpc("initialize",dict(protocolVersion=VERSION,capabilities={},
                    clientInfo=dict(name="vesqaryn",version="0.1.0")),1)
        check(hello["protocolVersion"]==VERSION and type(hello["capabilities"]["tools"]) is dict)
        headers["MCP-Protocol-Version"] = VERSION
        rpc("notifications/initialized",{})
        found = {}
        params = {}
        for ident in range(2,10):
            result = rpc("tools/list",params,ident)
            check(type(result["tools"]) is list)
            for tool in result["tools"]:
                name = tool["name"]
                check(type(name) is str and name not in found)
                if name in allowed:
                    check(tool["inputSchema"]["type"]=="object")
                    found[name] = tool
            if "nextCursor" not in result:
                break
            cursor = result["nextCursor"]
            check(type(cursor) is str and 0<len(cursor)<=1024)
            params = {"cursor":cursor}
        else:
            check(False)
        if not call:
            return dict(ok=True,tools=list(found.values()),more=False)
        tool = found[args["tool"]]
        arguments = args.get("arguments",{})
        validate(tool["inputSchema"],arguments)
        result = rpc("tools/call",dict(name=args["tool"],arguments=arguments),ident+1)
        check(type(result["content"]) is list and type(result.get("isError",False)) is bool)
        for part in result["content"]:
            check(type(part) is dict and part.get("type")=="text" and type(part.get("text")) is str)
        if "outputSchema" in tool and not result.get("isError",False):
            validate(tool["outputSchema"],result["structuredContent"])
        return dict(ok=not result.get("isError",False), result=result)


def public_data(value, depth=0):
    from live import clean
    check(depth<=24)
    if isinstance(value,str):
        check(len(value)<=16384 and clean(value)==value)
    elif isinstance(value,list):
        for part in value:
            public_data(part,depth+1)
    elif isinstance(value,dict):
        for key,part in value.items():
            check(type(key) is str and len(key)<=256 and clean(key)==key)
            check(re.sub(r"[^a-z0-9]","",key.lower()) not in {
                "authorization","password","apikey","token","accesstoken",
                "refreshtoken","clientsecret","secret","cookie","setcookie","privatekey"})
            public_data(part,depth+1)


def preview(server):
    if server.get("transport","http")=="stdio":
        check(set(server)<={"transport","image","argv","tools","timeout"})
    else:
        address = server["url"]
        check(address.isascii() and not re.search(r"[\s?#@\\%]",address))
        url = urlsplit(address)
        check(url.hostname and url.port != 0 and not url.path.startswith("//"))
        local = url.hostname in ("127.0.0.1","::1")
        check(url.scheme=="https" or (local and url.scheme=="http"))
        check(local or server.get("allow_remote") is True)
    shown = {k:server[k] for k in ("url","transport","tools","image","argv","timeout") if k in server}
    public_data(shown)
    return shown
