"""Contract to cash, checked against figures worked by hand (not copied from the implementation)."""

from decimal import Decimal

import pytest

from foundry.contract_to_cash import calculate_contract_to_cash
from foundry.errors import FoundryError

PERIOD = {"start": "2026-01-01", "end": "2026-08-31"}
WINDOW = {"cumulative": PERIOD}
COLUMNS = {
    "contract_id": "合同编号", "project": "项目", "city": "城市公司", "area": "面积", "price": "单价",
    "annual_amount": "年化合同额", "fee_mode": "计费方式", "start": "起始日", "end": "到期日",
    "vacancy_rate": "空置率", "price_clause": "调价条款",
}


def _rows(alias, rows):
    return [{**row, "source": {"dataset_id": alias, "row_index": i, "source_row": i + 1}} for i, row in enumerate(rows)]


def _contract(project, *, area=1000, price=2, start="2026-01-01", end="2027-12-31", cid=None, **extra):
    return {"合同编号": cid or f"HT-{project}", "项目": project, "城市公司": "海口", "面积": area, "单价": price,
            "起始日": start, "到期日": end, "计费方式": "包干制", **extra}


def _run(contracts, measures=None, *, other=None, mapping=None, confirmed=frozenset(), **inputs):
    rows = {"contracts": _rows("contracts", contracts), **{k: _rows(k, v) for k, v in (other or {}).items()}}
    spec = {"period": PERIOD, "as_of": "2026-08-31", "contracts": {"alias": "contracts", "columns": COLUMNS},
            "measures": measures or {}, **inputs}
    return calculate_contract_to_cash(spec, rows, mapping=mapping, confirmed_rules=confirmed)


def _project(result, name):
    return next(row for row in result["rows"] if row.get("project") == name and row["row_type"] in ("project", "chain_gap"))


def _billed(**extra):
    return {"billed": {"alias": "contracts", "amount_column": "账单", **WINDOW, **extra}}


def test_full_period_contract_accrues_eight_months_and_matches_the_bill():
    result = _run([_contract("A", 账单=16000)], _billed())
    row = _project(result, "A")
    assert row["c2c_accrued_amount"] == "16000"
    assert row["c2c_under_billed_amount"] == "0"
    assert row["c2c_over_billed_amount"] == "0"
    assert row["c2c_billing_gap_net_amount"] == "0"


def test_mid_month_start_prorates_by_day():
    # 3,100 a month × (5 whole months + 16/31 of March) = 17,100.
    result = _run([_contract("B", price=Decimal("3.10"), start="2026-03-16")])
    detail = result["detail_rows"][0]
    assert detail["accrued_amount"] == "17100"
    assert Decimal(detail["effective_months"]) == (Decimal(5) + Decimal(16) / Decimal(31)).quantize(Decimal("1e-20")).normalize()


def test_bills_after_expiry_are_flagged_with_their_amount():
    billing = [{"项目": "C", "账期": f"2026-{m:02d}", "金额": 2800} for m in range(3, 9)]
    result = _run(
        [_contract("C", area=2800, price=1, end="2026-02-10")],
        {"billed": {"alias": "billing", "key_column": "项目", "amount_column": "金额", "period_column": "账期"}},
        other={"billing": billing},
        mapping={"projects": {"C": {"name": "C"}}, "keys": {("contract", "C"): {"project_id": "C"},
                                                             ("billing", "C"): {"project_id": "C"}}},
    )
    row = _project(result, "C")
    assert row["c2c_accrued_amount"] == "3800"
    assert "到期后仍有账单 16,800.00 元" in row["c2c_notes"]


@pytest.mark.parametrize(("vacancy", "expected"), [
    ({"mode": "charge"}, "16000"),
    ({"mode": "ratio", "charge_ratio": "0.5"}, "14400"),
    ({"mode": "none"}, "12800"),
])
def test_vacancy_is_counted_once(vacancy, expected):
    result = _run([_contract("D", 空置率="0.2")], vacancy=vacancy)
    assert _project(result, "D")["c2c_accrued_amount"] == expected


def test_income_is_compared_only_once_the_tax_rate_is_given():
    contracts = [_contract("E", 账单=10600, 收入=9800)]
    measures = {**_billed(), "income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW}}
    six = _project(_run(contracts, measures, tax_rate="0.06"), "E")
    three = _project(_run(contracts, measures, tax_rate="0.03"), "E")
    none = _project(_run(contracts, measures), "E")
    assert six["c2c_income_gap_amount"] == "-200"
    assert Decimal(three["c2c_income_gap_amount"]).quantize(Decimal("0.01")) == Decimal("-491.26")
    assert none["c2c_income_gap_amount"] is None
    assert "税率未确认" in none["c2c_notes"]


def test_coverage_totals_only_projects_with_both_sides():
    billing = [{"项目": "A", "金额": 90}, {"项目": "C", "金额": 30}]
    mapping = {"projects": {p: {"name": p} for p in "ABC"},
               "keys": {**{("contract", p): {"project_id": p} for p in "AB"},
                        **{("billing", p): {"project_id": p} for p in "AC"}}}
    # 100 and 50 of accrual: monthly fees of 12.5 and 6.25 over eight months.
    result = _run([_contract("A", area=1, price="12.5"), _contract("B", area=1, price="6.25")],
                  {"billed": {"alias": "billing", "key_column": "项目", "amount_column": "金额", **WINDOW}},
                  other={"billing": billing}, mapping=mapping, tolerance={"ratio": "0", "minimum": "0"})
    total = next(row for row in result["rows"] if row["row_type"] == "stage_total" and row["c2c_stage"] == "accrued_to_billed")
    assert total["c2c_covered_projects"] == 1
    assert total["c2c_total_projects"] == 3
    assert total["comparison_status"] == "partial"
    assert total["c2c_under_billed_amount"] == "10"
    assert "有合同没有账单" in _project(result, "B")["c2c_notes"]
    assert "有账单没有合同" in _project(result, "C")["c2c_notes"]


def test_a_renewal_missing_from_the_ledger_is_a_chain_gap_not_over_billing():
    # Old contract to 3-31 at 2.00 and new from 4-1 at 2.20 on 1,000 ㎡: 6,000 + 11,000 = 17,000.
    both = _run([_contract("F", end="2026-03-31", cid="old", 账单=6000),
                 _contract("F", price="2.2", start="2026-04-01", cid="new", 账单=11000)], _billed())
    row = _project(both, "F")
    assert row["row_type"] == "project"
    assert row["c2c_accrued_amount"] == "17000"
    assert row["c2c_billing_gap_net_amount"] == "0"

    only_new = _run([_contract("F", price="2.2", start="2026-04-01", 账单=17000)], _billed())
    gap = _project(only_new, "F")
    assert gap["row_type"] == "chain_gap"
    assert gap["c2c_accrued_amount"] == "11000"
    assert "账单隐含 7.73 个月，合同只覆盖 5.00 个月" in gap["c2c_notes"]
    assert not [r for r in only_new["rows"] if r["row_type"] == "stage_total" and r["c2c_stage"] == "accrued_to_billed"]


def test_commission_contracts_compare_income_with_the_fee_not_the_bill():
    contracts = [_contract("G", 计费方式="酬金制", 账单=50000, 实收=45000, 收入="4716.98")]
    measures = {**_billed(), "collected": {"alias": "contracts", "amount_column": "实收", "basis": "bill", **WINDOW},
                "income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW}}
    row = _project(_run(contracts, measures, tax_rate="0.06", fee_ratio="0.1"), "G")
    assert Decimal(row["c2c_bill_collection_rate"]) == Decimal("0.9")
    assert row["c2c_bill_uncollected_amount"] == "5000"
    assert Decimal(row["c2c_expected_commission_amount"]).quantize(Decimal("0.01")) == Decimal("4716.98")
    assert abs(Decimal(row["c2c_income_gap_amount"])) < Decimal("0.01")
    assert row["c2c_fee_mode"] == "酬金制"


def test_a_cumulative_column_must_state_its_window():
    with pytest.raises(FoundryError, match="cumulative"):
        _run([_contract("A", 账单=1)], {"billed": {"alias": "contracts", "amount_column": "账单"}})
    with pytest.raises(FoundryError, match="cannot be compared"):
        _run([_contract("A", 账单=1)], {"billed": {"alias": "contracts", "amount_column": "账单",
                                                  "cumulative": {"start": "2026-01-01", "end": "2026-12-31"}}})


def test_annual_budget_shows_completion_and_time_progress_not_a_gap():
    contracts = [_contract("H", 收入=6000, 预算=12000)]
    measures = {"income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW},
                "budget": {"alias": "contracts", "amount_column": "预算", "budget_period": "annual"}}
    row = _project(_run(contracts, measures), "H")
    assert Decimal(row["c2c_budget_completion_rate"]) == Decimal("0.5")
    assert Decimal(row["c2c_time_progress_rate"]).quantize(Decimal("0.0001")) == Decimal("0.6667")
    assert row["c2c_budget_gap_amount"] is None


def test_city_budget_is_compared_at_city_level():
    contracts = [_contract("H", 收入=6000), _contract("I", 收入=4000)]
    measures = {"income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW},
                "budget": {"alias": "budget", "key_column": "城市公司", "amount_column": "预算", "level": "city", **WINDOW}}
    result = _run(contracts, measures, other={"budget": [{"城市公司": "海口", "预算": 12500}]},
                  mapping={"projects": {"H": {"name": "H"}, "I": {"name": "I"}},
                           "keys": {("contract", "H"): {"project_id": "H"}, ("contract", "I"): {"project_id": "I"}}})
    city = next(row for row in result["rows"] if row["row_type"] == "city")
    assert city["c2c_recognized_income_amount"] == "10000"
    assert city["c2c_budget_gap_amount"] == "-2500"
    assert Decimal(city["c2c_budget_completion_rate"]) == Decimal("0.8")


def test_unmatched_keys_are_listed_with_their_amount_and_kept_out_of_totals():
    billing = [{"项目": "A", "金额": 16000}, {"项目": "海口·无名", "金额": 500}]
    result = _run([_contract("A")],
                  {"billed": {"alias": "billing", "key_column": "项目", "amount_column": "金额", **WINDOW}},
                  other={"billing": billing},
                  mapping={"projects": {"A": {"name": "A"}}, "keys": {("contract", "A"): {"project_id": "A"},
                                                                       ("billing", "A"): {"project_id": "A"}}})
    assert result["unmatched_amount"] == "500"
    assert any(item.get("source_key") == "海口·无名" for item in result["excluded_detail_rows"])
    assert any(note["code"] == "unmatched_amount" for note in result["diagnostics"])


def test_columns_resting_on_unconfirmed_rules_are_estimates():
    contracts = [_contract("E", 账单=10600, 收入=9800)]
    measures = {**_billed(), "income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW}}
    assistant = _project(_run(contracts, measures, tax_rate="0.06"), "E")
    manager = _project(_run(contracts, measures, tax_rate="0.06",
                            confirmed={"proration", "vacancy", "tax_rate", "fee_ratio", "tolerance"}), "E")
    assert "c2c_income_gap_amount" in assistant["c2c_estimated_columns"]
    assert "c2c_estimated_columns" not in manager


def test_missing_area_and_annual_amount_excludes_the_contract_without_a_zero():
    result = _run([_contract("J", area=None, price=None)])
    assert not result["detail_rows"]
    assert result["excluded_detail_rows"][0]["reason"] == "缺面积和单价，也缺年化合同额"


def test_measures_from_other_tables_need_a_confirmed_mapping():
    with pytest.raises(FoundryError, match="项目对照表"):
        _run([_contract("A")], {"billed": {"alias": "billing", "key_column": "项目", "amount_column": "金额", **WINDOW}},
             other={"billing": [{"项目": "A", "金额": 1}]})


def test_column_names_avoid_generic_amount_and_revenue_names():
    result = _run([_contract("A", 账单=16000)], _billed())
    names = {column["name"] for column in result["columns"]}
    assert not names & {"amount", "value", "revenue", "open_amount", "contribution", "numerator", "denominator", "ratio", "metric"}
    assert all(column["type"] == "decimal" for column in result["columns"] if column["name"].endswith(("_amount", "_rate")))
