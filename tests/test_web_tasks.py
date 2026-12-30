from fastapi.testclient import TestClient
from foundry.web.app import create_app
from web_helpers import call, create


def test_session_and_task_lifecycle(tmp_path):
    c = TestClient(create_app(tmp_path))
    assert c.get("/api/tasks").status_code == 401
    assert c.get("/api/session", headers={"Origin": "https://untrusted.invalid"}).status_code == 403
    token = c.get("/api/session").json()["csrfToken"]
    assert c.post("/api/tasks", json={"title": "冒名"}).status_code == 403
    c.headers["X-CSRF-Token"] = token
    assert c.post("/api/tasks", json={"title": ""}).status_code == 422
    tid = create(c)
    assert call(c, "tasks").json()[0]["id"] == tid
    assert call(c, "task", tid).json()["task"]["title"] == "独立测试"
    assert call(c, "taskArchive", tid).json()["lifecycle_status"] == "archived"
    assert call(c, "analysisSave", tid, {}).status_code == 409
    assert call(c, "taskRestore", tid).status_code == 200
    assert c.delete("/api/session").status_code == 200
    assert c.get("/api/tasks").status_code == 401


def test_workspace_and_role_are_server_owned(tmp_path):
    accounts = {key: {"id": key, "workspace": space, "role": role} for key, space, role in
                [("a", "east", "manager"), ("b", "west", "manager"), ("c", "east", "analyst")]}
    app = create_app(tmp_path, accounts=accounts)
    c = TestClient(app)
    assert c.get("/api/session").status_code == 401
    def login(key):
        response = c.get("/api/session", headers={"Authorization": "Bearer " + key})
        c.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    login("a")
    tid = create(c)
    login("b")
    assert c.get("/api/tasks").json() == []
    assert call(c, "task", tid).status_code == 422
    login("c")
    assert call(c, "task", tid).status_code == 200
    assert call(c, "taskTrash", tid).status_code == 403
    assert call(c, "financeCall", tid, "finance-adjustment-confirm", {}).status_code == 403
    assert call(c, "billingCall", tid, "detail-confirm", {}).status_code == 403
