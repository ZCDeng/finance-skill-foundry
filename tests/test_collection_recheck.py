"""Exercise collection remediation through uploads, real DuckDB runs and HTTP signoff."""
import json

import pytest

from foundry.finance_service import FinanceStore
from foundry.period_result import PeriodResultStore
from test_data_governance import base, office, post  # noqa: F401
from test_period_quality import pack
from test_period_results import META, prepare, source

BILLS = "应收单号,房产编号,账期,应收净额,单据状态,收费项目\n"
BILL = "private-B,P1,2026-08,100,正常,物业费\n"
PAYMENTS = "收款单号,应收单号,收款日期,收款金额\n"
PAYMENT = "private-R,private-B,2026-08-05,50\n"
MASTER = "房产编号,城市公司,产权归属\n"
SH = "P1,上海,业主\n"


class Case:
    def __init__(self, task, clients):
        self.task = task
        self.manager = clients["manager"]
        self.analyst = clients["analyst"]
        self.url = f"/api/tasks/{task.id}"
        self.details = {}

    def upload(self, kind, content, *, confirm=True):
        r = self.manager.post(self.url + "/import-templates", data={"kind": kind},
                              files={"file": (kind + ".csv", content.encode())})
        assert r.is_success, r.text
        key = self.details[kind] = r.json()["version"]
        if confirm:
            r = self.manager.post(self.url + "/billing/detail-confirm", json={"detail": key})
            assert r.is_success, r.text
        return key

    def run(self, **options):
        r = self.manager.post(self.url + "/billing/collection-run",
                              json={"as_of": "2026-08-31", **self.details, **options})
        assert r.is_success, r.text
        return r.json()

    def group(self):
        r = self.manager.get(base(self.task) + "/governance")
        assert r.is_success, r.text
        assert "private-" not in r.text and "recheck" not in r.text
        return next(g for g in r.json()["groups"] if (g["rule"], g["table"]) == self.target)

    def assign(self, rule, table="收费明细"):
        self.target = rule, table
        assert post(self.manager, self.task, self.group(), "assign").is_success
        assert post(self.analyst, self.task, self.group(), "submit").is_success

    def blocked(self):
        row = self.group()
        assert post(self.manager, self.task, row, "close").status_code == 409
        assert row["status"] == "需重查" and not row["can_close"] and row["blocker"], row

    def close(self):
        row = self.group()
        assert row["can_close"], row
        assert post(self.manager, self.task, row, "close").is_success
        assert self.group()["status"] == "已核销"


@pytest.fixture
def case(office, tmp_path):  # noqa: F811
    case = Case(*office)
    store = PeriodResultStore(case.task.store.var_root)
    path = source(tmp_path)
    window = store.import_result([path, pack(tmp_path)], **META)
    manager = FinanceStore(case.task, actor="manager")
    sid = next(d["id"] for d in manager.analysis.published_datasets() if d["name"] == path.name)
    proposal = prepare((store, {**window, "snapshot_ids": [sid]}, manager))
    manager.finance_basis_confirm({"id": proposal["id"]})
    return case


def test_receipt_repair_checks_every_key_and_cutoff(case):
    case.upload("receivable", BILLS + BILL)
    rows = [f"R{i},private-B,2026-08-05,10\n" for i in range(12)]
    case.upload("receipt", PAYMENTS + "".join(rows).replace(",10\n", ",bad\n"))
    case.run()
    case.assign("收款字段异常")
    for replacement in ("", rows[0], rows[-1].replace("R11", "other")):
        case.upload("receipt", PAYMENTS + "".join(rows[:-1]) + replacement)
        case.run()
        case.blocked()
    case.upload("receipt", PAYMENTS + "".join(reversed(rows)))
    case.run(as_of="2026-08-30")
    case.blocked()
    case.run()
    case.close()


def test_missing_master_is_not_a_recheck(case):
    case.upload("receivable", BILLS + BILL)
    case.upload("receipt", PAYMENTS + PAYMENT)
    case.upload("property", MASTER + "P2,上海,业主\n")
    case.run()
    case.assign("账单无对应房产")
    case.run(property=None)
    case.blocked()
    case.upload("property", MASTER + "P2,上海,业主\n" + SH)
    case.run()
    case.close()


def test_malformed_bill_cannot_be_dropped_or_voided(case):
    case.upload("receivable", BILLS + BILL.replace("100", "bad"))
    case.upload("receipt", PAYMENTS + PAYMENT)
    case.run()
    case.assign("账单字段异常")
    for row in (BILL.replace("private-B", "other"), BILL.replace("正常", "作废")):
        case.upload("receivable", BILLS + row)
        case.run()
        case.blocked()
    case.upload("receivable", BILLS + BILL)
    case.run()
    case.close()


def test_duplicate_master_keeps_one_original_property(case):
    case.upload("receivable", BILLS + BILL)
    case.upload("receipt", PAYMENTS + PAYMENT)
    case.upload("property", MASTER + SH + SH)
    case.run()
    case.assign("房产编号重复")
    case.upload("property", MASTER + SH.replace("P1", "P3"))
    case.run()
    case.blocked()
    case.upload("property", MASTER + SH)
    case.run()
    case.close()


@pytest.mark.parametrize("rule,original", [
    ("缺少必填列", "收款单号,应收单号,收款日期\nprivate-R,private-B,2026-08-05\n"),
    ("缺少建议列", PAYMENTS + PAYMENT),
    ("示例行", PAYMENTS + PAYMENT + "示例行,,,\n"),
])
def test_detail_header_and_sample_checks_keep_business_rows(case, rule, original):
    case.upload("receipt", original, confirm=False)
    case.assign(rule, "实收明细")
    headers = PAYMENTS.rstrip() + ",收款方式,收费项目\n"
    valid = PAYMENT.rstrip() + ",转账,物业费\n"
    for row in ("", valid.replace("private-R", "other"), valid.replace("50", "")):
        case.upload("receipt", headers + row)
        case.blocked()
    case.upload("receipt", headers + valid)
    case.close()


def test_period_reference_cannot_be_replaced_by_manual_rate_or_other_city(case):
    case.upload("receivable", BILLS + BILL)
    case.upload("receipt", PAYMENTS + PAYMENT)
    case.upload("property", MASTER + SH)
    case.run()
    case.assign("本年收缴率不符")
    case.run(reported={"collection_rate_current": "0.5"})
    case.blocked()
    case.upload("property", MASTER + SH.replace("上海", "北京"))
    case.upload("receipt", PAYMENTS + PAYMENT.replace("50", "78"))
    case.run()
    case.blocked()
    case.upload("property", MASTER + SH)
    case.upload("receipt", PAYMENTS + PAYMENT.replace("50", "83.76"))
    case.run()
    case.close()


def test_unmatched_unnumbered_payments_must_stay_in_scope(case):
    case.upload("receivable", BILLS + BILL)
    header = "应收单号,收款日期,收款金额\n"
    target = "absent,2026-08-10,40\n"
    case.upload("receipt", header + target)
    case.run(excluded_fee_items=["车位费"])
    case.assign("收款无对应账单")
    missing = BILL.replace("private-B", "absent")
    case.upload("receivable", BILLS + BILL + missing.replace("物业费", "车位费"))
    case.run(excluded_fee_items=["车位费"])
    case.blocked()
    case.upload("receivable", BILLS + BILL + missing)
    for replacement in (target.replace("08-10", "09-10"), target.replace("40", "60")):
        case.upload("receipt", header + replacement)
        case.run(excluded_fee_items=["车位费"])
        case.blocked()
    case.upload("receipt", header + target)
    case.run(excluded_fee_items=["车位费"])
    case.close()


def test_status_mapping_and_old_run_are_required(case):
    from foundry.billing_detail import BillingDetailStore

    case.upload("receivable", BILLS + BILL.replace("正常", "作废"))
    case.upload("receipt", PAYMENTS + PAYMENT)
    original = case.run()
    case.assign("作废单")
    case.upload("receivable", BILLS.replace("单据状态", "其他") + BILL)
    case.run()
    case.blocked()
    case.upload("receivable", BILLS + BILL)
    case.run()
    path = BillingDetailStore(case.task).root / "runs" / (original["id"] + ".json")
    data = path.read_bytes()
    path.unlink()
    case.blocked()
    path.write_bytes(data)
    case.close()


def test_rate_scope_cannot_drop_a_bill_or_skip_the_latest_comparison(case):
    extra = BILL.replace("private-B", "private-C")
    case.upload("receivable", BILLS + BILL + extra)
    case.upload("receipt", PAYMENTS + PAYMENT)
    manual = {"collection_rate_current": "0.5"}
    case.run(reported=manual)
    case.assign("本年收缴率不符")
    for hidden in ("", extra.replace("2026-08", "2026-09"), extra.replace("正常", "作废")):
        case.upload("receivable", BILLS + BILL + hidden)
        case.run(reported=manual)
        case.blocked()
    case.upload("receivable", BILLS + BILL + extra)
    case.upload("receipt", PAYMENTS + PAYMENT.replace("50", "100"))
    case.run(reported=manual)
    case.run()
    case.blocked()
    case.run(reported=manual)
    case.close()


def test_legacy_detail_assignment_without_frozen_mapping_needs_recheck(case):
    case.upload("property", "房产编号,项目\nP1,小区\n", confirm=False)
    case.assign("缺少建议列", "房产主数据")
    case.upload("property", MASTER + SH)
    file = case.task.root / "analysis/data_issues/remediation.json"
    cases = json.loads(file.read_bytes())
    event = cases[case.group()["id"]]["events"][0]
    assert len(json.dumps(event.pop("recheck"))) < 512
    file.write_text(json.dumps(cases))
    case.blocked()


def test_mixed_fees_cannot_all_be_excluded_or_change_policy(case):
    line = BILL.replace("物业费", "车位费")
    case.upload("receivable", BILLS + BILL + line)
    case.upload("receipt", PAYMENTS + PAYMENT)
    params = {"excluded_fee_items": ["车位费"]}
    case.run(**params)
    case.assign("账单含多种费项")
    case.run()
    case.blocked()
    case.upload("receivable", BILLS + line + line)
    case.run(**params)
    case.blocked()
    case.upload("receivable", BILLS + BILL + BILL)
    case.run(**params)
    case.close()


def test_unreadable_unnumbered_payment_keeps_the_known_transaction_date(case):
    case.upload("receivable", BILLS + BILL)
    header = "应收单号,收款日期,收款金额\n"
    target = "private-B,2026-08-10,40\n"
    case.upload("receipt", header + target.replace("40", "bad"))
    case.run()
    case.assign("收款字段异常")
    case.upload("receipt", header + target.replace("08-10", "08-20"))
    case.run()
    case.blocked()
    case.upload("receipt", header + target)
    case.run()
    case.close()
