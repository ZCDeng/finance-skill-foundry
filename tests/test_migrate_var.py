"""A migrated desktop conversation must be recoverable in the right Web account."""
import json
import os
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from foundry.agent_server import server
from foundry.analysis import AnalysisStore
from foundry.db import repository
from foundry.errors import FoundryError
from foundry.task import TaskStore
from foundry.web.app import create_app
from foundry.web.routes.agent import Stream
from tools.migrate_var_to_pg import migrate
from web_helpers import call

pytestmark = pytest.mark.skipif(not os.getenv("FOUNDRY_TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")


@pytest.fixture
def legacy(tmp_path, monkeypatch):
    from shutil import copytree
    old = tmp_path / "desktop" / "var"
    task = TaskStore(old).create(title="八月")
    analysis = AnalysisStore(task)
    source = tmp_path / "source.csv"
    source.write_text("account,amount\nrevenue,23\n")
    dataset = analysis.add_dataset(source, name="收入表")
    sid = server.register(old, {"taskId": task.id, "role": "analysis"})["sessionId"]
    directory = task.root / "conversations"
    directory.mkdir()
    (directory / f"{sid}.json").write_text(json.dumps({
        "events": [{"type": "user", "text": "本月收入？"}, {"type": "text", "text": "23 元"}], "pending": [],
        "state": {"private": "do not send this to the browser"},
    }))
    task.record_session("child", role="analysis", parent_session_id=sid)
    (directory / f"{sid}.children").write_text(json.dumps({
        "type": "child", "sessionId": "child", "event": {"type": "text", "text": "明细已核对"}}) + "\n")
    ws = uuid4().hex
    root = tmp_path / "workspaces" / ws / "var"
    copytree(old, root)
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    return root, repository(root), task.id, sid, dataset["id"]


def login(app, user):
    client = TestClient(app)
    receipt = client.get("/api/session", headers={"Authorization": "Bearer " + user}).raise_for_status().json()
    client.headers["X-CSRF-Token"] = receipt["csrfToken"]
    return client


def test_migrate_conversations_private_and_replayable(legacy, tmp_path):
    root, db, tid, sid, dataset = legacy
    sessions = root / "tasks" / tid / "sessions.jsonl"
    original = sessions.read_bytes()
    owners = {sid: "mei"}
    dry = migrate(root, db, dry_run=True, owners=owners)
    assert dry["threads"] == 1 and dry["chat_events"] == 3
    assert db.items("", "tasks") == {} and db.events(tid, "chat/" + sid) == []
    assert migrate(root, db, owners=owners) == dry
    history = db.events(tid, "chat/" + sid)
    assert migrate(root, db, owners=owners) == dry
    assert db.events(tid, "chat/" + sid) == history and len(history) == 3
    assert sessions.read_bytes() == original
    assert db.bound_session(sid)[1]["workspace_path"] == str(root.parent / "workspace" / tid)
    assert db.bound_session("child")[1]["snapshot_ids"] == [dataset]
    accounts = {user: {"id": user, "role": "analyst", "workspace": db.workspace} for user in ("mei", "lin")}
    app = create_app(tmp_path, accounts=accounts)
    mei, lin = login(app, "mei"), login(app, "lin")
    assert lin.get(f"/api/tasks/{tid}/threads").json() == []
    assert call(lin, "agentHistory", sid).status_code == 404
    assert call(mei, "agentResume", tid).json()["sessionId"] == sid
    result = call(mei, "agentHistory", sid).json()
    assert [e["type"] for e in result["events"]] == ["user", "text", "child"]
    assert result["events"][0]["author"] == "mei" and not result["shared"]
    assert "do not send" not in str(result)
    assert result["lastEventId"] == history[-1][0]
    assert Stream(root, result).read(history[1][0]) == history[2:]
    assert call(mei, "analysisState", tid).json()["datasets"][0]["id"] == dataset


def test_legacy_without_owner_is_flagged_not_assigned_by_default(legacy):
    root, db, tid, sid, _ = legacy
    assert migrate(root, db, dry_run=True)["unassigned_threads"] == 1
    with pytest.raises(FoundryError, match="归属"):
        migrate(root, db)
    assert not db.items("", "tasks")
    assert migrate(root, db, owner="mei")["threads"] == 1
    with pytest.raises(FoundryError, match="已有不同版本"):
        migrate(root, db, owner="lin")
    assert db.get("", "threads", sid)["owner"] == "mei"


def test_bad_legacy_metadata_fails_atomically(legacy):
    root, db, tid, sid, _ = legacy
    file = root / "tasks" / tid / "conversations" / f"{sid}.json"
    secret = root.parent / "unrelated"
    secret.write_text(file.read_text())
    file.unlink()
    file.symlink_to(secret)
    with pytest.raises(FoundryError, match="目录"):
        migrate(root, db, owner="mei")
    assert db.items("", "tasks") == {}


def test_file_web_registry_audit_and_sqlite_are_restored_together(tmp_path, monkeypatch):
    from foundry.analysis_visibility import publish, thread
    from foundry.identity import current
    from foundry.web import audit
    from foundry.web.deps import Principal
    from foundry.web.routes.agent import Inbox, open_thread

    ws = uuid4().hex
    root = tmp_path / "workspaces" / ws / "var"
    monkeypatch.delenv("FOUNDRY_DATABASE_URL", raising=False)
    task = TaskStore(root).create(title="共享八月")
    author = Principal(root, "mei", "analyst", ws, "assistant")
    analysis = AnalysisStore(task)
    source = tmp_path / "local.csv"
    source.write_text("cost\n22\n")
    snapshot = analysis.add_dataset(source, name="成本")
    team = open_thread(author, task.id, shared=True)
    private = open_thread(author, task.id)
    viewer = open_thread(Principal(root, "reader", "viewer", ws, "assistant"), task.id)
    Stream(root, viewer).emit({"type": "text", "text": "只读回复"})
    channel = Stream(root, team)
    channel.emit({"type": "user", "text": "成本是多少？", "author": "mei"})
    channel.emit({"type": "text", "text": "22 元"})
    with Inbox(root, team).change() as state:
        state["seen"]["prior"] = "done"
    identity = current.set(author)
    scope = thread.set(private)
    try:
        revision = analysis.save_analysis({"question": "成本", "sql": "SELECT cost FROM src",
                                           "bindings": {"src": snapshot["id"]}})
        run = analysis.run_analysis(revision["id"])
        publish(task, run, private, author)
    finally:
        thread.reset(scope)
        current.reset(identity)
    audit.record(author, "thread.publish", run["id"])
    expected = audit.entries(author)
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    db = repository(root)
    counts = migrate(root, db)
    assert counts["threads"] == 3 and counts["chat_events"] == 3 and counts["audit_events"] == 1
    assert migrate(root, db) == counts
    assert audit.entries(author) == expected and audit.verify(expected)
    assert Inbox(root, team).read()["seen"] == {"prior": "done"}
    app = create_app(tmp_path, accounts={
        "lin": {"id": "lin", "role": "analyst", "workspace": ws},
        "reader": {"id": "reader", "role": "viewer", "workspace": ws},
    })
    lin = login(app, "lin")
    assert lin.get(f"/api/tasks/{task.id}/threads").json() == [team]
    assert call(lin, "agentHistory", team["sessionId"]).json()["events"][1]["text"] == "22 元"
    assert call(lin, "agentHistory", private["sessionId"]).status_code == 404
    assert call(lin, "analysisState", task.id).json()["runs"][0]["id"] == run["id"]
    reader = login(app, "reader")
    assert call(reader, "agentHistory", viewer["sessionId"]).json()["events"][0]["text"] == "只读回复"


def test_conflicting_journal_rolls_back_all_new_records(legacy):
    root, db, tid, sid, _ = legacy
    db.append(tid, "chat/" + sid, {"type": "text", "text": "newer response"})
    with pytest.raises(FoundryError, match="已有不同版本"):
        migrate(root, db, owner="mei")
    assert not db.items("", "tasks") and not db.items("", "threads")
    assert len(db.events(tid, "chat/" + sid)) == 1


def test_equal_snapshot_bytes_from_two_periods_keep_both_refresh_histories(tmp_path, monkeypatch):
    from foundry.source_refresh import SourceRefreshService, SourceScope

    ws = uuid4().hex
    root = tmp_path / "workspaces" / ws / "var"
    monkeypatch.delenv("FOUNDRY_DATABASE_URL", raising=False)
    task = TaskStore(root).create(title="月度导出")
    source = tmp_path / "repeated.csv"
    source.write_text("account,amount\nrevenue,0\n")
    service = SourceRefreshService(task)
    for month in ("2026-07", "2026-08"):
        scope = SourceScope("sales", "company", "ledger", "east", month, "CNY", month + "-28")
        service.refresh_file(source, scope=scope, file_identity_policy="snapshot_only")
    previous = service.batches()
    assert len(previous) == len({row["dataset_id"] for row in previous}) == 2
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    db = repository(root)
    assert migrate(root, db)["datasets"] == 2
    after = TaskStore(root).get(task.id)
    assert SourceRefreshService(after).batches() == previous
    assert len(AnalysisStore(after).published_datasets()) == 2
    # The changed index must still enforce ordinary file uniqueness.
    upload = {"source_hash": "ordinary-upload", "metadata": {}, "transformation": {}}
    db.put(task.id, "datasets", uuid4().hex, upload, immutable=True)
    with pytest.raises(FoundryError, match="相同的记录或来源"):
        db.put(task.id, "datasets", uuid4().hex, upload, immutable=True)


def test_desktop_history_requires_a_member_of_the_actual_destination(legacy, monkeypatch):
    root, db, tid, sid, _ = legacy
    monkeypatch.setenv("FOUNDRY_ACCOUNTS", json.dumps({
        "m": {"workspace": db.workspace, "id": "mei", "role": "analyst"},
        "l": {"workspace": "other", "id": "lin", "role": "analyst"},
        "v": {"workspace": db.workspace, "id": "reader", "role": "viewer"},
        "s": {"workspace": db.workspace, "id": "limited", "role": "manager", "organizations": ["上海"]},
    }))
    for owner in ("lin", "reader", "limited"):
        with pytest.raises(FoundryError, match="目标工作空间"):
            migrate(root, db, owner=owner)
    assert db.items("", "tasks") == {}
    assert migrate(root, db, owner="mei")["threads"] == 1
    assert db.get("", "threads", sid)["taskId"] == tid


@pytest.fixture
def locked_legacy(legacy, monkeypatch):
    from test_workpaper_concurrency import _briefed
    root, db, tid, *_ = legacy
    with monkeypatch.context() as env:
        for key in ("FOUNDRY_DATABASE_URL", "FOUNDRY_BLOB_ROOT", "FOUNDRY_BLOB_URL"):
            env.delenv(key, raising=False)
        _, window = _briefed(root.parent)
        window.bind_task(tid)
        window.close()
    return root, db, window


def test_migrate_locked_window_reads_the_verified_object(locked_legacy):
    from foundry.blobstore import digest
    from foundry.window import WindowStore
    root, db, old = locked_legacy
    source = old.catalog_path()
    key = digest(source)
    assert migrate(root, db, dry_run=True, owner="lin")["windows"] == 1
    assert not (root / "objects").exists() and db.get("", "windows", old.id) is None
    for _ in range(2):
        assert migrate(root, db, owner="lin")["windows"] == 1
    assert db.get("", "windows", old.id) == {"state": "Briefed", "catalog_sha256": key}
    assert not (old.root / "catalog.sha256").exists()
    source.unlink()
    window = WindowStore(root).get(old.id)
    window._set_state("FollowUp")
    assert db.get("", "windows", old.id)["catalog_sha256"] == key
    assert window.catalog_path().name == key and not window.catalog_path().stat().st_mode & 0o222
    try:
        assert window.query("SELECT amount FROM ar") == [(40,)]
    finally:
        window.close()


def test_locked_window_corruption_rolls_back_workspace(locked_legacy):
    root, db, old = locked_legacy
    manifest = json.loads(old.lock_path.read_text())
    manifest["named"]["ar"]["loaded_hash"] = "0" * 64
    old.lock_path.write_text(json.dumps(manifest))
    with pytest.raises(FoundryError, match="ar"):
        migrate(root, db, owner="lin")
    assert not (root / "objects").exists()
    assert db.get("", "tasks", old.task_id) is None
