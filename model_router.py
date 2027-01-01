"""Role-bound model transport. No fallback, redirects or implicit retries."""
from contextvars import ContextVar
import http.client
import json
import os
import re
from urllib.parse import urlsplit

request_key = ContextVar("request_key", default=None)
ROLES = ("planner", "vision", "probe")
NVIDIA = "https://integrate.api.nvidia.com/v1"


def require(value, reason):
    if not value:
        raise ValueError(reason)


def nvidia(model):
    require(isinstance(model, str) and model.strip(), "NVIDIA model ID required")
    return {"base": NVIDIA, "model": model.strip(), "key_env": "NVIDIA_API_KEY",
            "allow_remote": True, "vision": False}


def _endpoint(base):
    require(isinstance(base, str) and base.isascii() and base.isprintable()
            and not re.search(r"[\s?#@\\%]", base), "unsafe endpoint")
    try:
        url = urlsplit(base)
        port = url.port
        host = url.hostname
    except ValueError:
        raise ValueError("unsafe endpoint") from None
    require(host and not url.netloc.endswith(":") and port != 0
            and not url.path.startswith("//") and not {"..","."}.intersection(url.path.split("/")),
            "unsafe endpoint")
    return url


def resolve(cfg, role):
    """Return the exact alias and validated profile before requesting consent."""
    routes = cfg.get("routes", {})
    require(role in ROLES and isinstance(routes, dict) and routes.keys() <= set(ROLES),
            "invalid routing role")
    alias = routes.get(role, cfg.get("alias"))
    models = cfg.get("models")
    require(isinstance(alias, str) and alias and isinstance(models, dict)
            and isinstance(models.get(alias), dict), "unknown model alias")
    p = models[alias]
    url = _endpoint(p.get("base"))
    if "allowed_endpoints" in cfg:
        endpoints = cfg["allowed_endpoints"]
        require(type(endpoints) is list and p["base"] in endpoints,"endpoint not allowlisted")
    local = url.hostname in ("127.0.0.1", "::1", "localhost")
    require(url.scheme == "https" or (local and url.scheme == "http"), "unsafe endpoint")
    require(local or p.get("allow_remote") is True, "remote provider disabled")
    require(isinstance(p.get("model"), str) and p["model"].strip(), "model ID required")
    if role == "vision":
        require(p.get("vision") is True, "vision disabled for this provider")
    if "key_env" in p:
        key = p["key_env"]
        require(url.scheme == "https", "credentials require HTTPS")
        require(isinstance(key,str) and re.fullmatch("[A-Z_][A-Z_0-9]*",key),
                "invalid key environment name")
        require(not key.startswith("MCP_") and key not in ("VESQ_MCP_TOKEN","VESQ_GITHUB_READ_TOKEN"),
                "reserved connector credential")
        pins = cfg.get("credential_endpoints", {})
        require(isinstance(pins, dict), "invalid credential endpoints")
        pin = NVIDIA if key == "NVIDIA_API_KEY" else pins.get(key)
        require(pin == p["base"].rstrip("/"), "credential endpoint not authorized")
    return alias, dict(p)


def routing(cfg):
    """No network requests. Do not expose environment names, values or path prefixes."""
    output = {}
    for role in ROLES:
        try:
            alias, p = resolve(cfg, role)
            url = _endpoint(p["base"])
            key = p.get("key_env")
            output[role] = dict(alias=alias, model=p["model"], host=url.hostname,
                                port=url.port or (443 if url.scheme=="https" else 80),
                                key_present=bool(os.getenv(key,"").strip()) if key else None,
                                vision=p.get("vision") is True,native_tools=p.get("native_tools") is True,
                                context_window=p.get("context_window"),microusd_per_token=p.get("microusd_per_token"),
                                requests_per_minute=cfg.get("requests_per_minute",30))
        except ValueError as error:
            output[role] = {"error": str(error)}
    return output


def check_status(status, base):
    hints = {400:"check model and request options",401:"check or replace the API key",
             402:"check credits",403:"check model access",404:"check model ID and base URL",
             422:"unsupported request options",429:"rate or quota exceeded"}
    if status == 410:
        hints[410] = ("endpoint gone. Run python3 v.py provider nvidia MODEL_ID"
                      if base == NVIDIA else "endpoint gone. Check model ID and base URL")
    require(status==200,"provider HTTP %d. %s" % (
        status,hints.get(status,"check provider status")))


def completion(cfg, make_payload, *, role="planner"):
    _, p = resolve(cfg, role)
    u = _endpoint(p["base"])
    client = http.client.HTTPSConnection if u.scheme=="https" else http.client.HTTPConnection
    headers = {"Content-Type":"application/json"}
    if p.get("key_env"):
        require(u.scheme=="https","credentials require HTTPS")
        token = request_key.get()
        if token is None:
            token = os.environ.get(p["key_env"],"").strip()
        require(token and token.isascii() and token.isprintable(), "provider key missing or invalid")
        headers["Authorization"] = "Bearer " + token
    payload = make_payload(p)
    from runtime_limits import gate
    with gate(cfg,p,payload) as budget:
        return _send(client,u,budget.remaining(),payload,headers,p)


def _send(client,u,timeout,payload,headers,p):
    conn = client(u.hostname,u.port,timeout=timeout)
    try:
        conn.request("POST",u.path.rstrip("/")+"/chat/completions",json.dumps(payload),headers)
        response = conn.getresponse()
        check_status(response.status, p["base"])
        raw = response.read(1048577)
        require(len(raw)<=1048576,"provider response exceeded 1 MiB")
        return raw
    except TimeoutError:
        raise ValueError("provider timeout. Check model availability or increase seconds") from None
    except (OSError,http.client.HTTPException):
        raise ValueError("provider unavailable. Check service, endpoint and timeout") from None
    finally:
        conn.close()
