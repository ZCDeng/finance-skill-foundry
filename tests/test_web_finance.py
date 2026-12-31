import pytest

from web_helpers import call, create, client


@pytest.mark.parametrize("preview", ["workbook-rollforward-preview", "prepare-explanation", "validate-explanation"])
def test_previews_are_audited_but_only_apply_refreshes_shared_data(tmp_path, monkeypatch, preview):
    from unittest.mock import AsyncMock
    from foundry.web import audit
    from foundry.web.routes import finance

    c = client(tmp_path)
    tid = create(c)
    emit = AsyncMock()
    monkeypatch.setattr(c.app.state.changes, "changed", emit)
    monkeypatch.setattr(finance, "execute", lambda *_: {"id": "synthetic"})
    recorded = []
    monkeypatch.setattr(audit, "record", lambda _, command, task, *args: recorded.append((command, task)))
    apply = "workbook-rollforward-apply"
    for send in (lambda command: call(c, "financeCall", tid, command, {}),
                 lambda command: c.post(f"/api/tasks/{tid}/finance/{command}", json={})):
        assert send(preview).status_code == 200
        assert recorded[-1] == (preview, tid)
        emit.assert_not_awaited()
        assert send(apply).status_code == 200
        assert recorded[-1] == (apply, tid)
        assert emit.await_count == 1 and emit.await_args.args[1:] == (tid, "refresh")
        emit.reset_mock()
    assert call(c, "taskArchive", tid).status_code == 200
    assert call(c, "financeCall", tid, preview, {}).status_code == 409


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
