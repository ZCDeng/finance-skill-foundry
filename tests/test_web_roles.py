"""One membership, one active role per browser, one human for dual control."""
from dataclasses import asdict, replace
import json
import time
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from foundry.analysis_visibility import PrivateAnalysis, check_access, stamp_thread, thread
from foundry.identity import current
from foundry.task import TaskStore
from foundry.web.app import create_app
from foundry.web.routes.agent import Chat, Inbox, open_thread
from foundry.web.sessions import Sessions
from test_web_passwords import PASSWORD, bearer, change, create, signin
from web_helpers import call, create as create_task

ROLE = "/api/account/role"
ME = "/api/admin/members/mei"


@pytest.fixture
def site(tmp_path):
    space = uuid4().hex
    directory = {
        "admin": dict(id="mei", workspace=space, role="admin"),
        "staff": dict(id="bo", workspace=space, role="analyst", roles=["viewer", "manager"]),
        "limited": dict(id="lin2", workspace=space, role="viewer", roles=["manager", "admin"], organizations=["上海"]),
        "foreign": dict(id="mei", workspace=uuid4().hex, role="viewer"),
    }
    return create_app(tmp_path, accounts=directory, local=False)


def item(c):
    return c.app.state.sessions.get(c.cookies["foundry_session"])


def switch(c, role):
    response = c.post(ROLE, json={"role": role})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["user"]["role"] == role and c.get("/api/session").json() == result
    c.headers["X-CSRF-Token"] = result["csrfToken"]
    return result


def test_admin_explicit_self_grant_rotation_and_role_bound_audit(site):
    admin, other, foreign = bearer(site), bearer(site), bearer(site, "foreign")
    assert admin.get("/api/session").json()["user"]["roles"] == ["admin"]
    assert admin.post(ROLE, json={"role": "manager"}).status_code == 403
    assert admin.post(ROLE, json={"role": "manager", "roles": ["manager"]}).status_code == 422
    assert admin.post(ROLE, json={"role": "owner"}).status_code == 422
    assert admin.post(ME, json={"role": "manager", "roles": ["admin"]}).status_code == 409
    assert admin.post(ME, json={"roles": ["manager"], "organizations": ["上海"]}).status_code == 409
    assert admin.post("/api/admin/accounts/mei/status", json={"disabled": True}).status_code == 409
    before = item(admin)
    sid = admin.cookies["foundry_session"]
    result = admin.post(ME, json={"roles": ["manager", "admin", "manager"]})
    assert result.json() == dict(id="mei", role="admin", roles=["admin", "manager"], organizations=[])
    assert other.get("/api/session").status_code == 401
    assert foreign.get("/api/session").json()["user"]["roles"] == ["viewer"]
    assert admin.cookies["foundry_session"] == sid and item(admin).csrf == before.csrf
    assert admin.post("/api/tasks", json={"title": "拒绝"}).status_code == 403
    assert admin.post(ROLE, json={"role": "manager"}, headers={"X-CSRF-Token": ""}).status_code == 403
    assert admin.post(ROLE, json={"role": "manager"}, headers={"Origin": "https://other.test"}).status_code == 403
    # A switch near expiry must not silently renew the original login.
    capped = replace(item(admin), expires=int(time.time()) + 180)
    site.state.sessions[sid] = capped
    manager = switch(admin, "manager")
    assert manager["user"] == dict(id="mei", role="manager", roles=["admin", "manager"], organizations=[])
    assert manager["workspaceId"] == before.user.workspace_id and not manager["passwordEnabled"]
    assert item(admin).expires == capped.expires and item(admin).created == before.created
    assert item(admin).user.actor == "manager" and item(admin).csrf != before.csrf
    assert sid != admin.cookies["foundry_session"] and site.state.sessions.get(sid) is None
    assert admin.post(ROLE, json={"role": "admin"}, headers={"X-CSRF-Token": before.csrf}).status_code == 403
    assert admin.post(ME, json={"roles": ["admin", "viewer"]}).status_code == 403
    assert "members" not in admin.get("/api/admin").json()
    create_task(admin)
    switch(admin, "admin")
    assert item(admin).user.actor == "assistant"
    me = next(r for r in admin.get("/api/admin").json()["members"] if r["id"] == "mei")
    assert me["roles"] == ["admin", "manager"] and me["role"] == "admin"
    audit = admin.get("/api/admin/audit").json()
    assert audit["chain"]
    events = [r for r in audit["rows"] if r["action"] == "account.role.switched"]
    assert [(r["role"], r["details"]["to"]) for r in events] == [("manager", "admin"), ("admin", "manager")]
    assert all(r["user_id"] == "mei" and r["actor"] == "human" for r in events)


def test_scoped_roles_and_secondary_admin_cannot_bypass_restrictions(site):
    limited = bearer(site, "limited")
    for role in ("manager", "admin"):
        assert switch(limited, role)["user"]["organizations"] == ["上海"]
        assert limited.get("/api/tasks").status_code == 403
        assert limited.post("/api/admin/members/lin2", json={"roles": ["admin"]}).status_code == 403
        assert limited.get("/api/scoped/periods").is_success
    admin, staff = bearer(site), bearer(site, "staff")
    target = "/api/admin/members/bo"
    assert staff.post(target, json={"roles": ["admin"]}).status_code == 403
    assert staff.post(ROLE, json={"role": "admin"}).status_code == 403
    for roles in (["unknown"], "admin", None):
        assert admin.post(target, json={"role": "analyst", "roles": roles}).status_code == 422
    assert admin.post(target, json={"role": "analyst", "roles": ["admin"]}).is_success
    assert staff.get("/api/session").status_code == 401
    staff = bearer(site, "staff")
    switch(staff, "admin")
    assert staff.post(target, json={"roles": ["manager"]}).status_code == 409
    assert staff.post(target, json={"roles": ["admin", "manager"]}).json()["role"] == "analyst"
    assert staff.post("/api/admin/accounts/mei/status", json={"disabled": True}).is_success
    assert staff.post(target, json={"role": "manager", "roles": ["admin"]}).status_code == 409
    assert staff.post("/api/admin/accounts/bo/status", json={"disabled": True}).status_code == 409
    switch(staff, "manager")
    assert staff.post(target, json={"roles": ["viewer"]}).status_code == 403
    switch(staff, "admin")


@pytest.mark.parametrize("scoped_first", [True, False])
def test_self_grant_does_not_copy_organization_scope_across_login_tokens(site, scoped_first):
    directory = site.state.accounts
    scoped = {"regional": {**directory["admin"], "organizations": ["上海"]}}
    site.state.accounts = {**scoped, **directory} if scoped_first else {**directory, **scoped}
    admin = bearer(site)
    admin.post(ME, json={"roles": ["manager"]}).raise_for_status()
    assert switch(admin, "manager")["user"]["organizations"] == []
    regional = bearer(site, "regional")
    assert regional.get("/api/session").json()["user"]["organizations"] == ["上海"]
    assert regional.post(ME, json={"roles": ["analyst"]}).status_code == 403
    assert switch(regional, "manager")["user"]["organizations"] == ["上海"]
    assert regional.get("/api/tasks").status_code == 403


def test_password_rotation_reset_disable_and_legacy_demotion(site):
    admin = bearer(site)
    temp = create(admin, role="viewer", roles=["manager", "manager"])
    member = signin(site, "lin", temp)
    assert member.post(ROLE, json={"role": "manager"}).status_code == 403
    change(member, temp)
    original = item(member)
    assert switch(member, "manager")["passwordEnabled"]
    assert item(member).revision == original.revision
    change(member, PASSWORD, "another personal passphrase")
    assert item(member).user.role == "manager" and item(member).revision != original.revision
    path = "/api/admin/accounts/lin"
    assert admin.post(path + "/status", json={"disabled": True}).is_success
    assert member.post(ROLE, json={"role": "viewer"}).status_code == 401
    assert admin.post(path + "/status", json={"disabled": False}).is_success
    reset = admin.post(path + "/reset").json()["temporaryPassword"]
    member = signin(site, "lin", reset)
    change(member, reset)
    assert switch(member, "manager")["user"]["roles"] == ["viewer", "manager"]
    sid, stale = member.cookies["foundry_session"], item(member)
    target = "/api/admin/members/lin"
    assert admin.post(target, json={"role": "analyst"}).json()["roles"] == ["analyst"]
    site.state.sessions[sid] = stale  # another worker missed the local invalidation
    assert member.get("/api/session").status_code == 401
    assert signin(site, "lin", PASSWORD).post(ROLE, json={"role": "manager"}).status_code == 403


def test_session_storage_and_legacy_single_role(site, tmp_path):
    admin = bearer(site)
    old = asdict(item(admin))
    del old["user"]["roles"]
    assert Sessions._decode(json.dumps(old, default=str)) == item(admin)
    staff = bearer(site, "staff")
    switch(staff, "manager")
    assert Sessions._decode(json.dumps(asdict(item(staff)), default=str)) == item(staff)
    local = TestClient(create_app(tmp_path / "local", accounts={}, local=True))
    receipt = local.get("/api/session").json()
    assert receipt["user"]["roles"] == ["manager"]
    local.headers["X-CSRF-Token"] = receipt["csrfToken"]
    assert local.post(ROLE, json={"role": "admin"}).status_code == 403


def test_second_replica_observes_rotation_or_has_no_local_session(site):
    first = bearer(site)
    first.post(ME, json={"roles": ["manager"]}).raise_for_status()
    replica = create_app(site.state.root, accounts=site.state.accounts, local=False)
    with TestClient(replica) as second:
        second.cookies.update(first.cookies)
        second.headers["X-CSRF-Token"] = item(first).csrf
        if site.state.sessions.backend is None:
            assert second.get("/api/session").status_code == 401
            assert switch(first, "manager")["user"]["id"] == "mei"
            return
        assert second.get("/api/session").json() == first.get("/api/session").json()
        assert switch(second, "manager")["user"]["id"] == "mei"
        assert first.get("/api/session").status_code == 401
        first.cookies.update(second.cookies)
        first.headers["X-CSRF-Token"] = item(second).csrf
        assert switch(first, "admin")["user"]["id"] == "mei"
        assert second.get("/api/session").status_code == 401


def test_private_history_resume_and_runs_are_role_bound(site):
    staff = bearer(site, "staff")
    analyst = item(staff).user
    tid = create_task(staff)
    task = TaskStore(analyst.var).get(tid)
    private = open_thread(analyst, tid, opening="hello")
    team = open_thread(analyst, tid, shared=True)
    record = {}
    scope = thread.set(private)
    try:
        stamp_thread(task, "revisions", record)
    finally:
        thread.reset(scope)
    switch(staff, "manager")
    manager = item(staff).user
    assert staff.get(f"/api/tasks/{tid}/threads").json() == [team]
    assert call(staff, "agentHistory", private["sessionId"]).status_code == 404
    assert staff.get("/api/children", params={"sessionId": private["sessionId"]}).status_code == 404
    token = current.set(manager)
    try:
        with pytest.raises(PrivateAnalysis):
            check_access(task, "revisions", record)
    finally:
        current.reset(token)
    own = call(staff, "agentResume", tid).json()
    assert own["sessionId"] != private["sessionId"] and own["ownerRole"] == "manager"
    assert open_thread(manager, tid, opening="hello")["sessionId"] != private["sessionId"]
    switch(staff, "viewer")
    assert staff.get(f"/api/tasks/{tid}/threads").json() == []
    assert call(staff, "agentHistory", team["sessionId"]).status_code == 404
    assert call(staff, "agentResume", tid).json()["preset"] == "viewer"
    switch(staff, "analyst")
    assert call(staff, "agentResume", tid).json()["sessionId"] == private["sessionId"]


def test_team_queue_uses_granted_role_but_never_human_approval(site):
    admin = bearer(site)
    admin.post(ME, json={"roles": ["manager", "analyst"]}).raise_for_status()
    switch(admin, "manager")
    manager = item(admin).user
    tid = create_task(admin)
    team = open_thread(manager, tid, shared=True)
    chat = Chat(manager.var, state=site.state)
    inbox = Inbox(manager.var, team)
    payload = {"text": "本期分析", "requestId": "one"}
    inbox.enqueue(manager, payload)
    turn = inbox.claim()
    switch(admin, "analyst")
    analyst = item(admin).user
    assert inbox.enqueue(analyst, payload)["queued"]
    with pytest.raises(HTTPException) as denied:
        inbox.control(analyst, {"action": "steer", "text": "改写"})
    assert denied.value.status_code == 403
    worker = chat._authorize_turn(team, turn)
    assert worker.id == manager.id and worker.role == "manager" and worker.actor == "assistant"
    with pytest.raises(HTTPException):
        worker.require("manager")
    switch(admin, "admin")
    admin.post(ME, json={"roles": ["analyst"]}).raise_for_status()
    with pytest.raises(HTTPException) as revoked:
        chat._authorize_turn(team, turn)
    assert revoked.value.status_code == 403
    inbox.heartbeat(turn["key"], finish=True)
    assert chat._authorize_turn(team, inbox.claim()).role == "analyst"


@pytest.fixture
def reviewers(site):
    # Each ASGI replica uses a single event loop, including its Redis publisher.
    replica = create_app(site.state.root, accounts=site.state.accounts, local=False)
    with bearer(site) as admin, bearer(replica, "staff") as reviewer:
        yield admin, reviewer


def test_switching_does_not_create_a_second_reviewer_or_sign_as_admin(reviewers):
    from test_finance_control_dispositions import _broken

    admin, reviewer = reviewers
    admin.post(ME, json={"roles": ["manager"]}).raise_for_status()
    admin.post("/api/admin/approval", json={"require_second_review": True, "expected_version": 0}).raise_for_status()
    task, analysis, _, _, _, control = _broken(item(admin).user.var.parent)
    base = f"/api/tasks/{task.id}"
    url = base + "/finance/finance-control-disposition-"
    body = {"control_id": control["id"], "decision": "waived", "reason": "已核对"}
    assert admin.post(url + "save", json=body).status_code == 403
    switch(admin, "manager")
    decision = admin.post(url + "save", json=body).raise_for_status().json()
    assert decision["decided_by_name"] == "mei" and decision["review_required"]
    switch(admin, "admin")
    switch(admin, "manager")
    review = {"id": decision["id"], "reviewer": "bo"}
    assert admin.post(url + "review", json=review).status_code == 422
    switch(reviewer, "manager")
    reviewed = reviewer.post(url + "review", json=review).raise_for_status().json()
    assert reviewed["reviewer"] == "bo" and reviewed["decided_identity"]["id"] == "mei"
    draft = analysis.save_draft({"title": "签发验证", "body": "管理层已核对。"})
    report = base + "/reports/" + draft["id"]
    signed = {"content_hash": draft["content_hash"]}
    assert admin.post(report + "/publish", json=signed).status_code == 422
    admin.post(report + "/review", json={**signed, "accepted": True}).raise_for_status()
    switch(admin, "admin")
    assert admin.post(report + "/publish", json=signed).status_code == 403
    switch(admin, "manager")
    publication = admin.post(report + "/publish", json=signed).raise_for_status().json()
    assert publication["published_by"] == "mei"
    audit = admin.get("/api/admin/audit").json()
    event = next(row for row in audit["rows"] if row["action"] == "report.publish")
    assert audit["chain"] and (event["user_id"], event["role"], event["actor"]) == ("mei", "manager", "human")
