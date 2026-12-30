"""Workspace-scoped PostgreSQL repository. File-only mode needs no database driver."""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
import os
from pathlib import Path

from foundry.errors import FoundryError


@lru_cache(maxsize=4)
def pool(url):
    from psycopg_pool import ConnectionPool
    import atexit
    result = ConnectionPool(url, open=True, min_size=1, max_size=12, timeout=10)
    atexit.register(result.close)
    return result


def repository(root: Path):
    url = os.getenv("FOUNDRY_DATABASE_URL")
    if not url:
        return None
    root = Path(root).resolve()
    if root.name == "var" and root.parent.parent.name == "workspaces":
        return Repository(url, root.parent.name)
    if root == Path(os.getenv("FOUNDRY_VAR", "var")).resolve():
        return Repository(url, "default")
    return None


class Repository:
    def __init__(self, url, workspace):
        self.pool = pool(url)
        self.workspace = workspace

    @contextmanager
    def transaction(self):
        with self.pool.connection() as db, db.transaction():
            db.execute("SELECT set_config('foundry.workspace',%s,true)", (self.workspace,))
            yield db

    @contextmanager
    def lock(self, key, *, timeout=10):
        from psycopg.errors import LockNotAvailable
        from foundry.errors import WindowBusy

        with self.transaction() as db:
            name = self.workspace + "/" + key
            if timeout <= 0:
                if not db.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))", (name,)).fetchone()[0]:
                    raise WindowBusy(f"资源正在使用，请稍后重试 {key}")
            else:
                db.execute("SELECT set_config('lock_timeout',%s,true)", (f"{max(1, int(timeout * 1000))}ms",))
                try:
                    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (name,))
                except LockNotAvailable as exc:
                    raise WindowBusy(f"资源正在使用，请稍后重试 {key}") from exc
            yield db

    def get(self, task, collection, key, default=None):
        with self.transaction() as db:
            row = db.execute("SELECT value FROM foundry_records WHERE workspace=%s AND task_id=%s AND collection=%s AND key=%s",
                             (self.workspace, task, collection, key)).fetchone()
            return row[0] if row else default

    def items(self, task, collection):
        with self.transaction() as db:
            return dict(db.execute("SELECT key,value FROM foundry_records WHERE workspace=%s AND task_id=%s AND collection=%s ORDER BY key",
                                   (self.workspace, task, collection)).fetchall())

    def collections(self, task, names):
        result = {name: {} for name in names}
        with self.transaction() as db:
            for collection, key, value in db.execute(
                """SELECT collection,key,value FROM foundry_records
                WHERE workspace=%s AND task_id=%s AND collection=ANY(%s) ORDER BY collection,key""",
                (self.workspace, task, list(names)),
            ):
                result[collection][key] = value
        return result

    def method_tasks(self):
        # A workspace with hundreds of tasks usually has only a few authors of
        # saved methods. Never read unrelated task data to build the method shelf.
        with self.transaction() as db:
            return [row[0] for row in db.execute(
                """SELECT DISTINCT m.task_id FROM foundry_records m JOIN foundry_records t
                   ON t.workspace=m.workspace AND t.task_id='' AND t.collection='tasks' AND t.key=m.task_id
                   WHERE m.workspace=%s AND m.collection='methods'""", (self.workspace,))]

    def latest_dashboard_id(self, task):
        with self.transaction() as db:
            row = db.execute("""SELECT key FROM foundry_records WHERE workspace=%s AND task_id=%s
                AND collection='finance/dashboards' ORDER BY (value->>'seq')::bigint DESC LIMIT 1""",
                             (self.workspace, task)).fetchone()
            return row[0] if row else None

    def expired_jobs(self, now):
        with self.transaction() as db:
            return db.execute("""SELECT task_id, key FROM foundry_records
                WHERE workspace=%s AND collection='jobs' AND value->>'status' IN ('queued', 'running')
                  AND (value->>'lease_until')::double precision <= %s""", (self.workspace, now)).fetchall()

    def owner(self, session):
        with self.transaction() as db:
            row = db.execute("SELECT task_id FROM foundry_records WHERE workspace=%s AND collection='sessions' AND key=%s",
                             (self.workspace, session)).fetchone()
            return row[0] if row else None

    def bound_session(self, session):
        """Resolve ownership and the exact context revision in one RLS-scoped read."""
        with self.transaction() as db:
            return db.execute("""SELECT s.task_id, s.value FROM foundry_records s
                JOIN foundry_records t ON t.workspace=s.workspace AND t.task_id=''
                    AND t.collection='tasks' AND t.key=s.task_id
                WHERE s.workspace=%s AND s.collection='sessions' AND s.key=%s""",
                              (self.workspace, session)).fetchone()

    def put(self, task, collection, key, value, *, immutable=False, db=None):
        from psycopg.errors import UniqueViolation
        from psycopg.types.json import Jsonb
        if db is None:
            with self.transaction() as connection:
                return self.put(task, collection, key, value, immutable=immutable, db=connection)
        query = "INSERT INTO foundry_records(workspace,task_id,collection,key,value) VALUES (%s,%s,%s,%s,%s)"
        if not immutable:
            query += " ON CONFLICT (workspace,task_id,collection,key) DO UPDATE SET value=excluded.value"
        try:
            db.execute(query, (self.workspace, task, collection, key, Jsonb(value)))
        except UniqueViolation as exc:
            raise FoundryError("相同的记录或来源已登记") from exc

    def save_analysis(self, task, path, record, *, db=None):
        from foundry.analysis import _hash
        collection, key = coordinates(path)
        if db is None:
            with self.transaction() as conn:
                return self.save_analysis(task, path, record, db=conn)
        row = db.execute("""INSERT INTO foundry_sequences AS s VALUES (%s,%s,1)
            ON CONFLICT (workspace,task_id) DO UPDATE SET n=s.n+1 RETURNING n""",
                         (self.workspace, task)).fetchone()
        record["seq"] = row[0]
        record["_integrity_hash"] = _hash(record)
        self.put(task, collection, key, record, immutable=True, db=db)

    def append(self, task, stream, payload):
        from psycopg.types.json import Jsonb
        with self.transaction() as db:
            # Allocate the sequence only after the previous writer to this
            # stream has committed. A listener must never skip a late lower ID.
            db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                       (f"{self.workspace}/stream/{task}/{stream}",))
            return db.execute("INSERT INTO foundry_events(workspace,task_id,stream,payload) VALUES (%s,%s,%s,%s) RETURNING id",
                              (self.workspace, task, stream, Jsonb(payload))).fetchone()[0]

    def last_event(self, task, stream):
        with self.transaction() as db:
            return db.execute("""SELECT coalesce(max(id), 0) FROM foundry_events
                WHERE workspace=%s AND task_id=%s AND stream=%s""", (self.workspace, task, stream)).fetchone()[0]

    def events(self, task, stream, after=0):
        with self.transaction() as db:
            return db.execute("""SELECT id,payload FROM foundry_events WHERE workspace=%s AND task_id=%s
                AND stream=%s AND id>%s ORDER BY id""", (self.workspace, task, stream, after)).fetchall()

    def purge(self, task):
        with self.transaction() as db:
            db.execute("DELETE FROM foundry_records WHERE workspace=%s AND ((collection='tasks' AND key=%s) OR task_id=%s)",
                       (self.workspace, task, task))
            db.execute("DELETE FROM foundry_sequences WHERE workspace=%s AND task_id=%s", (self.workspace, task))


def coordinates(path):
    if path.name == "meta.json" and path.parent.parent.name == "datasets":
        return "datasets", path.parent.name
    return str(path.parent), path.stem
