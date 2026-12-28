"""Readable save snapshots retain raw authority, diagnostics and the v2 result."""
from copy import deepcopy
import hashlib
import json

import pytest

from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION
from test_finance_performance_semantics import performance_case
from test_finance_runtime_payload import model_view, restore_table



PAIR = "本期履约收入与其对应收款分别按履约确认与债权形成追踪。"
UNCITED = "模型边界值为0。"
CLEAR = "收入按履约假设确认；相关收款清偿对应已识别债权；部分清偿保留未结清余额。"
IDENTITIES = ("id", "task_id", "requirements_id", "run_ids", "content_hash")
QUALITY = ("status", "issues", "readability", "status_dimensions", "claim_semantics_version")


def render(raw, tool="save_explanation_draft"):
    from foundry.model_result import project_tool_output

    observed = project_tool_output(tool, raw)
    assert observed["raw_json"] == raw
    return observed, json.loads(observed["model_text"])


def residual(data, omitted):
    expected = deepcopy(data)
    for pointer in omitted:
        parts = pointer[1:].split("/")
        target = expected
        for part in parts[:-1]:
            target = target[int(part)] if isinstance(target, list) else target[part]
        del target[parts[-1]]
    return expected


def assert_snapshot(packet, saved, raw=None):
    meta = packet["_model_projection"]
    assert meta["schema"] == "foundry.model-result.v2" and meta["full_result"] is False
    assert meta["readable_receipt"]["kind"] == "convenience_duplicate"
    assert meta["readable_receipt"]["source"] == "decoded result"
    assert "authority" in meta["readable_receipt"]["instruction"]
    expected_residual = residual(saved, meta["omitted_paths"])
    assert restore_table(packet) == expected_residual
    expected = {name: saved[name] for name in IDENTITIES}
    expected["quality"] = {name: saved["quality"][name] for name in QUALITY}
    expected.update({name: saved[name] for name in ("completion", "final_response", "delivery_contract")})
    assert packet["receipt"] == expected
    assert len(json.dumps(packet, ensure_ascii=False, separators=(",", ":")).encode()) <= 48000
    raw = raw if raw is not None else json.dumps(saved, ensure_ascii=False)
    assert meta["raw_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    # Requirements, source posture and qualification remain in the full decoded
    # residual, even though the convenience duplicate is intentionally smaller.
    decoded = restore_table(packet)
    for key in ("requirements", "dataset_freshness", "evidence_posture", "evidence_report"):
        assert decoded["quality"][key] == expected_residual["quality"][key]
    assert decoded.get("completion_operation") == expected_residual.get("completion_operation")


@pytest.fixture(scope="module")
def actual_receipts(tmp_path_factory):
    path = tmp_path_factory.mktemp("real-readable-save")
    service, _, _, run = performance_case(path)
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    bad = service.save_explanation_draft({**prepared["save_template_spec"],
        "qualitative_note": PAIR + UNCITED})
    good = service.save_explanation_draft({**prepared["save_template_spec"], "parent_id": bad["id"],
        "qualitative_note": CLEAR})
    assert any(i["code"] == "uncited_number" and i["text"] == "0" for i in bad["quality"]["issues"])
    assert bad["quality"]["readability"]["issues"]
    assert bad["completion"]["status"] != "complete" and good["completion"]["status"] == "complete"
    for name, data in (("prepared", prepared), ("repair", bad), ("complete", good)):
        (path / f"actual-{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return prepared, bad, good, path


@pytest.mark.parametrize("index", [1, 2], ids=["repair-with-advice", "complete"])
def test_real_prepare_save_registered_render_exposes_exact_snapshot(actual_receipts, index):
    prepared, _, _, path = actual_receipts
    assert len(prepared["facts"]) == 13 and len(prepared["input_facts"]) == 16
    saved = actual_receipts[index]
    raw = json.dumps(saved, ensure_ascii=False)
    observed, packet = render(raw)
    (path / f"registered-render-{index}.json").write_text(json.dumps(observed, ensure_ascii=False, indent=2))
    assert_snapshot(packet, saved)
    assert saved["quality"]["claim_semantics_version"] == CLAIM_SEMANTICS_VERSION


@pytest.mark.parametrize("status", ["complete", "repair_available", "awaiting_input", "needs_review",
                                    "timed_out", "cancelled", "failed"])
@pytest.mark.parametrize("mixed", [False, True], ids=["empty", "mixed-issues"])
def test_same_returned_status_never_borrows_historical_complete(actual_receipts, status, mixed):
    saved = deepcopy(actual_receipts[2])
    saved["completion"].update(status=status, original_requirements_completed=status == "complete")
    saved["delivery_contract"]["completion_status"] = status
    saved["quality"]["issues"] = ([{"code": "foreign_scope", "severity": "error", "text": "旧稿",
        "position": 7, "details": {"requirements_id": "FOREIGN-REQ", "counts_as_amount_evidence": False}},
        {"code": "missing_source", "severity": "warning", "text": "来源", "position": 11}] if mixed else [])
    saved["completion_operation"] = {"status": status, "current": {"receipt_id": saved["completion"]["id"]},
        "revisions": [{"status": "complete", "receipt_id": "HISTORICAL-COMPLETE", "payload": {"body": "history"}}]}
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert_snapshot(packet, saved)
    assert packet["receipt"]["completion"]["status"] == status
    assert packet["receipt"]["completion"]["id"] != "HISTORICAL-COMPLETE"


@pytest.mark.parametrize("field", ["receipt", "unknown_financial_detail", "foreign_completion"])
def test_unknown_or_conflicting_fields_remain_in_decoded_result(actual_receipts, field):
    saved = deepcopy(actual_receipts[1])
    saved[field] = {"status": "complete", "requirements_id": "FOREIGN", "amount": "9007199254740993"}
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert restore_table(packet) == residual(saved, packet["_model_projection"]["omitted_paths"])
    if field == "receipt":
        assert "receipt" not in packet and "readable_receipt" not in packet["_model_projection"]
    else:
        assert_snapshot(packet, saved)


@pytest.mark.parametrize("field", ["final_response", "delivery_contract", "task_id", "content_hash"])
def test_unsupported_receipt_shape_keeps_old_encoded_fallback(actual_receipts, field):
    saved = deepcopy(actual_receipts[2])
    del saved[field]
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert "receipt" not in packet and "readable_receipt" not in packet["_model_projection"]
    assert restore_table(packet) == residual(saved, packet["_model_projection"]["omitted_paths"])


@pytest.mark.parametrize("field,value", [("completion", "complete"), ("completion", []),
    ("run_ids", []), ("run_ids", [None]), ("quality.status_dimensions", "pass")])
def test_malformed_receipt_shape_is_not_given_a_convenience_snapshot(actual_receipts, field, value):
    saved = deepcopy(actual_receipts[1])
    target = saved
    parts = field.split(".")
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = value
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert "receipt" not in packet and "readable_receipt" not in packet["_model_projection"]
    assert restore_table(packet) == residual(saved, packet["_model_projection"]["omitted_paths"])


def test_large_diagnostics_keep_all_issues_even_when_duplicate_exceeds_budget(actual_receipts):
    saved = deepcopy(actual_receipts[1])
    saved["quality"]["issues"] = [{"code": f"issue-{i}", "text": hashlib.sha256(str(i).encode()).hexdigest() * 2,
        "position": i, "severity": "error"} for i in range(90)]
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert packet["_model_projection"]["full_result"] is False
    assert "receipt" not in packet
    assert restore_table(packet) == residual(saved, packet["_model_projection"]["omitted_paths"])
    assert len(restore_table(packet)["quality"]["issues"]) == 90


def test_large_requirements_overflow_is_explicit_not_a_complete_receipt(actual_receipts):
    saved = deepcopy(actual_receipts[1])
    saved["quality"]["requirements"]["independent"] = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(1000))
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert packet["code"] == "FOUNDRY_MODEL_RESULT_TOO_LARGE" and packet["model_view_complete"] is False
    assert "completion" not in packet and "receipt" not in packet


@pytest.mark.parametrize("number", ["9007199254740993", "1e400", "1e-400", "0.123456789012345678901", "-0"])
def test_unsafe_save_numbers_do_not_acquire_readable_authority(actual_receipts, number):
    raw = json.dumps(actual_receipts[1], ensure_ascii=False)
    raw = raw[:-1] + ',"unsafe_amount":' + number + '}'
    _, packet = render(raw)
    assert packet["code"] == "FOUNDRY_MODEL_RESULT_TOO_LARGE" and packet["model_view_complete"] is False
    assert "receipt" not in packet


@pytest.mark.parametrize("key", ["$r", "$v", "$foundry_ref", "_model_projection"])
def test_reserved_save_fields_fail_closed(actual_receipts, key):
    saved = deepcopy(actual_receipts[1])
    saved["nested_source"] = {key: {"completion": "complete"}}
    _, packet = render(json.dumps(saved, ensure_ascii=False))
    assert packet["code"] == "FOUNDRY_MODEL_RESULT_TOO_LARGE" and packet["model_view_complete"] is False
    assert "receipt" not in packet


def test_short_note_guidance_does_not_create_a_numeric_exemption(actual_receipts):
    prepared, bad, good, _ = actual_receipts
    summary = prepared["writing_guidance"]["summary"]
    assert "模板未表达" in summary and "边界数字" in summary and "空串" in summary
    assert "必要" in summary
    assert UNCITED in bad["body_template"] and CLEAR in good["body_template"]
    assert any(i["code"] == "uncited_number" and i["text"] == "0" for i in bad["quality"]["issues"])
    assert all(good["quality"][key] == good["explanation_check"][key] for key in ("issues", "readability"))


def test_necessary_additional_qualified_reference_is_still_allowed(tmp_path):
    service, _, _, run = performance_case(tmp_path)
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    fact = prepared["facts"][0]
    note = "补充核对注册输出：" + fact["reference_template"]["body_token"] + "。"
    saved = service.save_explanation_draft({**prepared["save_template_spec"], "qualitative_note": note})
    assert note in saved["body_template"]
    assert saved["quality"]["status"] == "pass" and saved["completion"]["status"] == "complete"
    assert any(claim.get("fact_id") == fact["id"] for claim in saved["claims"])


@pytest.mark.parametrize("raw", ["not JSON", "{broken", '{"completion":"complete",' + 'x' * 50000])
def test_malformed_save_keeps_existing_raw_or_explicit_overflow(raw):
    text = model_view("save_explanation_draft", raw)
    if len(raw.encode()) <= 48000:
        assert text == raw
    else:
        packet = json.loads(text)
        assert packet["code"] == "FOUNDRY_MODEL_RESULT_TOO_LARGE"
        assert packet["model_view_complete"] is False and "receipt" not in packet


@pytest.mark.parametrize("repair", [False, True], ids=["complete-final", "repair-and-qualification"])
def test_production_sdk_next_model_tool_result_keeps_raw_native_authority(tmp_path, repair):
    service, context, _, initial = performance_case(tmp_path)
    from test_finance_public_stream_runtime import Session, TextBlock, ToolResultState, call, prepare, scenario

    public = ("来源绑定输入均具备金额证据资格。Input_facts are model_verified." if repair
              else "按来源核对履约与债权清偿。")

    def save(result):
        spec = {**result["prepare_explanation"]["save_template_spec"],
                "qualitative_note": PAIR + UNCITED if repair else CLEAR}
        return [TextBlock(text=public), call("save_explanation_draft", "receipt-save", spec=spec)]

    session = Session(service.task).reply(scenario(initial), prepare, save, [TextBlock(text="模型扩写了正文没有的检查明细。")])
    assert len(session.model.requests) == (4 if repair else 3)
    assert len(session.tools) == 3 and all(e.state == ToolResultState.SUCCESS for e in session.tools)
    saved = session.raw["save_explanation_draft"]
    raw = json.dumps(saved, ensure_ascii=False)
    view, packet = render(raw)
    assert session.tools[-1].metadata["model_result_render"] == view["metadata"]["model_result_render"]
    assert_snapshot(packet, saved, raw)
    assert saved["completion"]["status"] == ("repair_available" if repair else "complete")
    prepared = session.raw["prepare_explanation"]
    assert len(prepared["facts"]) == 13 and len(prepared["input_facts"]) == 16
    assert all(not f["evidence_eligibility"]["counts_as_amount_evidence"] for f in prepared["input_facts"])
    assert all(f["evidence_eligibility"]["counts_as_amount_evidence"] for f in prepared["facts"])
    persisted = service.analysis.get_draft(saved["id"])
    for key in ("body", "body_template", "claims", "run_ids", "requirements_id", "content_hash"):
        assert persisted[key] == saved[key]
    if repair:
        assert UNCITED in persisted["body_template"]
        assert any(i["code"] == "uncited_number" and i["text"] == "0" for i in packet["receipt"]["quality"]["issues"])
    _, proof, _ = next(r for r in session.proofs if r[0]["text"] == public)
    assert proof["status"] == ("contradicted" if repair else "unchanged")
    assert proof["bindings"]["claim_semantics_version"] == CLAIM_SEMANTICS_VERSION
    assert "模型扩写" not in session.public
    if repair:
        assert not session.deliveries
        assert session.public == proof["delivered_text"] + saved["final_response"]
        assert "repair_available" in session.model.requests[-1][-1].model_dump_json()
        assert public not in session.agent.state.model_dump_json()
    else:
        assert session.public == public
        delivery, = session.deliveries
        assert delivery["status"] == "verified" and delivery["final_response"] == saved["final_response"]
        assert delivery["final_response_sha256"] == hashlib.sha256(saved["final_response"].encode()).hexdigest()
        assert delivery["bindings"]["draft_id"] == saved["id"]
        assert delivery["bindings"]["receipt_id"] == saved["completion"]["id"]
        assert delivery["bindings"]["draft_content_hash"] == saved["content_hash"]
