"""Server-owned workspace and identity. Only loopback development may auto-sign in."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import json
import os
import re
import secrets
import time
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response

from . import accounts, audit


@dataclass(frozen=True)
class Principal:
    var: Path
    id: str
    role: str = "manager"
    workspace_id: str = "default"
    actor: str = "manager"
    organizations: tuple[str, ...] = ()
    roles: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.roles:
            object.__setattr__(self, "roles", (self.role,))

    def require(self, *roles: str) -> None:
        if self.role not in roles or (roles == ("manager",) and self.actor != "manager"):
            raise HTTPException(403, "当前身份无权执行此操作")


@dataclass(frozen=True)
class Session:
    user: Principal
    csrf: str
    expires: float
    created: int = 0
    agent: str = ""
    revision: str = ""
    temporary: bool = False


def session(request: Request) -> Session:
    sid = request.cookies.get("foundry_session")
    state = request.app.state
    item = state.sessions.get(sid)
    if item and item.user.var != state.root:
        user = item.user
        rows = accounts.records(state)
        row = rows.get(accounts.key(user.workspace_id, user.id))
        # Local session stores on other workers may not have seen a revocation.
        try:
            active = registered_identity(state, user, rows)
        except HTTPException:
            active = None
        if active != user or (row or {}).get("revision", "") != item.revision:
            item = None
    if not item or item.expires <= time.time():
        state.sessions.pop(sid, None)
        raise HTTPException(401, "请先登录")
    return item


def principal(request: Request) -> Principal:
    return session(request).user


async def protect(request: Request):
    item = session(request)
    from foundry.identity import current
    request.state.principal = item.user
    action = request.method, request.url.path
    if request.method == "DELETE" and re.fullmatch(r"/api/account/devices/[0-9a-f]{64}", request.url.path):
        action = "DELETE", "/api/account/devices"
    if item.temporary and action not in {("POST", "/api/account/password"), ("DELETE", "/api/session")}:
        raise HTTPException(403, "请先修改临时密码")
    if item.user.organizations and action not in {
        ("POST", "/api/account/password"), ("POST", "/api/account/role"), ("GET", "/api/account/devices"),
        ("DELETE", "/api/account/devices"),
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
    if state.accounts or accounts.records(state):
        if not credentials.startswith("Bearer "):
            raise HTTPException(401, "请先登录")
        account = next((a for secret, a in state.accounts.items()
                        if secret and not a.get("subject") and secrets.compare_digest(credentials[7:].encode(), secret.encode())), None)
        if not account or account.get("password_only"):
            raise HTTPException(401, "登录凭证无效")
        with accounts.lock(state):
            if accounts.key(account["workspace"], account["id"]) in accounts.records(state):
                raise HTTPException(401, "登录凭证无效")
            return issue(request, response, identity(state, account))
    else:
        if (not state.local or request.url.hostname not in {"127.0.0.1", "localhost", "::1", "testserver"}
                or not request.client or request.client.host not in {"127.0.0.1", "::1", "testclient"}):
            raise HTTPException(401, "服务端未配置登录方式")
        user = Principal(state.root, "local-manager")
    return issue(request, response, user)


def identity(state, account, *, role=None):
    workspace = account["workspace"]
    if not all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", s) for s in (workspace, account["id"])):
        raise HTTPException(403, "无效工作空间或成员")
    root = state.root / "workspaces" / workspace / "var"
    path = root / "members.json"
    override = json.loads(path.read_text()).get(account["id"], {}) if path.exists() else {}
    member = accounts.membership(account, override)
    if member["disabled"]:
        raise HTTPException(403, "该账号已停用")
    role = member["role"] if role is None else role
    organizations = member["organizations"]
    if (role not in member["roles"] or not isinstance(organizations, (tuple, list))
            or any(not isinstance(name, str) or not name.strip() for name in organizations)):
        raise HTTPException(403, "成员角色或组织范围无效")
    return Principal(root, account["id"], role, workspace, human_actor(role),
                     tuple(dict.fromkeys(name.strip() for name in organizations)), tuple(member["roles"]))


def human_actor(role):
    return "manager" if role == "manager" else "assistant"


def registered_identity(state, user, rows, *, queued=False):
    # Distinct tokens for the same member may carry different organization
    # scopes. Never collapse them into one grant by taking the last token.
    row = rows.get(accounts.key(user.workspace_id, user.id))
    for account in (row,) if row else state.accounts.values():
        if account["workspace"] != user.workspace_id or account["id"] != user.id:
            continue
        try:
            active = identity(state, account, role=user.role)
        except HTTPException:
            continue
        if active == user or (queued and active.var == user.var and not active.organizations):
            return active
    raise HTTPException(403, "成员权限已改变，请重新登录")


def issue(request, response, user, *, password=None):
    user.var.mkdir(mode=0o700, parents=True, exist_ok=True)
    (user.var / "period_results").mkdir(exist_ok=True)
    now = int(time.time())
    until = (password or {}).get("until")
    expires = min(now + 900, until) if until else now + 28800
    item = Session(user, secrets.token_urlsafe(32), expires, now, request.headers.get("user-agent", "")[:256],
                   (password or {}).get("revision", ""), bool(until))
    return _install(request, response, item)


def switch_role(request, response, item, role):
    if role not in item.user.roles:
        raise HTTPException(403, "未获授该身份")
    user = replace(item.user, role=role, actor=human_actor(role))
    audit.record(item.user, "account.role.switched", user.id, {"from": item.user.role, "to": role})
    return _install(request, response, replace(item, user=user, csrf=secrets.token_urlsafe(32)))


def _install(request, response, item):
    state = request.app.state
    sid = secrets.token_urlsafe(32)
    state.sessions.pop(request.cookies.get("foundry_session"), None)
    state.sessions[sid] = item
    response.set_cookie("foundry_session", sid, httponly=True, secure=request.url.scheme == "https" or os.getenv("FOUNDRY_PUBLIC_ORIGIN", "").startswith("https:"),
                        samesite="strict", max_age=max(0, int(item.expires) - int(time.time())), path="/api")
    return describe(item)


def describe(item: Session):
    user = item.user
    return {"csrfToken": item.csrf, "user": {"id": user.id, "role": user.role, "roles": user.roles,
                                            "organizations": user.organizations},
            "workspaceId": user.workspace_id, "mustChangePassword": item.temporary,
            "passwordEnabled": bool(item.revision)}
