"""Workspace audit trail. No request bodies, credentials or financial rows."""
from __future__ import annotations

import hashlib
import json

from foundry.db import repository
from foundry.errors import FoundryError
from foundry.locking import exclusive
from foundry.task import now_iso


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def entries(user):
    db = repository(user.var)
    if db:
        return [row for _, row in db.events("", "audit")]
    path = user.var / "audit.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def verify(rows):
    previous = ""
    for index, original in enumerate(rows, 1):
        row = dict(original)
        saved = row.pop("hash", None)
        if row["seq"] != index or row["previous"] != previous or digest(row) != saved:
            raise FoundryError(f"审计记录第 {index} 条校验失败")
        previous = saved
    return previous


def record(user, action, target, details=None, *, session_id=None):
    db = repository(user.var)
    user.var.mkdir(parents=True, exist_ok=True)
    with db.lock("audit") if db else exclusive(user.var / ".audit.lock"):
        rows = entries(user)
        row = {"seq": len(rows) + 1, "previous": rows[-1]["hash"] if rows else "",
               "at": now_iso(), "workspace": user.workspace_id, "user_id": user.id,
               "role": user.role, "actor": "assistant" if session_id else "human", "action": str(action),
               "session": session_id,
               "target": str(target), "details": details or {}}
        row["hash"] = digest(row)
        if db:
            db.append("", "audit", row)
        else:
            with (user.var / "audit.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
