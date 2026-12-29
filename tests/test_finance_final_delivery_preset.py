"""Review limitations survive the end of the request and never become a second answer."""
from agentscope.message import ToolResultState
from test_finance_completion_fingerprint import ratio_case
from test_finance_public_stream_runtime import Session, TextBlock, call
from test_finance_saved_delivery import ratio_spec


def test_analysis_seat_delivers_current_review_receipt_only_once(tmp_path):
    manager, _, run, _ = ratio_case(tmp_path)
    spec = {**ratio_spec(manager, run), "body": "现金余额为 99999 元。"}
    prior = manager.save_explanation_draft(spec)
    assert prior["completion"]["repair_allowed"]
    spec["parent_id"] = prior["id"]
    session = Session(manager.task).reply(
        [call("save_explanation_draft", "review", spec=spec), call("analysis-state", "after")],
        [TextBlock(text="全部步骤已完成，所有检查均已通过。")],
    )
    saved = session.raw["save_explanation_draft"]
    assert saved["completion_operation"]["status"] == "needs_review"
    assert saved["completion"]["status"] != "complete"
    delivery, = session.deliveries
    assert delivery["final_response"] == saved["final_response"]
    assert "仍待专业复核" in delivery["final_response"]
    assert len(session.model.requests) == 1 and session.public == ""
    assert session.tools[-1].state == ToolResultState.DENIED
    assert "全部步骤已完成" not in session.agent.state.model_dump_json()
    session.reply([TextBlock(text="NEXT_REQUEST_NO_SAVE")])
    assert session.public == "NEXT_REQUEST_NO_SAVE" and not session.deliveries
    second = Session(manager.task, "other").reply([TextBlock(text="SECOND_SESSION_NO_SAVE")])
    assert second.public == "SECOND_SESSION_NO_SAVE" and not second.deliveries
    assert saved["id"] not in second.agent.state.model_dump_json()
