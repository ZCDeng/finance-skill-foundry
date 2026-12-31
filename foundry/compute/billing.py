"""Annual detail shards preserve the original CSV file number and physical line."""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from foundry.analysis import _hash
from foundry.fsutil import write_json_atomic
from foundry.blobstore import BlobStore, enabled
from foundry.duckdb_offline import billing_connection
from foundry.errors import FoundryError


def archive_sources(var, folder, record):
    if enabled(var):
        store = BlobStore(var)
        for source in record["files"]:
            store.put(folder / source["source_file"], source["sha256"])


def _annual_keys(db, meta, period):
    """Hash bounded blocks in DuckDB; each source position is part of its year key."""
    schema = json.dumps([2, meta["kind"], meta["columns"], meta["confirmation"]["mapping"]],
                        sort_keys=True, separators=(",", ":")).encode()
    digests = {}
    # Do not transfer millions of CSV rows to Python or group a whole year in RAM.
    # raw is stored in file/line order. A missing sample row must not shift a key.
    for source, last in db.execute("SELECT _file, max(_line) FROM raw GROUP BY _file ORDER BY _file").fetchall():
        for start in range(0, last + 1, 65536):
            blocks = db.execute(f"""
                SELECT coalesce(year({period}), 0) AS y,
                       sha256(string_agg(to_json(r), chr(10) ORDER BY _line))
                FROM raw r WHERE _file=? AND _line>=? AND _line<? GROUP BY y
            """, [source, start, start + 65536]).fetchall()
            for year, key in blocks:
                if year not in digests:
                    digests[year] = hashlib.sha256(schema)
                digests[year].update(key.encode())
    return {year: h.hexdigest() for year, h in digests.items()}


def _cached(store, file, key):
    if not file.is_file():
        return None
    try:
        record = json.loads(file.read_text())
        parts = record["parts"]
        if not parts or record["digest"] != _hash([key, parts]):
            return None
        for part in parts:
            # Do not trust the index without verifying the corresponding bytes.
            store.read_only(part["sha256"])
        return parts
    except (KeyError, ValueError, TypeError, OSError, FoundryError):
        return None


def export_shards(var, database, meta):
    from foundry.billing_detail import _amount, _column, _month, _date

    store = BlobStore(var)
    if meta["kind"] == "receivable":
        period = _month(_column(meta, "period", "r"))
    elif meta["kind"] == "receipt":
        period = _date(_column(meta, "date", "r"))
    else:
        period = "NULL::DATE"
    # Parse the confirmed columns once. Keep every raw field for disclosing errors
    # and preserve the database parser's exact Decimal and date semantics.
    amounts = {"receivable": ("amount_gross", "waiver", "amount_net"), "receipt": ("amount",)}
    columns = [f"{period} AS _billing_date"]
    for field in amounts.get(meta["kind"], ()):
        source = _column(meta, field, "r")
        if source:
            columns.append(f"{_amount(source)} AS _billing_{field}")
    typed = ", ".join(columns)
    # Year 0 retains rows with no valid billing date for the engine's own quality checks.
    with TemporaryDirectory(dir=database.parent, prefix=".shards-") as folder:
        with closing(billing_connection(str(database), database.parent, read_only=True)) as db:
            db.execute("SET threads=1")
            keys = _annual_keys(db, meta, period)
            index = Path(var) / ".billing-shards"
            published = {}
            for year, key in keys.items():
                parts = _cached(store, index / (key + ".json"), key)
                if parts:
                    published[year] = parts
            missing = sorted(set(keys) - set(published))
            if missing:
                years = ",".join(str(int(year)) for year in missing)
                predicate = f"WHERE coalesce(year(_billing_date), 0) IN ({years})" if published else ""
                db.execute(f"""COPY (SELECT *, coalesce(year(_billing_date), 0) AS billing_year
                               FROM (SELECT *, {typed} FROM raw r)
                               {predicate})
                               TO ? (FORMAT PARQUET, PARTITION_BY (billing_year), COMPRESSION ZSTD)""", [folder])
                for year in missing:
                    files = sorted((Path(folder) / f"billing_year={year}").glob("*.parquet"))
                    if not files:
                        raise FoundryError("收费明细年度分片不完整")
                    parts = [{"year":year, "sha256":store.put(f), "typed":1} for f in files]
                    key = keys[year]
                    write_json_atomic(index / (key + ".json"), {"parts":parts,"digest":_hash([key,parts])})
                    published[year] = parts
        shards = [part for year in sorted(published) for part in published[year]]
        if not shards and meta["row_count"]:
            raise FoundryError("收费明细没有生成年度分片")
        return shards


def attach_shards(db, var, kind, shards):
    if kind not in {"property", "receivable", "receipt"} or not shards:
        raise FoundryError("无效的收费明细分片")
    store = BlobStore(var)
    paths = [str(store.read_only(part["sha256"])) for part in shards]
    # Match the legacy ATTACH namespace. A schema in the default database
    # would disappear from two-part names after a drill switches to toolkit.
    db.execute(f"ATTACH ':memory:' AS {kind}")
    # CREATE VIEW does not accept bound parameters. Names are broker-owned, paths quoted as literals.
    files = ",".join("'" + path.replace("'", "''") + "'" for path in paths)
    db.execute(f"CREATE VIEW {kind}.raw AS SELECT * FROM read_parquet([{files}], hive_partitioning=false)")


def compute_collection(var, task_id, metas, params):
    from foundry.billing_detail import BillingDetailStore, _compute
    from foundry.task import TaskStore

    store = BillingDetailStore(TaskStore(var).get(task_id))
    with closing(store.attach(metas)) as connection:
        return _compute(connection, metas, params)


def group_rates(runs):
    """Aggregate disjoint cities with the same bounded billing policy. Never average ratios."""
    from foundry.billing_detail import _money, _rate

    if not runs:
        raise FoundryError("请选择城市公司收缴结果")
    seen = set()
    amounts = dict.fromkeys(("receivable", "collected", "arrears_opening", "arrears_collected"), Decimal(0))
    def scope(run):
        return {k: v for k, v in run["params"].items() if k not in ("group_by", "reported")}

    for run in runs:
        if (scope(run) != scope(runs[0]) or run["params"]["total_method"] != "bounded"
                or run["result"].get("estimate") or run["caliber"]["status"] != "confirmed"):
            raise FoundryError("集团汇总需同一截止日、已确认的相同限定口径和非估算结果")
        keys = {f["sha256"] for kind in ("receivable", "receipt") for f in run["inputs"][kind]["files"]}
        if seen & keys:
            raise FoundryError("城市公司结果引用重复明细")
        seen.update(keys)
        for name in amounts:
            amounts[name] += Decimal(run["result"]["figures"][name])
    billed, paid, opening, recovered = amounts.values()
    return {**{k: _money(v) for k, v in amounts.items()},
            "collection_rate_current": _rate(paid, billed),
            "arrears_recovery_rate": _rate(recovered, opening),
            "collection_rate_total": _rate(paid + recovered, billed + opening)}
