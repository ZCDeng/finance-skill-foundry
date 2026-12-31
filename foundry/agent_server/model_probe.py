"""One bounded inference with the same provider adapter used by the assistant."""
from __future__ import annotations

import asyncio
from pathlib import Path
from time import monotonic

from foundry.errors import FoundryError


def _diagnosis(exc: Exception) -> str:
    # Provider bodies, URLs and exceptions can include the request credentials.
    status = getattr(exc, "status_code", None)
    if status in (401, 403):
        return "认证失败，请核对密钥和模型访问权限。"
    if status == 404:
        return "服务或模型不存在，请核对 API 地址和模型 ID。"
    if status == 429:
        return "服务商限流或额度不足，请稍后重试。"
    if status in (400, 422):
        return "服务商拒绝了请求，请核对协议、模型 ID 和推理参数。"
    if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
        return "测试超时，请检查服务状态和网络连接。"
    if isinstance(status, int) and 500 <= status < 600:
        return "模型服务暂时不可用，请稍后重试。"
    return "未获得有效回复，请核对服务地址、模型协议和推理参数。"


async def test_model(root: Path, config: dict) -> dict:
    from agentscope.message import UserMsg
    from .models import build_model
    from .model_usage import measured_call

    async def invoke():
        async with asyncio.timeout(25):
            adapter = build_model(config, probe=True)
            try:
                response = await adapter([UserMsg("user", "Reply with just the word OK.")])
                if not any(getattr(block, "text", "").strip() for block in response.content):
                    raise ValueError("empty test response")
                return response
            finally:
                transport = adapter.client_kwargs.get("http_client")
                if transport is not None:
                    await transport.aclose()

    start = monotonic()
    try:
        await measured_call(root, config, "test", invoke)
    except FoundryError:
        raise
    except Exception as exc:
        raise FoundryError(_diagnosis(exc)) from None
    return {"ok": True, "latencyMs": round((monotonic() - start) * 1000)}
