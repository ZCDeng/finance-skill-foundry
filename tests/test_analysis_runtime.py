"""The registered session owns the frozen child context and its job settlement."""
import asyncio
import json
import os

import pytest
from agentscope.message import ToolResultState, UserMsg
from agentscope.state import AgentState
from foundry.agent_server.dispatcher import build_tools
from foundry.analysis import AnalysisStore
from foundry.analysis_jobs import JobStore
from foundry.context import resolve_context
from foundry.runner import runner_capabilities
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat


def registered_tools(task, session="parent", seat="analysis", **options):
    workspace = task.root / "analysis"
    workspace.mkdir(exist_ok=True)
    return {t.name: t for t in build_tools(var_root=task.store.var_root, session_id=session,
                                           seat=seat, workspace=workspace, **options)}


async def invoke(tools, tool, **args):
    chunk = await tools[tool](**args)
    assert chunk.state == ToolResultState.SUCCESS, chunk.content
    return json.loads(chunk.content[0].text)


@pytest.mark.parametrize("mode", ["spawn", "fork"])
@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled"])
def test_child_is_registered_before_dispatch_and_drained_before_settlement(tmp_path, mode, outcome):
    task = TaskStore(tmp_path / "var").create(title="核对预算")
    source = tmp_path / "sales.csv"
    source.write_text("region,amount\nNorth,70.01\n")
    dataset = AnalysisStore(task).add_dataset(source, name="本期收入")
    task.record_session("parent", role="analysis")
    parent = AgentState(session_id="parent", context=[UserMsg("manager", "检查关联键")])
    started, drained = asyncio.Event(), asyncio.Event()
    observed = []

    async def delegate(request):
        child = resolve_context(task.store.var_root, session_id=request.session_id)
        job = JobStore(task).get(request.job_id, session_id="parent")
        observed.append((request, child, job))
        started.set()
        try:
            if outcome == "cancelled":
                await asyncio.Event().wait()
            if outcome == "failed":
                raise RuntimeError("provider unavailable")
            return '{"status":"failed"}'
        finally:
            drained.set()

    async def run():
        tools = registered_tools(task, delegate=delegate)
        job = await invoke(tools, "analysis-delegate", mode=mode, prompt="检查关联键", label="核对预算",
                           _agent_state=parent)
        async with asyncio.timeout(10):
            await started.wait()
            if outcome == "cancelled":
                settled = await invoke(tools, "analysis-job-cancel", job=job["id"])
            else:
                while True:
                    settled = await invoke(tools, "analysis-job-output", job=job["id"])
                    if settled["status"] in ("failed", "completed", "cancelled"):
                        break
                    await asyncio.sleep(0.01)
            assert drained.is_set() and settled["status"] == outcome, settled
        if outcome == "completed":
            assert json.loads(settled["result"]["output"]) == {"status": "failed"}
        if outcome == "failed":
            assert "provider unavailable" in settled["result"]["error"]
        request, child, started_job = observed[0]
        assert started_job["status"] == "running" and started_job["runtime_identity"]["pid"] == os.getpid()
        assert child.session_id == job["child_session_id"] == request.session_id
        assert request.parent_session_id == "parent" and request.prompt == "检查关联键"
        assert child.task_id == task.id and child.snapshot_ids == tuple(job["snapshot_ids"]) == (dataset["id"],)
        assert request.max_depth == 1
        assert bool(request.context) == (mode == "fork")
        assert {t.name for t in request.tools} == {
            t["name"] for t in tools_for_seat("child") if t["name"] != "web_search"
        }
        assert "analysis-delegate" not in {t.name for t in request.tools}

    asyncio.run(run())


def test_script_retry_goes_to_the_service_worker_without_a_child(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="脚本重试")
    task.record_session("parent", role="analysis")
    tools = registered_tools(task)

    async def finish(job):
        async with asyncio.timeout(20):
            while job["status"] not in {"completed", "failed", "cancelled"}:
                await asyncio.sleep(0.05)
                job = await invoke(tools, "analysis-job-output", job=job["id"])
        assert job["kind"] == "script", job
        if runner_capabilities()["available"]:
            assert job["status"] == "completed" and job["result"]["stdout"].strip() == "42", job
        else:
            assert job["status"] == "failed" and job["result"]["runner_status"] == "unavailable", job
        return job

    async def run():
        first = await finish(await invoke(tools, "analysis-script-start", spec={
            "code": "print(6 * 7)", "bindings": {},
        }))
        retry = await finish(await invoke(tools, "analysis-job-retry", job=first["id"]))
        assert retry["retry_of"] == first["id"] and retry["id"] != first["id"]
        assert retry["context_hash"] == first["context_hash"]
        assert retry["child_session_id"] != first["child_session_id"]

    asyncio.run(run())
