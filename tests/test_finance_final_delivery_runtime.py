"""An unrelated, stale or missing verification must not authorize a saved reply."""
import pytest
from foundry.agent_server import middlewares
from test_finance_completion_fingerprint import ratio_case
from test_finance_public_stream_runtime import Session, TextBlock, call
from test_finance_saved_delivery import ratio_spec


@pytest.mark.parametrize("failure", ["offline", "wrong-session", "wrong-call", "wrong-hash",
                                     "wrong-receipt", "rewritten-text", "unverified"])
def test_untrusted_proof_cannot_publish_completion(tmp_path, monkeypatch, failure):
    manager, _, run, _ = ratio_case(tmp_path)
    verified = []
    verify = middlewares.verify_delivery

    def tamper(store, spec):
        proof = verify(store, spec)
        verified.append(proof["verified"])
        if failure == "offline":
            raise OSError("PRIVATE_SENTINEL")
        if failure == "rewritten-text":
            proof["final_response"] = "虚假结论"
        elif failure == "unverified":
            proof["verified"] = False
        elif failure == "wrong-receipt":
            proof["bindings"]["receipt_id"] = "stale"
        else:
            key = {"wrong-session": "session_id", "wrong-call": "call_id", "wrong-hash": "draft_content_hash"}[failure]
            proof["bindings"][key] = "stale"
        return proof

    monkeypatch.setattr(middlewares, "verify_delivery", tamper)
    session = Session(manager.task).reply(
        [call("save_explanation_draft", "save", spec=ratio_spec(manager, run))],
        [TextBlock(text="所有检查均已通过。")],
    )
    assert verified == [True]
    assert not session.deliveries and session.public == middlewares.UNVERIFIED
    for text in ("所有检查均已通过", "虚假结论", "PRIVATE_SENTINEL"):
        assert text not in session.agent.state.model_dump_json()
