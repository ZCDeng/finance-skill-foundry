"""Verify guided destinations at both sides of navigation in the real HTTP stack."""
from uuid import uuid4

import pytest

from test_period_view import create_workspace, statement
from foundry.web.routes.collection import _rate_changes

URL = "/api/guidance/verify"


def test_rank_by_rate_points_not_cash_and_never_substitute_a_missing_baseline():
    common = {"rate": 0, "baseline_due": 100, "baseline_paid": 90}
    rows = [{**common, "due": 10000, "paid": 8800, "rate": -200},
            {**common, "due": 100, "paid": 65, "rate": -25},
            {**common, "due": 20, "paid": 13, "rate": -5},
            {**common, "due": 100, "paid": 0, "baseline_paid": None},
            {**common, "due": 0, "paid": 0}]
    changes = _rate_changes(rows)
    assert set(changes) == {0, 1, 2}
    assert changes[0]["points"] == "-2.0000"
    assert changes[1] == changes[2] == {"rank": 0, "points": "-25.0000", "declined": True}


@pytest.fixture
def site(tmp_path):
    return create_workspace(tmp_path, uuid4().hex)


def test_navigation_is_not_an_action_executor(site):
    clients, _ = site
    base = dict(kind="page", page="data/prepare")
    for role in ("viewer", "limited", "admin"):
        assert clients[role].post(URL, json=base).status_code == 403
    c = clients["manager"]
    assert c.post(URL, json=base, headers={"X-CSRF-Token": "old"}).status_code == 403
    proof = c.post(URL, json=base).raise_for_status().json()["proof"]
    assert c.post(URL, json=dict(base, proof=proof)).is_success
    assert clients["analyst"].post(URL, json=dict(base, proof=proof)).status_code == 409
    assert clients["other"].post(URL, json=dict(base, proof=proof)).status_code == 409
    for patch in [dict(page="data", proof=proof), dict(page="reports/export"), dict(params={"selector": "button"}),
                  dict(page="https://example.invalid"), dict(kind="submit"), dict(page="admin/models"),
                  dict(script="return true"), dict(kind="brief", page="reports")]:
        assert c.post(URL, json={**base, **patch}).status_code in (409, 422)
    admin = clients["admin"]
    step = dict(kind="admin", page="admin/models/policy")
    assert c.post(URL, json=step).status_code == 403
    assert admin.post(URL, json=step).is_success
    assert admin.post(URL, json=dict(step, params={"revision": "stale"})).status_code == 409
    assert admin.post(URL, json=dict(step, page="admin/accounts/reset")).status_code == 422


def test_reimport_invalidates_view_proof_and_disallows_silent_retargeting(site):
    clients, _ = site
    c = clients["manager"]
    first, _, run = statement(site, 100)
    body = dict(taskId=first["task_id"], periodResultId=first["id"], page="fin/variance", kind="page")
    info = c.post(URL, json=body).raise_for_status().json()
    assert set(info) == {"page", "kind", "proof"}
    assert c.post(URL, json={**body, **info}).is_success
    assert c.post(URL, json=dict(body, page="ops/gap")).status_code == 409
    assert c.post(URL, json=dict(body, kind="brief", page="reports")).is_success
    assert c.post(URL, json=dict(body, taskId="not-this-task")).status_code == 422
    assert c.post(URL, json=dict(body, kind="source", params={"runId": run["id"]})).status_code == 422
    assert clients["other"].post(URL, json=body).status_code in (403, 404, 422)
    second, _, _ = statement(site, 180)
    assert c.post(URL, json={**body, **info}).status_code == 409
    assert c.post(URL, json=dict(body, periodResultId=second["id"], proof=info["proof"])).status_code == 409
    assert c.post(URL, json=dict(body, periodResultId=second["id"])).is_success


def test_project_and_actual_evidence_cannot_be_relabelled_or_replayed(site, tmp_path):
    from test_collection_evidence import GAP, _approve, add_monthly, rows

    users, _ = site
    window, service, _ = statement(site, 100)
    rows(service.task, tmp_path)
    add_monthly(service.task, tmp_path)
    _approve(users, window)
    c = users["manager"]
    path = f"/api/tasks/{service.task.id}/collection/gap"
    run = c.post(path, json=GAP).raise_for_status().json()
    index, row = next((i, r) for i, r in enumerate(run["result"]["details"]) if r["project"] == "甲")
    dims = {k: str(row.get(k) or "") for k in ("level", "segment", "city", "stage", "project")}
    params = dict(tool="gap", runId=run["id"], index=str(index), part="difference", view="bills", **dims)
    target = dict(taskId=service.task.id, periodResultId=window["id"], page="ops/gap",
                  kind="collection", params=params)
    proof = c.post(URL, json=target).raise_for_status().json()["proof"]
    assert c.post(URL, json=dict(target, proof=proof)).is_success
    assert c.post(URL, json=dict(target, params=dict(params, view="budget"))).is_success
    assert c.post(URL, json=dict(target, params=dict(params, project="乙"))).status_code == 422
    assert c.post(URL, json=dict(target, params=dict(params, view="export"))).status_code == 422
    assert users["viewer"].post(URL, json=target).status_code == 403
    c.post(path, json=GAP).raise_for_status()
    assert c.post(URL, json=dict(target, proof=proof)).status_code == 409
