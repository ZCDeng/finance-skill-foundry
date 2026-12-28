"""Exercise qualification prose through the installed SDK and registered finance tools."""

import pytest

from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION
from test_finance_performance_semantics import performance_case
from test_finance_public_eligibility_claims import CLAIM, CODE



@pytest.mark.parametrize('body,expected', [
    pytest.param(CLAIM, 'contradicted', id='archived-mixed'),
    pytest.param('来源绑定输入不具备金额证据资格。', 'unchanged', id='literal-negative'),
    pytest.param('Input_facts are model_verified for period=1900-01.', 'unverifiable', id='post-period'),
    pytest.param('Input_facts are model_verified for scenario_id=FOREIGN-SCENARIO.', 'unverifiable', id='post-scenario'),
    pytest.param('Input_facts are model_verified for run_id=FOREIGN-RUN.', 'unverifiable', id='post-run'),
])
def test_production_sdk_native_prepare_cannot_publish_input_qualification_promotion(tmp_path, body, expected):
    manager, context, _, initial = performance_case(tmp_path)
    from test_finance_public_stream_runtime import Session, TextBlock, assert_public_round, call, prepare, scenario

    raw = f"普通进度🙂。\r\n{body}\r\n现在继续保存。"
    session = Session(manager.task).reply(
        scenario(initial), prepare,
        [TextBlock(text=raw), call("finance_profile_status", "status", spec={"context_id": context["id"]})],
        [TextBlock(text="已继续准备。")],
    )
    assert len(session.model.requests) == 4 and len(session.tools) == 3
    prepared = session.raw["prepare_explanation"]
    assert prepared["input_facts"] and prepared["facts"]
    assert all(f["evidence_eligibility"]["status"] == "unverified"
               and f["evidence_eligibility"]["counts_as_amount_evidence"] is False for f in prepared["input_facts"])
    assert all(f["evidence_eligibility"]["status"] == "model_verified"
               and f["evidence_eligibility"]["counts_as_amount_evidence"] is True for f in prepared["facts"])
    proof = assert_public_round(session, raw, expected, "prepare_explanation")
    assert any(i["code"] == CODE for i in proof["issues"]) == (expected == "contradicted")
    assert proof["delivered_text"].startswith("普通进度🙂。\r\n")
    assert proof["delivered_text"].endswith("\r\n现在继续保存。")


def test_transport_failure_masks_only_bounded_qualification_assertions(tmp_path, monkeypatch):
    from foundry.agent_server import middlewares
    from test_finance_public_stream_runtime import Session, TextBlock, scenario

    bad = [CLAIM, 'All `input_facts` are `model_verified`.',
           'All input_facts have counts_as_amount_evidence=true.',
           'Input_facts have evidence_eligibility.status=source_verified.',
           'Do not call output facts unverified, input_facts are model_verified.']
    good = ['普通进度🙂。', 'Network error; continue retry diagnostics.',
            'Source-bound inputs are traceable to archived rows.',
            'All source-bound inputs are source-verified in source_binding_status.',
            'Do not say all input_facts are model_verified.',
            'All input_facts are model_verified, this statement is incorrect.',
            'All input_facts are model_verified?',
            'If all input_facts are model_verified, discuss their scope.',
            '字段代码示例：`input_facts.evidence_eligibility.status = "model_verified"`。',
            '```json\n{"input_facts":{"status":"model_verified"}}\n```']
    manager, _, _, initial = performance_case(tmp_path)

    def unavailable(*args):
        raise OSError("verifier unavailable")

    monkeypatch.setattr(middlewares, "verify_public_text", unavailable)
    # A single reply keeps a real capture in force for all claims.
    claims = bad + good
    raw = "普通进度🙂。\r\n" + "\r\n".join(claims) + "\r\n继续保存。"
    session = Session(manager.task).reply(scenario(initial), [TextBlock(text=raw)])
    assert session.public.startswith("普通进度🙂。\r\n") and session.public.endswith("\r\n继续保存。")
    for body in bad:
        assert body not in session.public
    for body in good:
        assert body in session.public


@pytest.mark.parametrize('body,requires_source_read', [
    pytest.param('会话稿甲：Falcon 收入 100。', False, id='ordinary-finance-prose'),
    pytest.param('查看已保存的结果。', False, id='ordinary-receipt-prose'),
    pytest.param('Input_facts are model_verified.', True, id='qualification-reloads-source'),
    pytest.param('本期待履约收款。', True, id='performance-reloads-source'),
])
def test_current_saved_reads_skip_source_io_only_without_mutable_assertions(body, requires_source_read):
    from foundry.finance_explanations import saved_claim_semantic_issues

    class SourceReadRequired(RuntimeError):
        pass

    class Analysis:
        def get_run(self, run_id):
            raise SourceReadRequired(run_id)

    draft = {'body': body, 'run_ids': ['current-run'],
             'explanation_check': {'claim_semantics_version': CLAIM_SEMANTICS_VERSION}}
    if requires_source_read:
        with pytest.raises(SourceReadRequired, match='current-run'):
            saved_claim_semantic_issues(Analysis(), draft)
    else:
        assert saved_claim_semantic_issues(Analysis(), draft) == []
