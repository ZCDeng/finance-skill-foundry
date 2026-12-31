from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest

from foundry import data_issues
from foundry.billing_detail import BillingDetailStore
from foundry.finance_service import FinanceStore
from foundry.period_result import PeriodResultStore
from test_period_results import META, billing, prepare, source


def pack(tmp_path, *, corrected=False, duplicate=False):
    path = tmp_path / "月结.xlsx"
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "分录清单"
    sheet.append(["凭证", "日期", "金额"])
    sheet.append(["A", "2026-09-30" if corrected else "2026-09-31", 21])
    sheet.append(["B", "2024-02-29", 0])
    sheet.append(["C", "2026-09-30" if corrected else "2026/2/29", 55])
    sheet.append(["D", "订单号 X2026-09-31-1", 1])
    sheet["D60"] = "报表日期 2026年9月30日" if corrected else "报表日期 2026年9月31日"
    rates = book.create_sheet("城市明细")
    rates.append(["城市公司", "本年收缴率"])
    rates.append(["上海", 0.8376])
    rates.append(["北京", "78%"])
    if duplicate:
        rates.append(["上海", 0.7])
    book.save(path)
    return path


def test_invalid_dates_are_located_without_changing_sources_and_clear_on_correction(tmp_path):
    store = PeriodResultStore(tmp_path / "var")
    path = pack(tmp_path)
    original = path.read_bytes()
    first = store.import_result([path], **META)
    task = store.tasks.get(first["task_id"])
    warning, = [w for w in first["warnings"] if w["code"] == "invalid_calendar_date"]
    assert warning["count"] == 3 and "分录清单" in warning["message"]
    assert path.read_bytes() == original
    found = data_issues.list_issues(task)
    date_issue, = [r for r in found if r["rule"] == "无效日期"]
    assert date_issue["rows"] == ["B2", "B4", "D60"]
    assert "2026-09-31" in date_issue["message"] and "回查" in date_issue["message"]
    assert not data_issues.list_issues(task, role="viewer")
    sheet = openpyxl.load_workbook(BytesIO(data_issues.export_issues(found))).active
    assert sheet["G2"].value == "B2、B4、D60"
    second = store.import_result([pack(tmp_path, corrected=True)], **META)
    assert not any(w["code"] == "invalid_calendar_date" for w in second["warnings"])
    resolved, = [r for r in data_issues.list_issues(task) if r["rule"] == "无效日期"]
    assert resolved["change"] == "已消失" and resolved["id"] == date_issue["id"]


@pytest.mark.parametrize("duplicate", [False, True])
def test_collection_matches_unique_city_in_this_period_and_keeps_manual_reference(tmp_path, duplicate):
    store = PeriodResultStore(tmp_path / "var")
    path = source(tmp_path)
    window = store.import_result([path, pack(tmp_path, duplicate=duplicate)], **META)
    manager = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
    datasets = manager.analysis.published_datasets()
    sid = next(d["id"] for d in datasets if d["name"] == path.name)
    case = store, {**window, "snapshot_ids": [sid]}, manager
    proposal = prepare(case)
    manager.finance_basis_confirm({"id": proposal["id"]})
    detail = billing(case, tmp_path)
    spec = {m["kind"]: m["id"] for m in detail.list()} | {"as_of": META["as_of"]}
    result = detail.collection_run(spec)["result"]
    if duplicate:
        assert "reported" not in result["figures"] and "多" in result["comparison_notice"]
    else:
        entry = result["figures"]["reported"]["collection_rate_current"]
        assert entry["reported"] == "0.8376" and entry["source"] == "城市明细!B2"
        issue, = [r for r in data_issues.list_issues(manager.task) if r["rule"] == "本年收缴率不符"]
        assert issue["unit"] == "个百分点" and Decimal(issue["amount"]) < 0
        assert "城市明细!B2" in issue["message"]
    other = detail.collection_run({**spec, "as_of": "2026-07-31"})["result"]
    assert "reported" not in other["figures"]
    manual = detail.collection_run({**spec, "reported": {"collection_rate_current": "0.5"}})["result"]
    assert manual["figures"]["reported"]["collection_rate_current"]["reported"] == "0.5"
    assert "source" not in manual["figures"]["reported"]["collection_rate_current"]


def test_repeated_bad_dates_need_a_new_review_and_do_not_expose_cell_contents(tmp_path):
    store = PeriodResultStore(tmp_path / "var")
    path = pack(tmp_path)
    window = store.import_result([path], **META)
    task = store.tasks.get(window["task_id"])
    issue, = data_issues.list_issues(task)
    data_issues.decide(task, issue["id"], "accept", "已核对原始凭证", actor="manager")
    assert data_issues.list_issues(task)[0]["reason"]
    book = openpyxl.load_workbook(path)
    book.active["B2"] = "内部摘要 2026-02-30"
    book.save(path)
    store.import_result([path], **META)
    changed, = data_issues.list_issues(task)
    assert changed["change"] == "仍存在" and not changed.get("reason")
    assert "2026-02-30" in changed["message"] and "内部摘要" not in changed["message"]
    assert data_issues.list_issues(task, role="admin") == []
    assert data_issues.list_issues(task, allowed=[]) == []


def test_mixed_city_or_nonmatching_period_never_auto_selects_a_rate(tmp_path):
    from foundry.period_quality import collection_reference

    store = PeriodResultStore(tmp_path / "var")
    w = store.import_result([pack(tmp_path)], **META)
    b = BillingDetailStore(store.tasks.get(w["task_id"]), actor="manager")
    params = {"as_of": META["as_of"], "year_start_month": 1, "reported": {}}
    stamp = {"period_result_id": w["id"]}
    meta = {"property": {"kind": "property"}}
    b.confirmed_cities = lambda master: {"上海", "北京"}
    assert collection_reference(b, stamp, meta, params)[0] is None
    b.confirmed_cities = lambda master: {"北京"}
    assert collection_reference(b, stamp, meta, params)[0]["value"] == "0.78"
    assert collection_reference(b, stamp, meta, {**params, "year_start_month": 4})[0] is None
    assert collection_reference(b, {"period_result_id": "another"}, meta, params)[0] is None
    assert collection_reference(b, stamp, {}, params)[0] is None


def test_collection_rejects_impossible_cutoff_and_invalid_reported_rates():
    from foundry.billing_detail import _params
    from foundry.errors import FoundryError

    with pytest.raises(FoundryError, match="有效日期"):
        _params({"as_of": "2026-09-31"})
    for value in ("NaN", "Infinity", "not a number", "-1", "83.76"):
        with pytest.raises(FoundryError, match="收缴率"):
            _params({"as_of": "2026-09-30", "reported": {"collection_rate_current": value}})
