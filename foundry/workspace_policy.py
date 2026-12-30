"""Workspace minimums apply to existing and future tasks. A task may require stricter review."""
from datetime import datetime, timedelta, timezone
import json

from foundry.fsutil import write_json_atomic
from foundry.identity import stamp
from foundry.task import now_iso


def read(var, name):
    path = var / ("policy-" + name + ".json")
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    default = {"require_second_review": False} if name == "approval" else {"trash_retention_days": 0}
    return {"version": 0, **default}


def save(var, name, version, fields):
    data = {**fields, "version": version + 1, "updated_at": now_iso(), **stamp()}
    write_json_atomic(var / ("policy-" + name + ".json"), data)
    return data


def retained(task, days):
    if not days:
        return False
    try:
        deleted = datetime.fromisoformat(task.meta()["trashed_at"].replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < deleted + timedelta(days=days)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return True
