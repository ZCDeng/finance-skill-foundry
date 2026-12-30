"""Session endpoints and independently authenticated machine endpoints."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel, Field

from foundry import alerts, certified, import_channels
from foundry.analysis import MAX_SOURCE_BYTES
from foundry.errors import FoundryError
from foundry.notifications import EVENTS, change, settings, validate_channel, visible
from foundry.web.deps import Principal, principal


def _workspace(state, workspace):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", workspace):
        raise HTTPException(403, "工作空间无效")
    if state.accounts:
        return state.root / "workspaces" / workspace / "var"
    if state.local and workspace == "default":
        return state.root
    raise HTTPException(403, "工作空间无效")


router = APIRouter(prefix="/integrations")
machine_router = APIRouter(prefix="/integrations")


def _machine(request, workspace, scope):
    var = _workspace(request.app.state, workspace)
    token = import_channels.authorize(var, workspace, request.headers.get("authorization", ""), scope)
    if token is None:
        raise HTTPException(403, "服务令牌无效、已撤销或作用域不符")
    return var, token


def _admin(user):
    return not getattr(user, "organizations", ()) and (user.role == "admin" or
            user.role == "manager" and user.id == "local-manager" and user.workspace_id == "default")


def _require_admin(user):
    if not _admin(user):
        raise HTTPException(403, "需要工作空间管理员权限")


def _audit(user, action, target):
    from foundry.web.audit import record
    record(user, action, target)


@router.get("/imports/latest")
def latest_imports(user: Principal = Depends(principal)):
    user.require("manager", "analyst", "admin")
    if user.organizations:
        raise HTTPException(403, "受限成员不可读取跨组织导入记录")
    return {"channels": import_channels.latest_imports(user.var)}


@router.get("/me")
def me(user: Principal = Depends(principal)):
    data = settings(user.var)
    manager = user.role == "manager" and not getattr(user, "organizations", ())
    admin = _admin(user)
    return {"admin": admin, "manager": manager, "workspace": user.workspace_id, "events": EVENTS,
            "subscription": {k: v for k, v in data["subscriptions"].get(user.id, {}).items()
                             if k in ("events", "external")},
            "inbox": [m for m in reversed(data["deliveries"]) if visible(m, user)][:100],
            "tokens": [{k: v for k, v in t.items() if k != "digest"} for t in data["tokens"]] if admin else [],
            "channels": [{"recipient": uid, **{k: v for k, v in c.items() if k != "address"}}
                         for uid, c in data["channels"].items()] if admin or manager else [],
            "imports": sorted(data["imports"].values(), key=lambda r: r["received_at"], reverse=True)[:50]
                       if manager or admin else [],
            "alerts": [r for r in data["alerts"] if r["owner"] == user.id and manager]}


class Token(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scope: Literal["push", "inbox", "certified"]
    owner: str = Field(min_length=1, max_length=100)
    organizations: list[str] = Field(default_factory=list)


@router.post("/tokens")
def tokens(data: Token, user: Principal = Depends(principal)):
    _require_admin(user)
    result = import_channels.issue(user, **data.model_dump())
    _audit(user, "integration.token.created", result["id"])
    return result


class Id(BaseModel):
    id: str


@router.post("/revoke")
def revoke(data: Id, user: Principal = Depends(principal)):
    _require_admin(user)
    with change(user.var) as state:
        for row in state["tokens"]:
            if row["id"] == data.id:
                row.update(revoked=True, digest="")
                break
        else:
            raise HTTPException(404, "通道不存在")
    _audit(user, "integration.token.revoked", data.id)
    return {"revoked": True}


@router.post("/scan")
def scan(data: Id, user: Principal = Depends(principal)):
    _require_admin(user)
    row = next((t for t in settings(user.var)["tokens"] if t["id"] == data.id), None)
    if not row:
        raise HTTPException(404, "通道不存在")
    _audit(user, "integration.scan", data.id)
    return {"results": import_channels.scan(user.var, row)}


class Subscription(BaseModel):
    events: list[str]
    external: bool = False


@router.post("/subscriptions")
def subscribe(data: Subscription, user: Principal = Depends(principal)):
    if set(data.events) - set(EVENTS) or (user.role == "viewer" and
            set(data.events) - {"report_published", "dashboard_accepted", "alert"}):
        raise HTTPException(403, "不可订阅该事件")
    with change(user.var) as state:
        state["subscriptions"][user.id] = {**data.model_dump(), "role": user.role,
                                            "organizations": list(getattr(user, "organizations", ()))}
        if user.id in state["channels"]:
            state["channels"][user.id].pop("approved_by", None)
    _audit(user, "notifications.subscribe", user.id)
    return {"saved": True}


class Channel(BaseModel):
    recipient: str = Field(min_length=1, max_length=100)
    kind: Literal["email", "wecom", "dingtalk", "feishu"]
    address: str = Field(min_length=1, max_length=2048)


@router.post("/channels")
def channel(data: Channel, user: Principal = Depends(principal)):
    _require_admin(user)
    validate_channel(data.kind, data.address)
    with change(user.var) as state:
        sub = state["subscriptions"].get(data.recipient)
        if not sub or not sub.get("external"):
            raise FoundryError("接收人需先订阅并选择外部推送")
        state["channels"][data.recipient] = {"kind": data.kind, "address": data.address,
                                             "events": sub["events"], "frequency": "per_event"}
    _audit(user, "notifications.configure", data.recipient)
    return {"saved": True}


@router.post("/approve")
def approve(data: Id, user: Principal = Depends(principal)):
    user.require("manager")
    if getattr(user, "organizations", ()):
        raise HTTPException(403, "组织受限的经理不能批准全空间推送")
    with change(user.var) as state:
        if data.id not in state["channels"]:
            raise FoundryError("请先配置接收人的推送渠道")
        state["channels"][data.id]["approved_by"] = user.id
    _audit(user, "notifications.approve", data.id)
    return {"saved": True}


class Alert(BaseModel):
    period: str
    version: int = Field(ge=0)
    source_id: str
    operator: Literal["lt", "gt"]
    threshold: str


@router.post("/alerts")
def alert(data: Alert, user: Principal = Depends(principal)):
    rule = alerts.create(user, data.model_dump())
    _audit(user, "notifications.alert", rule["id"])
    return rule


@router.get("/figures")
def figures(period: str, version: int, source_id: str | None = None, user: Principal = Depends(principal)):
    rows = certified.figures(user.var, period, version, source_id=source_id, role=user.role,
                             organizations=getattr(user, "organizations", ()))
    if source_id and not rows:
        raise HTTPException(404, "无权查看或该出处不存在")
    if user.organizations and not source_id:
        return {"figures": rows, "totals": certified.scoped_totals(rows, user.organizations)}
    return {"figures": rows}


@machine_router.get("/{workspace}/certified")
def export(request: Request, workspace: str, period: str, version: int | None = None,
           format: Literal["json", "csv"] = "json"):
    var, token = _machine(request, workspace, "certified")
    if version is not None and version < 0:
        raise HTTPException(422, "版本号无效")
    rows = certified.figures(var, period, version, organizations=token["organizations"])
    if format == "csv":
        return Response(certified.as_csv(rows), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="certified.csv"'})
    return {"workspace": workspace, "figures": rows}


@machine_router.post("/{workspace}/push")
def push(request: Request, workspace: str, files: list[UploadFile] = File(...), period: str = Form(...),
         kind: str = Form("period"), as_of: str | None = Form(None), currency: str | None = Form(None),
         unit: str | None = Form(None), close_status: str | None = Form(None), direction: str | None = Form(None),
         source_system: str | None = Form(None), column_roles: str | None = Form(None)):
    var, token = _machine(request, workspace, "push")
    try:
        roles = json.loads(column_roles) if column_roles else {}
    except ValueError as exc:
        raise FoundryError("列角色必须是有效 JSON") from exc
    with tempfile.TemporaryDirectory() as folder:
        paths = []
        for i, upload in enumerate(files):
            name = Path(upload.filename or "").name
            if not name or name in (".", "..") or len(name.encode()) > 240:
                raise FoundryError("无效文件名")
            path = Path(folder) / str(i) / name
            path.parent.mkdir()
            size, limit = 0, MAX_SOURCE_BYTES if kind in ("period", "template") else 4 * 1024**3
            with path.open("wb") as out:
                while chunk := upload.file.read(1024**2):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, "超过导入文件大小上限")
                    out.write(chunk)
            paths.append(path)
        result = import_channels.push(var, token, paths, dict(period=period, kind=kind, as_of=as_of, currency=currency,
            unit=unit, close_status=close_status, direction=direction, source_system=source_system, column_roles=roles))
        return result
