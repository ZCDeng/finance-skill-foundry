from decimal import Decimal

import pytest

from foundry.errors import FoundryError
from foundry.finance_variance import (
    explain_variance,
    price_quantity_bridge,
    variance_ratio,
)


def facts():
    rows = []
    for scenario, amounts in (("actual", [120, 70, 20]), ("budget", [100, 60, 15])):
        for account, amount in zip(("revenue", "cost", "expense"), amounts):
            rows.append(
                {
                    "ledger": "L1",
                    "organization": "O1",
                    "period": "2026-09",
                    "currency": "CNY",
                    "unit": "万元",
                    "scenario": scenario,
                    "management_account": account,
                    "amount": str(amount),
                    "source": {"dataset_id": scenario, "row_index": len(rows)},
                }
            )
    return {"rows": rows}


def test_profit_bridge_closes_and_links_sources():
    out = explain_variance(facts(), {})
    rows = {row["metric"]: row for row in out["rows"]}
    assert [
        rows[m]["contribution"] for m in ("revenue", "cost", "expense", "profit")
    ] == ["20", "-10", "-5", "5"]
    assert [
        rows[m]["amount_change"] for m in ("revenue", "cost", "expense", "profit")
    ] == ["20", "10", "5", "5"]
    assert [
        rows[m]["profit_impact"] for m in ("revenue", "cost", "expense", "profit")
    ] == ["20", "-10", "-5", "5"]
    assert sum(
        Decimal(rows[m]["profit_impact"]) for m in ("revenue", "cost", "expense")
    ) == Decimal(rows["profit"]["contribution"])
    assert rows["cost"]["display_value"] == "利润影响 -10.00 万元"
    assert rows["cost"]["amount_change_display"] == "成本增加 10.00 万元"
    assert rows["cost"]["semantics"]["amount_change_direction"] == "increase"
    assert rows["cost"]["semantics"]["profit_impact_direction"] == "decrease"
    assert rows["cost"]["favorability"] == "unfavorable"
    assert len(rows["profit"]["source_rows"]) == 6
    for row in out["rows"]:
        assert {r["dataset_id"] for r in row["evidence"]["actual"]} == {"actual"}
        assert {r["dataset_id"] for r in row["evidence"]["baseline"]} == {"budget"}
        assert row["evidence"]["contribution"] == row["source_rows"]
    assert {row["comparison_status"] for row in out["rows"]} == {"complete"}
    assert not [
        d for d in out["diagnostics"] if d["code"] == "comparison_account_missing"
    ]


@pytest.mark.parametrize("missing_groups_as_zero", [False, True])
def test_account_with_rows_on_one_side_only_is_partial(missing_groups_as_zero):
    sample = facts()
    # Actual books revenue and cost; the budget has revenue only. Neither side
    # books expense, which leaves that line complete at 0 against 0.
    sample["rows"] = [
        row
        for row in sample["rows"]
        if row["management_account"] != "expense"
        and not (row["scenario"] == "budget" and row["management_account"] == "cost")
    ]
    out = explain_variance(
        sample, {"missing_groups_as_zero": missing_groups_as_zero}
    )
    status = {row["metric"]: row["comparison_status"] for row in out["rows"]}
    # The manager's count-as-zero choice covers a whole missing group, not an
    # account one side never booked inside a group both sides have.
    assert status == {
        "revenue": "complete",
        "cost": "partial",
        "expense": "complete",
        "profit": "partial",
    }
    missing = [
        d for d in out["diagnostics"] if d["code"] == "comparison_account_missing"
    ]
    assert [(d["metric"], d["missing_side"], d["severity"]) for d in missing] == [
        ("cost", "baseline", "warning")
    ]
    assert missing[0]["group"]["organization"] == "O1"
    assert "缺项" in missing[0]["message"]


def test_account_missing_on_the_actual_side_is_partial_too():
    sample = facts()
    sample["rows"] = [
        row
        for row in sample["rows"]
        if not (row["scenario"] == "actual" and row["management_account"] == "expense")
    ]
    out = explain_variance(sample, {})
    status = {row["metric"]: row["comparison_status"] for row in out["rows"]}
    assert status == {
        "revenue": "complete",
        "cost": "complete",
        "expense": "partial",
        "profit": "partial",
    }
    missing = [
        d for d in out["diagnostics"] if d["code"] == "comparison_account_missing"
    ]
    assert [(d["metric"], d["missing_side"]) for d in missing] == [
        ("expense", "actual")
    ]


def test_zero_negative_and_missing_budget_policies():
    assert variance_ratio(10, 0)["ratio"] is None
    assert variance_ratio(-5, -10)["ratio"] == "0.5"
    assert variance_ratio(-5, -10, negative_policy="signed_baseline")["ratio"] == "-0.5"
    sample = facts()
    sample["rows"] = sample["rows"][:3]
    out = explain_variance(sample, {})
    assert all(r["contribution"] is None for r in out["rows"])
    assert all(
        r["comparison_status"] == "assumed_zero"
        for r in explain_variance(sample, {"missing_groups_as_zero": True})["rows"]
    )


def test_scope_and_different_grains_do_not_fan_out():
    sample = facts()
    revenue = sample["rows"].pop(0)
    sample["rows"].extend(
        [
            {
                **revenue,
                "amount": "60",
                "source": {"dataset_id": "actual", "row_index": i},
            }
            for i in (7, 8)
        ]
    )
    sample["rows"].append({**revenue, "ledger": "L2", "amount": "999"})
    out = explain_variance(sample, {})
    assert (
        next(r for r in out["rows"] if r["ledger"] == "L1" and r["metric"] == "profit")[
            "contribution"
        ]
        == "5"
    )
    assert all(r["contribution"] is None for r in out["rows"] if r["ledger"] == "L2")


@pytest.mark.parametrize(
    "method,expected",
    [
        ("quantity_then_price", ["20", "12", "0"]),
        ("base_weights_with_interaction", ["20", "10", "2"]),
    ],
)
def test_price_quantity_closure(method, expected):
    rows = [
        {"scenario": "budget", "quantity": "10", "price": "10", "product": "A"},
        {"scenario": "actual", "quantity": "12", "price": "11", "product": "A"},
    ]
    result = price_quantity_bridge(rows, {"method": method})["rows"][0]
    assert [
        result[k]
        for k in ("quantity_contribution", "price_contribution", "interaction")
    ] == expected
    assert result["total_variance"] == "32"
    assert result["residual"] == "0"


def test_amount_only_does_not_invent_price_or_quantity():
    rows = [
        {"scenario": "budget", "amount": "100"},
        {"scenario": "actual", "amount": "132"},
    ]
    result = price_quantity_bridge(rows, {})
    assert result["rows"] == []
    assert result["diagnostics"][0]["code"] == "price_quantity_missing"
    with pytest.raises(FoundryError, match="preaggregate"):
        price_quantity_bridge(rows + [rows[0]], {})


def test_price_quantity_requires_explicit_period_comparison():
    rows = [
        {
            "scenario": "actual",
            "period": "2026-09",
            "quantity": "12",
            "price": "11",
            "product": "A",
        },
        {
            "scenario": "budget",
            "period": "2026-08",
            "quantity": "10",
            "price": "10",
            "product": "A",
        },
    ]
    assert price_quantity_bridge(rows, {})["rows"] == []
    compared = price_quantity_bridge(
        rows,
        {
            "actual_filters": {"period": "2026-09"},
            "baseline_filters": {"period": "2026-08"},
        },
    )
    assert compared["rows"][0]["total_variance"] == "32"
    assert compared["comparison"]["baseline_filters"]["period"] == "2026-08"


def test_same_scenario_period_comparison_pairs_distinct_sides():
    rows = [
        {
            "scenario": "actual",
            "period": period,
            "quantity": q,
            "price": p,
            "product": "A",
        }
        for period, q, p in [("2026-08", "10", "10"), ("2026-09", "12", "11")]
    ]
    result = price_quantity_bridge(
        rows,
        {
            "actual_scenario": "actual",
            "baseline_scenario": "actual",
            "actual_filters": {"period": "2026-09"},
            "baseline_filters": {"period": "2026-08"},
        },
    )
    assert result["rows"][0]["total_variance"] == "32"


def test_profit_bridge_same_scenario_period_comparison_is_explicit():
    data = facts()
    previous = []
    for row in data["rows"][:3]:
        previous.append(
            {
                **row,
                "period": "2026-08",
                "amount": {
                    "revenue": "100",
                    "cost": "60",
                    "expense": "15",
                }[row["management_account"]],
                "source": {"dataset_id": "history", "row_index": row["source"]["row_index"]},
            }
        )
    data["rows"] = [
        *(row for row in data["rows"] if row["scenario"] == "actual"),
        *previous,
    ]

    result = explain_variance(
        data,
        {
            "actual_scenario": "actual",
            "baseline_scenario": "actual",
            "actual_filters": {"period": "2026-09"},
            "baseline_filters": {"period": "2026-08"},
        },
    )
    rows = {row["metric"]: row for row in result["rows"]}
    assert rows["profit"]["actual"] == "30"
    assert rows["profit"]["baseline"] == "25"
    assert rows["profit"]["actual_scope"]["period"] == "2026-09"
    assert rows["profit"]["baseline_scope"]["period"] == "2026-08"
    assert rows["cost"]["amount_change"] == "10"
    assert rows["cost"]["profit_impact"] == "-10"


def test_nonperiod_side_filter_does_not_merge_months():
    data = facts()
    data["rows"] += [{**row, "period": "2026-08"} for row in data["rows"]]
    out = explain_variance(
        data, {"actual_filters": {"ledger": "L1"}, "baseline_filters": {"ledger": "L1"}}
    )
    assert len([row for row in out["rows"] if row["metric"] == "profit"]) == 2


def test_missing_profit_bridge_group_reports_actionable_diagnostic():
    sample = facts()
    sample["rows"] = [row for row in sample["rows"] if row["scenario"] == "actual"]
    out = explain_variance(sample, {})
    issue = next(d for d in out["diagnostics"] if d["code"] == "comparison_group_missing")
    assert issue["missing_side"] == "baseline"
    assert issue["actual_filters"] == {}
    assert issue["baseline_filters"] == {}
    assert issue["suggested_actions"]


def test_profit_variance_rejects_non_object_filters():
    with pytest.raises(FoundryError, match="comparison filters must be objects"):
        explain_variance(facts(), {"actual_filters": ["bad"]})


def test_price_quantity_filters_by_account_and_period_without_cross_period_merge():
    rows = [
        {
            "scenario": "actual",
            "period": "2026-09",
            "account_code": "6001",
            "quantity": "12",
            "price": "11",
            "product": "A",
        },
        {
            "scenario": "budget",
            "period": "2026-09",
            "account_code": "6001",
            "quantity": "10",
            "price": "10",
            "product": "A",
        },
        {
            "scenario": "actual",
            "period": "2026-08",
            "account_code": "6001",
            "quantity": "99",
            "price": "99",
            "product": "A",
        },
        {
            "scenario": "budget",
            "period": "2026-08",
            "account_code": "6001",
            "quantity": "99",
            "price": "99",
            "product": "A",
        },
        {
            "scenario": "actual",
            "period": "2026-09",
            "account_code": "6401",
            "quantity": "99",
            "price": "99",
            "product": "A",
        },
        {
            "scenario": "budget",
            "period": "2026-09",
            "account_code": "6401",
            "quantity": "99",
            "price": "99",
            "product": "A",
        },
    ]

    explicit = price_quantity_bridge(
        rows,
        {
            "actual_filters": {"period": "2026-09", "account_code": ["6001"]},
            "baseline_filters": {"period": "2026-09", "account_code": ["6001"]},
        },
    )
    unfiltered = price_quantity_bridge(rows[:4], {})

    assert explicit["rows"][0]["total_variance"] == "32"
    assert "period" not in explicit["columns"]
    assert {row["period"] for row in unfiltered["rows"]} == {"2026-08", "2026-09"}


def test_profit_bridge_rejects_account_dimension_that_splits_the_equation():
    with pytest.raises(FoundryError, match='management_account'):
        explain_variance(facts(), {'dimensions': ['management_account']})


def test_a_declared_amount_that_disagrees_with_quantity_times_price_is_named() -> None:
    """The books said 409,500 and q×p said 360, and nothing said so.

    The decomposition still runs on quantity and price, because that is what a
    price/volume bridge is. What changed is that the disagreement is reported
    rather than resolved silently in favour of the drivers.
    """
    from foundry.finance_variance import price_quantity_bridge

    rows = [
        {"scenario": "budget", "product": "住宅物管", "quantity": "100",
         "price": "3", "amount": "300", "period": "2026-08"},
        {"scenario": "actual", "product": "住宅物管", "quantity": "90",
         "price": "4", "amount": "409500", "period": "2026-08"},
    ]
    out = price_quantity_bridge(rows, {"dimensions": ["product"]})
    assert out["rows"][0]["actual"] == "360"
    mismatch = next(
        d for d in out["diagnostics"] if d["code"] == "price_quantity_amount_mismatch"
    )
    assert mismatch["side"] == "actual"
    assert mismatch["declared"] == "409500"
    assert mismatch["computed"] == "360"
    # The baseline row agrees, so only one side is reported.
    assert len([d for d in out["diagnostics"]
                if d["code"] == "price_quantity_amount_mismatch"]) == 1


def test_rows_that_state_no_amount_raise_no_mismatch() -> None:
    from foundry.finance_variance import price_quantity_bridge

    rows = [
        {"scenario": "budget", "product": "住宅物管", "quantity": "100", "price": "3"},
        {"scenario": "actual", "product": "住宅物管", "quantity": "90", "price": "4"},
    ]
    out = price_quantity_bridge(rows, {"dimensions": ["product"]})
    assert not [d for d in out["diagnostics"]
                if d["code"] == "price_quantity_amount_mismatch"]
