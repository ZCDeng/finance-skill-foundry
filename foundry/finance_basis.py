"""The manager-approved bridge from a month-close result to business analysis."""
from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation

from foundry.collection_metrics import INPUT_LABELS
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.identity import stamp as identity_stamp
from foundry.locking import exclusive
from foundry.task import now_iso

OPERATIONS = frozenset({"receivables_aging", "owner_aging", "cash_13_weeks", "driver_model",
                        "collection_health", "contract_to_cash", "collection_rate", "sensitivity",
                        "goal_seek", "what_if", "linked_statements", "prepayment_health",
                        "collection_variance", "industry_stress", "collection_forecast"})
FINANCE_INPUTS = ("revenue", "cost", "gross_profit", "gross_margin", "period_expense", "expense_ratio",
                  "operating_profit", "ar_begin", "ar_end", "contract_assets_begin", "contract_assets_end",
                  "impairment", "provision", "cash_from_sales", "revenue_budget_full", "ar_gross",
                  "ar_over_1y", "related_ar", "related_provision", "ar_gross_begin", "net_profit",
                  "revenue_ttm", "revenue_py_full", "net_profit_py_full", "impairment_py_full")
FIELDS = {k: INPUT_LABELS[k] for k in FINANCE_INPUTS}
FIELDS.update({k + "_py": "上年同期" + v for k, v in FIELDS.items() if not k.endswith("_py_full")})


def theme_for(kind):
    return "operations" if kind in OPERATIONS else "toolbox" if kind == "transaction_review" else "finance"


class BasisRequired(FoundryError):
    code = "FINANCE_BASIS_UNCONFIRMED"

    def __init__(self, status="no_period", pending=None):
        self.status = status
        self.pending = list(FIELDS) if pending is None else pending
        self.detail = {"code": self.code, "status": status, "pending": self.pending,
                       "message": "请先选择期间、提议财务基数并由财务经理确认"}
        super().__init__(f"{self.code} {self.detail['message']} (finance_basis_propose, {status}: {', '.join(self.pending)})")


def current_window(task, *, require_latest=True):
    from foundry.period_result import PeriodResultStore, read_json
    from foundry.sample_marker import read_marker
    wid = task.meta().get("period_result_id")
    if not wid:
        if read_marker(task):
            reference = read_json(task.root / "sample_period" / "window.json")
            return {**reference, "version": 0} if reference else None
        return None
    store = PeriodResultStore(task.store.var_root)
    window = store.get(wid)
    if require_latest and store.current(window["period"])["id"] != wid:
        raise BasisRequired("reconfirm")
    return window


def window_path(task, window):
    if window.get("sample"):
        return task.root / "sample_period"
    return task.store.var_root / "period_results" / window["id"]


def _history(task, window):
    from foundry.period_result import read_json
    return read_json(window_path(task, window) / "basis.json", [])


def _basis_view(record):
    return {**record, "pending": [] if record["status"] == "confirmed" else list(record["items"] or FIELDS),
            "fields": FIELDS}


def basis_state(task, window=None, *, include_history=False):
    window = window or current_window(task)
    if not window:
        raise BasisRequired()
    history = _history(task, window)
    approved = [row for row in history if row["status"] == "confirmed"]
    latest = history[-1] if history else {"status": "reconfirm" if window.get("previous_id") else "unconfirmed",
                                         "items": {}, "id": None}
    state = _basis_view(approved[-1] if approved else latest)
    if latest["status"] == "proposed":
        state["proposal"] = _basis_view(latest)
    if include_history:
        state["history"] = [_basis_view(row) for row in approved]
    return state


def confirmed_basis(task, *, required=True):
    window = current_window(task)
    if not window:
        # A CLI installation that predates period results has no such directory.
        # Web workspaces create it at provisioning, including before the first import.
        if required and (task.store.var_root / "period_results").exists():
            raise BasisRequired()
        return None
    confirmed = next((s for s in reversed(_history(task, window)) if s["status"] == "confirmed"), None)
    if not confirmed and required:
        state = basis_state(task, window)
        raise BasisRequired(state["status"], state["pending"])
    return confirmed


def require_operations(task, bindings=None, *, allowed=None):
    return _checked_stamp(task, confirmed_basis(task), bindings, allowed)


def _checked_stamp(task, basis, bindings, allowed):
    if basis is None:
        return {}
    if allowed is not None and not set(basis["snapshot_ids"]) <= set(allowed):
        raise FoundryError("财务基数来源不在当前会话资料范围内")
    if bindings:
        from foundry.analysis import AnalysisStore, _assert_id
        source = AnalysisStore(task)
        for sid in bindings.values():
            meta = source._read(source.root / "datasets" / _assert_id(sid) / "meta.json")
            wid = meta.get("period_result_id") or meta.get("metadata", {}).get("period_result_id")
            if wid and wid != basis["window_id"]:
                raise BasisRequired("reconfirm")
    return {"finance_basis_id": basis["id"], "period_result_id": basis["window_id"]}


def analysis_stamp(task, theme, bindings=None, *, allowed=None):
    if theme not in ("finance", "operations"):
        raise FoundryError("theme must be finance or operations")
    return {"theme": theme, **(require_operations(task, bindings, allowed=allowed) if theme == "operations" else {})}


def annotate(task, run, active):
    if run.get("finance_basis_id") and run["finance_basis_id"] != active:
        return {**run, "basis_outdated": True, "basis_label": "基于旧财务基数"}
    return run


def numeric(value):
    try:
        number = Decimal(str(value))
    except (ValueError, InvalidOperation):
        raise FoundryError("财务基数来源必须为有限数字") from None
    if not number.is_finite() or abs(number.adjusted()) > 100:
        raise FoundryError("财务基数来源必须为有限数字")
    return number


def _shared_run(task, run):
    if not run.get("private_thread"):
        return True
    from foundry.analysis_visibility import _publication
    receipt = _publication(task, run["id"])
    return bool(receipt and receipt["task_id"] == task.id and receipt["output_hash"] == run.get("output_hash"))


def _item(service, window, ref, cache):
    if not isinstance(ref, dict) or set(ref) != {"run_id", "row", "column"}:
        raise FoundryError("财务基数只接受运行、行号和列名")
    rid, index, column = ref["run_id"], ref["row"], ref["column"]
    if not isinstance(rid, str) or not isinstance(column, str) or type(index) is not int or index < 0:
        raise FoundryError("财务基数引用无效")
    if rid not in cache:
        run = service._named_run(rid)
        if not _shared_run(service.task, run):
            raise FoundryError("请先将私有运行发布到任务，再提议财务基数")
        if (run.get("execution_status") != "succeeded" or run.get("theme", "finance") != "finance"
                or run.get("result", {}).get("scenario_kind") or run.get("result", {}).get("truncated")
                or not run.get("bindings") or not set(run["bindings"].values()) <= set(window["snapshot_ids"])):
            raise FoundryError("只能引用当前期间版本成功、完整的财务分析实际数")
        cache[rid] = run
    run = cache[rid]
    rows = run["result"]["rows"]
    if index >= len(rows):
        raise FoundryError("财务基数行号超出范围")
    row = rows[index]
    if (not isinstance(row, dict) or row.get("estimate") or column not in row
            or row.get("scenario") in ("budget", "forecast", "sensitivity", "stress", "预算", "预测")):
        raise FoundryError("财务基数只能引用实际数值列")
    refs = (row.get("evidence") or {}).get(column, row.get("source_rows", []))
    return {**ref, "value": str(numeric(row[column])), "unit": row.get("unit") or window["unit"],
            "source_rows": refs, "task_id": service.task.id}


def _automatic(service, window):
    result = {}
    for run in service.analysis._list("runs"):
        if (not _shared_run(service.task, run) or run.get("execution_status") != "succeeded" or not run.get("bindings")
                or not set(run["bindings"].values()) <= set(window["snapshot_ids"])
                or run.get("theme", "finance") != "finance" or run["result"].get("scenario_kind")
                or (service.allowed is not None and not set(run["bindings"].values()) <= service.allowed)):
            continue
        for i, row in enumerate(run["result"]["rows"]):
            if (not isinstance(row, dict) or row.get("estimate") or
                    row.get("scenario") in ("budget", "forecast", "sensitivity", "stress", "预算", "预测")):
                continue
            for key in FIELDS:
                column = key if key in row else "value" if row.get("metric_key") == key else None
                if column and row.get(column) is not None:
                    prior = result.get(key)
                    if prior and prior["run_id"] == run["id"]:
                        raise FoundryError(f"{FIELDS[key]} 有多个候选行，请按组织和期间逐项选择")
                    result[key] = {"run_id": run["id"], "row": i, "column": column}
    return result


def propose(service, spec, *, by=None):
    task = service.task
    window = current_window(task)
    if not window:
        raise BasisRequired()
    items = _automatic(service, window) if spec.get("auto") is True else spec.get("items")
    entities = spec.get("entities") or {}
    if not isinstance(items, dict) or not items or not isinstance(entities, dict):
        raise FoundryError("先运行财务分析，再指定非空的财务基数清单")
    cache = {}

    def resolve(values):
        if not isinstance(values, dict) or set(values) - set(FIELDS):
            raise FoundryError("财务基数含未知项目")
        return {k: _item(service, window, v, cache) for k, v in values.items()}

    record = dict(id=uuid.uuid4().hex, window_id=window["id"], period=window["period"],
                  task_id=task.id, status="proposed", proposed_at=now_iso(), proposed_by=by or service.actor,
                  items=resolve(items), entities={name: resolve(values) for name, values in entities.items()})
    record.update(identity_stamp(service.session_id))
    record["snapshot_ids"] = sorted({sid for r in cache.values() for sid in r["bindings"].values()})
    folder = window_path(task, window)
    with exclusive(folder / "basis.lock"):
        write_json_atomic(folder / "basis.json", [*_history(task, window), record])
    # A proposal receipt names the exact record just submitted, even when a
    # different basis is in force or another analyst proposes concurrently.
    return _basis_view(record)


def confirm(service, spec, *, by=None):
    service._manager_only("confirm a financial basis")
    if service.session_id:
        raise FoundryError("only the manager can confirm a financial basis")
    task = service.task
    window = current_window(task)
    if not window:
        raise BasisRequired()
    folder = window_path(task, window)
    with exclusive(folder / "basis.lock"):
        history = _history(task, window)
        if not history or history[-1]["id"] != spec.get("id") or history[-1]["status"] != "proposed":
            raise FoundryError("财务基数提案不存在、已确认或已被替换")
        record = history[-1]
        from foundry.finance_service import FinanceStore
        source = FinanceStore(task.store.get(record["task_id"]), snapshot_ids=service.allowed)
        cache = {}
        for entries in [record["items"], *record["entities"].values()]:
            for item in entries.values():
                if _item(source, window, {k: item[k] for k in ("run_id", "row", "column")}, cache) != item:
                    raise FoundryError("财务基数来源已变化")
        record.update(status="confirmed", confirmed_at=now_iso(), confirmed_by=by or service.actor)
        if identity := identity_stamp():
            record["confirmed_identity"] = identity["identity"]
        write_json_atomic(folder / "basis.json", history)
    return _basis_view(record)


def operation_context(service, scenario):
    if not scenario or theme_for(scenario.get("kind")) != "operations":
        return {}, None
    basis = confirmed_basis(service.task)
    stamp = _checked_stamp(service.task, basis, scenario["bindings"], service.allowed)
    if not stamp:
        return {}, None
    if scenario["kind"] == "collection_health":
        inputs = scenario["inputs"]
        for entity in inputs.get("entities") or []:
            if isinstance(entity, dict) and isinstance(entity.get("values"), dict):
                values = entity["values"]
                for key in set(values) & set(FIELDS):
                    if values[key] != {"basis": key}:
                        raise FoundryError(f"{key} 只能引用已确认的财务基数")
                    if key not in basis["entities"].get(entity.get("name"), basis["items"]):
                        raise BasisRequired("missing_items", [key])
        if any(isinstance(tbl, dict) and set(tbl.get("columns") or {}) & set(FIELDS)
               for tbl in inputs.get("entity_tables") or []):
            raise FoundryError("经营分析的财务类输入只能引用已确认的财务基数")
    return stamp, basis


def check_cards(service, cards):
    if not (service.task.store.var_root / "period_results").exists():
        return
    old = {c["id"]: c for c in (service._dashboard() or {}).get("cards", [])}
    for card in cards:
        if card.get("state") not in ("pinned", "accepted") or old.get(card["id"]) == card:
            continue
        run = service._named_run(card["run_id"])
        if run.get("theme") == "operations" or theme_for(run.get("result", {}).get("scenario_kind")) == "operations":
            stamp = require_operations(service.task, run.get("bindings"), allowed=service.allowed)
            if stamp and stamp.get("finance_basis_id") != run.get("finance_basis_id"):
                raise BasisRequired("recompute")


def statement_spec(context, metric):
    """Only named, unscaled cells from the same actual reporting scope."""
    values = metric.get("values")
    if not isinstance(values, dict) or not values or set(values) - set(FIELDS):
        raise FoundryError("请选择报表项目及来源")
    scopes = set()
    for ref in values.values():
        if (not isinstance(ref, dict) or set(ref) != {"alias", "match", "column"}
                or not isinstance(ref["alias"], str) or ref["alias"] not in context["bindings"]
                or not isinstance(ref["column"], str) or not ref["column"].strip()
                or not isinstance(ref["match"], dict) or not ref["match"]
                or any(not isinstance(v, str) or not v.strip() for v in ref["match"].values())):
            raise FoundryError("报表比较仅支持已绑定资料中能唯一定位的行和列")
        scope = context["scopes"].get(ref["alias"], {})
        if (str(scope.get("scenario")).lower() not in {"actual", "实际", "实际数"}
                or any(label in ref["column"].lower() for label in ("预算", "预测", "budget", "forecast"))):
            raise FoundryError("报表比较只读取实际数")
        identity = tuple(scope.get(key) for key in ("organization", "ledger", "period", "currency", "unit"))
        if not all(isinstance(value, str) and value.strip() for value in identity):
            raise FoundryError("报表比较需要明确的组织、账簿、期间、币种和单位")
        scopes.add(identity)
    if len(scopes) != 1:
        raise FoundryError("报表比较的组织、账簿、期间、币种和单位必须一致")
    return {"context_id": context["id"], "question": "三大报表比较", "named_cells": True,
            "inputs": {"entities": [{"name": scopes.pop()[0], "values": values}]}}


def statement_read(spec, datasets, context):
    """Trace a comparison of named statement cells before any operational formula."""
    from foundry.finance_model import scoped_source_rows
    from foundry.collection_metrics import resolve_entities
    from foundry.finance_locators import build_source_locator
    scopes = context["scopes"] if spec.get("named_cells") else {}
    rows_by_alias = {alias: scoped_source_rows(ds, scopes.get(alias, {}), context.get("policies", {}).get(alias, {}))
                     for alias, ds in datasets.items()}
    by_id = {ds["id"]: ds for ds in datasets.values()}
    units = {alias: context["scopes"].get(alias, {}).get("unit") for alias in datasets}
    rows = []
    for entity in resolve_entities(spec["inputs"], rows_by_alias, units, context["scopes"]):
        # JSONB may reorder object keys on replay. The result's row positions
        # are part of its hash and every approved cell reference.
        pairs = entity["values"].items()
        for key, value in (sorted(pairs) if spec.get("named_cells") else pairs):
            if key not in FIELDS:
                continue
            if key in entity["manual"]:
                raise FoundryError("财务报表比较不能使用手填基数")
            refs = []
            for source in entity["sources"][key]:
                dataset = by_id[source["dataset_id"]]
                original = dataset["transformation"].get("source_row_numbers")
                row = original[source["row_index"] - 1] if original else source["source_row"]
                locator = build_source_locator(dataset, row, field=source["column"])
                refs.append({**source, "source_row": row, "source_locator": locator})
            rows.append(dict(entity=entity["name"], metric_key=key, value=str(value),
                             unit=entity["unit"], source_rows=refs))
    if "ar" in datasets and not spec.get("named_cells"):
        # The five regions' 1–2, 2–3, 3–4, 4–5 and 5+ year columns are disjoint.
        ds = datasets["ar"]
        refs, amount = [], Decimal(0)
        for entry in rows_by_alias["ar"]:
            if not str(entry.get("col_A_区域", "")).endswith("区域"):
                continue
            source = entry["source"]
            number = ds["transformation"]["source_row_numbers"][source["row_index"] - 1]
            for column in ("col_C_1至2年", "col_D_2至3年", "col_E_3至4年", "col_F_4至5年", "col_G_5年以上"):
                amount += numeric(entry[column])
                refs.append({**source, "source_row": number, "column": column,
                             "source_locator": build_source_locator(ds, number, field=column)})
        rows.append(dict(entity=spec["inputs"]["entities"][0]["name"], metric_key="ar_over_1y",
                         value=str(amount), unit=units["ar"], source_rows=refs))
    return {"columns": ["entity", "metric_key", {"name": "value", "type": "decimal"}, "unit"],
            "rows": rows, "metric_id": "statement_read", "diagnostics": []}


def prepare_reference(service, context, inputs, *, label):
    """Use the ordinary proposal/confirmation path on the isolated practice task."""
    from foundry.collection_metrics import _table_entities
    from foundry.finance_model import scoped_source_rows
    from foundry.sample_marker import read_marker
    from foundry.period_result import read_json
    task = service.task
    if (read_marker(task) or {}).get("kind") != "reference" or task.meta().get("period_result_id"):
        return inputs
    path = task.root / "sample_period" / "window.json"
    prior = read_json(path, {})
    write_json_atomic(path, dict(id=prior.get("id") or uuid.uuid4().hex, version=0, sample=True,
                                     task_id=task.id, period=task.meta()["period"], unit="万元",
                                     currency="CNY", as_of="2026-08-31",
                                     snapshot_ids=[r["id"] for r in service.analysis.published_datasets()]))
    if not current_window(task):
        return inputs
    from copy import deepcopy
    comparison = deepcopy(inputs)
    statement_context = context
    ar = next((d for d in service.analysis.published_datasets() if d["name"] == "07·AR账龄及减值"), None)
    if ar:
        statement_context = service.save_context({
            "name": "示例套表财务比较", "bindings": {**context["bindings"], "ar": ar["id"]},
            "scopes": {**context["scopes"], "ar": context["scopes"]["kpi"]},
        })
        group = comparison["entities"][0]["values"]
        for key, name, column in (("ar_gross", "期末余额", "col_B_1年以内_含1年"),
                                  ("ar_begin", "年初余额", "col_B_1年以内_含1年"),
                                  ("provision", "期末余额", "col_C_1至2年"),
                                  ("impairment", "本期计提信用减值", "col_C_1至2年")):
            group[key] = {"alias": "ar", "match": {"col_A_区域": name}, "column": column}
    revision = service._save_revision(statement_context, "statement_read",
                                      {"inputs": comparison, "question": "套表财务基数比较"})
    read = service.run_revision(revision)
    if read["execution_status"] != "succeeded":
        raise FoundryError(read["error"])
    entries = {}
    for index, row in enumerate(read["result"]["rows"]):
        entries.setdefault(row["entity"], {})[row["metric_key"]] = {
            "run_id": read["id"], "row": index, "column": "value"}
    main = inputs["entities"][0]["name"]
    proposal = service.finance_basis_propose({"items": entries.pop(main), "entities": entries}, by=label)
    service.finance_basis_confirm({"id": proposal["id"]}, by=label)
    cells = {alias: scoped_source_rows(service.analysis.read_dataset(sid), {})
             for alias, sid in context["bindings"].items()}
    entities = inputs["entities"] + _table_entities(inputs.get("entity_tables"), cells)
    return {"entities": [{**e, "values": {key: {"basis": key} if key in FIELDS else ref
                                           for key, ref in e["values"].items()}} for e in entities]}


def read_themes(analysis, revisions, runs):
    """Migrate the view of legacy records without invalidating immutable signed data."""
    def classify(rev):
        if rev.get("theme"):
            return rev
        kind = rev.get("operation")
        if kind == "scenario" and rev.get("finance_spec", {}).get("scenario_id"):
            sid = rev["finance_spec"]["scenario_id"]
            from foundry.analysis import _assert_id
            scenario = analysis._read(analysis.root / "finance/scenarios" / (_assert_id(sid) + ".json"))
            kind = scenario["kind"]
        return {**rev, "theme": theme_for(kind)}
    active = None
    if any(r.get("finance_basis_id") for r in runs):
        try:
            active = (confirmed_basis(analysis.task, required=False) or {}).get("id")
        except BasisRequired:
            pass
    return [classify(r) for r in revisions], [
        annotate(analysis.task, r if r.get("theme") else {**r, "theme": theme_for(
            (r.get("result") or {}).get("scenario_kind"))}, active) for r in runs]
