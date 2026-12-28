"""Run the real AgentScope loop with offline providers and server-owned tools."""
import asyncio
import importlib.util
import json
import sys
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from agentscope.event import ReplyEndEvent, ToolResultEndEvent, ToolResultTextDeltaEvent
from agentscope.formatter import AnthropicChatFormatter
from agentscope.message import Msg, TextBlock, ToolCallBlock, ToolResultState, UserMsg
from agentscope.model import ChatModelBase, ChatResponse
from agentscope.state import AgentState
from agentscope.tool import FunctionTool, ToolChunk
from test_finance_completion_fingerprint import ratio_case
from test_finance_saved_delivery import ratio_spec

from foundry.agent_server import middlewares as gates
from foundry.agent_server.agent import create_agent, current_tool_call
from foundry.finance_completion_operations import CompletionOperationStore
from foundry.finance_service import FinanceStore


@pytest.fixture
def contracts(monkeypatch):
    # The isolated PR-3 worktree predates the PR-2 Python mirror.
    if importlib.util.find_spec("foundry.tool_contracts") is not None:
        return
    root = Path(__file__).resolve().parents[1]
    profiles = json.loads((root / "dsh-plugin/package.json").read_text())["dsh"]["foundry"]["profiles"]

    def tools_for_seat(seat):
        if seat == "childTools":
            names = profiles["analysis"]["childTools"]
        elif seat == "author":
            names = ["read"]
        else:
            names = profiles[seat]["tools"] + profiles[seat].get("harnessTools", [])
        return [{"name": name, "mutates_state": name in {gates.SAVE, "analysis-save", "exit_plan_mode"}} for name in names]

    monkeypatch.setitem(sys.modules, "foundry.tool_contracts", SimpleNamespace(tools_for_seat=tools_for_seat))


pytestmark = pytest.mark.usefixtures("contracts")


class Script(ChatModelBase):
    """Only the network endpoint is scripted. Use SDK messages, events and tools."""
    model = "fixture-model"
    formatter = AnthropicChatFormatter()
    context_size = 32768
    max_continuations = 0
    provider = "offline"

    def __init__(self, *steps):
        self.steps = iter(steps)
        self.requests = []

    async def __call__(self, **kwargs):
        self.requests.append(deepcopy(kwargs))
        step = next(self.steps)
        if isinstance(step, Exception):
            raise step
        if callable(step):
            return step()
        return ChatResponse(content=step, is_last=True)

    async def count_tokens(self, messages, tools):
        return sum(len(m.get_text_content()) + 1 for m in messages)


def call(name=gates.SAVE, identity="save-call"):
    return ToolCallBlock(name=name, id=identity, input="{}")


def chunk(raw, **metadata):
    return ToolChunk(content=[TextBlock(text="工具结果已投影")],
                     metadata={"raw_json": json.dumps(raw, ensure_ascii=False), **metadata})


def projected(name, raw):
    if importlib.util.find_spec("foundry.model_result") is None:
        return chunk(raw)
    from foundry.model_result import project_tool_output

    view = project_tool_output(name, json.dumps(raw, ensure_ascii=False))
    return ToolChunk(content=[TextBlock(text=view["model_text"])],
                     metadata={**view["metadata"], "raw_json": view["raw_json"]})


def tool(name, func):
    return FunctionTool(func, name=name, description=name, input_schema={"type": "object", "properties": {}})


def make_agent(tmp_path, model, tools=(), **kwargs):
    return create_agent(model=model, tools=list(tools), session_id=kwargs.pop("session_id", "session"),
                        var_root=tmp_path / "var", seat=kwargs.pop("seat", "analysis"),
                        steering=kwargs.pop("steering", []), **kwargs)


async def run(agent, inputs=None):
    if inputs is None:
        inputs = UserMsg(name="user", id="user-one", content="核实数据并保存。")
    return [e async for e in agent.reply_stream(inputs, yield_final_msg=True)]


def results(events):
    return [e for e in events if isinstance(e, ToolResultEndEvent)]


def saved_result(status):
    complete = status == "complete"
    future = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    return {
        "id": "draft", "task_id": "task", "requirements_id": "req", "content_hash": "hash",
        "body": "private draft", "run_ids": ["run"], "quality": {"status": "pass" if complete else "pending"},
        "completion_operation_id": "op", "completion_operation_revision": 1,
        "completion_operation": {"id": "op", "task_id": "task", "session_id": "session",
                                 "current_revision": 1, "deadline_at": future,
                                 "status": "needs_review" if status in {"awaiting_manager", "needs_requirements"}
                                 else status},
        "completion": {"id": "receipt", "task_id": "task", "draft_id": "draft",
                       "draft_content_hash": "hash", "requirements_id": "req", "status": status,
                       "repair_allowed": status == "repair_available", "original_requirements_completed": complete,
                       "response_status": "complete" if complete else "ended_with_limitations",
                       "stop_reason": "complete" if complete else "verified_input_gap" if status == "awaiting_input"
                       else "no_progress"},
        "final_response": "已保存完成，仍待复核。" if complete else "已保存，原要求未完成。",
        "delivery_contract": {"draft_id": "draft", "receipt_id": "receipt", "completion_status": status},
    }


def proof_for(spec):
    saved = spec["saved_result"]
    return {"verified": True, "final_response": saved["final_response"], "bindings": {
        "session_id": "session", "task_id": "task", "request_key": spec["request_key"],
        "call_id": "save-call", "draft_id": "draft", "draft_content_hash": "hash",
        "receipt_id": "receipt", "requirements_id": "req", "run_ids": ["run"],
        "completion_status": saved["completion"]["status"], "deadline_at": saved["completion_operation"]["deadline_at"],
    }}


TERMINAL = ("complete", "awaiting_input", "same-step-tool", "prepare-public", "needs_review",
            "awaiting_manager", "needs_requirements")
DEGRADED = ("repair_available", "illegal-input-gap", "unverified", "verifier-error", "wrong-binding",
            "expired", "pending-user", "cancel", "projection-tamper", "deadline-at-finalize", "unproven-marker")


@pytest.mark.parametrize("mode", TERMINAL + DEGRADED)
def test_terminal_and_degraded_branches(tmp_path, monkeypatch, mode):
    status = mode if mode in {"awaiting_input", "needs_review", "awaiting_manager",
                              "needs_requirements", "repair_available"} else "complete"
    saved = saved_result("awaiting_input" if mode == "illegal-input-gap" else status)
    if mode == "illegal-input-gap":
        saved["completion"]["stop_reason"] = "no_progress"
    if mode == "expired":
        saved["completion_operation"]["deadline_at"] = "2000-01-01T00:00:00Z"
    steering, late = [], []

    def verify(root, session, verifier, spec):
        assert spec["request_key"] == "session:message:user-one:seq:1"
        if mode == "verifier-error":
            raise OSError("unavailable")
        if mode == "cancel":
            raise asyncio.CancelledError()
        if mode == "pending-user":
            steering.append("变更任务")
        if mode == "deadline-at-finalize":
            agent.deadline_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        proof = proof_for(spec)
        if mode == "unverified":
            proof["verified"] = False
        if mode == "wrong-binding":
            proof["bindings"]["call_id"] = "another-call"
        if mode == "projection-tamper":
            proof["final_response"] = "被改写的结果"
        return proof

    monkeypatch.setattr(gates, "_verify", verify)
    steps = [[call()], [TextBlock(text="模型虚构已完成")]]
    if mode == "same-step-tool":
        steps[0].append(call("analysis-save", "tail"))
    if mode == "prepare-public":
        steps.insert(0, [call("prepare_explanation", "prep")])
        steps[1].insert(0, TextBlock(text="All model checks pass."))
    model = Script(*steps)
    extra = {"final_delivery": {"status": "verified"}} if mode == "unproven-marker" else {}
    agent = make_agent(tmp_path, model, [
        tool(gates.SAVE, lambda: chunk(saved, **extra)),
        tool("analysis-save", lambda: late.append(True)),
        tool("prepare_explanation", lambda: chunk({})),
    ], steering=steering)
    events = asyncio.run(run(agent))
    deliveries = [e.metadata["final_delivery"] for e in results(events) if "final_delivery" in e.metadata]
    assert not late
    assert "private draft" not in str(events)
    assert "All model checks pass." not in str(events)
    assert not any(isinstance(e, ToolResultTextDeltaEvent) and "工具结果已投影" in e.delta
                   and e.tool_call_id == "save-call" for e in events)
    if mode in TERMINAL:
        assert len(model.requests) == (2 if mode == "prepare-public" else 1)
        delivery, = deliveries
        assert delivery["final_response_sha256"] == gates.digest(saved["final_response"])
        assert delivery["bindings"]["completion_status"] == status
        assert isinstance(events[-2], ReplyEndEvent) and events[-2].finished_reason == "completed"
        assert isinstance(events[-1], Msg) and events[-1] == agent.state.get_reply_message(agent.name)
        assert [m.role for m in agent.state.context] == ["user", "assistant"]
        restored = AgentState.model_validate_json(agent.state.model_dump_json())
        result = next(b for b in restored.context[-1].get_content_blocks("tool_result") if b.name == gates.SAVE)
        assert result.output == saved["final_response"] and result.metadata["final_delivery"] == delivery
        if mode == "same-step-tool":
            assert results(events)[-1].state == ToolResultState.DENIED
    else:
        assert not deliveries
        if mode == "repair_available":
            assert len(model.requests) == 2 and events[-1].get_text_content() == saved["final_response"]
        else:
            assert saved["final_response"] not in agent.state.model_dump_json()
        if mode == "cancel":
            assert events[-2].finished_reason == "interrupted"
        elif mode != "pending-user":
            assert "模型虚构已完成" not in str(events)


@pytest.mark.parametrize("tamper", [False, True])
def test_native_receipt_and_slow_save_fence_both_parallel_and_serial_tail(tmp_path, tamper):
    manager, _, run_record, _ = ratio_case(tmp_path)
    row = manager.task.record_session("session", role="analysis")
    store = FinanceStore(manager.task, snapshot_ids=row["snapshot_ids"], session_id="session",
                         context_revision=row["context_revision"], actor="assistant")
    spec = ratio_spec(store, run_record)
    late = []

    def persist():
        key, identity = current_tool_call()
        op = CompletionOperationStore(store.task, "session", store.allowed).begin(key)
        saved = store.save_completion_draft(op["id"], identity, spec)
        if tamper:
            saved["body"] = "篡改原稿"
        return saved

    async def save():
        await asyncio.sleep(.03)
        assert not late
        return projected(gates.SAVE, await asyncio.to_thread(persist))

    def tail():
        late.append(current_tool_call())
        return chunk({})

    model = Script([call(), call("analysis-state", "read"), call("analysis-save", "write")],
                   [TextBlock(text="未经核验的结论")])
    agent = make_agent(tmp_path, model, [tool(gates.SAVE, save), tool("analysis-save", tail),
                                         tool("analysis-state", tail)])
    events = asyncio.run(run(agent))
    first, *tails = results(events)
    if tamper:
        assert "final_delivery" not in first.metadata
        assert gates.UNVERIFIED in str(events)
    else:
        assert not late and len(model.requests) == 1
        assert [e.state for e in tails] == [ToolResultState.DENIED] * 2
        proof = first.metadata["final_delivery"]
        assert proof["bindings"]["run_hashes"][run_record["id"]]["output_hash"] == run_record["output_hash"]
        assert proof["final_response"] == agent.state.context[-1].get_content_blocks("tool_result")[0].output


@pytest.mark.parametrize("seat,allowed", [
    ("period", "lock"), ("f3", "query-locked"), ("analysis", "switch_tool_group"),
    ("author", "read"), ("child", "analysis-state"), ("childTools", "analysis-state"),
])
def test_roster_filters_schema_and_runtime(tmp_path, seat, allowed):
    seen = []
    names = {allowed, "switch_tool_group", "master-map-confirm", gates.SAVE}
    model = Script([call("master-map-confirm", "manager"), call(allowed, "yes")], [TextBlock(text="完毕")])
    agent = make_agent(tmp_path, model, [tool(name, lambda: seen.append(current_tool_call()[1]) or chunk({}))
                                         for name in names], seat=seat)
    asyncio.run(run(agent))
    offered = {s["function"]["name"] for s in model.requests[0]["tools"]}
    assert offered == ({allowed, gates.SAVE} if seat == "analysis" else {allowed})
    assert seen == ["yes"]
    if seat.startswith("child"):
        assert len(agent.permissions.contracts) == 45


def test_plan_requires_successful_exit_before_writing(tmp_path):
    writes = []
    outcomes = iter((ToolResultState.ERROR, ToolResultState.SUCCESS))

    def exit_plan():
        return ToolChunk(content=[TextBlock(text="计划")], state=next(outcomes))

    model = Script([call("exit_plan_mode", "fail"), call("analysis-save", "refused")],
                   [call("exit_plan_mode", "ok"), call("analysis-save", "accepted")], [TextBlock(text="结束")])
    agent = make_agent(tmp_path, model, [tool("exit_plan_mode", exit_plan),
        tool("analysis-save", lambda: writes.append(current_tool_call()[1]) or chunk({}))], plan_mode=True)
    events = asyncio.run(run(agent))
    assert writes == ["accepted"] and not agent.plan_mode
    assert results(events)[1].state == ToolResultState.DENIED
    assert "规划模式" in model.requests[0]["messages"][0].get_text_content()
    assert "规划模式" not in model.requests[-1]["messages"][0].get_text_content()


def test_expired_lease_removes_both_arguments_and_denies_hallucinated_calls(tmp_path):
    seen = []
    model = Script([call("analysis-state", "late")], [TextBlock(text="收尾")])
    agent = make_agent(tmp_path, model, [tool("analysis-state", lambda: seen.append(1))])
    agent.deadline_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
    events = asyncio.run(run(agent))
    assert not seen and results(events)[0].state == ToolResultState.DENIED
    assert len(model.requests) == 2
    assert all(r["tools"] is None and r["tool_choice"] is None for r in model.requests)


def test_registered_snapshots_are_not_shared_between_sessions(tmp_path):
    from foundry.errors import FoundryError
    from foundry.task import TaskStore

    root = tmp_path / "var"
    task = TaskStore(root).create(title="隔离")
    manager = FinanceStore(task)
    task.record_session("first", role="analysis")
    source = tmp_path / "later.json"
    source.write_text('[{"amount":1}]')
    added = manager.analysis.add_dataset(source, name="仅供第二会话")
    task.record_session("second", role="analysis")

    def read(store, dataset):
        return store._authorized_dataset(dataset)["id"]

    assert gates._verify(root, "second", read, added["id"]) == added["id"]
    with pytest.raises(FoundryError, match="outside this session"):
        gates._verify(root, "first", read, added["id"])


def test_parallel_results_do_not_borrow_a_later_tool_identity(tmp_path):
    waiting = asyncio.Event()
    identities = []

    async def prepare():
        before = current_tool_call()
        if before[1] == "first":
            await asyncio.wait_for(waiting.wait(), timeout=3)
        else:
            waiting.set()
        identities.append((before, current_tool_call()))
        count = {"kind": "model_checks", "run_id": before[1], "requirements_id": "req",
                 "template_id": "template", "scenario_id": "scenario", "output_hash": "hash"}
        return chunk({"task_id": "task", "structure_counts": [count],
                      "save_template_spec": {"run_ids": [before[1]], "requirements_id": "req"}})

    model = Script([call("prepare_explanation", "first"), call("prepare_explanation", "second")],
                   [TextBlock(text="完成读取。")])
    agent = make_agent(tmp_path, model, [tool("prepare_explanation", prepare)])
    asyncio.run(run(agent))
    assert len(identities) == 2 and all(before == after for before, after in identities)
    assert agent.finance["capture"]["run_id"] == "second"
    with pytest.raises(LookupError):
        current_tool_call()


def test_rewritten_projection_cannot_reuse_attached_proof(tmp_path, monkeypatch):
    saved = saved_result("complete")
    response = chunk(saved, model_result_render={
        "tool_name": gates.SAVE, "raw_stdout_sha256": gates.digest(json.dumps(saved, ensure_ascii=False)),
        "blocks": [{"text_sha256": gates.digest("其他投影")}],
    })
    monkeypatch.setattr(gates, "_verify", lambda *_: pytest.fail("mismatched projection reached verifier"))
    model = Script([call()], [TextBlock(text="声称完成")])
    agent = make_agent(tmp_path, model, [tool(gates.SAVE, lambda: response)])
    events = asyncio.run(run(agent))
    assert results(events)[0].state == ToolResultState.ERROR
    assert events[-1].get_text_content() == gates.UNVERIFIED
    assert saved["final_response"] not in str(events)


@pytest.mark.parametrize("change", ["deadline", "projection"])
def test_receipt_is_held_until_sdk_finalization(tmp_path, monkeypatch, change):
    from agentscope.middleware import MiddlewareBase

    class Intervene(MiddlewareBase):
        async def on_reply(self, agent, input_kwargs, next_handler):
            async for event in next_handler():
                if isinstance(event, ToolResultEndEvent) and "final_delivery" in event.metadata:
                    if change == "deadline":
                        agent.deadline_at = "2000-01-01T00:00:00Z"
                    else:
                        agent.terminal[0].output = "late replacement"
                yield event

    saved = saved_result("complete")
    monkeypatch.setattr(gates, "_verify", lambda root, session, verifier, spec: proof_for(spec))
    agent = make_agent(tmp_path, Script([call()], [TextBlock(text="已完成")]),
                       [tool(gates.SAVE, lambda: chunk(saved))], middlewares=[Intervene()])
    events = asyncio.run(run(agent))
    assert results(events)[0].state == ToolResultState.ERROR
    assert "final_delivery" not in results(events)[0].metadata
    assert events[-1].get_text_content() == gates.UNVERIFIED
    assert saved["final_response"] not in str(events)
