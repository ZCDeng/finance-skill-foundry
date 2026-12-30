"""Mutate the authoritative record of a synthetic test, including its file copy."""
import json
import os

from foundry.db import coordinates, repository


def damage_record(path, value=None, *, create=False):
    if create:
        assert value is not None and not path.exists()
    task_dir = next(p for p in path.parents if p.parent.name == "tasks")
    collection, key = coordinates(path.relative_to(task_dir / "analysis"))
    repo = repository(task_dir.parent.parent)
    if repo:
        if not os.getenv("FOUNDRY_TEST_DATABASE_URL") or os.getenv("FOUNDRY_TEST_DATABASE_URL") != os.environ["FOUNDRY_DATABASE_URL"]:
            raise RuntimeError("only the disposable test database may be mutated")
        with repo.transaction() as db:
            args = (repo.workspace, task_dir.name, collection, key)
            where = " WHERE workspace=%s AND task_id=%s AND collection=%s AND key=%s"
            if create:
                repo.put(task_dir.name, collection, key, value, immutable=True, db=db)
            elif value is None:
                changed = db.execute("DELETE FROM foundry_records" + where, args)
            else:
                from psycopg.types.json import Jsonb
                changed = db.execute("UPDATE foundry_records SET value=%s" + where, (Jsonb(value), *args))
            if not create:
                assert changed.rowcount == 1, "expected one stored record to mutate"
    if value is None:
        path.unlink()
    else:
        path.write_text(json.dumps(value), encoding="utf8")
