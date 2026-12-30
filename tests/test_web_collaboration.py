import asyncio
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from foundry.errors import FoundryError
from foundry.task import TaskStore
from foundry.web import audit
from foundry.web.app import create_app
from foundry.web.deps import Principal
from foundry.web.routes.collaboration import Changes, Operation, modify, read_cards
from test_dashboards import _board, _gap, _rank
from web_helpers import call, client, create


def test_two_members_pin_and_accept_distinct_cards(tmp_path):
    store, run, _ = _board(tmp_path)
    task_id = store.task.id
    manager = Principal(store.task.store.var_root, "signer")
    analyst = Principal(manager.var, "author", "analyst", actor="assistant")
    modify(task_id, Operation(action="pin", card=_gap(run)), analyst)
    snapshot = read_cards(task_id, manager)
    card_id = snapshot["cards"][0]["id"]
    approve = Operation(action="accept", card_id=card_id, version=snapshot["versions"][card_id])
    with pytest.raises(HTTPException) as denied:
        modify(task_id, approve, analyst)
    assert denied.value.status_code == 403
    with ThreadPoolExecutor(2) as workers:
        accept = workers.submit(modify, task_id, approve, manager)
        pin = workers.submit(modify, task_id, Operation(action="pin", card=_rank(run)), analyst)
        for future in (accept, pin):
            future.result()
    first, second = read_cards(task_id, manager)["cards"]
    assert first["accepted"]["by"] == "signer" and second["state"] == "pinned"
    with pytest.raises(HTTPException) as conflict:
        modify(task_id, approve, manager)
    assert conflict.value.status_code == 409
    rows = audit.entries(manager)
    assert audit.verify(rows)
    rows[1]["user_id"] = "changed"
    with pytest.raises(FoundryError):
        audit.verify(rows)


def test_settings_require_the_version_read(tmp_path):
    c = client(tmp_path)
    task = create(c)
    settings = call(c, "financeCall", task, "finance-controls-list", {}).json()["settings"]
    assert settings["version"] is None
    update = {"require_second_review": True, "expected_version": settings["version"]}
    saved = call(c, "financeCall", task, "finance-control-settings-save", update)
    assert saved.status_code == 200, saved.text
    assert saved.json()["identity"]["id"] == "local-manager"
    assert call(c, "financeCall", task, "finance-control-settings-save", update).status_code == 409
    assert call(c, "financeCall", task, "finance-control-settings-save", {}).status_code == 428
    assert call(c, "billingCall", task, "collection-caliber-confirm", {"params": {}, "expected_version": None}).status_code == 200
    assert call(c, "billingCall", task, "collection-caliber-confirm", {"params": {}, "expected_version": None}).status_code == 409


def test_scoped_session_and_revocation(tmp_path):
    accounts = {role: {"workspace": "east", "id": role, "role": role} for role in ("admin", "analyst")}
    app = create_app(tmp_path, accounts=accounts)
    admin, analyst = TestClient(app), TestClient(app)
    def login(c, role):
        result = c.get("/api/session", headers={"Authorization": "Bearer " + role})
        c.headers["X-CSRF-Token"] = result.json()["csrfToken"]
    login(admin, "admin")
    login(analyst, "analyst")
    assert analyst.get("/api/admin/audit").status_code == 403
    assert admin.post("/api/admin/members/analyst",json={"role":"viewer","organizations":["上海"]}).status_code == 200
    assert analyst.get("/api/tasks").status_code == 401
    login(analyst, "analyst")
    assert analyst.get("/api/tasks").status_code == 403
    assert analyst.get("/api/scoped/periods").json() == {"periods":[]}
    assert admin.get("/api/admin/audit").json()["rows"][0]["action"] == "membership.change"


def test_streams_are_scoped(tmp_path):
    async def check():
        changes = Changes()
        user = Principal(tmp_path, "user")
        async with changes.watch(user, "one") as receive:
            await changes.changed(user, "other")
            await changes.changed(Principal(tmp_path, "user", workspace_id="other"), "one")
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(receive(), 0.02)
            await changes.changed(user, "one")
            assert await receive() == "refresh"
        assert not changes.clients
    asyncio.run(check())


def test_account_maps_follow_the_workspace(tmp_path):
    from foundry.finance_service import FinanceStore
    store = TaskStore(tmp_path)
    (tmp_path / "period_results").mkdir()
    a, b = (FinanceStore(store.create(title=t), actor="manager") for t in ("八月", "九月"))
    m = a.save_account_map({"rows": [{"source": "1", "target": "费用"}]})
    assert b._read("account_maps", m["id"]) == m
    assert b._list("account_maps") == [m]


def test_visible_totals_ignore_ratio_hidden_and_incomplete_members():
    from foundry.certified import scoped_totals
    common = dict(period="2026-08", version=1, unit="元", evidence_label="财务基数", kind="basis")
    figures = [{**common, "metric": metric, "organization": city, "value": value, "source_id": city}
               for city, value in (("A", "9007199254740993.01"), ("B", "0.02"), ("C", "90000"))
               for metric in ("revenue", "gross_margin")]
    total, = scoped_totals(figures, ["A", "B"])
    assert total["value"] == "9007199254740993.03" and total["source_ids"] == ["A", "B"]
    assert not scoped_totals(figures, ["A", "D"])
    assert not scoped_totals(figures + figures[:1], ["A", "B"])


def test_scope_conflict_reports_the_actual_differing_fields(tmp_path):
    from foundry.analysis import AnalysisStore

    c = client(tmp_path)
    tid = create(c)
    source = tmp_path / "ledger.csv"
    source.write_text("account,amount\nrevenue,100\n")
    snapshot = AnalysisStore(TaskStore(tmp_path).get(tid)).add_dataset(source, name="收入")
    spec = {"expected_version": None, "name": "范围", "bindings": {"actual": snapshot["id"]},
            "scopes": {"actual": {"period": "2026-08", "organization": "北京"}}}
    first = call(c, "financeCall", tid, "finance-context-save", spec)
    assert first.status_code == 200, first.text
    spec["scopes"]["actual"]["organization"] = "上海"
    late = call(c, "financeCall", tid, "finance-context-save", spec)
    assert late.status_code == 409
    assert late.json()["detail"]["current"] == first.json()["id"]
    assert late.json()["detail"]["differences"] == [
        {"field": "scopes.actual.organization", "label": "范围 / 实际 / 组织", "current": "北京", "submitted": "上海"}
    ]
    stale = {"expected_version": None, "require_second_review": True}
    assert call(c, "financeCall", tid, "finance-control-settings-save", stale).is_success
    stale["require_second_review"] = False
    conflict = call(c, "financeCall", tid, "finance-control-settings-save", stale).json()["detail"]
    assert conflict["differences"][0]["current"] is True and conflict["differences"][0]["submitted"] is False
    assert call(c, "billingCall", tid, "collection-caliber-confirm",
                {"params": {"year_start_month": 4}, "expected_version": None}).is_success
    conflict = call(c, "billingCall", tid, "collection-caliber-confirm",
                    {"params": {"year_start_month": 1}, "expected_version": None}).json()["detail"]
    assert conflict["differences"] == [
        {"field": "year_start_month", "label": "年度起始月", "current": 4, "submitted": 1}
    ]


def test_board_invalidations_coalesce_without_losing_a_full_refresh(tmp_path):
    async def check():
        changes = Changes()
        user = Principal(tmp_path, "user")
        async with changes.watch(user, "one") as receive:
            await changes.changed(user, "one", "board")
            assert await receive() == "board"
            await changes.changed(user, "one", "board")
            await changes.changed(user, "one")
            await changes.changed(user, "one", "board")
            assert await receive() == "refresh"
    asyncio.run(check())
