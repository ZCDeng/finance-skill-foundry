"""Integration tests against the installed AgentScope toolkit and real Foundry stores."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import threading
from types import SimpleNamespace

import pytest
from agentscope.agent import Agent
from agentscope.event import ExternalExecutionResultEvent, RequireExternalExecutionEvent, ToolResultEndEvent
from agentscope.formatter import AnthropicChatFormatter
from agentscope.model import ChatModelBase, ChatResponse
from agentscope.message import (
    AssistantMsg, TextBlock, ToolCallBlock, ToolResultBlock, ToolResultState, UserMsg,
)
from agentscope.state import AgentState
from agentscope.tool import FunctionTool, Toolkit

from foundry import model_result
from foundry.agent_server import agent
from foundry.agent_server.dispatcher import build_tools
from foundry.agent_server.subagents import agent_delegate, fork_context
from foundry.analysis import AnalysisStore
from foundry.analysis_jobs import JobStore
from foundry.context import resolve_context
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.method_skills import METHOD_ENTRY_IDS
from foundry.resources import fixture_root
from foundry.runner import runner_capabilities
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat
from foundry.window import Window


@pytest.fixture
def session(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="管理利润")
    workspace = tmp_path / "workspace" / task.id
    workspace.mkdir(parents=True)
    task.record_session("parent", role="analysis", workspace_path=workspace)
    task.record_session("other", role="analysis", workspace_path=workspace)
    return task, workspace


def _tools(session, owner="parent", seat="analysis", **options):
    task, workspace = session
    return {t.name: t for t in build_tools(var_root=task.store.var_root, session_id=owner, seat=seat,
                                           workspace=workspace, **options)}


def _text(chunk):
    assert chunk.state == ToolResultState.SUCCESS, chunk.content
    return chunk.content[0].text


def _json(chunk):
    return json.loads(_text(chunk))


def _error(chunk, match=""):
    assert chunk.state == ToolResultState.ERROR, chunk
    assert match in chunk.content[0].text, chunk.content


def _call(name, call_id, **args):
    return ToolCallBlock(name=name, id=call_id, input=json.dumps(args))


def _parent():
    state = AgentState(session_id="parent")
    state.context = [
        UserMsg("manager", "检查差异"),
        AssistantMsg("analyst", [
            TextBlock(text="查一下"),
            _call("analysis-state", "gemini_ts:paired"),
            ToolResultBlock(id="gemini_ts:paired", name="analysis-state", output="done", state="success"),
            _call("analysis-delegate", "forking", prompt="对比", label="子任务", mode="fork"),
            _call("analysis-state", "trailing"),
        ], id=state.reply_id),
    ]
    return state


async def _wait(tools, job):
    async with asyncio.timeout(15):
        while True:
            current = _json(await tools["analysis-job-output"](job=job["id"]))
            if current["status"] in {"completed", "failed", "cancelled"}:
                return current
            await asyncio.sleep(0.02)


def test_real_rosters_and_batching(session):
    async def run():
        for seat, count in (("period", 11), ("f3", 1), ("analysis", 81), ("child", 45), ("author", 15)):
            tools = _tools(session, seat=seat, search=lambda q: [])
            assert len(tools) == count
            assert list(tools) == [c["name"] for c in tools_for_seat(seat)]
            for c in tools_for_seat(seat):
                tool = tools[c["name"]]
                assert tool.input_schema == c["parameters"]
                if c["mutates_state"]:
                    assert not tool.is_concurrency_safe
                if c["name"] != "ask_user_question":
                    assert isinstance(tool, FunctionTool)
        tools = _tools(session)
        assert "web_search" not in tools
        assert tools["ask_user_question"].is_external_tool
        toolkit = Toolkit(tools=list(tools.values()))
        batches = await Agent._batch_tool_calls(SimpleNamespace(toolkit=toolkit), [
            _call("analysis-state", "r"), _call("save_explanation_draft", "save"),
            _call("todo_write", "tail"), _call("list_finance_context", "r2"),
        ])
        assert [b.type for b in batches] == ["concurrent", "sequential", "concurrent"]
        assert [call.id for call in batches[1].tool_calls] == ["save", "tail"]
    asyncio.run(run())


def test_scope_is_reloaded_and_finance_never_gets_manager_access(session, monkeypatch):
    task, workspace = session
    tools, other = _tools(session), _tools(session, "other")
    for label, value in (("actual", 20), ("budget", 10)):
        (workspace / f"{label}.csv").write_text(f"amount\n{value}\n")

    async def run():
        calls, save = [], FinanceStore.save_context

        def record(self, spec):
            calls.append((self.session_id, self.context_revision, self.allowed, self.actor,
                          threading.current_thread() is threading.main_thread()))
            return save(self, spec)
        monkeypatch.setattr(FinanceStore, "save_context", record)
        _error(await _tools(session, "unknown")["analysis-state"](), "unknown session")
        _error(await _tools(session, "")["analysis-state"](), "registered session")
        _error(await _tools(session, seat="period")["create"](), "seat")
        _error(await other["analysis-state"](session_id="parent"), "unexpected")
        assert _json(await other["analysis-state"]())["context"]["snapshot_ids"] == []
        actual = _json(await tools["dataset-add"](name="actual", path="actual.csv"))
        budget = _json(await other["dataset-add"](name="budget", path="budget.csv"))
        left, right = await asyncio.gather(tools["analysis-state"](), other["analysis-state"]())
        assert [d["id"] for d in _json(left)["datasets"]] == [actual["id"]]
        assert [d["id"] for d in _json(right)["datasets"]] == [budget["id"]]
        _error(await other["dataset-read"](dataset=actual["id"]), "outside")
        _error(await other["workbook_inspect"](spec={"dataset_id": actual["id"]}))
        spec = {"bindings": {"actual": actual["id"]}, "scopes": {"actual": {
            "scenario": "actual", "organization": "O", "ledger": "L", "period": "2026-08",
            "currency": "CNY", "unit": "元",
        }}}
        _error(await other["finance_context_save"](spec=spec), "outside")
        context = _json(await tools["finance_context_save"](spec=spec))
        assert calls == [("other", 2, {budget["id"]}, "assistant", False),
                         ("parent", 2, {actual["id"]}, "assistant", False)]
        _error(await other["run_metric"](spec={"context_id": context["id"]}), "outside")
        assert _json(await other["list_finance_context"]())["contexts"] == []
        _text(await other["analysis-refresh"]())
        assert _json(await other["dataset-read"](dataset=actual["id"]))["id"] == actual["id"]
        assert resolve_context(task.store.var_root, session_id="other").context_revision == 3
    asyncio.run(run())


def test_receipt_keeps_full_metadata_and_write_mutex(session, monkeypatch):
    payload = {"draft": {"id": "f" * 32}, "proof": {"detail": "金额" * 30000}}
    started, release = threading.Event(), threading.Event()

    def save(self, operation_id, call_id, spec):
        assert operation_id and call_id == "save-1" and spec == {"body": "test"}
        assert self.allowed == set() and self.actor == "assistant" and self.session_id == "parent"
        started.set()
        assert release.wait(3)
        return payload

    def project(name, raw):
        assert name == "save_explanation_draft"
        return {"model_text": "已保存", "metadata": {"audit": payload},
                "raw_json": raw, "truncation": {"rows": 2}}

    monkeypatch.setattr(agent, "current_tool_call", lambda: ("request", "save-1"))
    monkeypatch.setattr(FinanceStore, "save_completion_draft", save)
    monkeypatch.setattr(model_result, "project_tool_output", project)
    tools = _tools(session)

    async def run():
        _error(await tools["save_explanation_draft"](spec={}, _completion_operation="forged"))
        _error(await tools["save_explanation_draft"](spec={"_private": True}))
        assert not started.is_set()
        task = asyncio.create_task(tools["save_explanation_draft"](spec={"body": "test"}))
        assert await asyncio.to_thread(started.wait, 2)
        trailing = asyncio.create_task(tools["todo_write"](todos=[{"content": "归档", "status": "completed"}]))
        await asyncio.sleep(0.03)
        assert not trailing.done()
        release.set()
        chunk = await task
        assert _text(chunk) == "已保存"
        assert json.loads(chunk.metadata["raw_json"]) == chunk.metadata["audit"] == payload
        assert chunk.metadata["truncation"] == {"rows": 2}
        _text(await trailing)
    asyncio.run(run())


def test_builtin_skills_goals_questions_and_opt_in_search(session, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    rogue = tmp_path / ".agents/skills/host/SKILL.md"
    rogue.parent.mkdir(parents=True)
    rogue.write_text("---\nname: host\ndescription: outside\n---\nhost only")
    plans = []
    tools = _tools(session, on_exit_plan=plans.append, search=lambda q: {"queries": q})

    async def run():
        for name in METHOD_ENTRY_IDS:
            assert _text(await tools["skill"](name=name))
        _error(await tools["skill"](name="host"))
        _error(await tools["skill"](name="../host"))
        assert _json(await tools["web_search"](queries=["财务"])) == {"queries": ["财务"]}
        _error(await tools["web_search"](queries=[]))
        _text(await tools["exit_plan_mode"](plan="# 工作计划"))
        assert plans == ["# 工作计划"]
        created = _json(await tools["create_goal"](objective="汇总"))["goal"]
        assert _json(await _tools(session, "other")["get_goal"]()) == {"goal": None}
        assert _json(await _tools(session)["get_goal"]())["goal"] == created
        update = {"goal_id": created["goal_id"], "revision": 1, "action": "pause"}
        assert _json(await tools["update_goal"](**update))["goal"]["phase"] == "paused"
        _error(await tools["update_goal"](**update), "stale")
        goal = _json(await tools["update_goal"](**{**update, "revision": 2, "action": "resume"}))
        assert goal["goal"]["revision"] == 3
    asyncio.run(run())


def test_author_never_escapes_task_workspace(session, tmp_path):
    task, root = session
    task.record_session("author", role="author", workspace_path=root)
    tools = _tools(session, "author", "author")
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    (root / "link").symlink_to(tmp_path, target_is_directory=True)
    (root / "alias").symlink_to(outside)
    os.link(outside, root / "hard")

    async def run():
        _text(await tools["write"](file_path="notes/test.md", content="one\ntwo"))
        _text(await tools["edit"](file_path="notes/test.md", old_string="one", new_string="new"))
        _text(await tools["str_replace_editor"](command="insert", path="notes/test.md",
                                                insert_line=1, new_str="middle"))
        assert "2\tmiddle" in _text(await tools["read"](file_path="notes/test.md"))
        assert _json(await tools["glob"](pattern="**/*.md"))["matches"] == ["notes/test.md"]
        assert _json(await tools["grep"](pattern="middle"))["matches"] == ["notes/test.md:2:middle"]
        for path in ("../x", "link/private.txt", "alias", "hard", str(outside)):
            _error(await tools["read"](file_path=path))
            _error(await tools["write"](file_path=path, content="bad"))
        _error(await tools["write"](file_path="notes/x", content="bad", sandbox_permissions="danger-full-access"))
        _error(await tools["bash"](command="cat ../../private.txt", description="read"))
        _error(await tools["bash"](command="pwd; touch x", description="escape"))
        _error(await tools["glob"](pattern="*", path="link"))
        bad = _tools((task, tmp_path), "author", "author")
        _error(await bad["read"](file_path="private.txt"))
        assert outside.read_text() == "private"
    asyncio.run(run())


@pytest.mark.parametrize("mode", ["spawn", "fork"])
def test_real_toolkit_injects_parent_and_child_runs_with_frozen_context(session, mode):
    task, workspace = session
    state = _parent()
    before = state.model_dump()
    seen = []
    (workspace / "later.csv").write_text("value\n30\n")

    async def run():
        ready = asyncio.Event()
        proceed = asyncio.Event()

        async def delegate(request):
            seen.append(request)
            ready.set()
            await proceed.wait()
            by_name = {t.name: t for t in request.tools}
            assert set(by_name) == {c["name"] for c in tools_for_seat("childTools")}
            assert request.max_depth == 1 and request.parent_session_id == "parent"
            child = resolve_context(task.store.var_root, session_id=request.session_id)
            assert not child.snapshot_ids
            assert _json(await by_name["analysis-state"]())["datasets"] == []
            _error(await by_name["dataset-read"](dataset=later["id"]), "outside")
            _error(await _tools(session, request.session_id)["analysis-refresh"](), "seat")
            with pytest.raises(FoundryError, match="depth"):
                JobStore(task).create(child, "child", {"prompt": "递归"})
            return '{"status":"failed","output":"untrusted text"}'

        tools = _tools(session, delegate=delegate, search=lambda q: [])
        toolkit = Toolkit(tools=list(tools.values()))
        call = _call("analysis-delegate", "forking", mode=mode, label="检查", prompt="对比")
        output = [chunk async for chunk in toolkit.call_tool(call, state)]
        job = _json(output[-1])
        assert job["status"] == "running"
        await asyncio.wait_for(ready.wait(), timeout=2)
        request, = seen
        assert request.session_id == job["child_session_id"] and request.job_id == job["id"]
        assert request.prompt == "对比" and request.workspace == workspace.resolve()
        if mode == "spawn":
            assert request.context == []
        else:
            assert len(request.context) == 2
            reply = request.context[-1]
            assert [getattr(b, "id", None) for b in reply.content[1:]] == [
                "gemini_ts:paired", "gemini_ts:paired",
            ]
            clone = AgentState(context=request.context)
            clone.reply_id = state.reply_id
            assert not any("ToolResult" in type(event).__name__ for event in Agent.interrupt_reply(clone, "analyst"))
            reply.content[0].text = "child edit"
            assert state.model_dump() == before
        later = _json(await tools["dataset-add"](name="later", path="later.csv"))
        proceed.set()
        result = await _wait(tools, job)
        assert result["status"] == "completed", result["result"]
        assert json.loads(result["result"]["output"])["status"] == "failed"
        _error(await _tools(session, "other")["analysis-job-output"](job=job["id"]), "another session")
        assert _json(await _tools(session, "other")["analysis-jobs"]()) == []
    asyncio.run(run())


def test_fork_skips_empty_reply_and_keeps_prior_messages():
    state = _parent()
    state.context[-1].content = [_call("analysis-delegate", "pending")]
    assert fork_context(state) == state.context[:1]
    assert len(state.context) == 2


def test_cancel_drains_before_settlement_and_retry_is_owned(session):
    async def run():
        started, stopped = asyncio.Event(), asyncio.Event()
        requests = []

        async def runner(request):
            requests.append(request)
            if len(requests) > 1:
                raise ValueError("child failed")
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        tools = _tools(session, delegate=runner)
        _error(await tools["analysis-delegate"](label="无上下文", prompt="调查", mode="fork"), "parent state")
        _error(await tools["analysis-delegate"](label="异会话", prompt="调查", mode="fork",
                                                 _agent_state=AgentState(session_id="other")), "parent state")
        _error(await _tools(session)["analysis-delegate"](label="无执行器", prompt="调查"), "unavailable")
        assert _json(await tools["analysis-jobs"]()) == []
        job = _json(await tools["analysis-delegate"](label="任务", prompt="检查"))
        await asyncio.wait_for(started.wait(), timeout=2)
        for name in ("analysis-job-cancel", "analysis-job-retry"):
            _error(await _tools(session, "other", delegate=runner)[name](job=job["id"]), "another session")
        result = _json(await _tools(session)["analysis-job-cancel"](job=job["id"]))
        assert result["status"] == "cancelled" and stopped.is_set()
        retry = _json(await tools["analysis-job-retry"](job=job["id"]))
        result = await _wait(tools, retry)
        assert result["retry_of"] == job["id"] and result["status"] == "failed"
        assert result["result"]["error"] == "child failed"
        assert requests[1].session_id != requests[0].session_id
    asyncio.run(run())


def test_period_and_followup_close_windows_on_success_and_failure(session, monkeypatch):
    task, workspace = session
    shutil.copytree(fixture_root(), workspace / "drop")
    task.record_session("period", role="period", workspace_path=workspace)
    tools = _tools(session, "period", "period")
    closed = []
    close = Window.close

    def tracked(self):
        if self._ro_con is not None or self._write_con is not None:
            closed.append(self.id)
        close(self)
    monkeypatch.setattr(Window, "close", tracked)

    async def run():
        first = _json(await tools["create"]())["window_id"]
        _text(await tools["import"](named="drop/named.json"))
        _text(await tools["lock"]())
        _text(await tools["record-questions"](questions="drop/questions.json"))
        brief = await tools["emit-brief"]()
        assert "结论" in _text(brief) and brief.metadata["filed"]
        assert "本期计算底稿" in _text(await tools["workpaper"]())
        task.record_session("followup", role="followup", window_id=first)
        query = _tools(session, "followup", "f3")["query-locked"]
        closed.clear()
        assert "40" in _text(await query(text="AR", tables="ar"))
        assert first in closed
        closed.clear()
        _error(await query(text="not here", tables="missing"))
        assert first in closed
        _error(await query(text="AR", tables="ar", briefWindow="a" * 32), "outside")
        second = _json(await tools["re-import"](named="drop/named.json"))["window_id"]
        assert first != second
        assert resolve_context(task.store.var_root, session_id="period").window_id == second
        assert resolve_context(task.store.var_root, session_id="followup").window_id == first
    asyncio.run(run())


def test_analysis_round_trip_and_job_binding_refusal(session):
    task, root = session
    (root / "data.csv").write_text("amount\n30\n")
    tools = _tools(session)

    async def run():
        snapshot = _json(await tools["dataset-add"](name="table", path="data.csv"))["id"]
        saved = _json(await tools["analysis-save"](spec={
            "bindings": {"actual": snapshot}, "sql": "SELECT SUM(amount) AS total FROM actual",
            "question": "金额合计",
        }))
        result = _json(await tools["analysis-run"](analysis=saved["id"]))
        run = AnalysisStore(task).get_run(result["id"])
        assert run["session_id"] == "parent" and run["context_revision"] == 2
        _error(await _tools(session, "other")["analysis-run"](analysis=saved["id"]))
        _error(await _tools(session, "other")["analysis-script-start"](
            spec={"code": "print(1)", "bindings": {"actual": snapshot}}), "outside")
        assert not JobStore(task).list()
    asyncio.run(run())


@pytest.mark.skipif(not runner_capabilities()["available"], reason="macOS sandbox-exec required")
def test_script_and_background_worker_use_real_sandbox(session):
    tools = _tools(session)
    spec = {"bindings": {}, "code": "print('isolated')", "timeout_seconds": 10}

    async def run():
        result = _json(await tools["analysis-script"](spec=spec))
        assert result["execution_status"] == "succeeded" and result["stdout"].strip() == "isolated"
        job = _json(await tools["analysis-script-start"](spec=spec))
        done = await _wait(tools, job)
        assert done["status"] == "completed" and done["result"]["stdout"].strip() == "isolated"
    asyncio.run(run())


def test_runtime_save_replays_exact_receipt_and_rejects_forged_authority(session, monkeypatch):
    task, _ = session
    save = _tools(session)["save_explanation_draft"]
    spec = {"title": "待核对", "body": "资料有待进一步核查。"}

    async def run():
        _error(await save(spec=spec), "active assistant")
        _error(await save(spec={**spec, "operation_id": "forged"}))
        assert not (task.root / "analysis/completion_operations").exists()
        monkeypatch.setattr(agent, "current_tool_call", lambda: ("user-message-1", "runtime-call-1"))
        first = await save(spec=spec)
        _text(first)
        raw = json.loads(first.metadata["raw_json"])
        assert first.metadata["model_result_render"]
        again = json.loads((await save(spec=spec)).metadata["raw_json"])
        assert raw["completion"]["id"] == again["completion"]["id"]
        assert raw["completion_operation"]["id"] == again["completion_operation"]["id"]
        assert raw["id"] == again["id"] and again["replayed"]
        assert len(AnalysisStore(task).state()["drafts"]) == 1
    asyncio.run(run())


def test_native_external_question_parks_then_accepts_matching_answer(session):
    async def run():
        tools = _tools(session)
        state = AgentState(session_id="parent")
        runner = Agent("assistant", "Ask questions", model=None, toolkit=Toolkit(tools=list(tools.values())),
                       state=state, offloader=None)
        call = _call("ask_user_question", "ask", questions=[{"id": "period", "question": "期间？"}])
        state.append_context("assistant", [call])
        events = [e async for e in runner._execute_tool_call(call)]
        parked = next(e for e in events if isinstance(e, RequireExternalExecutionEvent))
        assert parked.reply_id == state.reply_id and parked.tool_calls[0].id == "ask"
        event = ExternalExecutionResultEvent(reply_id=state.reply_id, execution_results=[
            ToolResultBlock(id="ask", name=call.name, output="八月", state="success"),
        ])
        assert await runner._check_incoming_event(event)
        _ = [e async for e in runner._handle_incoming_event(event)]
        assert state.get_reply_message().content[-1].output == "八月"
    asyncio.run(run())


class OfflineModel(ChatModelBase):
    model = "offline"
    formatter = AnthropicChatFormatter()
    context_size = 100000
    max_continuations = 0
    provider = "offline"

    def __init__(self, *steps):
        self.prompts = []
        self.steps = iter(steps)

    async def __call__(self, **kwargs):
        self.prompts.append(kwargs)
        return ChatResponse(content=next(self.steps), is_last=True)

    async def count_tokens(self, messages, tools):
        return 100


def test_agent_delegate_offline_reply_uses_real_child_agent(session):
    model = OfflineModel([TextBlock(text="已完成资料检查。")])

    async def run():
        delegate = agent_delegate(var_root=session[0].store.var_root, model_factory=lambda: model)
        parent = _parent()
        tools = _tools(session, delegate=delegate)
        job = _json(await tools["analysis-delegate"](
            label="检查", mode="fork", prompt="独立核查", _agent_state=parent,
        ))
        result = await _wait(tools, job)
        assert result["status"] == "completed", result["result"]
        assert result["result"]["output"] == "已完成资料检查。"
        assert len(model.prompts) == 1
        assert "独立核查" in str(model.prompts[0]) and "forking" not in str(model.prompts[0])
    asyncio.run(run())


def test_real_projected_save_reaches_verified_exit_without_second_model_call(tmp_path):
    from test_finance_completion_fingerprint import ratio_case
    from test_finance_saved_delivery import ratio_spec

    store, _, run, _ = ratio_case(tmp_path)
    task = store.task
    task.record_session("parent", role="analysis")
    tools = _tools((task, task.root / "analysis"))
    spec = ratio_spec(store, run)
    model = OfflineModel([
        _call("save_explanation_draft", "save", spec=spec),
        _call("analysis-state", "tail"),
    ])
    controlled = agent.create_agent(model=model, tools=list(tools.values()), seat="analysis",
                                    session_id="parent", var_root=task.store.var_root, steering=[])

    async def execute():
        prepared = await tools["prepare_explanation"](spec={"run_ids": [run["id"]]})
        _text(prepared)
        assert json.loads(prepared.metadata["raw_json"])["facts"]
        return [e async for e in controlled.reply_stream(UserMsg("user", "核实并保存。"))
                if isinstance(e, ToolResultEndEvent)]
    first, tail = asyncio.run(execute())
    assert len(model.prompts) == 1 and tail.state == ToolResultState.DENIED
    assert "raw_json" not in first.metadata
    proof = first.metadata["final_delivery"]
    assert proof["status"] == "verified"
    assert proof["bindings"]["run_hashes"][run["id"]]["output_hash"] == run["output_hash"]


def test_scenario_retains_full_run_for_private_capture(tmp_path):
    from test_finance_professional_protocol import _template_case

    manager, _, _, initial = _template_case(tmp_path)
    task = manager.task
    task.record_session("parent", role="analysis")
    tools = _tools((task, task.root / "analysis"))
    scenario_id = initial["result"]["scenario_id"]
    reply = asyncio.run(tools["finance_scenario_run"](spec={"scenario_id": scenario_id}))
    _text(reply)
    raw = json.loads(reply.metadata["raw_json"])
    assert raw["result"]["scenario_id"] == scenario_id
    assert raw["output_hash"] == manager.analysis.get_run(raw["id"])["output_hash"]


def test_cancelled_writer_does_not_release_mutex_before_worker_finishes(session, monkeypatch):
    from foundry.agent_server import builtins

    started, release = threading.Event(), threading.Event()
    original = builtins.collaboration

    def slow(context, name, args):
        if name == "todo_write":
            started.set()
            assert release.wait(3)
        return original(context, name, args)

    monkeypatch.setattr(builtins, "collaboration", slow)
    tools = _tools(session)

    async def run():
        writing = asyncio.create_task(tools["todo_write"](todos=[{"content": "检查", "status": "completed"}]))
        assert await asyncio.to_thread(started.wait, 2)
        writing.cancel()
        trailing = asyncio.create_task(tools["create_goal"](objective="核查"))
        await asyncio.sleep(0.03)
        assert not trailing.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await writing
        assert _json(await trailing)["goal"]["objective"] == "核查"
    asyncio.run(run())
