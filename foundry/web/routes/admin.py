"""Membership, identity provider and audit endpoints."""
from __future__ import annotations

import json
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field

from foundry import workspace_policy
from foundry.agent_server import providers
from foundry.db import repository
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.web import audit
from foundry.web.deps import Principal, identity, issue, principal

router = APIRouter(prefix="/admin")


def membership(state, user):
    members = {a["id"]: {key: a.get(key, [] if key == "organizations" else None)
                          for key in ("id", "role", "organizations")}
               for a in state.accounts.values() if a["workspace"] == user.workspace_id}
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
def models(body: Selection, user: Principal = Depends(principal)):
    user.require("admin")
    with exclusive(user.var / ".profiles.lock"):
        catalogue = providers.profiles(user.var)
        if catalogue.get("selected") != body.expected_selection:
            raise HTTPException(409, "默认模型已改变，请刷新后核对")
        if not any(p["id"] == body.provider and any(m["modelId"] == body.model for m in p["models"])
                   for p in catalogue["providers"]):
            raise HTTPException(422, "只能选择管理员已在服务器登记的模型")
        selection = {"provider": body.provider, "model": body.model}
        providers.install(user.var, {**catalogue, "selected": selection})
        audit.record(user, "models.default", user.workspace_id, selection)
    return {"selection": selection}


class Update(BaseModel):
    role: Literal["admin", "manager", "analyst", "viewer"]
    organizations: list[str] = Field(default_factory=list, max_length=256)


@router.post("/members/{member}")
def change(member: str, body: Update, request: Request, user: Principal = Depends(principal)):
    user.require("admin")
    if member == user.id:
        raise HTTPException(409, "不能给自己更改权限")
    state = request.app.state
    path = user.var / "members.json"
    with exclusive(user.var / ".members.lock"):
        current = membership(state, user)
        if member not in current:
            raise HTTPException(404, "成员未登记")
        if "organizations" not in body.model_fields_set:
            body.organizations = current[member]["organizations"]
        if any(not s.strip() or len(s) > 128 for s in body.organizations):
            raise HTTPException(422, "组织范围无效")
        body.organizations = list(dict.fromkeys(s.strip() for s in body.organizations))
        overrides = json.loads(path.read_text()) if path.exists() else {}
        overrides[member] = body.model_dump()
        write_json_atomic(path, overrides)
        state.sessions.revoke(user.var, member)
        audit.record(user, "membership.change", member, body.model_dump())
    return {"id": member, **body.model_dump()}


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
        issue(request, response, identity(app.state, account))
        return response
