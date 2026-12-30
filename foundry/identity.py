"""Trusted request identity, propagated into service threads by the ASGI runtime."""
from contextvars import ContextVar

current = ContextVar("foundry_identity", default=None)


def pointer(root, name):
    user = current.get()
    if user is None or user.var != root:
        return root / name
    return root / "users" / user.id / name


def stamp(session_id=None):
    user = current.get()
    if user is None:
        return {}
    return {"identity": {"id": user.id, "role": user.role, "workspace": user.workspace_id,
                         "session": session_id, "actor": "assistant" if session_id else "human"}}
