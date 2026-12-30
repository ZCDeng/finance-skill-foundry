from web_helpers import call, client


def test_file_handles(tmp_path):
    c = client(tmp_path)
    assert c.get("/api/files", params={"path": "/etc/passwd"}).status_code == 404
    assert c.post("/api/files", files={"file": ("empty.csv", b"")}).status_code == 422
    bad = c.post("/api/files", files={"file": ("实收.csv", "业主姓名,电话\n甲,123".encode())})
    assert bad.status_code == 422
    assert not list(tmp_path.rglob("实收.csv"))
    received = c.post("/api/files", files={"file": ("a.csv", b"project,amount\nwest,100\n")}).json()
    assert received["name"] == "a.csv"
    assert c.get("/api/files", params={"path": received["path"]}).status_code == 404
    template = call(c, "templatesExport").json()
    response = c.get("/api/files", params={"path": template["path"]})
    assert response.content.startswith(b"PK")
    assert "attachment" in response.headers["content-disposition"]
