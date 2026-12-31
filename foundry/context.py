"""Resolve durable call context before opening a mutable operation.

Session calls never use process environment or the global current selection.
The remaining fallback exists only for direct, sessionless operator CLI use.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from foundry.errors import FoundryError, WindowBusy
from foundry.task import TASK_ID_RE, Task, TaskStore, resolve_task
from foundry.window import Window, WindowStore


def web_period(task: Task):
    """Resolve the task's own live reference, including samples and attached topics."""
    from foundry.finance_basis import BasisRequired, current_window

    try:
        window = current_window(task)
    except BasisRequired:
        raise WindowBusy("期间已有新版，请先更新任务引用") from None
    if window and window["task_id"] != task.id and task.meta()["kind"] != "topic":
        raise FoundryError("期间与任务不匹配")
    return window


def web_snapshots(task: Task, window: dict | None):
    """Use the same published set and sequence boundaries as the Web period view."""
    from foundry.analysis import AnalysisStore
    from foundry.finance_service import FinanceStore
    from foundry.period_view import PeriodView

    if window is None:
        return None, AnalysisStore(task).published_datasets()
    view = PeriodView(FinanceStore(task), window)
    return view, [d for d in view.datasets if d["id"] in view.allowed]


@dataclass(frozen=True)
class CallContext:
    task: Task | None
    window: Window | None
    session_id: str | None = None
    context_revision: int | None = None
    snapshot_ids: tuple[str, ...] = ()
    workspace_id: str | None = None
    workspace_path: Path | None = None

    @property
    def task_id(self) -> str | None:
        return self.task.id if self.task else None

    @property
    def window_id(self) -> str | None:
        return self.window.id if self.window else None


def resolve_context(
    var_root: Path, *, session_id: str | None = None,
    task_id: str | None = None, window_id: str | None = None,
    require_window: bool = False,
) -> CallContext:
    root = Path(var_root)
    session_id = str(session_id or "").strip() or None
    if session_id and not (root / "tasks").is_dir():
        raise FoundryError(f"unknown session {session_id}; run record-session before calling tools")
    tasks = TaskStore(root)
    row = None
    if session_id and tasks.db:
        binding = tasks.db.bound_session(session_id)
        if not binding:
            raise FoundryError(f"unknown session {session_id}; run record-session before calling tools")
        owner, row = binding
        if (not TASK_ID_RE.fullmatch(owner) or row.get("task_id") != owner
                or row.get("session_id") != session_id):
            raise FoundryError("session registration does not match its task")
        if task_id and task_id != owner:
            raise FoundryError(f"session {session_id} already belongs to task {owner}, not {task_id}")
        task = Task(tasks, owner)
    else:
        task = resolve_task(tasks, explicit=task_id, session_id=session_id)
    if session_id:
        assert task is not None
        if row is None:
            row = next(item for item in task.sessions() if item["session_id"] == session_id)
        if "web_period_result_id" in row and (
            task.lifecycle_status() != "active"
            or row["web_period_result_id"] != (web_period(task) or {}).get("id")
        ):
            raise WindowBusy("对话所属期间已变化，请重新打开对话")
        window_id = window_id or row.get("window_id")
    store = WindowStore(root)
    window = store.get(window_id) if window_id else None
    if row is None:
        if window is None and task is not None:
            windows = task.windows()
            if windows:
                window = store.get(windows[-1]["window_id"])
        if window is None and require_window:
            candidate = store.current()
            # Preserve adoption of old unowned CLI windows without allowing an
            # explicit task to accidentally borrow another task's current one.
            if task is None or candidate.task_id in (None, task.id):
                window = candidate
        if task is None and window is not None and window.task_id:
            task = tasks.get(window.task_id)
        if task is None:
            task = tasks.current()
    if window is not None and task is not None and window.task_id not in (None, task.id):
        if session_id:
            raise FoundryError(f"session {session_id} already belongs to task {task.id}; window {window.id} belongs to task {window.task_id}")
        raise FoundryError(f"window {window.id} belongs to task {window.task_id}, not {task.id}")
    if session_id and window is not None and window.task_id != task.id:
        raise FoundryError(f"session {session_id} cannot access unregistered window {window.id}")
    if require_window and window is None:
        raise FoundryError("session has no bound window; create one or record-session --window" if session_id else "task has no window; run create")
    return CallContext(
        task=task, window=window, session_id=session_id,
        context_revision=int(row.get("context_revision", 1)) if row else None,
        snapshot_ids=tuple((row or {}).get("snapshot_ids", [])),
        workspace_id=(row or {}).get("workspace_id") or (task.id if task else None),
        workspace_path=Path(row["workspace_path"]) if row and row.get("workspace_path") else ((task.root / "analysis").resolve() if task else None),
    )
