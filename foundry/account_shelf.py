"""Versioned account maps shared within a workspace, with a separate example shelf."""
import json

from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.sample_marker import is_sample


def root(task):
    return task.store.var_root / ("sample-account-maps" if is_sample(task) else "account-maps")


def publish(task, record):
    write_json_atomic(root(task) / (record["id"] + ".json"), record)


def load(task, map_id):
    from foundry.analysis import _assert_id, _hash
    path = root(task) / (_assert_id(map_id) + ".json")
    if not path.is_file():
        return None
    entry = json.loads(path.read_text())
    digest = entry.pop("_integrity_hash", None)
    if entry["id"] != map_id or _hash(entry) != digest:
        raise FoundryError("科目映射版本校验失败")
    return {**entry, "_integrity_hash": digest}


def listing(task):
    return [load(task, path.stem) for path in root(task).glob("*.json")]
