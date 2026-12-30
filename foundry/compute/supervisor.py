"""Fresh workers for trusted engine code only. No user scripts in this process boundary."""
from __future__ import annotations

from multiprocessing import get_context
from pathlib import Path
import resource
import sys
import time

from foundry.errors import FoundryError

PEAK_BYTES = 2_500_000_000


class QueryTimeout(FoundryError):
    pass


def _execute(sender, operation, args):
    try:
        result = operation(*args)
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        sender.send((True, result, peak if sys.platform == "darwin" else peak * 1024))
    except Exception as error:
        sender.send((False, str(error), 0))
    finally:
        sender.close()


def _peak(pid):
    if sys.platform == "darwin":
        import ctypes
        # PROC_PIDTASKINFO starts with virtual and resident bytes, then four timing counters.
        info = ctypes.create_string_buffer(96)
        size = ctypes.CDLL("/usr/lib/libproc.dylib").proc_pidinfo(pid, 4, 0, info, len(info))
        return int.from_bytes(info.raw[8:16], sys.byteorder) if size >= 16 else 0
    if not sys.platform.startswith("linux"):
        return 0
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) * 1024
    except FileNotFoundError:
        pass
    return 0


def supervised(operation, *args, timeout=120, peak_limit=PEAK_BYTES):
    ctx = get_context("spawn")
    receiver, sender = ctx.Pipe(duplex=False)
    child = ctx.Process(target=_execute, args=(sender, operation, args))
    deadline = time.monotonic() + timeout
    try:
        child.start()
        sender.close()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise QueryTimeout(f"查询超过 {timeout:g} 秒，计算进程已终止")
            if _peak(child.pid) > peak_limit:
                raise FoundryError(f"计算进程内存超过 {peak_limit} 字节上限")
            if receiver.poll(min(remaining, 0.05)):
                try:
                    ok, result, peak = receiver.recv()
                except EOFError as exc:
                    raise FoundryError("计算进程意外结束，可能超出内存上限") from exc
                if not ok:
                    raise FoundryError(result)
                if peak > peak_limit:
                    raise FoundryError(f"计算进程内存超过 {peak_limit} 字节上限")
                if time.monotonic() > deadline:
                    raise QueryTimeout(f"查询超过 {timeout:g} 秒，计算进程已终止")
                return result
    finally:
        sender.close()
        receiver.close()
        if child.pid:
            if child.is_alive():
                child.kill()
            child.join()
            child.close()
