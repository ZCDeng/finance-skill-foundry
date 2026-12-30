from xml.etree.ElementTree import fromstring

from web_helpers import create


def test_excel_manifest_and_workbook_session(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PUBLIC_ORIGIN", "https://finance.example.org")
    from fastapi.testclient import TestClient
    from foundry.web.app import create_app
    c = TestClient(create_app(tmp_path, accounts={"member": {"id":"user", "role":"manager", "workspace":"office"}}),
                   base_url="https://finance.example.org")
    c.headers["X-CSRF-Token"] = c.get("/api/session", headers={"Authorization":"Bearer member"}).json()["csrfToken"]
    manifest = c.get("/excel/manifest.xml")
    assert fromstring(manifest.content) is not None
    assert "https://finance.example.org/excel/taskpane.html" in manifest.text
    assert "localhost" not in manifest.text
    assert 'id="task"' in c.get("/excel/taskpane.html").text
    prefix = f"/api/tasks/{create(c)}/excel/"
    assert c.post(prefix+"register-workbook", json={"workbook_id": "wb_1", "host": {}}).status_code == 200
    data = c.get(prefix+"context").json()
    assert data["workbooks"][0]["id"] == "wb_1"
    assert c.post(prefix+"run-metric", headers={"X-CSRF-Token": "other"}, json={}).status_code == 403
