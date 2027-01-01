"""Local, workspace-scoped model evidence. Only check() contacts a provider."""
from __future__ import annotations

import asyncio
from contextlib import closing
from datetime import datetime, timedelta, timezone
import re
import sqlite3
from urllib.parse import urlsplit

import httpx
from pydantic import TypeAdapter

from foundry.agent_server import providers
from foundry.agent_server.endpoint_preflight import COMPATIBLE, preflight
from foundry.agent_server.model_catalogue import ModelId
from foundry.agent_server.model_usage import SHANGHAI
from foundry.errors import FoundryError
from foundry.locking import exclusive
from foundry.web import audit

_MODEL = TypeAdapter(ModelId)
_READ_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, FoundryError, sqlite3.Error)
_ADVICE = {
    "auth": "认证或授权失败，请核对服务商凭证和模型访问权限。",
    "rate_limit": "触发限流，请检查服务商配额并降低并发。",
    "timeout": "调用超时，请检查网络和服务商响应时间。",
    "network": "网络连接失败，请检查服务器出口和服务商可达性。",
    "service": "上游服务异常，请检查服务商状态。",
    "request": "请求被拒绝，请核对模型参数和接口兼容性。",
    "blocked": "请求被拦截，请核对内容策略。",
}


def _display_model(data, model):
    # Legacy catalogues can contain arbitrary identifiers. Never use labels,
    # provider URLs or credentials as display text.
    _MODEL.validate_python(model, strict=True)
    if re.search(r"(?i)^(?:sk-|pk-|AIza|bearer)|@|://|(?:^|/)\d{1,3}(?:\.\d{1,3}){3}", model):
        return None
    for row in data["providers"]:
        if providers.contains_credential(row, model):
            return None
        for field in ("baseUrl", "searchUrl"):
            host = urlsplit(row.get(field) or "").hostname
            if host and host in model.lower():
                return None
    return model


def _snapshot(user):
    root = user.var
    with exclusive(root / ".profiles.lock"):
        result = dict(status="unconfigured", model=None, enabledModels=0, providers=0,
                      lastTestAt=None, message="尚未配置默认模型。", revision=providers.revision(root))
        try:
            data = providers.profiles(root)
            enabled = [p for p in data["providers"] if p.get("enabled", True) is True]
            count = sum(m.get("enabled", True) is True for p in enabled for m in p["models"])
            choice = providers.selection(data)
            policy = data.get("policy") or {}
            result.update(providers=len(enabled), enabledModels=count,
                          hasTokenLimit=policy.get("monthlyTokenLimit") is not None,
                          hasCostLimit=policy.get("monthlyCostLimit") is not None)
            routes = {}
            for name in ("analysis", "draft", "fallback"):
                route = policy.get(name)
                if route:
                    routes[name] = ("所选模型未启用" if not providers.available(data, route.get("provider"), route.get("model"))
                                    else _display_model(data, route["model"]) or "已指定")
            result["routes"] = routes
            if not choice:
                result["message"] = ("请在调用策略中选择已启用的默认模型。" if count else
                                     "请先启用服务商和模型，再设置默认模型。")
                return result, None
            profile = providers.enabled_provider(data, choice["provider"])
            result["model"] = _display_model(data, choice["model"])
            # Static checks only. resolve()/validate_config() may perform DNS.
            providers.endpoint(profile)
            changed = datetime.fromtimestamp((root / "profiles.enc").stat().st_mtime, SHANGHAI)
            result.update(status="configured", message="默认模型已配置，近 24 小时内没有当前配置的有效连接记录。")
            return result, (profile, choice["model"], changed)
        except _READ_ERRORS:
            result.update(status="error", message="模型配置不可用，请检查模型目录和凭证存储。")
            return result, None


def verified_events(user):
    rows = audit.entries(user)
    audit.verify(rows)
    if any(row["workspace"] != user.workspace_id for row in rows):
        raise FoundryError("审计记录与工作空间不匹配")
    return rows


def _time(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed if parsed.tzinfo else None
    except (TypeError, ValueError):
        return None


def _tests(user, revision, provider, model):
    # Legacy test timestamps have second precision, so take the last event on ties.
    for row in reversed(verified_events(user)):
        details = row.get("details") or {}
        if row["target"] != user.workspace_id or type(details.get("ok")) is not bool:
            continue
        if row["action"] == "models.check" and details.get("revision") == revision:
            yield _time(details.get("checkedAt")), details["ok"], "目录检测", details.get("reason")
        elif (row["action"] == "models.test" and details.get("providerId") == provider
              and details.get("modelId") == model and details.get("revision") == revision):
            yield _time(details.get("checkedAt", row["at"])), details["ok"], "模型测试", None


def _ledger(root):
    # summary() initializes storage and only exposes the last 50 workspace
    # calls. Tests count toward usage but only their revision-bound audit
    # records can establish readiness, even if admission was delayed.
    return closing(sqlite3.connect((root / "model-usage.sqlite").as_uri() + "?mode=ro", uri=True))


def _calls(root, provider, model, since, now):
    if not (root / "model-usage.sqlite").is_file():
        return
    with _ledger(root) as db:
        rows = db.execute("""SELECT at, error FROM calls WHERE month IN (?,?) AND provider=? AND model=?
                             AND (purpose IS NULL OR purpose!='test')
                             AND (error IS NULL OR error!='cancelled') ORDER BY id DESC""",
                          (since.strftime("%Y-%m"), now.strftime("%Y-%m"), provider, model))
        for at, error in rows:
            stamp = _time(at)
            if stamp and since <= stamp <= now:
                yield stamp, error is None, "模型调用", error
                return


def monthly_calls(root):
    if not (root / "model-usage.sqlite").is_file():
        return 0, 0, None
    month = datetime.now(SHANGHAI).strftime("%Y-%m")
    with _ledger(root) as db:
        calls, failures = db.execute("SELECT count(*),count(error) FROM calls WHERE month=?", (month,)).fetchone()
        last = db.execute("""SELECT error FROM calls WHERE month=? AND error IS NOT NULL
                             AND error!='cancelled' ORDER BY id DESC LIMIT 1""", (month,)).fetchone()
        return calls, failures, _ADVICE.get(last[0]) if last else None


def status(user):
    result, selected = _snapshot(user)
    if not selected:
        return result
    profile, model, changed = selected
    now = datetime.now(SHANGHAI)
    since = max(changed, now - timedelta(hours=24))
    try:
        tests = _tests(user, result["revision"], profile["id"], model)
        calls = _calls(user.var, profile["id"], model, since, now)
        valid = (e for source in (tests, calls) for e in source if e[0] and since <= e[0] <= now)
        latest = max(valid, key=lambda e: e[0], default=None)
    except _READ_ERRORS:
        result["message"] = "默认模型已配置，检测或调用记录无法核实，请检查审计日志与使用情况。"
        return result
    if latest:
        at, ok, source, error = latest
        if ok:
            detail = "，清单包含默认模型，未验证推理。" if source == "目录检测" else "。"
        elif source == "目录检测":
            detail = "，清单中未找到默认模型。" if error == "missing" else "，请核对服务商配置、访问权限和网络。"
        else:
            detail = "。" + _ADVICE.get(error, "请在使用情况中核对失败原因。")
        result.update(status="connected" if ok else "error", lastTestAt=at.isoformat(),
                      message="最近一次" + source + ("成功" if ok else "失败") + detail)
    return result


async def _listed(config, model):
    await asyncio.to_thread(providers.validate_config, config)
    endpoint = providers.endpoint(config)
    if endpoint.local and endpoint.kind in COMPATIBLE:
        # General preflight also requests /props from these servers. Admin
        # checks are limited to the list endpoint, even on a trusted LAN.
        async with httpx.AsyncClient(headers=endpoint.request_headers(), trust_env=False,
                                     follow_redirects=False, timeout=2) as client:
            response = await client.get(endpoint.base_url + "/models")
            response.raise_for_status()
            payload = response.json()
            entries = payload.get("data", payload.get("models"))
            return any(isinstance(e, dict) and (e.get("id") or e.get("name")) == model for e in entries)
    return model in (await preflight(config))["models"]


async def check(user):
    result, selected = await asyncio.to_thread(_snapshot, user)
    if not selected:
        return result
    profile, model, _ = selected
    config = {k: v for k, v in profile.items() if k not in {"modelId", "models"}}
    reason = "unavailable"
    try:
        async with asyncio.timeout(12):
            reason = None if await _listed(config, model) else "missing"
    except Exception:
        # Never forward SDK/HTTP errors or an upstream model list.
        pass

    def finish():
        # The ciphertext revision binds this observation to one default
        # provider/model pair, including credentials. Do not label a new default.
        with exclusive(user.var / ".profiles.lock"):
            if providers.revision(user.var) == result["revision"]:
                details = dict(revision=result["revision"], ok=reason is None, reason=reason,
                               checkedAt=datetime.now(timezone.utc).isoformat())
                audit.record(user, "models.check", user.workspace_id, details)
        return status(user)

    return await asyncio.to_thread(finish)
