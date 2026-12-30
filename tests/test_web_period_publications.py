"""Topic evidence is projected onto exactly one report period and validated on export."""
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from foundry import dashboard_snapshot
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.period_result import PeriodResultStore
from foundry.web.app import create_app


@pytest.fixture
def setup_period(tmp_path):
    ws = uuid4().hex
    roles = ("manager", "analyst", "viewer")
    app = create_app(tmp_path, accounts={r: dict(workspace=ws, role=r, id=r) for r in roles})
    clients = {}
    for role in roles:
        c = TestClient(app)
        token = c.get("/api/session", headers={"Authorization":"Bearer "+role}).raise_for_status().json()
        c.headers["X-CSRF-Token"] = token["csrfToken"]
        clients[role] = c
    store = PeriodResultStore(tmp_path/"workspaces"/ws/"var")
    path = tmp_path/"pnl.csv"
    path.write_text("organization,value,other\nShanghai,230,90003\nBeijing,320,70003\n")
    window = store.import_result([path], period="2026-08", as_of="2026-08-31", currency="CNY", unit="元",
                                 close_status="external_closed", source_system="示例", imported_by="manager")
    task = store.tasks.create(title="收入专题")
    store.attach(window["id"],task.id)
    service = FinanceStore(task, actor="manager")
    a = service.analysis.save_analysis({"bindings":{"f":window["snapshot_ids"][0]},
                                        "question":"项目收入","sql":"select * from f order by value"})
    run = service.analysis.run_analysis(a["id"])
    return store,window,service,run,clients,"/api/period-results/"+window["id"]+"/publications"


def test_publication_requires_manager_and_approval_projects_only_one_number(setup_period):
    store,w,service,run,clients,url = setup_period
    data = dict(task_id=service.task.id, kind="run", source_id=run["id"], row=0, column="value")
    assert clients["analyst"].post(url,json=data).status_code == 403
    assert clients["manager"].post(url,json={**data,"row":9,"accept":True}).status_code == 422
    clients["manager"].post(url,json=data).raise_for_status()
    assert not clients["viewer"].get(url).json()["publications"]
    published = clients["manager"].post(url,json={**data,"accept":True}).raise_for_status().json()
    assert clients["manager"].post(url,json={**data,"accept":True}).json() == published
    response = clients["viewer"].get(url)
    assert "90003" not in response.text and "70003" not in response.text and "Beijing" not in response.text
    item, = response.json()["publications"]
    assert item["run_id"] == run["id"] and item["accepted"]
    projected = item["projection"]
    card = projected["card"]
    assert projected["run"]["result"]["rows"][0]["value"] == "230"
    assert card["accepted"]["by"] == "manager"
    task = store.tasks.get(w["task_id"])
    # The monthly board may contain only a topic publication.
    model = dict(version=1,board_id=w["id"],task=task.meta()["title"],period="2026-08",
                 figures=[dict(card_id=card["id"],title=card["title"],subject="上海",part="本期",
                               value=dict(text="230",negative=False),level=None,level_label="",beside=[],
                               note=card["note"],source=1,cell=dict(column="value",value="230"))],
                 charts=[],sources=[dict(n=1,card_id=card["id"],title=card["title"],run="A",lines=[])],
                 runs=[dict(key="A",run_id=card["run_id"],label="收入专题",computed="",files=[])],
                 beyond=[],left_out=dict(pinned=[],scenario=[]))
    exported = dashboard_snapshot.save(task,{"format":"xlsx","model":model},actor="manager")
    content = dashboard_snapshot.snapshot_path(task,exported["snapshot"]["id"]).read_bytes()
    wb = load_workbook(BytesIO(content))
    assert any(str(cell.value) in ("230","230.0") for sheet in wb for row in sheet for cell in row)
    model["figures"][0]["cell"]["value"] = "231"
    with pytest.raises(FoundryError):
        dashboard_snapshot.save(task,{"format":"xlsx","model":model},actor="manager")


def test_published_chart_and_accepted_card_are_bound_to_source(setup_period):
    store,w,service,run,clients,url = setup_period
    chart = service.chart_deliverable_save({"run_id":run["id"], "label":"项目排名"})
    card, = service.dashboard_save({"cards":[dict(kind="figure",state="accepted",run_id=run["id"],title="上海收入",
                        select={"column":"value","match":{"organization":"Shanghai"}})]})["cards"]
    for kind,src in (("chart",chart),("card",card)):
        clients["manager"].post(url,json=dict(task_id=service.task.id,kind=kind,source_id=src["id"],
                                  column="value",label="organization",accept=True)).raise_for_status()
    rows=clients["viewer"].get(url).json()["publications"]
    assert [r["projection"]["card"]["kind"] for r in rows]==["rank","figure"]
    assert "90003" not in str(rows)


def test_warning_link_reads_the_exact_archived_run_not_the_latest_one(setup_period):
    from foundry.collection_toolkit import _path
    from foundry.fsutil import write_json_atomic

    store, window, _, _, clients, _ = setup_period
    task = store.tasks.get(window["task_id"])
    url = f"/api/tasks/{task.id}/collection/advance"
    path = _path(task, "advance")
    old = dict(id=uuid4().hex, tool="advance", period_result_id=window["id"], result={"pdr":"0.55"})
    new = dict(old, id=uuid4().hex, result={"pdr":"0.20"})
    write_json_atomic(path.with_name(f"advance-{old['id']}.json"), old)
    write_json_atomic(path, new)
    query={"window_id":window["id"],"run_id":old["id"]}
    assert clients["manager"].get(url,params=query).json()["last"]["result"] == old["result"]
    assert clients["manager"].get(url,params={**query,"run_id":uuid4().hex}).status_code == 422
    assert clients["manager"].get(url,params={**query,"window_id":uuid4().hex}).status_code == 422
