"""Exercise publication, provider history and compaction through the real SDK."""
import asyncio
import json
from threading import Event

import pytest
from agentscope.event import (
    ExternalExecutionResultEvent,
    ReplyEndEvent,
    RequireExternalExecutionEvent,
    TextBlockDeltaEvent,
    ThinkingBlockDeltaEvent,
)
from agentscope.formatter import AnthropicChatFormatter, GeminiChatFormatter
from agentscope.message import AssistantMsg, TextBlock, ThinkingBlock, ToolResultBlock, ToolResultState, UserMsg
from agentscope.model import ChatResponse, FinishedReason
from agentscope.state import AgentState
from test_agent_terminal_delivery import Script, call, chunk, make_agent, projected, run, tool
from test_agent_terminal_delivery import contracts as contracts
from test_finance_professional_protocol import _template_case
from test_finance_public_check_semantics import ZERO_LIVE

from foundry.agent_server import middlewares as gates
from foundry.finance_service import FinanceStore

pytestmark = pytest.mark.usefixtures("contracts")


def public(events):
    return "".join(e.delta for e in events if isinstance(e, TextBlockDeltaEvent))


@pytest.fixture
def scenario(tmp_path):
    manager, _, _, initial = _template_case(tmp_path)
    row = manager.task.record_session("session", role="analysis")
    store = FinanceStore(manager.task, snapshot_ids=row["snapshot_ids"], session_id="session",
                         context_revision=row["context_revision"], actor="assistant")
    record = store.run_scenario({"scenario_id": initial["result"]["scenario_id"]})
    return store, record


def stream(blocks, reason=FinishedReason.COMPLETED):
    async def generate():
        # Even a divergent, unverified delta must not reach SSE.
        yield ChatResponse(content=[TextBlock(text="<thi")], is_last=False)
        yield ChatResponse(content=[TextBlock(text="nk>秘密</think>" + ZERO_LIVE)], is_last=False)
        yield ChatResponse(content=blocks, is_last=True, finished_reason=reason)
    return generate


@pytest.mark.parametrize("mode", ["normal", "steer", "followup", "tool-pending-user", "cancel", "max-tokens"])
def test_real_public_stream_and_request_races(tmp_path, scenario, mode, monkeypatch):
    store, record = scenario
    started, release = Event(), Event()
    checks, prepared, steering = [], [], []
    original = gates.verify_public_text

    def verify(service, spec):
        proof = original(service, spec)
        checks.append(proof)
        started.set()
        if mode not in ("normal", "max-tokens"):
            assert release.wait(10)
        return proof

    monkeypatch.setattr(gates, "verify_public_text", verify)
    blocks = [TextBlock(text="<thi"), TextBlock(text="nk>秘密</think>正在核对。\n" + ZERO_LIVE[:14]),
              TextBlock(text=ZERO_LIVE[14:] + "\n保留这行。")]
    if mode in ("normal", "tool-pending-user", "cancel", "max-tokens"):
        blocks.append(call("prepare_explanation", "prepare"))
    reason = FinishedReason.LENGTH if mode == "max-tokens" else FinishedReason.COMPLETED
    model = Script([call("finance_scenario_run", "scenario")], stream(blocks, reason),
                   [TextBlock(text="已收到。")])

    def prepare():
        prepared.append(True)
        return projected("prepare_explanation", store.prepare_explanation({"run_ids": [record["id"]]}))

    agent = make_agent(tmp_path, model, [tool("finance_scenario_run", lambda: projected("finance_scenario_run", record)),
                                         tool("prepare_explanation", prepare)], steering=steering)

    async def execute():
        task = asyncio.create_task(run(agent))
        if mode not in ("normal", "max-tokens"):
            try:
                assert await asyncio.to_thread(started.wait, 5)
                if mode == "cancel":
                    task.cancel()
                else:
                    steering.append("新要求" if mode != "followup" else "补充问题")
            finally:
                release.set()
        return await task

    events = asyncio.run(execute())
    assert checks and checks[0]["verified"] and checks[0]["status"] == "contradicted"
    assert ZERO_LIVE not in str(events) and "differences = 0" not in agent.state.model_dump_json()
    assert "秘密" not in public(events) and "<think>" not in public(events)
    if mode in ("normal", "max-tokens"):
        assert "正在核对。\n模型检查摘要存在与当前运行不符" in public(events)
        assert "\n保留这行。" in public(events)
        assert any(isinstance(e, ThinkingBlockDeltaEvent) and e.delta == "秘密" for e in events)
        assert bool(prepared) == (mode == "normal")
        end, = (e for e in events if isinstance(e, ReplyEndEvent))
        assert end.finished_reason == ("length" if mode == "max-tokens" else "completed")
        if prepared:
            assert agent.finance["capture"]["tool_name"] == "prepare_explanation"
            prompt = model.requests[-1]["messages"][0].get_text_content()
            assert record["id"] in prompt and "fixture-model" in prompt and "{{model}}" not in prompt
    else:
        assert not prepared and "正在核对" not in public(events)
        if mode != "cancel":
            assert not steering and "已收到。" in public(events)
            assert agent.finance["capture"] is None and agent.finance["seq"] == 2


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
def test_signed_replay_uses_actual_next_request_and_formatter(tmp_path, provider):
    signed = ThinkingBlock(thinking="original", signature="signed-thought", encrypted_content="ciphertext")
    identity = "gemini_ts:c2lnbmVk" if provider == "gemini" else "anthropic-call"
    model = Script(stream([signed, TextBlock(text=ZERO_LIVE), call("analysis-state", identity)]),
                   [TextBlock(text="下一步")])
    model.provider = provider
    agent = make_agent(tmp_path, model, [tool("analysis-state", lambda: chunk({}))])
    events = asyncio.run(run(agent))
    assert "尚未核实" in public(events)
    messages = model.requests[1]["messages"]
    thought, = messages[-1].get_content_blocks("thinking")
    assert thought.model_extra == {"signature": "signed-thought", "encrypted_content": "ciphertext"}
    formatter = AnthropicChatFormatter() if provider == "anthropic" else GeminiChatFormatter()
    wire = asyncio.run(formatter.format(messages))
    assert "differences = 0" not in str(wire)
    if provider == "anthropic":
        assert any(b.get("signature") == "signed-thought" for m in wire for b in m["content"] if isinstance(b, dict))
    else:
        assert any(p.get("thought_signature") == b"signed" and p["function_call"]["id"] == identity
                   for m in wire for p in m["parts"])
    state = AgentState.model_validate_json(agent.state.model_dump_json())
    other = Script([TextBlock(text="继续")])
    other.provider = "another-provider"
    resumed = make_agent(tmp_path, other, state=state)
    asyncio.run(run(resumed))
    history = other.requests[0]["messages"]
    assert all("signature" not in b.model_extra and "encrypted_content" not in b.model_extra
               for m in history for b in m.get_content_blocks("thinking"))
    ids = [b.id for m in history for b in m.get_content_blocks() if b.type in ("tool_call", "tool_result")]
    assert len(ids) == 2 and ids[0] == ids[1] and not ids[0].startswith("gemini_ts:")


def test_external_question_resumes_with_original_request(tmp_path):
    question = tool("ask_user_question", lambda: pytest.fail("external tool executed locally"))
    question.is_external_tool = True
    model = Script([call("ask_user_question", "question")], [TextBlock(text="已确认")])
    agent = make_agent(tmp_path, model, [question])
    parked = asyncio.run(run(agent))
    assert any(isinstance(e, RequireExternalExecutionEvent) for e in parked)
    assert not any(isinstance(e, ReplyEndEvent) for e in parked)
    restored = AgentState.model_validate_json(agent.state.model_dump_json())
    resumed = make_agent(tmp_path, model, [question], state=restored)
    answer = ExternalExecutionResultEvent(reply_id=restored.reply_id, execution_results=[
        ToolResultBlock(id="question", name="ask_user_question", output="八月", state=ToolResultState.SUCCESS)])
    events = asyncio.run(run(resumed, answer))
    assert public(events) == "已确认" and resumed.request_key == agent.request_key
    assert "八月" in str(model.requests[-1]["messages"])


@pytest.mark.parametrize("failure", [False, True])
def test_plain_summary_or_truncation_keeps_effective_authority(tmp_path, failure):
    from foundry.billing_detail import BillingDetailStore
    from foundry.task import TaskStore

    task = TaskStore(tmp_path / "var").create(title="压缩")
    task.record_session("session", role="analysis")
    detail = BillingDetailStore(task, actor="manager")
    detail.caliber_propose({})
    detail.caliber_confirm()
    detail.caliber_propose({})
    model = Script(RuntimeError("offline") if failure else stream([TextBlock(text="目标：保留已核实资料")]))
    model.context_size = 1024
    agent = make_agent(tmp_path, model)
    agent.finance.update(capture={"run_id": "run-current"}, delivery_guard="failed")
    agent.state.context.extend([UserMsg(name="user", content="早期资料" * 115),
                                AssistantMsg(name=agent.name, content="分析过程" * 95),
                                UserMsg(name="user", content="最后的问题")])
    asyncio.run(agent.compress_context())
    request, = model.requests
    assert request["tools"] is None and request["tool_choice"] is None
    assert ("历史已压缩" if failure else "目标：保留已核实资料") in agent.state.summary
    authority = json.loads(agent.state.summary.splitlines()[-1])
    assert authority["WindowFacts"]["task_id"] == task.id
    assert authority["caliber_version"] == 1 and authority["run_id"] == "run-current"
    assert authority["delivery_guard"] == "failed"
    assert [m.get_text_content() for m in agent.state.context] == ["最后的问题"]


def test_failed_or_misbound_proof_never_exposes_claims(tmp_path, monkeypatch):
    raw = {"id": "run", "task_id": "task", "session_id": "session", "requirements_id": "req",
           "context_revision": 1, "output_hash": "hash", "result": {"template_id": "t", "scenario_id": "s"}}
    attempts = []

    def mismatch(root, session, verifier, spec):
        attempts.append(spec)
        if len(attempts) == 1:
            raise OSError("offline")
        bindings = {**spec["capture"], "request_key": spec["request_key"], "nonce": "wrong",
                    "claim_semantics_version": gates.CLAIM_SEMANTICS_VERSION,
                    "authority": "server_current_native_checks",
                    "request_authority": "runtime_must_verify_current_request_and_capture"}
        return gates._public_text_result(spec["text"], bindings=bindings)

    monkeypatch.setattr(gates, "_verify", mismatch)
    model = Script([call("finance_scenario_run", "run")],
                   [TextBlock(text=ZERO_LIVE), call("analysis-state", "read")],
                   [TextBlock(text=ZERO_LIVE), call("analysis-refresh", "refresh")],
                   [TextBlock(text=ZERO_LIVE)])
    agent = make_agent(tmp_path, model, [tool("finance_scenario_run", lambda: chunk(raw)),
                                         tool("analysis-state", lambda: chunk({})),
                                         tool("analysis-refresh", lambda: chunk({}))])
    events = asyncio.run(run(agent))
    assert len(attempts) == 2 and agent.finance["capture"] is None
    assert public(events).count("尚未核实") == 3 and ZERO_LIVE not in str(events)


def test_compaction_preserves_unfinished_call_and_matching_reply(tmp_path):
    model = Script([TextBlock(text="早期操作已完成")])
    model.context_size = 1024
    agent = make_agent(tmp_path, model)
    agent.state.reply_id = "active"
    agent.state.context.append(AssistantMsg(name=agent.name, id="active", content=[
        TextBlock(text="过程" * 470), call("analysis-state", "old"),
        ToolResultBlock(id="old", name="analysis-state", output="完成", state=ToolResultState.SUCCESS),
        call("ask_user_question", "pending"),
    ]))
    asyncio.run(agent.compress_context())
    assert [c.id for c in agent.state.get_unfinished_tool_calls(agent.name)] == ["pending"]
    current = agent.state.get_reply_message(agent.name)
    assert "过程" not in current.get_text_content()
    assert {r.id for r in current.get_content_blocks("tool_result")} <= {
        c.id for c in current.get_content_blocks("tool_call")
    }
