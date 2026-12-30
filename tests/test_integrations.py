"""Exercise token boundaries and the serialized interface, including repeated deliveries."""
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from foundry import alerts, certified, import_channels, notifications
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.period_result import PeriodResultStore
from foundry.web.deps import Principal, principal
from foundry.web.routes import integrations, period_results


@pytest.fixture
def client(tmp_path, monkeypatch):
    workspace = "acme-" + uuid4().hex
    root = tmp_path / "workspaces" / workspace / "var"
    owner = Principal(root, "owner", "admin", workspace, "assistant")
    app = FastAPI()
    app.state.workspace = workspace
    app.state.root, app.state.accounts, app.state.local = tmp_path, {"sample": {"workspace": workspace}}, False
    app.dependency_overrides[principal] = lambda: owner
    app.include_router(integrations.machine_router, prefix="/api")
    app.include_router(integrations.router, prefix="/api")
    app.include_router(period_results.router, prefix="/api")
    events = []
    monkeypatch.setattr(integrations, "_audit", lambda *args: events.append(args))
    monkeypatch.delenv("FOUNDRY_DELIVERY_ENABLED", raising=False)

    @app.exception_handler(FoundryError)
    async def error(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    with TestClient(app) as api:
        yield api, owner, events


def issue(api, scope):
    response = api.post("/api/integrations/tokens", json=dict(name="月结", owner="owner", scope=scope))
    assert response.status_code == 200, response.text
    data = response.json()
    return {"Authorization": "Bearer " + str(data["token"])}, data


PARAMS = dict(period="2026-08", as_of="2026-08-31", currency="CNY", unit="元", close_status="external_closed")


def upload(api, headers, value="10", **params):
    return api.post(f"/api/integrations/{api.app.state.workspace}/push", headers=headers, data={**PARAMS, **params},
                    files={"files": ("pnl.csv", ("revenue,organization\n" + value + ",上海\n").encode())})


def test_scoped_push_retry_and_revocation(client):
    api, user, audit = client
    push, token = issue(api, "push")
    read, _ = issue(api, "certified")
    result = upload(api, push)
    assert result.status_code == 200, result.text
    assert upload(api, push).json()["duplicate"]
    assert upload(api, push, "11").json()["version"] == 2
    assert upload(api, push, "12", currency=" ").status_code == 422
    assert len(PeriodResultStore(user.var).windows()) == 2
    inbox = api.get("/api/integrations/me").json()["inbox"]
    assert [m["kind"] for m in inbox] == ["import_failed", "period_imported", "period_imported"]
    assert token["token"] not in (user.var / "integrations/state.json").read_text()
    assert api.get("/api/integrations/other/certified?period=2026-08", headers=read).status_code == 403
    assert api.get(f"/api/integrations/{api.app.state.workspace}/certified?period=2026-08", headers=push).status_code == 403
    assert upload(api, read).status_code == 403
    assert api.post("/api/integrations/revoke", json={"id": token["id"]}).status_code == 200
    assert upload(api, push).status_code == 403
    assert len(audit) >= 3


def test_certification_scope_dedup_and_alerts(client, monkeypatch):
    api, user, _ = client
    push, _ = issue(api, "push")
    read, _ = issue(api, "certified")
    assert upload(api, push).status_code == 200
    store = PeriodResultStore(user.var)
    w = store.windows()[0]
    manager = Principal(user.var, "manager", "manager", user.workspace_id)
    task = store.tasks.get(w["task_id"])
    service = FinanceStore(task, actor="manager")
    analysis = service.analysis
    revision = analysis.save_analysis(dict(bindings={"f": w["snapshot_ids"][0]}, question="收入", sql="select * from f"))
    run = analysis.run_analysis(revision["id"])
    proposal = service.finance_basis_propose({"auto": True})
    endpoint = f"/api/integrations/{api.app.state.workspace}/certified?period=2026-08&version=1"
    assert not api.get(endpoint, headers=read).json()["figures"]
    service.finance_basis_confirm({"id": proposal["id"]}, by="经理")
    basis = api.get(endpoint, headers=read).json()["figures"]
    assert [f["kind"] for f in basis] == ["basis"]
    with pytest.raises(FoundryError):
        alerts.create(manager, {**basis[0], "operator": "gt", "threshold": "1"})
    card = dict(kind="figure", title="收入", run_id=run["id"], state="accepted", accepted_by="经理",
                select={"match": {}, "column": "revenue"})
    service.dashboard_save({"cards": [card]})
    a = api.get(endpoint, headers=read)
    assert a.content == api.get(endpoint, headers=read).content
    assert len(a.json()["figures"]) == 2
    assert "收入" in api.get(endpoint + "&format=csv", headers=read).text
    assert not certified.figures(user.var, w["period"], 1, organizations=("北京",))
    signed = next(f for f in a.json()["figures"] if f["kind"] == "card")
    assert certified.figures(user.var, w["period"], 1, source_id=signed["source_id"])[0]["source"]["run_id"] == run["id"]
    alerts.create(manager, {**signed, "operator": "lt", "threshold": "11"})
    with notifications.change(user.var) as state:
        state["subscriptions"]["viewer"] = dict(events=["alert"], role="viewer", organizations=["北京"])
        state["subscriptions"]["exec"] = dict(events=["alert"], role="viewer", organizations=["上海"], external=True)
        state["channels"]["exec"] = dict(approved_by="manager", kind="email", address="test@example.org")
    sent = []
    monkeypatch.setattr(notifications, "_send", lambda *args: sent.append(args))
    alerts.evaluate(user.var, w)
    alerts.evaluate(user.var, w)
    inbox = [m for m in notifications.settings(user.var)["deliveries"] if m["kind"] == "alert"]
    assert sorted(m["recipient"] for m in inbox) == ["exec", "manager"] and not sent


def test_mounted_directory_replays_once_and_cannot_escape(client):
    import json
    api, user, _ = client
    _, channel = issue(api, "inbox")
    batch = user.var / "integrations/incoming" / channel["id"] / "01"
    batch.mkdir(parents=True)
    (batch / "file.csv").write_text("a,b\n1,2\n")
    manifest = batch / "manifest.json"
    manifest.write_text(json.dumps(dict(**PARAMS, files=["file.csv"])))
    assert not import_channels.scan(user.var, channel)[0]["duplicate"]
    assert import_channels.scan(user.var, channel)[0]["duplicate"]
    manifest.write_text(json.dumps(dict(**PARAMS, files=["../file.csv"])))
    with pytest.raises(FoundryError):
        import_channels.scan(user.var, channel)


def test_subscriptions_require_optin_and_approval(client, monkeypatch):
    api, user, _ = client
    calls = []
    monkeypatch.setattr(notifications, "_send", lambda *args: calls.append(args))
    monkeypatch.setenv("FOUNDRY_DELIVERY_ENABLED", "1")
    data = {"recipient": user.id, "kind": "wecom", "address": "http://127.0.0.1/"}
    assert api.post("/api/integrations/channels", json=data).status_code == 422
    assert api.post("/api/integrations/subscriptions", json={"events": ["report_published"], "external": True}).is_success
    data["address"] = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=example"
    assert api.post("/api/integrations/channels", json=data).is_success
    notifications.notify(user.var, "report_published", "one", period="2026-08")
    assert not calls
    assert api.post("/api/integrations/approve", json={"id": user.id}).status_code == 403
    api.app.dependency_overrides[principal] = lambda: Principal(user.var, "manager", "manager", user.workspace_id)
    assert api.post("/api/integrations/approve", json={"id": user.id}).is_success
    for _ in range(2):
        notifications.notify(user.var, "report_published", "two", period="2026-08")
    assert len(calls) == 1


def test_reference_is_selectable_but_separate_from_same_month_and_viewer_sees_only_status(client):
    from foundry.fsutil import write_json_atomic
    from foundry.sample_marker import marker_path
    from foundry.task import TaskStore

    api, user, _ = client
    task = TaskStore(user.var).create(title="独立参考结果", period="2026-08")
    wid = uuid4().hex
    write_json_atomic(marker_path(task), {"sample": True, "ready": True, "kind": "reference"})
    write_json_atomic(task.root / "sample_period/window.json", dict(id=wid, sample=True, version=1,
                      task_id=task.id, snapshot_ids=[], **PARAMS))
    write_json_atomic(task.root / "sample_period/basis.json",
                      [{"status": "confirmed", "items": {"ar_gross": {"value": "12345"}}, "id": uuid4().hex}])
    header, _ = issue(api, "push")
    assert upload(api, header).json()["version"] == 1
    rows = api.get("/api/period-results").json()
    assert [w["version"] for w in rows["windows"]] == [1, 0]
    assert rows["windows"][0]["previous_id"] is None
    assert rows["windows"][1]["task_id"] == task.id
    assert certified.select_window(user.var, "2026-08", None)["version"] == 1
    assert certified.select_window(user.var, "2026-08", 0)["id"] == wid
    api.app.dependency_overrides[principal] = lambda: Principal(user.var, "read", "viewer", user.workspace_id, "assistant")
    url = "/api/period-results/" + wid
    assert api.get(url + "/basis").json() == {"status": "confirmed", "pending": [], "fields": {}, "items": {}}
    assert api.get(url + "/aging?level=property").status_code == 403
    assert api.get(url + "/aging?level=bill").status_code == 403
    assert api.get(url + "/aging/base").status_code == 403
    assert api.get(url + "/owners").status_code == api.get(url + "/publications").status_code == 200


def test_new_example_replaces_only_the_version_zero_choice(client):
    from foundry.fsutil import write_json_atomic
    from foundry.period_result import PeriodResultStore
    from foundry.sample_marker import marker_path
    from foundry.task import TaskStore

    api, user, _ = client
    ids = {}
    for version in (3, 2):
        task = TaskStore(user.var).create(title=f"示例 {version}", period="2026-08")
        ids[version] = uuid4().hex
        write_json_atomic(marker_path(task), {"sample": True, "ready": True, "kind": "reference", "version": version})
        write_json_atomic(task.root / "sample_period/window.json", dict(id=ids[version], sample=True, version=1,
                          task_id=task.id, snapshot_ids=[], **PARAMS))
    windows = api.get("/api/period-results").json()["windows"]
    assert [w["id"] for w in windows if w["sample"]] == [ids[3]]
    assert certified.select_window(user.var, "2026-08", 0)["id"] == ids[3]
    assert PeriodResultStore(user.var).resolve(ids[2])["id"] == ids[2]


def test_rank_limit_applies_to_visible_rows_without_renumbering_evidence():
    card = dict(kind="rank", state="accepted", run_id="r", accepted={"run_id": "r"},
                select={"label": "name", "column": "revenue", "limit": 1})
    rows = [
        {"organization": "北京", "revenue": 99, "name": "北"},
        {"organization": "上海", "revenue": 11, "name": "东"},
        {"organization": "上海", "revenue": 23, "name": "南"},
    ]
    run = {"result": {"rows": rows}}
    assert list(certified.card_cells(card, run)) == [(0, "revenue", rows[0])]
    assert list(certified.card_cells(card, run, organizations={"上海"})) == [(2, "revenue", rows[2])]
    assert not list(certified.card_cells(card, run, organizations={"深圳"}))


def test_latest_channel_activity_tracks_duplicate_attempts_without_exposing_keys(client):
    api,user,_=client
    one,t1=issue(api,"push")
    two,t2=issue(api,"push")
    first=upload(api,one).raise_for_status().json()
    second=upload(api,two).raise_for_status().json()
    assert first["id"]==second["id"] and second["duplicate"]
    response=api.get("/api/integrations/imports/latest")
    assert response.status_code==200
    assert t1["token"] not in response.text and t2["token"] not in response.text and "digest" not in response.text
    records={r["id"]:r for r in response.json()["channels"]}
    assert records[t1["id"]]["latest"]["status"]=="ok"
    assert records[t2["id"]]["latest"]["duplicate"] and records[t2["id"]]["latest"]["version"]==1
    assert upload(api,two,"12",currency=" ").status_code==422
    assert next(r for r in api.get("/api/integrations/imports/latest").json()["channels"] if r["id"]==t2["id"])["latest"]["status"]=="blocked"
    api.app.dependency_overrides[principal]=lambda: Principal(user.var,"reader","viewer",user.workspace_id)
    assert api.get("/api/integrations/imports/latest").status_code==403


def test_confirmed_advance_alert_is_deduplicated_and_does_not_cross_scope(tmp_path):
    from foundry.task import TaskStore
    task=TaskStore(tmp_path/"var").create(title="预收",period="2026-08")
    with notifications.change(task.store.var_root) as state:
        for member,scope in (("lead",[]),("limited",["上海"])):
            state["subscriptions"][member]={"events":["advance_warning"],"role":"manager","organizations":scope}
    row={"level":"业态","segment":"住宅","month":"2026-08","pdr":"0.5123","warning":True}
    item=dict(id=uuid4().hex,as_of="2026-08-31",result={"groups":[row]},data_version="x")
    notifications.advance_warnings(task,item)
    assert not notifications.settings(task.store.var_root)["deliveries"]
    item["result"]["threshold_version"]=1
    for _ in range(2):
        notifications.advance_warnings(task,item)
    delivery,=notifications.settings(task.store.var_root)["deliveries"]
    assert delivery["recipient"]=="lead" and "51.23%" in delivery["text"]
    assert "advance" in delivery["link"] and delivery["status"]=="inbox"


def test_monthly_report_notice_links_to_signed_version_only(client):
    api, user, _ = client
    header, _ = issue(api, "push")
    assert upload(api, header).status_code == 200
    store = PeriodResultStore(user.var)
    window = store.windows()[0]
    task = store.tasks.get(window["task_id"])
    with notifications.change(user.var) as state:
        state["subscriptions"]["exec"] = dict(events=["report_published"], role="viewer")
        state["subscriptions"]["restricted"] = dict(events=["report_published"], role="viewer",organizations=["上海"])
    record = dict(id="f"*32,title="八月经营情况",published_by="mei",fact_ids=["a","b"],body="not signed summary")
    notifications.publish_event(user, task, "report_published", record)
    sent, = [m for m in notifications.settings(user.var)["deliveries"] if m["kind"]=="report_published"]
    assert sent["recipient"] == "exec" and "八月经营情况" in sent["text"] and "mei" in sent["text"]
    assert "not signed summary" not in sent["text"]
    assert sent["link"]==f"/w/{user.workspace_id}/p/2026-08/reports/drafts?version=1&report={record['id']}"
