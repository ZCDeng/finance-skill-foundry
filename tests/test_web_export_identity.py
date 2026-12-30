"""Sign the generated artifact with the authenticated member, even when the input claims another signer."""
from io import BytesIO

from openpyxl import load_workbook
import pytest

from foundry.analysis import AnalysisStore
from foundry.report_documents import report_document_from_markdown_body
from foundry.task import TaskStore
from test_dashboard_snapshot import _model, board as dashboard_fixture  # noqa: F401
from web_helpers import call, client


@pytest.mark.parametrize("via_bridge", [True, False])
def test_dashboard_export_has_only_authenticated_signer(dashboard_fixture, via_bridge):  # noqa: F811
    task, manager, run, saved = dashboard_fixture
    api = client(task.store.var_root)
    model = {**_model(manager, saved, run), "signed_by": "forged-signature"}
    result = (call(api, "dashboardExport", task.id, "xlsx", model) if via_bridge else
              api.post(f"/api/tasks/{task.id}/dashboard/export", json={"format": "xlsx", "snapshot": model}))
    assert result.status_code == 200, result.text
    data = api.get(result.json()["download_url"])
    assert data.is_success
    book = load_workbook(BytesIO(data.content))
    values = [row[0] for row in book["看板快照"].values]
    assert "导出人：local-manager" in values and "导出人：forged-signature" not in values
    audit = api.get("/api/admin/audit").json()
    assert audit["chain"] and "forged-signature" not in str(audit)
    signed = next(r for r in audit["rows"] if r["action"] == "dashboard.export")
    assert signed["user_id"] == "local-manager" and signed["actor"] == "human"
    assert signed["details"]["snapshot_id"] == result.json()["snapshot_id"]
    assert signed["details"]["board_id"] == saved["id"]


def test_audit_report_export_only_after_success(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="合成文稿")
    store = AnalysisStore(task)
    draft = store.save_draft({"title": "合成文稿", "document": report_document_from_markdown_body("# 合成文稿\n\n本期已核对。")})
    api = client(task.store.var_root)
    endpoint = f"/api/tasks/{task.id}/reports/export"
    assert api.post(endpoint, json={"id": draft["id"], "format": "invalid"}).status_code == 422
    result = api.post(endpoint, json={"id": draft["id"], "format": "md", "signed_by": "impostor"})
    assert result.status_code == 200, result.text
    rows = api.get("/api/admin/audit").json()["rows"]
    assert len(rows) == 1 and rows[0]["action"] == "report.export"
    assert rows[0]["user_id"] == "local-manager" and rows[0]["details"]["sha256"] == result.json()["sha256"]
