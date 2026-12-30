import json

from foundry.resources import fixture_root
from web_helpers import client, create


def test_legacy_period_through_http(tmp_path):
    c = client(tmp_path)
    tid = create(c)
    base = f"/api/tasks/{tid}/windows"
    wid = c.post(base).json()["id"]
    def action(name, **spec):
        response = c.post(f"{base}/{wid}/{name}", json=spec)
        assert response.status_code == 200, response.text[:400]
        return response.json()
    files = {}
    for key in ("coa", "units", "map", "gl", "ar"):
        name = key + ".xlsx"
        files[key] = c.post("/api/files", files={"file": (name, (fixture_root() / name).read_bytes())}).json()["path"]
    assert action("import", files=files)["state"] == "Imported"
    assert action("lock")["state"] == "Locked"
    assert (tmp_path/"windows"/wid/"catalog.sha256").is_file()
    action("record-questions", questions=json.loads((fixture_root() / "questions.json").read_text())[:2])
    assert "本期结论稿" in action("emit-brief")["text"]
    assert "本期计算底稿" in action("workpaper")["text"]
    assert "40" in action("query-locked", tables=["ar"], text="AR")["text"]
    other = create(c)
    assert c.post(f"/api/tasks/{other}/windows/{wid}/workpaper", json={}).status_code == 404
