from web_helpers import call, create, client


def test_finance_commands(tmp_path):
    c = client(tmp_path)
    tid = create(c)
    assert call(c, "financeCall", tid, "finance-controls-list", {}).json()["controls"] == []
    assert call(c, "financeCall", tid, "finance-close-status").status_code == 200
    assert call(c, "financeCall", tid, "report-template-publish", {"path": "/etc/passwd"}).status_code == 404
    assert call(c, "financeCall", tid, "workbook-rollforward-export", {}).status_code == 404
    assert call(c, "financeCall", tid, "finance-readiness", {"actor": "manager"}).status_code == 422
    assert call(c, "sourceLocatorOpen", tid, {"path": "/" }).status_code == 422
    assert call(c, "taskArchive", tid).status_code == 200
    assert call(c, "financeCall", tid, "finance-controls-run", {}).status_code == 409
