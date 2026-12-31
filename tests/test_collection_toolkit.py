from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from foundry import billing_quality, collection_budget, collection_toolkit, data_issues, property_stress
from foundry.billing_detail import BillingDetailStore
from foundry.collection_effort import allocate
from foundry.collection_variance import split
from foundry.data_templates import build_template
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.owner_aging import OwnerAging
from foundry.prepayment_health import signals
from foundry.roll_rates import summarize
from foundry.task import TaskStore
from foundry.web.app import create_app
from web_helpers import client, create


@pytest.fixture
def setup(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="压力测试", period="2026-08")
    store = BillingDetailStore(task, actor="manager")

    def add(kind, lines):
        path = tmp_path / (kind + ".csv")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        return store.confirm(store.add(kind, [path], name=kind)["id"])

    add(
        "property",
        [
            "房产编号,项目,产权归属,房产类型,城市公司,空间状态",
            "P1,甲,业主,住宅,广州,自住",
            "P2,乙,地产,住宅,天津,空置",
        ],
    )
    add(
        "receivable",
        [
            "应收单号,房产编号,项目,客户性质,收费项目,账期,应收净额,到期日,计费面积,单价,单据状态",
            "A,P1,甲,个人,物业费,2025-01,100,2025-01-31,100,1,正常",
            "B,P2,乙,个人,物业费,2026-08,400,2026-08-31,100,4,正常",
            "C,P2,乙,个人,物业费,2027-03,60,2027-03-31,60,1,正常",
            "D,P1,甲,个人,停车,2026-08,250,,,,正常",
        ],
    )
    add(
        "receipt",
        [
            "收款单号,应收单号,收款日期,收款金额,款项性质,收款方式",
            "1,B,2026-07-05,50,预收,现金",
            "2,B,2026-08-04,250,当期,微信",
            "3,A,2026-08-03,40,清欠,现金",
            "4,C,2026-08-01,80,当期,现金",
            "4,C,2026-08-10,-10,退款,现金",
            "6,C,2026-08-15,30,押金,现金",
            "7,Z,2026-08-05,5,未知,现金",
        ],
    )
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}})
    return task, store, add


def test_history_changes_and_problem_sources(setup, tmp_path):
    task, store, add = setup
    result = billing_quality.quality(task, {})
    assert "2025-02" in result["missing"] and "2025" in result["unpaid_years"]
    counts = {r["rule"]: r["count"] for r in result["checks"]}
    assert counts["重复收款单号"] == 2 and counts["到期日缺失"] == 1 and counts["未归类费项"] == 1
    assert counts["收款无对应账单"] == 1 and counts["收款超过账单"] == 1
    assert result["changes"] == []
    rows = (tmp_path / "receivable.csv").read_text(encoding="utf-8-sig").splitlines()
    rows[1] = rows[1].replace("2025-01-31", "2025-02-01")
    rows[2] = rows[2].replace("2026-08,400", "2026-07,400")
    add("receivable", rows)
    change = billing_quality.quality(task, {})["changes"]
    assert [r["bill_id"] for r in change] == ["A", "B"]
    assert any(i["source"] == "W23" for i in data_issues.list_issues(task))
    assert not data_issues.list_issues(task, role="viewer")
    assert not list(task.root.glob(".billing-spill-*"))


def test_unambiguous_composite_only_is_estimated(setup):
    task, store, add = setup
    m = add(
        "receipt",
        [
            "房产编号,对应账期,收费项目,收款日期,收款金额",
            "P2,2026-08,物业费,2026-08-31,60",
            "P9,2026-08,物业费,2026-08-31,80",
        ],
    )
    assert not m["missing"]
    run = store.collection_run({**{r["kind"]: r["id"] for r in store.list()}, "as_of": "2026-08-31"})
    assert run["result"]["estimate"] and run["result"]["figures"]["collected"] == "60.00"
    assert any(q["code"] == "receipts_without_bill" for q in run["result"]["quality"])


def test_advance_bridge_threshold_manager_and_deposit(setup):
    task, _, _ = setup
    s = FinanceStore(task, actor="assistant")
    proposal = s.prepayment_threshold_propose(
        {"values": {"住宅": {"pdr_yellow": 0.2, "pdr_red": 0.4, "pcm_yellow": 1, "pcm_red": 3}}}
    )
    v = s.prepayment_run({})["result"]
    assert v["threshold_version"] is None and all(g["signal"] is None for g in v["groups"])
    row = v["current"]
    assert D(row["advance"]) == 70 and D(row["label_pdr"]) == 0
    assert (
        D(row["cash"]) - D(row["advance"]) - D(row["arrears"]) - D(row["unmatched"]) + D(row["released"])
        == D(row["net_paid"])
        == 300
    )
    assert D(row["cash"]) == 365
    with pytest.raises(FoundryError):
        s.prepayment_threshold_confirm(proposal)
    FinanceStore(task, actor="manager").prepayment_threshold_confirm(proposal)
    assert s.prepayment_run({})["result"]["threshold_version"] == 1
    series = [dict(rate=D(".9"), pdr=D(".1"), pcm=0) for _ in range(12)] + [
        dict(rate=D(".7"), pdr=D(".9"), pcm=0) for _ in range(2)
    ]
    signals(series, proposal["values"]["住宅"])
    assert not series[-2]["warning"] and series[-1]["warning"]


def test_ledger_tolerance_and_split():
    values = dict(
        opening=100, accrued=50, paid=20, waivers=10, written_off=5, transferred=2, other=-1, closing=111
    )
    assert not billing_quality.reconcile(values, 0)["ok"] and billing_quality.reconcile(values, 1)["ok"]
    result = split(900, 675, 1000, 800)
    assert (result["volume"], result["rate"], result["difference"]) == (-80, -45, -125)
    assert split(900, 675, target=".8")["volume"] is None
    assert split(900, 675, 0, 0)["rate"] is None
    thirds = split(100, 40, 3, 1)
    assert thirds["volume"] + thirds["rate"] == 39


def test_budget_proposals_only_manager_reuse_and_skip(setup, tmp_path):
    task, _, _ = setup
    example = next((Path(__file__).parents[1] / "foundry/resources/demo_pack").glob("*预算*合同*.xlsx"))
    result = data_issues.import_workbook(task, example)["collection_budget"]
    assert result["mapping"]["收缴率目标"] == 1 and "只算率差" in result["message"]
    with pytest.raises(FoundryError):
        collection_budget.confirm(task, "confirm", "assistant")
    collection_budget.confirm(task, "skip", "manager")
    assert collection_budget.summary(task)["skipped"]
    book = build_template("T4")
    book["收缴预算"].append(["广州", "甲", "住宅", "预算应收", *([None] * 12), 100])
    path = tmp_path / "预算.xlsx"
    book.save(path)
    data_issues.import_workbook(task, path)
    collection_budget.confirm(task, "confirm", "manager")
    assert data_issues.import_workbook(task, path)["collection_budget"]["confirmed"]
    assert (
        "不向月份"
        in FinanceStore(task).collection_variance_run({"comparison": "budget"})["result"]["details"][0][
            "reason"
        ]
    )


def test_scenarios_and_zero_shock():
    base = dict(
        as_of="2026-08-31",
        related=D(1200),
        monthly_due=D(100),
        monthly_paid=D(80),
        area=D(50),
        advance=D(200),
        new_advance=D(100),
        arrears=D(500),
        revenue=D(1000),
        gross=D(300),
        provision=D(50),
        break_even=D(100),
    )
    for scenario in property_stress.SCENARIOS:
        spec = dict(
            scenario=scenario,
            rate="0",
            months=0,
            area=0,
            days=0,
            start="2028-01",
            counterparty="地产",
            project="甲",
        )
        v = property_stress.calculate(base, spec)
        assert v["baseline"] == v["result"] and v["scenario"]
        with pytest.raises(FoundryError):
            property_stress.calculate(base, {"scenario": scenario})
    default = property_stress.calculate(
        base, dict(scenario="开发商集中违约", counterparty="地产", rate=1, months=12)
    )
    assert default["cash_change"] == -300 and default["loss_change"] == 1200


def test_migration_threshold_and_separate_parties():
    data = [
        dict(month=date(2024, m, 1), party=group, band=band, amount=D(100), remained=D(left))
        for group, band, left, n in [("owner", 0, 50, 12), ("related", 0, 100, 12), ("institution", 3, 80, 3)]
        for m in range(1, n + 1)
    ]
    out = {r["party"]: r for r in summarize(data)}
    assert out["owner"]["proposal"] == D(".5") and out["related"]["proposal"] == 1
    assert out["institution"]["proposal"] is None and out["institution"]["periods"] == 3


def test_effort_incremental_no_double_count():
    balance = {"未满1年": 10000, "1–2年": 10000}
    options = [
        dict(band="未满1年", stage="电话催收", cost=100, rate=".2"),
        dict(band="未满1年", stage="上门", cost=200, rate=".3"),
        dict(band="1–2年", stage="上门", cost=100, rate=".15"),
    ]
    assert allocate(0, balance, options)["spend"] == 0
    picked = allocate(200, balance, options)
    assert picked["net"] == 3300 and picked["spend"] == 200
    assert allocate(200, balance, list(reversed(options))) == picked
    assert allocate(9999, balance, options)["spend"] <= 300
    assert not allocate(10, balance, [{**options[0], "rate": 0}])["allocation"]
    with pytest.raises(FoundryError):
        allocate(200, balance, [{**options[0], "rate": None}])


def test_web_template_and_tool_permissions(tmp_path):
    c = client(tmp_path)
    task_id = create(c)
    prefix = f"/api/tasks/{task_id}"
    assert c.get(prefix + "/import-templates/T1").content.startswith(b"PK")
    assert c.get(prefix + "/import-templates/T3").content.startswith(b"PK")
    body = c.get(prefix + "/import-templates/T3").content
    report = c.post(prefix + "/import-templates", files={"file": ("公司台账.xlsx", body)})
    assert report.status_code == 200, report.text
    issue = c.get(prefix + "/data-issues").json()["issues"][0]
    assert (
        c.post(prefix + "/data-issues/" + issue["id"], json={"action": "accept", "value": "  "}).status_code
        == 422
    )
    assert (
        c.post(prefix + "/data-issues/" + issue["id"], json={"action": "accept", "value": "示例"}).status_code
        == 200
    )
    assert c.get(prefix + "/data-issues/export").content.startswith(b"PK")
    for tool in collection_toolkit.TOOLS:
        assert c.get(prefix + "/collection/" + tool).status_code == 200
    assert c.post(prefix + "/collection/gap", json={}).status_code == 409
    assert c.post(prefix + "/collection/quality", json={}).status_code == 422
    assert (
        c.post("/api/files", files={"file": ("敏感.csv", "房产编号,业主姓名\nP,某人".encode())}).status_code
        == 422
    )
    assert not list(tmp_path.rglob("敏感.csv"))
    no_token = TestClient(create_app(tmp_path))
    no_token.get("/api/session")
    assert no_token.post(prefix + "/collection/quality", json={}).status_code == 403


def test_60_month_history_and_matching_ending(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="还原", period="2026-12")
    store = BillingDetailStore(task, actor="manager")
    months = [f"{y}-{m:02}" for y in range(2022, 2027) for m in range(1, 13)]
    for kind, lines in [
        (
            "receivable",
            ["应收单号,房产编号,客户性质,收费项目,账期,应收净额,到期日"]
            + [f"{i},P,个人,物业费,{m},10,{m}-01" for i, m in enumerate(months)],
        ),
        (
            "receipt",
            ["收款单号,应收单号,收款日期,收款金额"]
            + [f"{i},{i},{m}-01,10" for i, m in enumerate(months) if i % 12 == 0],
        ),
    ]:
        path = tmp_path / (kind + ".csv")
        path.write_text("\n".join(lines))
        store.confirm(store.add(kind, [path], name=kind)["id"])
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}})
    result = FinanceStore(task).roll_rate_run({})["result"]
    assert D(result["months"][-1]["balance"]) == 550
    assert result["estimate"] and result["coverage_months"] == 60
    # The first month was paid in full. It is observed, not a gap in the series.
    assert len(result["months"]) == 60
    assert result["months"][0]["month"] == "2022-01" and D(result["months"][0]["balance"]) == 0
    assert result["backtest"]
    assert max(row["periods"] for row in result["recent"]) == 12


def test_last_year_collections_do_not_change_training_rates():
    from foundry.roll_rates import _backtest
    months = [{"month": f"{year}-{month:02d}"} for year in range(2022, 2027) for month in range(1, 13)]
    data = [dict(month=date.fromisoformat(m["month"] + "-01"), party="owner", band=0,
                 amount=D(100), remained=D(50)) for m in months[:-12]]
    baseline = _backtest(data, months)
    for row in data[36:]:
        row["remained"] = D(20)
    revised = _backtest(data, months)
    assert revised[0]["expected"] == baseline[0]["expected"] == D(50)
    assert revised[0]["actual"] == D(80)


def test_aging_adjustments_and_unallocated_legacy(setup, tmp_path):
    task, _, _ = setup
    book = build_template("T2")
    book["调整明细"].append(["争议", 60, "2026-08-30", "A"])
    book["调整明细"].append(["核销", 100, "2026-08-30", "B"])
    book["旧欠费余额"].append(["甲", 2017, 120, "2026-08-31", "广州", "业主"])
    book["旧欠费余额"].append(["甲", 2016, 70, "2026-08-31", "广州"])
    file = tmp_path / "往来.xlsx"
    book.save(file)
    data_issues.import_workbook(task, file)
    aging = OwnerAging(task, window={"task_id": task.id, "id": "123", "as_of": "2026-08-31", "currency": "CNY"})
    meta = aging.build({})
    adjusted = meta["adjustments"]
    assert sum(D(row["amount"]) for row in adjusted["excluded"]) == 160
    assert D(adjusted["legacy"]) == 120 and D(adjusted["unassigned"]) == 70
    with aging.connection(meta) as db:
        assert db.execute("select balance,bucket from entries where bill_id is null").fetchall() == [
            (120, "更早")
        ]
        assert not db.execute("select * from entries where bill_id in ('A','B')").fetchall()


def test_only_eligible_observations_reach_policy_review(task_for_policy):
    from foundry.roll_rates import submit_proposal

    task = task_for_policy
    record = {
        "id": "version",
        "as_of": "2026-08-31",
        "estimate": True,
        "result": {
            "all": [
                {"party": "owner", "band": "未满1年", "periods": 12, "proposal": "0.01"},
                {"party": "related", "band": "1–2年", "periods": 3, "proposal": None},
            ],
            "developer_share": "0.34",
            "backtest": [],
        },
    }
    proposal = submit_proposal(task, record, period="all", actor="assistant")
    assert proposal["rates"] == {"owner": {"未满1年": "0.01"}}
    assert proposal["status"] == "proposed"
    with pytest.raises(FoundryError, match="补齐"):
        FinanceStore(task, actor="manager").provision_policy_confirm({"id": proposal["id"]})


@pytest.fixture
def task_for_policy(tmp_path):
    return TaskStore(tmp_path / "var").create(title="计提政策", period="2026-08")


def test_stress_uses_real_weekly_schedule_keeps_payments_and_respects_cutoff():
    from datetime import timedelta
    start = date(2026, 9, 1)
    rows = [{"week_start": (start + timedelta(weeks=n)).isoformat(),
             "week_end": (start + timedelta(weeks=n, days=6)).isoformat(),
             "receipts": str(10 if n == 0 else 20), "closing_cash": "9"} for n in range(13)]
    forecast = {"id": "prior", "result": {"rows": rows, "evidence": {
        "actual_cutoff": "2026-08-31", "horizon_start": "2026-09-01",
        "scope": {"unit": "元", "currency": "CNY"}}}}
    result = property_stress.weekly_projection({"cash_change":D(-15), "method":""}, forecast,
                                                {"days":14}, "2026-08-31")
    assert [row["adjusted"] for row in result["weekly"][:3]] == [D(5), D(10), D(20)]
    assert result["weekly"][-1]["ending_cash"] == -6
    assert result["first_shortfall"] == "2026-09-14"
    assert rows[1]["closing_cash"] == "9"
    with pytest.raises(FoundryError):
        property_stress.weekly_projection({"cash_change":D(-15)},forecast,{},"2026-09-30")


def test_direct_and_allocated_ledgers_match_on_credits_voids_and_deposits(setup, tmp_path):
    task, store, add = setup
    add("receivable", [
        "应收单号,房产编号,项目,客户性质,收费项目,账期,应收原额,减免额,到期日,计费面积,单价,单据状态",
        "A,P1,甲,个人,物业费,2025-01,120,20,2025-01-31,100,1,正常",
        "A,P1,甲,个人,物业费,2025-01,-30,0,2025-01-31,100,1,冲红",
        "A,P1,甲,个人,物业费,2025-01,800,0,2025-01-31,100,1,作废",
        "B,P2,乙,个人,物业费,2026-08,400,0,2026-08-31,100,4,正常",
        "C,P2,乙,个人,物业费,2027-03,60,0,2027-03-31,60,1,正常",
        "D,P1,甲,个人,停车,2026-08,250,0,,,,正常",
        "VOID,P1,甲,个人,停车,2026-08,100,0,,,,作废",
    ])
    book = build_template("T2")
    book["调整明细"].append(["争议", 60, "2026-08-30", "A"])
    source = tmp_path / "争议.xlsx"
    book.save(source)
    data_issues.import_workbook(task, source)

    def read():
        with billing_quality.facts(task, {}) as (db, *_):
            bills = db.execute("""SELECT bill_id,property_id,fee_item,customer_type,period,project,waiver,net,
                related,owner,type,space_status,party,classified,selected,file,line,area,price,due_date,
                paid_before,paid_within,exclusion,excluded_amount,adjustment_line
                FROM bills ORDER BY bill_id""").fetchall()
            receipts = db.execute("""SELECT bill_id,receipt_id,period,project,date,amount,place,method,nature,
                deposit,refund,file,line FROM payments ORDER BY file,line""").fetchall()
            return bills, receipts

    direct = read()
    assert [row[0] for row in direct[0]] == ["A", "B", "C", "D"]
    assert direct[0][0][7] == 70 and direct[0][0][16] == 2
    assert direct[0][0][-3] == "争议"
    # An absent fee excluded by name selects the allocation path without altering the inputs.
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}, "excluded_fee_items": ["无对应费用"]})
    assert read() == direct


def test_new_billing_evidence_requires_a_fresh_quality_run(setup, tmp_path):
    from foundry import governance

    task, _, add = setup
    billing_quality.quality(task, {})

    def check():
        rows = governance.report(task)["groups"]
        return next(g for g in rows if g["rule"] == "到期日缺失")

    assert check()["count"] == 1
    rows = (tmp_path / "receivable.csv").read_text(encoding="utf-8-sig").splitlines()
    add("receivable", rows)
    assert check()["status"] == "需重查"
    billing_quality.quality(task, {})
    assert check()["count"] == 1
