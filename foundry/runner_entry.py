"""Early frozen-interpreter entry, before importing the ordinary storage CLI.

This is not an alternate unsandboxed script command. The private bootstrap
refuses unless the kernel reports active restrictions. Its caller still
installs the complete deny-default profile in runner.py; this check also catches
accidental direct launches of the private entry during packaging/integration.
"""
from __future__ import annotations

import ctypes
import csv  # noqa: F401 - Bundle the supported financial script standard library.
import decimal  # noqa: F401 - included in the frozen interpreter
import json
import os
from pathlib import Path
import random  # noqa: F401 - included in the frozen interpreter
import resource
import socket
import statistics  # noqa: F401 - included in the frozen interpreter
import sys


BOOTSTRAP_FLAG = "--_foundry-runner-bootstrap"
SELF_TEST_FLAG = "--_foundry-runner-self-test"


def linux_status_ok(status: str, parent_filters: int) -> bool:
    fields = dict(line.split(":", 1) for line in status.splitlines() if ":" in line)
    try:
        # The status file is mounted from the supervising namespace. Pid is
        # relative to that mount; the last NSpid is local to the script.
        pids = [int(pid) for pid in fields.get("NSpid", fields["Pid"]).split()]
        return (int(fields["NoNewPrivs"]) == 1 and int(fields["Seccomp"]) == 2
                and int(fields["Seccomp_filters"]) > parent_filters >= 0 and int(fields["CapEff"], 16) == 0
                and pids[0] == int(fields["Pid"]) and pids[-1] == 1 and len(fields["Uid"].split()) == 4
                and all(int(uid) > 0 for uid in fields["Uid"].split()))
    except (KeyError, ValueError, IndexError):
        return False


def verify_linux(parent_filters: int) -> None:
    # Require a new kernel filter beyond any inherited container policy before the ready marker.
    if (os.getpid() != 1 or os.getuid() == 0 or not linux_status_ok(Path("/proc/self/status").read_text(), parent_filters)
            or os.getcwd() != "/output" or not 0 < resource.getrlimit(resource.RLIMIT_AS)[1] <= 512 * 1024**2):
        raise SystemExit("Linux sandbox isolation self-test failed")
    # A buffered writer may fail during finalization even when write() returned
    # successfully. Never certify a truncated workbook as a successful output.
    import errno

    def report_unraisable(event):
        if isinstance(event.exc_value, OSError) and event.exc_value.errno in {errno.ENOSPC, errno.EFBIG}:
            try:
                os.write(2, b"Output exceeds the 16 MiB sandbox limit.\n")
            finally:
                os._exit(1)
        sys.__unraisablehook__(event)

    sys.unraisablehook = report_unraisable


def _sandbox_active() -> bool:
    if sys.platform != "darwin":
        return False
    try:
        library = ctypes.CDLL("/usr/lib/libsandbox.dylib")
        check = library.sandbox_check
        check.restype = ctypes.c_int
        return all(check(os.getpid(), operation, 0) == 1 for operation in (b"process-fork", b"network-outbound"))
    except (AttributeError, OSError):
        return False


def _self_test(workspace: Path) -> int:
    from foundry.runner import run_script

    workspace.mkdir(parents=True, exist_ok=True)
    outside = workspace.parent / "runner-forbidden-fixture.txt"
    outside.write_text("non-sensitive packaging fixture")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    address = listener.getsockname()
    code = f'''
import csv, decimal, statistics, socket, os
import openpyxl
from pathlib import Path
assert decimal.Decimal("0.1") + decimal.Decimal("0.2") == decimal.Decimal("0.3")
assert statistics.mean([1, 2, 3]) == 2
try:
    Path({str(outside)!r}).read_text()
except PermissionError:
    pass
else:
    raise AssertionError("frozen runner escaped its filesystem scope")
try:
    socket.create_connection({address!r}, timeout=1)
except PermissionError:
    pass
else:
    raise AssertionError("frozen runner can connect to the network")
try:
    child = os.fork()
except PermissionError:
    pass
else:
    if child == 0:
        os._exit(1)
    os.waitpid(child, 0)
    raise AssertionError("frozen runner can fork")
Path("chart.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"><rect width="30" height="10"/></svg>')
print("frozen runner verified")
'''
    try:
        result = run_script(workspace, code)
    finally:
        listener.close()
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "succeeded" and result["stdout"] == "frozen runner verified\n" else 1


def dispatch(argv: list[str]) -> int | None:
    """Return None for ordinary CLI arguments; no canonical imports on bootstrap."""
    if not argv or argv[0] not in (BOOTSTRAP_FLAG, SELF_TEST_FLAG):
        return None
    if len(argv) != 2:
        print("Runner internal entry requires exactly one path.", file=sys.stderr)
        return 2
    if argv[0] == SELF_TEST_FLAG:
        return _self_test(Path(argv[1]).resolve())
    if not _sandbox_active():
        print("Refusing runner bootstrap outside the required OS sandbox.", file=sys.stderr)
        return 3
    # Frozen import paths are supplied by the bundle; parent runner passes only
    # its task environment. No normal CLI imports or task-store constructors run.
    script = Path(argv[1])
    exec(compile(script.read_bytes(), str(script), "exec"), {"__name__": "__main__"})
    return 0
