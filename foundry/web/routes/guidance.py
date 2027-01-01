"""Authorize a finite set of local view actions without executing client instructions."""
import hashlib
import hmac
import json
import re
from importlib.resources import files
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from foundry.agent_server import providers
from foundry import collection_toolkit
from foundry.finance_basis import basis_state
from foundry.web import turn_context
from foundry.web.deps import Principal, principal
from .blobs import _signature
from .period_results import _target

router = APIRouter()
PAGES = json.loads(files("foundry").joinpath("resources/guided_pages.json").read_text("utf-8"))
Name = Annotated[str, Field(min_length=1, max_length=128)]
Value = Annotated[str, Field(max_length=256)]


class View(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["page", "issue", "governance", "collection", "variance", "source", "brief", "admin"]
    page: Name
    params: dict[Name, Value] = Field(default_factory=dict, max_length=12)
    taskId: Name | None = None
    periodResultId: Name | None = None
    proof: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def _check(condition):
    if not condition:
        raise HTTPException(422, "不支持该引导操作，请从当前工作空间重新选择。")


def _index(value):
    _check(re.fullmatch(r"0|[1-9][0-9]{0,8}", value))
    return int(value)


def _reference(step):
    p = step.params
    if step.kind in ("issue", "governance"):
        field = "issueId" if step.kind == "issue" else "groupId"
        _check(set(p) == {field, "revision"})
        return "governance", {"kind": step.kind, **p}
    if step.kind in ("source", "variance"):
        _check(set(p) == {"runId", "row", "column", "periodResultId", "outputHash"}
               and p["periodResultId"] == step.periodResultId)
        return "variance", {"kind": "run", "runId": p["runId"], "row": _index(p["row"]), "column": p["column"]}
    if step.kind == "collection":
        required = {"tool", "runId", "index", "view", "level", "project", "city", "segment", "stage"}
        _check(required <= p.keys() <= required | {"part"} and p["tool"] == "gap"
               and p["view"] in ("row", "bills", "budget") and (p.get("part") or p["view"] == "budget"))
        ref = {"kind": "collection_toolkit", "tool": "gap", "runId": p["runId"], "index": _index(p["index"])}
        if p.get("part"):
            ref["part"] = p["part"]
        return "collection", ref
    _check(not p)
    return "custom", None


def _binding(user, step):
    if step.kind == "admin":
        user.require("admin")
        _check(not step.taskId and not step.periodResultId and step.params.keys() <= {"revision"})
        revision = providers.revision(user.var) if step.page != "admin" else None
        if step.params.get("revision", revision) != revision:
            raise HTTPException(409, "配置已变化，请重新诊断。")
        return revision

    user.require("manager", "analyst")
    scene, ref = _reference(step)
    if step.periodResultId is None:
        _check(step.taskId is None and step.kind == "page" and step.page in ("home", "data", "data/prepare"))
        return None
    _check(re.fullmatch(r"[a-zA-Z0-9_-]+", step.periodResultId))
    window, service = _target(user, step.periodResultId, write=True)
    task = service.task
    _check(task.id == step.taskId)
    if step.page.split("/")[0] == "ops" and basis_state(task, window)["status"] != "confirmed":
        raise HTTPException(409, "请先由财务经理确认本期财务基数。")
    if step.kind == "collection":
        run = collection_toolkit.state(task, "gap", window_id=window["id"])["last"]
        p = step.params
        if not run or run.get("basis_outdated") or run["id"] != p["runId"]:
            raise HTTPException(409, "收缴结果或基数已更新，请重新选择。")
        index = _index(p["index"])
        rows = run["result"]["details"]
        _check(index < len(rows))
        row = rows[index]
        for dim in ("project", "level", "city", "segment", "stage"):
            _check(p[dim] == ("" if row.get(dim) is None else str(row[dim])))
        if p["view"] == "bills":
            _check(run.get("drill_available") and row.get("due") is not None)
        if p["view"] == "budget":
            _check(run["result"].get("budget_source") and
                   (row.get("budget_rows") or any((row.get("budget_cells") or {}).values())))
    spec = {"scene": scene, "periodResultId": window["id"], "refs": [ref] if ref else []}
    bound = turn_context.resolve(user, task, turn_context.intent(spec))
    if step.kind in ("source", "variance"):
        if bound["references"][0]["evidence"]["outputHash"] != step.params["outputHash"]:
            raise HTTPException(409, "差异结果已变化，请重新选择。")
    return bound["fingerprint"]


@router.post("/guidance/verify")
def verify(step: View, user: Principal = Depends(principal)):
    if user.organizations:
        raise HTTPException(403, "仅支持当前授权范围内的操作。")
    _check(step.page in PAGES[step.kind])
    binding = _binding(user, step)
    payload = [user.role, step.model_dump(exclude={"proof"}), binding]
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    proof = _signature(user, "guidance-view", digest, 0)
    if step.proof is not None and not hmac.compare_digest(step.proof, proof):
        raise HTTPException(409, "身份、期间版本或引用证据已变化，请重新选择。")
    return {"proof": proof, "page": step.page, "kind": step.kind}
