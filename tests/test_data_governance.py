"""Acceptance evidence for version-bound remediation in a real workspace."""
import io
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from openpyxl import load_workbook
import pytest

from foundry import data_issues
from foundry.sample_marker import marker_path
from foundry.task import TaskStore
from foundry.web.app import create_app


@pytest.fixture
def office(tmp_path):
    wid = "quality-" + uuid4().hex
    accounts = {role: {"id": role + "-liu", "role": role, "workspace": wid}
                for role in ("manager", "analyst", "admin", "viewer")}
    accounts["limited"] = dict(accounts["analyst"], id="scoped", organizations=["上海"])
    app = create_app(tmp_path, accounts=accounts)
    clients = {}
    for role in accounts:
        c = TestClient(app)
        login = c.get("/api/session", headers={"Authorization": "Bearer " + role})
        c.headers["X-CSRF-Token"] = login.json()["csrfToken"]
        clients[role] = c
    store = TaskStore(tmp_path / "workspaces" / wid / "var")
    return store.create(title="八月", kind="monthly", period="2026-08"), clients


def base(task):
    return f"/api/tasks/{task.id}/data-issues"


def group(task, client, rule="合计异常"):
    response = client.get(base(task) + "/governance")
    assert response.status_code == 200, response.text
    return next(g for g in response.json()["groups"] if g["rule"] == rule)


def issue(key="1", **extra):
    return {**dict(table="物业费", rule="合计异常", count=2, key=key, amount="10", level="影响结果",
                   message="原始摘要不得导出", rows=[4, 7], impact="收缴率"), **extra}


def post(c, task, row, action, note="核查备注不得导出", **extra):
    if action == "assign":
        extra = {"owner": "李经理", "department": "运营", "due": "2025-01-12", **extra}
    return c.post(base(task) + "/governance/" + row["id"],
                  json=dict(action=action, note=note, token=row["token"], **extra))


def test_governance_requires_new_evidence_and_manager_signoff(office):
    task, clients = office
    m, a = clients["manager"], clients["analyst"]
    record = data_issues.record_issues
    record(task, "ledger", "v1", [issue(), issue("2", count=3)])
    row = group(task, m)
    assert row["count"] == 5 and row["status"] == "待分派"
    for role in ("limited", "viewer", "admin"):
        other = clients[role]
        for path in ("/governance", "/governance/export"):
            assert other.get(base(task) + path).status_code == 403
        assert post(other, task, row, "submit").status_code == 403
    assert post(a, task, row, "assign").status_code == 403
    assert post(m, task, row, "assign", due="2026-02-30").status_code == 422
    assert post(m, task, row, "assign", actor="boss").status_code == 422
    assert post(m, task, row, "assign", owner="=A1").is_success
    assert post(m, task, row, "assign").status_code == 409
    row = group(task, a)
    assert row["overdue"] and row["owner"] == "=A1" and row["baseline_count"] == 5
    assert post(a, task, row, "submit").is_success
    row = group(task, m)
    assert row["status"] == "待复核" and not row["can_close"]
    assert post(m, task, row, "close").status_code == 409
    assert post(m, task, row, "return").is_success
    assert group(task, m)["status"] == "已退回"
    record(task, "ledger", "v2", [issue("3", count=1)])
    assert post(a, task, group(task, a), "submit").is_success
    row = group(task, m)
    assert row["count"] == 1 and not row["can_close"]
    record(task, "ledger", "v3", [])
    assert post(m, task, row, "close").status_code == 409
    row = group(task, m)
    assert row["count"] == 0 and row["can_close"]
    assert post(a, task, row, "close").status_code == 403
    assert post(m, task, row, "close", note="  ").status_code == 422
    assert post(m, task, row, "close").is_success
    row = group(task, m)
    assert row["status"] == "已核销" and not row["overdue"]
    assert [e["actor"] for e in row["events"]] == ["manager-liu", "analyst-liu", "manager-liu",
                                                    "analyst-liu", "manager-liu"]
    assert [e["version"] for e in row["events"]] == ["v1", "v1", "v1", "v2", "v3"]
    audit = m.get("/api/admin/audit").json()
    assert audit["chain"] and any(r["action"] == "governance.close" for r in audit["rows"])
    assert "核查备注不得导出" not in str(audit)
    record(task, "ledger", "v4", [])
    assert group(task, a)["status"] == "已核销"
    record(task, "ledger", "v5", [issue("other")])
    row = group(task, m)
    assert row["reopened"] and row["status"] == "待分派"
    assert [v["count"] for v in row["checks"]] == [5, 1, 0, 0, 2]
    export = a.get(base(task) + "/governance/export")
    book = load_workbook(io.BytesIO(export.content))
    assert {"整改台账", "按月复查", "处理记录"} <= set(book.sheetnames)
    cells = [cell for sheet in book for line in sheet for cell in line]
    assert all(cell.data_type != "f" for cell in cells)
    assert any(cell.value == "=A1" for cell in cells)
    text = repr([c.value for c in cells])
    assert "原始摘要不得导出" not in text and "核查备注不得导出" not in text


def test_issue_decisions_are_versioned_and_acceptance_is_not_a_fix(office):
    task, clients = office
    c = clients["manager"]
    data_issues.record_issues(task, "ledger", "v1", [issue()])
    target, = c.get(base(task)).json()["issues"]
    url = base(task) + "/" + target["id"]
    params = {"expected_version":"v1", "expected_revision":target["revision"]}
    assert c.post(url, json={**params, "action":"draft", "value":"第一稿"}).is_success
    assert c.post(url, json={**params, "action":"accept", "value":"已复核"}).status_code == 409
    newer, = c.get(base(task)).json()["issues"]
    params.update(expected_revision=newer["revision"], action="accept", value="已复核")
    assert c.post(url, json=params).is_success
    row = group(task, c)
    assert row["accepted"] == row["count"] == 2 and row["status"] == "本版已接受" and not row["can_close"]
    data_issues.record_issues(task, "ledger", "v2", [issue()])
    assert c.post(url, json=params).status_code == 409
    current, = c.get(base(task)).json()["issues"]
    assert c.post(url, json={"action":"accept","value":"旧页面"}).status_code == 409
    assert not current.get("draft") and not current.get("reason")
    assert group(task, c)["accepted"] == 0


def test_recurrence_counts_months_not_uploads_and_omissions_are_not_zero(office):
    task, clients = office
    for month in range(1, 9):
        history = task.store.create(title="月结", kind="monthly", period=f"2026-{month:02d}")
        if month == 4:
            marker_path(history).write_text('{"pack":"example"}')
        if month != 6:
            data_issues.record_issues(history, "ledger", "a", [issue(count=4)])
            data_issues.record_issues(history, "ledger", "b", [] if month == 7 else [issue(count=1)])
        if month == 7:
            data_issues.record_issues(history, "other", "c", [issue(rule="历史异常")])
    c = clients["analyst"]
    row = group(task, c)
    assert row["recurring"] and row["occurrences"] == 4
    assert [v["count"] for v in row["months"]] == [1, 1, 1, None, 0, 1]
    missing = group(task, c, "历史异常")
    assert missing["status"] == "需重查" and missing["count"] is None and not missing["can_close"]
    topic = task.store.create(title="专题", period="2026-08")
    assert c.get(base(topic) + "/governance").json()["groups"] == []


def test_one_winner_on_concurrent_assignment(office):
    task, clients = office
    c = clients["manager"]
    data_issues.record_issues(task, "budget", "v1", [issue()])
    row = group(task, c)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda n: post(c, task, row, "assign", note=str(n)).status_code, range(2)))
    assert sorted(results) == [200, 409]
    assert len(group(task, c)["events"]) == 1


def test_sealed_review_is_immutable_and_loses_current_status_on_changes(office):
    task, clients = office
    m, a = clients["manager"], clients["analyst"]
    path = base(task) + "/governance"
    def review():
        return a.get(path).json()["review"]
    endpoint = path + "/reviews"
    assert not review()["sources"]
    assert m.post(endpoint, json={"token": review()["token"]}).status_code == 409
    data_issues.record_issues(task, "ledger", "v1", [issue()])
    current = review()
    payload = {"token": current["token"]}
    assert a.post(endpoint, json=payload).status_code == 403
    assert m.post(endpoint, json={**payload, "actor": "forged"}).status_code == 422
    first = m.post(endpoint, json=payload).json()
    assert first["actor"] == "manager-liu" and first["open"] == 1
    assert m.post(endpoint, json=payload).json()["id"] == first["id"]
    assert len(review()["history"]) == 1 and review()["history"][0]["current"]
    url = endpoint + "/" + first["id"]
    content = a.get(url).content
    book = load_workbook(io.BytesIO(content))
    assert "复核快照" in book.sheetnames and "检查来源" in book.sheetnames
    assert clients["viewer"].get(url).status_code == 403
    assert post(m, task, group(task, m), "assign").is_success
    after = review()
    assert not after["history"][0]["current"] and after["changes"]
    assert m.post(endpoint, json=payload).status_code == 409
    data_issues.record_issues(task, "ledger", "v2", [])
    assert a.get(url).content == content
    assert m.post(endpoint, json={"token": review()["token"]}).json()["id"] != first["id"]
    assert len(review()["history"]) == 2
    assert "governance.review" in m.get("/api/admin/audit").text
    other = task.store.create(title="其他专题")
    assert m.get(base(other) + "/governance/reviews/" + first["id"]).status_code == 404


def test_contract_recheck_cannot_be_cleared_by_dropping_amount_fields(office, tmp_path):
    from test_data_issues import write
    task, clients = office
    m = clients["manager"]
    columns = ["合同编号", "合同开始日", "合同到期日", "项目名称", "年化合同额（万元）", "计费面积", "单价"]
    line = ["A", "2025-01-01", "2027-01-01", "甲", 80, 10000, 5]
    rule = "年化合同额不符"
    def upload(*rows):
        path = write(tmp_path / "ledger.xlsx", "合同台账", columns, *rows)
        return data_issues.import_workbook(task, path)
    upload(line)
    assert post(m,task,group(task,m,rule),"assign").is_success
    assert post(m,task,group(task,m,rule),"submit").is_success
    upload(line[:-1])
    assert group(task,m,rule)["count"] is None
    assert not group(task,m,rule)["can_close"]
    upload(["other",*line[1:4],60,*line[5:]])
    assert not group(task,m,rule)["can_close"]
    upload([*line[:4],60,*line[5:]])
    assert group(task,m,rule)["can_close"]
    invalid = ["B","2026-01-01","2025-02-01","乙",10,3000,4]
    upload(invalid,invalid,[*invalid[:4],None])
    report = m.get(base(task) + "/governance").json()
    row = report["coverage"][0]
    assert row["rows"] == row["excluded"] == 3
    assert row["excluded_amount"] == "20" and row["unpriced"] == 1 and row["unit"] == "万元"
    assert group(task,m,"行未计入")["count"] == 3
    found = [r for r in data_issues.list_issues(task) if r["rule"] == "行未计入"]
    assert len({r["id"] for r in found}) == 3


def test_missing_checks_and_omitted_ledger_are_not_repairs(office):
    task, clients = office
    m = clients["manager"]
    rule = "总账核对差异"
    data_issues.record_issues(task, "W23", "w1", [issue(rule=rule)], coverage={"ledger":True})
    assert post(m, task, group(task,m,rule), "assign").is_success
    assert data_issues.list_issues(task)[0]["department"] == "运营"
    assert post(m, task, group(task,m,rule), "submit").is_success
    data_issues.record_issues(task, "W23", "w2", [], coverage={"ledger":False})
    row = group(task,m,rule)
    assert row["status"] == "需重查" and row["count"] is None
    assert "总账" in row["blocker"]
    assert data_issues.list_issues(task)[0]["change"] == "需重查"
    assert post(m,task,row,"close").status_code == 409
    data_issues.record_issues(task, "W23", "w3", [], coverage={"ledger":True})
    assert post(m,task,group(task,m,rule),"close").is_success


def test_dropping_a_sheet_or_its_dates_does_not_clear_the_review(office, tmp_path):
    from openpyxl import Workbook
    from foundry.period_result import PeriodResultStore
    from test_period_results import META
    from test_period_quality import pack
    task, clients = office
    m = clients["manager"]
    periods = PeriodResultStore(task.store.var_root)
    periods.import_result([pack(tmp_path)], **META)
    assert post(m,task,group(task,m,"无效日期"),"assign").is_success
    assert post(m,task,group(task,m,"无效日期"),"submit").is_success
    for title in ("别的工作表", "分录清单"):
        p = tmp_path/"blank.xlsx"
        book = Workbook()
        book.active.title = title
        book.active.append(["凭证","金额"])
        book.active.append(["A",21])
        book.save(p)
        periods.import_result([p], **META)
        row = group(task,m,"无效日期")
        assert row["status"] == "需重查" and row["count"] is None
        assert post(m,task,row,"close").status_code == 409


@pytest.mark.parametrize("legacy", [False, True])
def test_date_review_keeps_assignment_baseline_after_multiple_reimports(office, tmp_path, legacy, monkeypatch):
    from foundry.period_result import PeriodResultStore
    from test_period_results import META
    from test_period_quality import pack

    task, clients = office
    manager = clients["manager"]
    periods = PeriodResultStore(task.store.var_root)
    periods.import_result([pack(tmp_path)], **META)
    assert post(manager, task, group(task, manager, "无效日期"), "assign").is_success
    assert post(clients["analyst"], task, group(task, manager, "无效日期"), "submit").is_success

    if legacy:
        read_cases = data_issues.remediation_cases

        def without_baseline(task):
            cases = read_cases(task)
            for case in cases.values():
                case["events"][0].pop("dated_cells", None)
            return cases

        monkeypatch.setattr(data_issues, "remediation_cases", without_baseline)

    path = pack(tmp_path, corrected=True)
    book = load_workbook(path)
    for cell in ("B2", "B4", "D60"):
        book.active[cell].value = None
    assert book.active["B3"].value == "2024-02-29"
    book.save(path)
    for attempt in range(2):
        periods.import_result([path], **META)
        row = group(task, manager, "无效日期")
        assert row["status"] == "需重查" and not row["can_close"]
        assert ("缺少分派时的日期检查基准" if legacy and attempt else "日期单元格减少") in row["blocker"]
        assert post(manager, task, row, "close").status_code == 409

    periods.import_result([pack(tmp_path, corrected=True)], **META)
    restored = group(task, manager, "无效日期")
    if legacy:
        assert restored["status"] == "需重查" and not restored["can_close"]
        return
    assert restored["count"] == 0 and restored["can_close"]
    assert post(manager, task, restored, "close").is_success


def test_signed_workbook_integrity_and_archived_tasks(office):
    task, clients = office
    m = clients["manager"]
    data_issues.record_issues(task, "test", "run", [issue()])
    path = base(task) + "/governance"
    token = m.get(path).json()["review"]["token"]
    receipt = m.post(path + "/reviews", json={"token":token}).json()
    (data_issues._root(task) / (receipt["id"] + ".xlsx")).write_bytes(b"wrong file")
    assert m.get(path + "/reviews/" + receipt["id"]).status_code == 422
    before = group(task,m)
    task.set_lifecycle_status("archived")
    assert post(m,task,before,"assign").status_code == 409
    assert m.post(path + "/reviews", json={"token":token}).status_code == 409


def test_monetary_totals_are_confined_to_independent_rows_and_units(office):
    task, clients = office
    c = clients["analyst"]
    for name, other, expected in (
        ("nonoverlap", {"rows":[8], "amount":"0.75"}, "10.75"),
        ("overlap", {"rows":[7]}, None),
        ("mixed", {"rows":[8], "unit":"万元"}, None),
        ("unknown", {"rows":[8], "amount":None}, None),
    ):
        data_issues.record_issues(task, "ledger", name, [issue(), issue("second", **other)])
        assert group(task,c)["amount"] == expected


def upload_calendar(client, path, *, first=False):
    response = client.post(
        "/api/period-results/import",
        data={"period": "2026-08", "as_of": "2026-08-31", "currency": "CNY", "unit": "元",
              "source_system": "总账", "close_status": "external_closed" if first else "post_close_adjusted",
              "direction": "debit_positive"},
        files={"files": (path.name, path.read_bytes())},
    )
    assert response.is_success, response.text
    return response.json()


def test_http_date_closure_requires_repairs_in_the_assigned_cells(office, tmp_path):
    from datetime import date
    from test_period_quality import pack

    task, clients = office
    manager, analyst = clients["manager"], clients["analyst"]
    path = pack(tmp_path)
    assert upload_calendar(analyst, path, first=True)["task_id"] == task.id
    row = group(task, manager, "无效日期")
    assert row["count"] == 3
    assert post(manager, task, row, "assign").is_success
    assert post(analyst, task, group(task, analyst, "无效日期"), "submit").is_success

    book = load_workbook(path)
    for location in ("B2", "B4", "D60"):
        book.active[location] = None
    book.save(path)
    upload_calendar(manager, path)
    reduced = group(task, manager, "无效日期")
    assert not reduced["can_close"] and post(manager, task, reduced, "close").status_code == 409

    # The same number of dates on the same sheet, but none in the assigned cells.
    for location in ("B5", "B6", "D61"):
        book.active[location] = "2026-09-30"
    book.save(path)
    for _ in range(2):
        upload_calendar(manager, path)
        moved = group(task, manager, "无效日期")
        assert not moved["can_close"] and moved["status"] == "需重查"
        assert post(manager, task, moved, "close").status_code == 409
        assert "B2" in moved["blocker"]
        assert "invalid_positions" not in str(moved) and "valid_positions" not in str(moved)

    # Restoring typed Excel dates, slash dates and a date embedded in text is valid.
    fixed = load_workbook(pack(tmp_path, corrected=True))
    fixed.active["B2"] = date(2026, 9, 30)
    fixed.active["B4"] = "2026/09/30"
    fixed.save(path)
    upload_calendar(manager, path)
    ready = group(task, manager, "无效日期")
    assert ready["can_close"] and post(manager, task, ready, "close").is_success


def test_http_calendar_checks_all_locations_beyond_preview_limit(office, tmp_path):
    from openpyxl import Workbook
    from foundry.period_quality import MAX_LOCATIONS

    task, clients = office
    manager = clients["manager"]
    path = tmp_path / "明细.xlsx"
    book = Workbook()
    book.active.append(["流水", "日期", "金额"])
    for index in range(MAX_LOCATIONS + 1):
        book.active.append([index, "2026-09-31", 10])
    book.save(path)
    upload_calendar(manager, path, first=True)
    row = group(task, manager, "无效日期")
    assert row["count"] == MAX_LOCATIONS + 1
    assert len(manager.get(base(task)).json()["issues"][0]["rows"]) == MAX_LOCATIONS
    assert post(manager, task, row, "assign").is_success
    assert post(manager, task, group(task, manager, "无效日期"), "submit").is_success
    for i in range(2, MAX_LOCATIONS + 2):
        book.active[f"B{i}"] = "2026-09-30"
    last = f"B{MAX_LOCATIONS + 2}"
    book.active[last] = "日期待定"
    book.active[f"C{MAX_LOCATIONS + 2}"] = "2026-09-30"
    book.save(path)
    upload_calendar(manager, path)
    missing = group(task, manager, "无效日期")
    assert not missing["can_close"] and last in missing["blocker"]
    assert post(manager, task, missing, "close").status_code == 409
    book.active[last] = "2026-09-30"
    book.save(path)
    upload_calendar(manager, path)
    assert post(manager, task, group(task, manager, "无效日期"), "close").is_success


def test_reassignment_retains_unrepaired_positions_until_close(office, tmp_path):
    from test_period_quality import pack

    task, clients = office
    manager = clients["manager"]
    path = pack(tmp_path)
    upload_calendar(manager, path, first=True)
    assert post(manager, task, group(task, manager, "无效日期"), "assign").is_success

    book = load_workbook(path)
    book.active["B2"] = None
    book.active["C5"] = "2026-08-10"
    book.save(path)
    upload_calendar(manager, path)
    row = group(task, manager, "无效日期")
    assert row["count"] == 2
    assert post(manager, task, row, "assign", owner="复核人乙").is_success
    assert post(manager, task, group(task, manager, "无效日期"), "submit").is_success

    book.active["B4"] = "2026-09-30"
    book.active["D60"] = "2026年9月30日"
    book.save(path)
    upload_calendar(manager, path)
    blocked = group(task, manager, "无效日期")
    assert "B2" in blocked["blocker"]
    assert post(manager, task, blocked, "close").status_code == 409

    book.active["B2"] = "2026-09-30"
    book.save(path)
    upload_calendar(manager, path)
    assert post(manager, task, group(task, manager, "无效日期"), "close").is_success
