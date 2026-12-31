"""Membership, identity provider and audit endpoints."""
from __future__ import annotations

import json
import os
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from foundry import workspace_policy
from foundry.agent_server import providers
from foundry.db import repository
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.web import accounts, audit
from foundry.web.deps import Principal, identity, issue, principal
from . import model_center

router = APIRouter(prefix="/admin")
router.include_router(model_center.router)


def membership(state, user):
    rows = accounts.records(state)
    members = {
        a["id"]: {"id": a["id"], "role": a["role"], "organizations": a.get("organizations", []),
                  "email": a.get("email", ""), "passwordEnabled": k in rows, "disabled": False,
                  "mustChangePassword": bool(a.get("until")), "oidc": bool(a.get("subject"))}
        for k, a in accounts.registered(state, rows).items() if a["workspace"] == user.workspace_id
    }
    path = user.var / "members.json"
    overrides = json.loads(path.read_text()) if path.exists() else {}
    for key in members:
        members[key].update(overrides.get(key, {}))
    if not members:
        members[user.id] = {"id": user.id, "role": user.role, "organizations": []}
    return members


@router.get("")
def settings(request: Request, user: Principal = Depends(principal)):
    user.require("admin", "manager")
    approval = workspace_policy.read(user.var, "approval")
    if user.role != "admin":
        return {"approval": approval}
    catalogue = providers.public(user.var)
    return {"members": list(membership(request.app.state, user).values()),
            "storage": "PostgreSQL" if repository(user.var) else "本机文件",
            "models": [{k: provider[k] for k in ("id", "label", "models", "hasKey") if k in provider}
                       for provider in catalogue["providers"]],
            "selection": catalogue.get("selected"), "organization": user.workspace_id,
            "approval": approval, "retention": workspace_policy.read(user.var, "storage"),
            "oidc": bool(os.getenv("FOUNDRY_OIDC_ISSUER"))}


class Versioned(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=0)


class Approval(Versioned):
    require_second_review: bool


class Storage(Versioned):
    trash_retention_days: int = Field(ge=0, le=3650)


def set_policy(user, name, body):
    with exclusive(user.var / ".policy.lock"):
        current = workspace_policy.read(user.var, name)
        if current["version"] != body.expected_version:
            raise HTTPException(409, "策略已更新，请刷新后核对")
        fields = body.model_dump(exclude={"expected_version"})
        result = workspace_policy.save(user.var, name, current["version"], fields)
        audit.record(user, "policy." + name, user.workspace_id, {**fields, "version": result["version"]})
    return result


@router.post("/approval")
def approval(body: Approval, user: Principal = Depends(principal)):
    user.require("admin", "manager")
    if user.role == "manager":
        user.require("manager")
    return set_policy(user, "approval", body)


@router.post("/storage")
def storage(body: Storage, user: Principal = Depends(principal)):
    user.require("admin")
    return set_policy(user, "storage", body)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=256)
    model: str = Field(min_length=1, max_length=256)
    expected_selection: dict[str, str] | None


@router.post("/models")
def models(body: Selection = Depends(model_center.command(Selection)), user: Principal = Depends(model_center.admin)):
    with exclusive(user.var / ".profiles.lock"):
        catalogue = providers.profiles(user.var)
        if providers.selection(catalogue) != body.expected_selection:
            raise HTTPException(409, "默认模型已改变，请刷新后核对")
        if not providers.available(catalogue, body.provider, body.model):
            raise HTTPException(422, "只能选择已启用的服务商和模型")
        selection = {"provider": body.provider, "model": body.model}
        providers.install(user.var, {**catalogue, "selected": selection})
        audit.record(user, "models.default", user.workspace_id, selection)
    return {"selection": selection}


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role: Literal["admin", "manager", "analyst", "viewer"]
    organizations: list[str] = Field(default_factory=list, max_length=256)


@router.post("/members/{member}")
def change(member: str, body: Update, request: Request, user: Principal = Depends(principal)):
    user.require("admin")
    if member == user.id:
        raise HTTPException(409, "不能给自己更改权限")
    state = request.app.state
    path = user.var / "members.json"
    with accounts.lock(state), exclusive(user.var / ".members.lock"):
        current = membership(state, user)
        if member not in current:
            raise HTTPException(404, "成员未登记")
        if "organizations" not in body.model_fields_set:
            body.organizations = current[member]["organizations"]
        if any(not s.strip() or len(s) > 128 for s in body.organizations):
            raise HTTPException(422, "组织范围无效")
        body.organizations = list(dict.fromkeys(s.strip() for s in body.organizations))
        overrides = json.loads(path.read_text()) if path.exists() else {}
        overrides[member] = {**overrides.get(member, {}), **body.model_dump()}
        write_json_atomic(path, overrides)
        state.sessions.revoke(user.var, member)
        audit.record(user, "membership.change", member, body.model_dump())
    return {"id": member, **body.model_dump()}


class Create(Update):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")
    email: str = Field(default="", max_length=254)


class Status(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    disabled: bool


@router.post("/accounts")
def create(body: Create, request: Request, user: Principal = Depends(principal)):
    user.require("admin")
    state = request.app.state
    email = body.email.strip().casefold()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(422, "邮箱格式无效")
    if any(not name.strip() or len(name) > 128 for name in body.organizations):
        raise HTTPException(422, "组织范围无效")
    account = {"id": body.id, "role": body.role, "workspace": user.workspace_id, "email": email,
               "organizations": list(dict.fromkeys(name.strip() for name in body.organizations))}
    with accounts.lock(state):
        rows = accounts.records(state)
        if body.id in membership(state, user):
            raise HTTPException(409, "该成员已登记")
        accounts.password_allowed(state, user.workspace_id, body.id, email, rows)
        row, password = accounts.temporary(account)
        rows[accounts.key(user.workspace_id, body.id)] = row
        path = user.var / "members.json"
        overrides = json.loads(path.read_text()) if path.exists() else {}
        overrides[body.id] = {"role": row["role"], "organizations": row["organizations"]}
        write_json_atomic(path, overrides)
        accounts.store(state, rows)
        audit.record(user, "account.created", body.id, {"role": body.role, "organizations": account["organizations"]})
    return {"temporaryPassword": password}


def other_member(state, user, member):
    if user.id == member:
        raise HTTPException(409, "不能在这里修改自己的账号")
    target = membership(state, user).get(member)
    if target is None:
        raise HTTPException(404, "成员未登记")
    return target


@router.post("/accounts/{member}/reset")
def reset(member: str, request: Request, user: Principal = Depends(principal)):
    user.require("admin")
    state = request.app.state
    with accounts.lock(state):
        target = other_member(state, user, member)
        if target["oidc"]:
            raise HTTPException(409, "请在组织身份系统中重置密码")
        rows = accounts.records(state)
        accounts.password_allowed(state, user.workspace_id, member, target["email"], rows)
        row, password = accounts.temporary({**target, "workspace": user.workspace_id})
        rows[accounts.key(user.workspace_id, member)] = row
        accounts.store(state, rows)
        state.sessions.revoke(user.var, member)
        audit.record(user, "password.reset", member)
    return {"temporaryPassword": password}


@router.post("/accounts/{member}/status")
def status(member: str, body: Status, request: Request, user: Principal = Depends(principal)):
    user.require("admin")
    state = request.app.state
    with accounts.lock(state), exclusive(user.var / ".members.lock"):
        target = other_member(state, user, member)
        path = user.var / "members.json"
        overrides = json.loads(path.read_text()) if path.exists() else {}
        overrides[member] = {"role": target["role"], "organizations": target["organizations"],
                             "disabled": body.disabled}
        write_json_atomic(path, overrides)
        state.sessions.revoke(user.var, member)
        audit.record(user, "account.disabled" if body.disabled else "account.enabled", member)
    return {"ok": True}


@router.get("/audit")
def log(user: Principal = Depends(principal)):
    user.require("admin", "manager")
    rows = audit.entries(user)
    return {"chain": audit.verify(rows), "rows": rows[-500:][::-1]}


def oidc(app):
    issuer = os.getenv("FOUNDRY_OIDC_ISSUER")
    if not issuer:
        @app.get("/api/auth/login")
        def unavailable():
            raise HTTPException(503, "尚未配置企业登录")
        return
    from authlib.integrations.starlette_client import OAuth
    from authlib.common.errors import AuthlibBaseError
    from authlib.oidc.core import UserInfo
    from starlette.middleware.sessions import SessionMiddleware
    try:
        from httpx2 import HTTPError
    except ImportError:
        from httpx import HTTPError
    origin = os.environ["FOUNDRY_PUBLIC_ORIGIN"].rstrip("/")
    if not issuer.startswith("https://") or not origin.startswith("https://"):
        raise RuntimeError("企业登录需要 HTTPS")
    app.state.local = False
    app.add_middleware(SessionMiddleware, secret_key=os.environ["FOUNDRY_SESSION_KEY"],
                       session_cookie="foundry_oidc", https_only=True, max_age=600)
    client = OAuth().register("foundry", server_metadata_url=issuer.rstrip("/") + "/.well-known/openid-configuration",
                              client_id=os.environ["FOUNDRY_OIDC_CLIENT_ID"],
                              client_secret=os.environ["FOUNDRY_OIDC_CLIENT_SECRET"],
                              client_kwargs={"scope": "openid", "code_challenge_method": "S256"})

    async def check_provider():
        try:
            metadata = await client.load_server_metadata()
        except (HTTPError, ValueError, AuthlibBaseError) as exc:
            raise HTTPException(503, "暂时无法连接企业身份提供方") from exc
        endpoints = ("authorization_endpoint", "token_endpoint", "jwks_uri")
        if metadata.get("issuer") != issuer or any(
            not str(metadata.get(key, "")).startswith("https://") for key in endpoints
        ):
            raise HTTPException(503, "企业身份提供方配置不符")

    @app.get("/api/auth/login")
    async def login(request: Request):
        await check_provider()
        return await client.authorize_redirect(request, origin + "/api/auth/callback")

    @app.get("/api/auth/callback")
    async def callback(request: Request):
        await check_provider()
        try:
            token = await client.authorize_access_token(request)
        except (AuthlibBaseError, ValueError) as exc:
            raise HTTPException(400, "企业登录未完成或已过期，请重新登录") from exc
        except HTTPError as exc:
            raise HTTPException(503, "暂时无法连接企业身份提供方") from exc
        # Authlib populates UserInfo only after validating the ID token and nonce.
        # A JSON field from the token endpoint alone is not an identity assertion.
        claims = token.get("userinfo")
        if not token.get("id_token") or not isinstance(claims, UserInfo) or not claims.get("sub") or claims.get("iss") != issuer:
            raise HTTPException(403, "身份提供方不符")
        account = next((a for a in app.state.accounts.values() if a.get("subject") == claims["sub"]), None)
        if account is None:
            raise HTTPException(403, "请联系管理员登记成员")
        response = RedirectResponse("/", status_code=303)
        with accounts.lock(app.state):
            issue(request, response, identity(app.state, account))
        return response
