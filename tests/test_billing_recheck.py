"""W23 checks must still cover the assigned bills and receipts before sign-off."""

import pytest

from foundry import data_issues
from test_data_governance import base, group, office as office, post
from web_helpers import call


def bill(key, period="2026-08", amount=100, due="2026-08-31", fee="物业费"):
    return f"{key},P1,{fee},{period},{amount},{due}"


class Review:
    def __init__(self, task, clients):
        self.task = task
        self.manager, self.analyst = clients["manager"], clients["analyst"]
        self.url = f"/api/tasks/{task.id}/collection/quality"

    def upload(self, kind, header, lines):
        body = ("\n".join((header, *lines)) + "\n").encode("utf-8-sig")
        file = self.analyst.post("/api/files", files={"file": (kind + ".csv", body, "text/csv")})
        assert file.is_success, file.text
        added = call(self.analyst, "billingAdd", self.task.id, kind, [file.json()["path"]])
        assert added.is_success, added.text
        confirmed = call(self.manager, "billingCall", self.task.id, "detail-confirm", {"detail": added.json()["id"]})
        assert confirmed.is_success, confirmed.text

    def bills(self, *lines):
        self.upload("receivable", "应收单号,房产编号,收费项目,账期,应收净额,到期日", lines)

    def payments(self, *lines, numbered=True):
        header = ("收款单号," if numbered else "") + "应收单号,收款日期,收款金额"
        self.upload("receipt", header, lines)

    def run(self, **params):
        result = self.manager.post(self.url, json=params)
        assert result.is_success, result.text
        return result.json()

    def row(self):
        return group(self.task, self.manager, self.rule)

    def assign(self, rule, **params):
        self.rule = rule
        self.run(**params)
        assert post(self.manager, self.task, self.row(), "assign").is_success
        assert post(self.analyst, self.task, self.row(), "submit").is_success

    def blocked(self, **params):
        self.run(**params)
        row = self.row()
        assert not row["can_close"], row
        assert row["status"] == "需重查" and row["count"] is None and row["blocker"]
        assert post(self.manager, self.task, row, "close").status_code == 409

    def close(self, **params):
        self.run(**params)
        row = self.row()
        assert row["can_close"], row
        assert post(self.manager, self.task, row, "close").is_success


@pytest.fixture
def review(office):
    return Review(*office)


def test_due_date_rechecks_every_bill_even_after_the_locator_sample(review):
    keys = [f"private-bill-{n}" for n in range(12)]
    review.bills(*(bill(k, due="") for k in keys))
    review.payments(f"private-payment,{keys[0]},2026-08-24,10")
    review.assign("到期日缺失")
    fixed = [bill(k) for k in keys]
    review.bills(*fixed[:-1], bill("other"))
    review.blocked()
    review.bills(*fixed[:-1])
    review.blocked()
    review.bills(*reversed(fixed))
    review.blocked(as_of="2026-08-30")
    report = review.manager.get(base(review.task) + "/governance")
    assert "private-" not in report.text and "facts" not in report.text
    review.close()


def test_fee_classification_requires_the_original_bill(review):
    review.run(action="classify", fee_classes={"物业费": "物业费本体"})
    review.bills(bill("A", fee="停车"), bill("B"))
    review.payments("R,B,2026-08-24,10")
    review.assign("未归类费项")
    review.bills(bill("C"), bill("B"))
    review.blocked()
    review.bills(bill("B"), bill("A", fee="停车"))
    review.run(action="classify", fee_classes={"物业费": "物业费本体", "停车": "增值服务"})
    review.close()


def test_renumbering_duplicate_receipts_preserves_each_payment(review):
    review.bills(bill("A"), bill("B"))
    review.payments("R,A,2026-08-18,5", "R,A,2026-08-18,5")
    review.assign("重复收款单号")
    review.payments("A,2026-08-18,5", "A,2026-08-18,5", numbered=False)
    review.blocked()
    review.payments("R,A,2026-08-18,5", ",A,2026-08-18,5")
    review.blocked()
    review.payments("R,A,2026-08-18,5", "S,B,2026-08-18,5")
    review.blocked()
    review.payments("R,A,2026-08-18,5", "S,A,2026-08-18,5")
    review.close()


def test_unmatched_receipt_cannot_disappear_or_move_beyond_cutoff(review):
    review.bills(bill("A"))
    review.payments("R,X,2026-08-22,10", "S,A,2026-08-01,5")
    review.assign("收款无对应账单")
    review.blocked(as_of="2026-08-10")
    review.payments("T,A,2026-08-22,10", "S,A,2026-08-01,5")
    review.blocked()
    review.payments("R,X,2026-09-22,10", "S,A,2026-08-01,5")
    review.blocked()
    review.payments("S,A,2026-08-01,5", "R,A,2026-08-22,10")
    review.close()


def test_overpayment_requires_both_sides_of_the_original_join(review):
    review.bills(bill("A"), bill("B"))
    review.payments("R,A,2026-08-01,90", "S,A,2026-08-02,20")
    review.assign("收款超过账单")
    review.bills(bill("C"), bill("B"))
    review.blocked()
    review.bills(bill("A"), bill("B"))
    review.payments("R,A,2026-08-01,90", "T,B,2026-08-02,20")
    review.blocked()
    review.payments("R,A,2026-08-01,90", "S,A,2026-08-02,10")
    review.close()


def test_advance_still_needs_a_linked_bill_with_a_period(review):
    review.bills(bill("A", "2027-09"), bill("B"))
    review.payments("R,A,2026-08-01,50")
    review.assign("超期预收")
    review.bills(bill("B"))
    review.blocked()
    review.payments("R,B,2026-08-01,50")
    review.blocked()
    review.payments("R,A,2026-08-01,50")
    review.bills(bill("A", "2027-08"), bill("B"))
    review.close()


def test_missing_month_does_not_disappear_by_truncating_the_export(review):
    review.bills(bill("A", "2026-06"), bill("B"))
    review.payments("R,B,2026-08-01,100")
    review.assign("账期缺失")
    review.bills(bill("B"))
    review.blocked()
    review.bills(bill("B"), bill("C", "2026-07"), bill("A", "2026-06"))
    review.close()


def test_unpaid_year_requires_the_original_bills_in_scope(review):
    review.bills(bill("A", "2025-12"), bill("B"))
    review.payments("R,B,2026-08-01,100")
    review.assign("仅有未结账单")
    review.bills(bill("B"))
    review.blocked()
    review.bills(bill("B"), bill("C", "2025-12"))
    review.payments("R,B,2026-08-01,100", "S,C,2026-08-01,100")
    review.blocked()
    review.bills(bill("A", "2025-12"), bill("B"))
    review.payments("R,B,2026-08-01,100", "S,A,2026-08-01,100")
    review.close()


def test_changed_bill_must_return_to_the_original_comparison(review):
    review.bills(bill("A"), bill("B"))
    review.payments("R,B,2026-08-01,100")
    changed = bill("A", "2026-07", 125, "2026-07-31")
    review.bills(changed, bill("B"))
    review.assign("账单被改动")
    review.bills(changed, bill("B"))
    review.blocked()
    review.bills(bill("B"))
    review.blocked()
    review.bills(bill("A"), bill("B"))
    review.close()


def test_ledger_recheck_cannot_skip_or_relax_the_original_tolerance(review):
    review.bills(bill("A"))
    review.payments("R,A,2026-08-01,100")
    ledger = dict(opening=0, accrued=100, paid=90, waivers=0, written_off=0, transferred=0, other=0, closing=9)
    review.assign("总账核对差异", ledger=ledger)
    review.blocked()
    review.run(action="classify", fee_classes={}, ledger_tolerance="2")
    review.blocked(ledger=ledger)
    review.close(ledger={**ledger, "closing": 10})


def test_lost_assignment_facts_cannot_be_replaced_by_an_empty_or_manual_run(review):
    review.bills(bill("A", due=""))
    review.payments("R,A,2026-08-01,100")
    review.assign("到期日缺失")
    task = review.task
    coverage = data_issues._records(task, "W23")[0]["coverage"]
    data_issues.record_issues(task, "W23", "manual", [])
    assert not review.row()["can_close"]
    review.bills(bill("A"))
    facts = task.root / "analysis" / "details" / "toolkit" / (coverage["facts"] + ".duckdb")
    facts.unlink()
    review.blocked()
    assert not facts.exists()


def test_an_unaffected_payment_with_the_same_number_cannot_replace_a_missing_one(review):
    review.bills(bill("A"))
    review.payments("R,X,2026-08-01,50", "R,A,2026-08-01,50")
    review.assign("收款无对应账单")
    review.payments("R,A,2026-08-01,50", "S,A,2026-08-01,50")
    review.blocked()
    review.bills(bill("A"), bill("X"))
    review.payments("R,X,2026-08-01,50", "R,A,2026-08-01,50")
    review.close()


def test_mass_changes_keep_a_bounded_preview_and_recheck_beyond_it(review):
    keys = [f"ref-{n:04d}" for n in range(250)]
    review.bills(*(bill(k) for k in keys))
    review.payments("R,ref-0000,2026-08-01,10")
    review.bills(*(bill(k, amount=105) for k in keys))
    review.assign("账单被改动")
    result = review.manager.get(review.url).json()["last"]["result"]
    assert len(result["changes"]) < len(keys)
    assert result["changes_count"] == len(keys)
    row = review.row()
    assert row["count"] == len(keys) and len(row["issue_ids"]) < len(keys)
    url = review.url + "/drill"
    params = {"run_id": result["id"], "index": 0, "part": "changes", "page": 3, "page_size": 100}
    page = review.manager.get(url, params=params)
    assert page.is_success, page.text
    assert page.json()["total"] == len(keys)
    assert [r["bill_id"] for r in page.json()["rows"]] == keys[200:]
    assert review.manager.get(url, params={**params, "page_size": 1000}).status_code == 422
    review.bills(*(bill(k) for k in keys[:-1]))
    review.bills(*(bill(k) for k in keys[:-1]))
    review.blocked()
    assert review.manager.get(url, params=params).json() == page.json()
    review.bills(*(bill(k) for k in keys))
    review.close()


def test_unchanged_unnumbered_receipt_can_be_resolved_by_adding_the_missing_bill(review):
    review.bills(bill("A"))
    review.upload("receipt", "房产编号,对应账期,收费项目,收款日期,收款金额",
                  ["P1,2026-07,物业费,2026-08-01,10"])
    review.assign("收款无对应账单")
    review.bills(bill("A"), bill("B", "2026-07"))
    review.close()
