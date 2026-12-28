"""Observer receipts, independent deadlines, and a real keyless SDK/dispatcher loopback."""
from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time
from types import SimpleNamespace

import pytest
from agentscope.event import ModelCallEndEvent, ReplyEndEvent
from agentscope.message import AssistantMsg, TextBlock, ThinkingBlock, ToolCallBlock, ToolResultBlock, ToolResultState
from agentscope.tool import ToolResponse

from tools import finance_professional_eval as professional
from tools import verify_finance_evals as controller
from tools import verify_finance_evals_agent as observer

ROOT = Path(__file__).resolve().parents[1]
ITEM = {"id": "F01", "sessionId": "s1", "taskId": "t1", "inputSha256": "question-hash", "question": "analysis"}
MODEL = {"provider": "openai_compatible", "model": "local"}


def observation(timeout=10, limit=80):
    return observer.Observation(ITEM, MODEL, timeout, limit, lambda: None)


def invoke(trace, name, arguments, output, *, failed=False):
    async def dispatch():
        yield ToolResponse(content=[TextBlock(text=output)],
                           state=ToolResultState.ERROR if failed else ToolResultState.SUCCESS)

    async def execute():
        block = ToolCallBlock(id=f"call-{name}", name=name, input=json.dumps(arguments))
        return [part async for part in trace.on_acting(None, {"tool_call": block}, dispatch)]
    asyncio.run(execute())


def test_observer_records_resource_end_before_calc_start_with_call_identity():
    trace = observation()
    args = {"skill": "cash", "resource": "FOUNDRY.md"}
    expected = observer.sha("actual")
    invoke(trace, "method-resource", args, json.dumps({**args, "content": "actual", "sha256": expected}))
    invoke(trace, "run_metric", {"spec": {"x": 1}}, "{}")
    events = trace.row["tool_events"]
    assert [event["seq"] for event in events] == [1, 2, 3, 4]
    assert [event["phase"] for event in events] == ["start", "end", "start", "end"]
    assert events[0]["call_id"] == events[1]["call_id"] == "call-method-resource"
    assert events[0]["arguments_sha256"] == events[1]["arguments_sha256"] == controller._sha(args)
    assert events[1]["result_sha256"] == controller._sha(trace.row["calls"][0])
    assert professional.skill_first(events, session="s1", resources=[
        {"tool": "method-resource", "arguments": args, "sha256": expected}])["status"] == "passed"


@pytest.mark.parametrize("failed", [True, False])
def test_failed_or_misbound_resource_never_gets_credit(failed):
    trace = observation()
    args = {"skill": "cash", "resource": "FOUNDRY.md"}
    value = {**args, "content": "substituted", "sha256": observer.sha("requested")}
    invoke(trace, "method-resource", args, json.dumps(value), failed=failed)
    assert not trace.row["tool_events"][-1]["content_sha256"]


def test_tool_limit_rejects_dispatch_and_duplicates():
    trace = observation(limit=1)
    invoke(trace, "skill", {"name": "cash"}, "real text")
    assert trace.row["calls"][0]["content_sha256"] == observer.sha("real text")
    with pytest.raises(ValueError, match="duplicate_call"):
        invoke(trace, "skill", {"name": "cash"}, "duplicate")
    with pytest.raises(ValueError, match="tool_limit"):
        invoke(trace, "analysis-state", {}, "{}")
    assert len(trace.row["calls"]) == 1
    with pytest.raises(ValueError):
        observation(limit=81)


@pytest.mark.parametrize("kind", ["model", "tool"])
@pytest.mark.parametrize("closed", [False, True])
def test_admission_after_deadline_or_budget_close_is_rejected(kind, closed):
    trace = observation()
    if closed:
        trace.deadline["budget_closed"] = True
    else:
        trace.started -= 11_000_000_000
    with pytest.raises(RuntimeError if closed else TimeoutError):
        if kind == "tool":
            invoke(trace, "analysis-state", {}, "blocked")
        else:
            asyncio.run(trace.on_model_call(None, {}, lambda: pytest.fail("model entered")))
    assert trace.deadline["exceeded"] is not closed
    assert not trace.calls and not trace.models
    if closed:
        assert trace.deadline["events"][-1]["requested_phase"] == f"{kind}_admission"


@pytest.mark.parametrize("phase", ["register", "create", "model", "tool", "late"])
def test_absolute_deadline_includes_creation_and_cancels_inflight_work(monkeypatch, phase):
    trace = observation(timeout=0.08)
    events = []

    async def stall():
        try:
            events.append("entered")
            await asyncio.sleep(5)
        finally:
            events.append("cancelled")

    async def dispatch():
        await stall()
        yield ToolResponse()

    async def reply(*args, **kwargs):
        events.append("reply")
        if phase == "model":
            await trace.on_model_call(None, {"current_model": SimpleNamespace(model="local")}, stall)
        elif phase == "tool":
            call = ToolCallBlock(id="slow", name="analysis-state", input="{}")
            async for _ in trace.on_acting(None, {"tool_call": call}, dispatch):
                pass
        else:
            time.sleep(0.1)
            yield ReplyEndEvent(session_id="s1", reply_id="r1")

    def build(*args):
        if phase == "create":
            time.sleep(0.1)
        return SimpleNamespace(reply_stream=reply)

    async def catalog():
        return {}

    monkeypatch.setattr(observer, "catalog", catalog)
    monkeypatch.setattr(observer, "register", lambda *_: time.sleep(0.1) if phase == "register" else None)
    monkeypatch.setattr(observer, "build_agent", build)
    asyncio.run(trace.execute(ITEM, {}, None))
    assert trace.deadline["exceeded"] and trace.deadline["execution_ended"]
    assert trace.deadline["budget_closed"] and trace.row["completed"] is False
    assert "deadline_fired" in [event["phase"] for event in trace.deadline["events"]]
    if phase in {"register", "create"}:
        assert not events
    if phase in {"model", "tool"}:
        assert events == ["reply", "entered", "cancelled"]


@pytest.mark.parametrize("delivery", [False, True])
def test_only_gated_final_text_is_scored_and_missing_usage_is_unknown(delivery):
    trace = observation()
    trace.models = 1
    text = "confirmed answer"
    proof = {"final_response": text, "final_response_sha256": observer.sha(text), "bindings": {"session_id": "s1"}}
    block = ToolResultBlock(id="save", name="save_explanation_draft", state=ToolResultState.SUCCESS,
                            output=text, metadata={"final_delivery": proof}) if delivery else TextBlock(text=text)

    async def reply(*args, **kwargs):
        yield ModelCallEndEvent(reply_id="r1", input_tokens=0, output_tokens=0)
        yield ReplyEndEvent(session_id="s1", reply_id="r1")
        yield AssistantMsg("analysis", [ThinkingBlock(thinking="hidden"), block])

    asyncio.run(trace.turn(SimpleNamespace(reply_stream=reply), "public"))
    assert controller._final_answer_text(trace.row) == text
    assert "hidden" not in json.dumps(trace.row)
    assert trace.row["usage"]["input_tokens"] is None
    assert trace.row["usage"]["status"] == "unavailable"


@pytest.mark.parametrize("override,valid", [(None, True), ("0", True), ("bad", True), ("4096", False)])
def test_observer_reads_large_state_and_records_capture_errors(tmp_path, monkeypatch, override, valid):
    cli = tmp_path / "foundry"
    cli.write_text(f"#!{sys.executable}\nimport json,time\ntime.sleep(.05)\n"
                   "print(json.dumps({'drafts':[{'id':'d1','body':'x'*1500000}], 'runs':[{}]}))\n")
    cli.chmod(0o700)
    if override:
        monkeypatch.setenv("FOUNDRY_OBSERVER_MAX_BUFFER_BYTES", override)
    row = {**observation().row, "completed": True, "duration_ms": 3}
    observer.collect_state(cli, tmp_path / "report.json", row)
    assert row["completed"] and row["duration_ms"] == 3 and row["evidence_collection_ms"] >= 45
    if valid:
        assert row["runs_seen"] == 1 and len(row["final_draft"]["body"]) == 1500000
        assert professional.read_snapshot(tmp_path, row)["drafts"][-1] == row["final_draft"]
    else:
        assert "BufferError" in row["state_error"] and not controller._case_completed(row)
    observer.collect_state(tmp_path / "missing", tmp_path / "report.json", row)
    assert "FileNotFoundError" in row["state_error"]


def bridge_steps():
    """Script only the model's decisions. Derive every ID, amount and citation from actual tool replies."""
    yield "skill", {"name": "variance-analysis"}
    yield "method-resource", {"skill": "variance-analysis", "resource": "FOUNDRY.md"}
    state = yield "analysis-state", {}
    datasets = state["datasets"]
    context = yield "finance_context_save", {"spec": {
        "bindings": {d["name"]: d["id"] for d in datasets}, "scopes": {d["name"]: d["metadata"] for d in datasets}}}
    requirements = yield "analysis_requirements_save", {"spec": {
        "question": "计算本期利润差异并下钻来源。", "context_id": context["id"],
        "items": [{"id": "profit", "metric": "profit", "requires_drilldown": True}]}}
    run = yield "explain_variance", {"spec": {"context_id": context["id"]}}
    rows = run["result"]["rows"]
    profit = next(i for i, row in enumerate(rows) if row["metric"] == "profit")
    yield "drilldown_fact", {"spec": {"run_id": run["id"], "row": profit, "column": "contribution"}}
    selection = {"run_ids": [run["id"]], "requirements_id": requirements["id"]}
    prepared = yield "prepare_explanation", {"spec": selection}
    facts = {f["row"]: f for f in prepared["facts"] if f["column"] == "contribution"}
    claims = [{"basis": "calculation", "run_id": run["id"], "row": i, "column": "contribution",
               "value": r["contribution"], "fact_id": facts[i]["id"]} for i, r in enumerate(rows)]
    labels = {"revenue": "收入", "profit": "利润", "cost": "成本", "expense": "费用"}
    text = "利润桥：" + "，".join(labels[r["metric"]] + " {{fact:" + facts[i]["id"] + "}}" for i, r in enumerate(rows))
    yield "save_explanation_draft", {"spec": {**selection, "title": "管理利润差异桥", "body": text, "claims": claims}}


@pytest.mark.parametrize("mode", ["unsolved", "bridge", "grouped", "stalled"])
def test_real_keyless_agent_loopback_collects_and_scores_actual_dispatch(tmp_path, mode):
    if not (ROOT / "foundry/agent_server/agent.py").exists():
        pytest.skip("requires integrated PR3/4 runtime")
    from foundry.agent_server.token_counter import configure_offline
    from foundry.agent_server.tool_groups import LIMIT, schema_cost
    from foundry.tool_contracts import tools_for_seat

    configure_offline()
    stages = {row["name"]: row["stage"] for row in tools_for_seat("analysis")}
    received = []
    steps = bridge_steps()
    pending = None
    emitted = []

    class Loopback(BaseHTTPRequestHandler):
        def do_POST(self):
            nonlocal pending
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((body, self.headers.get("Authorization")))
            if mode == "stalled":
                time.sleep(5)
                return
            roster = {entry["function"]["name"] for entry in body.get("tools", [])}
            if mode == "grouped" and not roster:
                # The summary must be built exclusively from the prior model-visible
                # results. Preserve the fact IDs needed to bind the saved draft.
                summary = {"goal": "核验利润桥并保存"}
                for message in body["messages"]:
                    if message["role"] != "tool":
                        continue
                    content = message["content"]
                    if isinstance(content, list):
                        content = content[0]["text"]
                    if not content.startswith("{"):
                        continue
                    value = json.loads(content)
                    if value.get("facts"):
                        summary["facts"] = [
                            {key: fact[key] for key in ("id", "row", "column")}
                            for fact in value["facts"] if fact.get("column") == "contribution"
                        ]
                delta, reason = {"content": json.dumps(summary)}, "stop"
            elif not emitted or (mode in {"bridge", "grouped"} and len(emitted) < 9):
                if pending is None:
                    content = body["messages"][-1]["content"]
                    if isinstance(content, list):
                        content = content[0]["text"]
                    # Summaries carry server-owned WindowFacts on the next line.
                    if body["messages"][-1]["role"] == "user" and mode == "grouped":
                        content = content.splitlines()[0]
                    pending = steps.send(json.loads(content) if len(emitted) >= 2 else None)
                name, args = pending
                if mode == "grouped" and name not in roster:
                    name, args = "switch_tool_group", {"stage": stages[name], "tool": name}
                else:
                    emitted.append(name)
                    pending = None
                assert name in roster
                delta = {"tool_calls": [{"index": 0, "id": f"call{len(received)}", "type": "function",
                         "function": {"name": name, "arguments": json.dumps(args)}}]}
                reason = "tool_calls"
            else:
                delta, reason = {"content": "No calculation was attempted."}, "stop"
            chunks = []
            for part, finish in [({"role": "assistant"}, None), (delta, None), ({}, reason)]:
                chunk = {"id": "fixture", "object": "chat.completion.chunk", "created": 1, "model": "local",
                         "choices": [{"index": 0, "delta": part, "finish_reason": finish}]}
                chunks.append("data: " + json.dumps(chunk) + "\n\n")
            data = ("".join(chunks) + "data: [DONE]\n\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Loopback) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        output = tmp_path / "out"
        config = tmp_path / "model.json"
        config.write_text(json.dumps({"type": "openai_compatible", "modelId": "local",
                                      "contextWindow": 32768 if mode == "grouped" else 131072,
                                      "baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "authMode": "none"}))
        try:
            result = subprocess.run([sys.executable, str(ROOT / "tools/verify_finance_evals.py"), "--live",
                                     "--cases-limit", "1", "--model-config", str(config), "--output", str(output),
                                     "--timeout-seconds", "2" if mode == "stalled" else "30"],
                                    capture_output=True, text=True, timeout=90)
        finally:
            server.shutdown()
            thread.join()
    assert all(not auth for _, auth in received)
    if mode == "grouped":
        assert len(emitted) == 9 and emitted[-1] == "save_explanation_draft"
        assert all(schema_cost(body.get("tools", [])) < LIMIT for body, _ in received)
        assert any(not body.get("tools") for body, _ in received)
    else:
        assert len(received) == {"unsolved": 2, "bridge": 9, "stalled": 1}[mode], result.stdout + result.stderr
    assert (output / "report.json").read_bytes() == (output / "session.json").read_bytes()
    report = json.loads((output / "report.json").read_text())
    assert report["status"] == "completed" and len(report["explicit_loads"]) == 4
    row = report["cases"][0]
    if mode == "stalled":
        assert row["deadline"]["supervisor_termination"]["confirmed"]
        assert not controller._case_completed(row) and result.returncode == 1
        return
    if mode == "grouped":
        actions = [call["name"] for call in row["calls"]]
        assert actions.count("switch_tool_group") >= 2
        assert [name for name in actions if name != "switch_tool_group"] == emitted
        assert actions[-1] == "save_explanation_draft"
        assert row["calls"][-1]["call_id"] == f"call{len(received)}"
    assert received[-1][0]["messages"][-1]["role"] == "tool"
    assert row["completed"] and row["calls"][0]["name"] == "skill"
    assert [t["phase"] for t in row["tool_events"]] == ["start", "end"] * len(row["calls"])
    assert len((output / "session.json.checkpoint.jsonl").read_text().splitlines()) == 1
    state = professional.read_snapshot(output, row)
    score = json.loads((output / "verification.json").read_text())
    if mode == "unsolved":
        assert state["runs"] == [] and result.returncode == 1 and score["passed"] == 0
    else:
        assert result.returncode == 0 and score["passed"] == 1, score.get("failures")
        assert state["completions"][-1]["status"] == "complete"
        proof = next(e["proof"] for e in row["events"] if e["type"] == "delivery")
        assert proof["bindings"]["session_id"] == row["session_id"]
        assert proof["final_response"] == controller._final_answer_text(row)


def test_model_config_is_explicit_provider_neutral_and_excludes_secrets(tmp_path, monkeypatch):
    monkeypatch.delenv("FOUNDRY_EVAL_MODEL_CONFIG", raising=False)
    with pytest.raises(ValueError, match="model-config"):
        controller.read_model_config(None)
    path = tmp_path / "config.json"
    config = {"type": "ollama", "modelId": "local", "contextWindow": 32768, "authMode": "none"}
    path.write_text(json.dumps(config))
    monkeypatch.setenv("FOUNDRY_EVAL_MODEL_CONFIG", str(path))
    assert controller.read_model_config(None) == config
    path.write_text(json.dumps({**config, "type": "anthropic", "authMode": "api_key",
                                "headers": {"X-Private": "internal"}, "apiKeyEnv": "TEST_FIXTURE_KEY"}))
    monkeypatch.delenv("TEST_FIXTURE_KEY", raising=False)
    prepared = controller.read_model_config(path, live=False)
    with pytest.raises(ValueError, match="credential"):
        controller.read_model_config(path)
    monkeypatch.setenv("TEST_FIXTURE_KEY", "sensitive")
    live = controller.read_model_config(path)
    assert live["apiKey"] == "sensitive" and live["headers"] == {"X-Private": "internal"}
    assert controller.model_fingerprint(prepared) == controller.model_fingerprint(live)
    assert controller.model_selection(live) == {"provider": "anthropic", "model": "local", "reasoningEffort": None}
    assert controller.model_fingerprint(live) != controller.model_fingerprint({**live, "modelId": "different"})
    assert controller.observer_seed({**ITEM, "oracle": "hidden", "expected": {"metric": 999},
                                     "precondition": {"private": "hashes"}}) == ITEM


def test_legacy_rescore_uses_only_copied_var_and_new_ones_bind_snapshot(tmp_path, monkeypatch):
    source = tmp_path / "original"
    (source / "var").mkdir(parents=True)
    (source / "var/state").write_text("original")
    fixture = controller._load_fixture()
    case = fixture["cases"][0]
    inputs = {"case_id": case["id"], **{k: case[k] for k in ("question", "datasets", "expected")}}
    (source / (case["id"] + "-input.json")).write_text(json.dumps({"input_sha256": controller._sha(inputs)}))
    (source / "fixture-summary.json").write_text(json.dumps({"selected_cases": [case["id"]]}))
    row = {"id": case["id"], "task_id": "task", "session_id": "session"}
    path = source / "session.json"
    path.write_text(json.dumps({"cases": [row]}))

    def score(foundry, var, selected, observed, *, scoring_contract, state_snapshots=None):
        if state_snapshots is None:
            assert not var.is_relative_to(source)
            (var / "state").write_text("copy")
        else:
            assert state_snapshots == {"task": {"runs": []}}
        return {"scoring_contract": scoring_contract}

    monkeypatch.setattr(controller, "score_observation", score)
    controller.rescore_observation(None, fixture, source, tmp_path / "old")
    assert (source / "var/state").read_text() == "original"
    snapshot = source / "snapshot.json"
    snapshot.write_text('{"runs":[]}')
    row["state_snapshot"] = {"path": snapshot.name, "sha256": professional.file_hash(snapshot)}
    path.write_text(json.dumps({"cases": [row]}))
    controller.rescore_observation(None, fixture, source, tmp_path / "new")
    snapshot.write_text("{}")
    with pytest.raises(ValueError, match="hash mismatch"):
        controller.rescore_observation(None, fixture, source, tmp_path / "tampered")


def test_observer_agent_wires_delegate_under_case_budget_and_cleans_up_children(tmp_path):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from foundry.agent_server.subagents import Subagents
    from foundry.agent_server.token_counter import configure_offline
    from foundry.task import TaskStore

    configure_offline()

    def sse(delta, finish):
        chunk = {"id": "local", "object": "chat.completion.chunk", "model": "local",
                 "created": 1, "choices": [{"index": 0, "finish_reason": finish, "delta": delta}]}
        return web.Response(text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                            content_type="text/event-stream")

    async def run():
        var = tmp_path / "var"
        workspace = tmp_path / "ws"
        workspace.mkdir()
        task = TaskStore(var).create(title="委派评测")
        item = {**ITEM, "taskId": task.id, "workspace": str(workspace)}
        parent_calls = 0
        job_id = None
        slow_child_entered = asyncio.Event()

        async def model(request):
            nonlocal parent_calls, job_id
            body = await request.json()
            first_user = next((m.get("content") or "" for m in body["messages"] if m.get("role") == "user"), "")
            if isinstance(first_user, list):
                first_user = first_user[0].get("text", "")
            last = body["messages"][-1]
            content = last.get("content") or ""
            if isinstance(content, list):
                content = content[0].get("text", "")
            if first_user == "查子表":
                if not any(m.get("role") == "tool" for m in body["messages"]):
                    return sse({"role": "assistant", "tool_calls": [{
                        "index": 0, "id": "call_0", "type": "function",
                        "function": {"name": "analysis-state", "arguments": "{}"},
                    }]}, "tool_calls")
                return sse({"role": "assistant", "content": "子任务核对完毕"}, "stop")
            if first_user == "慢速子任务":
                slow_child_entered.set()
                await asyncio.sleep(10)
                return sse({"role": "assistant", "content": "迟到"}, "stop")
            parent_calls += 1
            if parent_calls == 1:
                return sse({"role": "assistant", "tool_calls": [{
                    "index": 0, "id": "call_0", "type": "function",
                    "function": {"name": "analysis-delegate", "arguments": json.dumps({
                        "mode": "spawn", "label": "子核对", "prompt": "查子表",
                    })},
                }]}, "tool_calls")
            if parent_calls == 2:
                job_id = json.loads(content)["id"]
                for _ in range(50):
                    if not Subagents.active:
                        break
                    await asyncio.sleep(0.02)
                return sse({"role": "assistant", "tool_calls": [{
                    "index": 0, "id": "call_1", "type": "function",
                    "function": {"name": "analysis-job-output", "arguments": json.dumps({"job": job_id})},
                }]}, "tool_calls")
            if parent_calls == 3:
                assert "子任务核对完毕" in content
                return sse({"role": "assistant", "tool_calls": [{
                    "index": 0, "id": "call_2", "type": "function",
                    "function": {"name": "analysis-delegate", "arguments": json.dumps({
                        "mode": "spawn", "label": "后台未完", "prompt": "慢速子任务",
                    })},
                }]}, "tool_calls")
            await slow_child_entered.wait()
            return sse({"role": "assistant", "content": "主任务收尾"}, "stop")

        llm_app = web.Application()
        llm_app.router.add_post("/v1/chat/completions", model)
        async with TestServer(llm_app) as llm:
            config = {"type": "openai_compatible", "modelId": "local", "contextWindow": 131072,
                      "baseUrl": str(llm.make_url("/v1")), "authMode": "none"}
            trace = observer.Observation(item, MODEL, 15, 10, lambda: None)
            await trace.execute(item, config, var)
            assert trace.row["completed"] is True
            assert not [k for k in Subagents.active if k[1] == item["sessionId"]]
            assert any(c.get("session_id") and c["name"] == "analysis-state" for c in trace.row["calls"])
            assert trace.models >= 6

    asyncio.run(run())
