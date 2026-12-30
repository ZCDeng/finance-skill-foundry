"""Positioning counts require source evidence and explicit failure/unavailable states."""
import json
import re

import pytest

from tools import verify_positioning as verify


def test_missing_input_is_never_a_zero(tmp_path):
    result = verify.measure(lambda: (tmp_path / "missing.json").read_text())
    assert result["status"] == "missing_input" and "missing.json" in result["reason"]
    assert "detected" not in result


def test_evaluation_error_is_never_a_zero():
    result = verify.measure(lambda: verify.score_report({}, []))
    assert result["status"] == "failed" and "did not extract" in result["reason"]
    assert "detected" not in result


def test_late_measurement_is_discarded(monkeypatch):
    ticks = iter([10.0, 14.0])
    monkeypatch.setattr(verify.time, "monotonic", lambda: next(ticks))
    result = verify.measure(lambda: {"detected": 5}, seconds=3)
    assert result["status"] == "timeout" and result["elapsed_s"] == 4
    assert "detected" not in result


def test_exhausted_budget_never_starts_another_task():
    result = verify.measure(lambda: pytest.fail("operation should not run"), seconds=0)
    assert result["status"] == "timeout"


def test_disabled_live_checks_both_suites_but_reports_no_score(monkeypatch):
    monkeypatch.delenv("FOUNDRY_EVAL_MODEL_CONFIG", raising=False)
    result = verify.quality(verify.ROOT, None, None, 0)
    assert result["status"] == "unavailable"
    assert result["validated"] == {"main": 30, "holdout": 8}
    assert "passed" not in result and "targets_met" not in result


def test_reporting_missing_fixture_preserves_independent_results(tmp_path, monkeypatch):
    monkeypatch.setattr(verify, "august", lambda _: pytest.fail("missing pack cannot be imported"))
    data = verify.run(tmp_path, tmp_path / "var")
    assert data["inputs"]["status"] == "missing_input"
    assert len(data["metrics"]) == 6
    assert data["metrics"]["first_draft"]["status"] == "missing_input"
    assert data["metrics"]["september"]["status"] == "blocked"
    assert data["metrics"]["quality"]["status"] == "missing_input"


def _review_items(fixture):
    items = []
    for row in fixture["paragraphs"]:
        value, = re.findall(r"\d+", row["text"])
        items.append({"excerpt": row["text"], "value": value,
                      "status": "mismatch" if int(value) != row["expected"] else "match",
                      "compared_value": str(row["expected"]),
                      "candidates": [{"sheet": fixture["sheet"], "range": row["cell"], "value": row["expected"]}]})
    return items


def test_external_review_requires_error_and_exact_counterpart():
    fixture = json.loads(verify.REPORT.read_text(encoding="utf-8"))
    items = _review_items(fixture)
    perfect = verify.score_report(fixture, items)
    assert perfect["detected"] == 5 and not perfect["control_alerts"]
    items[0]["status"] = "needs_review"
    items[1]["candidates"][0]["range"] = "C8"
    items[2]["compared_value"] = "1"
    items[3]["status"] = "match"
    items[-1]["status"] = "mismatch"
    result = verify.score_report(fixture, items)
    assert result["detected"] == 1 and result["pending"] == ["B7"]
    assert result["confirmed_cells"] == ["B13"] and result["control_alerts"] == ["B18"]


def test_ambiguous_alerts_are_never_added_twice():
    fixture = json.loads(verify.REPORT.read_text(encoding="utf-8"))
    items = _review_items(fixture)
    with pytest.raises(ValueError, match="ambiguous"):
        verify.score_report(fixture, [*items, items[0]])


def test_billing_checks_returned_row_addresses_and_all_four_distinct_parking_spaces():
    parking = {"L1": "A", "L2": "B", "L3": "C", "L4": "D", "L5": "A"}
    truth = {verify.ADVANCE: {"R1"}, verify.ARREARS: {"R2"}, verify.PARKING: set(parking)}
    findings = {"labels": [{"code": verify.ADVANCE, "rows": 1, "lines": ["R1"]},
                           {"code": verify.ARREARS, "rows": 1, "lines": ["R2"]}],
                "quality": [{"code": verify.PARKING, "rows": 5, "lines": ["L1", "L2", "L3", "L4"]}]}
    assert verify.score_billing(findings, truth, parking)["detected"] == 3
    findings["quality"][0]["lines"][-1] = "L5"
    findings["labels"][0]["lines"] = ["R2"]
    findings["labels"][1]["rows"] = 2
    assert verify.score_billing(findings, truth, parking)["detected"] == 0


def test_quality_requires_both_suites_across_the_same_three_rounds():
    row = {"status": "measured", "fingerprint": "test", "scoring_contract": "r3", "targets_met": True,
           "main": {"attempted": 30, "passed": 27}, "holdout": {"attempted": 8, "passed": 7}}
    assert verify.quality_streak([row] * 2)["status"] == "incomplete"
    assert verify.quality_streak([row] * 3)["status"] == "passed"
    for changes, expected in [
        ({"status": "unavailable"}, "incomplete"),
        ({"holdout": {"attempted": 7, "passed": 7}}, "incomplete"),
        ({"fingerprint": "other"}, "incomparable"),
        ({"scoring_contract": "other"}, "incomparable"),
        ({"targets_met": False, "main": {"attempted": 30, "passed": 26}}, "failed"),
        ({"targets_met": False, "holdout": {"attempted": 8, "passed": 6}}, "failed"),
    ]:
        assert verify.quality_streak([row, {**row, **changes}, row])["status"] == expected
