"""Transport safety and actual execution through the Linux sidecar when provisioned."""
import hashlib
import io
import os
from pathlib import Path
import sys
import time

import pytest

from foundry import runner
from foundry.compute import script_worker
from foundry.runner_entry import linux_status_ok


def test_child_status_has_matching_outer_and_inner_namespace_pids():
    status = "Pid: 8\nNSpid: 8 1\nUid: 1000 1000 1000 1000\nSeccomp: 2\nSeccomp_filters: 2\nCapEff: 0\nNoNewPrivs: 1"
    assert linux_status_ok(status, 1)
    for pids in ("7 1", "8 2", "8", ""):
        assert not linux_status_ok(status.replace("NSpid: 8 1", "NSpid: " + pids), 1)


@pytest.mark.parametrize("path,size", [("../outside", 1), ("/absolute", 1), ("x", -1), ("a", 16 * 1024**2 + 1)])
def test_receiving_output_requires_bounded_relative_paths(tmp_path, path, size):
    with pytest.raises(ValueError):
        script_worker._receive(io.BytesIO(b"x"), tmp_path, [{"path": path, "size": size, "sha256": ""}])
    assert not list(tmp_path.iterdir())


def test_input_scope_and_integrity(tmp_path):
    item = {"path": "private/data", "size": 1, "sha256": hashlib.sha256(b"x").hexdigest()}
    with pytest.raises(ValueError):
        script_worker._receive(io.BytesIO(b"x"), tmp_path, [item], inputs=True)
    item["path"] = "inputs/data"
    with pytest.raises(ValueError, match="校验"):
        script_worker._receive(io.BytesIO(b"y"), tmp_path, [item], inputs=True)


def test_configured_unavailable_worker_never_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("FOUNDRY_SCRIPT_SOCKET", str(tmp_path / "absent.sock"))
    assert runner.run_script(tmp_path, "print('unexpected')")["status"] == "unavailable"


requires_worker = pytest.mark.skipif(not os.getenv("FOUNDRY_SCRIPT_SOCKET"), reason="requires isolated worker")


@requires_worker
def test_real_worker_and_limits(tmp_path):
    result = runner.run_script(tmp_path, "pass")
    assert result["status"] == "succeeded", result["stderr"]
    assert result["environment"]["backend"] == "linux-nsjail"
    assert result["duration_seconds"] < 1
    print("empty_seconds", result["duration_seconds"])
    (tmp_path / "inputs").mkdir()
    ledger = tmp_path / "inputs" / "金额.csv"
    ledger.write_text("42.50")
    result = runner.run_script(tmp_path, """
from pathlib import Path
import json, os
assert os.getpid() == 1 and os.getuid() != 0
assert not {'FOUNDRY_SCRIPT_SOCKET','FOUNDRY_DATABASE_URL','FOUNDRY_ACCOUNTS'} & os.environ.keys()
assert not Path('/app').exists() and not Path('/data').exists()
path = Path(os.environ["FOUNDRY_INPUTS"]) / '金额.csv'
assert json.loads(Path(os.environ['FOUNDRY_CONTEXT']).read_text())['month'] == '2026-08'
try:
    path.write_text('0')
except OSError:
    pass
else:
    raise AssertionError('input writable')
Path('receipt.csv').write_text(path.read_text())
""", context={"month": "2026-08"})
    assert result["status"] == "succeeded", result["stderr"]
    assert (Path(result["workspace"]) / "receipt.csv").read_text() == ledger.read_text() == "42.50"
    assert runner.run_script(tmp_path, "printf '42'", language="shell")["stdout"] == "42"
    assert runner.run_script(tmp_path, "import time; time.sleep(5)", timeout=0.5)["status"] == "timeout"
    start = time.monotonic()
    assert runner.run_script(tmp_path, "import time; time.sleep(5)",
                             cancel_check=lambda: time.monotonic() - start > 0.2)["status"] == "cancelled"
    assert runner.run_script(tmp_path, "print(7)")["stdout"] == "7\n"
    assert time.monotonic() - start < 3


@requires_worker
def test_worker_does_not_archive_partial_results(tmp_path):
    result = runner.run_script(tmp_path, """
from pathlib import Path
Path('partial.csv').write_text('unverified')
for i in range(2):
    open(str(i), 'wb').write(b'x' * (9 * 1024**2))
""")
    assert result["status"] in {"failed", "output_limit"} and result["stderr"]
    assert result["outputs"] == []
    assert not list(Path(result["workspace"]).iterdir())
