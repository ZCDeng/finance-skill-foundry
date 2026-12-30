import os
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from foundry import analysis_jobs
from foundry.analysis_jobs import JobStore
from foundry.context import resolve_context
from foundry.task import TaskStore
from foundry.web.app import create_app


@pytest.mark.parametrize("postgres", [False, True])
def test_server_reaps_expired_jobs_without_a_browser(tmp_path, monkeypatch, postgres):
    if postgres:
        if not os.getenv("FOUNDRY_TEST_DATABASE_URL"):
            pytest.skip("requires disposable PostgreSQL")
        monkeypatch.setenv("FOUNDRY_DATABASE_URL", os.environ["FOUNDRY_TEST_DATABASE_URL"])
    else:
        monkeypatch.delenv("FOUNDRY_DATABASE_URL", raising=False)
    monkeypatch.setattr(analysis_jobs, "RENEW_SECONDS", 0.05)
    workspace = uuid4().hex
    var = tmp_path / "workspaces" / workspace / "var"
    task = TaskStore(var).create(title="租约清理")
    task.record_session("parent", role="analysis")
    context = resolve_context(var, session_id="parent")
    jobs = JobStore(task)
    expired, live = [jobs.create(context, "child", {"prompt": "核对"}) for _ in range(2)]
    expired["lease_until"] = time.time() - 1
    jobs._write(expired)
    task.set_lifecycle_status("archived")
    accounts = {"staff": {"workspace": workspace, "id": "mei", "role": "manager"}}
    with TestClient(create_app(tmp_path, accounts=accounts)):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline and jobs.get(expired["id"])["status"] != "failed":
            time.sleep(0.05)
    assert jobs.get(expired["id"])["result"]["recovery"] == "lease_expired"
    assert jobs.get(live["id"])["status"] == "queued"
