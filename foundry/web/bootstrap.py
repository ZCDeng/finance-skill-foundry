"""Operator-only migration. Pipe stdout directly to a private destination."""
from __future__ import annotations

import argparse
import json
import os

from . import accounts, audit
from .deps import Principal, identity


def migrate(state, workspace, *, reset=None):
    issued = {}
    with accounts.lock(state):
        rows = accounts.records(state)
        directory = accounts.registered(state, rows)
        for k, account in directory.items():
            member = account["id"]
            if account["workspace"] != workspace or account.get("subject"):
                continue
            if (reset and member != reset) or (not reset and k in rows):
                continue
            accounts.password_allowed(state, workspace, member, account.get("email", ""), rows)
            identity(state, account)
            rows[k], issued[member] = accounts.temporary(account)
        if not issued:
            return {}
        accounts.store(state, rows)
        root = state.root / "workspaces" / workspace / "var"
        actor = Principal(root, "system-bootstrap", "admin", workspace, "assistant")
        for member in issued:
            state.sessions.revoke(root, member)
            audit.record(actor, "password.reissued" if reset else "password.migrated", member)
    return issued


def main():
    from .app import app
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--reset", metavar="MEMBER", help="Explicitly reissue one member's temporary password")
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(migrate(app.state, args.workspace, reset=args.reset)))


if __name__ == "__main__":
    main()
