"""收费汇总: the bills of a 收费明细, 项目 × 账期, as a task dataset 「合同到收款」 can read.

The manager generates it (方案 docs/plans/2026-12-26-operating-analysis-plan.md 第 5 节); the assistant never does, and
a session cannot. It sums the bills of the current service year only (place = 'current': the year's first month to the
statistics month) the way the 收缴率 run sums them, from the same typed tables (billing_detail._window / _prepare) and
the same 已收 rule (a bill is never collected beyond what it owes). Two things differ, on purpose:

- A whitelist of 收费项目 (contract_fee_items) replaces the 口径's excluded_fee_items: only the base property fees the
  contracts bill are kept. A line with no 收费项目 is left out.
- Nothing of the 口径's related-party rule is inherited: the developer's vacant units are billed under the contract.

Void bills and red-letter reversals count as the 收缴率 run counts them. Before anything is filed the totals are checked,
to the cent, against _figures over the same bills with the whitelist as the only items kept and exclude_related false.

The result holds 项目 × 账期 only, never a property or a customer. It is filed as an ordinary CSV dataset, and its
identity is the registration under ``analysis/details/rollups/``, never ``metadata.kind`` (anyone can file a dataset
claiming that kind). The CSV carries the hashes of its inputs, so the same inputs always give the same bytes and
different inputs never collide with an earlier upload's record.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import time
import uuid
from decimal import Decimal
from typing import Any

import duckdb

from foundry.billing_detail import (
    DEFAULT_RELATED_OWNERS,
    KIND_LABELS,
    BillingDetailStore,
    _caliber_params,
    _column,
    _figures,
    _money,
    _prepare,
    _sha256,
    _text,
    _window,
)
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.structure_records import MANAGER
from foundry.task import Task, now_iso

# Raise whenever the same rows, mapping and whitelist would give a different CSV.
ROLLUP_VERSION = 1
KIND = "billing_rollup"
COLUMNS = ("project", "period", "billed_net", "billed_gross", "relief", "bill_count", "collected_as_of", "uncollected",
           "as_of", "year_start", "whitelist_hash", "database_sha256", "input_hash", "rollup_version")
AMOUNT_COLUMNS = ("billed_net", "billed_gross", "relief", "collected_as_of", "uncollected")
COLUMN_LABELS = {"project": "项目", "period": "账期", "billed_net": "账单净额（元）", "billed_gross": "账单原额（元）",
                 "relief": "减免（元）", "bill_count": "账单数", "collected_as_of": "截至统计日已收（元，抵到这些账单上的）",
                 "uncollected": "本期账单未收（元）"}
SPEC_KEYS = ("detail", "receivable", "receipt", "property", "as_of", "contract_fee_items", "year_start_month")
MAX_FEE_ITEMS = 200
MAX_FEE_ITEM_CHARS = 200
# A dataset holds at most this many rows (analysis_data.MAX_ROWS).
MAX_ROWS = 100_000
NOTE_LIMIT = 50


# --- the spec ---------------------------------------------------------------------------------


def whitelist(items: Any) -> list[str]:
    """The 收费项目 whitelist as stored: trimmed, distinct, sorted. Required and never empty."""
    if not isinstance(items, list) or not items:
        raise FoundryError("contract_fee_items（收费项目白名单）必填，至少一项：只放合同计费面积对应的基础物业费，"
                           "如「住宅物业服务费」；代收代缴、能耗、公摊水电、租金代收不放")
    if len(items) > MAX_FEE_ITEMS:
        raise FoundryError(f"contract_fee_items 最多 {MAX_FEE_ITEMS} 项")
    clean = set()
    for item in items:
        if not isinstance(item, str) or not item.strip() or len(item.strip()) > MAX_FEE_ITEM_CHARS:
            raise FoundryError(f"contract_fee_items 的每一项是一个收费项目名称，不能为空，最多 {MAX_FEE_ITEM_CHARS} 字")
        clean.add(item.strip())
    return sorted(clean)


def whitelist_hash(items: Any) -> str:
    return _digest(whitelist(items))


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def rollup_params(store: BillingDetailStore, spec: dict) -> dict:
    """The parameters _prepare and _figures read: the statistics date, the service year and the whitelist. The 口径's
    related-party and left-out-item settings are not inherited; only its service year is, unless the spec gives one."""
    unknown = sorted(set(spec) - set(SPEC_KEYS))
    if unknown:
        inherited = [key for key in unknown if key in ("exclude_related", "excluded_fee_items", "related_owners", "total_method")]
        if inherited:
            raise FoundryError(f"收费汇总不用收缴率口径的 {', '.join(inherited)}：收费项目只按 contract_fee_items 白名单纳入，"
                               "关联方账单照常计入")
        raise FoundryError(f"rollup spec has no {', '.join(unknown)}; it takes {', '.join(SPEC_KEYS)}")
    as_of = str(spec.get("as_of") or "")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", as_of):
        raise FoundryError("as_of is the statistics date, YYYY-MM-DD")
    items = whitelist(spec.get("contract_fee_items"))
    start = spec.get("year_start_month", store.caliber()["effective"]["year_start_month"])
    params = _caliber_params({"year_start_month": start, "total_method": "bounded", "related_owners": list(DEFAULT_RELATED_OWNERS),
                              "exclude_related": False, "excluded_fee_items": []})
    return {**params, "as_of": as_of, "group_by": [], "reported": {}, "included_fee_items": items}


def _receivable_id(spec: dict) -> Any:
    detail, receivable = spec.get("detail"), spec.get("receivable")
    if detail not in (None, "") and receivable not in (None, "") and detail != receivable:
        raise FoundryError("detail and receivable name the same 应收明细; give one of them")
    return receivable if receivable not in (None, "") else detail


# --- generating -------------------------------------------------------------------------------


def generate_rollup(store: BillingDetailStore, spec: Any) -> dict:
    """File the 收费汇总 of these inputs as a dataset and register it; the manager's window only.

    The same inputs (detail files, their confirmed mappings, whitelist, statistics date, service year, engine version)
    give back the registered dataset instead of filing another."""
    if store.actor != MANAGER:
        raise FoundryError("收费汇总只能由经理生成；请经理在第 5 步「合同到收款」里点「生成收费汇总」")
    if not isinstance(spec, dict):
        raise FoundryError("rollup spec must be an object")
    params = rollup_params(store, spec)
    metas = store.confirmed_details({"receivable": _receivable_id(spec), "receipt": spec.get("receipt"),
                                     "property": spec.get("property")})
    receivable = metas["receivable"]
    mapping = receivable["confirmation"]["mapping"]
    if "fee_item" not in mapping:
        raise FoundryError(f"{receivable['name']}：还没确认「收费项目」列，按白名单汇总需要它；请在应收明细里确认「收费项目」列")
    project_source = _project_source(metas)
    databases = {}
    for kind, meta in metas.items():
        actual = _sha256(store.database_path(meta["id"]))
        if actual != meta["database_sha256"]:
            raise FoundryError(f"{meta['name']}：明细文件与导入时记下的哈希不符，可能被改动过，已拒绝生成；"
                               f"请重新导入这份{KIND_LABELS[kind]}")
        databases[kind] = actual
    inputs = {kind: {"id": meta["id"], "name": meta["name"], "database_sha256": databases[kind],
                     "mapping": dict(sorted(meta["confirmation"]["mapping"].items()))}
              for kind, meta in metas.items()}
    identity = {"rollup_version": ROLLUP_VERSION, "as_of": params["as_of"], "year_start_month": params["year_start_month"],
                "fee_items": params["included_fee_items"], "project_source": project_source,
                "inputs": {kind: {key: entry[key] for key in ("id", "database_sha256", "mapping")} for kind, entry in inputs.items()}}
    input_hash = _digest(identity)
    rollup_id = input_hash[:32]
    folder = store.root / "rollups"
    if not folder.resolve().is_relative_to(store.task.root.resolve()):
        raise FoundryError("rollup path escapes this task")
    # One generation at a time: two clicks on the same inputs file one dataset. Not the task lock, which
    # add_dataset takes itself.
    with exclusive(folder / ".generate.lock", timeout=30):
        found = _reusable(store, rollup_id)
        if found is not None:
            return {**_answer(store, found), "reused": True}
        computed = _compute(store, metas, params, project_source)
        whitelist_digest = _digest(params["included_fee_items"])
        content = _csv_bytes(computed["rows"], {"as_of": params["as_of"], "year_start": computed["year_start"],
                                                "whitelist_hash": whitelist_digest,
                                                "database_sha256": databases["receivable"], "input_hash": input_hash,
                                                "rollup_version": str(ROLLUP_VERSION)})
        source_hash = hashlib.sha256(content).hexdigest()
        described = {
            "rollup_id": rollup_id, "detail_id": receivable["id"], "receipt_id": metas["receipt"]["id"],
            "property_id": metas["property"]["id"] if "property" in metas else None,
            "database_sha256": databases["receivable"], "databases": databases,
            "fee_items": params["included_fee_items"], "whitelist_hash": whitelist_digest,
            "as_of": params["as_of"], "year_start": computed["year_start"], "year_start_month": params["year_start_month"],
            "rollup_version": ROLLUP_VERSION, "input_hash": input_hash, "project_source": project_source,
            "columns": computed["columns"],
        }
        dataset = _file(store, content, rollup_id, params["as_of"], receivable["name"], described)
        if dataset["source_hash"] != source_hash:
            raise FoundryError("收费汇总在登记前被改动，未登记")
        record = {
            "id": rollup_id, "task_id": store.task.id, "dataset_id": dataset["id"], "source_hash": source_hash,
            "input_hash": input_hash, "whitelist_hash": whitelist_digest, "fee_items": params["included_fee_items"],
            "as_of": params["as_of"], "year_start": computed["year_start"], "year_start_month": params["year_start_month"],
            "rollup_version": ROLLUP_VERSION, "project_source": project_source, "inputs": inputs,
            "columns": computed["columns"], "row_count": len(computed["rows"]), "totals": computed["totals"],
            "check": computed["check"], "notes": computed["notes"], "created_by": MANAGER, "created_at": now_iso(),
            "created_ns": time.time_ns(),
        }
        write_json_atomic(folder / f"{rollup_id}.json", record)
        _widen_top_level_sessions(store.task, dataset["id"])
    return {**_answer(store, record), "reused": False}


def _widen_top_level_sessions(task: Task, dataset_id: str) -> None:
    """Keep active top-level sessions able to read a rollup the manager just generated in the window.
    Child sessions keep their inherited ceiling and are left untouched."""
    for session in task.sessions():
        if session.get("parent_session_id"):
            continue
        try:
            task.update_session_context(session["session_id"], snapshot_ids=[dataset_id])
        except FoundryError:
            continue


def _answer(store: BillingDetailStore, record: dict) -> dict:
    from foundry.analysis import AnalysisStore

    dataset = AnalysisStore(store.task).read_dataset(record["dataset_id"])
    return {"rollup": record, "dataset": {key: dataset.get(key) for key in ("id", "name", "source_hash", "row_count")}}


def _reusable(store: BillingDetailStore, rollup_id: str) -> dict | None:
    path = store.root / "rollups" / f"{rollup_id}.json"
    if not path.is_file():
        return None
    record = json.loads(path.read_text(encoding="utf-8"))
    # A registration whose dataset is gone or no longer these bytes is filed again, never trusted.
    return record if _dataset_matches(store.task, record) else None


def _dataset_matches(task: Task, record: dict) -> bool:
    from foundry.analysis import AnalysisStore

    try:
        dataset = AnalysisStore(task).read_dataset(str(record.get("dataset_id") or ""))
    except FoundryError:
        return False
    return dataset.get("source_hash") == record.get("source_hash")


def _file(store: BillingDetailStore, content: bytes, rollup_id: str, as_of: str, detail_name: str, described: dict) -> dict:
    from foundry.analysis import AnalysisStore

    staging = store.root / "rollups" / f".staging-{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        path = staging / f"收费汇总_{as_of}_{rollup_id[:8]}.csv"
        path.write_bytes(content)
        column_types = {name: "VARCHAR" for name in COLUMNS}
        column_types.update({name: "DECIMAL(38,2)" for name in AMOUNT_COLUMNS})
        column_types.update({"bill_count": "DECIMAL(38,0)"})
        name = f"收费汇总 · {detail_name[:120]} · 截至 {as_of}"
        # allow_duplicate: an upload of the same bytes made by hand is not this registration (finance_files._filed_copy).
        return AnalysisStore(store.task).add_dataset(
            path, name=name, metadata={"kind": KIND, "column_types": column_types, KIND: described}, allow_duplicate=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _project_source(metas: dict) -> str:
    if "project" in metas["receivable"]["confirmation"]["mapping"]:
        return "receivable"
    if "property" in metas and "project" in metas["property"]["confirmation"]["mapping"]:
        return "property"
    raise FoundryError(f"{metas['receivable']['name']}：没有确认的「项目」列，汇总不到项目。请在应收明细里确认「项目」列；"
                       "应收明细没有项目列时，请补一份确认了「房产编号」和「项目」列的房产主数据（property），按房产编号取项目")


# --- the calculation --------------------------------------------------------------------------


def _compute(store: BillingDetailStore, metas: dict, params: dict, project_source: str) -> dict:
    mapping = metas["receivable"]["confirmation"]["mapping"]
    gross_mapped, waiver_mapped = "amount_gross" in mapping, "waiver" in mapping
    connection = None
    try:
        connection = store.attach(metas)
        start_year = _window(connection, params)
        _prepare(connection, metas, params)
        if project_source == "property":
            _projects_from_property(connection, metas["property"])
        if gross_mapped:
            gross = "coalesce(sum(gross), 0)"
        elif waiver_mapped:
            gross = "sum(net) + coalesce(sum(waiver), 0)"
        else:
            gross = "NULL"
        if waiver_mapped:
            relief = "coalesce(sum(waiver), 0)"
        elif gross_mapped:
            relief = "coalesce(sum(gross - net), 0)"
        else:
            relief = "NULL"
        # A bill reversed in full by its red-letter line nets to nothing and is no bill; one waived in full still is.
        found = connection.execute(f"""
            SELECT project, period, coalesce(sum(net), 0), {gross}, {relief},
                   count(*) FILTER (WHERE coalesce(gross, net) <> 0 OR net <> 0),
                   coalesce(sum(least(paid_before + paid_within, greatest(net, 0))), 0)
            FROM ledger WHERE place = 'current' GROUP BY project, period
            ORDER BY project IS NULL, project, period""").fetchall()
        if not found:
            raise FoundryError(f"统计窗口（{start_year}-{params['year_start_month']:02d} 至 {params['as_of'][:7]}）内没有"
                               "白名单收费项目的账单，未生成收费汇总；请核对收费项目白名单与统计日")
        if len(found) > MAX_ROWS:
            raise FoundryError(f"收费汇总有 {len(found):,} 行（项目 × 账期），超过一份资料最多 {MAX_ROWS:,} 行；请按城市公司拆分明细")
        rows = [{"project": project, "period": period, "billed_net": Decimal(net), "billed_gross": None if g is None else Decimal(g),
                 "relief": None if r is None else Decimal(r), "bill_count": int(count), "collected_as_of": Decimal(collected)}
                for project, period, net, g, r, count, collected in found]
        check = _reconcile(connection, params, rows, waiver_mapped)
        notes = _notes(connection, params, rows)
    except duckdb.Error as exc:
        raise FoundryError(f"收费汇总计算失败：{exc}") from exc
    finally:
        if connection is not None:
            connection.close()
    total = lambda name: sum((row[name] for row in rows if row[name] is not None), Decimal(0))  # noqa: E731
    totals = {"billed_net": _money(total("billed_net")), "collected_as_of": _money(total("collected_as_of")),
              "uncollected": _money(total("billed_net") - total("collected_as_of")),
              "billed_gross": None if rows[0]["billed_gross"] is None else _money(total("billed_gross")),
              "relief": None if rows[0]["relief"] is None else _money(total("relief")),
              "bill_count": sum(row["bill_count"] for row in rows), "projects": len({row["project"] for row in rows})}
    columns = {"labels": COLUMN_LABELS, "unit": "元", "project": project_source,
               "billed_gross": "amount_gross" if gross_mapped else "amount_net + waiver" if waiver_mapped else None,
               "relief": "waiver" if waiver_mapped else "amount_gross - amount_net" if gross_mapped else None,
               "receivable": {field: mapping[field] for field in sorted(mapping)},
               **({"property": dict(sorted(metas["property"]["confirmation"]["mapping"].items()))}
                  if project_source == "property" else {})}
    return {"rows": rows, "year_start": f"{start_year}-{params['year_start_month']:02d}", "check": check, "notes": notes,
            "totals": totals, "columns": columns}


def _projects_from_property(connection, property_meta: dict) -> None:
    """Each bill's 项目 from the property master, when the receivables carry none. A property listed twice keeps its
    first line, as _prepare keeps it; a bill on a property the master does not have has no 项目."""
    property_id = _text(_column(property_meta, "property_id", "h"))
    project = _text(_column(property_meta, "project", "h"))
    connection.execute(f"""
        CREATE TEMP TABLE rollup_projects AS SELECT property_id, project FROM (
            SELECT property_id, project, row_number() OVER (PARTITION BY property_id ORDER BY file, line) AS n
            FROM (SELECT h._file AS file, h._line AS line, {property_id} AS property_id, {project} AS project
                  FROM property.raw AS h) WHERE property_id IS NOT NULL) WHERE n = 1""")
    connection.execute("""
        CREATE OR REPLACE TEMP TABLE ledger AS SELECT l.* REPLACE (p.project AS project)
        FROM ledger AS l LEFT JOIN rollup_projects AS p ON p.property_id = l.property_id""")


def _reconcile(connection, params: dict, rows: list[dict], waiver_mapped: bool) -> dict:
    """The rollup against the 收缴率 calculation's 当期 figures over the same bills (the whitelist the only items kept,
    exclude_related false), to the cent: the whole and every 项目 × 账期. Anything off refuses the rollup."""
    names = [("receivable", "billed_net"), ("collected", "collected_as_of")] + ([("waiver", "relief")] if waiver_mapped else [])
    whole = _figures(connection, "true", params)[()]
    grouped = _figures(connection, "true", params, ["project", "period"])
    gaps = []
    for figure, column in names:
        mine = _money(sum((row[column] for row in rows), Decimal(0)))
        if whole[figure] != mine:
            gaps.append(f"合计 {figure} {mine} ≠ {whole[figure]}")
    for row in rows:
        theirs = grouped.get((row["project"], row["period"]))
        for figure, column in names:
            if theirs is None or theirs[figure] != _money(row[column]):
                gaps.append(f"{row['project'] or '（空）'} {row['period']:%Y-%m} {figure} {_money(row[column])} ≠ "
                            f"{None if theirs is None else theirs[figure]}")
    if gaps:
        raise FoundryError("收费汇总与同口径收缴率当期数对不上，未生成：" + "；".join(gaps[:10]))
    return {"ties": True, "against": "collection_rate_current", "exclude_related": False,
            "receivable": whole["receivable"], "collected": whole["collected"], "waiver": whole["waiver"] if waiver_mapped else None,
            "groups": len(rows)}


def _notes(connection, params: dict, rows: list[dict]) -> dict:
    """What the rollup left out or could not place, for the manager to read beside it."""
    kept = params["included_fee_items"]
    left_out = [{"fee_item": item, "lines": count, "amount": _money(amount)} for item, count, amount in connection.execute(f"""
        SELECT fee_item, count(*), coalesce(sum(net), 0) FROM bill_lines
        WHERE NOT void AND NOT coalesce(fee_item IN (SELECT unnest(?)), false)
        GROUP BY fee_item ORDER BY abs(coalesce(sum(net), 0)) DESC, fee_item NULLS FIRST LIMIT {NOTE_LIMIT}""", [kept]).fetchall()]
    seen = {item for (item,) in connection.execute(
        "SELECT DISTINCT fee_item FROM bill_lines WHERE NOT void AND fee_item IN (SELECT unnest(?))", [kept]).fetchall()}
    outside = {place: {"bills": count, "amount": _money(amount)} for place, count, amount in connection.execute(
        "SELECT place, count(*), coalesce(sum(net), 0) FROM ledger WHERE place <> 'current' GROUP BY place ORDER BY place").fetchall()}
    unassigned = [row for row in rows if row["project"] is None]
    return {
        "left_out_fee_items": left_out,
        "fee_items_not_found": [item for item in kept if item not in seen],
        # Bills of the whitelist before the service year (往年欠费) or after the statistics month (预收账期): not summed.
        "outside_window": outside,
        "without_project": {"bills": sum(row["bill_count"] for row in unassigned),
                            "amount": _money(sum((row["billed_net"] for row in unassigned), Decimal(0)))},
    }


def _csv_bytes(rows: list[dict], constants: dict) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(COLUMNS)
    for row in rows:
        collected = row["collected_as_of"]
        writer.writerow([
            row["project"] or "", f"{row['period']:%Y-%m}", _money(row["billed_net"]),
            "" if row["billed_gross"] is None else _money(row["billed_gross"]),
            "" if row["relief"] is None else _money(row["relief"]), row["bill_count"], _money(collected),
            _money(row["billed_net"] - collected),
            constants["as_of"], constants["year_start"], constants["whitelist_hash"], constants["database_sha256"],
            constants["input_hash"], constants["rollup_version"],
        ])
    return buffer.getvalue().encode("utf-8")


# --- reading the registrations ----------------------------------------------------------------


def _store(task_or_store: Any) -> BillingDetailStore:
    if isinstance(task_or_store, BillingDetailStore):
        return task_or_store
    if isinstance(task_or_store, Task):
        return BillingDetailStore(task_or_store)
    task = getattr(task_or_store, "task", None)
    if isinstance(task, Task):
        return BillingDetailStore(task)
    raise FoundryError("expected a task or a store of one")


def _records(store: BillingDetailStore) -> list[dict]:
    folder = store.root / "rollups"
    if not folder.is_dir():
        return []
    records = []
    for path in folder.glob("*.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("id") == path.stem and record.get("created_by") == MANAGER:
            records.append(record)
    return sorted(records, key=lambda record: (record.get("created_ns", 0), record["created_at"], record["id"]))


def rollups(task_or_store: Any, *, check: bool = False) -> list[dict]:
    """Every registered 收费汇总 of the task, oldest first; with ``check``, each says whether it is out of date."""
    store = _store(task_or_store)
    records = _records(store)
    if check:
        return [{**record, "staleness": rollup_staleness(store, record["dataset_id"])} for record in records]
    return records


def registered_rollup(task_or_store: Any, dataset_id: Any) -> dict | None:
    """The registration of the 收费汇总 filed as ``dataset_id``, or None.

    This is how a calculation tells a 收费汇总 from a dataset that only says it is one: ``metadata.kind`` is anyone's to
    write; a registration is written only by the manager's generation, and still has to match the dataset's bytes."""
    store = _store(task_or_store)
    for record in _records(store):
        if record.get("dataset_id") == dataset_id and _dataset_matches(store.task, record):
            return record
    return None


def rollup_staleness(task_or_store: Any, dataset_id: Any, *, fee_items: Any = None, as_of: Any = None,
                     verify_files: bool = True) -> dict:
    """Whether a 收费汇总 still stands for its inputs, judged now: the detail files (rehashed unless ``verify_files`` is
    false), their confirmed mappings, the engine version and, when given, the whitelist and statistics date the caller
    means to use. Reads only; a registration is never rewritten."""
    store = _store(task_or_store)
    record = registered_rollup(store, dataset_id)
    if record is None:
        return {"stale": True, "registered": False,
                "reasons": [{"code": "not_registered", "message": "这份资料不是登记过的收费汇总，请经理重新生成"}]}
    reasons = []
    for kind, used in record["inputs"].items():
        label = KIND_LABELS[kind]
        try:
            meta = store.get(used["id"])
        except FoundryError:
            reasons.append({"code": "detail_missing", "kind": kind, "message": f"{label}「{used['name']}」已不在任务里"})
            continue
        if meta["database_sha256"] != used["database_sha256"]:
            reasons.append({"code": "detail_replaced", "kind": kind, "message": f"{label}「{used['name']}」已换成另一份明细"})
        elif verify_files and _sha256(store.database_path(used["id"])) != used["database_sha256"]:
            reasons.append({"code": "detail_changed", "kind": kind, "message": f"{label}「{used['name']}」的明细文件与生成时的哈希不符"})
        mapping = dict(sorted(((meta.get("confirmation") or {}).get("mapping") or {}).items()))
        if mapping != used["mapping"]:
            reasons.append({"code": "mapping_changed", "kind": kind, "message": f"{label}「{used['name']}」的列确认已改过"})
    if record.get("rollup_version") != ROLLUP_VERSION:
        reasons.append({"code": "engine_changed", "message": "汇总的计算方法已更新"})
    if fee_items is not None and whitelist(fee_items) != record["fee_items"]:
        reasons.append({"code": "whitelist_changed", "message": "收费项目白名单与生成时不同"})
    if as_of is not None and str(as_of) != record["as_of"]:
        reasons.append({"code": "as_of_changed", "message": f"统计日与生成时（{record['as_of']}）不同"})
    return {"stale": bool(reasons), "registered": True, "rollup_id": record["id"], "reasons": reasons}


def read_rollup_rows(task_or_store: Any, dataset_id: Any) -> list[dict]:
    """The rows of a registered 收费汇总, amounts as Decimal; refuses a dataset that is not registered."""
    from foundry.analysis import AnalysisStore

    store = _store(task_or_store)
    record = registered_rollup(store, dataset_id)
    if record is None:
        raise FoundryError("这份资料不是登记过的收费汇总，请经理在第 5 步生成")
    dataset = AnalysisStore(store.task).read_dataset(record["dataset_id"])
    rows = []
    for row in dataset["rows"]:
        rows.append({"project": row["project"], "period": row["period"], "bill_count": int(Decimal(row["bill_count"])),
                     **{name: None if row[name] in (None, "") else Decimal(row[name]) for name in AMOUNT_COLUMNS}})
    return rows


__all__ = ["COLUMNS", "KIND", "ROLLUP_VERSION", "generate_rollup", "read_rollup_rows", "registered_rollup", "rollup_params",
           "rollup_staleness", "rollups", "whitelist", "whitelist_hash"]
