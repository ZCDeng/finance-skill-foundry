"""A manager signs exactly the immutable revision edited by two authenticated analysts."""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from foundry.analysis import AnalysisStore
from foundry.analysis_deliverables import list_analysis_deliverables
from foundry.errors import WindowBusy
from foundry.render.pdf import extract_pages
from foundry.report_collaboration import WorkingCopy, publications
from foundry.report_documents import migrate_report_document, report_document_from_markdown_body, report_document_markdown
from foundry.task import TaskStore
from foundry.web.app import create_app
from foundry.web.audit import entries, verify
from foundry.web.deps import Principal

BODY = """## 利润

利润比上期减少 20.50 万元。

## 现金

现金为 230.00 万元。[^n1]

[^n1]: 尚未抵销。
"""


def test_migrate_without_rewriting_markdown_or_changing_ids():
    old = report_document_from_markdown_body(BODY)
    new = migrate_report_document(old)
    assert new["schema_version"] == 2 and old["schema_version"] == 1
    assert report_document_markdown(new) == report_document_markdown(old)
    assert new == migrate_report_document(old) == migrate_report_document(new)
    assert len({b["block_id"] for b in new["content"]}) == len(new["content"])
    new["content"][1]["content"][0]["text"] = "修改"
    assert migrate_report_document(new)["content"][1]["block_id"] == new["content"][1]["block_id"]


def test_expired_lease_and_legacy_revision_conflict(tmp_path, monkeypatch):
    store = AnalysisStore(TaskStore(tmp_path).create(title="协作"))
    doc = report_document_from_markdown_body(BODY)
    base = store.save_draft({"document": doc})
    a = WorkingCopy(store, base["id"], "A")
    b = WorkingCopy(store, base["id"], "B")
    key = a.view()["sections"][0]["id"]
    clock = [100.]
    monkeypatch.setattr("foundry.report_collaboration.time.time", lambda: clock[0])
    token = a.lease(key, base["content_hash"])["token"]
    clock[0] += 40
    a.lease(key, base["content_hash"], token)
    clock[0] += 40
    with pytest.raises(WindowBusy):
        b.lease(key, base["content_hash"])
    clock[0] += 21
    b.lease(key, base["content_hash"])
    with pytest.raises(WindowBusy):
        a.lease(key, base["content_hash"], token)
    store.save_draft({"parent_id": base["id"], "body": "已有另一修订"})
    with pytest.raises(WindowBusy):
        store.save_draft({"parent_id": base["id"], "document": migrate_report_document(doc)})


def test_abandoned_chapter_expires_without_blocking_or_losing_the_saved_work(tmp_path, monkeypatch):
    store = AnalysisStore(TaskStore(tmp_path).create(title="协作"))
    base = store.save_draft({"document": report_document_from_markdown_body(BODY)})
    digest = base["content_hash"]
    writer = WorkingCopy(store, base["id"], "writer")
    editor = WorkingCopy(store, base["id"], "editor")
    first, second = writer.view()["sections"]
    held = writer.lease(first["id"], digest)
    held["content"][1]["content"][0]["text"] = "利润调整已核实。"
    writer.save(first["id"], digest, held["token"], 0, held["content"])
    writer.lease(first["id"], digest, held["token"], release=True)
    abandoned = editor.lease(second["id"], digest)
    with pytest.raises(WindowBusy, match="保存并退出"):
        writer.revise(digest, base["id"], "manager")
    monkeypatch.setattr("foundry.report_collaboration.time.time", lambda: abandoned["expires"] + 1)
    revised = writer.revise(digest, base["id"], "manager")
    assert "利润调整已核实" in revised["body"] and "现金为 230.00" in revised["body"]
    with pytest.raises(WindowBusy):
        editor.save(second["id"], digest, abandoned["token"], 0, abandoned["content"])


def _ok(response):
    assert response.status_code == 200, response.text[:240]
    return response.json()


@pytest.fixture
def collaboration(tmp_path):
    accounts = {f"credential-{name}": {"workspace": "north", "id": name, "role": role} for name, role in (
        ("profit", "analyst"), ("cash", "analyst"), ("director", "manager"))}
    app = create_app(tmp_path, accounts=accounts)
    clients = []
    for key in accounts:
        c = TestClient(app)
        c.headers["X-CSRF-Token"] = _ok(c.get("/api/session", headers={"Authorization": "Bearer " + key}))["csrfToken"]
        clients.append(c)
    var = tmp_path / "workspaces/north/var"
    store = AnalysisStore(TaskStore(var).create(title="经营分析"))
    draft = store.save_draft({"title": "华宸经营报告", "document": report_document_from_markdown_body(BODY)})
    return store, draft, *clients


def test_two_analysts_one_signed_revision_and_pdf(collaboration, monkeypatch):
    from test_web_render import _browser
    _browser()
    store, base, a, b, manager = collaboration
    sent = []
    monkeypatch.setattr("foundry.notifications.publish_event", lambda *args: sent.append(args))
    prefix = f"/api/tasks/{store.task.id}/reports/"
    url = prefix + base["id"]
    work = _ok(a.get(url + "/working-copy"))
    bound = {"content_hash": base["content_hash"]}
    profit, cash = work["sections"]
    paths = [url + "/sections/" + section["id"] for section in (profit, cash)]
    first = _ok(a.post(paths[0] + "/lease", json=bound))
    other = _ok(b.post(paths[1] + "/lease", json=bound))
    assert b.post(paths[0] + "/lease", json=bound).status_code == 409
    assert b.post(paths[0] + "/lease", json={**bound, "token": first["token"]}).status_code == 409
    for c, path, lease, text in ((a, paths[0], first, "利润已核实。"), (b, paths[1], other, "现金已核实。")):
        lease["content"][1]["content"][0]["text"] = text
        payload = {**bound, "token": lease["token"], "version": 0, "content": lease["content"]}
        _ok(c.post(path, json=payload))
        assert c.post(path, json=payload).status_code == 409
    _ok(a.post(paths[0] + "/lease", json={**bound, "token": first["token"], "release": True}))
    # Cash may still have keystrokes in its browser after an earlier autosave.
    conflict = a.post(url + "/revisions", json={**bound, "parent_id": base["id"]})
    assert conflict.status_code == 409 and "保存并退出" in conflict.json()["detail"]
    assert _ok(b.get(url + "/working-copy"))["successor_id"] is None
    other["content"][1]["content"][0]["text"] += "最后一笔已核查。"
    _ok(b.post(paths[1], json={**bound, "token": other["token"], "version": 1, "content": other["content"]}))
    _ok(b.post(paths[1] + "/lease", json={**bound, "token": other["token"], "release": True}))
    assert manager.post(url + "/review", json={**bound, "accepted": True}).status_code == 409
    assert b.post(url + "/revisions", json={**bound, "parent_id": "0"*32}).status_code == 409
    next_version = _ok(a.post(url + "/revisions", json={**bound, "parent_id": base["id"]}))
    assert next_version["document"]["schema_version"] == 2
    assert all(text in next_version["body"] for text in ("利润已核实", "现金已核实", "最后一笔已核查", "尚未抵销"))
    assert store.get_draft(base["id"]) == base
    assert b.post(url + "/revisions", json={**bound, "parent_id": base["id"]}).status_code == 409
    url = prefix + next_version["id"]
    signed = {"content_hash": next_version["content_hash"]}
    comment = _ok(b.post(url + "/comments", json={**signed, "text": "回款已确认。"}))
    assert comment["author"] == "cash" and comment["content_hash"] == next_version["content_hash"]
    assert manager.post(url + "/publish", json=signed).status_code == 422
    assert manager.post(url + "/review", json={**bound, "accepted": True}).status_code == 409
    assert a.post(url + "/review", json={**signed, "accepted": True}).status_code == 403
    assert b.post(url + "/publish", json=signed).status_code == 403
    assert manager.post(url + "/publish", json={**signed, "published_by": "outsider"}).status_code == 422
    _ok(manager.post(url + "/review", json={**signed, "accepted": True}))
    editing = url + "/sections/" + _ok(b.get(url + "/working-copy"))["sections"][0]["id"] + "/lease"
    held = _ok(b.post(editing, json=signed))
    assert manager.post(url + "/publish", json=signed).status_code == 409
    _ok(b.post(editing, json={**signed, "token": held["token"], "release": True}))
    before = _ok(manager.post(prefix + "export", json={"id": next_version["id"], "format": "md"}))
    receipt = _ok(manager.post(url + "/publish", json=signed))
    assert receipt["published_by"] == receipt["reviewed_by"] == "director"
    assert len(sent) == 1 and sent[0][2:] == ("report_published", receipt)
    assert manager.post(url + "/publish", json=signed).status_code == 409 and len(sent) == 1
    assert publications(store.task) == [receipt]
    assert _ok(manager.get(url + "/published"))["publication"] == receipt
    assert "分析草稿·待复核" in manager.get(before["download_url"]).content.decode()
    after = _ok(manager.post(prefix + "export", json={"id": next_version["id"], "format": "pdf"}))
    assert after["publication_status"] == "published"
    text = "".join(extract_pages(manager.get(after["download_url"]).content))
    assert "分析草稿·待复核" not in text and "director" in text
    assert "利润已核实" in text and "现金已核实" in text
    assert store.get_draft(next_version["id"])["publication_status"] == "draft"
    markers = {r["format"]: r["review_marker"] for r in list_analysis_deliverables(store)["exports"]}
    assert markers == {"md": "分析草稿·待复核", "pdf": ""}
    logs = entries(Principal(store.task.store.var_root, "director", workspace_id="north"))
    assert verify(logs) and any(row["action"] == "report.publish" for row in logs)


@pytest.mark.parametrize("role", ["viewer", "admin"])
def test_published_reader_can_only_open_signed_material(tmp_path, role):
    workspace = "east_" + role
    tasks = TaskStore(tmp_path / "workspaces" / workspace / "var")
    store = AnalysisStore(tasks.create(title="月结文稿", period="2026-08", kind="monthly"))
    hidden = store.save_draft({"title": "内部草稿", "body": "未通过复核", "publication_status": "archived"})
    signed = store.save_draft({"title": "已审定", "body": "本月利润回升。"})
    approval = WorkingCopy(store, signed["id"], "manager")
    approval.review(signed["content_hash"], True)
    approval.publish(signed["content_hash"])
    account = {"id": "reader", "role": role, "workspace": workspace}
    app = create_app(tmp_path, accounts={"current": account, "foreign": {**account, "workspace": "west"},
                                        "limited": {**account, "organizations": ["华东"]}})
    prefix = f"/api/tasks/{store.task.id}/reports/"
    c = TestClient(app)
    c.headers["X-CSRF-Token"] = _ok(c.get("/api/session", headers={"Authorization": "Bearer current"}))["csrfToken"]
    rows = _ok(c.get(prefix + "published"))["reports"]
    assert len(rows) == 1 and rows[0]["id"] == signed["id"] and rows[0]["published_by"] == "manager"
    assert not {"claims", "fact_ids", "run_ids", "_integrity_hash"}.intersection(rows[0])
    detail = _ok(c.get(prefix + signed["id"] + "/published"))
    assert "本月利润回升" in str(detail["document"]) and detail["publication"] == rows[0]
    assert c.get(prefix + hidden["id"] + "/published").status_code == 404
    topic = tasks.create(title="另一个专题")
    assert c.get(f"/api/tasks/{topic.id}/reports/published").status_code == 404
    assert c.get(prefix + signed["id"] + "/working-copy").status_code == 403
    assert c.post(prefix + signed["id"] + "/publish", json={"content_hash": signed["content_hash"]}).status_code == 403
    for token in ("foreign", "limited"):
        reader = TestClient(app)
        _ok(reader.get("/api/session", headers={"Authorization": "Bearer " + token}))
        assert reader.get(prefix + "published").status_code in (403, 404, 422)
        assert reader.get(prefix + signed["id"] + "/published").status_code in (403, 404, 422)
