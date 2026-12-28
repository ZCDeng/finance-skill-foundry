"""Finite diff aliases share current native, save, and actual SDK boundaries."""
from copy import deepcopy
import json

import pytest

from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION, check_claim_semantics
from foundry.finance_explanations import saved_claim_semantic_issues
from test_finance_performance_semantics import performance_case
from test_finance_professional_protocol import _template_case
from test_finance_public_text_verification import public_proof as public_proof, tree, verify


CODE = 'model_check_difference_claim_mismatch'
LIVE_LINE = '**12 项 model_checks 全部 pass**（diff 均为 0）'
BARE_LINE = 'all model_checks（diff=0）'
CORRECT_LINE = ('Nine equality checks have diff=0; all 12 model checks pass, '
                'and the three threshold checks have positive margins.')
LIVE_MESSAGE = '''运行成功。核对要点：

- **run_id** `996073d08b78457e98a56f4c76971929`，`execution_status: succeeded`
- **requirements_id** `a9b27c88ba3d427c8016f087657d2cc5` 与语义指纹 `8aab239d...` 均与我的登记一致 ✓
- 16 项输入与 8 项边界全部 `source_verified`，13 项派生输出全部 `source_verified` 且 `check_status: pass`
- **12 项 model_checks 全部 pass**（diff 均为 0）

先记录进度，再准备事实引用。'''


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    return performance_case(tmp_path_factory.mktemp('diff-native'))[-1]


@pytest.mark.parametrize('body', [
    LIVE_LINE, LIVE_MESSAGE, BARE_LINE, 'All model checks (diffs = 0).',
    'All model checks have DIFF = 0.00', 'All model checks have DIFF = 0.00.',
    'All model checks (diff=0.).', 'All model checks have differences=0.00.',
    'All model checks have differences=0.', 'All model checks pass with diffs are zero.',
    'All model checks pass with zero diffs.', 'All model checks have 0.00 diff.',
    '所有模型检查（DIFFS 均为零）。', '所有模型检查（DIFFS均为零）。',
    '所有模型检查均diff为零。', '所有模型检查（zero diffs即零差额）。',
])
def test_diff_alias_contradiction_retains_native_identity_and_span(native, body):
    checks = native['result']['model_checks']
    assert all(c['status'] == 'pass' for c in checks)
    assert [c['difference'] for c in checks[-3:]] == ['90', '197', '197']
    found = [i for i in check_claim_semantics(body, [], runs=[native]) if i['code'] == CODE]
    assert len(found) == 1
    issue = found[0]
    assert issue['run_id'] == native['id'] and issue['output_hash'] == native['output_hash']
    assert issue['all_checks_passed'] is True
    assert [c['difference'] for c in issue['nonzero_checks']] == ['90', '197', '197']
    assert body[issue['position']:].startswith(issue['text'])


@pytest.mark.parametrize('body', [
    'All model checks pass.', CORRECT_LINE,
    'All model checks pass; revenue has diff=0.',
    'All model checks pass; cash_sufficiency has diff=0.',
    'All model checks pass. Revenue has zero diffs.',
    'All model checks do not have zero diffs.',
    'If all model checks have diff=0, discuss the result.',
    'All model checks have diff=0?',
    'All model checks have diff=0, this statement is incorrect.',
    'All model checks have nonzero diffs.', 'All model checks have diff=0.01.',
    'All model checks have diff=0.001.', 'All model checks have diff=0.1.',
    'All model checks have diff=10.0.', 'All model checks have differences=0.01.',
    'All model checks have 0.001 diffs.',
    'All model checks have non**zero diffs**.',
    'All model checks have diffusion=0.', 'All model checks have different=0.',
    'All model checks have nondiff=0.', 'All model checks have diff_amount=0.',
    'All model checks have zero nondiffs.', 'All model checks have zero diffusion.',
    '```\nAll model checks have diff=0.\n```',
])
def test_diff_alias_does_not_expand_existing_subject_or_assertion_scope(native, body):
    assert check_claim_semantics(body, [], runs=[native]) == []


@pytest.mark.parametrize('mode', ['all_zero', 'missing', 'missing_difference', 'nonnumeric', 'hash', 'multiple'])
def test_alias_needs_one_integrity_bound_native_result(native, mode):
    from foundry.analysis import _hash
    run = deepcopy(native)
    runs = [run]
    if mode == 'all_zero':
        for check in run['result']['model_checks']:
            check['difference'] = '0'
        run['output_hash'] = _hash(run['result'])
    elif mode == 'missing':
        runs = []
    elif mode in {'missing_difference', 'nonnumeric'}:
        run['result']['model_checks'][0]['difference'] = None if mode == 'missing_difference' else 'unknown'
        run['output_hash'] = _hash(run['result'])
    elif mode == 'hash':
        run['output_hash'] = 'wrong'
    else:
        runs.append({**deepcopy(run), 'id': 'unresolved-second-run'})
    # Synthetic mutations are authority controls, never engine-produced facts.
    assert check_claim_semantics(LIVE_LINE, [], runs=runs) == []


@pytest.mark.parametrize('short', [False, True])
def test_diff_ordinary_short_save_and_legacy_readonly_recheck(tmp_path, short):
    service, _, _, run = performance_case(tmp_path)
    old_run = deepcopy(service.analysis.get_run(run['id']))
    prepared = service.prepare_explanation({'run_ids': [run['id']]})
    spec = ({**prepared['save_template_spec'], 'qualitative_note': LIVE_LINE} if short else
            {**prepared['draft_template'], 'body': prepared['draft_template']['body'] + '\n' + LIVE_LINE})
    draft = service.save_explanation_draft(spec)
    stored = deepcopy(service.analysis.get_draft(draft['id']))
    issues = [i for i in draft['quality']['issues'] if i['code'] == CODE]
    # Persist observations before RED assertions, retaining actual old behavior.
    observation = {'short': short, 'run_id': run['id'], 'output_hash': run['output_hash'],
                   'draft_id': draft['id'], 'quality': draft['quality'], 'completion': draft['completion'],
                   'claim_semantics_version': CLAIM_SEMANTICS_VERSION, 'provider_calls': 0}
    (tmp_path / 'actual-diff-save.json').write_text(json.dumps(observation, ensure_ascii=False, indent=2))
    assert len(issues) == 1
    assert draft['completion']['status'] != 'complete'
    fixed = service.save_explanation_draft({**prepared['save_template_spec'], 'parent_id': draft['id'],
        'qualitative_note': '模型检查按原生等式或阈值规则呈现；通过状态不表示所有差额为零。'})
    assert fixed['completion']['status'] == 'complete', fixed['quality']
    legacy = {**deepcopy(stored), 'explanation_check': {
        **stored['explanation_check'], 'claim_semantics_version': 15}}
    before_legacy = deepcopy(legacy)
    assert any(i['code'] == CODE for i in saved_claim_semantic_issues(service.analysis, legacy))
    assert legacy == before_legacy
    assert service.analysis.get_draft(draft['id']) == stored
    assert service.analysis.get_run(run['id']) == old_run
    observation.update(revision_id=fixed['id'], revision_parent_id=fixed['parent_id'],
                       revision_completion=fixed['completion'], legacy_epoch=15,
                       legacy_readonly_recheck_detected=True, old_draft_and_run_unchanged=True)
    (tmp_path / 'actual-diff-save.json').write_text(json.dumps(observation, ensure_ascii=False, indent=2))


@pytest.mark.parametrize('text', [LIVE_LINE, BARE_LINE])
def test_current_public_proof_projects_only_diff_line_and_does_not_write(public_proof, text):
    service, _, _, run, spec = public_proof
    raw = '普通进度🙂。\r\n' + text + '\r\n继续准备。'
    before = tree(service.task)
    proof = verify(service, {**spec, 'text': raw})
    assert tree(service.task) == before
    assert proof['verified'] and proof['status'] == 'contradicted', proof
    assert proof['bindings']['output_hash'] == run['output_hash']
    assert proof['bindings']['claim_semantics_version'] == CLAIM_SEMANTICS_VERSION
    assert proof['delivered_text'].startswith('普通进度🙂。\r\n')
    assert proof['delivered_text'].endswith('\r\n继续准备。')
    assert text not in proof['delivered_text']


@pytest.mark.parametrize('text,affected', [
    (BARE_LINE, True), ('cash_sufficiency diff=0', True), ('cash_sufficiency diffs=0', True),
    ('cash_sufficiency diff均为0', True),
    ('cash_sufficiency difference=0', True), ('cash_sufficiency diffusion=0', False),
    ('cash_sufficiency nondiff=0', False), ('普通业务 diff=0', False),
])
def test_python_missing_authority_named_alias_fallback_is_finite(public_proof, text, affected):
    _, manager, _, _, spec = public_proof
    raw = '普通进度。\n' + text + '\n继续。'
    before = tree(manager.task)
    proof = verify(manager, {**spec, 'text': raw})
    assert tree(manager.task) == before
    assert not proof['verified'] and proof['status'] == 'unverifiable'
    assert proof['bindings'] is None and proof['issues'] == []
    assert proof['delivered_text'] == ('普通进度。\n模型检查摘要尚未核实，正在依据当前运行继续核对。\n继续。'
                                        if affected else raw)


@pytest.mark.parametrize("epoch", [CLAIM_SEMANTICS_VERSION, CLAIM_SEMANTICS_VERSION - 1,
                                   CLAIM_SEMANTICS_VERSION + 1, str(CLAIM_SEMANTICS_VERSION), None, "missing"])
def test_runtime_diff_rejects_stale_proofs(tmp_path, monkeypatch, epoch):
    from foundry.agent_server import middlewares
    from test_finance_public_stream_runtime import Session, TextBlock, scenario

    manager, _, _, initial = _template_case(tmp_path)
    verify = middlewares.verify_public_text

    def mismatched(store, spec):
        proof = verify(store, spec)
        assert proof["verified"]
        if epoch == "missing":
            del proof["bindings"]["claim_semantics_version"]
        else:
            proof["bindings"]["claim_semantics_version"] = epoch
        return proof

    monkeypatch.setattr(middlewares, "verify_public_text", mismatched)
    session = Session(manager.task).reply(scenario(initial), [TextBlock(text=CORRECT_LINE)])
    assert len(session.proofs) == 1
    assert (session.public == CORRECT_LINE) == (epoch == CLAIM_SEMANTICS_VERSION)
    if epoch != CLAIM_SEMANTICS_VERSION:
        assert "尚未核实" in session.public


@pytest.mark.parametrize('line,contradicted', [(LIVE_LINE, True), (BARE_LINE, True), (CORRECT_LINE, False)])
def test_actual_sdk_diff_alias_across_stream_history_and_wire(tmp_path, line, contradicted):
    from test_finance_public_stream_runtime import check_scenario_claim

    check_scenario_claim(tmp_path, line, contradicted)
