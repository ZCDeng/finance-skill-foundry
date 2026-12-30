"""Exercise against a migrated, non-superuser test database only."""
from concurrent.futures import ThreadPoolExecutor
import os
from uuid import uuid4

import pytest

from foundry.analysis import AnalysisStore, _new
from foundry.task import TaskStore, session_owner

pytestmark = pytest.mark.skipif(not os.getenv("FOUNDRY_TEST_DATABASE_URL"), reason="needs disposable PostgreSQL")


def test_rls_session_lookup_and_atomic_sequence(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    east, west = [TaskStore(tmp_path / "workspaces" / uuid4().hex / "var") for _ in range(2)]
    task = east.create(title="财务")
    assert east.db is not None
    with west.db.transaction() as db:
        assert db.execute("SELECT count(*) FROM foundry_records WHERE workspace=%s", (east.db.workspace,)).fetchone()[0] == 0
    assert west.list() == []
    assert east.list()[0].id == task.id
    def register(i):
        other = TaskStore(east.var_root).get(task.id)
        return other.record_session(f"session-{i}", role="analysis")
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(register, range(2)))
    assert len(task.sessions()) == 2
    assert session_owner(east, "session-1").id == task.id
    assert session_owner(west, "session-1") is None
    def save(i):
        record = _new(task, index=i)
        east.db.save_analysis(task.id, task.root.relative_to(task.root) / "runs" / (record["id"] + ".json"), record)
        return record
    with ThreadPoolExecutor(20) as workers:
        written = list(workers.map(save, range(20)))
    assert sorted(r["seq"] for r in written) == list(range(1, 21))
    assert len(AnalysisStore(task)._list("runs")) == 20
    assert len(west.db.items(task.id, "runs")) == 0
    task.set_lifecycle_status("trashed")
    east.purge(task.id)
    assert not east.list("all")


def test_dashboard_head_and_chat_cursor_are_workspace_scoped(tmp_path, monkeypatch):
    from foundry.errors import FoundryError
    from foundry.finance_service import FinanceStore

    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    east, west = [TaskStore(tmp_path / "workspaces" / uuid4().hex / "var") for _ in range(2)]
    task = east.create(title="并发协作")
    service = FinanceStore(task)
    assert service._dashboard() is None
    latest = None
    for _ in range(12):
        latest = service._write("dashboards", parent_id=latest and latest["id"], bindings={}, cards=[])
    assert service._dashboard()["id"] == latest["id"]
    assert west.db.latest_dashboard_id(task.id) is None
    ids = [east.db.append(task.id, "chat/demo", {"i": i}) for i in range(3)]
    east.db.append(task.id, "chat/another", {"i": 4})
    assert east.db.last_event(task.id, "chat/demo") == ids[-1]
    assert west.db.last_event(task.id, "chat/demo") == 0
    assert east.db.events(task.id, "chat/demo", ids[1]) == [(ids[2], {"i": 2})]
    # Selecting the head must not bypass record integrity checks.
    east.db.put(task.id, "finance/dashboards", latest["id"], {**latest, "parent_id": None})
    with pytest.raises(FoundryError, match="integrity"):
        service._dashboard()


def test_context_loads_only_the_bound_pg_session(tmp_path, monkeypatch):
    from foundry.context import resolve_context
    from foundry.errors import FoundryError
    from foundry.task import Task

    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    east, west = [TaskStore(tmp_path / "workspaces" / uuid4().hex / "var") for _ in range(2)]
    task = east.create(title="指定会话")
    sibling = east.create(title="其他任务")
    task.record_session("one", role="analysis")
    task.record_session("two", role="analysis")
    monkeypatch.setattr(Task, "sessions", lambda *_: pytest.fail("must not load other sessions"))
    resolved = resolve_context(east.var_root, session_id="one")
    assert (resolved.session_id, resolved.task_id, resolved.context_revision) == ("one", task.id, 1)
    with pytest.raises(FoundryError, match="already belongs"):
        resolve_context(east.var_root, session_id="one", task_id=sibling.id)
    with pytest.raises(FoundryError, match="unknown session"):
        resolve_context(west.var_root, session_id="one")


def test_pg_state_refreshes_names_and_limits_the_method_shelf(tmp_path, monkeypatch):
    from foundry.errors import FoundryError
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    east, west = [TaskStore(tmp_path / "workspaces" / uuid4().hex / "var") for _ in range(2)]
    store = AnalysisStore(east.create(title="当月利润"))
    other = AnalysisStore(east.create(title="下月利润"))
    foreign = AnalysisStore(west.create(title="另一工作空间"))
    source = tmp_path / "actual.csv"
    source.write_text("dimension,profit\n东,12.50\n")
    data = store.add_dataset(source, name="本月")
    revision = store.save_analysis({"question": "利润分析", "bindings": {"actual": data["id"]},
                                    "sql": "SELECT SUM(profit) AS profit FROM actual"})
    method = store.save_method(revision["id"], "可复用利润")
    assert other.state()["datasets"] == []
    assert [m["id"] for m in other.state()["methods"]] == [method["id"]]
    assert not foreign.state()["methods"]
    assert "display_name" not in store.state()["datasets"][0]
    store.rename_dataset_display(data["id"], "经理确认")
    assert store.state()["datasets"][0]["display_name"] == "经理确认"
    east.db.put(store.task.id, "revisions", revision["id"], {**revision, "question": "已改动"})
    with pytest.raises(FoundryError, match="integrity"):
        store.state()


def test_legacy_window_obeys_advisory_and_file_locks(tmp_path, monkeypatch):
    from foundry.errors import WindowBusy
    from foundry.locking import exclusive
    from foundry.window import WindowStore

    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    var = tmp_path / "workspaces" / uuid4().hex / "var"
    store = WindowStore(var)
    window = store.create()
    with store.db.lock("window/" + window.id):
        for timeout in (0, 0.05):
            with pytest.raises(WindowBusy):
                with WindowStore(var).get(window.id).lifecycle_lock(timeout=timeout):
                    pytest.fail("a second API must not enter a busy database window")
    with window.lifecycle_lock():
        with pytest.raises(WindowBusy):
            with exclusive(window.lifecycle_lock_path, timeout=0):
                pytest.fail("legacy catalog still needs protection from file-only writers")
    with window.lifecycle_lock(timeout=0):
        assert window.state == "Open"


def test_locked_query_reads_catalog_identity_once_per_request(tmp_path, monkeypatch):
    from test_workpaper_concurrency import _briefed
    from foundry.query import query_locked
    root = tmp_path / "workspaces" / uuid4().hex
    monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    store, window = _briefed(root)
    window.close()
    assert store.db.get("", "windows", window.id)["catalog_sha256"]
    get = store.db.get
    reads = []

    def read(task, collection, key, *args):
        if collection == "windows":
            reads.append(key)
        return get(task, collection, key, *args)

    monkeypatch.setattr(store.db, "get", read)
    with store.get(window.id) as current:
        assert "40" in query_locked(current, "AR 合计", required_table_ids=["ar"])
    assert reads == [window.id]
    assert store.get(window.id).state == "FollowUp"
