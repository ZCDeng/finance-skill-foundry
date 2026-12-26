"""Grouping and filtering by business fields (项目, 合同编号, ...) instead of folding them to blanks."""

import json

import pytest

from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.finance_model import normalize_finance_dataset, resolve_extra_fields
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore

SCOPE = {"ledger": "L1", "organization": "O1", "period": "2026-09", "currency": "CNY", "unit": "元"}


def _rows(revenue_by_project, *, project_column="项目", cost=None):
    rows = []
    for project, amount in revenue_by_project.items():
        row = {"account_code": "6001", "management_account": "revenue", "amount": amount}
        if project_column:
            row[project_column] = project
        rows.append(row)
    for project, amount in (cost or {}).items():
        row = {"account_code": "6401", "management_account": "cost", "amount": amount}
        if project_column:
            row[project_column] = project
        rows.append(row)
    return rows


def _service(tmp_path, tables):
    task = TaskStore(tmp_path / "var").create(title="经营分析")
    store = AnalysisStore(task)
    bindings = {}
    for alias, rows in tables.items():
        path = tmp_path / f"{alias}.json"
        path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        bindings[alias] = store.add_dataset(path, name=alias)["id"]
    service = FinanceStore(task)
    context = service.save_context({
        "bindings": bindings,
        "scopes": {alias: {**SCOPE, "scenario": "budget" if alias == "budget" else "actual"} for alias in bindings},
    })
    return service, context


def _pnl(service, context, **metric):
    return service.run_metric({"context_id": context["id"], "metric": {"kind": "management_pnl", **metric}})


def test_grouping_by_a_business_column_splits_by_it_and_keeps_the_total(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100, "三亚·椰林湾": 60}, cost={"海口·云海苑": 30})})

    split = _pnl(service, context, dimensions=["项目"])
    whole = _pnl(service, context)

    assert split["execution_status"] == "succeeded"
    by_project = {row["项目"]: row for row in split["result"]["rows"]}
    assert set(by_project) == {"海口·云海苑", "三亚·椰林湾"}
    assert by_project["海口·云海苑"]["revenue"] == "100"
    assert by_project["海口·云海苑"]["profit"] == "70"
    assert by_project["三亚·椰林湾"]["profit"] == "60"
    assert "项目" in [column["name"] for column in split["result"]["columns"]]
    assert whole["result"]["rows"][0]["profit"] == "130"


def test_filtering_by_a_business_column_keeps_only_that_project(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100, "三亚·椰林湾": 60})})

    run = _pnl(service, context, filters={"项目": "三亚·椰林湾"})

    assert run["execution_status"] == "succeeded"
    assert [row["revenue"] for row in run["result"]["rows"]] == ["60"]


def test_a_field_no_table_has_fails_and_names_the_columns_there_are(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100})})

    run = _pnl(service, context, dimensions=["合同编号"])

    assert run["execution_status"] == "failed"
    assert "field_not_found" in run["error"]
    assert "合同编号" in run["error"]
    assert "项目" in run["error"]


def test_a_field_only_one_table_has_warns_with_that_table(tmp_path):
    service, context = _service(tmp_path, {
        "actual": _rows({"海口·云海苑": 100}),
        "extra": _rows({"三亚·椰林湾": 60}, project_column=None),
    })

    run = _pnl(service, context, dimensions=["项目"])

    assert run["execution_status"] == "succeeded"
    codes = {item["code"]: item for item in run["result"]["diagnostics"]}
    assert codes["dimension_partially_available"]["aliases"] == ["extra"]


def test_comparison_fails_when_one_side_lacks_the_field(tmp_path):
    service, context = _service(tmp_path, {
        "actual": _rows({"海口·云海苑": 100}),
        "budget": _rows({"海口·云海苑": 90}, project_column=None),
    })

    run = service.explain_variance({"context_id": context["id"], "dimensions": ["项目"]})

    assert run["execution_status"] == "failed"
    assert "field_not_found" in run["error"]
    assert "budget" in run["error"]


def test_comparison_by_project_lines_up_both_sides(tmp_path):
    service, context = _service(tmp_path, {
        "actual": _rows({"海口·云海苑": 100, "三亚·椰林湾": 50}),
        "budget": _rows({"海口·云海苑": 90, "三亚·椰林湾": 70}),
    })

    run = service.explain_variance({"context_id": context["id"], "dimensions": ["项目"]})

    assert run["execution_status"] == "succeeded"
    revenue = {row["项目"]: row["contribution"] for row in run["result"]["rows"] if row["metric"] == "revenue"}
    assert revenue == {"海口·云海苑": "10", "三亚·椰林湾": "-20"}


def test_reserved_names_are_refused(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100})})

    with pytest.raises(FoundryError, match="already use"):
        _pnl(service, context, dimensions=["row_type"])


def test_named_adjustments_refuse_a_result_split_by_project(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100})})

    with pytest.raises(FoundryError, match="business fields"):
        service._apply_named_adjustments(
            {"columns": [], "rows": []},
            {"metric": {"kind": "management_pnl", "dimensions": ["项目"]}, "adjustment_ids": ["a1"]},
            context,
            operation="metric",
        )


def test_runs_without_business_fields_keep_their_fingerprint(tmp_path):
    service, context = _service(tmp_path, {"actual": _rows({"海口·云海苑": 100})})

    first = _pnl(service, context)
    split = _pnl(service, context, dimensions=["项目"])
    again = _pnl(service, context)

    assert first["fingerprint"] == again["fingerprint"]
    assert split["fingerprint"] != first["fingerprint"]
    assert again["reproducibility_status"] == "reproducible"


def test_a_renamed_column_is_found_by_its_original_header():
    dataset = {
        "id": "d1",
        "rows": [{"account_code": "6001", "management_account": "revenue", "amount": 5, "col_B_项目名称": "海口·云海苑"}],
        "transformation": {"structure": {"declaration": {"columns": [
            {"letter": "B", "header": "项目名称", "role": "unknown"},
        ]}}},
    }

    extras = resolve_extra_fields(dataset, {}, ["项目名称"])
    assert extras == {"项目名称": ("header", "col_B_项目名称")}
    rows = normalize_finance_dataset(dataset, SCOPE, None, {}, extras)["rows"]
    assert rows[0]["项目名称"] == "海口·云海苑"


def test_field_map_declares_a_business_field_and_wide_rows_share_it():
    dataset = {"id": "d1", "rows": [{"revenue": 10, "cost": 4, "项目名称": "P1"}]}

    extras = resolve_extra_fields(dataset, {"field_map": {"project": ["项目名称"]}}, ["project"])
    rows = normalize_finance_dataset(dataset, SCOPE, None, {"field_map": {"project": ["项目名称"]}}, extras)["rows"]

    assert extras == {"project": ("canonical", "project")}
    assert len(rows) == 2
    assert {row["project"] for row in rows} == {"P1"}


def test_a_multi_valued_auxiliary_cannot_be_a_dimension():
    dataset = {"id": "d1", "rows": [{"account_code": "1122", "management_account": "revenue", "amount": 5, "客户": "甲;乙"}]}

    extras = resolve_extra_fields(dataset, {}, ["客户"])
    with pytest.raises(FoundryError, match="several values"):
        normalize_finance_dataset(dataset, SCOPE, None, {}, extras)
