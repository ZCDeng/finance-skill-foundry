"""The web comparison reads actual statement cells through the existing finance engine."""
import json

import pytest

from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore


@pytest.fixture
def comparison(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="三大报表比较", period="2026-08")
    service = FinanceStore(task)
    path = tmp_path / "statements.json"
    path.write_text(json.dumps([
        {"item": "营业收入", "current": "120.05", "previous": "100"},
        {"item": "应收账款", "current": "29.90", "previous": "25"},
        {"item": "销售收现", "current": "86", "previous": "70"},
    ]))
    dataset = AnalysisStore(task).add_dataset(path, name="财务报表")
    scope = dict(ledger="L", organization="西区", scenario="actual", period="2026-08", currency="CNY", unit="万元")
    context = service.save_context({"bindings": {"ar": dataset["id"]}, "scopes": {"ar": scope}})
    values = {key: dict(alias="ar", match={"item": item}, column=column)
              for key, item, column in [("revenue", "营业收入", "current"), ("revenue_py", "营业收入", "previous"),
                                        ("ar_end", "应收账款", "current"), ("cash_from_sales", "销售收现", "current")]}
    return service, context, {"context_id": context["id"], "metric": {"kind": "statement_read", "values": values}}


def test_statement_comparison_uses_named_cells_and_replays(comparison):
    service, context, spec = comparison
    run = service.run_metric(spec)
    assert run["execution_status"] == "succeeded", run.get("error")
    assert run["result"]["metric_id"] == "statement_read"
    rows = run["result"]["rows"]
    assert {r["metric_key"]: r["value"] for r in rows} == {
        "revenue": "120.05", "revenue_py": "100", "ar_end": "29.90", "cash_from_sales": "86",
    }
    assert all(r["entity"] == "西区" and r["unit"] == "万元" for r in rows)
    assert all(r["source_rows"][0]["source_locator"]["dataset_id"] == context["bindings"]["ar"] for r in rows)
    revision = service.analysis.get_analysis(run["analysis_id"])
    assert revision["operation"] == "statement_read"
    replay = service.run_revision(revision)
    assert [r["metric_key"] for r in rows] == sorted(spec["metric"]["values"])
    assert replay["result"]["rows"] == rows
    assert replay["output_hash"] == run["output_hash"]
    with pytest.raises(FoundryError, match="outside this session"):
        FinanceStore(service.task, snapshot_ids=[]).run_metric(spec)


@pytest.mark.parametrize("ref", ["120", {"alias": "outside", "match": {"item": "营业收入"}, "column": "current"},
                                  {"alias": "ar", "match": {}, "column": "current"},
                                  {"alias": "ar", "match": {"item": "营业收入"}, "column": "current", "scale": "percent"}])
def test_statement_comparison_rejects_non_cell_inputs(comparison, ref):
    service, _, spec = comparison
    spec["metric"]["values"]["revenue"] = ref
    with pytest.raises(FoundryError, match="报表"):
        service.run_metric(spec)


def test_statement_comparison_rejects_budget(comparison):
    service, context, spec = comparison
    other = service.save_context({"bindings": context["bindings"], "scopes": {
        "ar": {**context["scopes"]["ar"], "scenario": "budget"}}})
    with pytest.raises(FoundryError, match="实际"):
        service.run_metric({**spec, "context_id": other["id"]})


def test_viewer_projection_preserves_only_routing_identity_and_approved_cells(comparison):
    from foundry.web.routes.collaboration import published_state

    service, _, spec = comparison
    run = service.run_metric(spec)
    card = {"state": "accepted", "accepted": {"run_id": run["id"]}, "kind": "figure",
            "run_id": run["id"], "select": {"match": {"metric_key": "revenue"}, "column": "value"}}
    state = published_state(service, [card], [])
    assert state["analyses"] == [] and state["datasets"] == []
    result = state["runs"][0]["result"]
    assert result["metric_id"] == "statement_read"
    assert result["rows"] == [{"metric_key": "revenue", "value": "120.05", "unit": "万元"}]


def test_price_quantity_source_opens_exact_physical_column_and_original_row(tmp_path):
    from openpyxl import Workbook
    from foundry.web.deps import Principal
    from foundry.web.routes.bridge import preview
    user = Principal(tmp_path / "var", "manager")
    service = FinanceStore(TaskStore(user.var).create(title="价量"))
    scope = dict(ledger="L", organization="西区", period="2026-08", currency="CNY", unit="元")
    ids = {}
    for scenario, qty, price in (("actual", 12, 11), ("budget", 10, 10)):
        book = Workbook()
        sheet = book.active
        sheet.title = "价量"
        sheet.append(["product", "数量", "单价", "quantity_unit"])
        sheet["A6"], sheet["B6"], sheet["C6"], sheet["D6"] = "A", qty, price, "件"
        path = tmp_path / f"{scenario}.xlsx"
        book.save(path)
        ids[scenario] = service.analysis.add_dataset(path, name=scenario, metadata={"sheet": "价量", "mode": "table"})["id"]
    context = service.save_context({"bindings": ids, "scopes": {key: {**scope, "scenario": key} for key in ids}})
    for method, volume in (("quantity_then_price", "quantity_contribution"), ("volume_mix_price", "volume_contribution")):
        run = service.explain_variance({"context_id": context["id"], "kind": "price_quantity", "method": method,
                                        "field_map": {"quantity": "数量", "price": "单价"}})
        assert run["result"]["rows"][0]["total_variance"] == "32"
        for key, cell in [(volume, "B6"), ("price_contribution", "C6"), ("total_variance", "B6")]:
            spec = {"run_id": run["id"], "row": 0, "column": key}
            opened = preview(user, "sourceLocatorOpen", service.task.id, spec)
            assert opened["status"] == "ok"
            assert opened["locator"]["excel_range"] == "价量!" + cell
            assert opened["locator"]["dataset_id"] == ids["actual"]
            assert opened["viewer"] == "workbook"
            assert FinanceStore(service.task, snapshot_ids=[]).open_source_locator(spec)["status"] == "locator_forbidden"


@pytest.mark.parametrize("suffix", ["csv", "json"])
def test_web_snapshot_retrieves_only_selected_source_row(tmp_path, suffix):
    from foundry.web.deps import Principal
    from foundry.web.routes.bridge import preview
    user = Principal(tmp_path / "var", "manager")
    service = FinanceStore(TaskStore(user.var).create(title="非工作簿来源"))
    path = tmp_path / f"actual.{suffix}"
    path.write_text("management_account,amount\nrevenue,111\ncost,80\n" if suffix == "csv" else
                    json.dumps([{"management_account": "revenue", "amount": 111}, {"management_account": "cost", "amount": 80}]))
    sid = service.analysis.add_dataset(path, name="损益")["id"]
    scope = dict(ledger="L", organization="西区", period="2026-08", currency="CNY", unit="元", scenario="actual")
    ctx = service.save_context({"bindings": {"actual": sid}, "scopes": {"actual": scope}})
    run = service.run_metric({"context_id": ctx["id"], "metric": {"kind": "management_pnl"}})
    opened = preview(user, "sourceLocatorOpen", service.task.id, {"run_id": run["id"], "row": 0, "column": "cost"})
    assert opened["viewer"] == "snapshot"
    assert opened["snapshot"]["row"]["management_account"] == "cost"
    assert str(opened["snapshot"]["row"]["amount"]) == "80"
    assert "revenue" not in json.dumps(opened["snapshot"])
