"""Use the actual AgentScope loop, provider adapter, child and streams, with offline endpoints."""
import asyncio
import json

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from agentscope.message import TextBlock, ToolCallBlock, UserMsg
from agentscope.model import ChatResponse, ChatUsage
import pytest

from foundry.agent_server import model_usage, server
from foundry.agent_server.openai_compat import OpenAICompatChatModel
from foundry.task import TaskStore


def route(name, url="https://example.invalid/v1"):
    return dict(providerId=f"service-{name}", modelId=name, baseUrl=url, contextWindow=65536,
                type="openai_compatible", authMode="none", inputPrice=1, outputPrice=3)


def sse(delta, finish="stop"):
    event = dict(id="offline", object="chat.completion.chunk", model="offline", created=1)
    content = {**event, "choices": [{"index": 0, "finish_reason": finish, "delta": delta}]}
    usage = {**event, "choices": [], "usage": dict(prompt_tokens=5, completion_tokens=3, total_tokens=8)}
    return web.Response(text=f"data: {json.dumps(content)}\n\ndata: {json.dumps(usage)}\n\ndata: [DONE]\n\n",
                        content_type="text/event-stream")


@pytest.mark.parametrize("fail_before_tool", [True, False])
def test_network_fallback_is_sticky_and_never_replays_tools_or_children(tmp_path, fail_before_tool):
    root = tmp_path / "var"
    task = TaskStore(root).create(title="模型计量")
    calls = []

    async def endpoint(request):
        payload = await request.json()
        model = payload["model"]
        child = payload["messages"][-1].get("content") == "子任务指令"
        calls.append((model, child))
        if child:
            return sse({"role": "assistant", "content": "已核对资料"})
        if fail_before_tool and model == "main":
            return web.json_response({"error": {"message": "private-service-error"}}, status=503)
        if len(calls) == 1 + fail_before_tool:
            return sse({"role": "assistant", "tool_calls": [{
                "index": 0, "id": "delegate", "type": "function",
                "function": {"name": "analysis-delegate", "arguments": json.dumps({
                    "mode": "spawn", "label": "核对", "prompt": "子任务指令",
                })},
            }]}, "tool_calls")
        if not fail_before_tool:
            return web.json_response({"error": {"message": "private-rate-error"}}, status=429)
        return sse({"role": "assistant", "content": "完成核对"})

    async def run():
        service = web.Application()
        service.router.add_post("/v1/chat/completions", endpoint)
        headers = {"Authorization": "Bearer test"}
        async with TestServer(service) as api, TestClient(TestServer(server.create_app(root, "test"))) as client:
            sid = server.register(root, {"taskId": task.id, "role": "analysis"})["sessionId"]
            url = str(api.make_url("/v1"))
            payload = dict(model=route("main", url), fallback=route("backup", url),
                           purpose="draft", text="private-user-input")
            reply = await client.post(f"/api/sessions/{sid}/turn", headers=headers, json=payload)
            text = await reply.text()
            assert "private-service-error" not in text and "private-rate-error" not in text
            for _ in range(100):
                if any(row["purpose"] == "child" for row in model_usage.summary(root)["recent"]):
                    break
                await asyncio.sleep(.02)

    asyncio.run(run())
    ledger = model_usage.summary(root)
    assert [model for model, child in calls if not child] == (
        ["main", "backup", "backup"] if fail_before_tool else ["main", "main"])
    assert sum(child for _, child in calls) == 1
    assert ledger["totals"]["calls"] == len(calls)
    assert ledger["totals"]["failures"] == 1
    assert ledger["totals"]["inputTokens"] == (len(calls) - 1) * 5
    assert ledger["totals"]["outputTokens"] == (len(calls) - 1) * 3
    assert ledger["totals"]["cost"] == pytest.approx((len(calls) - 1) * .000014)
    assert {r["purpose"] for r in ledger["recent"]} == {"child", "draft"}
    assert "private-" not in json.dumps(ledger)


@pytest.mark.parametrize("mode", ["early", "text", "tool", "cancel", "auth", "invalid", "both"])
def test_first_stream_failure_rules(tmp_path, monkeypatch, mode):
    root = tmp_path / "var"
    task = TaskStore(root).create(title="首次输出")
    sid = server.register(root, {"taskId": task.id, "role": "analysis"})["sessionId"]
    calls = []

    async def endpoint(self, name, messages, **kwargs):
        calls.append(name)
        if mode == "invalid":
            raise ValueError("format error")
        if mode == "auth":
            error = RuntimeError("secret")
            error.status_code = 401
            raise error
        if name == "backup":
            if mode == "both":
                raise ConnectionError("offline")
            return ChatResponse(content=[TextBlock(text="已核对")], is_last=True,
                                usage=ChatUsage(input_tokens=4, output_tokens=3, time=.01))

        async def stream():
            if mode == "cancel":
                raise asyncio.CancelledError
            if mode in {"text", "tool"}:
                block = (TextBlock(text="首段") if mode == "text" else
                         ToolCallBlock(id="first", name="analysis-state", input="{}"))
                yield ChatResponse(content=[block], is_last=False)
            raise TimeoutError("offline")
        return stream()

    monkeypatch.setattr(OpenAICompatChatModel, "_call_api", endpoint)
    agent = server.build_agent(root, sid, "analysis", server.workspace_for(root, task.id), route("main"),
                               [], None, purpose="analysis", fallback=route("backup"))
    agent.begin_request("req")
    agent.state.context.append(UserMsg("user", "问题"))

    async def run():
        if mode == "early":
            response = await agent._call_model(agent.state.context, [])
            assert response.content[0].text == "已核对"
            assert agent.finance["provider"] == server.provider_identity(route("backup"))
        else:
            expected = {"auth": RuntimeError, "invalid": ValueError, "cancel": asyncio.CancelledError,
                        "both": ConnectionError}.get(mode, TimeoutError)
            with pytest.raises(expected):
                await agent._call_model(agent.state.context, [])

    asyncio.run(run())
    assert calls == (["main", "backup"] if mode in {"early", "both"} else ["main"])
    data = model_usage.summary(root)
    assert data["totals"]["calls"] == len(calls)
    assert data["totals"]["failures"] == 1 + (mode == "both")
    if mode == "cancel":
        assert data["recent"][0]["error"] == "cancelled"


def test_turn_refuses_unpriced_model_before_inference_and_explains_quota(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet
    from foundry.agent_server import providers

    root = tmp_path / "var"
    task = TaskStore(root).create(title="额度")
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    providers.install(root, {"providers": [], "policy": {"monthlyCostLimit": 1}})
    sid = server.register(root, {"taskId": task.id, "role": "analysis"})["sessionId"]

    async def no_inference(*args, **kwargs):
        pytest.fail("unpriced model was called under cost quota")

    monkeypatch.setattr(OpenAICompatChatModel, "_call_api", no_inference)

    async def run():
        async with TestClient(TestServer(server.create_app(root, "test"))) as client:
            payload = dict(model=dict(route("main"), inputPrice=None), fallback=route("backup"), text="问题")
            result = await client.post(f"/api/sessions/{sid}/turn", headers={"Authorization": "Bearer test"},
                                       json=payload)
            body = await result.text()
            assert "单价" in body and "额度" in body
            assert model_usage.summary(root)["totals"]["calls"] == 0

    asyncio.run(run())


def test_cancelled_turn_stops_without_calling_backup(tmp_path, monkeypatch):
    root = tmp_path / "var"
    task = TaskStore(root).create(title="停止")
    sid = server.register(root, {"taskId": task.id, "role": "analysis"})["sessionId"]
    started = asyncio.Event()
    calls = []

    async def waiting(self, name, *args, **kwargs):
        calls.append(name)
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(OpenAICompatChatModel, "_call_api", waiting)

    async def run():
        async with TestClient(TestServer(server.create_app(root, "test"))) as client:
            headers = {"Authorization": "Bearer test"}
            payload = dict(model=route("main"), fallback=route("backup"), text="问题")
            base = f"/api/sessions/{sid}"
            result = await client.post(base + "/turn", headers=headers, json=payload)
            await asyncio.wait_for(started.wait(), timeout=5)
            stop = await client.post(base + "/stop", headers=headers)
            assert stop.status == 200
            body = await asyncio.wait_for(result.text(), timeout=5)
            assert '"type":"stopped"' in body and "interruption" not in body
            assert calls == ["main"]
            assert model_usage.summary(root)["recent"][0]["error"] == "cancelled"

    asyncio.run(run())
