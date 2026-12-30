from fastapi.testclient import TestClient
from foundry.web.app import create_app


def client(root, **kwargs):
    c = TestClient(create_app(root, **kwargs))
    response = c.get("/api/session")
    assert response.status_code == 200
    c.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return c


def create(c):
    response = c.post("/api/tasks", json={"title": "独立测试", "period": "2026-08"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def call(c, method, *args):
    return c.post("/api/bridge/" + method, json={"args": list(args)})
