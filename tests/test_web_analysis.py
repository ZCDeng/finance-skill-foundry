from web_helpers import call, client, create


def test_analysis_state(tmp_path):
    c = client(tmp_path)
    tid = create(c)
    assert c.get(f"/api/tasks/{tid}/analysis-state").json()["datasets"] == []
    assert call(c, "analysisRun", tid, "missing").status_code == 422
    assert call(c, "analysisAddFiles", tid, ["/etc/passwd"]).status_code == 404
    assert call(c, "analysisState", tid).json()["datasets"] == []
    assert call(c, "analysisSave", tid, "oops").status_code == 422
