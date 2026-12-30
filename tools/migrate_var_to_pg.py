"""Import a quiesced workspace in one transaction, preserving every immutable identity."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
import re
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foundry.analysis import _hash
from foundry.db import Repository, coordinates
from foundry.errors import FoundryError
from foundry.task import TASK_ID_RE


def _inside(root, path):
    if path.is_symlink() or path.resolve() != path or not path.is_relative_to(root):
        raise FoundryError(f"记录不在工作空间目录中 {path.name}")
    return path


def _lines(path):
    if path.is_file():
        for line in path.read_text(encoding="utf8").splitlines():
            if line.strip():
                yield json.loads(line)


def _local_events(path):
    from contextlib import closing
    import sqlite3

    # Read only a stopped, checkpointed source. The immutable connection must
    # never repair a journal or create a new file in the operator's backup.
    for suffix in ("-wal", "-journal"):
        pending = path.with_name(path.name + suffix)
        if pending.is_symlink() or pending.exists() and pending.stat().st_size:
            raise FoundryError("会话事件尚未写完，请停写并完成 SQLite 检查点")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as source:
        return [json.loads(payload) for payload, in source.execute("SELECT payload FROM events ORDER BY id")]


def _restore_events(conn, workspace, tid, name, events):
    from psycopg.types.json import Jsonb

    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                 (f"{workspace}/stream/{tid}/{name}",))
    existing = [r[0] for r in conn.execute(
        "SELECT payload FROM foundry_events WHERE workspace=%s AND task_id=%s AND stream=%s ORDER BY id",
        (workspace, tid, name))]
    if existing:
        if existing != events:
            raise FoundryError(f"已有不同版本，停止迁移事件 {tid}/{name}")
        return
    if events:
        with conn.cursor() as cursor:
            cursor.executemany("INSERT INTO foundry_events(workspace,task_id,stream,payload) VALUES (%s,%s,%s,%s)",
                               ((workspace, tid, name, Jsonb(event)) for event in events))


def _rebase(row, root, tid):
    """Retain the original revision and snapshot ceiling without following workstation paths."""
    def translated(entry):
        old = Path(str(entry.get("workspace_path") or ""))
        if old.parts[-2:] == ("workspace", tid):
            target = root.parent / "workspace" / tid
        else:
            target = root / "tasks" / tid / "analysis"
        return {**entry, "workspace_path": str(target)}

    result = translated(row)
    if "context_history" in row:
        result["context_history"] = [translated(past) for past in row["context_history"]]
    return result


def _migrate_threads(root, task, records, owner, owners, store, restore, counts):
    from foundry.agent_server.server import SEATS

    tid = task.name
    registered = {}
    for row in _lines(_inside(root, task / "sessions.jsonl")):
        sid = row["session_id"]
        if row["task_id"] != tid or sid in registered:
            raise FoundryError("会话与任务标识不一致或重复")
        row.setdefault("registration_order", len(registered) + 1)
        registered[sid] = row
        store(tid, "sessions", sid, _rebase(row, root, tid))

    conversations = _inside(root, task / "conversations")
    saved = {}
    for item in sorted(conversations.glob("*.json")):
        sid = item.stem
        saved[sid] = json.loads(_inside(root, item).read_text())
        store(tid, "conversations", sid, saved[sid])

    children = {p.stem: list(_lines(_inside(root, p))) for p in conversations.glob("*.children")}
    for sid in sorted(set(saved) | set(children) | set(records)):
        row = registered.get(sid)
        thread = records.get(sid)
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
            raise FoundryError("对话标识无效")
        if row and row.get("parent_session_id"):
            if thread:
                raise FoundryError("子会话不能作为独立对话迁移")
            continue
        if not row and not (thread and thread.get("preset") == "viewer"):
            raise FoundryError(f"对话没有对应的会话登记 {sid}")
        if thread is None:
            member = owners.get(sid, owner)
            if not member:
                counts["unassigned_threads"] += 1
                continue
            thread = {"sessionId": sid, "taskId": tid, "owner": member, "shared": False,
                      "preset": SEATS[row["role"]], "title": "历史对话", "created_at": row["opened_at"]}
        elif (thread["sessionId"] != sid or thread["taskId"] != tid or
              (row and thread["preset"] != SEATS[row["role"]]) or type(thread["shared"]) is not bool):
            raise FoundryError("对话与会话登记不匹配")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", thread["owner"]):
            raise FoundryError("会话归属成员标识无效")
        store("", "threads", sid, thread)
        folder = root / "threads" / tid
        journal = _inside(root, folder / (sid + ".sqlite"))
        events = _local_events(journal) if journal.exists() else []
        if not events:
            for event in saved.get(sid, {}).get("events", []):
                if event.get("type") in ("user", "answer") and not thread["shared"] and not event.get("author"):
                    event = {**event, "author": thread["owner"]}
                events.append(event)
            events.extend(children.get(sid, []))
        restore(tid, "chat/" + sid, events)
        counts["chat_events"] += len(events)
        inbox = _inside(root, folder / (sid + ".json"))
        if inbox.is_file():
            state = json.loads(inbox.read_text())
            if state.get("current") or state.get("queue"):
                raise FoundryError("对话仍有排队或运行中的消息，停止迁移")
            store(tid, "inboxes", sid, state)
    for path in _inside(root, task / "thread_publications").glob("*.json"):
        receipt = json.loads(_inside(root, path).read_text())
        if receipt["task_id"] != tid or receipt["run_id"] != path.stem:
            raise FoundryError("已发布运行与任务标识不一致")
        store(tid, "thread_publications", path.stem, receipt)


def _migrate_windows(root, task_ids, store, dry_run):
    from foundry import duckdb_offline
    from foundry.blobstore import BlobStore, check_key, digest
    from foundry.window import QUERYABLE, STATES, WINDOW_ID_RE, Window

    windows = _inside(root, root / "windows")
    if not windows.exists():
        return
    objects = {}
    for folder in sorted(windows.iterdir()):
        if not WINDOW_ID_RE.fullmatch(folder.name):
            continue
        _inside(root, folder)
        if not folder.is_dir():
            raise FoundryError("窗口目录无效")
        binding = _inside(root, folder / "task")
        if binding.exists() and binding.read_text().strip() not in task_ids:
            raise FoundryError("窗口引用了不存在的任务")
        status = _inside(root, folder / "state.json")
        state = json.loads(status.read_text())["state"] if status.exists() else "Open"
        if state not in STATES:
            raise FoundryError("窗口状态无效")
        row = {"state": state}
        lock = _inside(root, folder / "lock.json")
        manifest = json.loads(lock.read_text()) if lock.exists() else {}
        marker = _inside(root, folder / "catalog.sha256")
        catalog = _inside(root, folder / "catalog.duckdb")
        if state in QUERYABLE:
            if manifest.get("locked") is not True:
                raise FoundryError("锁定窗口缺少有效锁定清单")
            expected = check_key(marker.read_text().strip()) if marker.exists() else None
            if not catalog.exists() and expected:
                catalog = _inside(root, root / "objects" / expected[:2] / expected)
            if not catalog.is_file():
                raise FoundryError("缺少锁定窗口的底表文件")
            key = digest(catalog)
            if expected and key != expected:
                raise FoundryError("锁定窗口的文件摘要不符")
            with duckdb_offline.connect(str(catalog), read_only=True) as con:
                con.execute("SET enable_external_access = false")
                Window.verify_catalog(con, folder.name, manifest)
            row["catalog_sha256"] = key
            objects[key] = catalog
        elif manifest.get("locked") or marker.exists() or (state == "Imported" and not catalog.is_file()):
            raise FoundryError("窗口状态与底表文件不一致")
        store("", "windows", folder.name, row)
    if objects and not dry_run:
        blobs = BlobStore(root)
        for key, path in objects.items():
            if blobs.root == root / "objects":
                _inside(root, blobs.root / key[:2] / key)
            blobs.put(path, key)


def migrate(root, db, *, dry_run=False, owner=None, owners=None):
    counts = Counter()
    root = Path(root).resolve(strict=True)
    if root.parent.parent.name == "workspaces" and root.name == "var" and root.parent.name != db.workspace:
        raise FoundryError("目录与目标工作空间不一致")
    owners = {} if owners is None else owners
    if not isinstance(owners, dict) or any(not isinstance(v, str) for v in owners.values()):
        raise FoundryError("会话归属对照表必须将会话标识映射到成员标识")
    if owner and owners:
        raise FoundryError("单人归属和逐会话归属对照表不能同时指定")
    # Validate desktop assignments against the deployed membership registry
    # when available. A single-user backup does not imply access to other tenants.
    accounts = json.loads(os.environ.get("FOUNDRY_ACCOUNTS") or "{}")
    if accounts and (owner or owners):
        path = _inside(root, root / "members.json")
        overrides = json.loads(path.read_text()) if path.exists() else {}
        members = {a["id"]: {**a, **overrides.get(a["id"], {})} for a in accounts.values()
                   if a["workspace"] == db.workspace}
        for member in ({owner} if owner else set(owners.values())):
            account = members.get(member, {})
            if account.get("role") not in ("manager", "analyst") or account.get("organizations"):
                raise FoundryError("历史对话归属必须是目标工作空间中有完整分析权限的成员")
    registry = _inside(root, root / "threads.json")
    threads = json.loads(registry.read_text()) if registry.exists() else {}
    if not _inside(root, root / "tasks").is_dir():
        raise FoundryError("未找到原始任务目录")
    with db.transaction() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (db.workspace + "/migration",))

        def store(task_id, category, key, row):
            prior = conn.execute("SELECT value FROM foundry_records WHERE workspace=%s AND task_id=%s AND collection=%s AND key=%s",
                                 (db.workspace, task_id, category, key)).fetchone()
            if prior:
                if prior[0] != row:
                    raise FoundryError(f"已有不同版本，停止迁移 {task_id}/{category}/{key}")
            else:
                db.put(task_id, category, key, row, immutable=True, db=conn)
            counts[category] += 1

        def restore(tid, name, events):
            _restore_events(conn, db.workspace, tid, name, events)

        audit = list(_lines(_inside(root, root / "audit.jsonl")))
        if audit:
            from foundry.web.audit import verify
            verify(audit)
            if any(row.get("workspace") != db.workspace for row in audit):
                raise FoundryError("审计记录不属于目标工作空间")
            restore("", "audit", audit)
            counts["audit_events"] = len(audit)

        task_ids = set()
        for task in sorted((root / "tasks").iterdir()):
            if not TASK_ID_RE.fullmatch(task.name):
                continue
            if task.is_symlink() or not task.is_dir():
                raise FoundryError("任务路径无效")
            meta = json.loads(_inside(root, task / "task.json").read_text())
            if task.name != meta["id"]:
                raise FoundryError("任务标识不匹配")
            store("", "tasks", task.name, meta)
            task_ids.add(task.name)
            records = {sid: thread for sid, thread in threads.items() if thread["taskId"] == task.name}
            _migrate_threads(root, task, records, owner, owners, store, restore, counts)
            highest = 0
            analysis = task / "analysis"
            for item in analysis.rglob("*.json"):
                if item.name.startswith(".") or item.name == "data.json":
                    continue
                if item.is_symlink() or not item.resolve().is_relative_to(task):
                    raise FoundryError("记录不在任务目录中")
                if item.name not in {"meta.json", "sequence.json"} and not TASK_ID_RE.fullmatch(item.stem):
                    continue
                row = json.loads(item.read_text())
                if item == analysis / "sequence.json":
                    highest = max(highest, row["seq"])
                    continue
                if item.parent == analysis / "jobs":
                    store(task.name, "jobs", item.stem, row)
                    continue
                if not isinstance(row, dict) or "_integrity_hash" not in row:
                    continue
                digest = row.pop("_integrity_hash")
                if _hash(row) != digest or row["task_id"] != task.name:
                    raise FoundryError(f"记录校验失败 {item.name}")
                row["_integrity_hash"] = digest
                collection, key = coordinates(item.relative_to(analysis))
                store(task.name, collection, key, row)
                highest = max(highest, row.get("seq", 0))
            conn.execute("""INSERT INTO foundry_sequences AS s VALUES (%s,%s,%s)
                          ON CONFLICT (workspace,task_id) DO UPDATE SET n=greatest(s.n,excluded.n)""",
                         (db.workspace, task.name, highest))
        if any(row["taskId"] not in task_ids for row in threads.values()):
            raise FoundryError("有对话引用了不存在的任务")
        if counts["unassigned_threads"] and not dry_run:
            raise FoundryError("存在未指定归属的历史对话，请提供 --owner 或 --owners")
        _migrate_windows(root, task_ids, store, dry_run)
        if dry_run:
            conn.execute("ROLLBACK")
    return dict(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--var", type=Path, required=True)
    parser.add_argument("--workspace", required=True)
    assignment = parser.add_mutually_exclusive_group()
    assignment.add_argument("--owner", help="member ID for a single user's desktop history")
    assignment.add_argument("--owners", type=Path, help="JSON mapping of root session IDs to member IDs")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    repo = Repository(os.environ["FOUNDRY_DATABASE_URL"], args.workspace)
    mapping = json.loads(args.owners.read_text(encoding="utf8")) if args.owners else None
    result = migrate(args.var, repo, dry_run=not args.apply, owner=args.owner, owners=mapping)
    print(json.dumps({"applied": args.apply, "records": result}))
