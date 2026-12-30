"""Admission control for billing jobs sharing a compute volume."""
from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import time

from foundry.errors import FoundryError, WindowBusy
from foundry.locking import exclusive


@contextmanager
def billing_job(*, timeout=120):
    """Hold a host slot until the whole calculation (including its child) finishes."""
    limit = os.environ.get("FOUNDRY_BILLING_MAX_JOBS") or "0"
    if limit == "0":
        yield
        return
    if not limit.isdecimal() or not 1 <= int(limit) <= 64:
        raise FoundryError("收费并发任务数应为 1 到 64，或设为 0 关闭限制")
    root = Path(os.environ.get("FOUNDRY_VAR") or "var") / ".billing-slots"
    deadline = time.monotonic() + timeout
    with ExitStack() as stack:
        while True:
            for slot in range(int(limit)):
                try:
                    stack.enter_context(exclusive(root / str(slot), timeout=0))
                except WindowBusy:
                    continue
                # A WindowBusy from the actual work must not retry the operation.
                yield
                return
            left = deadline - time.monotonic()
            if left <= 0:
                raise WindowBusy("正在处理其他收费任务，请稍后重试")
            time.sleep(min(left, 0.1))
