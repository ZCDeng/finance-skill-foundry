"""Repeatable synthetic 60-month billing workload, excluding CSV generation from timings."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))


def expand(folder: Path, factor: int):
    """Shift three 20-month histories, preserving bill/payment keys and void corrections."""
    from foundry.billing_sample import FILES, write
    from foundry.duckdb_offline import connect

    base = folder / "sample"
    base.mkdir()
    write(base)
    with connect(":memory:", memory_limit="1GB") as db:
        db.execute("SET threads=2")
        for kind, names in FILES.items():
            paths = []
            for name in names:
                source = base / name
                target = source.with_suffix(".txt")
                target.write_text(source.read_text(encoding="utf-8-sig" if kind == "receipt" else "gbk"))
                paths.append(str(target))
            db.execute("CREATE OR REPLACE TABLE input AS SELECT * FROM read_csv(?,all_varchar=true,header=true)", [paths])
            columns = []
            for column, *_ in db.execute("DESCRIBE input").fetchall():
                value = column
                if column in ("应收单号", "收款单号"):
                    value = f"i::varchar || '-' || {column}"
                elif column == "房产编号":
                    value = "(i//3)::varchar || '-' || 房产编号"
                elif column in ("对应账期", "账期"):
                    value = f"strftime(strptime({column},'%Y-%m') - interval (20*(i%3)) months,'%Y-%m')"
                elif column in ("到期日", "收款日期"):
                    value = f"strftime({column}::date - interval (20*(i%3)) months,'%Y-%m-%d')"
                columns.append(value + " AS " + column)
            where = {"property": "", "receivable": "WHERE 账期 <= '2026-08'",
                     "receipt": "WHERE 对应账期 <= '2026-08' OR 对应账期 IS NULL"}[kind]
            copies = factor // 3 if kind == "property" else factor
            db.execute(f"COPY (SELECT {','.join(columns)} FROM input CROSS JOIN range({copies}) t(i) {where}) "
                       "TO ? (FORMAT CSV,HEADER)", [str(folder / f"{kind}{factor}.csv")])


def _migration(var, task_id):
    from foundry.roll_rates import run
    from foundry.task import TaskStore

    result = run(TaskStore(var).get(task_id), {"as_of": "2026-08-31"})
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return result, peak


def measure_migration(task, counts, repeats):
    from foundry.billing_quality import facts
    from foundry.compute.supervisor import supervised

    start = time.monotonic()
    with facts(task, {"as_of": "2026-08-31"}) as (db, *_):
        # Cross-check against the independent end-of-period ledger, without
        # expanding the receipt events to monthly balances.
        count, closing = db.execute("""SELECT count(*), sum(greatest(net-paid_before-paid_within, 0))
            FROM bills WHERE selected AND exclusion IS NULL AND period<=getvariable('as_of_month')""").fetchone()
    preparation = time.monotonic() - start
    durations, peaks = [], []
    reference = None
    for _ in range(repeats):
        start = time.monotonic()
        result, peak = supervised(_migration, task.store.var_root, task.id)
        durations.append(round(time.monotonic() - start, 3))
        peaks.append(peak)
        if len(result["months"]) != 60 or result["months"][-1]["balance"] != closing:
            raise RuntimeError("incomplete history or closing balance mismatch")
        if reference is not None and result != reference:
            raise RuntimeError("non-reproducible migration result")
        reference = result
    return {"rows": counts, "preparation_seconds": round(preparation, 3), "bills": count,
            "compute_seconds": durations, "median_seconds": statistics.median(durations),
            "peak_worker_bytes": max(peaks), "limit_seconds": 15, "host": platform.platform(),
            "within_limits": max(durations) <= 15 and max(peaks) <= 2_500_000_000,
            "months": len(reference["months"]), "last_month": reference["months"][-1]["month"],
            "restored": str(reference["months"][-1]["balance"]), "ledger": str(closing),
            "backtest_groups": len(reference["backtest"])}


def run(folder, factor, repeats, *, migration=False):
    from foundry.billing_detail import BillingDetailStore
    from foundry.billing_sample import FILES
    from foundry.task import TaskStore

    with tempfile.TemporaryDirectory() as work:
        os.environ["FOUNDRY_BLOB_ROOT"] = str(Path(work) / "objects")
        task = TaskStore(Path(work) / "var").create(title="合成收缴容量验证")
        store = BillingDetailStore(task, actor="manager")
        inputs, counts = {}, {}
        started = time.monotonic()
        for kind in FILES:
            row = store.add(kind, [folder / f"{kind}{factor}.csv"], name=kind)
            inputs[kind], counts[kind] = row["id"], row["row_count"]
            store.confirm(row["id"])
        imported = time.monotonic() - started
        if migration:
            store.caliber_confirm(params={"fee_classes": {"住宅物业服务费": "物业费本体", "商办物业服务费": "物业费本体"}})
            return {"import_seconds": round(imported, 3), **measure_migration(task, counts, repeats)}
        durations = []
        reference = None
        for _ in range(repeats):
            start = time.monotonic()
            result = store.collection_run({**inputs, "as_of": "2026-08-31"})["result"]
            durations.append(round(time.monotonic() - start, 3))
            if reference is not None and reference != result:
                raise RuntimeError("non-reproducible collection result")
            reference = result
        peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
        limit = 15 if factor == 12 else 45
        return {"rows": counts, "import_seconds":round(imported, 3), "compute_seconds": durations,
                "median_seconds": statistics.median(durations), "peak_worker_bytes":peak,
                "limit_seconds":limit, "within_limits":statistics.median(durations)<=limit and peak<=2_500_000_000,
                "host":platform.platform(), "result":reference}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--factor", type=int, choices=(12,24), required=True)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--migration", action="store_true", help="measure the W27 60-month reconstruction")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--reuse-synthetic", type=Path, help="reuse generated CSV inputs, not company data")
    args = parser.parse_args()
    if args.repeat < 1 or args.output.exists():
        parser.error("use a positive repeat count and a new output file")
    for name in ("FOUNDRY_BLOB_URL", "FOUNDRY_BLOB_TOKEN", "FOUNDRY_DATABASE_URL"):
        os.environ.pop(name, None)
    with tempfile.TemporaryDirectory() as folder:
        source = args.reuse_synthetic or Path(folder)
        if args.reuse_synthetic is None:
            expand(source, args.factor)
        measured = run(source, args.factor, args.repeat, migration=args.migration)
    with args.output.open("x") as stream:
        json.dump(measured, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k:v for k,v in measured.items() if k!="result"}))
    sys.exit(0 if measured["within_limits"] else 1)
