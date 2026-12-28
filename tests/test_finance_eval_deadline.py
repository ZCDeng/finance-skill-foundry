"""An OS process supervisor enforces the case budget even when the SDK blocks its event loop."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import sys
import signal
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("deadline_verifier", ROOT / "tools/verify_finance_evals.py")
V = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(V)


def persist_evidence(name, value):
    if destination := os.environ.get("FOUNDRY_DEADLINE_EVIDENCE_DIR"):
        output = Path(destination)
        output.mkdir(parents=True, exist_ok=True)
        (output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def test_supervisor_stops_blocked_interpreter_and_retains_unstarted_slot_identities(tmp_path):
    path = tmp_path / "session.json"
    script = tmp_path / "blocked.py"
    script.write_text("""
import json, sys, time
from pathlib import Path
Path(sys.argv[1]).write_text(json.dumps({"status":"running", "deadline_policy":"absolute-case-v1",
 "cases":[{"id":"first", "completed":False, "calls":[],
 "deadline":{"schema_version":1, "limit_ms":150, "started_monotonic_ns":str(time.monotonic_ns()),
 "expires_at_epoch_ms":time.time()*1000+150, "exceeded":False}}]}))
time.sleep(10)
""")
    cases = [{"id": name, "slot": {"repeat": repeat}, "taskId": f"task-{name}",
              "sessionId": f"session-{name}", "inputSha256": f"hash-{name}"}
             for repeat, name in enumerate(("first", "second"), 1)]
    child = subprocess.Popen([sys.executable, str(script), str(path)], start_new_session=True)
    started = time.monotonic()
    try:
        report = V._wait_report(child, path, 5, cases=cases)
        assert time.monotonic() - started < 2
        assert child.poll() is not None
    finally:
        V._stop(child)
    first, second = report["cases"]
    assert first["completed"] is False
    assert first["deadline"]["exceeded"] is True
    assert first["deadline"]["phase"] == "independent_supervisor"
    assert first["duration_ms"] >= 150
    assert first["deadline"]["supervisor_termination"]["returncode"] is not None
    assert second["execution_status"] == "not_started"
    assert second["slot"] == {"repeat": 2}
    assert second["error"] == "not_started_due_to_supervisor_stop"
    assert "started_at" not in second
    assert json.loads(path.read_text()) == report
    assert path.with_name(path.name + ".supervisor.jsonl").exists()
    persist_evidence("blocked-event-loop.json", report)


def test_unconfirmed_termination_is_a_failed_auditable_observation(monkeypatch, tmp_path):
    from types import SimpleNamespace

    def denied(*args, **kwargs):
        raise PermissionError("synthetic termination refusal")

    monkeypatch.setattr(V, "_stop", denied)
    child = SimpleNamespace(pid=123, returncode=None, poll=lambda: None)
    row = {"id": "refused", "completed": True, "deadline": {"schema_version": 1, "limit_ms": 150}}
    path = tmp_path / "report.json"
    report = V._supervisor_timeout(child, path, {"cases": [row]}, row, [], time.monotonic())
    assert report["supervisor"]["status"] == "termination_unconfirmed"
    assert row["deadline"]["runtime_terminated"] is False
    assert row["deadline"]["supervisor_termination"]["confirmed"] is False
    assert "PermissionError" in row["deadline"]["supervisor_termination"]["error"]
    assert not V._case_completed(row)
    assert json.loads(path.read_text()) == report


def test_hard_stop_kills_same_group_descendant_that_ignores_sigterm(tmp_path):
    pidfile = tmp_path / "descendant.pid"
    child_code = "import os,signal,time;from pathlib import Path;signal.signal(signal.SIGTERM,signal.SIG_IGN);Path(__import__('sys').argv[1]).write_text(str(os.getpid()));time.sleep(100)"
    parent_code = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]);time.sleep(100)"
    child = subprocess.Popen([sys.executable, "-c", parent_code, child_code, str(pidfile)], start_new_session=True)
    descendant = None
    try:
        until = time.monotonic() + 3
        while not pidfile.exists() and time.monotonic() < until:
            time.sleep(0.02)
        descendant = int(pidfile.read_text())
        V._stop(child, grace_seconds=0)
        assert child.returncode == -signal.SIGKILL
        # A zombie is already stopped; its init-owned reap can lag group death.
        until = time.monotonic() + 2
        state = ""
        while time.monotonic() < until:
            state = subprocess.run(["ps", "-p", str(descendant), "-o", "stat="], text=True, capture_output=True).stdout.strip()
            if not state or state.startswith("Z"):
                break
            time.sleep(0.02)
        assert not state or state.startswith("Z"), state
        persist_evidence("same-group-descendant.json", {"parent_returncode": child.returncode,
            "strategy": "SIGKILL_process_group", "descendant_state": state, "stopped": True})
    finally:
        if child.poll() is None:
            V._stop(child, grace_seconds=0)
        if descendant:
            try:
                os.kill(descendant, signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_new_deadline_receipt_prevents_late_completion_credit_without_reinterpreting_history():
    historical = {"completed": True, "duration_ms": 424251,
                  "events": [{"type": "turn/end", "data": {"reason": {"kind": "completed"}}}]}
    assert V._case_completed(historical)
    current = {**historical, "deadline": {"schema_version": 1, "limit_ms": 420000, "exceeded": False}}
    assert not V._case_completed(current)
    current["duration_ms"] = 419999
    assert V._case_completed(current)
    current["deadline"]["exceeded"] = True
    assert not V._case_completed(current)


def test_supervisor_does_not_spend_execution_budget_on_state_capture(tmp_path):
    path = tmp_path / "session.json"
    path.write_text(json.dumps({"status": "completed", "deadline_policy": "absolute-case-v1", "cases": [
        {"id": "done", "completed": True, "duration_ms": 80, "evidence_collection_ms": 500,
         "deadline": {"schema_version": 1, "limit_ms": 100, "expires_at_epoch_ms": 0,
                      "execution_ended": True, "exceeded": False}}]}))
    # A completed report is enough; no process or timer is allowed to rewrite it.
    report = V._wait_report(None, path, 1)
    assert V._case_completed(report["cases"][0])


def test_supervisor_stops_stuck_active_row_without_losing_prior_cases(tmp_path):
    path = tmp_path / "session.json"
    prior = {"id": "done", "completed": True}
    path.write_text(json.dumps({"status": "running", "cases": [prior]}))
    progress = path.with_name(path.name + ".active")
    progress.write_text(json.dumps({"status": "running", "deadline_policy": "absolute-case-v1", "cases": [
        {"id": "stuck", "deadline": {"schema_version": 1, "limit_ms": 100, "expires_at_epoch_ms": 0,
                                     "execution_ended": False, "exceeded": True}}]}))
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"], start_new_session=True)
    try:
        result = V._wait_report(child, path, 3, cases=[{"id": "later", "sessionId": "s", "taskId": "t", "inputSha256": "h"}])
    finally:
        V._stop(child)
    done, stuck, later = result["cases"]
    assert done == prior
    assert stuck["deadline"]["supervisor_termination"]["confirmed"]
    assert later["execution_status"] == "not_started"
    assert json.loads(path.read_text()) == result
