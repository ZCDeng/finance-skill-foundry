"""Typed Parquet snapshots, with original decimal spelling retained for the JSON data hash."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import threading

from foundry.blobstore import BlobStore, enabled
from foundry.duckdb_offline import connect
from foundry.errors import FoundryError


def archive_dataset(var_root, record, data, encoded):
    if not enabled(var_root):
        return
    from foundry.analysis_sql import _stage_table, quote_identifier

    store = BlobStore(var_root)
    with tempfile.TemporaryDirectory(prefix="snapshot-") as temp:
        path = Path(temp) / "source"
        path.write_bytes(data)
        objects = {"source": store.put(path, record["source_hash"])}
        if record["kind"] == "table":
            payload = json.loads(encoded)
            schema = payload["schema"]
            fields = []
            for i, field in enumerate(schema):
                key = quote_identifier(field["name"])
                if field["type"] == "VARCHAR":
                    fields.append(f"{key} AS c{i}")
                else:
                    cast = f"CAST({key} AS {field['type']})"
                    fields.extend([f"{cast} AS c{i}", f"CASE WHEN {cast}::VARCHAR <> {key} THEN {key} END AS s{i}"])
            with connect(":memory:", memory_limit="256MB") as db:
                db.execute("SET threads=1")
                _stage_table(db, "raw", {"rows": payload["rows"], "schema": [
                    {**col, "type": "VARCHAR"} for col in schema]}, threading.Event())
                db.execute(f"COPY (SELECT {','.join(fields)} FROM raw) TO ? (FORMAT PARQUET)", [str(path)])
            objects["parquet"] = store.put(path)
        record["objects"] = objects


def parquet_path(var_root, dataset):
    return BlobStore(var_root).read_only(dataset["objects"]["parquet"])


def restore_table(var_root, record):
    """Read only Parquet and immutable metadata; reject drift in values, precision or row order."""
    with connect(":memory:", memory_limit="256MB") as db:
        db.execute("SET threads=1")
        rows = db.execute("SELECT * FROM read_parquet(?)", [str(parquet_path(var_root, record))]).fetchall()
    payload = {key: record[key] for key in ("schema", "kind", "transformation", "row_count")}
    payload["rows"] = []
    for row in rows:
        values = iter(row)
        item = {}
        for col in payload["schema"]:
            value = next(values)
            if col["type"] != "VARCHAR":
                spelling = next(values)
                value = spelling if spelling is not None else None if value is None else format(value, "f")
            item[col["name"]] = value
        payload["rows"].append(item)
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest() != record["data_hash"]:
        raise FoundryError("Parquet data_hash mismatch")
    return payload
