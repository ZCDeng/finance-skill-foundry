"""An input gap ends the turn without announcing completion or executing a late write."""
import json

import pytest
from agentscope.message import ToolResultState
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore
from test_finance_public_stream_runtime import Session, TextBlock, call


@pytest.mark.parametrize("late_todo", [True, False])
def test_input_gap_terminal_reply_and_late_todo_guard(tmp_path, late_todo):
    service = FinanceStore(TaskStore(tmp_path / "var").create(title="终态收口"))
    path = tmp_path / "amounts.json"
    scope = {"ledger": "L1", "organization": "O1", "period": "2026-08",
             "currency": "CNY", "unit": "元", "scenario": "actual"}
    path.write_text(json.dumps([{**scope, "account_code": "1",
                                 "management_account": "revenue", "amount": "25"}]))
    source = service.analysis.add_dataset(path, name="只有金额")
    context = service.save_context({"bindings": {"source": source["id"]},
                                    "scopes": {"source": scope}})
    requirement = service.analysis_requirements_save({
        "question": "解释量价变化并核查可用来源", "bindings": context["bindings"],
        "items": [{"id": "pq", "metric": "price_quantity", "requires_drilldown": True}],
    })
    run = service.run_metric({"context_id": context["id"],
                              "metric": {"kind": "account_total", "accounts": ["revenue"]}})
    assert run["execution_status"] == "succeeded"
    calls = [call("save_explanation_draft", "terminal-save", spec={
        "body": "需要补充数量与单价资料；原量价分析尚未完成。",
        "requirements_id": requirement["id"], "run_ids": [run["id"]],
    })]
    if late_todo:
        calls.append(call("todo_write", "late-todo", todos=[{"content": "记录", "status": "completed"}]))
    session = Session(service.task).reply(calls, [TextBlock(text="虚假完成")])
    assert len(session.model.requests) == 1 and not session.public
    assert len(session.tools) == len(calls)
    if late_todo:
        assert session.tools[-1].state == ToolResultState.DENIED
    delivery, = session.deliveries
    saved = session.raw["save_explanation_draft"]
    assert delivery["final_response"] == saved["final_response"]
    assert delivery["bindings"]["completion_status"] == "awaiting_input"
    assert "已保存完成" not in delivery["final_response"]
    assert saved["completion"]["status"] == saved["completion_operation"]["status"] == "awaiting_input"
    assert saved["completion"]["stop_reason"] == "verified_input_gap"
    assert saved["completion"]["original_requirements_completed"] is False
    assert saved["completion"]["repair_allowed"] is False
    assert saved["run_ids"] == [run["id"]]
    assert "未完成" in saved["body"]
    persisted = service.analysis.get_draft(saved["id"])
    assert persisted["body"] == saved["body"] and persisted["content_hash"] == saved["content_hash"]
    coverage = persisted["explanation_check"]["requirements"]
    assert coverage["original_requirements_completed"] is False
    item = coverage["items"][0]
    assert item["requires_drilldown"] is True and item["provenance_status"] == "pending"
    assert item["status"] == "missing_data" and item["input_gap"]["sources"]
    session.reply([TextBlock(text="NEXT_REQUEST_NO_SAVE")])
    assert session.public == "NEXT_REQUEST_NO_SAVE" and not session.deliveries
