"""Exercise template workflows through real task, workbook and calculation stores."""

import json

import pytest
from openpyxl import Workbook

from foundry import data_issues, data_templates
from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.finance_files import FinanceFiles
from foundry.finance_service import FinanceStore
from foundry.sample_marker import marker_path
from foundry.task import TaskStore


@pytest.fixture
def task(tmp_path):
    return TaskStore(tmp_path / "var").create(title="月结", period="2026-08")


def test_rollforward_templates_isolate_practice_in_both_directions(task, tmp_path):
    practice = task.store.create(title="月结", period="2026-08")
    marker_path(practice).write_text('{"pack":"sample"}')
    book = Workbook()
    book.active.title = "报表"
    book.active["B2"] = 50
    path = tmp_path / "报表.xlsx"
    book.save(path)
    for owner, name in ((practice, "练习"), (task, "正式")):
        files = FinanceFiles(owner, actor="manager")
        source = AnalysisStore(owner).add_dataset(
            path, name="报表", metadata={"mode": "workbook"}
        )
        assert not files.rollforward_templates({"dataset_id": source["id"]})[
            "templates"
        ]
        plan = files.rollforward_preview(
            {
                "dataset_id": source["id"],
                "source_hash": source["source_hash"],
                "period": "2026-08",
                "mappings": [
                    {
                        "target": {"sheet": "报表", "cell": "B2"},
                        "source": {"kind": "value", "value": "1"},
                    }
                ],
            }
        )
        files.rollforward_template_save({"plan_id": plan["plan_id"], "name": name})
    for marker, name in (
        (None, "正式"),
        ('{"dataset":"legacy"}', "练习"),
        ("bad", "练习"),
    ):
        successor = task.store.create(title="月结", period="2026-09")
        if marker:
            marker_path(successor).write_text(marker)
        result = FinanceFiles(successor, actor="manager").rollforward_templates({})
        assert [row["name"] for row in result["templates"]] == [name]


def _budget(task, tmp_path):
    book = data_templates.build_template("T4")
    book.worksheets[0]["B3"] = "元"
    for version, revenue in (("年初批复", 100), ("年中调整", 110), ("滚动预测", 130)):
        for account, amount in (
            ("营业收入", revenue),
            ("营业成本", 60),
            ("期间费用", 15),
        ):
            book["经营预算"].append(
                ["集团", None, account, version, *([None] * 7), amount]
            )
    book["实际执行"].append(["集团", None, "revenue", *([None] * 7), 123])
    path = tmp_path / "预算.xlsx"
    book.save(path)
    report = data_issues.import_workbook(task, path)
    actual = tmp_path / "明细.json"
    actual.write_text(
        json.dumps(
            [
                {"management_account": account, "amount": val}
                for account, val in (("revenue", 120), ("cost", 70), ("expense", 20))
            ]
        )
    )
    actual_id = AnalysisStore(task).add_dataset(actual, name="月结实际")["id"]
    return report, actual_id


SCOPE = {
    "organization": "集团",
    "period": "2026-08",
    "currency": "CNY",
    "unit": "元",
    "scenario": "actual",
}


def test_manager_budget_used_by_new_scope_and_saved_scope_replay(task, tmp_path):
    report, actual_id = _budget(task, tmp_path)
    finance = FinanceStore(task, actor="manager")
    contexts = []
    for version in ("年初批复", "年中调整"):
        choice = data_issues.select_budget(
            task, version, actor="manager", user_id="user"
        )
        selected = finance.list_finance_context()["budget_selection"]
        assert selected == {"budget": version, "dataset_id": choice["dataset_id"]}
        assert (
            FinanceStore(task, snapshot_ids=[actual_id]).list_finance_context()[
                "budget_selection"
            ]
            is None
        )
        context = finance.save_context(
            {
                "bindings": {"actual": actual_id},
                "scopes": {"actual": SCOPE},
                "selected_budget_id": selected["dataset_id"],
            }
        )
        assert context["bindings"]["budget"] == report["budgets"][version]
        assert context["template_budget"]["selection"] == "manager"
        if not contexts:
            original = finance.explain_variance({"context_id": context["id"]})
        contexts.append(context)
    replay = finance.analysis.run_analysis(original["analysis_id"])
    assert replay["output_hash"] == original["output_hash"]
    assert replay["reproducibility_status"] == "reproducible"
    with pytest.raises(FoundryError, match="预算"):
        finance.save_context(
            {
                "bindings": {"actual": actual_id},
                "scopes": {"actual": SCOPE},
                "selected_budget_id": report["budgets"]["年初批复"],
            }
        )
    contexts.append(
        finance.save_context(
            {
                "bindings": {
                    "actual": actual_id,
                    "budget": report["budgets"]["年初批复"],
                },
                "scopes": {"actual": SCOPE, "budget": {**SCOPE, "scenario": "budget"}},
            }
        )
    )
    for context, difference in zip(contexts, ["5", "-5", "5"]):
        run = finance.explain_variance(
            {"context_id": context["id"], "dimensions": ["organization", "period"]}
        )
        assert run["execution_status"] == "succeeded", run.get("error")
        profit = next(r for r in run["result"]["rows"] if r["metric"] == "profit")
        assert profit["contribution"] == difference


def test_t3_validated_ledger_drives_contract_to_cash_without_check_only_figures(
    task, tmp_path
):
    book = data_templates.build_template("T3")
    book.worksheets[0]["B3"] = "万元"
    ledger = book["合同台账"]
    ledger.append(
        [
            "海口",
            "HT1",
            "P1",
            "甲",
            "住宅",
            "2026-01-01",
            "2026-12-31",
            1000,
            2,
            2.4,
            "包干制",
            0.1,
            "市场调节价",
            None,
            None,
            None,
            0.06,
            123,
            234,
            345,
            456,
        ]
    )
    ledger.append(
        [
            "海口",
            "HT2",
            "P2",
            "乙",
            "住宅",
            "2026-01-01",
            "2026-12-31",
            None,
            None,
            1.2,
            "酬金制",
            0,
        ]
    )
    ledger.append(
        ["海口", "HT3", "P3", "丙", "住宅", "2026-12-31", "2026-01-01", 10, 1]
    )
    path = tmp_path / "合同.xlsx"
    book.save(path)
    report = data_issues.import_workbook(task, path)
    sid = report["contract_dataset_id"]
    service = FinanceStore(task, actor="manager")
    ds = service.analysis.read_dataset(sid)
    assert len(ds["rows"]) == 2
    assert ds["metadata"]["source_dataset_id"] == report["dataset_id"]
    assert ds["rows"][0]["source_locator"] == "合同台账!6"
    assert "本年实收" not in ds["rows"][0]
    period = {"start": "2026-08-01", "end": "2026-08-31"}
    spec = {
        "contracts": {"dataset_id": sid},
        "period": period,
        "vacancy": {"mode": "none"},
        "output_unit": "元",
    }
    response = service.contract_to_cash_run(spec)
    assert response["execution_status"] == "succeeded", response.get("error")
    run = service.analysis.get_run(response["run_id"])
    projects = {
        r["project"]: r for r in run["result"]["rows"] if r["row_type"] == "project"
    }
    assert set(projects) == {"甲", "乙"}
    assert projects["甲"]["c2c_accrued_amount"] == "1800"
    assert projects["乙"]["c2c_accrued_amount"] == "1000"
    assert projects["乙"]["c2c_fee_mode"] == "酬金制"
    assert projects["甲"]["c2c_collected_amount"] is None
    with pytest.raises(FoundryError, match="仅供核对"):
        service.contract_to_cash_run(
            {
                **spec,
                "measures": {
                    "collected": {"alias": "contracts", "amount_column": "本年实收"}
                },
            }
        )


def _month(root, path, period, values):
    from foundry.period_result import PeriodResultStore

    store = PeriodResultStore(root)
    path.write_text("组织,项目,管理科目,金额,口径\n" + values)
    window = store.import_result(
        [path],
        period=period,
        as_of=period + "-28",
        currency="CNY",
        unit="元",
        close_status="external_closed",
        source_system="月结",
        imported_by="manager",
    )
    return store.tasks.get(window["task_id"])


def _executed(task, path, month, amount):
    book = data_templates.build_template("T4")
    book.worksheets[0]["B3"] = "万元"
    book["实际执行"].append(["集团", "甲", "营业收入", *([None] * (month - 1)), amount])
    book.save(path)
    return data_issues.import_workbook(task, path)


def test_t4_actuals_reconcile_to_month_by_organization_project_account_and_unit(
    tmp_path,
):
    task = _month(
        tmp_path / "var",
        tmp_path / "book.csv",
        "2026-08",
        "集团,甲,revenue,100,actual\n集团,甲,revenue,20,actual\n集团,丙,revenue,50,actual\n"
        "集团,甲,revenue,20,budget\n分部,甲,revenue,15,actual\n集团,甲,cost,20,actual\n",
    )
    report = _executed(task, tmp_path / "执行.xlsx", 8, 0.0123)
    diff = next(row for row in report["issues"] if row["rule"] == "实际执行与月结不符")
    assert diff["rows"] == [6] and diff["unit"] == "元" and diff["amount"] == "3"
    assert "2026-08" in diff["message"] and "120" in diff["message"]
    assert any(row["id"] == diff["id"] for row in data_issues.list_issues(task))
    _executed(task, tmp_path / "执行.xlsx", 8, 0.012)
    assert (
        next(row for row in data_issues.list_issues(task) if row["id"] == diff["id"])[
            "change"
        ]
        == "已消失"
    )


def _mapping(task, count):
    from foundry.master_map import MasterMapStore

    return MasterMapStore(task, actor="manager").propose(
        {
            "standard_projects": [{"code": "P", "name": "甲"}],
            "mappings": [
                {
                    "source": "contract",
                    "key": str(i),
                    "amount": "100",
                    "treatment": "unmatched",
                }
                for i in range(count)
            ]
            + [
                {
                    "source": "contract",
                    "key": "A",
                    "project_code": "P",
                    "treatment": "map",
                }
            ],
        }
    )


def _control(task, path, value):
    book = Workbook()
    book.active.title = "合同"
    book.active["B2"] = value
    book.create_sheet("报表")["C3"] = 10
    book.save(path)
    finance = FinanceStore(task, actor="manager")
    ds = finance.analysis.add_dataset(path, name="核对", metadata={"mode": "workbook"})
    source = {"dataset_id": ds["id"], "source_hash": ds["source_hash"]}
    saved = finance.finance_controls_save(
        {
            "controls": [
                {
                    "kind": "tie_out",
                    "label": "合同与账单",
                    "unit": "元",
                    "left": {**source, "sheet": "合同", "range": "B2"},
                    "right": {**source, "sheet": "报表", "range": "C3"},
                }
            ]
        }
    )["controls"][0]
    if saved["state"] != "confirmed":
        finance.finance_controls_confirm({"id": saved["id"]})
    return finance.finance_controls_run({})


def test_period_and_cross_table_history_use_real_versions_and_restrict_access(tmp_path):
    import io

    from openpyxl import load_workbook
    from web_helpers import client

    root = tmp_path / "var"
    tasks = {}
    for month in (6, 7, 8):
        task = _month(
            root,
            tmp_path / "book.csv",
            f"2026-{month:02d}",
            "集团,甲,revenue,120,actual\n",
        )
        tasks[month] = task
        _executed(task, tmp_path / "执行.xlsx", month, 0.012 if month == 8 else 0.0123)
        _mapping(task, 9 - month)
        _control(task, tmp_path / "核对.xlsx", 10 if month == 8 else 11)
    marker_path(tasks[6]).write_text('{"pack":"practice"}')
    _mapping(task, 0)
    local = data_issues.list_issues(task)
    item = next(r for r in local if r["source"] == "项目对照表")
    assert (
        item["change"] == "已消失"
        and item["previous_count"] == 1
        and item["version"] != "live"
    )
    prior = next(
        r for r in data_issues.list_issues(tasks[7]) if r["source"] == "项目对照表"
    )
    data_issues.decide(tasks[7], prior["id"], "department", "合同部", actor="manager")
    before = data_issues.list_issues(task, compare_period="2026-07")
    changes = {r["rule"]: r for r in before}
    assert (
        changes["项目未对应"]["previous_count"] == 2
        and changes["项目未对应"]["department"] == "合同部"
    )
    assert changes["实际执行与月结不符"]["previous_amount"] == "3"
    assert changes["合同与账单"]["previous_amount"] == "1"
    assert all(
        item["change"] == "已消失"
        for item in changes.values()
        if item["rule"] != "示例行"
    )
    for args in ({"role": "viewer"}, {"allowed": []}):
        with pytest.raises(FoundryError):
            data_issues.list_issues(task, compare_period="2026-07", **args)
    for inaccessible in ("2026-06", "2026-08", "2026-09"):
        with pytest.raises(FoundryError):
            data_issues.list_issues(task, compare_period=inaccessible)
    c = client(root)
    url = f"/api/tasks/{task.id}/data-issues"
    result = c.get(url, params={"compare_period": "2026-07"}).json()
    assert result["comparison_periods"] == ["2026-07"]
    assert result["issues"] == before
    export = c.get(
        url + "/export", params={"compare_period": "2026-07", "change": "已消失"}
    )
    values = list(load_workbook(io.BytesIO(export.content)).active.values)
    assert "对比期间" in values[0] and "2026-07" in values[1]


def test_revised_month_reconciles_again_and_never_discloses_close_to_template_only_session(
    tmp_path,
):
    root = tmp_path / "var"
    task = _month(
        root, tmp_path / "book.csv", "2026-08", "集团,甲,revenue,120,actual\n"
    )
    report = _executed(task, tmp_path / "执行.xlsx", 8, 0.0123)
    rule = "实际执行与月结不符"
    assert not [
        r
        for r in data_issues.list_issues(task, allowed=[report["dataset_id"]])
        if r["rule"] == rule
    ]
    assert not [
        r for r in data_issues.list_issues(task, role="viewer") if r["rule"] == rule
    ]
    revised = _month(
        root, tmp_path / "book.csv", "2026-08", "集团,甲,revenue,123,actual\n"
    )
    assert revised.id == task.id
    after = next(r for r in data_issues.list_issues(revised) if r["rule"] == rule)
    assert after["change"] == "已消失" and after["previous_amount"] == "3"
    revised = _month(
        root, tmp_path / "book.csv", "2026-08", "集团,甲,revenue,100,actual\n"
    )
    changed = next(r for r in data_issues.list_issues(revised) if r["rule"] == rule)
    assert changed["amount"] == "23" and changed["change"] == "新出现"


def test_http_budget_selection_to_variance_on_real_monthly_result(tmp_path):
    import io

    from openpyxl import load_workbook
    from web_helpers import call, client

    root = tmp_path / "var"
    task = _month(
        root,
        tmp_path / "book.csv",
        "2026-08",
        "集团,,营业收入,120,actual\n集团,,营业成本,70,actual\n集团,,期间费用,20,actual\n",
    )
    c = client(root)
    url = f"/api/tasks/{task.id}/import-templates"
    book = load_workbook(io.BytesIO(c.get(url + "/T4").content))
    book.worksheets[0]["B3"] = "万元"
    for version, revenue in (("年初批复", 0.010), ("年中调整", 0.011)):
        for account, amount in (
            ("营业收入", revenue),
            ("营业成本", 0.006),
            ("期间费用", 0.0015),
        ):
            book["经营预算"].append(
                ["集团", None, account, version, *([None] * 7), amount]
            )
    book["实际执行"].append(["集团", None, "营业收入", *([None] * 7), 1])
    buffer = io.BytesIO()
    book.save(buffer)
    imported = c.post(url, files={"file": ("预算.xlsx", buffer.getvalue())}).json()
    assert any(r["rule"] == "实际执行与月结不符" for r in imported["issues"])
    assert c.post(url + "/budget", json={"budget": "年中调整"}).status_code == 200
    state = call(c, "financeCall", task.id, "list-finance-context").json()
    actual = next(r for r in state["datasets"] if r["name"] == "book.csv")
    sid = state["budget_selection"]["dataset_id"]
    assert sid == imported["budgets"]["年中调整"]
    response = call(
        c,
        "financeCall",
        task.id,
        "finance-context-save",
        {
            "expected_version": None,
            "bindings": {"actual": actual["id"], "budget": sid},
            "selected_budget_id": sid,
            "scopes": {"actual": SCOPE, "budget": {**SCOPE, "scenario": "budget"}},
        },
    )
    assert response.status_code == 200, response.text
    run = call(
        c,
        "financeCall",
        task.id,
        "explain-variance",
        {
            "context_id": response.json()["id"],
            "actual_scenario": "actual",
            "baseline_scenario": "budget",
            "dimensions": ["organization", "period"],
        },
    )
    assert run.status_code == 200, run.text
    profit = next(r for r in run.json()["result"]["rows"] if r["metric"] == "profit")
    assert float(profit["contribution"]) == -5


def test_t4_xlsx_reads_confirmed_sheet_once_and_uses_original_project_header(tmp_path):
    from foundry.period_result import PeriodResultStore

    path = tmp_path / "月结.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "月结"
    sheet.append(["组织", "项目", "管理科目", "金额"])
    for project, account, amount in (
        ("甲", "营业收入", 120),
        ("乙", "营业收入", 25),
        ("甲", "成本", 30),
        ("甲", "费用", 50),
    ):
        sheet.append(["集团", project, account, amount])
    book.save(path)
    store = PeriodResultStore(tmp_path / "var")
    window = store.import_result(
        [path],
        period="2026-08",
        as_of="2026-08-31",
        currency="CNY",
        unit="元",
        close_status="external_closed",
        source_system="月结",
        imported_by="manager",
        column_roles={
            "月结": {"A": "organization", "C": "management_account", "D": "amount"}
        },
    )
    task = store.tasks.get(window["task_id"])
    book = data_templates.build_template("T4")
    book.worksheets[0]["B3"] = "元"
    book["实际执行"].append(["集团", "甲", "营业收入", *([None] * 7), 123])
    book["实际执行"].append(["集团", None, "营业收入", *([None] * 7), 154])
    book["实际执行"].append(["集团", "甲", "费用", *([None] * 7), 50])
    path = tmp_path / "执行.xlsx"
    book.save(path)
    report = data_issues.import_workbook(task, path)
    diffs = [r for r in report["issues"] if r["rule"] == "实际执行与月结不符"]
    assert [(r["rows"], r["amount"]) for r in diffs] == [([6], "3"), ([7], "9")]
    assert not [r for r in report["issues"] if r["rule"] == "实际执行无法核对"]


@pytest.mark.parametrize("role", ["manager", "analyst", "admin", "viewer", "scoped"])
def test_blank_templates_before_any_task_are_not_a_prefill_endpoint(tmp_path, role):
    from io import BytesIO
    from urllib.parse import unquote
    from zipfile import ZipFile

    from fastapi.testclient import TestClient
    from foundry.import_schema import TEMPLATES
    from foundry.web.app import create_app

    account = {"workspace": "empty", "id": "reader", "role": role}
    if role == "scoped":
        account.update(role="analyst", organizations=["上海"])
    c = TestClient(create_app(tmp_path, accounts={"test": account}, local=False))
    url = "/api/import-templates"
    assert c.get(url).status_code == c.get(url + "/T3").status_code == 401
    assert c.get("/api/session", headers={"Authorization": "Bearer test"}).status_code == 200
    if role not in ("manager", "analyst"):
        assert c.get(url).status_code == c.get(url + "/T3").status_code == 403
        return
    catalog = c.get(url)
    assert catalog.status_code == 200
    assert [item["code"] for item in catalog.json()] == list(TEMPLATES)
    for code in TEMPLATES:
        response = c.get(f"{url}/{code}")
        filename, expected = data_templates.download(code)
        assert response.status_code == 200
        assert unquote(response.headers["content-disposition"]).endswith(filename)
        assert response.content.startswith(b"PK")
        if code == "T1":
            # ZIP member timestamps may differ between requests.
            with ZipFile(BytesIO(response.content)) as actual, ZipFile(BytesIO(expected)) as reference:
                assert actual.namelist() == reference.namelist()
                for member in reference.namelist():
                    assert actual.read(member) == reference.read(member)
        else:
            assert response.content == expected
    assert c.get(url + "/T3?prefill=true").status_code == 422
    assert c.get(url + "/unknown").status_code == 404
    assert c.get("/api/tasks").json() == []
    assert c.get("/api/period-results").json()["windows"] == []
