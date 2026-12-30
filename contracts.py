"""Authenticated local controller RPC. Session and observation IDs stay in the result."""
from enum import StrEnum
import re
from typing import TypedDict

from planner import Step, validate, require


class Fault(StrEnum):
    INVALID = "invalid_request"
    DENIED = "permission_denied"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    TARGET = "controller_failure"
    SIZE = "response_too_large"


class Request(TypedDict):
    version: int
    ticket: str
    operation_id: str
    step: Step
    cfg: dict


class Response(TypedDict):
    version: int
    operation_id: str
    code: str
    result: dict


def identifier(value: str) -> str:
    require(isinstance(value,str) and re.fullmatch("[0-9a-f]{32}",value),
            "invalid controller operation ID")
    return value


def check_request(msg: Request) -> Step:
    require(set(msg)==Request.__required_keys__)
    identifier(msg["operation_id"])
    require(type(msg["version"]) is int and msg["version"]==1)
    cfg = msg["cfg"]
    require(isinstance(cfg,dict) and all(type(cfg.get(k)) is int and cfg[k]>0
                                       for k in ("seconds","steps")))
    require(set(cfg)<={"apps","disposable_target","deny","steps","seconds","cdp",
                       "skills","image","mcp"})
    step = msg["step"]
    require(isinstance(step,dict) and step.get("after")==[])
    validate([step],cfg,scoped=True)
    require(step["kind"] in ("browser","desktop","terminal","mcp","skill","launch"))
    return step


def reply(op: str, result: dict, fault: Fault = Fault.TARGET) -> Response:
    require(type(result) is dict and type(result.get("ok")) is bool)
    require(not result["ok"] or "error" not in result)
    return Response(version=1,operation_id=identifier(op),result=result,
                    code="ok" if result["ok"] else fault.value)


def unpack(packet: Response, expected: str) -> dict:
    require(type(packet) is dict and set(packet)==Response.__required_keys__,
            "invalid controller response")
    require(type(packet["version"]) is int and packet["version"]==1
            and packet["operation_id"]==identifier(expected),"mismatched controller operation")
    result = packet["result"]
    code = packet["code"]
    require(type(result) is dict and type(result.get("ok")) is bool)
    if result["ok"]:
        require(code=="ok" and "error" not in result)
        return result
    return dict(result,code=Fault(code).value)
