"""Exercise the real bundled workbooks, CSV stores, issue history and workspace routes."""

from __future__ import annotations

import io
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from foundry import billing_detail, data_issues as issues, data_templates, duckdb_offline
from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.import_schema import BUDGETS, COLUMNS, MONTHS, SHEETS, check_sensitive_headers
from foundry.master_map import MasterMapStore
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat

DEMO = next((Path(__file__).parents[1] / "foundry/resources/demo_pack").glob("*预算*合同*.xlsx"))


def test_issue_list_reads_control_sources_once_and_preserves_scoped_freshness(tmp_path, monkeypatch):
    from test_finance_controls import _ar_pack

    task = TaskStore(tmp_path / "var").create(title="勾稽检查")
    manager = FinanceStore(task, actor="manager")
    path = _ar_pack(tmp_path / "ar.xlsx", provisions=[3525, 5355, 6930, 7020, 5400, 5550], total=22125)
    original = manager.analysis.add_dataset(path, name="八月套表")
    controls = [s["control"] for s in manager.finance_controls_propose({})["suggestions"]]
    manager.finance_controls_save({"confirm": True, "origin": "suggested", "controls": controls})
    manager.finance_controls_run({})
    previous = issues.list_issues(task)
    assert any(row["table"] == "月结勾稽" for row in previous)
    corrected = _ar_pack(tmp_path / "new.xlsx", provisions=[2069, 3144, 4069, 4122, 3171, 5550], total=22125)
    manager.analysis.add_dataset(corrected, name="八月套表")
    scoped = FinanceStore(task, snapshot_ids=[original["id"]])
    expected = manager.finance_controls_list({})
    assert expected["summary"]["stale"] == len(controls) > 0
    assert scoped.finance_controls_list({})["summary"]["stale"] == 0

    reads = []
    published = AnalysisStore.published_datasets

    def count(store):
        reads.append(store.task.id)
        return published(store)

    monkeypatch.setattr(AnalysisStore, "published_datasets", count)
    monkeypatch.setattr(AnalysisStore, "state", lambda *_a, **_k: pytest.fail("loaded unrelated runs and drafts"))
    issues.list_issues(task)
    assert reads == [task.id]
    assert manager.finance_controls_list({}) == expected
    assert scoped.finance_controls_list({})["summary"]["stale"] == 0


@pytest.fixture
def task(tmp_path):
    return TaskStore(tmp_path / "var").create(title="测试", period="2026-08")


def write(path, name, columns, *rows):
    book = Workbook()
    sheet = book.active
    sheet.title = name
    for row in [columns, *rows]:
        sheet.append(row)
    book.save(path)
    return path


def test_header_parity_and_advisory_validation():
    for code in SHEETS:
        name, data = data_templates.download(code)
        if code == "T1":
            with zipfile.ZipFile(io.BytesIO(data)) as bundle:
                for sheet in SHEETS[code]:
                    assert bundle.read(sheet + ".csv").decode("utf-8-sig").splitlines() == [
                        ",".join(COLUMNS[sheet])
                    ]
                    assert len(bundle.read(f"示例/{sheet}.csv").decode("utf-8-sig").splitlines()) == 4
            continue
        book = load_workbook(io.BytesIO(data))
        assert book.worksheets[0]["B1"].value == code
        for sheet in SHEETS[code]:
            assert tuple(c.value for c in book[sheet][4]) == COLUMNS[sheet]
            assert all(d.errorStyle == "warning" for d in book[sheet].data_validations.dataValidation)


def test_old_template_aliases_custom_headers_and_unchanged_original(task, tmp_path):
    columns = [
        "合同编号",
        "合同开始日",
        "合同到期日",
        "项目名称",
        "年化合同额（万元）",
        "续约状态",
        "备注",
        "组织",
    ]
    path = write(
        tmp_path / "旧合同.xlsx",
        "合同台账",
        columns,
        ["示例-001", None, None, None, None],
        ["A", "2025-01-01", "2027-01-01", "甲", 0, "待商谈", "a", "海口"],
        ["B", "2026-01-01", "2025-02-01", "乙", None, "在约", "b", "海口"],
    )
    original = path.read_bytes()
    result = issues.import_workbook(task, path)
    sheet = result["sheets"][0]
    assert (sheet["row_count"], sheet["excluded_count"]) == (2, 1)
    assert sheet["stats"]["年化合同额"] == {"zero": 1, "blank": 1}
    assert sheet["unused"] == ["备注"]
    assert {r["rule"] for r in result["issues"]} >= {"示例行", "未使用列", "续约状态未归类", "行未计入"}
    (row,) = issues.template_rows(task, "合同台账")
    assert row["续约状态"] == "待商谈" and row["_unused"] == {"备注": "a"} and row["_row"] == 3
    assert path.read_bytes() == original
    path = write(
        path, "合同台账", ["工程", *columns[1:3], "年化合同额"], ["甲", "2025-01-01", "2027-01-01", 50]
    )
    blocked = issues.import_workbook(task, path)
    assert blocked["sheets"][0]["missing"] == ["项目"]
    assert AnalysisStore(task).read_dataset(blocked["dataset_id"])
    with pytest.raises(FoundryError, match="不能计算"):
        issues.template_rows(task, "合同台账")
    issues.import_workbook(task, path, mapping={"合同台账": {"项目": "工程"}})
    assert issues.template_rows(task, "合同台账")[0]["项目"] == "甲"


def test_demo_and_version_comparison(task, tmp_path):
    report = issues.import_workbook(task, DEMO)
    assert report["sheets"][0]["row_count"] == 600
    problems = issues.list_issues(task)
    assert len([r for r in problems if r["rule"] == "同名项目"]) == 2
    diffs = [r for r in problems if r["rule"] == "应收余额偏低"]
    assert len(diffs) == 10 and sum(Decimal(r["amount"]) for r in diffs) == Decimal("142.6947")
    (issue,) = [r for r in problems if r["rule"] == "年化合同额不符"]
    assert issue["rows"] == [535] and round(Decimal(issue["amount"]), 2) == Decimal("154.33")
    assert "P535" in issue["message"] and "偏高" in issue["message"] and "5,553.68939784" in issue["message"]
    rows = list(load_workbook(DEMO, read_only=True, data_only=True).worksheets[11].values)
    fix = list(rows[534])
    fix[15] = fix[13] * fix[14] * 12 / 10000
    rows[534] = fix
    path = write(tmp_path / "更正.xlsx", "合同台账", rows[3], *reversed(rows[4:604]))
    issues.import_workbook(task, path)
    changes = issues.list_issues(task)
    assert [r["id"] for r in changes if r["change"] == "已消失"] == [issue["id"]]
    assert all(r["change"] == "仍存在" for r in changes if r["id"] != issue["id"])


def test_budget_versions_annual_only_rates_and_differences(task, tmp_path):
    book = data_templates.build_template("T4")
    book.worksheets[0]["B3"] = "万元"
    demo = load_workbook(DEMO, data_only=True, read_only=True)
    amounts = next(row[1:14] for row in demo.worksheets[1].values if row[0] == "营业收入合计")
    for version in BUDGETS:
        book["经营预算"].append(["集团", None, "营业收入", version, *amounts])
    book["经营预算"].append(["集团", None, "人力成本", BUDGETS[1], *([None] * 12), 10])
    book["收缴预算"].append(["海口", "甲", "住宅", "收缴率目标", *([0.8] * 13)])
    book["实际执行"].append(["海口", None, "成本", *([10] * 13)])
    path = tmp_path / "预算.xlsx"
    book.save(path)
    report = issues.import_workbook(task, path)
    assert len(set(report["budgets"].values())) == 3
    assert [i["table"] for i in report["issues"] if i["rule"] == "月度合计与全年不符"] == ["实际执行"]
    rows = issues.budget_rows(task, BUDGETS[0])
    assert len(rows) == 12 and rows[0]["source_locator"] == "经营预算!E6"
    assert sum(Decimal(str(r["amount"])) for r in rows[:8]) == Decimal("344487.0552")
    assert sum(Decimal(str(r["amount"])) for r in rows) == Decimal("527999.9999")
    assert issues.budget_rows(task, BUDGETS[1])[-1]["period"] == "2026"
    assert issues.budget_rows(task, BUDGETS[2])[0]["scenario"] == "forecast"
    for name, role in [(BUDGETS[0], "assistant"), (BUDGETS[2], "manager")]:
        with pytest.raises(FoundryError):
            issues.select_budget(task, name, actor=role, user_id="tester")
    issues.select_budget(task, BUDGETS[1], actor="manager", user_id="tester")
    assert issues.budget_state(task)["selection"]["dataset_id"] == report["budgets"][BUDGETS[1]]
    manual = write(
        path, "收缴预算", ["城市公司", "项目", "业态", "指标", "全年"], ["海口", "甲", "住宅", "预算已收", 0]
    )
    issues.import_workbook(task, manual)
    assert issues.template_rows(task, "收缴预算")[0]["全年"] == 0
    assert issues.template_rows(task, "收缴预算", version=report["version"])[0][MONTHS[0]] == 0.8


def test_adjustment_document_roles_and_legacy_balance(task, tmp_path):
    book = data_templates.build_template("T2")
    for kind in ("核销", "转出", "争议", "免收期", "退款", "押金"):
        book["调整明细"].append(
            [kind, 10, "2026-01-01", "bill" if kind not in ("退款", "押金") else None, "pay"]
        )
    book["调整明细"].append(["核销", 50, "2026-01-02", None, "wrong_doc"])
    book["调整明细"].append(["核销", 60, "2026-01-02", None, None, "P", "物业费", "2026-01"])
    book["旧欠费余额"].append(["甲", 2018, 1000, "2026-08-31"])
    path = tmp_path / "调整.xlsx"
    book.save(path)
    assert issues.template_version(task, "调整明细") is None
    r = issues.import_workbook(task, path)
    assert issues.template_version(task, "调整明细") == r["version"]
    assert len(issues.template_rows(task, "调整明细")) == 7
    assert issues.template_rows(task, "旧欠费余额")[0]["未收余额"] == 1000


def test_shared_issue_api_decisions_privacy_and_export(task):
    row = {
        "table": "账单",
        "level": "影响结果",
        "key": "业主张某13912345678",
        "rows": [42],
        "rule": "单据不符",
        "amount": "3.21",
        "impact": "账龄",
        "message": "业主张某",
    }
    issues.record_issues(task, "W23", "run1", [row])
    assert issues.list_issues(task, role="viewer") == issues.list_issues(task, role="admin") == []
    (item,) = issues.list_issues(task)
    manager = FinanceStore(task, actor="manager")
    assistant = FinanceStore(task, actor="assistant")
    spec = {"issue_id": item["id"], "reason": "已核对"}
    with pytest.raises(FoundryError):
        assistant.data_issue_accept(spec)
    with pytest.raises(FoundryError):
        manager.data_issue_accept({**spec, "reason": "   "})
    assert FinanceStore(task, snapshot_ids=[]).data_issues_read({})["issues"] == []
    assistant.data_issue_draft_note({**spec, "note": "核查原单"})
    issues.decide(task, item["id"], "department", "财务部", actor="manager")
    manager.data_issue_accept(spec)
    rows = issues.list_issues(task, department="财务部")
    assert rows[0]["reason"] == "已核对" and rows[0]["draft"] == "核查原单"
    exported = load_workbook(io.BytesIO(issues.export_issues(rows)))
    assert "张某" not in str(list(exported.active.values))
    issues.record_issues(task, "W23", "run2", [])
    assert issues.list_issues(task)[0]["change"] == "已消失"
    names = {t["name"] for t in tools_for_seat("analysis")}
    assert {"data_issues_read", "data_issue_draft_note"} <= names and "data_issue_accept" not in names


def test_project_cross_check_tracks_manager_and_prefill(task):
    store = MasterMapStore(task, actor="manager")
    projects = [{"code": "X", "name": "甲", "city": "海口"}, {"code": "Y", "name": "乙", "city": "长沙"}]
    pairs = [
        {"source": s, "key": s + str(i), "amount": "100", "treatment": "unmatched"}
        for s in ("contract", "billing")
        for i in range(6)
    ]
    store.propose({"standard_projects": projects, "mappings": pairs})
    assert issues.prefill(task)["projects"] == []
    assert [r["count"] for r in issues.list_issues(task)] == [6, 6]
    revised = store.propose(
        {
            "standard_projects": projects,
            "mappings": [
                {**row, "project_code": "X", "treatment": "map"} if row["key"].endswith("0") else row
                for row in pairs
            ],
        }
    )
    store.confirm({"version_id": revised["version_id"], "content_hash": revised["content_hash"]})
    assert [r["count"] for r in issues.list_issues(task)] == [5, 5]
    assert issues.prefill(task, allowed_cities={"海口"}) == {"cities": ["海口"], "projects": [("X", "甲")]}


@pytest.mark.parametrize(
    "header", ["业主姓名", "姓名", "业主 手机 号", "联系电话", "身份证号码", "证件号", "owner_name"]
)
def test_sensitive_headers_stop_before_retention(task, tmp_path, header):
    path = tmp_path / "source.csv"
    path.write_text(f"房产编号,{header}\nP1,张某", encoding="gb18030")
    with pytest.raises(FoundryError, match="停止导入"):
        check_sensitive_headers(path)
    store = billing_detail.BillingDetailStore(task)
    with pytest.raises(FoundryError, match="停止导入"):
        store.add("property", [path], name="原表")
    assert not list(task.root.rglob("*.csv")) and path.is_file()


@pytest.mark.parametrize("low_memory,budget,expected", [
    ("0", "", "1.5 GB"), ("1", "1024", "256 MB"), ("0", "1024", "1024 MB"),
])
def test_limit_spill_and_example_exclusion(task, tmp_path, monkeypatch, low_memory, budget, expected):
    monkeypatch.setenv("FOUNDRY_BILLING_MEMORY_MB", budget)
    monkeypatch.setenv("FOUNDRY_BILLING_LOW_MEMORY", low_memory)
    assert billing_detail.MAX_DETAIL_ROWS == 10_000_000
    monkeypatch.setattr(billing_detail, "MAX_DETAIL_ROWS", 2)
    store = billing_detail.BillingDetailStore(task)
    path = tmp_path / "source.csv"
    path.write_text("房产编号,项目\nP1,甲\nP2,甲\nP3,甲")
    with pytest.raises(FoundryError, match="城市公司"):
        store.add("property", [path], name="原表")
    path.write_text("房产编号,项目\n示例,甲\nP2,甲")
    record = store.add("property", [path], name="原表")
    assert record["row_count"] == 1 and record["files"][0]["sample_rows"] == [2]
    with store.attach({"property": record}) as connection:
        assert connection.execute("SELECT _line FROM property.raw").fetchall() == [(3,)]
        assert (
            Path(connection.execute("SELECT current_setting('temp_directory')").fetchone()[0]).parent
            == task.root
        )
    with pytest.raises(FoundryError, match=expected):
        with duckdb_offline.billing_connection(":memory:", task.root) as connection:
            connection.execute("set memory_limit='64kB'")
            connection.execute("create table x as select * from range(100000)")
    assert not list(task.root.rglob(".billing-spill-*"))


def test_prefill_uses_only_confirmed_property_cities_in_scope(task, tmp_path):
    store = billing_detail.BillingDetailStore(task, actor="manager")
    source = tmp_path / "房产.csv"
    source.write_text("房产编号,项目,城市公司\n1,项目甲,海口\n2,项目乙,海口\n3,项目丙,长沙\n")
    raw = store.add("property", [source], name="房产")
    assert not issues.prefill(task)["cities"]
    store.confirm(raw["id"])
    assert issues.prefill(task) == {"cities": ["海口", "长沙"], "projects": []}
    filtered = issues.prefill(task, allowed_cities={"海口"})
    _, content = data_templates.download("T4", **filtered)
    book = load_workbook(io.BytesIO(content))
    assert list(book["预填参考"].values)[1:] == [("海口", None, None)]
    assert any("预填参考" in dv.formula1 for sheet in book for dv in sheet.data_validations.dataValidation)
