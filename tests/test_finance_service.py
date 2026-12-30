import hashlib
import json

import pytest
from record_helpers import damage_record

from foundry.analysis import AnalysisStore, _hash
from foundry.errors import FoundryError
from foundry.finance_service import FINANCE_CALCULATION_VERSION, FinanceStore
from foundry.task import TaskStore


@pytest.fixture
def finance(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="管理利润")
    store = AnalysisStore(task)
    bindings = {}
    for scenario, amounts in (("actual", [120, 70, 20]), ("budget", [100, 60, 15])):
        path = tmp_path / f"{scenario}.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "account_code": code,
                        "management_account": account,
                        "amount": amount,
                    }
                    for code, account, amount in zip(
                        ("001", "002", "003"), ("revenue", "cost", "expense"), amounts
                    )
                ]
            )
        )
        bindings[scenario] = store.add_dataset(path, name=scenario)["id"]
    service = FinanceStore(task)
    context = service.save_context(
        {
            "bindings": bindings,
            "scopes": {
                alias: {
                    "ledger": "L1",
                    "organization": "O1",
                    "period": "2026-09",
                    "currency": "CNY",
                    "unit": "万元",
                    "scenario": alias,
                }
                for alias in bindings
            },
        }
    )
    return service, context


def test_shared_run_draft_drilldown_and_immutable_mapping(finance):
    service, context = finance
    run = service.explain_variance({"context_id": context["id"]})
    rows = run["result"]["rows"]
    index = next(i for i, row in enumerate(rows) if row["metric"] == "profit")
    assert rows[index]["contribution"] == "5"
    evidence = service.drilldown_fact({"run_id": run["id"], "row": index})
    assert len(evidence["rows"]) == 6
    assert not any(r["voucher_detail_available"] for r in evidence["rows"])
    assert evidence["rows"][0]["data"]["account_code"].startswith("00")
    draft = service.save_explanation_draft(
        {
            "title": "利润说明",
            "body": "利润超预算 5 万元。",
            "run_ids": [run["id"]],
            "claims": [
                {
                    "basis": "calculation",
                    "run_id": run["id"],
                    "row": index,
                    "column": "contribution",
                    "value": "5",
                }
            ],
        }
    )
    assert draft["claims"][0]["verification_status"] == "matches_run"
    assert draft["claims"][0]["finance_scope"]["actual"]["unit"] == "万元"
    updated = service.save_explanation_draft(
        {
            "parent_id": draft["id"],
            "body": "预计来自促销，待核实。",
            "claims": [{"basis": "professional_judgment", "reason": "经理判断"}],
        }
    )
    assert next(c for c in updated["claims"] if c["basis"] == "professional_judgment")["verification_status"] == "unverified"
    assert service.analysis.get_draft(draft["id"])["body"] == draft["body"]
    assert draft["body"].startswith("利润超预算 5 万元。")
    assert "## 计算依据" in draft["body"]
    rerun = service.analysis.run_analysis(run["analysis_id"])
    assert rerun["output_hash"] == run["output_hash"]
    assert rerun["reproducibility_status"] == "reproducible"
    assert service.analysis.state()["runs"][-1]["id"] == rerun["id"]


def test_changed_calculated_value_cannot_keep_verification(finance):
    service, context = finance
    run = service.run_metric({"context_id": context["id"]})
    with pytest.raises(FoundryError, match="differs"):
        service.save_explanation_draft(
            {
                "run_ids": [run["id"]],
                "claims": [
                    {
                        "basis": "calculation",
                        "run_id": run["id"],
                        "row": 0,
                        "column": "profit",
                        "value": "999",
                    }
                ],
            }
        )


def test_session_ceiling_applies_to_context_runs_and_drilldown(finance):
    service, context = finance
    run = service.run_metric({"context_id": context["id"]})
    child = FinanceStore(service.task, snapshot_ids=[context["bindings"]["actual"]])
    assert child.list_finance_context()["contexts"] == []
    with pytest.raises(FoundryError, match="outside"):
        child.run_metric({"context_id": context["id"]})
    with pytest.raises(FoundryError, match="outside"):
        child.drilldown_fact({"run_id": run["id"], "row": 0})
    with pytest.raises(FoundryError, match="outside"):
        child.save_explanation_draft({"run_ids": [run["id"]], "body": "不可越权"})


def test_mapping_version_is_bound_to_context(finance):
    service, context = finance
    first = service.save_account_map(
        {"rows": [{"account_code": "001", "management_account": "revenue"}]}
    )
    newer = service.save_account_map(
        {
            "parent_id": first["id"],
            "rows": [{"account_code": "001", "management_account": "other"}],
        }
    )
    bound = service.save_context(
        {
            "bindings": context["bindings"],
            "scopes": context["scopes"],
            "account_map_id": first["id"],
        }
    )
    assert service._read("contexts", bound["id"])["account_map_id"] == first["id"]
    assert newer["parent_id"] == first["id"]
    assert (
        service._read("account_maps", first["id"])["rows"][0]["management_account"]
        == "revenue"
    )


def test_finance_calculation_failure_is_persisted_as_failed_run(finance):
    service, context = finance

    run = service.explain_variance(
        {"context_id": context["id"], "actual_filters": ["not", "an", "object"]}
    )

    assert run["execution_status"] == "failed"
    assert run["reproducibility_status"] == "unverified"
    assert run["output_hash"] is None
    assert run["error_code"] == "finance_calculation_failed"
    assert "comparison filters must be objects" in run["error"]
    assert service.analysis.get_run(run["id"])["execution_status"] == "failed"


def test_finance_rerun_output_mismatch_is_non_reproducible(finance, monkeypatch):
    service, context = finance
    values = iter(["1", "2"])

    def changing_metric(_normalized, _spec):
        return {
            "columns": [{"name": "value", "type": "decimal"}],
            "rows": [{"value": next(values)}],
            "diagnostics": [],
        }

    monkeypatch.setattr("foundry.finance_service.evaluate_metric", changing_metric)

    first = service.run_metric(
        {"context_id": context["id"], "metric": {"kind": "management_pnl"}}
    )
    second = service.run_metric(
        {"context_id": context["id"], "metric": {"kind": "management_pnl"}}
    )

    assert first["execution_status"] == "succeeded"
    assert second["execution_status"] == "succeeded"
    assert second["reproducibility_status"] == "non_reproducible"


def _finance_with_accounts(tmp_path, amounts_by_scenario):
    """A two-sided P&L context whose sides may book different accounts."""
    task = TaskStore(tmp_path / "var").create(title="缺项")
    store = AnalysisStore(task)
    bindings = {}
    for scenario, amounts in amounts_by_scenario.items():
        path = tmp_path / f"{scenario}.json"
        path.write_text(
            json.dumps(
                [
                    {"account_code": code, "management_account": account, "amount": amount}
                    for code, (account, amount) in enumerate(amounts.items(), start=1)
                ]
            )
        )
        bindings[scenario] = store.add_dataset(path, name=scenario)["id"]
    service = FinanceStore(task)
    context = service.save_context(
        {
            "bindings": bindings,
            "scopes": {
                alias: {
                    "ledger": "L1",
                    "organization": "O1",
                    "period": "2026-09",
                    "currency": "CNY",
                    "unit": "万元",
                    "scenario": alias,
                }
                for alias in bindings
            },
        }
    )
    return service, context


def _recorded_before_calculation_version(service, run):
    """Rewrite a fresh run as the calculation before partial status recorded it.

    That calculation wrote no calculation_version, marked a one-sided account
    complete and named no missing account; everything else is unchanged.
    """
    store = service.analysis
    path = store._object_path("runs", run["id"])
    record = {
        key: value
        for key, value in store._read(path).items()
        if key not in {"seq", "_integrity_hash", "calculation_version"}
    }
    result = record["result"]
    for row in result["rows"]:
        if row.get("comparison_status") == "partial":
            row["comparison_status"] = "complete"
    result["diagnostics"] = [
        item
        for item in result.get("diagnostics", [])
        if item.get("code") != "comparison_account_missing"
    ]
    record["output_hash"] = _hash(result)
    damage_record(path)
    return store._write(path, record)


def test_finance_run_records_its_calculation_version_outside_the_result(finance):
    service, context = finance
    run = service.explain_variance({"context_id": context["id"]})
    assert run["calculation_version"] == FINANCE_CALCULATION_VERSION == 4
    assert "calculation_version" not in run["result"]
    assert run["environment"]["runner"] == "finance-v1"


def _clock_reading(monkeypatch, readings):
    """The clock the finance engine reads, returning these seconds in order."""
    values = iter(readings)
    monkeypatch.setattr("foundry.finance_service.perf_counter", lambda: next(values))


def test_finance_run_records_its_duration_outside_the_result(finance, monkeypatch):
    service, context = finance
    _clock_reading(monkeypatch, [10.0, 10.75, 20.0, 22.5])
    first = service.run_metric({"context_id": context["id"], "metric": {"kind": "management_pnl"}})
    second = service.run_metric({"context_id": context["id"], "metric": {"kind": "management_pnl"}})
    assert (first["duration_seconds"], second["duration_seconds"]) == (0.75, 2.5)
    assert "duration_seconds" not in first["result"]
    assert first["output_hash"] == second["output_hash"]
    assert service.analysis.get_run(first["id"])["duration_seconds"] == 0.75


def test_failed_finance_run_still_records_its_duration(finance, monkeypatch):
    service, context = finance
    _clock_reading(monkeypatch, [5.0, 5.5])
    run = service.explain_variance({"context_id": context["id"], "actual_filters": ["not", "an", "object"]})
    assert run["execution_status"] == "failed"
    assert run["duration_seconds"] == 0.5


def test_complete_variance_rerun_after_upgrade_keeps_output_and_stays_reproducible(finance):
    service, context = finance
    old = _recorded_before_calculation_version(
        service, service.explain_variance({"context_id": context["id"]})
    )
    assert "calculation_version" not in old

    rerun = service.analysis.run_analysis(old["analysis_id"])

    assert rerun["fingerprint"] == old["fingerprint"]
    assert rerun["output_hash"] == old["output_hash"]
    assert rerun["reproducibility_status"] == "reproducible"
    assert rerun["calculation_version"] == FINANCE_CALCULATION_VERSION


def test_one_sided_account_rerun_after_upgrade_is_unverified_then_reproducible(tmp_path):
    service, context = _finance_with_accounts(
        tmp_path,
        {"actual": {"revenue": 120, "cost": 70}, "budget": {"revenue": 100}},
    )
    old = _recorded_before_calculation_version(
        service, service.explain_variance({"context_id": context["id"]})
    )
    assert {row["comparison_status"] for row in old["result"]["rows"]} == {"complete"}

    first = service.analysis.run_analysis(old["analysis_id"])

    status = {row["metric"]: row["comparison_status"] for row in first["result"]["rows"]}
    assert status["cost"] == status["profit"] == "partial"
    assert first["output_hash"] != old["output_hash"]
    # Only an earlier calculation disagrees: that is not evidence the same
    # calculation gave two answers, so the rerun is unverified, never non_reproducible.
    assert first["reproducibility_status"] == "unverified"

    second = service.analysis.run_analysis(old["analysis_id"])
    assert second["output_hash"] == first["output_hash"]
    assert second["reproducibility_status"] == "reproducible"
    # The earlier run still reads as it was recorded.
    kept = service.analysis.get_run(old["id"])
    assert kept["output_hash"] == old["output_hash"]
    assert {row["comparison_status"] for row in kept["result"]["rows"]} == {"complete"}


def test_earlier_calculation_with_same_output_counts_as_reproducible(finance, monkeypatch):
    service, context = finance
    values = iter(["1", "1", "2"])

    def metric(_normalized, _spec):
        return {
            "columns": [{"name": "value", "type": "decimal"}],
            "rows": [{"value": next(values)}],
            "diagnostics": [],
        }

    monkeypatch.setattr("foundry.finance_service.evaluate_metric", metric)
    spec = {"context_id": context["id"], "metric": {"kind": "management_pnl"}}
    old = _recorded_before_calculation_version(service, service.run_metric(spec))

    same = service.run_metric(spec)
    assert same["reproducibility_status"] == "reproducible"
    # Once the current calculation has a run of its own, the rule is the strict one again.
    changed = service.run_metric(spec)
    assert old["fingerprint"] == same["fingerprint"] == changed["fingerprint"]
    assert changed["reproducibility_status"] == "non_reproducible"


def _price_quantity_service(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="量价桥")
    service = FinanceStore(task)
    bindings = {}
    for scenario, quantity, price in (("actual", "12", "11"), ("budget", "10", "10")):
        path = tmp_path / f"{scenario}.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "ledger": "L1",
                        "organization": "O1",
                        "period": "2026-09",
                        "currency": "CNY",
                        "unit": "元",
                        "scenario": scenario,
                        "quantity": quantity,
                        "price": price,
                        "product": "A",
                    }
                ]
            )
        )
        bindings[scenario] = service.analysis.add_dataset(path, name=scenario)["id"]
    context = service.save_context(
        {
            "bindings": bindings,
            "scopes": {
                alias: {
                    "ledger": "L1",
                    "organization": "O1",
                    "currency": "CNY",
                    "unit": "元",
                    "scenario": alias,
                }
                for alias in bindings
            },
        }
    )
    return service, context


def _cash_scenario_service(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="现金预测")
    service = FinanceStore(task)
    scope = {"ledger": "L1", "organization": "O1", "currency": "CNY", "unit": "万元"}
    bindings = {}
    for alias, rows in {
        "receipts": [{"id": "R1", "date": "2026-09-25", "amount": "100"}],
        "payments": [{"id": "P1", "date": "2026-09-28", "amount": "60"}],
    }.items():
        path = tmp_path / f"{alias}.json"
        path.write_text(json.dumps(rows))
        bindings[alias] = service.analysis.add_dataset(path, name=alias)["id"]
    context = service.save_context(
        {"bindings": bindings, "scopes": {alias: scope for alias in bindings}}
    )
    scenario = service.save_scenario(
        {
            "context_id": context["id"],
            "kind": "cash_13_weeks",
            "inputs": {
                "opening_cash": "50",
                "start_date": "2026-09-24",
                "actual_cutoff": "2026-09-23",
                "scope": scope,
            },
            "label": "基准",
        }
    )
    return service, scenario


@pytest.mark.parametrize("kind", ["pnl", "scenario", "price_quantity"])
def test_other_finance_reruns_after_upgrade_stay_reproducible(tmp_path, kind):
    if kind == "pnl":
        service, context = _finance_with_accounts(
            tmp_path,
            {
                "actual": {"revenue": 120, "cost": 70, "expense": 20},
                "budget": {"revenue": 100, "cost": 60, "expense": 15},
            },
        )
        run = service.run_metric({"context_id": context["id"]})
    elif kind == "scenario":
        service, scenario = _cash_scenario_service(tmp_path)
        run = service.run_scenario({"scenario_id": scenario["id"]})
    else:
        service, context = _price_quantity_service(tmp_path)
        run = service.explain_variance(
            {
                "context_id": context["id"],
                "kind": "price_quantity",
                "dimensions": ["product"],
                "actual_filters": {"period": "2026-09"},
                "baseline_filters": {"period": "2026-09"},
            }
        )
    assert run["execution_status"] == "succeeded"
    assert run["result"]["rows"]
    old = _recorded_before_calculation_version(service, run)
    assert old["output_hash"] == run["output_hash"]

    rerun = service.analysis.run_analysis(old["analysis_id"])

    assert rerun["output_hash"] == old["output_hash"]
    assert rerun["reproducibility_status"] == "reproducible"
    assert rerun["calculation_version"] == FINANCE_CALCULATION_VERSION


def test_price_quantity_run_uses_account_alias_and_explicit_period_filters(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="量价桥")
    service = FinanceStore(task)
    bindings = {}
    for alias, scenario, quantity, price in (
        ("actual", "actual", "12", "11"),
        ("budget", "budget", "10", "10"),
    ):
        path = tmp_path / f"{alias}.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "ledger_id": "L1",
                        "organization_id": "O1",
                        "period": "2026-09",
                        "currency": "CNY",
                        "unit": "元",
                        "scenario": scenario,
                        "科目编码": "6001",
                        "qty": quantity,
                        "unit_price": price,
                        "product": "A",
                    },
                    {
                        "ledger_id": "L1",
                        "organization_id": "O1",
                        "period": "2026-08",
                        "currency": "CNY",
                        "unit": "元",
                        "scenario": scenario,
                        "科目编码": "6001",
                        "qty": "99",
                        "unit_price": "99",
                        "product": "A",
                    },
                    {
                        "ledger_id": "L1",
                        "organization_id": "O1",
                        "period": "2026-09",
                        "currency": "CNY",
                        "unit": "元",
                        "scenario": scenario,
                        "科目编码": "6401",
                        "qty": "99",
                        "unit_price": "99",
                        "product": "A",
                    },
                ],
                ensure_ascii=False,
            )
        )
        bindings[alias] = service.analysis.add_dataset(path, name=alias)["id"]
    context = service.save_context(
        {
            "bindings": bindings,
            "scopes": {
                alias: {
                    "ledger": "L1",
                    "organization": "O1",
                    "currency": "CNY",
                    "unit": "元",
                    "scenario": scenario,
                }
                for alias, scenario in (("actual", "actual"), ("budget", "budget"))
            },
            "policies": {
                alias: {"field_map": {"quantity": "qty", "price": "unit_price"}}
                for alias in bindings
            },
        }
    )

    run = service.explain_variance(
        {
            "context_id": context["id"],
            "kind": "price_quantity",
            "dimensions": ["product"],
            "actual_filters": {"period": "2026-09", "account_code": "6001"},
            "baseline_filters": {"period": "2026-09", "account_code": "6001"},
        }
    )

    assert run["execution_status"] == "succeeded"
    assert run["result"]["rows"][0]["total_variance"] == "32"
    assert run["result"]["rows"][0]["quantity_contribution"] == "20"
    assert len(run["result"]["rows"][0]["source_rows"]) == 2


def test_retried_completion_does_not_create_a_second_draft(finance):
    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    spec = {'title': '完成检查', 'body': '查看计算依据。', 'run_ids': [run['id']]}
    first = service.save_explanation_draft(spec)
    reopened = FinanceStore(service.task)
    second = reopened.save_explanation_draft(spec)
    assert second['id'] == first['id']
    assert second['completion']['id'] == first['completion']['id']
    assert len(service.analysis._list('drafts')) == 1
    changed = reopened.save_explanation_draft({**spec, 'body': '补充经理判断。'})
    assert changed['id'] != first['id']


def test_source_read_failure_retains_editable_draft(finance, monkeypatch):
    service, context = finance
    service.analysis_requirements_save({'context_id': context['id'], 'question': '解释利润并下钻',
        'items': [{'id': 'profit', 'metric': 'profit', 'requires_drilldown': True}]})
    run = service.explain_variance({'context_id': context['id']})
    def unavailable(spec):
        raise FoundryError('source temporarily unavailable')
    monkeypatch.setattr(service, 'drilldown_fact', unavailable)
    draft = service.save_explanation_draft({'body': '查看计算依据。', 'run_ids': [run['id']]})
    assert service.analysis.get_draft(draft['id'])['body'] == draft['body']
    assert draft['quality']['checks']['provenance']['status'] == 'needs_attention'
    assert any(issue['code'] == 'requested_source_missing' for issue in draft['quality']['issues'])
    assert draft['source_read_failures']


def test_materiality_definition_survives_save_edit_and_reload(finance):
    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    materiality = {'absolute': '10', 'relative': {'threshold': '0.1',
                    'denominator': 'baseline_abs', 'negative_policy': 'absolute'}}
    draft = service.save_explanation_draft({'body': '查看计算依据。', 'run_ids': [run['id']],
                                          'materiality': materiality})
    assert draft['materiality'] == materiality
    updated = service.save_explanation_draft({'parent_id': draft['id'], 'body': '经理补充判断。'})
    assert updated['materiality'] == materiality
    assert service.analysis.get_draft(updated['id'])['materiality'] == materiality


def test_saved_evidence_appendix_records_server_hash_metadata(finance):
    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})

    draft = service.save_explanation_draft({"body": "控制合计见计算依据。", "run_ids": [run["id"]]})
    persisted = service.analysis.get_draft(draft["id"])

    assert draft["evidence_appendix_meta"]["schema_version"] == 1
    assert draft["evidence_appendix_meta"]["render_version"] == 3
    assert draft["evidence_appendix_meta"]["body_sha256"] == hashlib.sha256(
        draft["evidence_appendix"].encode("utf-8")
    ).hexdigest()
    assert persisted["evidence_appendix_meta"] == draft["evidence_appendix_meta"]


def test_generated_appendix_number_issues_are_located_without_skipping_amounts(finance):
    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    draft = service.save_explanation_draft({"body": "控制合计见计算依据。", "run_ids": [run["id"]]})

    check = service.validate_explanation({
        "body": draft["evidence_appendix"],
        "run_ids": [run["id"]],
        "fact_ids": [],
        "claims": [],
        "evidence_appendix": draft["evidence_appendix"],
        "evidence_appendix_meta": draft["evidence_appendix_meta"],
    })

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "120"
    )
    assert issue["origin"] == "generated_appendix"
    assert issue["location"]["section"] == "generated_appendix"
    assert issue["location"]["position"] >= 0


def test_draft_id_validation_uses_persisted_appendix_origin_metadata(finance):
    from foundry.finance_explanations import validate_explanation as validate_explanation_payload

    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    draft = service.save_explanation_draft({"body": "控制合计见计算依据。", "run_ids": [run["id"]]})

    check = validate_explanation_payload(service.analysis, {
        "draft_id": draft["id"],
        "fact_ids": [],
        "claims": [],
    })

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "120"
    )
    assert issue["origin"] == "generated_appendix"
    assert issue["location"]["section"] == "generated_appendix"


def test_forged_appendix_hash_cannot_mark_unrebuilt_suffix_generated(finance):
    from foundry.finance_explanations import evidence_appendix_metadata, render_evidence_appendix

    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    appendix = render_evidence_appendix(prepared)
    forged = appendix["body"] + "\n虚假金额 999 万元"
    forged_meta = evidence_appendix_metadata(forged, base_body=appendix["body"])

    check = service.validate_explanation({
        "body": forged,
        "run_ids": [run["id"]],
        "fact_ids": appendix["fact_ids"],
        "claims": appendix["claims"],
        "evidence_appendix": forged,
        "evidence_appendix_meta": forged_meta,
    })

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "999"
    )
    assert issue["origin"] == "manager_body"
    assert issue["location"]["section"] == "manager_body"


def test_persisted_forged_appendix_is_not_trusted_on_draft_recheck(finance):
    from foundry.finance_explanations import (
        evidence_appendix_metadata,
        render_evidence_appendix,
        validate_explanation as validate_explanation_payload,
    )

    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    appendix = render_evidence_appendix(prepared)
    forged = appendix["body"] + "\n虚假金额 999 万元"
    draft = service.analysis.save_draft({
        "body": forged,
        "run_ids": [run["id"]],
        "fact_ids": appendix["fact_ids"],
        "claims": appendix["claims"],
        "evidence_appendix": forged,
        "evidence_appendix_meta": evidence_appendix_metadata(
            forged, base_body=appendix["body"]
        ),
    })

    check = validate_explanation_payload(service.analysis, {"draft_id": draft["id"]})

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "999"
    )
    assert issue["origin"] == "manager_body"
    assert issue["location"]["section"] == "manager_body"


def test_input_gap_appendix_origin_uses_saved_requirements_version(finance, monkeypatch):
    from foundry.finance_explanations import validate_explanation as validate_explanation_payload
    import foundry.finance_requirement_support as support

    original_appendix = support.input_gap_appendix

    def numbered_gap(requirements):
        text = original_appendix(requirements)
        return text + "\n- 缺少 2 个原始字段" if text else text

    monkeypatch.setattr(support, "input_gap_appendix", numbered_gap)
    service, context = finance
    original_requirements = service.analysis_requirements_save({
        "context_id": context["id"],
        "question": "做收入量价分解",
        "items": [{"id": "pq", "metric": "price_quantity"}],
    })
    run = service.explain_variance({"context_id": context["id"]})
    draft = service.save_explanation_draft({
        "body": "请看依据。",
        "run_ids": [run["id"]],
    })
    initial_issue = next(
        item
        for item in draft["explanation_check"]["issues"]
        if item["code"] == "uncited_number" and item["text"] == "2"
    )
    assert draft["requirements_id"] == original_requirements["id"]
    assert initial_issue["origin"] == "generated_appendix"
    service.analysis_requirements_save({
        "parent_id": original_requirements["id"],
        "context_id": context["id"],
        "question": "新问题不需要量价缺口",
        "change_reason": "经理改成新的分析范围",
        "items": [],
    })

    check = validate_explanation_payload(service.analysis, {
        "draft_id": draft["id"],
        "fact_ids": [],
        "claims": [],
    })

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "2"
    )
    assert issue["origin"] == "generated_appendix"
    assert issue["location"]["section"] == "generated_appendix"


def test_fake_appendix_hash_does_not_make_tampered_amount_generated(finance):
    from foundry.finance_explanations import render_evidence_appendix

    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    appendix = render_evidence_appendix(prepared)
    tampered = appendix["body"].replace("120 万元", "121 万元", 1)
    assert tampered != appendix["body"]
    fake_meta = {
        "schema_version": 1,
        "render_version": 1,
        "body_sha256": hashlib.sha256(tampered.encode("utf-8")).hexdigest(),
        "base_body_sha256": hashlib.sha256(tampered.encode("utf-8")).hexdigest(),
    }

    check = service.validate_explanation({
        "body": tampered,
        "run_ids": [run["id"]],
        "fact_ids": appendix["fact_ids"],
        "claims": appendix["claims"],
        "evidence_appendix": tampered,
        "evidence_appendix_meta": fake_meta,
    })

    issue = next(
        item
        for item in check["issues"]
        if item["code"] == "uncited_number" and item["text"] == "121"
    )
    assert issue["origin"] == "manager_body"
    assert issue["location"]["section"] == "manager_body"


def test_manager_copied_appendix_body_still_gets_normal_fact_checks(finance):
    from foundry.finance_explanations import render_evidence_appendix

    service, context = finance
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "control_totals"}})
    prepared = service.prepare_explanation({"run_ids": [run["id"]]})
    appendix = render_evidence_appendix(prepared)

    check = service.validate_explanation({
        "body": "经理复制了一段计算依据：\n\n" + appendix["body"],
        "run_ids": [run["id"]],
        "fact_ids": appendix["fact_ids"],
        "claims": appendix["claims"],
    })

    assert check["status"] == "pass", check["issues"]


def test_manual_unknown_claim_issue_is_located_as_claim_binding(finance):
    service, context = finance
    run = service.explain_variance({"context_id": context["id"]})
    check = service.validate_explanation({
        "body": "经理判断为 20 万元。",
        "run_ids": [run["id"]],
        "claims": [{
            "basis": "calculation",
            "run_id": run["id"],
            "row": 999,
            "column": "contribution",
            "value": "20",
        }],
    })

    issue = next(item for item in check["issues"] if item["code"] == "invalid_claim_location")
    assert issue["origin"] == "claim_binding"
    assert issue["location"]["section"] == "claim_binding"




def test_manual_calculation_claim_mismatch_reports_expected_actual_location(finance):
    service, context = finance
    run = service.run_metric({"context_id": context["id"]})
    check = service.validate_explanation({
        "body": "利润金额待核对。",
        "run_ids": [run["id"]],
        "claims": [{
            "basis": "calculation",
            "run_id": run["id"],
            "row": 0,
            "column": "profit",
            "value": "999",
        }],
    })

    issue = next(item for item in check["issues"] if item["code"] == "claim_value_mismatch")
    assert issue["origin"] == "claim_binding"
    assert issue["location"]["section"] == "claim_binding"
    assert issue["run_id"] == run["id"]
    assert issue["row"] == 0
    assert issue["column"] == "profit"
    assert issue["expected"] == "999"
    assert issue["actual"] == "30"
    assert "expected=999" in issue["message"]
    assert "actual=30" in issue["message"]


def test_concurrent_identical_completions_create_one_draft(finance):
    from concurrent.futures import ThreadPoolExecutor
    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    spec = {'title': '并发重试', 'body': '查看计算依据。', 'run_ids': [run['id']]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: FinanceStore(service.task).save_explanation_draft(spec), range(2)))
    assert results[0]['id'] == results[1]['id']
    assert len(service.analysis._list('drafts')) == 1


def test_retry_recovers_after_draft_committed_before_receipt(finance, monkeypatch):
    import foundry.finance_completion as completion
    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    spec = {'body': '查看计算依据。', 'run_ids': [run['id']]}
    original = completion.record_completion
    def interrupted(*args, **kwargs):
        raise FoundryError('interrupted before receipt')
    monkeypatch.setattr(completion, 'record_completion', interrupted)
    with pytest.raises(FoundryError, match='interrupted'):
        service.save_explanation_draft(spec)
    assert len(service.analysis._list('drafts')) == 1
    monkeypatch.setattr(completion, 'record_completion', original)
    result = FinanceStore(service.task).save_explanation_draft(spec)
    assert result['completion']['draft_id'] == result['id']
    assert len(service.analysis._list('drafts')) == 1


def test_numeric_pass_without_task_requirements_is_not_complete(finance):
    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    draft = service.save_explanation_draft({'body': '查看计算依据。', 'run_ids': [run['id']]})
    assert draft['completion']['status'] == 'needs_requirements'
    assert any(action['code'] == 'requirements_not_defined' for action in draft['completion']['actions'])


def test_empty_requirements_cannot_mark_workflow_complete(finance):
    service, context = finance
    service.analysis_requirements_save({'context_id': context['id'], 'question': '解释利润', 'items': []})
    run = service.explain_variance({'context_id': context['id']})
    draft = service.save_explanation_draft({'body': '查看计算依据。', 'run_ids': [run['id']]})
    assert draft['completion']['status'] == 'needs_requirements'


def test_replay_marks_historical_validation_and_authorizes_original_scope(finance):
    service, context = finance
    requirement = service.analysis_requirements_save({'context_id': context['id'], 'question': '解释利润',
        'items': [{'id': 'profit', 'metric': 'profit'}]})
    spec = {'body': '经理的背景说明。', 'run_ids': []}
    draft = service.save_explanation_draft(spec)
    replay = service.save_explanation_draft(spec)
    assert replay['replayed'] is True
    assert replay['validation_basis'] == 'saved_draft_version'
    restricted = FinanceStore(service.task, snapshot_ids=[])
    with pytest.raises(FoundryError, match='outside'):
        restricted.save_explanation_draft({'parent_id': draft['id']})
    assert draft['requirements_id'] == requirement['id']


def test_replay_reauthorizes_saved_evidence_sources(finance, tmp_path):
    from openpyxl import Workbook

    service, context = finance
    run = service.explain_variance({'context_id': context['id']})
    row = next(index for index, item in enumerate(run["result"]["rows"]) if item["metric"] == "profit")
    source = tmp_path / "evidence.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "预算"
    sheet["B2"] = int(run["result"]["rows"][row]["contribution"])
    book.save(source)
    book.close()
    dataset = service.analysis.add_dataset(source, name="evidence", metadata={"mode": "workbook"})
    recipe = {
        "id": "profit-contribution-source",
        "kind": "direct",
        "dataset_id": dataset["id"],
        "source_hash": dataset["source_hash"],
        "sheet": "预算",
        "range": "B2",
        "claim": {"run_id": run["id"], "row": row, "column": "contribution"},
    }
    spec = {"body": "查看计算依据。", "run_ids": [run["id"]], "evidence_recipes": [recipe]}

    first = service.save_explanation_draft(spec)
    assert first["evidence_report"]["summary"]["status"] == "pass"

    restricted = FinanceStore(service.task, snapshot_ids=[])
    with pytest.raises(FoundryError, match="outside"):
        restricted.save_explanation_draft(spec)


def test_completion_requests_fresh_run_after_requirements_revision(finance):
    from foundry.finance_completion import record_completion

    service, context = finance
    old_run = service.explain_variance({'context_id': context['id']})
    requirement = service.analysis_requirements_save({
        'question': '解释利润变化', 'context_id': context['id'],
        'items': [{'id': 'profit', 'metric': 'profit'}],
    })
    quality = {
        'status': 'pass', 'issues': [], 'checks': {},
        'requirements': {'requirements_id': requirement['id'],
                         'coverage': {'status': 'pass'}, 'provenance': {'status': 'pass'}},
    }
    draft = {'id': 'a' * 32, 'content_hash': 'old-run-draft', 'run_ids': [old_run['id']]}
    stopped = record_completion(service.analysis, draft, quality)
    assert stopped['status'] == 'repair_available'
    assert stopped['actions'][0]['code'] == 'requirements_run_outdated'
    assert stopped['actions'][0]['run_ids'] == [old_run['id']]
    assert stopped['completion_policy_version'] == 16
    assert record_completion(service.analysis, draft, quality)['id'] == stopped['id']

    fresh_run = service.explain_variance({'context_id': context['id']})
    assert fresh_run['output_hash'] == old_run['output_hash']
    fresh = record_completion(service.analysis, {
        'id': 'b' * 32, 'content_hash': 'fresh-run-draft', 'run_ids': [fresh_run['id']],
    }, quality)
    assert fresh['status'] == 'complete'
    assert fresh['stop_reason'] == 'complete'
    assert not fresh['actions']


def test_saved_draft_reuses_equivalent_requirement_run_with_actual_checks(finance):
    service, context = finance
    original = service.analysis_requirements_save({
        'question': '解释收入变化', 'context_id': context['id'],
        'items': [{'id': 'revenue', 'metric': 'revenue=price×quantity',
                   'label': '收入', 'requires_drilldown': True}],
    })
    run = service.explain_variance({'context_id': context['id']})
    current = service.analysis_requirements_save({
        'question': original['question'], 'context_id': context['id'],
        'parent_id': original['id'],
        'items': [{'id': 'revenue', 'metric': 'revenue',
                   'label': '收入', 'requires_drilldown': True}],
    })
    draft = service.save_explanation_draft({
        'requirements_id': current['id'], 'run_ids': [run['id']],
        'body': '收入增加20万元。',
    })
    assert draft['explanation_check']['status'] == 'pass'
    assert draft['explanation_check']['requirements']['coverage']['status'] == 'pass'
    assert draft['explanation_check']['requirements']['provenance']['status'] == 'pass'
    assert draft['completion']['status'] == 'complete'
    assert draft['completion']['reused_run_ids'] == [run['id']]


@pytest.mark.parametrize("field", ["operation_id", "operation_intent", "completion_request_key"])
def test_model_cannot_declare_completion_authority(finance, field):
    service, _ = finance
    with pytest.raises(FoundryError, match="authority"):
        service.save_explanation_draft({"title": "稿", "body": "继续讨论", field: "manager_save"})
    assert service.analysis.state()["drafts"] == []


def test_runtime_completion_save_replays_and_manager_remains_free(finance, monkeypatch):
    from foundry.finance_completion_operations import CompletionOperationStore
    service, _ = finance
    service.session_id = "trusted-test-runtime"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("user-message-1", policy={"max_repairs": 0})
    spec = {"title": "待核对", "body": "资料有待进一步核查。"}
    first = service.save_completion_draft(operation["id"], "runtime-call-1", spec)
    assert first["completion_operation"]["status"] == "needs_review"
    from foundry import finance_completion
    with monkeypatch.context() as patch:
        def no_recalculation(*args, **kwargs):
            raise AssertionError("settled replay must use its original completion receipt")
        patch.setattr(finance_completion, "record_completion", no_recalculation)
        again = service.save_completion_draft(operation["id"], "runtime-call-1", spec)
    assert again["completion"]["id"] == first["completion"]["id"]
    assert again["id"] == first["id"]
    assert again["replayed"] is True
    with pytest.raises(FoundryError):
        service.save_completion_draft(operation["id"], "runtime-call-2", {**spec, "body": "自动再修"})
    manual = service.save_explanation_draft({**spec, "body": "经理补充判断，仍可保存。"})
    assert manual["id"] != first["id"]
    assert len(service.analysis.state()["drafts"]) == 2


def test_runtime_completion_payload_conflict_and_session_mismatch(finance):
    from foundry.finance_completion_operations import CompletionOperationStore
    service, _ = finance
    service.session_id = "runtime-a"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message")
    spec = {"title": "说明", "body": "待核查"}
    service.save_completion_draft(operation["id"], "call-1", spec)
    with pytest.raises(FoundryError, match="conflict"):
        service.save_completion_draft(operation["id"], "call-1", {**spec, "body": "不同正文"})
    service.session_id = "runtime-b"
    with pytest.raises(FoundryError, match="session"):
        service.save_completion_draft(operation["id"], "call-2", spec)


def test_runtime_completion_validation_failure_can_be_corrected_in_same_operation(finance):
    from foundry.finance_completion_operations import CompletionOperationStore

    service, context = finance
    run = service.run_metric({"context_id": context["id"]})
    service.session_id = "runtime-validation"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 2})
    wrong = {
        "title": "说明",
        "body": "利润金额待核对。",
        "run_ids": [run["id"]],
        "claims": [{
            "basis": "calculation",
            "run_id": run["id"],
            "row": 0,
            "column": "profit",
            "value": "999",
        }],
    }

    with pytest.raises(FoundryError, match="claim value differs"):
        service.save_completion_draft(operation["id"], "call-wrong", wrong)

    rejected = operations.get(operation["id"])
    assert rejected["status"] == "repair_available"
    assert rejected["revisions"][0]["status"] == "rejected_validation"
    assert rejected["revisions"][0]["error"]["code"] == "claim_value_mismatch"
    assert rejected["revisions"][0]["error"]["details"] == [{
        "run_id": run["id"],
        "row": 0,
        "column": "profit",
        "expected": "999",
        "actual": "30",
        "code": "claim_value_mismatch",
    }]
    assert rejected["revisions"][0]["error"]["primary_detail"] == rejected["revisions"][0]["error"]["details"][0]
    assert service.analysis.state()["drafts"] == []
    rejected_event_count = len(rejected["events"])

    with pytest.raises(FoundryError, match="claim value differs"):
        service.save_completion_draft(operation["id"], "call-wrong", wrong)
    replayed_rejection = operations.get(operation["id"])
    assert len(replayed_rejection["revisions"]) == 1
    assert len(replayed_rejection["events"]) == rejected_event_count
    with pytest.raises(FoundryError, match="payload conflict"):
        service.save_completion_draft(operation["id"], "call-wrong", {**wrong, "body": "不同正文"})

    corrected = {
        **wrong,
        "claims": [{**wrong["claims"][0], "value": "30"}],
    }
    saved = service.save_completion_draft(operation["id"], "call-corrected", corrected)

    assert saved["completion_operation"]["revisions"][0]["status"] == "rejected_validation"
    assert saved["completion_operation"]["revisions"][1]["status"] == "settled"
    assert saved["claims"][0]["verification_status"] == "matches_run"
    assert len(service.analysis.state()["drafts"]) == 1



def test_manager_recovery_saves_rejected_attempt_with_explicit_revision(finance):
    from foundry.finance_completion_operations import CompletionOperationStore

    service, context = finance
    run = service.run_metric({"context_id": context["id"]})
    service.session_id = "runtime-manager-recovery"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    wrong = {
        "title": "说明",
        "body": "利润待核对。",
        "run_ids": [run["id"]],
        "claims": [{"basis": "calculation", "run_id": run["id"], "row": 0, "column": "profit", "value": "999"}],
    }
    with pytest.raises(FoundryError, match="claim value differs"):
        service.save_completion_draft(operation["id"], "bad-call", wrong)

    manager = FinanceStore(service.task)
    corrected = {**wrong, "claims": [{**wrong["claims"][0], "value": "30"}]}
    saved = manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": corrected})

    assert saved["completion_operation_id"] == operation["id"]
    assert saved["completion_operation_revision"] == 1
    assert saved["claims"][0]["verification_status"] == "matches_run"
    assert saved["completion_operation"]["revisions"][0]["status"] == "settled"
    assert saved["completion_operation"]["revisions"][0]["draft_id"] == saved["id"]
    assert len(manager.analysis.state()["drafts"]) == 1

    replay = manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": corrected})
    assert replay["id"] == saved["id"]
    assert replay["replayed"] is True
    with pytest.raises(FoundryError, match="different payload"):
        manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": {**corrected, "body": "另一个版本"}})


def test_manager_recovery_refuses_live_attempt_and_runtime_authority(finance):
    from foundry.finance_completion_operations import CompletionOperationStore

    service, _ = finance
    service.session_id = "runtime-live-recovery"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    operations.reserve(operation["id"], payload={"body": "仍在运行"}, call_id="live-call")

    manager = FinanceStore(service.task)
    with pytest.raises(FoundryError, match="live completion operation"):
        manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": {"body": "经理保存"}})
    with pytest.raises(FoundryError, match="task editor"):
        service.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": {"body": "运行时保存"}})
    with pytest.raises(FoundryError, match="authority"):
        manager.recover_completion_draft({
            "operation_id": operation["id"],
            "revision": 1,
            "draft": {"body": "经理保存", "completion_operation_id": operation["id"]},
        })


def test_manager_recovery_is_task_local(finance):
    from foundry.finance_completion_operations import CompletionOperationStore

    service, _ = finance
    service.session_id = "runtime-cross-task-recovery"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    operations.reserve(operation["id"], payload={"body": "只属于原任务"}, call_id="task-call")
    operations.stop(operation["id"], "timeout")
    other_task = TaskStore(service.task.store.var_root).create(title="other", make_current=False)

    with pytest.raises(FoundryError, match="unavailable|integrity|outside"):
        FinanceStore(other_task).recover_completion_draft({
            "operation_id": operation["id"],
            "revision": 1,
            "draft": {"body": "跨任务保存"},
        })


def test_manager_recovery_preserves_cancelled_or_timed_out_operation_status(finance):
    from foundry.finance_completion_operations import CompletionOperationStore

    service, _ = finance
    service.session_id = "runtime-terminal-recovery"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    operations.reserve(operation["id"], payload={"body": "可恢复正文"}, call_id="timeout-call")
    operations.stop(operation["id"], "timeout")

    manager = FinanceStore(service.task)
    saved = manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": {"body": "经理恢复正文"}})

    assert saved["completion_operation"]["status"] == "timed_out"
    assert saved["completion_operation"]["stop_reason"] == "timeout"
    assert saved["completion_operation"]["revisions"][0]["status"] == "settled"


def test_manager_recovery_reconciles_committed_draft_after_receipt_failure(finance, monkeypatch):
    import foundry.finance_completion as completion
    from foundry.finance_completion_operations import CompletionOperationStore

    service, _ = finance
    service.session_id = "runtime-recovery-receipt"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    operations.reserve(operation["id"], payload={"body": "可恢复正文"}, call_id="receipt-call")
    operations.stop(operation["id"], "timeout")
    manager = FinanceStore(service.task)
    draft = {"body": "经理恢复正文"}
    original = completion.record_completion

    def interrupted(*args, **kwargs):
        raise FoundryError("interrupted before receipt")

    monkeypatch.setattr(completion, "record_completion", interrupted)
    with pytest.raises(FoundryError, match="interrupted before receipt"):
        manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": draft})
    assert len(manager.analysis._list("drafts")) == 1

    monkeypatch.setattr(completion, "record_completion", original)
    recovered = manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": draft})

    assert recovered["completion"]["draft_id"] == recovered["id"]
    assert recovered["completion_operation"]["revisions"][0]["draft_id"] == recovered["id"]
    assert recovered["completion_operation"]["status"] == "timed_out"
    assert recovered["replayed"] is True
    assert len(manager.analysis._list("drafts")) == 1


def test_manager_recovery_reconciles_existing_receipt_after_settlement_failure(finance, monkeypatch):
    import foundry.finance_completion_operations as operations_module
    from foundry.finance_completion_operations import CompletionOperationStore

    service, _ = finance
    service.session_id = "runtime-recovery-settle"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    operations.reserve(operation["id"], payload={"body": "可恢复正文"}, call_id="settle-call")
    operations.stop(operation["id"], "timeout")
    manager = FinanceStore(service.task)
    draft = {"body": "经理恢复正文"}
    original_settle = operations_module.CompletionOperationStore.settle
    calls = {"count": 0}

    def interrupted_once(self, *args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise FoundryError("interrupted after receipt")
        return original_settle(self, *args, **kwargs)

    monkeypatch.setattr(operations_module.CompletionOperationStore, "settle", interrupted_once)
    with pytest.raises(FoundryError, match="interrupted after receipt"):
        manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": draft})
    assert len(manager.analysis._list("drafts")) == 1
    assert len(manager.analysis._list("completions")) == 1

    recovered = manager.recover_completion_draft({"operation_id": operation["id"], "revision": 1, "draft": draft})

    assert recovered["replayed"] is True
    assert recovered["completion"]["id"] == manager.analysis._list("completions")[0]["id"]
    assert recovered["completion_operation"]["revisions"][0]["completion_id"] == recovered["completion"]["id"]
    assert len(manager.analysis._list("drafts")) == 1
    assert len(manager.analysis._list("completions")) == 1


def test_completion_deadline_keeps_saved_draft_and_pending_body(finance, monkeypatch):
    from datetime import datetime, timedelta, timezone
    from foundry import finance_completion_operations as module
    service, context = finance
    previous = service.save_explanation_draft({"title": "已有成果", "body": "经理原有记录。"})
    run = service.explain_variance({"context_id": context["id"]})
    service.session_id = "deadline-runtime"
    moment = [datetime(2026, 9, 7, tzinfo=timezone.utc)]
    monkeypatch.setattr(module, "_utc_now", lambda clock: moment[0])
    operations = module.CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("user-event", policy={"timeout_seconds": 1})
    prepare = service.prepare_explanation

    def slow_prepare(spec):
        result = prepare(spec)
        moment[0] += timedelta(seconds=2)
        return result

    monkeypatch.setattr(service, "prepare_explanation", slow_prepare)
    payload = {"title": "正在形成的说明", "body": "这段新正文需要保留。", "run_ids": [run["id"]]}
    with pytest.raises(FoundryError, match="stopped.*timeout"):
        service.save_completion_draft(operation["id"], "save-call", payload)
    stopped = operations.get(operation["id"])
    assert stopped["status"] == "timed_out"
    assert stopped["revisions"][0]["payload"]["body"] == payload["body"]
    assert service.analysis.state()["drafts"][-1]["id"] == previous["id"]
    manual = service.save_explanation_draft({"title": "经理继续记录", "body": "超时后仍能编辑保存。"})
    assert manual["id"] != previous["id"]


def test_runtime_completion_claim_mismatch_is_recoverable_with_corrected_save(finance):
    from foundry.finance_completion_operations import CompletionOperationStore, list_completion_recoveries
    service, context = finance
    run = service.explain_variance({"context_id": context["id"]})
    row = next(index for index, item in enumerate(run["result"]["rows"]) if item["metric"] == "profit")
    service.session_id = "runtime-claim-recovery"
    operations = CompletionOperationStore(service.task, service.session_id)
    operation = operations.begin("manager-message", policy={"max_repairs": 1})
    bad = {
        "title": "利润说明",
        "body": "利润差异待核对。",
        "run_ids": [run["id"]],
        "claims": [{"basis": "calculation", "run_id": run["id"], "row": row, "column": "actual", "value": "999"}],
    }

    with pytest.raises(FoundryError, match="claim value differs"):
        service.save_completion_draft(operation["id"], "call-bad", bad)

    rejected = operations.get(operation["id"])
    assert rejected["status"] == "repair_available"
    assert rejected["revisions"][0]["status"] == "rejected_validation"
    assert rejected["revisions"][0]["error"]["details"][0]["expected"] == "999"
    recoveries = list_completion_recoveries(service.task)["recoveries"]
    assert recoveries[0]["operation_id"] == operation["id"]
    assert recoveries[0]["status"] == "repair_available"
    assert recoveries[0]["validation_error"]["details"][0]["column"] == "actual"
    with pytest.raises(FoundryError, match="claim value differs"):
        service.save_completion_draft(operation["id"], "call-bad", bad)

    corrected = {
        **bad,
        "claims": [{"basis": "calculation", "run_id": run["id"], "row": row, "column": "actual", "value": run["result"]["rows"][row]["actual"]}],
    }
    saved = service.save_completion_draft(operation["id"], "call-good", corrected)

    assert saved["completion_operation"]["revisions"][0]["status"] == "rejected_validation"
    assert saved["completion_operation"]["revisions"][1]["status"] == "settled"
    assert saved["completion_operation"]["revisions"][1]["draft_id"] == saved["id"]
    assert saved["completion_operation"]["status"] in {"complete", "needs_review", "awaiting_input"}
