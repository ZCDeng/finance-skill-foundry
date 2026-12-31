"""Two real, revised statements in one monthly task, read through authenticated HTTP."""
from decimal import Decimal
from io import BytesIO
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import openpyxl
import pytest

from foundry.finance_basis import basis_state, confirmed_basis
from foundry.analysis_visibility import thread
from foundry.errors import FoundryError
from foundry.identity import current
from foundry.web.deps import Principal
from foundry.finance_service import FinanceStore
from foundry.report_collaboration import WorkingCopy
from foundry.task import TaskStore
from foundry.web.app import create_app


def ok(response):
    assert response.status_code == 200, response.text[:240]
    return response.json()


@pytest.fixture
def workspace(tmp_path):
    return create_workspace(tmp_path, uuid4().hex)


def create_workspace(tmp_path, workspace_id="north"):
    accounts = {role: {"workspace": workspace_id, "id": role, "role": role}
                for role in ("manager", "analyst", "viewer", "admin")}
    accounts["other"] = {**accounts["manager"], "workspace": uuid4().hex}
    accounts["limited"] = {**accounts["viewer"], "organizations": ["华北"]}
    app = create_app(tmp_path, accounts=accounts)
    users = {}
    for key in accounts:
        c = TestClient(app)
        c.headers["X-CSRF-Token"] = ok(c.get("/api/session", headers={"Authorization": "Bearer " + key}))["csrfToken"]
        users[key] = c
    return users, TaskStore(tmp_path / "workspaces" / workspace_id / "var")


def statement(workspace, revenue):
    users, tasks = workspace
    book = openpyxl.Workbook()
    book.active.title = "利润表"
    for row in (["科目名称", "实际金额", "预算金额"], ["营业收入", revenue, 90],
                ["营业成本", 60, 52], ["期间费用", 11, 10]):
        book.active.append(row)
    pack = BytesIO()
    book.save(pack)
    window = ok(users["manager"].post("/api/period-results/import", files={"files": ("pnl.xlsx", pack.getvalue())},
        data={"period": "2026-08", "as_of": "2026-08-31", "currency": "CNY", "unit": "元",
              "close_status": "external_closed", "source_system": "独立账套",
              "column_roles": json.dumps({"利润表": {"A": "account_name", "B": "actual", "C": "budget"}})}))
    finance = FinanceStore(tasks.get(window["task_id"]), actor="manager")
    sid = next(d["id"] for d in finance.analysis.published_datasets()
               if d["id"] in window["snapshot_ids"] and d["name"] == "利润表")
    ctx = finance.save_context({"name": "利润", "bindings": {"pnl": sid}})
    run = finance.run_metric({"context_id": ctx["id"], "metric": {"kind": "management_pnl"}})
    assert run["execution_status"] == "succeeded"
    return window, finance, run


def sign(finance, run, label):
    draft = finance.analysis.save_draft({"title": label, "run_ids": [run["id"]], "body": "签发内容 " + label})
    copy = WorkingCopy(finance.analysis, draft["id"], "manager")
    copy.review(draft["content_hash"], True)
    copy.publish(draft["content_hash"])
    return draft


def approve_card(finance, run, label):
    board = finance.dashboard_save({"parent_id": None, "cards": [
        {"kind": "figure", "title": label, "state": "pinned", "run_id": run["id"],
         "select": {"match": {"scenario": "actual"}, "column": "profit"}}]})
    return finance.dashboard_save({"parent_id": board["id"], "cards": [{**board["cards"][0], "state": "accepted"}]})


def test_basis_changes_refresh_the_monthly_task_only_after_success(workspace, monkeypatch):
    from unittest.mock import AsyncMock

    users, _ = workspace
    window, _, _ = statement(workspace, 100)
    changes = users["manager"].app.state.changes
    emit = AsyncMock(wraps=changes.changed)
    monkeypatch.setattr(changes, "changed", emit)
    url = f"/api/period-results/{window['id']}/basis"
    proposal = ok(users["analyst"].post(url + "/propose", json={"auto": True}))
    assert users["analyst"].post(url + "/confirm", json={"id": proposal["id"]}).status_code == 403
    ok(users["manager"].post(url + "/confirm", json={"id": proposal["id"]}))
    assert [(user.id, tid, kind) for user, tid, kind in (call.args for call in emit.await_args_list)] == [
        ("analyst", window["task_id"], "refresh"), ("manager", window["task_id"], "refresh")]


def test_reproposal_keeps_effective_basis_until_manager_approval(workspace):
    users, _ = workspace
    w, finance, run = statement(workspace, 100)
    url = f"/api/period-results/{w['id']}/basis"
    proposal = ok(users["analyst"].post(url + "/propose", json={"auto": True}))
    assert ok(users["manager"].get(url))["status"] == "proposed"
    ok(users["manager"].post(url + "/confirm", json={"id": proposal["id"]}))
    # A second, net-of-adjustment calculation from the same actual cell.
    revised = finance.analysis.save_analysis({
        "theme": "finance", "question": "按八折净额计算收入", "bindings": run["bindings"],
        "sql": "select cast(actual as decimal(12,2))*0.8 as revenue from pnl "
               "where management_account='revenue' and scenario='actual'"})
    adjusted = finance.analysis.run_analysis(revised["id"])
    replacement = ok(users["analyst"].post(url + "/propose", json={"auto": True}))
    assert replacement["id"] != proposal["id"]
    for active in (ok(users["manager"].get(url)), basis_state(finance.task)):
        assert active["status"] == "confirmed" and active["id"] == proposal["id"]
        assert active["proposal"]["id"] == replacement["id"]
        assert active["items"]["revenue"]["run_id"] == run["id"]
        assert active["proposal"]["items"]["revenue"]["run_id"] == adjusted["id"]
        assert Decimal(active["items"]["revenue"]["value"]) == 100
        assert Decimal(active["proposal"]["items"]["revenue"]["value"]) == 80
        assert active["pending"] == []
    assert confirmed_basis(finance.task)["id"] == proposal["id"]
    scenario = finance.save_scenario({"kind": "collection_health", "context_id": run["finance_context_id"],
        "inputs": {"entities": [{"name": "集团", "values": {
            "revenue": {"basis": "revenue"}, "cost": {"basis": "cost"}}}]}})
    before = finance.run_scenario({"scenario_id": scenario["id"]})
    assert before["finance_basis_id"] == proposal["id"]
    assert Decimal(next(r["value"] for r in before["result"]["rows"] if r["metric_key"] == "gross_margin")) == 40
    assert users["analyst"].post(url + "/confirm", json={"id": replacement["id"]}).status_code == 403
    assert "proposal" not in ok(users["viewer"].get(url))
    ok(users["manager"].post(url + "/confirm", json={"id": replacement["id"]}))
    active = ok(users["manager"].get(url))
    assert active["id"] == replacement["id"] and not active.get("proposal")
    assert [h["id"] for h in active["history"]] == [proposal["id"], replacement["id"]]
    assert finance.analysis.get_run(before["id"])["basis_outdated"]
    after = finance.run_scenario({"scenario_id": scenario["id"]})
    assert after["finance_basis_id"] == replacement["id"]
    assert Decimal(next(r["value"] for r in after["result"]["rows"] if r["metric_key"] == "gross_margin")) == 25


def test_calculation_choices_are_bound_to_the_window_and_exclude_scenario_inputs(workspace):
    users, _ = workspace
    revisions = []
    for revenue in (100, 180):
        window, service, run = statement(workspace, revenue)
        context = run["finance_context_id"]
        saved = service.save_scenario({"kind": "driver_model", "context_id": context,
                                       "inputs": {"template_id": "model", "notes": "private scenario assumptions"}})
        revisions.append((window, context, saved))
    for window, context, saved in revisions:
        url = f"/api/period-results/{window['id']}/view"
        for role in ("manager", "analyst"):
            choices = ok(users[role].get(url))["calculation_options"]
            assert set(choices) == {"contexts", "scenarios"}
            (item,) = choices["contexts"]
            assert item["id"] == context and set(item["bindings"].values()) <= set(window["snapshot_ids"])
            assert set(item) == {"id", "name", "bindings", "scopes"}
            (scenario,) = choices["scenarios"]
            assert scenario["id"] == saved["id"] and scenario["context_id"] == context
            assert scenario["template_id"] == "model" and "inputs" not in scenario
            assert "private scenario assumptions" not in json.dumps(choices)
        for role in ("admin", "viewer"):
            assert "calculation_options" not in ok(users[role].get(url))
        assert "calculation_options" not in ok(users["manager"].get(url + "?board_only=true"))


def test_same_task_two_windows_keep_sources_boards_and_publications(workspace):
    users, _ = workspace
    versions = []
    for revenue in (100, 180):
        window, finance, run = statement(workspace, revenue)
        label = "本期利润" + str(revenue)
        owner_url = f"/api/period-results/{window['id']}/owners"
        if versions:
            assert ok(users["manager"].get(owner_url))["owners"]["import"] == "负责人100"
        ok(users["manager"].post(owner_url, json={"step": "import", "owner": "负责人" + str(revenue)}))
        report = sign(finance, run, label)
        finance.analysis.save_draft({"body": "私有草稿" + label})
        board = approve_card(finance, run, label)
        versions.append((window, run, board, report))
    assert versions[0][0]["task_id"] == versions[1][0]["task_id"]
    for i in (0, 1, 0):
        window, run, board, report = versions[i]
        url = f"/api/period-results/{window['id']}/view"
        owner_url = f"/api/period-results/{window['id']}/owners"
        assert ok(users["manager"].get(owner_url))["owners"]["import"] == ["负责人100", "负责人180"][i]
        view = ok(users["manager"].get(url))
        state = view["state"]
        assert [r["id"] for r in state["runs"]] == [run["id"]]
        assert {d["id"] for d in state["datasets"]} == set(window["snapshot_ids"])
        assert not state["superseded_datasets"]
        assert len(state["drafts"]) == 2
        assert [d["id"] for d in state["drafts"] if d["publication_status"] == "published"] == [report["id"]]
        assert [r["id"] for r in view["reports"]] == [report["id"]]
        assert view["dashboard"]["id"] == board["id"]
        assert ok(users["manager"].get(url + "?board_only=true")) == {"dashboard": view["dashboard"]}
        assert {r["scenario"]: Decimal(r["profit"]) for r in state["runs"][0]["result"]["rows"]} == {
            "actual": [29, 109][i], "budget": 28}
        assert versions[1-i][1]["id"] not in json.dumps(view)
        for role in ("viewer", "admin"):
            public = ok(users[role].get(url))
            assert public["state"]["datasets"] == [] and public["state"]["analyses"] == []
            assert [d["id"] for d in public["state"]["drafts"]] == [report["id"]]
            assert "私有草稿" not in str(public)
            assert [r["id"] for r in public["reports"]] == [report["id"]]
            assert "claims" not in public["reports"][0]
            assert public["dashboard"]["cards"][0]["run_id"] == run["id"]
            assert ok(users[role].get(url + "?board_only=true")) == {"dashboard": public["dashboard"]}
            assert [r["id"] for r in public["state"]["runs"]] == [run["id"]]
            assert set(public["state"]["runs"][0]["result"]["rows"][0]) <= {"unit", "scenario", "profit"}
        assert users["limited"].get(url).status_code == 403
        assert users["limited"].get(url + "?board_only=true").status_code == 403
        assert users["other"].get(url).status_code >= 400
    assert finance.task.meta()["period_result_id"] == versions[1][0]["id"]
    with pytest.raises(FoundryError, match="当前期间版本"):
        finance.dashboard_save({"parent_id": versions[1][2]["id"], "cards": [
            {"kind":"figure", "run_id":versions[0][1]["id"], "title":"旧版混入",
             "select":{"match":{"scenario":"actual"}, "column":"profit"}}]})
    assert finance._dashboard()["id"] == versions[1][2]["id"]


def test_version_filter_still_honors_private_threads_and_approved_cells(workspace):
    users, _ = workspace
    w, finance, run = statement(workspace, 100)
    token = thread.set({"taskId": finance.task.id, "shared": False, "sessionId": "personal", "owner": "analyst"})
    var = finance.task.store.var_root
    owner = current.set(Principal(var, "analyst", role="analyst", workspace_id=var.parent.name))
    try:
        rev = finance.analysis.save_analysis({"theme": "finance", "question": "私人测算", "bindings": run["bindings"],
                                              "sql": "select 42 as revenue from pnl limit 1"})
        private = finance.analysis.run_analysis(rev["id"])
        finance.analysis.save_draft({"title": "私人报告", "body": "请勿公开", "run_ids": [private["id"]]})
    finally:
        thread.reset(token)
        current.reset(owner)
    url = f"/api/period-results/{w['id']}/view"
    own = ok(users["analyst"].get(url))
    assert private["id"] in str(own) and "私人报告" in str(own)
    proposal = users["analyst"].post(f"/api/period-results/{w['id']}/basis/propose",
        json={"items": {"revenue": {"run_id": private["id"], "row": 0, "column": "revenue"}}})
    assert proposal.status_code >= 400
    assert private["id"] not in str(ok(users["manager"].get(f"/api/period-results/{w['id']}/basis")))
    for role in ("manager", "viewer", "admin"):
        view = ok(users[role].get(url))
        assert private["id"] not in str(view) and "私人" not in str(view)


def test_collection_controls_and_run_labels_follow_their_version(workspace, tmp_path):
    from test_period_results import billing
    users, _ = workspace
    w, finance, run = statement(workspace, 100)
    approved = finance.finance_basis_confirm({"id": finance.finance_basis_propose({"auto": True})["id"]})
    rev = finance.analysis.save_analysis({"theme": "operations", "question": "按本期口径计算",
                                         "bindings": run["bindings"], "sql": "select * from pnl"})
    operations = finance.analysis.run_analysis(rev["id"])
    details = billing((None, w, finance), tmp_path)
    ids = {meta["kind"]: meta["id"] for meta in details.list()}
    collection = details.collection_run({**ids, "as_of": "2026-08-31"})
    assert collection["finance_basis_id"] == approved["id"]
    sheet = next(d for d in finance.analysis.published_datasets()
                 if d["id"] in w["snapshot_ids"] and d["name"] == "pnl.xlsx")

    def side(cell):
        return {"dataset_id": sheet["id"], "source_hash": sheet["source_hash"], "sheet": "利润表", "range": cell}

    finance.finance_controls_save({"confirm": True, "controls": [
        {"kind": "tie_out", "label": "收入预实核对", "left": side("B2"), "right": side("C2")}]})
    finance.finance_controls_run({})
    second, finance, _ = statement(workspace, 180)
    details.caliber_confirm(params={"aging_scheme": "months"})
    later = details.add("receipt", [tmp_path / "receipt.csv"], name="第二版收款")
    finance.finance_basis_confirm({"id": finance.finance_basis_propose({"auto": True})["id"]})
    old = ok(users["manager"].get(f"/api/period-results/{w['id']}/view"))
    new = ok(users["manager"].get(f"/api/period-results/{second['id']}/view"))
    assert old["collection"] and not new["collection"]
    assert any("收入预实核对" in t["text"] for t in old["progress"]["todo"])
    assert "收入预实核对" not in str(new["progress"])
    before = next(r for r in old["state"]["runs"] if r["id"] == operations["id"])
    assert before["finance_basis_id"] == approved["id"] and not before.get("basis_outdated")
    assert operations["id"] not in str(new)
    old_url = f"/api/period-results/{w['id']}/billing"
    old_billing = ok(users["analyst"].get(old_url))
    new_billing = ok(users["manager"].get(f"/api/period-results/{second['id']}/billing"))
    assert [r["id"] for r in old_billing["runs"]] == [collection["id"]]
    assert not new_billing["runs"]
    assert {d["id"] for d in old_billing["details"]} == set(ids.values())
    assert [d["id"] for d in new_billing["details"]] == [later["id"]]
    assert old_billing["caliber"]["confirmed"]["version"] != new_billing["caliber"]["confirmed"]["version"]
    assert users["viewer"].get(old_url).status_code == 403
    billing_url = f"/api/tasks/{w['task_id']}/billing/"
    mismatch = users["manager"].post(billing_url+"collection-run-read",
        json={"run":collection["id"],"period_result_id":second["id"]})
    assert mismatch.status_code == 404
    stale = users["manager"].post(billing_url+"collection-caliber-confirm",
        json={"params":{"aging_scheme":"calendar"},"period_result_id":w["id"],
              "expected_version":new_billing["caliber"]["confirmed"]["version"]})
    assert stale.status_code == 409


def test_version_comparison_only_projects_explicit_same_month_approved_values(workspace):
    users, _ = workspace
    old, _, _ = statement(workspace, 100)
    analyst, manager = users["analyst"], users["manager"]

    def approve(window):
        prefix = f"/api/period-results/{window['id']}/basis"
        prop = ok(analyst.post(prefix + "/propose", json={"auto": True}))
        ok(manager.post(prefix + "/confirm", json={"id": prop["id"]}))

    approve(old)
    new, _, _ = statement(workspace, 120)
    path = f"/api/period-results/{new['id']}/basis/compare/"
    assert analyst.get(path + old["id"]).status_code == 422
    approve(new)
    for role in ("viewer", "admin", "limited"):
        assert users[role].get(path + old["id"]).status_code == 403
    assert manager.get(path + new["id"]).status_code == 422
    diff = ok(analyst.get(path + old["id"]))
    assert 'snapshot_ids' not in str(diff) and 'run_id' not in str(diff)
    assert any(float(row["delta"]) == 20 for row in diff["evidence"]["items"] if row["delta"])
    receipt = ok(analyst.post(f"/api/tasks/{new['task_id']}/assistant-context", json={
        "scene": "variance", "periodResultId": new["id"],
        "refs": [{"kind": "basis_comparison", "beforePeriodId": old["id"]}],
    }))
    assert receipt["labels"] == [diff["label"]]
    assert receipt["fingerprint"] and "只读" in "".join(receipt["warnings"])
