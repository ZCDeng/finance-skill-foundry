"""收费汇总: the current year's whitelisted bills, 项目 × 账期, filed as a dataset the manager generates.

Worked by hand from the rows below (as of 2026-08-31, a calendar year; whitelist 住宅/商办物业服务费):
椰林湾 2026-01: B1 100, paid 100 + 20 → 100 collected (never beyond what it owes).
椰林湾 2026-02: B8 80 netted by its red line → 0, and no bill.
椰林湾 2026-08: B2 100 − 10 = 90 and B3 200 → 290 net, 300 gross, 10 relief, 2 bills; 50 collected (R6 lands after).
观澜府 2026-03: B4 300 on P3, the developer's (地产) and kept all the same; 100 collected.
观澜府 2026-05: B12's 物业服务费 line 100 of a 200 bill shared with 公摊水电; 100 paid, half of it against the fee → 50.
Left out: B5 (2025-12, before the year), B9 (2026-09, after the month), B7 (void), B6 公摊水电, B10 车位管理费.
Totals: net 790, gross 800, relief 10, collected 300.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from foundry.analysis import AnalysisStore
from foundry.billing_detail import BillingDetailStore
from foundry.billing_rollup import (
    COLUMNS,
    KIND,
    ROLLUP_VERSION,
    generate_rollup,
    read_rollup_rows,
    registered_rollup,
    rollup_staleness,
    rollups,
    whitelist_hash,
)
from foundry.cli import main
from foundry.errors import FoundryError
from foundry.task import TaskStore

HEADER = "应收单号,房产编号,项目,收费项目,账期,应收原额,减免额,应收净额,单据状态"
RECEIVABLES = [
    "B1,P1,椰林湾,住宅物业服务费,2026-01,100,0,100,正常",
    "B2,P1,椰林湾,住宅物业服务费,2026-08,100,10,90,正常",
    "B3,P2,椰林湾,住宅物业服务费,2026-08,200,0,200,正常",
    "B4,P3,观澜府,商办物业服务费,2026-03,300,0,300,正常",
    "B5,P1,椰林湾,住宅物业服务费,2025-12,50,0,50,正常",
    "B6,P2,椰林湾,公摊水电,2026-08,30,0,30,正常",
    "B7,P2,椰林湾,住宅物业服务费,2026-04,999,0,999,作废",
    "B8,P1,椰林湾,住宅物业服务费,2026-02,80,0,80,正常",
    "B8,P1,椰林湾,住宅物业服务费,2026-02,-80,0,-80,冲红",
    "B9,P3,观澜府,商办物业服务费,2026-09,300,0,300,正常",
    "B10,P4,观澜府,车位管理费,2026-03,40,0,40,正常",
    "B12,P4,观澜府,住宅物业服务费,2026-05,100,0,100,正常",
    "B12,P4,观澜府,公摊水电,2026-05,100,0,100,正常",
]
RECEIPTS = [
    "收款单号,收款日期,应收单号,收款金额",
    "R1,2026-01-15,B1,100",
    "R2,2026-08-20,B2,50",
    "R3,2026-04-01,B4,100",
    "R4,2026-02-01,B5,50",
    "R5,2026-08-10,B6,30",
    "R6,2026-09-05,B3,200",
    "R7,2026-03-01,B1,20",
    "R8,2026-06-01,B12,100",
]
PROPERTIES = ["房产编号,项目,产权归属", "P1,椰林湾,业主", "P2,椰林湾,业主", "P3,观澜府,地产", "P3,别处,业主", "P4,观澜府,业主"]
WHITELIST = ["住宅物业服务费", "商办物业服务费"]
EXPECTED = {
    ("椰林湾", "2026-01"): ("100.00", "100.00", "0.00", 1, "100.00", "0.00"),
    ("椰林湾", "2026-02"): ("0.00", "0.00", "0.00", 0, "0.00", "0.00"),
    ("椰林湾", "2026-08"): ("290.00", "300.00", "10.00", 2, "50.00", "240.00"),
    ("观澜府", "2026-03"): ("300.00", "300.00", "0.00", 1, "100.00", "200.00"),
    ("观澜府", "2026-05"): ("100.00", "100.00", "0.00", 1, "50.00", "50.00"),
}


def _write(path: Path, lines: list[str]) -> Path:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _details(task, folder: Path, receivables: list[str], *, properties: list[str] | None = None) -> tuple[BillingDetailStore, dict]:
    folder.mkdir(parents=True, exist_ok=True)
    manager = BillingDetailStore(task, actor="manager")
    ids = {"receivable": manager.add("receivable", [_write(folder / "应收.csv", receivables)], name="应收明细")["id"],
           "receipt": manager.add("receipt", [_write(folder / "实收.csv", RECEIPTS)], name="实收明细")["id"]}
    if properties is not None:
        ids["property"] = manager.add("property", [_write(folder / "房产.csv", properties)], name="房产主数据")["id"]
    for detail in ids.values():
        manager.confirm(detail)
    return manager, ids


@pytest.fixture
def pack(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="收费汇总")
    manager, ids = _details(task, tmp_path / "files", [HEADER, *RECEIVABLES], properties=PROPERTIES)
    return task, manager, ids


def _spec(ids: dict, **extra) -> dict:
    return {**ids, "as_of": "2026-08-31", "contract_fee_items": WHITELIST, **extra}


def _table(task, dataset_id: str) -> dict:
    return {(row["project"], row["period"]): (str(row["billed_net"]), None if row["billed_gross"] is None else str(row["billed_gross"]),
                                              None if row["relief"] is None else str(row["relief"]), row["bill_count"],
                                              str(row["collected_as_of"]), str(row["uncollected"]))
            for row in read_rollup_rows(task, dataset_id)}


def test_it_sums_the_whitelisted_current_bills_by_project_and_period(pack):
    task, manager, ids = pack
    result = generate_rollup(manager, _spec(ids))
    assert result["reused"] is False
    record, dataset = result["rollup"], result["dataset"]
    assert _table(task, dataset["id"]) == EXPECTED
    assert record["totals"] == {"billed_net": "790.00", "collected_as_of": "300.00", "uncollected": "490.00",
                                "billed_gross": "800.00", "relief": "10.00", "bill_count": 5, "projects": 2}
    assert record["check"]["ties"] and (record["check"]["receivable"], record["check"]["collected"]) == ("790.00", "300.00")
    assert record["year_start"] == "2026-01" and record["created_by"] == "manager"
    assert record["fee_items"] == sorted(WHITELIST) and record["whitelist_hash"] == whitelist_hash(list(reversed(WHITELIST)))
    notes = record["notes"]
    assert {item["fee_item"]: item["amount"] for item in notes["left_out_fee_items"]} == {"公摊水电": "130.00", "车位管理费": "40.00"}
    # The whitelist's bills outside the window: last year's arrears and next month's bill.
    assert notes["outside_window"] == {"advance": {"bills": 1, "amount": "300.00"}, "arrears": {"bills": 1, "amount": "50.00"}}
    assert notes["without_project"] == {"bills": 0, "amount": "0.00"} and notes["fee_items_not_found"] == []
    # The dataset: the CSV's own columns name its inputs, and no property or customer is in it.
    filed = AnalysisStore(task).read_dataset(dataset["id"])
    assert [column["name"] for column in filed["schema"]] == list(COLUMNS)
    assert {row["whitelist_hash"] for row in filed["rows"]} == {record["whitelist_hash"]}
    assert {row["database_sha256"] for row in filed["rows"]} == {manager.get(ids["receivable"])["database_sha256"]}
    assert {(row["as_of"], row["rollup_version"]) for row in filed["rows"]} == {("2026-08-31", str(ROLLUP_VERSION))}
    assert not any(value in json.dumps(filed["rows"], ensure_ascii=False) for value in ("P1", "P3", "B1"))
    meta = filed["metadata"]
    assert meta["kind"] == KIND and meta[KIND]["detail_id"] == ids["receivable"]
    assert meta[KIND]["fee_items"] == sorted(WHITELIST) and meta[KIND]["input_hash"] == record["input_hash"]
    assert meta[KIND]["columns"]["project"] == "receivable"


def test_it_ties_to_the_collection_run_of_the_same_whitelist(pack):
    _task, manager, ids = pack
    record = generate_rollup(manager, _spec(ids))["rollup"]
    run = manager.collection_run({**ids, "as_of": "2026-08-31", "excluded_fee_items": ["公摊水电", "车位管理费"],
                                  "exclude_related": False})
    figures = run["result"]["figures"]
    assert (figures["receivable"], figures["collected"], figures["waiver"]) == (
        record["totals"]["billed_net"], record["totals"]["collected_as_of"], record["totals"]["relief"])


def test_void_and_red_letter_bills_count_as_the_rates_count_them(pack):
    task, manager, ids = pack
    rows = _table(task, generate_rollup(manager, _spec(ids))["dataset"]["id"])
    # B7 is void: 椰林湾 has no 2026-04. B8 is reversed in full: nothing billed, no bill.
    assert ("椰林湾", "2026-04") not in rows
    assert rows[("椰林湾", "2026-02")] == ("0.00", "0.00", "0.00", 0, "0.00", "0.00")


def test_the_related_party_rule_of_the_caliber_is_not_inherited(pack):
    task, manager, ids = pack
    # The confirmed 口径 leaves the developer's properties out of the rates; the rollup keeps them.
    manager.caliber_confirm(params={"exclude_related": True, "excluded_fee_items": ["住宅物业服务费"]})
    rows = _table(task, generate_rollup(manager, _spec(ids))["dataset"]["id"])
    assert rows[("观澜府", "2026-03")] == EXPECTED[("观澜府", "2026-03")]
    assert rows == EXPECTED
    with pytest.raises(FoundryError, match="不用收缴率口径的 exclude_related"):
        generate_rollup(manager, _spec(ids, exclude_related=True))


def test_projects_come_from_the_property_master_when_the_receivables_have_none(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="收费汇总")
    without = [",".join(cell for index, cell in enumerate(line.split(",")) if index != 2) for line in [HEADER, *RECEIVABLES]]
    manager, ids = _details(task, tmp_path / "files", without, properties=PROPERTIES)
    result = generate_rollup(manager, _spec(ids))
    # P3 is listed twice; its first line (观澜府) stands.
    assert _table(task, result["dataset"]["id"]) == EXPECTED
    assert result["rollup"]["project_source"] == "property"
    # Neither the receivables nor a property master name a project: refused, saying what to add.
    bare = BillingDetailStore(task, actor="manager")
    with pytest.raises(FoundryError, match="没有确认的「项目」列.*房产主数据"):
        generate_rollup(bare, _spec({"receivable": ids["receivable"], "receipt": ids["receipt"]}))
    no_project = bare.add("property", [_write(tmp_path / "房产2.csv", ["房产编号,产权归属", "P1,业主"])], name="房产2")["id"]
    bare.confirm(no_project)
    with pytest.raises(FoundryError, match="没有确认的「项目」列"):
        generate_rollup(bare, _spec({"receivable": ids["receivable"], "receipt": ids["receipt"], "property": no_project}))


def test_the_whitelist_is_required_and_only_the_manager_generates(pack, tmp_path, capsys):
    task, manager, ids = pack
    for items in ([], None, [""], "住宅物业服务费"):
        with pytest.raises(FoundryError, match="contract_fee_items"):
            generate_rollup(manager, {**ids, "as_of": "2026-08-31", "contract_fee_items": items})
    with pytest.raises(FoundryError, match="只能由经理生成"):
        generate_rollup(BillingDetailStore(task), _spec(ids))
    root = str(tmp_path / "var")
    task.record_session("parent", role="analysis")
    spec = json.dumps(_spec(ids), ensure_ascii=False)
    assert main(["--var", root, "--session", "parent", "--actor", "manager", "collection-rollup", "--spec", spec]) != 0
    assert "不能从会话里生成" in capsys.readouterr().err
    assert rollups(task) == []
    assert main(["--var", root, "--task", task.id, "collection-rollup", "--spec", spec]) != 0
    assert "只能由经理生成" in capsys.readouterr().err
    assert main(["--var", root, "--task", task.id, "--actor", "manager", "collection-rollup", "--spec", spec]) == 0
    made = json.loads(capsys.readouterr().out)
    assert made["reused"] is False and made["rollup"]["totals"]["billed_net"] == "790.00"
    assert main(["--var", root, "--task", task.id, "collection-rollup-list", "--check"]) == 0
    [listed] = json.loads(capsys.readouterr().out)
    assert listed["dataset_id"] == made["dataset"]["id"] and listed["staleness"]["stale"] is False


def test_a_detail_file_changed_since_it_was_read_is_refused(pack):
    _task, manager, ids = pack
    database = manager.database_path(ids["receipt"])
    with database.open("ab") as handle:
        handle.write(b"\0")
    with pytest.raises(FoundryError, match="哈希不符"):
        generate_rollup(manager, _spec(ids))
    assert rollups(manager) == []


def test_the_same_inputs_give_the_same_bytes_and_one_dataset(pack):
    task, manager, ids = pack
    analysis = AnalysisStore(task)
    first = generate_rollup(manager, _spec(ids))
    again = generate_rollup(manager, _spec(ids, contract_fee_items=list(reversed(WHITELIST))))
    assert again["reused"] is True and again["dataset"]["id"] == first["dataset"]["id"]
    assert len(analysis.published_datasets()) == 1
    # Filed again from scratch (its registration lost), the bytes are the same and the record new.
    (manager.root / "rollups" / f"{first['rollup']['id']}.json").unlink()
    rebuilt = generate_rollup(manager, _spec(ids))
    assert rebuilt["reused"] is False and rebuilt["dataset"]["id"] != first["dataset"]["id"]
    assert rebuilt["dataset"]["source_hash"] == first["dataset"]["source_hash"]
    # Another statistics date is another rollup.
    other = generate_rollup(manager, _spec(ids, as_of="2026-07-31"))
    assert other["dataset"]["source_hash"] != first["dataset"]["source_hash"]
    assert other["rollup"]["totals"]["billed_net"] == "500.00"
    assert [record["as_of"] for record in rollups(task)] == ["2026-08-31", "2026-07-31"]


def test_only_a_registered_rollup_is_one(pack, tmp_path):
    task, manager, ids = pack
    made = generate_rollup(manager, _spec(ids))
    assert registered_rollup(task, made["dataset"]["id"])["id"] == made["rollup"]["id"]
    assert registered_rollup(manager, made["dataset"]["id"])["id"] == made["rollup"]["id"]
    analysis = AnalysisStore(task)
    forged = _write(tmp_path / "forged.csv", [",".join(COLUMNS), "椰林湾,2026-08,1,1,0,1,1,0,2026-08-31,2026-01,x,y,z,1"])
    claimed = analysis.add_dataset(forged, name="收费汇总", metadata={"kind": KIND, KIND: {"input_hash": "z"}})
    assert registered_rollup(task, claimed["id"]) is None
    # The same bytes uploaded by hand are an upload, not the registration.
    copy = tmp_path / "copy.csv"
    copy.write_bytes((task.root / "analysis" / "datasets" / made["dataset"]["id"] / "source.csv").read_bytes())
    uploaded = analysis.add_dataset(copy, name="收费汇总", allow_duplicate=True)
    assert uploaded["id"] != made["dataset"]["id"] and registered_rollup(task, uploaded["id"]) is None
    with pytest.raises(FoundryError, match="不是登记过的收费汇总"):
        read_rollup_rows(task, claimed["id"])
    assert rollup_staleness(task, claimed["id"])["reasons"][0]["code"] == "not_registered"


def test_staleness_is_judged_now_and_rewrites_nothing(pack):
    task, manager, ids = pack
    made = generate_rollup(manager, _spec(ids))
    dataset_id = made["dataset"]["id"]
    assert rollup_staleness(task, dataset_id, fee_items=WHITELIST, as_of="2026-08-31") == {
        "stale": False, "registered": True, "rollup_id": made["rollup"]["id"], "reasons": []}
    changed = rollup_staleness(task, dataset_id, fee_items=[*WHITELIST, "车位管理费"], as_of="2026-09-30")
    assert changed["stale"] and [reason["code"] for reason in changed["reasons"]] == ["whitelist_changed", "as_of_changed"]
    # A column confirmed differently since: out of date, and the registration is as it was.
    path = manager.root / "rollups" / f"{made['rollup']['id']}.json"
    before = path.read_bytes()
    manager.confirm(ids["receivable"], {"bill_id": "应收单号", "property_id": "房产编号", "project": "项目", "fee_item": "收费项目",
                                        "period": "账期", "amount_net": "应收净额", "status": "单据状态"})
    moved = rollup_staleness(task, dataset_id)
    assert [(reason["code"], reason["kind"]) for reason in moved["reasons"]] == [("mapping_changed", "receivable")]
    assert path.read_bytes() == before
    with manager.database_path(ids["receipt"]).open("ab") as handle:
        handle.write(b"\0")
    assert "detail_changed" in [reason["code"] for reason in rollup_staleness(task, dataset_id)["reasons"]]
    assert rollup_staleness(task, dataset_id, verify_files=False)["reasons"] == moved["reasons"]


def test_without_a_waiver_column_the_relief_is_gross_less_net(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="收费汇总")
    header = "应收单号,房产编号,项目,收费项目,账期,应收原额,应收净额"
    lines = [header, "B1,P1,椰林湾,住宅物业服务费,2026-08,100,90", "B2,P2,椰林湾,住宅物业服务费,2026-08,50,50"]
    manager, ids = _details(task, tmp_path / "files", lines)
    made = generate_rollup(manager, _spec(ids))
    # The shared receipts pay B1 120 against 90 (90 counts) and B2 50 in full.
    assert _table(task, made["dataset"]["id"]) == {("椰林湾", "2026-08"): ("140.00", "150.00", "10.00", 2, "140.00", "0.00")}
    assert made["rollup"]["columns"]["relief"] == "amount_gross - amount_net"
    assert made["rollup"]["check"]["waiver"] is None
    assert Decimal(made["rollup"]["totals"]["relief"]) == Decimal("10")
