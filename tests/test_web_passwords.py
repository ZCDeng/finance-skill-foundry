import json
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from foundry.web import accounts
from foundry.web.app import create_app
from foundry.web.bootstrap import migrate

PASSWORD = "this is a test passphrase 765"
LOGIN = "/api/auth/password"
CHANGE = "/api/account/password"
DEVICES = "/api/account/devices"
USERS = "/api/admin/accounts"


@pytest.fixture
def site(tmp_path):
    workspace = "test-" + uuid4().hex
    directory = {r: dict(id=r, role=r, workspace=workspace) for r in ("manager", "admin", "viewer")}
    directory["staff"] = dict(id="staff", role="analyst", workspace=workspace, subject="external")
    directory["elsewhere"] = dict(id="other", role="analyst", workspace="west")
    return create_app(tmp_path, accounts=directory, local=False)


def bearer(site, name="admin"):
    c = TestClient(site)
    c.headers["X-CSRF-Token"] = c.get("/api/session", headers={"Authorization": "Bearer " + name}).json()["csrfToken"]
    return c


def signin(site, login, password):
    c = TestClient(site)
    response = c.post(LOGIN, json=dict(login=login, password=password))
    assert response.status_code == 200, response.text
    c.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return c


def change(c, current, new=PASSWORD):
    response = c.post(CHANGE, json=dict(currentPassword=current, newPassword=new))
    assert response.status_code == 200, response.text
    c.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    assert not response.json()["mustChangePassword"]


def create(admin, **extra):
    body = dict(id="lin", email="Lin@example.org", role="manager", organizations=[])
    res = admin.post(USERS, json={**body, **extra})
    assert res.status_code == 200, res.text
    return res.json()["temporaryPassword"]


def test_password_only_migration_is_idempotent_and_legacy_session_expires(site):
    old = bearer(site, "manager")
    space = site.state.accounts["manager"]["workspace"]
    issued = migrate(site.state, space)
    assert set(issued) == {"admin", "manager", "viewer"}
    assert migrate(site.state, space) == {}
    assert old.get("/api/session").status_code == 401
    assert old.get("/api/session", headers={"Authorization": "Bearer manager"}).status_code == 401
    assert bearer(site, "elsewhere").get("/api/tasks").is_success
    c = signin(site, "Manager", issued["manager"])
    assert c.get("/api/session").json()["mustChangePassword"]
    assert c.get("/api/tasks").status_code == c.get(DEVICES).status_code == 403
    assert c.post("/api/tasks", json={"title": "denied"}).status_code == 403
    sid = c.cookies["foundry_session"]
    for new in ("short", issued["manager"], " " * 16, "123456789012345"):
        assert c.post(CHANGE, json=dict(currentPassword=issued["manager"], newPassword=new)).status_code == 422
    change(c, issued["manager"])
    assert c.cookies["foundry_session"] != sid
    assert c.get("/api/tasks").is_success
    assert c.post(LOGIN, json=dict(login="manager", password=issued["manager"])).status_code == 401
    reloaded = create_app(site.state.root, accounts=site.state.accounts, local=False)
    assert signin(reloaded, "manager", PASSWORD).get("/api/session").json()["workspaceId"] == space
    reset = migrate(site.state, space, reset="manager")
    assert c.get("/api/tasks").status_code == 401
    assert signin(site, "manager", reset["manager"]).get("/api/tasks").status_code == 403


def test_scoped_new_account_reset_disable_and_audit(site):
    admin = bearer(site)
    temp = create(admin, organizations=["上海"])
    c = signin(site, " LIN@example.org ", temp)
    change(c, temp)
    assert c.get("/api/scoped/periods").status_code == 200
    assert c.get("/api/tasks").status_code == 403
    assert c.get(DEVICES).status_code == 200
    assert admin.post(USERS + "/lin/status", json={"disabled": True}).is_success
    assert c.get(DEVICES).status_code == 401
    assert admin.post("/api/admin/members/lin", json={"role": "analyst"}).is_success
    assert c.post(LOGIN, json=dict(login="lin", password=PASSWORD)).status_code == 401
    assert admin.post(USERS + "/lin/status", json={"disabled": False}).is_success
    c = signin(site, "lin", PASSWORD)
    assert c.get("/api/session").json()["user"] == dict(id="lin", role="analyst", roles=["analyst"], organizations=["上海"])
    new = admin.post(USERS + "/lin/reset").json()["temporaryPassword"]
    assert c.get("/api/session").status_code == 401
    assert c.post(LOGIN, json=dict(login="lin", password=PASSWORD)).status_code == 401
    assert signin(site, "lin", new).get("/api/scoped/periods").status_code == 403
    audit = admin.get("/api/admin/audit")
    assert audit.json()["chain"] and "password.reset" in audit.text and "account.disabled" in audit.text
    raw = (site.state.root / ".auth/accounts.json").read_text()
    for key in (temp, PASSWORD, new):
        assert key not in raw + audit.text
    assert "digest" not in admin.get("/api/admin").text + audit.text


def test_devices_only_mine_and_rotate(site):
    temp = create(bearer(site))
    c = signin(site, "lin", temp)
    change(c, temp)
    other = signin(site, "lin", PASSWORD)
    third = signin(site, "lin", PASSWORD)
    foreign = bearer(site)
    devices = c.get(DEVICES)
    assert len(devices.json()["devices"]) == 3
    assert c.cookies["foundry_session"] not in devices.text
    assert c.headers["X-CSRF-Token"] not in devices.text
    identifier = next(d["id"] for d in other.get(DEVICES).json()["devices"] if d["current"])
    assert foreign.delete(DEVICES + "/" + identifier).status_code == 404
    assert other.delete(DEVICES + "/" + identifier).status_code == 404
    assert c.delete(DEVICES + "/" + identifier).is_success
    assert other.get("/api/tasks").status_code == 401
    assert c.delete(DEVICES).is_success
    assert third.get("/api/tasks").status_code == 401
    other = signin(site, "lin", PASSWORD)
    change(c, PASSWORD, "another personal passphrase")
    assert other.get("/api/tasks").status_code == 401
    assert c.get("/api/tasks").is_success


def test_limits_expiry_and_invalid_input_redaction(site):
    admin = bearer(site)
    temp = create(admin)
    c = TestClient(site)
    for body in ({"login": 1, "password": temp}, {"password": temp}, {"login": "lin", "password": temp, "role":"admin"}):
        res = c.post(LOGIN, json=body)
        assert res.status_code == 422 and temp not in res.text
    assert c.post(LOGIN, json={"login":"lin","password":temp}, headers={"Origin":"https://other.test"}).status_code == 403
    rows = accounts.records(site.state)
    accounts.lookup(rows, "lin")["until"] = int(time.time()) - 1
    accounts.store(site.state, rows)
    assert c.post(LOGIN, json=dict(login="lin", password=temp)).status_code == 401
    for i in range(7):
        login = "Lin" if i % 2 else "lin@example.org"
        assert c.post(LOGIN, json=dict(login=login, password="wrong")).status_code == 401
    assert c.post(LOGIN, json=dict(login="lin", password=temp)).status_code == 429
    assert "login.throttled" in admin.get("/api/admin/audit").text


def test_admin_authority_and_uniqueness(site):
    admin = bearer(site)
    assert admin.post(USERS + "/admin/status", json={"disabled":True}).status_code == 409
    assert admin.post(USERS + "/admin/reset").status_code == 409
    assert admin.post(USERS + "/staff/reset").status_code == 409
    assert admin.post(USERS + "/other/reset").status_code == 404
    assert bearer(site, "manager").post(USERS + "/viewer/reset").status_code == 403
    assert admin.post(USERS + "/manager/reset", headers={"X-CSRF-Token":"wrong"}).status_code == 403
    create(admin)
    for member, email in (("LIN",""), ("new","lin@example.org"), ("other","")):
        assert admin.post(USERS, json=dict(id=member,email=email,role="manager")).status_code == 409
    assert admin.post(USERS, json=dict(id="foo",email="foo",role="admin")).status_code == 422
    assert json.loads(admin.get("/api/auth/options").text)["credential"]


def test_password_only_bootstrap_and_recovery(tmp_path):
    workspace = "tenant-" + uuid4().hex
    directory = {"setup": dict(workspace=workspace, role="admin", id="initial", password_only=True)}
    site = create_app(tmp_path, accounts=directory, local=False)
    browser = TestClient(site)
    assert browser.get("/api/auth/options").json() == dict(credential=False, password=True, oidc=False)
    assert browser.get("/api/session", headers={"Authorization":"Bearer setup"}).status_code == 401
    temp = migrate(site.state, workspace)["initial"]
    c = signin(site, "initial", temp)
    assert c.get("/api/admin").status_code == 403
    assert c.post(CHANGE, json=dict(currentPassword=temp, newPassword=PASSWORD),
                  headers={"X-CSRF-Token":"wrong"}).status_code == 403
    change(c, temp)
    manager = create(c, id="new-admin", role="admin")
    assert signin(site, "new-admin", manager).get("/api/admin").status_code == 403
    assert c.get("/api/admin").is_success
    assert c.post(USERS + "/new-admin/status", json={"disabled":True}).is_success
    assert browser.post(LOGIN, json=dict(login="new-admin", password=manager)).status_code == 401
    assert browser.get("/api/auth/options").json()["credential"] is False
