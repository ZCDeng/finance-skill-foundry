"""Server-owned thread scope, independent of the model's input and of financial approval."""
from __future__ import annotations

from contextvars import ContextVar
import json

from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.identity import current
from foundry.locking import exclusive
from foundry.task import now_iso

thread = ContextVar("active_foundry_thread", default=None)
KINDS = {"runs", "revisions", "drafts", "requirements", "completions", "evidence_checks"}


class PrivateAnalysis(FoundryError):
    pass


def owns_private(user, row):
    # Before role switching, a private conversation belonged to the login role.
    return user.id == row["owner"] and user.role == row.get("ownerRole", user.roles[0])


def _private_scope(row):
    return {"session": row["sessionId"], "owner": row["owner"],
            **({"ownerRole": row["ownerRole"]} if "ownerRole" in row else {})}


def stamp_thread(task, kind, record):
    if kind not in KINDS:
        return
    scope = thread.get()
    # A detached script worker has no ASGI context. Follow its registered parent, never a client flag.
    if scope is None and (sid := record.get("session_id")):
        path = task.store.var_root / "threads.json"
        db = task.store.db
        if db or path.is_file():
            parent = next((s.get("parent_session_id") for s in task.sessions() if s["session_id"] == sid), None)
            root = parent or sid
            scope = db.get("", "threads", root) if db else json.loads(path.read_text()).get(root)
    if scope and scope["taskId"] == task.id and not scope["shared"]:
        record["private_thread"] = _private_scope(scope)


def _publication(task, run_id):
    db = task.store.db
    if db:
        return db.get(task.id, "thread_publications", run_id)
    path = task.root / "thread_publications" / (run_id + ".json")
    return json.loads(path.read_text()) if path.is_file() else None


def private_origin(task, kind, record):
    """Only unpublished records require a particular thread for follow-up."""
    private = record.get("private_thread")
    if not private:
        return None
    if kind == "runs":
        published = _publication(task, record["id"])
        if published and published["output_hash"] == record["output_hash"] and published["task_id"] == task.id:
            return None
    if not isinstance(private.get("session"), str) or not private["session"]:
        raise PrivateAnalysis("该分析记录不可用")
    return private["session"]


def check_access(task, kind, record):
    private = record.get("private_thread")
    if not private:
        return
    user = current.get()
    scope = thread.get()
    if user is None and scope is None:
        return  # trusted offline readers
    if (user and owns_private(user, private) and user.var == task.store.var_root
            and (scope is None or scope["sessionId"] == private["session"])):
        return
    if private_origin(task, kind, record) is not None:
        raise PrivateAnalysis("该分析记录不可用")


def publish(task, run, row, user):
    private = run.get("private_thread")
    if (not private or row["shared"] or not owns_private(user, row) or run["task_id"] != task.id
            or private != _private_scope(row)):
        raise FoundryError("只能发布本人当前私有对话的运行")
    if run["execution_status"] != "succeeded" or not run.get("output_hash"):
        raise FoundryError("只能发布成功的计算")
    db = task.store.db
    with db.lock("publish/" + run["id"]) if db else exclusive(task.root / ".publish.lock"):
        existing = _publication(task, run["id"])
        if existing:
            return existing
        receipt = {"run_id": run["id"], "task_id": task.id, "output_hash": run["output_hash"],
                   "published_by": user.id, "published_at": now_iso()}
        if db:
            db.put(task.id, "thread_publications", run["id"], receipt, immutable=True)
        else:
            write_json_atomic(task.root / "thread_publications" / (run["id"] + ".json"), receipt)
        return receipt
