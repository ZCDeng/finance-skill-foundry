"""Full source reconciliation for W23-W25, using imported CSVs and workbooks."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal as D

import pytest
from openpyxl import Workbook

from foundry import (
    collection_budget as budget,
    collection_toolkit as toolkit,
    data_issues,
)
from foundry.billing_detail import BillingDetailStore
from foundry.collection_evidence import resolve
from foundry.data_templates import build_template
from foundry.errors import FoundryError
from foundry.sample_marker import marker_path
from foundry.task import TaskStore
from web_helpers import client


@pytest.fixture
def ledger(tmp_path, request, monkeypatch):
    if getattr(request, "param", None) == "shards":
        monkeypatch.setenv("FOUNDRY_BLOB_ROOT", str(tmp_path / "objects"))
    task = TaskStore(tmp_path / "var").create(title="账单", period="2026-08")
    store = BillingDetailStore(task, actor="manager")

    def add(kind, lines):
        path = tmp_path / (kind + ".csv")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        store.confirm(store.add(kind, [path], name=kind)["id"])

    add(
        "property",
        [
            "房产编号,项目,城市公司,房产类型",
            "P1,甲,广州,住宅",
            "P2,乙,深圳,商办",
            "P3,丙,天津,住宅",
        ],
    )
    add(
        "receivable",
        [
            "应收单号,房产编号,项目,收费项目,账期,应收净额,单据状态",
            *[f"N{i},P1,甲,物业费,2026-08,5,正常" for i in range(121)],
            "N0,P1,甲,物业费,2026-08,-5,冲红",
            "N1,P1,甲,物业费,2026-08,9,作废",
            "B,P2,乙,物业费,2026-08,300,正常",
            "C,P3,丙,物业费,2026-08,100,正常",
            "F,P1,甲,物业费,2027-02,200,正常",
            "H,P1,甲,物业费,2025-12,180,正常",
            "Y,P2,乙,物业费,2025-08,100,正常",
            "X,P2,乙,物业费,2026-08,30,核销",
            *[f"E{i},P1,甲,物业费,2026-08,12,争议" for i in range(121)],
        ],
    )
    add(
        "receipt",
        [
            "收款单号,应收单号,收款日期,收款金额,款项性质",
            *[f"R{i},N{i},2026-08-01,4,当期" for i in range(1, 121)],
            *[f"F{i},F,2026-08-02,1,当期" for i in range(121)],
            "A,B,2026-07-01,45,预收",
            "B,B,2026-08-12,150,当期",
            "C,C,2026-08-04,50,当期",
            "D,H,2025-12-01,80,当期",
            "E,H,2026-08-04,25,当期",
            "Z,Y,2025-08-04,100,当期",
            "U,UNKNOWN,2026-08-01,12,当期",
            "V,F,2026-08-14,50,押金",
            "W,F,2026-08-14,-5,退款",
        ],
    )
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}})
    if getattr(request, "param", None) == "shards":
        assert all(m["shards"] for m in store.list())
    return task


def collect(task, record, index, part=""):
    found = []
    page = 0
    while True:
        page += 1
        info = toolkit.drill(
            task,
            record["tool"],
            record["id"],
            index,
            part=part,
            page=page,
            page_size=50,
        )
        if not info["total"]:
            return []
        assert info["rows"] and len(info["rows"]) <= 50
        found.extend(info["rows"])
        if len(found) >= info["total"]:
            break
    assert len({(r["file"], r["line"]) for r in found}) == len(found) == info["total"]
    return found


@pytest.mark.parametrize("ledger", ["single", "shards"], indirect=True)
def test_exclusion_by_reason_and_task_bound_paging(ledger, tmp_path):
    book = build_template("T2")
    book["调整明细"].append(["转出", 11, "2026-08-02", "N1"])
    book["调整明细"].append(["争议", 1, "2026-08-03", "N1"])
    save(ledger, book, tmp_path / "调整.xlsx")
    run = toolkit.execute(ledger, "quality", {}, actor="assistant")
    for index, summary in enumerate(run["result"]["exclusions"]):
        rows = collect(ledger, run, index)
        assert len(rows) == summary["count"]
        assert sum(D(r["amount"]) for r in rows) == D(summary["amount"])
        assert all(r["exclusion"] == summary["exclusion"] and r["original"][0] == r["bill_id"] for r in rows)
    ref = dict(kind="collection_toolkit", tool="quality", runId=run["id"], index=0, part="amount")
    evidence = resolve(ledger, ref)["evidence"]
    assert evidence["source"]["total"] == evidence["row"]["count"] == 122
    assert len(evidence["source"]["sample"]) == 3
    assert {x["exclusion"]: x["count"] for x in run["result"]["exclusions"]} == {
        "核销": 1,
        "争议": 122,
        "转出": 1,
    }
    c = client(ledger.store.var_root)
    path = f"/api/tasks/{ledger.id}/collection/quality/drill"
    args = dict(run_id=run["id"], index=0, page=3, page_size=50)
    res = c.get(path, params=args)
    assert res.status_code == 200 and res.json()["total"] == 122
    for invalid in (
        dict(page=0),
        dict(index=-1),
        dict(index=3),
        dict(page_size=201),
        dict(run_id="../x"),
    ):
        assert c.get(path, params={**args, **invalid}).status_code == 422
    other = ledger.store.create(title="其他任务", period="2026-08")
    assert c.get(path.replace(ledger.id, other.id), params=args).status_code == 422


@pytest.mark.parametrize("ledger", ["single", "shards"], indirect=True)
def test_every_bridge_and_group_reconciles_to_receipts(ledger):
    run = toolkit.execute(ledger, "advance", {}, actor="manager")
    result = run["result"]
    assert D(result["current"]["advance"]) == 116
    for index, summary in enumerate([result["current"], *result["groups"]]):
        if index and summary["segment"] not in ("广州", "甲", "住宅", "商办"):
            continue
        for part in ("cash", "advance", "arrears", "unmatched", "released", "net_paid"):
            rows = collect(ledger, run, index, part)
            assert sum(D(r["cash"]) for r in rows) == D(summary[part])
            assert all(r["receipt_id"] == r["original"][0] and r["receipt_id"] != "V" for r in rows)
            if index:
                field = {"业态": "kind", "项目": "project", "城市公司": "city"}[summary["level"]]
                assert all(r[field] == summary["segment"] for r in rows)
    with pytest.raises(FoundryError):
        collect(ledger, run, 0, "bad")


def save(task, book, path):
    book.save(path)
    return data_issues.import_workbook(task, path)["collection_budget"]


@pytest.mark.parametrize("ledger", ["single", "shards"], indirect=True)
def test_regions_and_stages_drill_matches_money_after_reimport(ledger, tmp_path):
    book = Workbook()
    book.active.append(["区域", "预算应收", "预算已收", "历史欠费预算应收", "历史欠费预算已收"])
    book.active.append(["华南", 1000, 800, 200, 60])
    book.active.append(["华北", 100, 70, None, None])
    ws = book.create_sheet("区域对应")
    ws.append(["城市公司", "区域"])
    ws.append(["广州", "华南"])
    ws.append(["深圳", "华南"])
    ws.append(["天津", "华北"])
    path = tmp_path / "区域预算.xlsx"
    save(ledger, book, path)
    budget.confirm(ledger, "confirm", "manager")
    run = toolkit.execute(ledger, "gap", {"comparison": "budget", "as_of": "2026-12-31"}, actor="manager")
    details = run["result"]["details"]
    southern = [r for r in details if r["project"] == "华南"]
    assert [(D(r["due"]), D(r["paid"]), D(r["volume"]), D(r["rate"])) for r in southern] == [
        (900, 675, -80, -45),
        (100, 25, -30, -5),
    ]
    ws["B3"] = "华北"
    save(ledger, book, path)
    other = toolkit.execute(ledger, "gap", {"comparison": "budget", "as_of": "2026-12-31"}, actor="manager")
    assert D(other["result"]["details"][0]["due"]) == 600
    for i, summary in enumerate(details):
        rows = collect(ledger, run, i)
        assert sum(D(r["due"] or 0) for r in rows) == D(summary["due"])
        assert sum(D(r["paid"] or 0) for r in rows) == D(summary["paid"])
        assert all(r["status"] != "作废" and r["bill_id"] == r["original"][0] for r in rows)
        if summary["project"] == "华南" and summary["stage"] == "当期":
            assert len(rows) == 123 and [r["status"] for r in rows if r["bill_id"] == "N0"] == [
                "正常",
                "冲红",
            ]
            assert {r["project"] for r in rows} == {"甲", "乙"}


def test_t4_ytd_stage_target_and_uncovered_history(ledger, tmp_path):
    book = build_template("T4")
    ws = book["收缴预算"]
    ws.cell(4, 18, "阶段")
    ws.append(["广州", "甲", "住宅", "预算应收", *([100] * 12), 1200, "当期"])
    ws.append(["广州", "甲", "住宅", "预算已收", *([80] * 12), 960, "当期"])
    ws.append(["广州", "甲", "住宅", "收缴率目标", *([0.5] * 12), None, "历史欠费"])
    save(ledger, book, tmp_path / "收缴预算.xlsx")
    budget.confirm(ledger, "confirm", "manager")
    run = toolkit.execute(ledger, "gap", {"comparison": "budget"}, actor="manager")
    rows = run["result"]["details"]
    selected = resolve(ledger, dict(kind="collection_toolkit", tool="gap", runId=run["id"], index=1, part="rate"))
    assert selected["evidence"]["budget_source"]["cells"] == {"收缴率目标": [f"L{ws.max_row}"]}
    assert ws[f"L{ws.max_row}"].value == 0.5
    assert selected["evidence"]["row"]["volume"] is selected["evidence"]["row"]["difference"] is None
    assert "只算率差" in str(selected["warnings"])
    assert D(rows[0]["baseline_due"]) == 800 and D(rows[0]["difference"]) == -160
    assert D(rows[1]["rate"]) == -25 and rows[1]["volume"] is None
    assert "未匹配" in rows[2]["reason"]


def test_manual_map_reuse_skip_year_and_isolation(ledger, tmp_path):
    book = Workbook()
    book.active.append(["辖区", "目标比例"])
    book.active.append(["广州", 0.81])
    path = tmp_path / "BUD.xlsx"
    orig = save(ledger, book, path)
    spec = dict(
        dataset_id=orig["dataset_id"],
        sheet="Sheet",
        header=1,
        mapping={"城市公司": "A", "收缴率目标": "B"},
    )
    assert orig["kind"] == "absent"
    with pytest.raises(FoundryError):
        budget.confirm(ledger, "map", "assistant", spec=spec)
    preview = budget.confirm(ledger, "map", "manager", spec=spec)
    assert preview["count"] == 1 and not preview["confirmed"]
    with pytest.raises(FoundryError):
        budget.confirm(ledger, "confirm", "manager", spec=spec)
    budget.confirm(ledger, "confirm", "manager", spec={**spec, "key": preview["key"]})
    book.active["B2"] = 0.7
    sept = ledger.store.create(title="9月", period="2026-09")
    assert save(sept, book, path)["reused"]
    assert budget.comparison(sept, "2026-12-31")[0][0]["收缴率目标"] == D(".7")
    sample = ledger.store.create(title="练习", period="2026-09")
    marker_path(sample).write_text('{"sample":true}')
    assert not save(sample, book, path)["confirmed"]
    budget.confirm(sept, "skip", "manager")
    oct_task = ledger.store.create(title="10月", period="2026-10")
    assert save(oct_task, book, path)["skipped"]
    with pytest.raises(FoundryError):
        budget.comparison(oct_task, "2026-12-31")
    book.active["B1"] = "不同口径"
    other = ledger.store.create(title="新年度", period="2027-01")
    result = save(other, book, path)
    assert not result["skipped"] and not result["confirmed"] and result["message"]


def test_manager_can_bind_a_region_without_geography_and_reuse_next_month(ledger, tmp_path):
    book = Workbook()
    ws = book.active
    ws.title = "收缴预算"
    ws.append(["区域", "收缴率目标"])
    ws.append(["南区", 0.8])
    ws.append([])
    ws.append(["北区", 0.7])
    path = tmp_path / "BUD.xlsx"
    proposal = save(ledger, book, path)
    assert proposal["count"] == 2 and set(proposal["cities"]) == {"广州", "深圳", "天津"}
    data = dict(dataset_id=proposal["dataset_id"], key=proposal["key"])
    with pytest.raises(FoundryError):
        budget.confirm(ledger, "confirm", "manager", spec={**data, "regions": {"广州": "无此区域"}})
    budget.confirm(
        ledger,
        "confirm",
        "manager",
        spec={**data, "regions": {"广州": "南区", "深圳": "南区", "天津": "北区"}},
    )
    result = toolkit.execute(ledger, "gap", {"comparison": "budget", "as_of": "2026-12-31"}, actor="manager")
    rows = result["result"]["details"]
    assert rows[0]["project"] == "南区" and D(rows[0]["rate"]) == -45 and rows[0]["volume"] is None
    assert rows[1]["stage"] == "历史欠费" and "未提供历史欠费预算" in rows[1]["reason"]
    sept = ledger.store.create(title="9月", period="2026-09")
    next_month = save(sept, book, path)
    assert next_month["confirmed"] and next_month["regions"]["广州"] == "南区"
    budget.confirm(sept, "skip", "manager")
    new_year = ledger.store.create(title="新年", period="2027-01")
    fresh = save(new_year, book, path)
    assert not fresh["confirmed"] and not fresh["skipped"]


def test_last_period_using_original_bill_lines_and_excluded_fees(ledger):
    store = BillingDetailStore(ledger, actor="manager")
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}, "excluded_fee_items": ["水费"]})
    run = toolkit.execute(ledger, "gap", {"comparison": "previous"}, actor="manager")
    i, row = next(
        (i, r)
        for i, r in enumerate(run["result"]["details"])
        if r["stage"] == "当期" and r["project"] == "甲"
    )
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}, "excluded_fee_items": ["物业费"]})
    lines = collect(ledger, run, i)
    assert sum(D(r["due"] or 0) for r in lines) == D(row["due"]) == 600
    assert sum(D(r["paid"] or 0) for r in lines) == D(row["paid"]) == 480


def test_different_budget_grains_for_each_stage(ledger, tmp_path):
    book = Workbook()
    ws = book.active
    ws.append(["区域", "项目", "阶段", "预算应收", "预算已收"])
    ws.append(["华南", None, "当期", 1000, 800])
    ws.append([None, "甲", "历史欠费", 200, 60])
    area = book.create_sheet("区域对照")
    area.append(["区域", "城市公司"])
    area.append(["华南", "广州"])
    area.append(["华南", "深圳"])
    save(ledger, book, tmp_path / "阶段预算.xlsx")
    budget.confirm(ledger, "confirm", "manager")
    result = toolkit.execute(ledger, "gap", {"comparison": "budget", "as_of": "2026-12-31"}, actor="manager")[
        "result"
    ]
    assert [(x["stage"], D(x["difference"])) for x in result["totals"]] == [("当期", -125), ("历史欠费", -35)]
    assert [r["level"] for r in result["details"][:2]] == ["区域", "项目"]


def test_skipped_month_cannot_trigger_an_advance_notification():
    from foundry.prepayment_health import signals

    series = [dict(month=f"2025-{m:02}", rate=D(".95"), pdr=D(".2"), pcm=0) for m in range(1, 13)]
    series.extend(dict(month=f"2026-{m:02}", rate=D(".7"), pdr=D(".9"), pcm=0) for m in (1, 3))
    signals(series, {"pdr_red": 0.8, "pdr_yellow": 0.6, "pcm_red": 5, "pcm_yellow": 2})
    assert series[-1]["signal"] == "红" and not series[-1]["warning"]


def test_budget_mapping_page_is_version_bound(ledger, tmp_path):
    book = Workbook()
    ws = book.active
    ws.append(["项目", "收缴率目标", "未映射的备注"])
    for n in range(53):
        ws.append([f"项目{n}", 0.9, "不进入映射预览"])
    record = save(ledger, book, tmp_path / "BUD.xlsx")
    c = client(ledger.store.var_root)
    url = f"/api/tasks/{ledger.id}/import-templates/collection-budget"
    ref = {"dataset_id": record["dataset_id"], "key": record["key"]}
    response = c.get(url + "/rows", params={**ref, "page": 2})
    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 53 and len(page["rows"]) == 3 and page["rows"][-1] == [54, "项目52", "0.9"]
    assert c.post(url, json={**ref, "action": "confirm"}).json()["confirmed"]
    ws["A2"] = "改名"
    save(ledger, book, tmp_path / "BUD.xlsx")
    assert c.get(url + "/rows", params=ref).status_code == 422
    assert c.post(url, json={**ref, "action": "confirm"}).status_code == 422


@pytest.mark.parametrize("ledger", ["shards"], indirect=True)
def test_concurrent_drill_pages_use_independent_catalogs(ledger):
    run = toolkit.execute(ledger, "advance", {}, actor="manager")

    def page(number):
        return toolkit.drill(ledger, "advance", run["id"], 0, part="advance", page=number, page_size=50)

    with ThreadPoolExecutor(max_workers=3) as pool:
        third, first, second, retry = pool.map(page, [3, 1, 2, 2])
    assert retry == second
    rows = first["rows"] + second["rows"] + third["rows"]
    assert len(rows) == first["total"] == len({(r["file_index"], r["line"]) for r in rows})
    assert sum(D(r["cash"]) for r in rows) == D(run["result"]["current"]["advance"])
