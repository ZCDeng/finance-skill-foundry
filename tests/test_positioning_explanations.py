"""The model sees actual bridge coordinates. Hints cannot produce citations or completion."""
from copy import deepcopy

import pytest

from foundry.finance_explanations import prepare_explanation
from test_finance_explanations import service as service
from test_finance_m05_completion_closure import source_bound_case
from test_finance_required_check_authorship import request


def test_profit_drilldown_hint_uses_total_on_current_run_only(service):
    store, context = service
    old, run = [store.explain_variance({"context_id": context["id"]}) for _ in range(2)]
    prepared = store.prepare_explanation({"run_ids": [run["id"]]})
    guidance = prepared["writing_guidance"]
    assert guidance["bridge_totals"] == [{"run_id": run["id"], "row": 3, "column": "contribution"}]
    assert old["id"] not in str(guidance)
    assert not store.analysis._list("evidence_checks")
    result = store.drilldown_fact(guidance["bridge_totals"][0])
    assert result["provenance_status"] == "verified"
    assert len(result["rows"]) == 6


@pytest.mark.parametrize("mode", ["missing", "no_source"])
def test_unavailable_profit_never_gets_a_drilldown_target(service, mode):
    store, context = service
    run = deepcopy(store.explain_variance({"context_id": context["id"]}))
    row = run["result"]["rows"][3]
    if mode == "missing":
        row.update(contribution=None, profit_impact=None)
    else:
        row.update(source_rows=[], evidence={})
    prepared = prepare_explanation(store.analysis, [run])
    assert not prepared["writing_guidance"].get("bridge_totals")


def test_missing_explicit_zero_points_to_correct_current_fact_and_stays_incomplete(tmp_path):
    store, requirement, run, facts, _ = source_bound_case(tmp_path)
    residual = next(f for f in facts if f["column"] == "residual")
    prepared = store.prepare_explanation({"run_ids": [run["id"]]})
    assert prepared["writing_guidance"]["required_zero_fact_ids"] == [residual["id"]]
    bad = store.save_explanation_draft(request(requirement, run, facts, omit=True))
    issue, = [i for i in bad["quality"]["issues"] if i["code"] == "missing_required_fact"]
    assert issue["fact_id"] == residual["id"] and "零" in issue["message"]
    assert issue["fact_location"] == {"run_id": run["id"], "row": residual["row"], "column": "residual"}
    assert bad["completion"]["status"] != "complete"
    good = store.save_explanation_draft({**request(requirement, run, facts), "parent_id": bad["id"]})
    assert good["completion"]["status"] == "complete"
    assert not any(i["code"] == "missing_required_fact" for i in good["quality"]["issues"])


def test_no_synthetic_zero_or_cross_request_guidance(service):
    store, context = service
    run = store.explain_variance({"context_id": context["id"]})
    first = store.prepare_explanation({"run_ids": [run["id"]]})
    assert not first["writing_guidance"].get("required_zero_fact_ids")
    first["writing_guidance"]["bridge_totals"].clear()
    assert store.prepare_explanation({"run_ids": [run["id"]]})["writing_guidance"]["bridge_totals"]
