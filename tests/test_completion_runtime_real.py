"""A service call may read bundled notes. Only an active user request may save."""
import asyncio
import json

from agentscope.message import ToolResultState
from foundry.agent_server.middlewares import UNVERIFIED
from foundry.agent_server.dispatcher import build_tools
from foundry.task import TaskStore
from test_finance_public_stream_runtime import Session, TextBlock, call


def test_completion_operation_stays_bound_to_the_original_user_message(tmp_path, monkeypatch):
    monkeypatch.setattr("foundry.finance_completion_operations.DEFAULT_MAX_REPAIRS", 0)
    task = TaskStore(tmp_path / "var").create(title="待核对")
    session = Session(task, "completion-runtime-real")
    session.reply([call("save_explanation_draft", "save-call-needs-review",
                        spec={"title": "待核对", "body": "本次判断仍需资料支持。"})],
                  [TextBlock(text="模型声称保存完成")], text="FIRST_USER_SAVE_NEEDS_REVIEW")
    result = session.raw["save_explanation_draft"]
    operation = result["completion_operation"]
    assert operation["status"] == "needs_review"
    assert operation["revisions"][0]["call_id"] == "save-call-needs-review"
    key = session.agent.request_key
    assert operation["request_key"] == key
    # Without registered requirements a saved draft cannot prove completion.
    assert not session.deliveries and session.public == UNVERIFIED
    assert len(session.model.requests) == 2
    session.reply([TextBlock(text="SECOND_USER_CAN_CONTINUE_DONE")], text="SECOND_USER_CAN_CONTINUE")
    assert session.agent.request_key != key and not session.deliveries
    assert session.public == "SECOND_USER_CAN_CONTINUE_DONE"
    assert "FIRST_USER_SAVE_NEEDS_REVIEW" in session.agent.state.model_dump_json()
    records = list((task.root / "analysis/completion_operations").glob("*.json"))
    assert len(records) == 1
    persisted = json.loads(records[0].read_text())
    assert persisted["request_key"] == key and persisted["status"] == "needs_review"


def test_preflight_method_resource_without_human_event_and_save_guard(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="方法预检")
    task.record_session("preflight", role="analysis")
    tools = {t.name: t for t in build_tools(var_root=task.store.var_root, session_id="preflight",
                                           seat="analysis", workspace=task.root / "analysis")}
    resource = asyncio.run(tools["method-resource"](skill="financial-statements", resource="FOUNDRY.md"))
    assert resource.state == ToolResultState.SUCCESS
    data = json.loads(resource.content[0].text)
    assert data["resource"] == "FOUNDRY.md" and data["skill"] == "financial-statements"
    assert "save_explanation_draft" in data["content"]
    save = asyncio.run(tools["save_explanation_draft"](spec={"body": "本次判断仍需资料支持。"}))
    assert save.state == ToolResultState.ERROR and "active assistant" in save.content[0].text
    assert not (task.root / "analysis/completion_operations").exists()
