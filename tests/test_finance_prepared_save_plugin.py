"""The registered save schema supports short saves without fabricated bodies."""
import asyncio
from copy import deepcopy

from agentscope.message import ToolResultState
from jsonschema import Draft202012Validator

from foundry.agent_server import agent
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat
from test_analysis_runtime import registered_tools

SHORT = {"use_prepared_template": True, "run_ids": ["run-owned"], "requirements_id": "requirements-owned",
         "qualitative_note": "保留专业复核限制。"}


def test_registered_schema_accepts_short_and_existing_body_saves():
    tool = next(t for t in tools_for_seat("analysis") if t["name"] == "save_explanation_draft")
    schema = tool["parameters"]
    validate = Draft202012Validator(schema)
    for spec in (SHORT, {**SHORT, "qualitative_note": ""}, {**SHORT, "parent_id": "draft-owned"},
                 {"body": "经理说明"}, {"body": "经理说明", "use_prepared_template": False}):
        validate.validate({"spec": spec})
    invalid = [
        {"use_prepared_template": True, "requirements_id": "requirements-owned"},
        {**SHORT, "run_ids": []}, {**SHORT, "requirements_id": ""},
        {"use_prepared_template": True, "run_ids": ["run-owned"]},
        {**SHORT, "use_prepared_template": "true"}, {"body": "原文", "qualitative_note": "不得忽略"},
        {"run_ids": ["run-owned"]},
    ]
    for field in ("body", "body_template", "document", "claims", "fact_ids"):
        invalid.append({**SHORT, field: [] if field in ("claims", "fact_ids") else ""})
    for spec in invalid:
        assert not validate.is_valid({"spec": spec}), spec
    fields = schema["properties"]["spec"]["properties"]
    assert fields["use_prepared_template"]["type"] == "boolean"
    assert fields["qualitative_note"]["type"] == "string"


def test_registered_tool_forwards_short_spec_without_fabricating_a_body(tmp_path, monkeypatch):
    task = TaskStore(tmp_path / "var").create(title="专业复核")
    task.record_session("parent", role="analysis")
    save = registered_tools(task)["save_explanation_draft"]
    calls = []

    def record(self, operation, call_id, spec):
        calls.append((self.session_id, operation, call_id, spec))
        return {"id": "saved"}

    monkeypatch.setattr(agent, "current_tool_call", lambda: ("request", "short-save"))
    monkeypatch.setattr(FinanceStore, "save_completion_draft", record)
    chunk = asyncio.run(save(spec=deepcopy(SHORT)))
    assert chunk.state == ToolResultState.SUCCESS, chunk.content
    (session, operation, identity, spec), = calls
    assert session == "parent" and operation and identity == "short-save"
    assert spec == SHORT
