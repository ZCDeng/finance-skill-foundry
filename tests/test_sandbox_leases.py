import os
from pathlib import Path
import sys
import time

import pytest

from foundry import analysis_jobs, runner
from foundry.analysis_jobs import JobStore
from foundry.compute import linux_sandbox
from foundry.errors import FoundryError
from foundry.runner_entry import linux_status_ok
from test_analysis_jobs import _context


def test_lease_expiration_is_terminal_even_if_worker_posts_late(tmp_path, monkeypatch):
    task, context = _context(tmp_path)
    store = JobStore(task)
    job = store.create(context, "child", {"prompt": "工作"})
    args = {"child_session_id": job["child_session_id"], "session_id": "parent"}
    started = store.started(job["id"], **args)
    with pytest.raises(FoundryError, match="runtime child"):
        store.renew(job["id"], "someone-else")
    monkeypatch.setattr(analysis_jobs.time, "time", lambda: started["lease_until"] - 3)
    assert store.renew(job["id"], job["child_session_id"])
    assert not store.reap()
    expiry = store.get(job["id"])["lease_until"]
    assert expiry > started["lease_until"]
    monkeypatch.setattr(analysis_jobs.time, "time", lambda: expiry)
    assert not store.renew(job["id"], job["child_session_id"])
    assert store.reap() == [job["id"]]
    assert not store.reap()
    late = store.settle(job["id"], "completed", {}, **args)
    assert late["status"] == "failed" and late["result"]["recovery"] == "lease_expired"


def test_renewal_fences_stale_reaper_and_real_child_heartbeats(tmp_path, monkeypatch):
    assert analysis_jobs.RENEW_SECONDS == 5
    monkeypatch.setattr(analysis_jobs, "RENEW_SECONDS", 0.05)
    task, context = _context(tmp_path)
    store = JobStore(task)
    job = store.create(context, "child", {"prompt": "工作"}, runtime_pid=os.getpid())
    args = {"child_session_id": job["child_session_id"], "session_id": "parent"}
    start = store.started(job["id"], runtime_pid=os.getpid(), **args)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and store.get(job["id"])["lease_until"] == start["lease_until"]:
        time.sleep(0.02)
    assert store.get(job["id"])["lease_until"] > start["lease_until"]
    assert store.settle(job["id"], "failed", {}, only_if_expired=True, **args)["status"] == "running"
    store.settle(job["id"], "completed", {}, **args)
    assert not store.renew(job["id"], job["child_session_id"])


def test_linux_container_filter_alone_never_authorizes_code():
    status = "Pid: 1\nUid: 1000 1000 1000 1000\nSeccomp: 2\nSeccomp_filters: 2\nCapEff: 0000\nNoNewPrivs: 1"
    assert linux_status_ok(status, 1)
    assert not linux_status_ok(status, 2)
    assert not linux_status_ok(status.replace("CapEff: 0000", "CapEff: 0001"), 1)
    assert not linux_status_ok(status.replace("NoNewPrivs: 1", "NoNewPrivs: 0"), 1)
    assert not linux_status_ok("", 0)


def test_linux_command_has_mandatory_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr(linux_sandbox, "available", lambda: True)
    args = linux_sandbox.command(Path("/usr/bin/python3"), tmp_path / "script", [tmp_path / "inputs"],
                                 tmp_path / "scratch", None, {}, 5)
    policy = args[args.index("--seccomp_string") + 1]
    assert all(call in policy for call in ["clone", "clone3", "socket", "connect", "unshare"])
    assert "--iface_no_lo" in args and args[args.index("--rlimit_as") + 1] == "512"
    assert args[args.index("--rlimit_fsize") + 1] == "16"
    assert args[args.index(str(tmp_path / "inputs") + ":/inputs") - 1] == "--bindmount_ro"
    assert args.count("--bindmount") == 1


@pytest.mark.skipif(sys.platform != "linux" or not (linux_sandbox.available() or os.getenv("FOUNDRY_SCRIPT_SOCKET")),
                    reason="requires provisioned nsjail")
@pytest.mark.parametrize("code", ["import socket; socket.socket()", "import os; os.fork()",
                                  "open('large', 'wb').write(b'x' * 16777217)"])
def test_real_linux_refusals(tmp_path, code):
    result = runner.run_script(tmp_path, code)
    assert result["status"] in {"failed", "output_limit"} and result["stderr"]
    assert result["outputs"] == []
