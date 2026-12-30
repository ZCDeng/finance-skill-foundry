"""All fixture data here is synthetic. Never use provider credentials or an external network."""
import csv
import io
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from foundry.billing_detail import BillingDetailStore
from foundry.finance_service import FinanceStore
from foundry.period_result import PeriodResultStore
from foundry.web.app import create_app
from test_billing_drill import PROPERTIES, RECEIPTS, RECEIVABLES
from test_period_results import META

PERIOD = {"period": "2026-08", "version": 1}
ROLES = ("admin", "manager", "analyst", "viewer")


def login(app, name):
    api = TestClient(app)
    response = api.get("/api/session", headers={"Authorization": "Bearer " + name})
    api.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return api


@pytest.fixture
def site(tmp_path):
    workspace = "scope-" + uuid4().hex
    accounts = {}
    for role in ROLES:
        accounts[role] = dict(workspace=workspace, id=role, role=role)
        accounts["east" + role] = dict(workspace=workspace, id="east" + role, role=role, organizations=["海口城市公司"])
    for name, orgs in (("project", ["椰林湾"]), ("both", ["海口城市公司", "三亚城市公司"]),
                       ("neither", ["北京"]), ("overlap", ["海口城市公司", "椰林湾"])):
        accounts[name] = dict(workspace=workspace, id=name, role="analyst", organizations=orgs)
    app = create_app(tmp_path, accounts=accounts)
    app.state.test_workspace = workspace
    app.state.test_var = tmp_path / "workspaces" / workspace / "var"
    return app


@pytest.fixture
def seeded(site, tmp_path):
    store = PeriodResultStore(site.state.test_var)
    path = tmp_path / "data.csv"
    path.write_text("organization,revenue,cost\n海口城市公司,120,90\n三亚城市公司,99001,92000\n")
    window = store.import_result([path], **META)
    service = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
    rev = service.analysis.save_analysis(dict(bindings={"f": window["snapshot_ids"][0]}, question="跨区分析",
                                               sql="select * from f"))
    run = service.analysis.run_analysis(rev["id"])
    def refs(index):
        return {key: dict(run_id=run["id"], row=index, column=key) for key in ("revenue", "cost")}
    proposal = service.finance_basis_propose({"items": refs(0), "entities": {"三亚城市公司": refs(1)}})
    service.finance_basis_confirm({"id": proposal["id"]}, by="manager")
    service.dashboard_save({"cards": [
        dict(kind="figure", title="三亚城市公司 99001", run_id=run["id"], state="accepted", accepted_by="manager",
             select={"match": {"organization": org}, "column": "revenue"})
        for org in ("海口城市公司", "三亚城市公司")
    ]})
    billing = BillingDetailStore(service.task, actor="manager")
    ids = {}
    for kind, lines in (("receivable", RECEIVABLES), ("receipt", RECEIPTS), ("property", PROPERTIES)):
        path = tmp_path / (kind + ".csv")
        path.write_text("\n".join(lines) + "\n")
        ids[kind] = billing.add(kind, [path], name="三亚城市公司")["id"]
        billing.confirm(ids[kind])
    billing.collection_run({**ids, "as_of": META["as_of"]})
    return site, service


def assert_private(response):
    assert response.status_code == 200, response.text
    for value in ("三亚城市公司", "99001", "海棠湾", "P3", "B4", "run_id", "source_rows", "task_id"):
        assert value not in response.text, response.text[:500]


def test_scoped_workspace_and_exports(seeded):
    site, service = seeded
    for role in ROLES:
        client = login(site, "east" + role)
        assert client.get("/api/scoped/periods").json() == {"periods": [PERIOD]}
        assert client.get("/api/tasks/" + service.task.id).status_code == 403
        assert client.get("/api/admin").status_code == 403
        assert client.get("/api/integrations/me").status_code == 200
        assert client.post("/api/integrations/alerts", json={}).status_code == 403
        for endpoint in ("integrations/figures", "scoped/analysis", "scoped/export"):
            response = client.get("/api/" + endpoint, params=PERIOD)
            assert_private(response)
            assert "120" in response.text
            if endpoint == "scoped/analysis":
                result = response.json()
                assert result["board"][0]["organization"] == "海口城市公司"
                assert bool(result["finance"]) == (role != "viewer")
                assert bool(result["collection"]) == (role != "viewer")
            if endpoint == "scoped/export":
                assert "仅含你可见的组织" in response.text
                assert len(list(csv.reader(io.StringIO(response.text)))) > 1
        answer = client.post("/api/scoped/ask", json={**PERIOD, "question": "海口城市公司的收入是多少？"})
        assert_private(answer)
        assert "120" in answer.text
        assert client.post("/api/scoped/ask", json={**PERIOD, "question": "三亚城市公司的收入是多少？"}).json()["answers"] == []
        assert client.post("/api/scoped/ask", json={**PERIOD, "question": "收入", "organizations": ["三亚城市公司"]}).status_code == 422
    member = login(site, "eastanalyst")
    both = login(site, "both")
    ranking = both.post("/api/scoped/ask", json={**PERIOD, "question":"营业收入最高的是哪家？"}).json()["answers"]
    assert [r["organization"] for r in ranking] == ["三亚城市公司"]
    hidden = ranking[0]["source_id"]
    assert member.post("/api/scoped/ask", json={**PERIOD,"question":"那成本呢？", "previous_source":hidden}).json()["answers"] == []
    source = member.post("/api/scoped/ask", json={**PERIOD, "question":"收入最高的是哪家？"}).json()["answers"][0]
    assert source["organization"] == "海口城市公司"
    follow = member.post("/api/scoped/ask", json={**PERIOD,"question":"那成本呢？","previous_source":source["source_id"]})
    assert_private(follow)
    assert [r["value"] for r in follow.json()["answers"]] == ["90"]
    denied = login(site, "neither")
    assert denied.get("/api/scoped/periods").json() == {"periods": []}
    assert denied.get("/api/scoped/analysis", params=PERIOD).status_code == 404
    assert denied.get("/api/scoped/export", params=PERIOD).status_code == 404
    assert login(site, "manager").get("/api/scoped/analysis", params=PERIOD).status_code == 403


def test_filtered_ledger_recomputes_before_drill_and_export(seeded):
    site, _ = seeded
    for name in ("eastmanager", "eastanalyst", "eastadmin", "eastviewer", "overlap", "project", "both"):
        client = login(site, name)
        def drill(*path, export=False):
            return client.post("/api/scoped/collection", json={**PERIOD, "path": path, "export": export})
        root = drill()
        if name == "eastviewer":
            assert root.status_code == 403
            continue
        if name == "both":
            assert root.json()["total"]["base"] == "700.00"
            assert root.json()["total"]["rate"] == "0.4429"
            assert {t["metric"]: t["value"] for t in client.get("/api/scoped/analysis", params=PERIOD).json()["totals"]}["revenue"] == "99121"
            continue
        assert_private(root)
        assert root.json()["total"]["base"] == ("200.00" if name == "project" else "400.00")
        assert drill("三亚城市公司").status_code == 404
        projects = drill("海口城市公司")
        assert_private(projects)
        assert ("观澜府" in projects.text) == (name != "project")
        if name == "project":
            assert drill("海口城市公司", "观澜府", export=True).status_code == 404
        for export in (False, True):
            flat = drill("海口城市公司", "椰林湾", export=export)
            if name == "eastadmin":
                assert flat.status_code == 403
                continue
            assert_private(flat)
            assert "P1" in flat.text
            bills = drill("海口城市公司", "椰林湾", "P1", export=export)
            assert_private(bills)
            assert "B1" in bills.text
            assert drill("海口城市公司", "椰林湾", "P3", export=export).status_code == 404


def test_workspace_policy_and_model_selection(site, monkeypatch):
    from foundry.agent_server import providers
    from foundry.task import TaskStore
    from foundry.web import audit
    from foundry.web.deps import Principal
    root = site.state.test_var
    catalogue = {"providers": [{"id": "host", "label": "本地推理", "apiKey": "synthetic-hidden",
                                 "models": [{"modelId": "small"}, {"modelId": "large"}]}]}
    monkeypatch.setattr(providers, "profiles", lambda var: catalogue)
    monkeypatch.setattr(providers, "install", lambda var, data: catalogue.update(data))
    manager = login(site, "manager")
    admin = login(site, "admin")
    assert "members" not in manager.get("/api/admin").json()
    assert "synthetic-hidden" not in admin.get("/api/admin").text
    change = dict(require_second_review=True, expected_version=0)
    storage = dict(trash_retention_days=7, expected_version=0)
    selection = dict(provider="host", model="large", expected_selection=None)
    for role in ROLES:
        api = login(site, role)
        if role not in ("admin", "manager"):
            assert api.get("/api/admin").status_code == 403
            assert api.post("/api/admin/approval", json=change).status_code == 403
        if role != "admin":
            assert api.post("/api/admin/storage", json=storage).status_code == 403
            assert api.post("/api/admin/models", json=selection).status_code == 403
    assert manager.post("/api/admin/approval", json=change).status_code == 200
    assert admin.post("/api/admin/approval", json=change).status_code == 409
    assert admin.post("/api/admin/storage", json=storage).status_code == 200
    assert admin.post("/api/admin/models", json={**selection, "model": "unknown"}).status_code == 422
    assert admin.post("/api/admin/models", json=selection).status_code == 200
    assert catalogue["selected"] == {"provider": "host", "model": "large"}
    assert admin.post("/api/admin/models", json=selection).status_code == 409
    task = TaskStore(root).create(title="复核策略")
    url = f"/api/tasks/{task.id}/finance/"
    assert manager.post(url + "finance-controls-list", json={}).json()["settings"]["require_second_review"]
    assert manager.post(url + "finance-control-settings-save", json={
        "expected_version": None, "require_second_review": False}).status_code == 409
    task.set_lifecycle_status("trashed")
    refused = manager.post("/api/bridge/taskPurge", json={"args": [task.id]})
    assert refused.status_code == 409 and "保留" in refused.text
    assert task.lifecycle_status() == "trashed"
    rows = audit.entries(Principal(root, "admin", role="admin", workspace_id=site.state.test_workspace))
    assert [row["user_id"] for row in rows] == ["manager", "admin", "admin"]
    assert audit.verify(rows) and all(r["actor"] == "human" for r in rows)


def test_identity_billing_and_manager_routes(site):
    from foundry.task import TaskStore
    from foundry.web.audit import entries, verify
    from foundry.web.deps import Principal
    root = site.state.test_var
    manager, author = login(site, "manager"), login(site, "analyst")
    task = TaskStore(root).create(title="人和助手")
    url = f"/api/tasks/{task.id}/billing/"
    candidate = dict(params={}, note="规则调整")
    proposal = author.post(url + "collection-caliber-propose", json=candidate)
    assert proposal.status_code == 200, proposal.text
    assert proposal.json()["proposed"]["identity"]["id"] == "analyst"
    for role in ("analyst", "admin", "viewer"):
        api = login(site, role)
        for command in ("detail-confirm", "collection-caliber-confirm"):
            assert api.post(url + command, json={}).status_code == 403
        for command in ("structure-acknowledge", "structure-proposal-confirm", "finance-controls-confirm",
                        "finance-adjustment-confirm", "finance-control-disposition-review", "dashboard-recompute"):
            assert api.post(url.replace("/billing/", "/finance/") + command, json={}).status_code == 403
    confirmed = manager.post(url + "collection-caliber-confirm", json={"version": 1, "expected_version": None})
    row = confirmed.json()["confirmed"]
    assert row["identity"]["id"] == "analyst" and row["confirmed_identity"]["id"] == "manager"
    from foundry.identity import current
    token = current.set(Principal(root, "manager", workspace_id=site.state.test_workspace))
    try:
        session = BillingDetailStore(task, actor="assistant", session_id="assistant-session")
        assert session.caliber_propose({})["proposed"]["identity"]["actor"] == "assistant"
    finally:
        current.reset(token)
    rows = entries(Principal(root, "admin", role="admin", workspace_id=site.state.test_workspace))
    assert verify(rows)
    assert [(r["user_id"], r["actor"]) for r in rows] == [
        ("analyst", "human"), ("manager", "human"), ("manager", "assistant")]


def test_structure_differences_name_sheet_column_and_nested_changes(site, monkeypatch):
    from foundry.task import TaskStore
    manager = login(site, "manager")
    task = TaskStore(site.state.test_var).create(title="结构")
    sheet = {"sheet": "收入表", "header_row": 2, "decision": "table",
             "preview": [{"text": "不要在差异中展示样本"}],
             "columns": [{"letter": "C", "role": "amount", "direction": "credit"}]}
    monkeypatch.setattr(FinanceStore, "_structure_proposals", lambda *args: [{"revision": 2, "sheets": [sheet]}])
    monkeypatch.setattr(FinanceStore, "_structure_confirmations", lambda *args: [])
    draft = {**sheet, "header_row": 1, "columns": [{"letter": "C", "role": "text", "direction": "debit"}]}
    response = manager.post(f"/api/tasks/{task.id}/finance/structure-proposal-confirm",
                            json={"revision": 1, "dataset_id": "test", "sheets": [draft]})
    assert response.status_code == 409
    differences = response.json()["detail"]["differences"]
    assert len(differences) == 3 and "不要在差异" not in response.text
    by_field = {item["field"]: item for item in differences}
    assert by_field["sheets.收入表.columns.C.role"]["current"] == "amount"
    assert by_field["sheets.收入表.columns.C.direction"]["submitted"] == "debit"
    assert by_field["sheets.收入表.header_row"]["label"] == "工作表 / 收入表 / 表头行"


def test_auto_recompute_claim_is_per_sealed_window(seeded, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from foundry.web.deps import Principal
    from foundry.web.routes.collaboration import recompute_after_confirmation
    from foundry.finance_basis import basis_state
    from foundry.web.audit import entries
    _, service = seeded
    user = Principal(service.task.store.var_root, "manager")
    window_id = service.task.meta()["period_result_id"]
    first = basis_state(service.task)
    attempts = []
    def compute(spec):
        attempts.append(spec)
        return {"recomputed": [], "failed": []}
    monkeypatch.setattr(service, "dashboard_recompute", compute)
    with ThreadPoolExecutor(5) as pool:
        futures = [pool.submit(recompute_after_confirmation, user, service, window_id, first["id"]) for _ in range(5)]
        for future in futures:
            future.result()
    ref = next(iter(first["items"].values()))
    proposal = service.finance_basis_propose({"items": {"revenue": {k: ref[k] for k in ("run_id", "row", "column")}}})
    service.finance_basis_confirm({"id": proposal["id"]})
    recompute_after_confirmation(user, service, window_id, proposal["id"])
    assert len(attempts) == 1
    rows = [r for r in entries(user) if r["action"] == "dashboard.recompute"]
    assert len(rows) == 1 and rows[0]["details"]["window_id"] == window_id


def test_aging_roles_and_project_restrictions(seeded, tmp_path):
    from foundry.owner_aging import OwnerAging
    site, service = seeded
    store = BillingDetailStore(service.task, actor="manager")
    path = tmp_path / "personal.csv"
    path.write_text("\n".join([RECEIVABLES[0] + ",客户性质", *(r + ",个人" for r in RECEIVABLES[1:])]) + "\n")
    receivable = store.add("receivable", [path], name="账龄应收")
    store.confirm(receivable["id"])
    store.caliber_confirm(params={"aging_scheme": "calendar"})
    OwnerAging(service.task).build({"receivable": receivable["id"]})
    for name in ("project", "eastanalyst", "eastmanager", "eastadmin", "eastviewer"):
        client = login(site, name)
        def aging(*path, export=False):
            return client.post("/api/scoped/aging", json={**PERIOD, "path": path, "export": export})
        if name == "eastviewer":
            assert aging().status_code == 403
            continue
        root = aging()
        assert_private(root)
        assert float(root.json()["summary"]["balance"]) == (40 if name == "project" else 90)
        assert_private(aging("海口城市公司", export=True))
        assert aging("三亚城市公司").status_code == 404
        if name == "eastadmin":
            assert aging("海口城市公司", "椰林湾").status_code == 403
            assert aging("海口城市公司", "椰林湾", "P1", export=True).status_code == 403
        else:
            assert "B2" in aging("海口城市公司", "椰林湾", "P1", export=True).text


def test_second_person_review_uses_authenticated_ids(site):
    from test_finance_control_dispositions import _broken
    site.state.accounts["other"] = dict(workspace=site.state.test_workspace, id="other", role="manager")
    root = site.state.test_var.parent
    root.mkdir(parents=True)
    task, _, _, _, _, control = _broken(root)
    first, second = login(site, "manager"), login(site, "other")
    assert first.post("/api/admin/approval", json={"require_second_review": True, "expected_version": 0}).is_success
    url = f"/api/tasks/{task.id}/finance/finance-control-disposition-"
    response = first.post(url + "save", json={"control_id": control["id"], "decision": "waived",
                                               "reason": "已核对", "decided_by_name": "forged"})
    assert response.status_code == 200, response.text
    decision = response.json()
    assert decision["decided_by_name"] == "manager" and decision["review_required"]
    assert first.post(url + "review", json={"id": decision["id"], "reviewer": "other"}).status_code == 422
    reviewed = second.post(url + "review", json={"id": decision["id"], "reviewer": "forged"}).json()
    assert reviewed["reviewer"] == reviewed["identity"]["id"] == "other"
    assert reviewed["decided_identity"]["id"] == "manager"


def test_preliminary_and_unsealed_windows_do_not_recompute(tmp_path, monkeypatch):
    from foundry.board_schedule import receipt_path
    from foundry.web.deps import Principal
    from foundry.web.routes.collaboration import recompute_after_confirmation
    from test_period_results import prepare, source
    store = PeriodResultStore(tmp_path / "var")
    window = store.import_result([source(tmp_path)], **{**META, "close_status": "preliminary_closed"})
    service = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
    proposal = prepare((store, window, service))
    service.finance_basis_confirm({"id": proposal["id"]})
    assert not receipt_path(service.task, window["id"]).exists()
    monkeypatch.setattr(service, "_dashboard", lambda: pytest.fail("unexpected calculation"))
    recompute_after_confirmation(Principal(store.var, "manager"), service, window["id"], proposal["id"])


def test_new_seal_rebinds_old_cards_without_restoring_old_runs_or_approvals(seeded, tmp_path):
    from foundry.period_view import PeriodView
    from foundry.board_schedule import receipt_path
    from foundry.period_result import read_json
    site, service = seeded
    store = PeriodResultStore(service.task.store.var_root)
    first = store.current(META["period"])
    before = service._dashboard()
    path = tmp_path / "data.csv"
    path.write_text("organization,revenue,cost\n海口城市公司,157,93\n三亚城市公司,120000,106000\n")
    window = store.import_result([path], **{**META, "close_status": "post_close_adjusted"})
    assert service._dashboard() is None
    assert read_json(receipt_path(service.task, window["id"]))["state"] == "awaiting_basis"
    rev = service.analysis.save_analysis({"bindings": {"f": window["snapshot_ids"][0]}, "question": "基数",
                                          "sql": "select * from f"})
    run = service.analysis.run_analysis(rev["id"])
    proposal = service.finance_basis_propose({"items": {"revenue": {"run_id": run["id"], "row": 0, "column": "revenue"}}})
    api = login(site, "manager")
    response = api.post("/api/period-results/" + window["id"] + "/basis/confirm", json={"id": proposal["id"]})
    assert response.status_code == 200, response.text
    assert response.json()["confirmed_identity"]["id"] == "manager"
    after = service._dashboard()
    receipt = read_json(receipt_path(service.task, window["id"]))
    assert after and len(after["cards"]) == 2, receipt
    assert after["period_result_id"] == window["id"]
    assert all(card["state"] == "pinned" and not card["accepted"] for card in after["cards"])
    assert len({c["run_id"] for c in after["cards"]}) == 1
    updated = service.analysis.get_run(after["cards"][0]["run_id"])
    assert updated["id"] != before["cards"][0]["run_id"]
    assert set(updated["bindings"].values()) == set(window["snapshot_ids"])
    assert str(updated["result"]["rows"][0]["revenue"]) == "157"
    assert PeriodView(service, first).dashboard()["id"] == before["id"]
    assert receipt["state"] == "completed" and len(receipt["recomputed"]) == 2
    assert not login(site, "eastanalyst").get("/api/scoped/analysis", params={**PERIOD,"version":2}).json()["board"]


def test_published_board_does_not_grant_bill_or_property_access(seeded):
    from foundry.web.routes.agent import viewer_text

    site, service = seeded
    assert "99001" in viewer_text(service.task, "看板")
    window = service.task.meta()["period_result_id"]
    revision = service.analysis.save_analysis(dict(bindings={"f": PeriodResultStore(service.task.store.var_root).get(window)["snapshot_ids"][0]},
        question="房产", sql="select organization, revenue, 'PRIVATE-UNIT' as property_id from f"))
    run = service.analysis.run_analysis(revision["id"])
    service.dashboard_save({"parent_id": service._dashboard()["id"], "cards": [
        dict(kind="figure", title="PRIVATE-UNIT 收入", run_id=run["id"], state="accepted", accepted_by="manager",
             select={"match":{"organization":"海口城市公司","property_id":"PRIVATE-UNIT"}, "column":"revenue"})
    ]})
    for role in ("admin", "viewer"):
        api = login(site, role)
        for response in (api.get("/api/period-results/" + window + "/view"),
                         api.get("/api/period-results/" + window + "/view?board_only=true"),
                         api.post(f"/api/tasks/{service.task.id}/finance/dashboard-read", json={})):
            assert response.status_code == 200 and "PRIVATE-UNIT" not in response.text
            assert not response.json()["dashboard"]["cards"]
        assert login(site, "east"+role).get("/api/scoped/periods").status_code == 200
    assert "PRIVATE-UNIT" in login(site, "analyst").get("/api/period-results/" + window + "/view").text
    for query in ("看板", "卡片", "PRIVATE-UNIT 收入"):
        assert viewer_text(service.task, query).startswith("只读查询未找到")


def test_authorized_projection_does_not_publish_an_old_basis_run_as_current(seeded):
    from foundry.finance_basis import basis_state
    site, service = seeded
    refs = basis_state(service.task)["items"]
    proposal = service.finance_basis_propose({"items": {"revenue": {k: refs["revenue"][k] for k in ("run_id","row","column")}}})
    service.finance_basis_confirm({"id":proposal["id"]})
    api = login(site, "eastanalyst")
    assert api.post("/api/scoped/collection", json=PERIOD).status_code == 404
    assert api.get("/api/scoped/analysis", params=PERIOD).json()["collection"] is None


def test_detail_mapping_and_audit_follow_members_not_claimed_actors(site):
    from web_helpers import call, create
    author, manager = login(site, "analyst"), login(site, "manager")
    tid = create(author)
    file = author.post("/api/files", files={"file": ("synthetic.csv", "\n".join(PROPERTIES)+"\n", "text/csv")})
    assert file.status_code == 200, file.text
    added = call(author, "billingAdd", tid, "property", [file.json()["path"]])
    assert added.status_code == 200 and added.json()["identity"]["id"] == "analyst"
    detail = added.json()
    spec = {"detail": detail["id"], "mapping": detail["proposal"]["mapping"], "identity": {"id": "forged"}}
    revised = call(author, "billingCall", tid, "detail-propose", spec)
    assert revised.status_code == 200 and revised.json()["proposal"]["identity"]["id"] == "analyst"
    assert call(author, "billingCall", tid, "detail-confirm", spec).status_code == 403
    signed = call(manager, "billingCall", tid, "detail-confirm", spec)
    assert signed.status_code == 200 and signed.json()["confirmation"]["identity"]["id"] == "manager"
    audit = manager.get("/api/admin/audit").json()
    assert audit["chain"] and [(r["user_id"], r["action"]) for r in audit["rows"][:3]] == [
        ("manager", "detail-confirm"), ("analyst", "detail-propose"), ("analyst", "detail-add")]


def test_role_only_update_preserves_existing_organization_grants(site):
    admin = login(site, "admin")
    response = admin.post("/api/admin/members/eastanalyst", json={"role": "viewer"})
    assert response.status_code == 200 and response.json()["organizations"] == ["海口城市公司"]
    client = login(site, "eastanalyst")
    assert client.get("/api/tasks").status_code == 403


def test_restricted_dashboard_only_uses_accepted_topic_cells(seeded):
    site, service = seeded
    store = PeriodResultStore(service.task.store.var_root)
    window = store.current("2026-08")
    topic = store.tasks.create(title="三亚城市公司私有资料")
    store.attach(window["id"], topic.id)
    reader = FinanceStore(topic, actor="manager").analysis
    revision = reader.save_analysis({"bindings":{"f":window["snapshot_ids"][0]},
                                     "question":"三亚城市公司", "sql":"select * from f order by revenue"})
    run = reader.run_analysis(revision["id"])
    manager, viewer = login(site, "manager"), login(site, "eastviewer")
    url = f"/api/period-results/{window['id']}/publications"
    body = {"task_id":topic.id, "kind":"run", "source_id":run["id"], "row":0, "column":"cost"}
    assert manager.post(url, json=body).is_success
    assert len(viewer.get("/api/scoped/analysis",params=PERIOD).json()["board"]) == 1
    assert manager.post(url, json={**body, "accept":True}).is_success
    response = viewer.get("/api/scoped/analysis",params=PERIOD)
    assert_private(response)
    assert len(response.json()["board"]) == 2
    assert {r["value"] for r in response.json()["board"]} == {"120", "90"}
    assert run["id"] not in response.text and topic.id not in response.text
