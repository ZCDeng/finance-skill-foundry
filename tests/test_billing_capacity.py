"""A shared host bounds heavy billing work without serializing normal reads."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
import threading

import pytest

from foundry import duckdb_offline
from foundry.compute.billing_limits import billing_job
from foundry.errors import FoundryError, WindowBusy


def test_two_slots_and_recovery_after_failed_job(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_VAR", str(tmp_path))
    monkeypatch.setenv("FOUNDRY_BILLING_MAX_JOBS", "2")

    def try_job():
        with billing_job(timeout=0):
            return True

    with ThreadPoolExecutor(max_workers=1) as pool:
        with billing_job():
            assert pool.submit(try_job).result()
            with pytest.raises(ValueError):
                with billing_job():
                    with pytest.raises(WindowBusy, match="收费"):
                        pool.submit(try_job).result()
                    raise ValueError("failed calculation")
            assert pool.submit(try_job).result()


def test_busy_slot_waits_for_running_job(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_VAR", str(tmp_path))
    monkeypatch.setenv("FOUNDRY_BILLING_MAX_JOBS", "1")
    started = threading.Event()

    def wait():
        started.set()
        with billing_job(timeout=2):
            return "done"

    with ThreadPoolExecutor(max_workers=1) as pool:
        with billing_job():
            job = pool.submit(wait)
            assert started.wait(1) and not job.done()
        assert job.result(timeout=3) == "done"


def test_billing_budget_and_low_memory_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv("FOUNDRY_BILLING_THREADS", raising=False)
    monkeypatch.setenv("FOUNDRY_BILLING_MEMORY_MB", "1024")
    for low, expected in [("0", "1024 MB"), ("1", "256 MB")]:
        monkeypatch.setenv("FOUNDRY_BILLING_LOW_MEMORY", low)
        with duckdb_offline.billing_connection(":memory:", tmp_path) as connection:
            assert connection.memory_limit == expected
            assert connection.execute("SELECT current_setting('threads')").fetchone() == (1 if low == "1" else 2,)


def test_second_process_observes_the_same_slot(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_VAR", str(tmp_path))
    monkeypatch.setenv("FOUNDRY_BILLING_MAX_JOBS", "1")
    script = """
from foundry.compute.billing_limits import billing_job
from foundry.errors import WindowBusy
try:
    with billing_job(timeout=0):
        print('acquired')
except WindowBusy:
    print('busy')
"""
    with billing_job():
        assert subprocess.check_output([sys.executable, "-c", script], text=True).strip() == "busy"
    assert subprocess.check_output([sys.executable, "-c", script], text=True).strip() == "acquired"


def test_invalid_budget_is_rejected_before_creating_spill_files(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_BILLING_MEMORY_MB", "2048")
    monkeypatch.setenv("FOUNDRY_BILLING_LOW_MEMORY", "0")
    with pytest.raises(FoundryError, match="预算"):
        duckdb_offline.billing_connection(":memory:", tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("low,threads", [("0", 3), ("1", 1)])
def test_billing_threads_can_be_tuned_but_low_memory_remains_serial(tmp_path, monkeypatch, low, threads):
    monkeypatch.setenv("FOUNDRY_BILLING_LOW_MEMORY", low)
    monkeypatch.setenv("FOUNDRY_BILLING_THREADS", "3")
    with duckdb_offline.billing_connection(":memory:", tmp_path) as db:
        assert db.execute("SELECT current_setting('threads')").fetchone() == (threads,)
