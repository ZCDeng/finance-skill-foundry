"""Server-owned workspace and identity. Only loopback development may auto-sign in."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response


@dataclass(frozen=True)
class Principal:
    var: Path
    id: str
    role: str = "manager"
    workspace_id: str = "default"
    actor: str = "manager"
    organizations: tuple[str, ...] = ()

    def require(self, *roles: str) -> None:
        if self.role not in roles or (roles == ("manager",) and self.actor != "manager"):
            raise HTTPException(403, "当前身份无权执行此操作")


@dataclass(frozen=True)
class Session:
    user: Principal
    csrf: str
    expires: float


def session(request: Request) -> Session:
    sid = request.cookies.get("foundry_session")
    item = request.app.state.sessions.get(sid)
    if not item or item.expires <= time.time():
        request.app.state.sessions.pop(sid, None)
        raise HTTPException(401, "请先登录")
    return item


def principal(request: Request) -> Principal:
    return session(request).user


async def protect(request: Request):
    item = session(request)
    from foundry.identity import current
    request.state.principal = item.user
    if item.user.organizations and (request.method, request.url.path) not in {
        ("DELETE", "/api/session"), ("GET", "/api/integrations/me"),
        ("POST", "/api/integrations/subscriptions"), ("GET", "/api/integrations/figures"),
        ("GET", "/api/scoped/periods"), ("GET", "/api/scoped/analysis"),
        ("GET", "/api/scoped/export"), ("POST", "/api/scoped/collection"), ("POST", "/api/scoped/ask"),
        ("POST", "/api/scoped/aging"),
    }:
        raise HTTPException(403, "该入口包含跨组织明细，请使用授权范围内的报表")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        token = request.headers.get("x-csrf-token", "")
        if not secrets.compare_digest(item.csrf.encode(), token.encode()):
            raise HTTPException(403, "请求凭证失效，请刷新页面")
    token = current.set(item.user)
    try:
        yield
    finally:
        current.reset(token)


def check_origin(request: Request):
    origin = request.headers.get("origin")
    if request.url.path == "/api/auth/callback" and request.method == "GET":
        return
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "跨站请求被拒绝")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "来源与服务地址不符")


def open_session(request: Request, response: Response):
    state = request.app.state
    credentials = request.headers.get("authorization", "")
    if not credentials and request.cookies.get("foundry_session"):
        try:
            return describe(session(request))
        except HTTPException:
            pass
    if state.accounts:
        if not credentials.startswith("Bearer "):
            raise HTTPException(401, "请先登录")
        account = next((a for secret, a in state.accounts.items()
                        if secret and not a.get("subject") and secrets.compare_digest(credentials[7:].encode(), secret.encode())), None)
        if not account:
            raise HTTPException(401, "登录凭证无效")
        user = identity(state, account)
    else:
        if (not state.local or request.url.hostname not in {"127.0.0.1", "localhost", "::1", "testserver"}
                or not request.client or request.client.host not in {"127.0.0.1", "::1", "testclient"}):
            raise HTTPException(401, "服务端未配置登录方式")
        user = Principal(state.root, "local-manager")
    return issue(request, response, user)


def identity(state, account):
    workspace = account["workspace"]
    if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", s) for s in (workspace, account["id"])):
        raise HTTPException(403, "无效工作空间或成员")
    root = state.root / "workspaces" / workspace / "var"
    path = root / "members.json"
    if path.exists():
        account = {**account, **json.loads(path.read_text()).get(account["id"], {})}
    role = account["role"]
    organizations = account.get("organizations", ())
    if (role not in {"manager", "admin", "analyst", "viewer"} or not isinstance(organizations, (tuple, list))
            or any(not isinstance(name, str) or not name.strip() for name in organizations)):
        raise HTTPException(403, "成员角色或组织范围无效")
    return Principal(root, account["id"], role, workspace, "manager" if role == "manager" else "assistant",
                     tuple(dict.fromkeys(name.strip() for name in organizations)))


def issue(request, response, user):
    state = request.app.state
    user.var.mkdir(mode=0o700, parents=True, exist_ok=True)
    (user.var / "period_results").mkdir(exist_ok=True)
    sid = secrets.token_urlsafe(32)
    item = Session(user, secrets.token_urlsafe(32), time.time() + 28800)
    state.sessions.pop(request.cookies.get("foundry_session"), None)
    state.sessions[sid] = item
    response.set_cookie("foundry_session", sid, httponly=True, secure=request.url.scheme == "https" or os.getenv("FOUNDRY_PUBLIC_ORIGIN", "").startswith("https:"),
                        samesite="strict", max_age=28800, path="/api")
    return describe(item)


def describe(item: Session):
    user = item.user
    return {"csrfToken": item.csrf, "user": {"id": user.id, "role": user.role, "organizations": user.organizations},
            "workspaceId": user.workspace_id}
