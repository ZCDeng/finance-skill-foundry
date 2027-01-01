"""Password records live outside workspace data and never enter member projections."""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import time
import unicodedata
from typing import Literal, get_args

from fastapi import HTTPException

from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive

TEMP_LIFETIME = 24 * 3600
_COST = dict(n=2**15, r=8, p=3, maxmem=64 * 1024**2)
_slots = threading.BoundedSemaphore(2)
_log = logging.getLogger(__name__)
Role = Literal["admin", "manager", "analyst", "viewer"]


def roles_for(account):
    """The login role is always first. A legacy row grants only that role."""
    primary = account.get("role")
    extra = account.get("roles", ())
    if (not isinstance(extra, (list, tuple))
            or any(role not in get_args(Role) for role in (primary, *extra))):
        raise HTTPException(403, "成员角色无效")
    return tuple(dict.fromkeys((primary, *extra)))


def membership(account, override):
    # A legacy role override must not inherit extra grants from the login record.
    source = override if "role" in override else account
    roles = list(roles_for(source))
    return {"role": roles[0], "roles": roles,
            "organizations": override.get("organizations", account.get("organizations", [])),
            "disabled": account.get("disabled", False) or override.get("disabled", False)}


def _directory(state):
    base = state.root / ".auth"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return base


def lock(state):
    return exclusive(_directory(state) / "accounts.lock")


def records(state):
    path = state.root / ".auth" / "accounts.json"
    return json.loads(path.read_text()) if path.exists() else {}


def store(state, rows):
    write_json_atomic(_directory(state) / "accounts.json", rows)


def key(workspace, member):
    return workspace + "/" + member


def registered(state, rows):
    return {**{key(a["workspace"], a["id"]): a for a in state.accounts.values()}, **rows}


def password_allowed(state, workspace, member, email, rows):
    other = [a for k, a in registered(state, rows).items() if k != key(workspace, member)]
    names = {member.casefold()}
    if email:
        names.add(email.casefold())
    if member.casefold() in {"local-manager", "system-bootstrap"}:
        raise HTTPException(422, "请更换用户名")
    if any(names.intersection({a["id"].casefold(), a.get("email", "").casefold()}) for a in other):
        raise HTTPException(409, "用户名或邮箱已占用，请更换")


def lookup(rows, login):
    name = login.strip().casefold()
    if name:
        return next((a for a in rows.values() if a["id"].casefold() == name
                     or a.get("email", "").casefold() == name), None)


def _derive(password, salt):
    if not _slots.acquire(timeout=2):
        raise HTTPException(429, "登录请求较多，请稍后再试")
    try:
        raw = unicodedata.normalize("NFC", password).encode("utf-8")
        return hashlib.scrypt(raw, salt=bytes.fromhex(salt), **_COST).hex()
    finally:
        _slots.release()


def verify(row, password):
    expected = row["digest"] if row else "0" * 128
    actual = _derive(password, row["salt"] if row else "0" * 32)
    return secrets.compare_digest(expected, actual) and row is not None


def changed(row, password, *, temporary=False):
    password = unicodedata.normalize("NFC", password)
    if not 15 <= len(password) <= 128 or not password.strip():
        raise HTTPException(422, "密码须为 15 至 128 个字符，不能全为空格")
    weak = {"password1234567", "password12345678", "password123456789", "123456789012345",
            "1234567890123456", "12345678901234567890", "qwertyuiopasdfgh", "fa foundry",
            "financefoundry", "letmein123456789", row["id"].casefold(), row.get("email", "").casefold()}
    if password.strip().casefold() in weak or len(set(password)) == 1:
        raise HTTPException(422, "该密码过于常见或容易猜测，请换一个")
    salt = secrets.token_hex(16)
    return {**row, "revision": secrets.token_hex(16), "salt": salt, "digest": _derive(password, salt),
            "until": int(time.time()) + TEMP_LIFETIME if temporary else 0}


def temporary(account):
    password = secrets.token_urlsafe(18)
    row = {k: account[k] for k in ("workspace", "id", "role", "roles", "organizations", "email") if k in account}
    return changed(row, password, temporary=True), password


def available(state):
    rows = records(state)
    return any(not a.get("subject") and not a.get("password_only") and key(a["workspace"], a["id"]) not in rows
               for a in state.accounts.values())


class Limited(HTTPException):
    def __init__(self, wait, first):
        super().__init__(429, "尝试次数过多，请稍后再试", headers={"Retry-After": str(wait)})
        self.first = first


def rate_limit(state, name, client):
    """Reserve attempts before verifying. All API workers share the same short window."""
    now = int(time.time())
    path = _directory(state) / "limits.json"
    with exclusive(path.with_suffix(".lock")):
        table = json.loads(path.read_text()) if path.exists() else {}
        table = {k: v for k, v in table.items() if v[0] > now}
        for label, limit, seconds in (("source:" + client, 120, 60), ("user:" + name, 8, 300)):
            identifier = hashlib.sha256(label.encode()).hexdigest()
            counter = table.setdefault(identifier, [now + seconds, 0])
            if counter[1] >= limit:
                first = counter[1] == limit
                if first:
                    _log.warning("Login rate limited %s", identifier[:16])
                    counter[1] += 1
                write_json_atomic(path, table)
                raise Limited(counter[0] - now, first)
            counter[1] += 1
        write_json_atomic(path, table)
    return identifier


def success(state, identifier):
    path = _directory(state) / "limits.json"
    with exclusive(path.with_suffix(".lock")):
        table = json.loads(path.read_text())
        table.pop(identifier, None)
        write_json_atomic(path, table)
