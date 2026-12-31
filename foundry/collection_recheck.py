"""Check collection assignments against the original, task-local billing inputs."""
from __future__ import annotations

from pathlib import Path

import duckdb

from foundry import billing_detail as bd
from foundry.compute.billing_limits import billing_job
from foundry.errors import FoundryError, WindowBusy
from foundry.import_schema import FIELDS, IMPACTS, KIND_LABELS

_MISSING = "缺少分派时的收费检查依据，请核实原始明细并重新检查。"
_SCOPE = "收费明细缺少分派时的业务记录或有效字段，请按原范围重新检查。"
_POLICY = ("as_of", "year_start_month", "total_method", "excluded_fee_items", "exclude_related", "related_owners")


def _detail(store, record):
    proof = record["recheck"]
    meta = store.get(proof["detail"])
    if meta["id"] != record["version"]:
        raise FoundryError(_MISSING)
    mapping = {key: meta["columns"][index] for key, index in proof["columns"].items()}
    return {meta["kind"]: {**meta, "confirmation": {"mapping": mapping}}}


def _inputs(store, run):
    # Confirmation is editable on an existing table. Use the mapping the run actually read.
    result = {}
    for kind, item in run["inputs"].items():
        meta = store.get(item["id"])
        if meta["kind"] != kind or meta["database_sha256"] != item["database_sha256"]:
            raise FoundryError(_MISSING)
        result[kind] = {**meta, "confirmation": {"mapping": item["mapping"]}}
    return result


def _origin(run):
    reference = run["result"]["figures"]["reported"]["collection_rate_current"]
    return reference.get("city"), reference.get("source")


def _projection(meta, keys, relation, valid):
    def column(field):
        return bd._column(meta, field, "r")

    def text(field):
        return bd._text(column(field))

    def parsed(field, convert):
        return convert(column(field)) if column(field) else "NULL"

    converters = {"date": bd._date, "amount": bd._amount, "period": bd._month}
    fields = [parsed(k, converters[k]) if k in converters else text(k) for k in keys]
    conditions = []
    if valid is not None:
        # A renamed header with only blank/invalid data does not restore the old rows.
        conditions = [f"{value} IS NOT NULL" for value in fields]
        kind = meta["kind"]
        if kind == "receivable":
            conditions += [f"{text('bill_id')} IS NOT NULL", f"{text('property_id')} IS NOT NULL",
                           f"{parsed('period', bd._month)} IS NOT NULL", f"{bd._bill_amounts(meta)[2]} IS NOT NULL"]
        elif kind == "receipt":
            conditions += [f"{parsed('date', bd._date)} IS NOT NULL", f"{parsed('amount', bd._amount)} IS NOT NULL"]
            if column("bill_id"):
                conditions.append(f"{text('bill_id')} IS NOT NULL")
            else:
                conditions += [f"{text('property_id')} IS NOT NULL", f"{text('fee_item')} IS NOT NULL",
                               f"{parsed('period', bd._month)} IS NOT NULL"]
        else:
            conditions.append(f"{text('property_id')} IS NOT NULL")
        for field in valid:
            value = parsed(field, bd._date) if field.endswith("_date") else text(field)
            conditions.append(f"{value} IS NOT NULL")
    where = " AND ".join(conditions) or "true"
    return f"SELECT {', '.join(fields)} FROM {relation}.raw r WHERE {where}"


def _keys(kind, mapping, rule):
    if kind == "property":
        return [f for f in ("property_id", "city") if f in mapping]
    if kind == "receivable":
        keys = ["bill_id"] if rule == "账单无对应房产" else ["bill_id", "property_id"]
        if rule == "本年收缴率不符" or "bill_id" not in mapping:
            keys.extend(("period", "fee_item"))
        return [f for f in keys if f in mapping]
    if "receipt_id" in mapping:
        return ["receipt_id"]
    keys = ["bill_id"] if "bill_id" in mapping else ["property_id", "fee_item", "period"]
    if rule != "收款字段异常":
        keys.extend(("date", "amount"))
    return [f for f in keys if f in mapping]


def _placements(db, store, old, new, params):
    # A match to an excluded fee vanishes from 'placed'. Reuse the engine to check
    # that the originally unmatched payments were actually placed this time.
    positions = str(Path(db.directory.name) / "unmatched.parquet")
    raw = {k: {**m, "shards": []} for k, m in old.items()}
    with store.attach(raw) as prior:
        bd._window(prior, params)
        bd._prepare(prior, raw, params, summary=True)
        prior.execute("COPY (SELECT file, line FROM placed WHERE place='unmatched') TO ? (FORMAT PARQUET)", [positions])
    db.execute("CREATE TEMP TABLE unmatched AS SELECT * FROM read_parquet(?)", [positions])
    bd._window(db, params)
    bd._prepare(db, new, params, summary=True)


def _lost(db, old, new, *, distinct=False):
    # Preserve multiplicity, including findings beyond the ten displayed examples.
    op = "EXCEPT" if distinct else "EXCEPT ALL"
    return db.execute(f"SELECT EXISTS ({old} {op} {new})").fetchone()[0]


def _compare(db, store, before, after, rule, params):
    kind = before["kind"]
    mapping = before["confirmation"]["mapping"]
    updated = after["confirmation"]["mapping"]
    keys = _keys(kind, mapping, rule)
    distinct = rule == "房产编号重复" and kind == "property"
    if not keys or not after["row_count"] or (not distinct and before["row_count"] > after["row_count"]):
        return _SCOPE
    if not set(keys) <= updated.keys():
        return _SCOPE
    required = set()
    if rule == "缺少建议列":
        required.update(f for f, names in FIELDS[kind].items() if names[0] in IMPACTS and f not in mapping)
        # These dates are inapplicable to ordinary bills without a void or waiver.
        required -= {"void_date", "waiver_date"}
    if params:
        if kind == "receivable":
            if rule in ("作废单", "红字冲销"):
                required.add("status")
            if rule == "账单含多种费项":
                required.add("fee_item")
            if not ({"fee_item", "status", "waiver"} & mapping.keys()) <= updated.keys():
                return _SCOPE
        if kind == "receipt" and "bill_id" in mapping and "bill_id" not in updated:
            return _SCOPE
        if kind == "property" and params["exclude_related"]:
            keys.append("owner")

    relation = kind
    if before["id"] != after["id"]:
        # The immutable import DB keeps all raw columns even if a later confirmation
        # rebuilt the typed shards. Only a single boolean crosses the DuckDB boundary.
        path = str(store.database_path(before["id"])).replace("'", "''")
        relation = "old_" + kind
        db.execute(f"ATTACH '{path}' AS {relation} (READ_ONLY)")
    old = _projection(before, keys, relation, None)
    new = _projection(after, keys, kind, required)
    if params and kind == "receivable" and rule != "作废单":
        for_previous = bd._text(bd._column(before, "status", "r"))
        for_current = bd._text(bd._column(after, "status", "r"))
        old += f" AND NOT coalesce(contains({for_previous}, '作废'), false)"
        new += f" AND NOT coalesce(contains({for_current}, '作废'), false)"
    if kind == "receipt" and rule == "收款无对应账单" and params["excluded_fee_items"]:
        old += " AND (r._file, r._line) IN (SELECT file, line FROM unmatched)"
        new += " AND (r._file, r._line) IN (SELECT file, line FROM placed WHERE place != 'unmatched')"
    elif kind == "receipt" and (rule == "收款无对应账单" or rule.startswith("本年收缴率")):
        old_date = bd._date(bd._column(before, "date", "r"))
        new_date = bd._date(bd._column(after, "date", "r"))
        old += f" AND coalesce({old_date} <= getvariable('as_of'), true)"
        new += f" AND {new_date} <= getvariable('as_of')"
    if _lost(db, old, new, distinct=distinct):
        return _SCOPE
    if kind == "receivable" and rule == "账单含多种费项":
        # A previously included bill must not disappear entirely into excluded fees.
        db.execute("SET VARIABLE excluded = ?", [params["excluded_fee_items"]])

        def kept(query, meta):
            fee = bd._text(bd._column(meta, "fee_item", "r"))
            return query + f" AND NOT coalesce(list_contains(getvariable('excluded'), {fee}), false)"

        if _lost(db, kept(old, before), kept(new, after), distinct=True):
            return _SCOPE
    if kind == "receipt" and rule == "收款字段异常" and "receipt_id" not in mapping:
        # Without receipt numbers, keep whichever part of the transaction was legible.
        for field, parse in (("date", bd._date), ("amount", bd._amount)):
            known = parse(bd._column(before, field, "r"))
            previous = _projection(before, [*keys, field], relation, None) + f" AND {known} IS NOT NULL"
            current = _projection(after, [*keys, field], kind, required)
            if _lost(db, previous, current):
                return _SCOPE
    return ""


def repair_gap(task, rule, assignment, latest) -> str:
    """No positive evidence when a version, source, or scope of the assigned check is lost."""
    store = bd.BillingDetailStore(task)
    source = latest["source"]
    try:
        params = None
        if source in KIND_LABELS.values():
            old, new = _detail(store, assignment), _detail(store, latest)
            if old.keys() != new.keys() or KIND_LABELS[next(iter(old))] != source:
                return _MISSING
        else:
            start, end = (store.read_run(r["recheck"]["run"]) for r in (assignment, latest))
            if start["id"] != assignment["version"] or end["id"] != latest["version"]:
                return _MISSING
            if start["filed_ns"] >= end["filed_ns"]:
                return "请使用分派后重新运行的收缴检查。"
            params = start["params"]
            if any(params[k] != end["params"][k] for k in _POLICY):
                return "收缴核对的截止日或计算口径已改变，请按分派时的范围重新计算。"
            if source == "本年收缴率核对":
                if _origin(start) != _origin(end):
                    return "本年收缴率的城市或填报来源已改变，请按原城市和原来源重新核对。"
                if latest["issues"] or latest.get("blocked"):
                    return "本年收缴率仍未核对一致，请复核明细和填报值。"
            old, new = _inputs(store, start), _inputs(store, end)
            if not old.keys() <= new.keys():
                return "本次未使用分派时的全部收费明细，请补齐房产主数据后复核。"
        changed = {k: new[k] for k in old if old[k]["id"] != new[k]["id"]
                   or old[k]["confirmation"] != new[k]["confirmation"]}
        if changed:
            placements = rule == "收款无对应账单" and params["excluded_fee_items"]
            with billing_job(timeout=0), store.attach(new if placements else changed) as db:
                if placements:
                    _placements(db, store, old, new, params)
                    changed["receipt"] = new["receipt"]
                elif params:
                    db.execute("SET VARIABLE as_of = ?::DATE", [params["as_of"]])
                for kind, meta in changed.items():
                    if gap := _compare(db, store, old[kind], meta, rule, params):
                        return gap
        return ""
    except WindowBusy:
        return "其他收费计算正在运行，请稍后重查。"
    except (FoundryError, OSError, KeyError, IndexError, TypeError, ValueError, duckdb.Error):
        return _MISSING
