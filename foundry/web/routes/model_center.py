"""Admin-only catalogue API. Neither request bodies nor SDK errors enter the audit trail."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import TypeAdapter, ValidationError

from foundry.agent_server import model_catalogue as catalogue, providers
from foundry.agent_server.endpoint_preflight import preflight
from foundry.errors import FoundryError
from foundry.locking import exclusive
from foundry.web import audit
from foundry.web.deps import Principal, principal

router = APIRouter(prefix="/model-center")
_model_id = TypeAdapter(catalogue.ModelId)


def admin(user: Principal = Depends(principal)):
    user.require("admin")
    return user


def command(schema):
    """Validate privately. FastAPI's default 422 includes the rejected input."""
    adapter = TypeAdapter(schema)

    async def parse(request: Request, user: Principal = Depends(admin)):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 65536:
                raise HTTPException(413, "模型配置请求过大")
            body.extend(chunk)
        try:
            return adapter.validate_json(body)
        except ValidationError:
            raise HTTPException(422, "模型配置格式无效，请核对必填项、标识、参数和金额范围") from None

    return parse


def _version(root, expected=None):
    current = providers.revision(root)
    if expected is not None and current != expected:
        raise HTTPException(409, "模型目录已更新，请刷新后核对")
    return current


def _view(data, revision):
    try:
        return catalogue.view(data, revision)
    except (ValueError, KeyError, TypeError, AttributeError):
        raise FoundryError("模型目录格式有误，请检查服务器登记的配置") from None


@router.get("")
def read(user: Principal = Depends(admin)):
    with exclusive(user.var / ".profiles.lock"):
        return _view(providers.profiles(user.var), _version(user.var))


@router.post("")
def save(body=Depends(command(catalogue.Mutation)), user: Principal = Depends(admin)):
    with exclusive(user.var / ".profiles.lock"):
        revision = _version(user.var, body.revision)
        data = providers.profiles(user.var)
        if not providers.key_store_ready():
            raise FoundryError("请先在服务器配置模型密钥存储")
        details = catalogue.apply(data, body)
        result = _view(data, revision)
        # Migrate old choices to references only, dropping legacy extras.
        data.update(selected=result["selected"], policy=result["policy"])
        providers.install(user.var, data)
        result["revision"] = _version(user.var)
        audit.record(user, "models." + body.action, user.workspace_id, details)
    return result


def _config(root, body):
    # Bind the version to the exact config sent. Release the lock before network I/O.
    with exclusive(root / ".profiles.lock"):
        _version(root, body.revision)
        if isinstance(body, catalogue.Probe):
            return providers.resolve(root, body.providerId, body.modelId)
        config = providers.enabled_provider(providers.profiles(root), body.providerId)
        config.pop("modelId", None)
        providers.validate_config(config)
        return config


def _discovered(names, config):
    # Some compatible servers echo the request in errors or malformed lists.
    result = {}
    for name in names:
        if not isinstance(name, str) or providers.contains_credential(config, name):
            continue
        try:
            _model_id.validate_python(name, strict=True)
        except ValidationError:
            continue
        result[name] = None
    return list(result)


@router.post("/discover")
async def discover(body=Depends(command(catalogue.Discover)), user: Principal = Depends(admin)):
    config = await asyncio.to_thread(_config, user.var, body)
    started = time.monotonic()
    try:
        async with asyncio.timeout(12):
            response = await preflight(config)
        models = _discovered(response["models"], config)
    except Exception:
        await asyncio.to_thread(audit.record, user, "models.discover", user.workspace_id,
                                {"providerId": body.providerId, "ok": False})
        raise HTTPException(422, "无法获取模型清单，请检查服务地址、认证方式和访问权限") from None
    latency = round((time.monotonic() - started) * 1000)
    await asyncio.to_thread(audit.record, user, "models.discover", user.workspace_id,
                            {"providerId": body.providerId, "ok": True, "count": len(models)})
    return {"models": models, "latencyMs": latency}


@router.post("/test")
async def probe(body=Depends(command(catalogue.Probe)), user: Principal = Depends(admin)):
    config = await asyncio.to_thread(_config, user.var, body)
    # _config checked this revision under the catalogue lock before resolving
    # the credentials. Never attribute a late result to the current catalogue.
    details = {"providerId": body.providerId, "modelId": body.modelId, "revision": body.revision, "ok": False}
    failure = None
    try:
        from foundry.agent_server.model_probe import test_model
        result = await test_model(user.var, config)
        if result.get("ok") is not True or type(result.get("latencyMs")) is not int:
            raise ValueError
        details["ok"] = True
    except FoundryError as exc:
        # The probe supplies safe domain failures (including quota denials).
        failure = "测试调用失败，请检查模型和认证配置" if providers.contains_credential(config, str(exc)) else str(exc)
    except Exception:
        failure = "测试调用失败，请检查模型、服务地址和认证配置"
    finally:
        details["checkedAt"] = datetime.now(timezone.utc).isoformat()
        await asyncio.to_thread(audit.record, user, "models.test", user.workspace_id, details)
    await asyncio.to_thread(_version, user.var, body.revision)
    if failure is not None:
        raise HTTPException(422, failure)
    return {"ok": True, "latencyMs": result["latencyMs"]}


@router.get("/usage")
def usage(month: str | None = None, user: Principal = Depends(admin)):
    if month is not None and not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", month):
        raise HTTPException(422, "月份格式应为 YYYY-MM")
    from foundry.agent_server.model_usage import summary
    return summary(user.var, month)
