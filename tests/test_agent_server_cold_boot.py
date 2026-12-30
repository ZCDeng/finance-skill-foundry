import asyncio
import json
import subprocess
import sys

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from foundry.agent_server import server
from foundry.task import TaskStore


def test_short_command_keeps_agent_stack_lazy(tmp_path):
    code = """import sys
from foundry.cli import main
assert main(['--var', sys.argv[1], 'task-list']) == 0
assert not {'agentscope', 'grpc', 'aiohttp', 'tiktoken'} & sys.modules.keys()
"""
    subprocess.run([sys.executable, "-c", code, str(tmp_path)], check=True)


def test_session_transport(tmp_path, monkeypatch):
    from agentscope.event import (RequireExternalExecutionEvent, TextBlockDeltaEvent,
                                  ToolCallStartEvent)
    from agentscope.message import AssistantMsg, ToolCallBlock
    from agentscope.state import AgentState

    class Question:
        def __init__(self, state):
            self.state = state or AgentState()

        async def reply_stream(self, trigger, yield_final_msg):
            assert yield_final_msg
            if hasattr(trigger, "execution_results"):
                assert trigger.execution_results[0].id == "gemini_ts:private"
                assert self.state.context[0].name == "user"
                yield AssistantMsg("assistant", "已核对")
                return
            self.state.context.append(trigger)
            yield TextBlockDeltaEvent(reply_id="r", block_id="b", delta="未核实 9213")
            yield ToolCallStartEvent(reply_id="r", tool_call_id="gemini_ts:private",
                                     tool_call_name="ask_user_question")
            yield RequireExternalExecutionEvent(
                reply_id="r", tool_calls=[ToolCallBlock(
                    id="gemini_ts:private", name="ask_user_question", input='{"question":"期间？"}'
                )],
            )

    monkeypatch.setattr(server, "build_agent", lambda *args: Question(args[6]))

    async def run():
        root = tmp_path / "var"
        task = TaskStore(root).create(title="八月")
        headers = {"Authorization": "Bearer test"}
        async with TestClient(TestServer(server.create_app(root, "test"))) as client:
            assert (await client.get("/api/health")).status == 401
            assert (await client.get("/api/health", headers={**headers, "Origin": "null"})).status == 401
            assert (await client.get("/api/health", headers=headers)).status == 200
            assert (await client.get("/api/sessions/unknown", headers=headers)).status == 400
            response = await client.post("/api/sessions", headers=headers,
                                         json={"taskId": task.id, "role": "followup"})
            info = await response.json()
            assert info["seat"] == "f3"
            url = "/api/sessions/" + info["sessionId"]
            assert task.sessions()[0]["session_id"] == info["sessionId"]
            turn = {"model": {"apiKey": "secret-input"}, "text": "分析"}
            result = await client.post(url + "/turn", headers=headers, json=turn)
            data = await result.text()
            assert '"question"' in data and "9213" not in data and "private" not in data
            assert (await client.post(url + "/turn", headers=headers, json=turn)).status == 409
        async with TestClient(TestServer(server.create_app(root, "other"))) as client:
            assert (await client.get(url, headers=headers)).status == 401
            headers = {"Authorization": "Bearer other"}
            result = await client.post(url + "/answer", headers=headers,
                                       json={"answers": ["八月"], "model": {}})
            assert "已核对" in await result.text()
            history = await (await client.get(url, headers=headers)).json()
            assert history["pending"] == 0 and not history["running"]
            assert "private" not in json.dumps(history)
            assert history["events"][-1] == {"type": "text", "text": "已核对"}
        assert "secret-input" not in next((task.root / "conversations").glob("*.json")).read_text()

    asyncio.run(run())


def test_loopback_agent(tmp_path):
    async def run():
        root = tmp_path / "var"
        task = TaskStore(root).create(title="会话")
        requests = []

        async def model(request):
            body = await request.json()
            requests.append(body)
            chunk = {"id": "local", "object": "chat.completion.chunk", "model": "mock",
                     "created": 1, "choices": [{"index": 0, "finish_reason": "stop",
                     "delta": {"role": "assistant", "content": "已收到"}}]}
            return web.Response(text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                                content_type="text/event-stream")

        app = web.Application()
        app.router.add_post("/v1/chat/completions", model)
        headers = {"Authorization": "Bearer test"}
        async with TestServer(app) as llm, TestClient(TestServer(server.create_app(root, "test"))) as client:
            info = await (await client.post("/api/sessions", headers=headers,
                          json={"taskId": task.id, "role": "period"})).json()
            url = "/api/sessions/" + info["sessionId"] + "/turn"
            config = {"baseUrl": str(llm.make_url("/v1")), "modelId": "mock",
                      "type": "openai_compatible", "authMode": "none", "contextWindow": 65536}
            for message in ("测试开始", "请继续"):
                result = await client.post(url, headers=headers, json={"model": config, "text": message})
                body = await result.text()
                assert "已收到" in body, body
            assert len(requests) == 2
            assert "测试开始" in json.dumps(requests[-1], ensure_ascii=False)

    asyncio.run(run())


def test_legacy_provider_operation_uses_only_supplied_profile(tmp_path):
    data = {"settings": """
agent-default-model:
  provider: deepseek-official
  model: test
llm-pi-ai:
  providers:
    kimi-coding:
      apiKeyEnv: OTHER_KEY
      models:
        - {id: k3, contextWindow: 131072}
""", "credentials": "refs: {DEEPSEEK_API_KEY: first, OTHER_KEY: second}"}
    cmd = [sys.executable, "-m", "foundry.cli", "agent-serve", "--var", str(tmp_path),
           "--provider-operation", "import"]
    result = subprocess.run(cmd, text=True, input=json.dumps(data), capture_output=True, check=True)
    routes = json.loads(result.stdout)
    assert routes["selected"] == {"provider": "deepseek-official", "model": "test"}
    assert {p["id"]: p["apiKey"] for p in routes["providers"]} == {
        "deepseek-official": "first", "kimi-coding": "second",
    }
    assert routes["providers"][0]["models"][0]["contextWindow"] == 131072
    assert not result.stderr


def test_grouped_tool_budget_and_switch():
    from agentscope.tool import FunctionTool, Toolkit
    from foundry.agent_server.tool_groups import ToolPages, schema_cost, roster_mode
    import pytest

    with pytest.raises(ValueError):
        roster_mode("analysis", 32767)
    assert roster_mode("period", 8192) == "narrow"
    assert roster_mode("analysis", 32768) == "grouped"
    assert roster_mode("analysis", 65536) == "full"

    async def run():
        def query():
            """Read task facts."""
        tools = [FunctionTool(query, name=f"tool_{i}", description="查询账套数据" * 300)
                 for i in range(25)]
        stages = {t.name: ("intake" if i == 0 else "compute") for i, t in enumerate(tools)}
        pages = ToolPages(tools, stages)
        pages.toolkit = Toolkit(pages.initial())
        assert len(pages.pages["compute"]) > 1
        seen = set()
        for stage, group in pages.pages.items():
            for index in range(1, len(group) + 1):
                await pages.switch_tool_group(stage, index)
                schemas = await pages.toolkit.get_tool_schemas()
                assert schema_cost(schemas) < 12000
                seen.update(s["function"]["name"] for s in schemas)
        assert seen == {"switch_tool_group", *(tool.name for tool in tools)}
    asyncio.run(run())


def test_single_slot_children_defer_and_two_slots_reserve_the_foreground():
    from foundry.agent_server.subagents import InferenceSlots

    async def run(total):
        slots = InferenceSlots(total)
        release = asyncio.Event()

        async def work(_):
            await release.wait()

        await slots.enter()
        jobs = [asyncio.create_task(slots.wrap(work)(None)) for _ in range(2)]
        await asyncio.sleep(0)
        assert slots.background == total - 1
        await slots.leave()
        await asyncio.sleep(0)
        assert slots.background == 1
        release.set()
        await asyncio.gather(*jobs)
        assert slots.background == slots.foreground == 0

    asyncio.run(run(1))
    asyncio.run(run(2))


def test_chart_numbers_cross_sse_and_history_without_rounding_ledger():
    from decimal import Decimal
    from agentscope.event import ToolResultEndEvent
    from agentscope.message import ToolResultState
    from foundry.agent_server.protocol import PublicReply, encode_event

    value = Decimal("12345678901234567890.12345678")
    cards = [{"kind": "bridge", "bars": [{"value": value, "text": str(value)}]}]
    result = ToolResultEndEvent(reply_id="r", tool_call_id="c", state=ToolResultState.SUCCESS,
                                metadata={"presented": {"cards": cards}, "raw_json": "private"})
    event, = PublicReply().events(result)
    assert "private" not in json.dumps(event)
    assert json.loads(encode_event(event)[6:]) == event
    bar = event["cards"][0]["bars"][0]
    assert isinstance(bar["value"], float) and bar["text"] == str(value)
    assert cards[0]["bars"][0]["value"] is value


def test_optional_search_only_sends_queries_and_its_own_credential(monkeypatch):
    import httpx
    import pytest

    assert server.search_client({}) is None
    assert server.search_client({"apiKey": "model", "searchUrl": "https://example.invalid"}) is None
    with pytest.raises(ValueError):
        server.search_client({"searchUrl": "http://example.invalid", "searchKey": "secret"})

    async def handle(request):
        assert request.headers["Authorization"] == "Bearer only-search"
        assert json.loads(request.content) == {"queries": ["行业报告"]}
        return httpx.Response(200, json={"items": []})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    search = server.search_client({"apiKey": "model", "searchUrl": "https://example.invalid",
                                   "searchKey": "only-search"})
    assert asyncio.run(search(["行业报告"])) == {"items": []}


def test_concurrent_desktop_resume_uses_one_root_and_keeps_child_snapshot(tmp_path):
    async def run():
        root = tmp_path.resolve() / 'var'
        task = TaskStore(root).create(title="分析")
        async with TestClient(TestServer(server.create_app(root, "test"))) as client:
            async def resume():
                r = await client.post('/api/resume', headers={"Authorization": "Bearer test"},
                                      json={"taskId": task.id})
                assert r.status == 200
                return (await r.json())["sessionId"]

            one, two = await asyncio.gather(resume(), resume())
            assert one == two and len(task.sessions()) == 1
            task.record_session('child', role='analysis', parent_session_id=one)
            assert await resume() == one
            assert task.sessions()[-1]["session_id"] == "child"

    asyncio.run(run())


def test_aborted_or_failed_stream_persists_completed_tool_state(tmp_path):
    def sse(delta, finish):
        chunk = {"id": "local", "object": "chat.completion.chunk", "model": "mock",
                 "created": 1, "choices": [{"index": 0, "finish_reason": finish, "delta": delta}]}
        return web.Response(text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                            content_type="text/event-stream")

    async def verify_case(root, mode):
        task = TaskStore(root).create(title=f"中断-{mode}")
        requests = []
        second_step = asyncio.Event()
        failing = mode == "provider_error"

        async def model(request):
            body = await request.json()
            requests.append(body)
            if len(requests) == 1:
                return sse({"role": "assistant", "tool_calls": [{
                    "index": 0, "id": "call_create", "type": "function",
                    "function": {"name": "create", "arguments": "{}"},
                }]}, "tool_calls")
            if failing:
                return web.Response(status=400, text='{"error":{"message":"upstream failure"}}',
                                    content_type="application/json")
            if len(requests) == 2 and mode == "disconnect":
                await second_step.wait()
            return sse({"role": "assistant", "content": "已衔接"}, "stop")

        llm_app = web.Application()
        llm_app.router.add_post("/v1/chat/completions", model)
        headers = {"Authorization": "Bearer test"}
        app = server.create_app(root, "test")
        async with TestServer(llm_app) as llm, TestClient(TestServer(app)) as client:
            info = await (await client.post("/api/sessions", headers=headers,
                          json={"taskId": task.id, "role": "period"})).json()
            sid = info["sessionId"]
            base = f"/api/sessions/{sid}"
            config = {"baseUrl": str(llm.make_url("/v1")), "modelId": "mock",
                      "type": "openai_compatible", "authMode": "none", "contextWindow": 65536}
            if mode == "provider_error":
                first = await client.post(base + "/turn", headers=headers,
                                          json={"model": config, "text": "创建窗口"})
                body = await first.text()
                assert '"type":"error"' in body
                failing = False
            else:
                resp = await client.post(base + "/turn", headers=headers,
                                         json={"model": config, "text": "创建窗口"})
                seen = bytearray()
                while b'"type":"result"' not in seen:
                    chunk = await resp.content.readany()
                    assert chunk
                    seen.extend(chunk)
                resp.close()
                await asyncio.sleep(0.05)
                second_step.set()
                for _ in range(50):
                    state = await (await client.get(base, headers=headers)).json()
                    if not state["running"]:
                        break
                    await asyncio.sleep(0.02)
                assert state["events"][-1] == {"type": "stopped"}
            assert len(task.windows()) == 1
            resumed = await client.post(base + "/turn", headers=headers,
                                        json={"model": config, "text": "继续核对"})
            assert "已衔接" in await resumed.text()
            replayed = json.dumps(requests[-1]["messages"], ensure_ascii=False)
            assert "创建窗口" in replayed
            assert "call_create" in replayed
            assert task.windows()[0]["window_id"] in replayed

    async def run():
        await verify_case(tmp_path / "err", "provider_error")
        await verify_case(tmp_path / "disc", "disconnect")

    asyncio.run(run())


def test_edited_provider_destination_cleans_foreign_signatures(tmp_path):
    from agentscope.message import AssistantMsg, ThinkingBlock, ToolCallBlock, ToolResultBlock, ToolResultState
    from agentscope.state import AgentState
    from foundry.agent_server.middlewares import _sync_provider

    root = tmp_path / "var"
    task = TaskStore(root).create(title="切换供应商")
    info = server.register(root, {"taskId": task.id, "role": "period"})
    sid = info["sessionId"]
    state = AgentState(session_id=sid, context=[
        AssistantMsg("period", [
            ThinkingBlock(thinking="核对口径", signature="sig-gemini"),
            ToolCallBlock(id="gemini_ts:call1", name="create", input="{}"),
            ToolResultBlock(id="gemini_ts:call1", name="create", output="{}", state=ToolResultState.SUCCESS),
        ]),
    ])
    state.middle_context["finance"] = {
        "provider": server.provider_identity({"providerId": "route-1", "type": "gemini", "baseUrl": ""}),
    }
    edited = {
        "providerId": "route-1", "type": "openai_compatible", "baseUrl": "http://127.0.0.1:8080/v1/",
        "modelId": "local", "authMode": "none", "contextWindow": 65536,
    }
    agent = server.build_agent(root, sid, "period", server.workspace_for(root, task.id), edited, [], state)
    _sync_provider(agent, agent.model)
    blocks = agent.state.context[0].get_content_blocks()
    assert not (blocks[0].model_extra or {}).get("signature")
    assert not blocks[1].id.startswith("gemini_ts:")
    assert blocks[1].id == blocks[2].id


def test_limits_reuses_cached_slot_limiter_when_later_discovery_fails(tmp_path, monkeypatch):
    from foundry.agent_server import endpoint_preflight

    outcomes = iter([
        {"contextWindow": 32768, "totalSlots": 1},
        RuntimeError("endpoint busy"),
        {"contextWindow": 32768, "totalSlots": None},
    ])

    async def fake_preflight(_config):
        item = next(outcomes)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(endpoint_preflight, "preflight", fake_preflight)

    async def run():
        sessions = server.Conversations(tmp_path)
        config = {"type": "openai_compatible", "baseUrl": "http://127.0.0.1:8080/v1",
                  "modelId": "local", "authMode": "none", "contextWindow": 65536}
        first = await sessions.limits(dict(config))
        assert first is not None and first.total == 1
        second = await sessions.limits(dict(config))
        third = await sessions.limits(dict(config))
        assert second is first and third is first

    asyncio.run(run())


def test_persisted_child_events_record_spawning_parent_turn(tmp_path):
    async def run():
        root = tmp_path.resolve() / "var"
        task = TaskStore(root).create(title="多轮子任务")
        calls = 0

        def sse(delta, finish):
            chunk = {"id": "local", "object": "chat.completion.chunk", "model": "mock",
                     "created": 1, "choices": [{"index": 0, "finish_reason": finish, "delta": delta}]}
            return web.Response(text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                                content_type="text/event-stream")

        async def model(request):
            nonlocal calls
            calls += 1
            body = await request.json()
            last = body["messages"][-1]
            if calls == 1:
                return sse({"role": "assistant", "tool_calls": [{
                    "index": 0, "id": "call_delegate", "type": "function",
                    "function": {"name": "analysis-delegate", "arguments": json.dumps({
                        "mode": "spawn", "label": "核对", "prompt": "查子项",
                    })},
                }]}, "tool_calls")
            if last.get("content") == "查子项":
                return sse({"role": "assistant", "content": "第一轮子任务结果"}, "stop")
            return sse({"role": "assistant", "content": f"答复-{calls}"}, "stop")

        llm_app = web.Application()
        llm_app.router.add_post("/v1/chat/completions", model)
        headers = {"Authorization": "Bearer test"}
        async with TestServer(llm_app) as llm, TestClient(TestServer(server.create_app(root, "test"))) as client:
            info = await (await client.post("/api/sessions", headers=headers,
                          json={"taskId": task.id, "role": "analysis"})).json()
            sid = info["sessionId"]
            base = f"/api/sessions/{sid}"
            config = {"baseUrl": str(llm.make_url("/v1")), "modelId": "mock",
                      "type": "openai_compatible", "authMode": "none", "contextWindow": 65536}
            await (await client.post(base + "/turn", headers=headers,
                                     json={"model": config, "text": "第一轮"})).text()
            for _ in range(50):
                history = await (await client.get(base, headers=headers)).json()
                child_events = [e for e in history["events"] if e["type"] == "child"]
                if any(e["event"]["type"] == "end" for e in child_events):
                    break
                await asyncio.sleep(0.02)
            await (await client.post(base + "/turn", headers=headers,
                                     json={"model": config, "text": "第二轮"})).text()
            history = await (await client.get(base, headers=headers)).json()
            child_events = [e for e in history["events"] if e["type"] == "child"]
            assert child_events and all(e.get("turn") == 0 for e in child_events)
            assert any(e["event"] == {"type": "text", "text": "第一轮子任务结果"} for e in child_events)

    asyncio.run(run())


def test_real_tool_pages_fit_after_provider_reference_expansion(tmp_path):
    from foundry.agent_server.tool_groups import LIMIT, schema_cost
    from foundry.tool_contracts import tools_for_seat

    async def check():
        root = tmp_path / "var"
        task = TaskStore(root).create(title="工具页")
        sid = server.register(root, {"taskId": task.id, "role": "analysis"})["sessionId"]
        cfg = dict(type="openai_compatible", modelId="local", baseUrl="http://127.0.0.1:8000/v1",
                   authMode="none", contextWindow=32768)
        agent = server.build_agent(root, sid, "analysis", server.workspace_for(root, task.id), cfg, [], None)
        switch = await agent.toolkit.get_tool("switch_tool_group")
        from agentscope.message import ToolResultState
        for stage, target in (("compute", "analysis-script"), ("delivery", "prepare_explanation"),
                              ("delivery", "save_explanation_draft"), ("delivery", "analysis-draft")):
            result = await switch(stage=stage, tool=target)
            assert result.state == ToolResultState.SUCCESS
            schemas = await agent.toolkit.get_tool_schemas()
            wire, _ = agent.model._format_tools(schemas, None)
            assert target in {item["function"]["name"] for item in wire}
            assert schema_cost(wire) < LIMIT, target
        cfg["contextWindow"] = 65536
        full = server.build_agent(root, sid, "analysis", server.workspace_for(root, task.id), cfg, [], None)
        schemas = await full.toolkit.get_tool_schemas()
        names = {row["name"] for row in tools_for_seat("analysis")} - {"web_search"}
        assert {item["function"]["name"] for item in schemas} == names
        from foundry.agent_server.middlewares import SEATS
        from agentscope.message import SystemMsg
        wire, _ = full.model._format_tools(schemas, None)
        prompt = SystemMsg("finance", SEATS["analysis"])
        total = await full.model.count_tokens([prompt], schemas)
        assert total < full.context_config.trigger_ratio * full.model.context_size
        assert abs(total - await full.model.count_tokens([prompt]) - schema_cost(wire)) < 5
    asyncio.run(check())


def test_provider_budgets_preserve_every_contract_and_do_not_mutate_validators(tmp_path):
    from copy import deepcopy
    from agentscope.tool import RegisteredTool
    from foundry.agent_server.dispatcher import build_tools
    from foundry.agent_server.models import build_model
    from foundry.agent_server.token_counter import configure_offline
    from foundry.agent_server.tool_groups import LIMIT, ToolPages, full_roster, schema_cost
    from foundry.tool_contracts import tools_for_seat

    configure_offline()
    tools = build_tools(var_root=tmp_path, session_id="schema", seat="analysis",
                        workspace=tmp_path, search=lambda _: [])
    stages = {item["name"]: item["stage"] for item in tools_for_seat("analysis")}
    assert len(stages) == 92
    original = deepcopy({tool.name: tool.input_schema for tool in tools})

    def check_fields(source, projection):
        if isinstance(source, dict):
            assert set(source) - set(projection) <= {"description", "examples", "$comment"}
            for key, value in projection.items():
                if key in {"properties", "$defs"}:
                    assert set(value) == set(source[key])
                check_fields(source[key], value)
        elif isinstance(source, list):
            for left, right in zip(source, projection, strict=True):
                check_fields(left, right)
        else:
            assert source == projection

    for kind in ("openai_compatible", "polystrata_local", "openai", "anthropic", "deepseek",
                 "dashscope", "gemini", "zhipu", "moonshot", "minimax", "ollama"):
        config = dict(type=kind, modelId="local", baseUrl="http://127.0.0.1:8000/v1", authMode="none")
        model = build_model({**config, "contextWindow": 32768})
        pages = ToolPages(tools, stages, model)
        names = []
        for group in pages.pages.values():
            for page in group:
                raw = [RegisteredTool(t).get_tool_schema() for t in [pages.switch, *page]]
                wire, _ = model._format_tools(raw, None)
                assert schema_cost(wire) < LIMIT, kind
                for tool in page:
                    names.append(tool.name)
                    check_fields(original[tool.name], tool.input_schema)
        assert sorted(names) == sorted(stages)
        model = build_model({**config, "contextWindow": 65536})
        roster = full_roster(tools, model)
        assert {tool.name for tool in roster} == set(stages)
        for tool in roster:
            check_fields(original[tool.name], tool.input_schema)
        raw = [RegisteredTool(t).get_tool_schema() for t in roster]
        wire, _ = model._format_tools(raw, None)
        assert schema_cost(wire) < 65536 * 0.75, kind
    assert {tool.name: tool.input_schema for tool in tools} == original
