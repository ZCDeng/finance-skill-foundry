"""Browser password sign-in, mandatory rotation and current-user device control."""
from __future__ import annotations

import json
import logging
import os
import time
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict

from foundry.web import accounts, audit
from foundry.web.deps import identity, issue, session, switch_role

public = APIRouter(prefix="/api/auth")
router = APIRouter(prefix="/account")
log = logging.getLogger(__name__)


@public.get("/options")
def options(request: Request):
    return {"password": True, "credential": accounts.available(request.app.state),
            "oidc": bool(os.getenv("FOUNDRY_OIDC_ISSUER"))}


async def fields(request: Request):
    # Do not return FastAPI's validation input (including rejected passwords).
    error = HTTPException(422, "请填写有效的登录信息")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise error
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 8192:
            raise error
        data.extend(chunk)
    try:
        body = json.loads(data)
        names = {"login", "password"} if request.url.path.endswith("/auth/password") else {"currentPassword", "newPassword"}
        if not isinstance(body, dict) or set(body) != names:
            raise error
        for k, v in body.items():
            if not isinstance(v, str) or not v or len(v) > (254 if k == "login" else 128):
                raise error
            v.encode("utf-8")
    except (ValueError, RecursionError):
        raise error from None
    return body


def reserve(request, row, login):
    client = request.client.host if request.client else "unknown"
    name = row["revision"] if row else login.strip().casefold()
    try:
        return accounts.rate_limit(request.app.state, name, client)
    except accounts.Limited as exc:
        if row and exc.first:
            audit.record(identity(request.app.state, row), "login.throttled", row["id"])
        raise


@public.post("/password")
def login(request: Request, response: Response, body: dict = Depends(fields)):
    state = request.app.state
    row = accounts.lookup(accounts.records(state), body["login"])
    denied = HTTPException(401, "用户名、邮箱或密码不正确，或账号不可用")
    try:
        limit = reserve(request, row, body["login"])
        valid = accounts.verify(row, body["password"])
        if not row:
            log.warning("Unknown password login %s", limit[:16])
            raise denied
        with accounts.lock(state):
            current = accounts.lookup(accounts.records(state), body["login"])
            if current != row:
                raise denied
            user = identity(state, row)
            if not valid or (row["until"] and row["until"] <= time.time()):
                audit.record(user, "login.failed", user.id)
                raise denied
            audit.record(user, "login.password", user.id)
            accounts.success(state, limit)
            return issue(request, response, user, password=row)
    except HTTPException as exc:
        if exc.status_code != 403:
            raise
        log.warning("Disabled password login refused")
        raise denied from None


@router.post("/password")
def change(request: Request, response: Response, body: dict = Depends(fields)):
    state = request.app.state
    item = session(request)
    user = item.user
    member = accounts.key(user.workspace_id, user.id)
    row = accounts.records(state).get(member)
    if not row or not item.revision:
        raise HTTPException(403, "该账号未启用密码登录")
    limit = reserve(request, row, user.id)
    if not accounts.verify(row, body["currentPassword"]):
        audit.record(user, "password.failed", user.id)
        raise HTTPException(400, "当前密码不正确")
    accounts.success(state, limit)
    if unicodedata.normalize("NFC", body["currentPassword"]) == unicodedata.normalize("NFC", body["newPassword"]):
        raise HTTPException(422, "新密码不能与当前密码相同")
    updated = accounts.changed(row, body["newPassword"])
    with accounts.lock(state):
        session(request)
        rows = accounts.records(state)
        if rows.get(member) != row or row["revision"] != item.revision:
            raise HTTPException(409, "账号已更新，请重新登录")
        user = identity(state, row, role=user.role)
        rows[member] = updated
        accounts.store(state, rows)
        state.sessions.revoke(user.var, user.id)
        audit.record(user, "password.changed", user.id)
        return issue(request, response, user, password=updated)


class RoleSwitch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: accounts.Role


@router.post("/role")
def switch(body: RoleSwitch, request: Request, response: Response):
    with accounts.lock(request.app.state):
        return switch_role(request, response, session(request), body.role)


@router.get("/devices")
def devices(request: Request):
    item = session(request)
    sessions = request.app.state.sessions
    return {"devices": [{"id": sessions.device_id(key), "agent": entry.agent,
                         "current": entry.csrf == item.csrf, "created": entry.created, "expires": entry.expires}
                        for key, entry in sessions.devices(item.user.var, item.user.id)]}


@router.delete("/devices")
@router.delete("/devices/{device}")
def revoke(request: Request, device: str | None = None):
    item = session(request)
    user = item.user
    count = request.app.state.sessions.revoke(user.var, user.id, keep=item.csrf, device=device)
    if device and not count:
        raise HTTPException(404, "该设备已退出或不能在此移除")
    audit.record(user, "devices.revoked", user.id, {"count": count})
    return {"ok": True}
