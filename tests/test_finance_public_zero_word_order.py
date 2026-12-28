"""Both zero word orders must share the saved and actual SDK native-check boundary."""
import json
from copy import deepcopy

import pytest

from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION, check_claim_semantics
from foundry.finance_explanations import saved_claim_semantic_issues
from test_finance_performance_semantics import performance_case
from test_finance_professional_protocol import _template_case


CODE = 'model_check_difference_claim_mismatch'
CLAIM = 'All 12 model checks `pass` with zero differences.'


@pytest.fixture(scope='module')
def native(tmp_path_factory):
    return _template_case(tmp_path_factory.mktemp('zero-native'))[-1]


@pytest.mark.parametrize('body', [
    CLAIM,
    'All **12** model checks `pass` with **zero differences**.',
    'All model checks pass with 0 differences.',
    'All model checks have 0.00 differences.',
    '所有模型检查零差异。',
    '所有模型检查零差额。',
    'All model checks pass, with zero differences.',
    'All model checks pass with differences equal to zero.',
    'All model checks pass with zero differences; a separate unrelated claim is false.',
])
def test_universal_zero_word_orders_are_contradicted_by_passing_nonzero_margins(native, body):
    assert all(c['status'] == 'pass' for c in native['result']['model_checks'])
    assert any(c['difference'] != '0' for c in native['result']['model_checks'])
    issues = check_claim_semantics(body, [], runs=[native])
    found = [i for i in issues if i['code'] == CODE]
    assert len(found) == 1
    assert found[0]['run_id'] == native['id'] and found[0]['output_hash'] == native['output_hash']
    assert body[found[0]['position']:].startswith(found[0]['text'])


@pytest.mark.parametrize('body', [
    'All 12 model checks `pass`.',
    'Nine equality checks have zero differences; all 12 model checks pass, and the three threshold checks have positive margins.',
    'All model checks do not have zero differences.',
    'If all model checks pass with zero differences, discuss the result.',
    'All model checks pass with zero differences, this statement is incorrect.',
    'All model checks pass with zero differences?',
    'All model checks pass with nonzero differences.',
    'All model checks pass with 0.01 differences.',
    'All model checks pass with non**zero differences**.',
    '全部九项等式核查差额为零，三项阈值核查余量为正。',
    'All model checks pass; revenue has zero differences.',
    '```\nAll model checks pass with zero differences.\n```',
])
def test_scoped_refuted_or_nonzero_statements_are_not_contradictions(native, body):
    assert check_claim_semantics(body, [], runs=[native]) == []


@pytest.mark.parametrize('mode', ['all_zero', 'missing', 'malformed', 'hash', 'multiple'])
def test_zero_leading_phrase_requires_one_integrity_bound_nonzero_native_result(native, mode):
    from foundry.analysis import _hash
    run = deepcopy(native)
    runs = [run]
    if mode == 'all_zero':
        for check in run['result']['model_checks']:
            check['difference'] = '0'
        run['output_hash'] = _hash(run['result'])
    elif mode == 'missing':
        runs = []
    elif mode == 'malformed':
        run['result']['model_checks'][0]['difference'] = None
        run['output_hash'] = _hash(run['result'])
    elif mode == 'hash':
        run['output_hash'] = 'tampered'
    else:
        runs.append({**deepcopy(run), 'id': 'unresolved-second-run'})
    # Synthetic result shapes test disclosure authority only; they do not
    # assert that an engine run or a professional review produced these values.
    assert check_claim_semantics(CLAIM, [], runs=runs) == []


@pytest.mark.parametrize('short', [False, True])
def test_real_ordinary_and_short_save_report_the_zero_leading_issue(tmp_path, short):
    service, _, _, run = performance_case(tmp_path)
    old_run = deepcopy(service.analysis.get_run(run['id']))
    prepared = service.prepare_explanation({'run_ids': [run['id']]})
    spec = ({**prepared['save_template_spec'], 'qualitative_note': CLAIM} if short else
            {**prepared['draft_template'], 'body': prepared['draft_template']['body'] + '\n' + CLAIM})
    draft = service.save_explanation_draft(spec)
    issues = [i for i in draft['quality']['issues'] if i['code'] == CODE]
    assert issues
    stored = deepcopy(service.analysis.get_draft(draft['id']))
    fixed = service.save_explanation_draft({**prepared['save_template_spec'], 'parent_id': draft['id'],
        'qualitative_note': '模型检查按原生等式或阈值规则呈现；通过状态不表示所有差额为零。'})
    assert fixed['completion']['status'] == 'complete', fixed['quality']
    legacy = {**deepcopy(stored), 'explanation_check': {
        **stored['explanation_check'], 'claim_semantics_version': 13}}
    old_legacy = deepcopy(legacy)
    assert any(i['code'] == CODE for i in saved_claim_semantic_issues(service.analysis, legacy))
    assert legacy == old_legacy
    assert service.analysis.get_draft(draft['id']) == stored
    assert service.analysis.get_run(run['id']) == old_run
    (tmp_path / 'actual-zero-save.json').write_text(json.dumps({
        'short': short, 'claim': CLAIM, 'draft_id': draft['id'], 'run_id': run['id'],
        'output_hash': run['output_hash'], 'quality': draft['quality']['status'],
        'completion': draft['completion']['status'], 'issues': issues,
        'revision_id': fixed['id'], 'revision_parent_id': fixed['parent_id'],
        'revision_completion': fixed['completion'], 'legacy_epoch': 13,
        'legacy_readonly_recheck_detected': True, 'old_draft_and_run_unchanged': True,
        'claim_semantics_version': CLAIM_SEMANTICS_VERSION, 'provider_calls': 0,
    }, ensure_ascii=False, indent=2))
    assert len(issues) == 1
    assert draft['completion']['status'] != 'complete'


def test_actual_sdk_holds_zero_leading_claim_before_delivery(tmp_path):
    from test_finance_public_stream_runtime import check_scenario_claim

    check_scenario_claim(tmp_path, CLAIM, True)
