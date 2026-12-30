"""The final answer comes from a verified durable receipt, with no extra model turn."""
import json
from record_helpers import damage_record

import pytest

from foundry.agent_server import middlewares
from test_finance_completion_fingerprint import ratio_case
from test_finance_public_stream_runtime import Session, TextBlock, call
from test_finance_saved_delivery import ratio_spec


@pytest.mark.parametrize("corrupt", [False, True])
def test_complete_receipt_rechecks_the_saved_body(tmp_path, monkeypatch, corrupt):
    manager, _, run, _ = ratio_case(tmp_path)
    verify = middlewares.verify_delivery
    checks = []

    def check(store, spec):
        if corrupt:
            path = manager.analysis.root / "drafts" / (spec["saved_result"]["id"] + ".json")
            draft = json.loads(path.read_text())
            draft["body"] += "未经核对的内容"
            damage_record(path, draft)
        checks.append(spec["call_id"])
        return verify(store, spec)

    monkeypatch.setattr(middlewares, "verify_delivery", check)
    session = Session(manager.task).reply(
        [call("save_explanation_draft", "save", spec=ratio_spec(manager, run))],
        [TextBlock(text="未经验证的完成声明")],
    )
    assert checks == ["save"]
    assert "未经验证的完成声明" not in session.agent.state.model_dump_json()
    if corrupt:
        assert not session.deliveries and session.public == middlewares.UNVERIFIED
        return
    assert len(session.model.requests) == 1 and not session.public
    delivery, = session.deliveries
    assert delivery["status"] == "verified" and delivery["channel"] == "tool/result"
    bindings = delivery["bindings"]
    assert bindings["completion_status"] == "complete" and bindings["session_id"] == session.session
    draft = manager.analysis.get_draft(bindings["draft_id"])
    assert draft["content_hash"] == bindings["draft_content_hash"]
    assert delivery["final_response"] == session.raw["save_explanation_draft"]["final_response"]
    persisted = session.agent.state.context[-1].get_content_blocks("tool_result")
    assert persisted[0].output == delivery["final_response"]
