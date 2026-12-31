"""Immutable source imports, issue comparisons and manager decisions within a single task."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import tempfile
import time
import uuid
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from openpyxl import Workbook, load_workbook

from foundry.analysis import AnalysisStore
from foundry.analysis_data import MAX_SOURCE_BYTES, _open_xlsx_archive
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.import_checks import DEPENDENCIES, check_workbook, template_coverage
from foundry.import_schema import BUDGETS, IMPACTS, KIND_LABELS, MONTHS, check_sensitive_headers
from foundry.locking import exclusive
from foundry.task import Task, now_iso

LEVELS = ("不能计算", "影响结果", "提醒")


def _root(task):
    analysis = AnalysisStore(task)
    return analysis._inside(analysis.root / "data_issues")


def _read(path):
    if path.is_symlink():
        raise FoundryError("数据问题记录不允许使用符号链接")
    return json.loads(path.read_text(encoding="utf-8"))


def _id(*parts):
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str).encode()
    ).hexdigest()[:32]


def _issue(source, item):
    if item.get("level") not in LEVELS or not all(item.get(k) for k in ("table", "rule", "impact")):
        raise FoundryError("数据问题需提供级别、表名、规则和影响")
    lines = item.get("rows") or []
    if not isinstance(lines, list) or not all(isinstance(line, (int, str)) for line in lines):
        raise FoundryError("问题行号须为列表")
    amount = item.get("amount")
    key = str(item.get("key", ""))
    if not key:
        raise FoundryError("问题需要稳定行键")
    return {
        "id": _id(source, item["table"], item["rule"], key),
        "source": source,
        "table": item["table"],
        "rule": item["rule"],
        "level": item["level"],
        "rows": lines,
        "count": item.get("count", len(lines) or 1),
        "amount": str(amount) if amount is not None else None,
        "unit": item.get("unit", "元"),
        "impact": item["impact"],
        "message": item.get("message", ""),
        "private": bool(item.get("private", source.upper().startswith("W23"))),
        "link": item.get("link"),
    }


def _observations(source, issues):
    # A duplicated business key can itself be a data error. Keep every affected line.
    seen = Counter()
    for raw in issues:
        item = _issue(source, raw)
        key = item["id"]
        seen[key] += 1
        if seen[key] > 1:
            item["id"] = _id(key, seen[key])
        yield item


def _write(task, source, version, issues, *, details=None, dataset_id=None, reconciliation=None, coverage=None):
    root = _root(task)
    record = {
        "source": source,
        "version": version,
        "dataset_id": dataset_id,
        "created_at": now_iso(),
        "issues": list(_observations(source, issues)),
    }
    if coverage is not None:
        record["coverage"] = coverage
    if reconciliation is not None:
        record["reconciliation"] = reconciliation
    with exclusive(task.lock_path, timeout=10):
        root.mkdir(parents=True, exist_ok=True)
        path = root / (_id(source, version) + ".json")
        if path.exists():
            original = _read(path)
            if original["issues"] != record["issues"]:
                raise FoundryError("不能覆盖同一版本的问题清单")
            return original
        if details is not None:
            write_json_atomic(path.with_suffix(".rows"), details)
        record["seq"] = time.time_ns()
        write_json_atomic(path, record)
    return record


def record_issues(task: Task, source: str, version: str, issues: list[dict], *, coverage=None) -> dict:
    """Record a complete quality run, including an empty run that resolves older issues."""
    if not source or not version or not isinstance(issues, list):
        raise FoundryError("需要来源、运行版本和完整问题列表")
    return _write(task, source, version, issues, coverage=coverage)


def _records(task, source=None):
    records = [_read(path) for path in _root(task).glob("*.json") if re.fullmatch(r"[0-9a-f]{32}", path.stem)]
    return sorted((r for r in records if source is None or r["source"] == source), key=lambda r: r["seq"])


def template_version(task: Task, sheet: str) -> str | None:
    records = _records(task, sheet)
    return records[-1]["version"] if records else None


def _detail(task, sheet, version=None):
    version = version or template_version(task, sheet)
    if not version:
        return None
    path = _root(task) / (_id(sheet, version) + ".rows")
    if not path.is_file():
        raise FoundryError("未找到指定版本的导入记录")
    return _read(path)


def template_rows(task: Task, sheet: str, *, version: str | None = None) -> list[dict]:
    info = _detail(task, sheet, version)
    if not info:
        return []
    if info["blocked"]:
        raise FoundryError(f"{sheet}不能计算，请先检查{'、'.join(info['missing']) or '金额单位'}")
    return [{**row, "_version": info["version"]} for row in info["rows"] if not row["_excluded"]]


def budget_rows(task: Task, budget: str, *, version: str | None = None) -> list[dict]:
    if budget not in BUDGETS:
        raise FoundryError("请选择年初批复、年中调整或滚动预测")
    details = _detail(task, "经营预算", version)
    if not details:
        return []
    return list(_budget_long(details, budget))


def _budget_long(details, budget):
    from foundry.template_finance import management_account

    if details["blocked"]:
        raise FoundryError("经营预算不能计算，请检查必填字段、预算年度和单位")
    for row in details["rows"]:
        if row["_excluded"] or row["预算版本"] != budget:
            continue
        # A supplied annual total is not a thirteenth fact; annual-only amounts retain annual grain.
        months = [(f"{details['year']}-{i:02d}", m) for i, m in enumerate(MONTHS, 1) if row.get(m) is not None]
        for period, key in months or [(details["year"], "全年")]:
            yield {
                "organization": row["组织"],
                "project": row.get("项目"),
                "management_account": management_account(row["管理科目"]),
                "source_account": row["管理科目"],
                "period": period,
                "unit": row["_unit"],
                "currency": "CNY",
                "amount": row[key],
                "scenario": "forecast" if budget == "滚动预测" else "budget",
                "budget_version": budget,
                "source_locator": f"{details['source_sheet']}!{details['columns'][key]}{row['_row']}",
            }


def _publish_budgets(task, details, source):
    datasets = {}
    if details["blocked"]:
        return datasets
    with tempfile.TemporaryDirectory(dir=task.root) as folder:
        for budget in BUDGETS:
            rows = iter(_budget_long(details, budget))
            first = next(rows, None)
            if first is None:
                continue
            path = Path(folder) / f"经营预算_{budget}.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=first)
                writer.writeheader()
                writer.writerow(first)
                writer.writerows(rows)
            datasets[budget] = AnalysisStore(task).add_dataset(
                path,
                name=path.name,
                allow_duplicate=True,
                metadata={
                    "source_dataset_id": source,
                    "budget_version": budget,
                    "scenario": first["scenario"],
                    "template_version": details["version"],
                },
            )["id"]
    return datasets


def import_workbook(task: Task, path: Path, *, actor="manager", mapping=None) -> dict | None:
    """Called both by ordinary uploads and the dedicated form; the dataset store deduplicates bytes."""
    path = Path(path)
    if path.suffix.lower() != ".xlsx":
        return None
    if path.stat().st_size > MAX_SOURCE_BYTES:
        raise FoundryError("工作簿不能超过 32 MiB")
    check_sensitive_headers(path)
    try:
        with _open_xlsx_archive(path.read_bytes()):
            book = load_workbook(path, data_only=True, read_only=True)
            try:
                from foundry import collection_budget

                period = task.meta().get("period")
                sheets = check_workbook(book, period=period, overrides=mapping)
                year = next((s["year"] for s in sheets.values() if s.get("year")), str(period or "")[:4])
                suggestion = collection_budget.inspect(book, path.name, sheets, year, task=task)
            finally:
                book.close()
    except FoundryError:
        raise
    except Exception as exc:
        raise FoundryError("无法读取工作簿，请检查表头和文件格式") from exc
    if not sheets and not suggestion:
        return None
    store = AnalysisStore(task)
    dataset = store.add_dataset(path, name=path.name)
    version = uuid.uuid4().hex
    response = {"version": version, "dataset_id": dataset["id"], "sheets": [], "issues": [], "budgets": {}}
    response["collection_budget"] = collection_budget.register(task, suggestion, dataset["id"])
    for name, details in sheets.items():
        details.update(version=version, by=actor)
        reconciliation = None
        if name == "经营预算":
            response["budgets"] = details["budgets"] = _publish_budgets(task, details, dataset["id"])
        elif name == "合同台账":
            from foundry.template_finance import publish_contracts

            response["contract_dataset_id"] = details["contract_dataset_id"] = publish_contracts(task, details, dataset["id"])
        elif name == "实际执行":
            from foundry.finance_basis import current_window

            reconciliation = _reconcile(task, details, current_window(task, require_latest=False))
        issues = details.pop("issues")
        record = _write(task, name, version, issues, details=details, dataset_id=dataset["id"],
                        reconciliation=reconciliation, coverage=template_coverage(details))
        response["issues"].extend(record["issues"])
        if reconciliation:
            response["issues"].extend(reconciliation["issues"])
        info = {k: v for k, v in details.items() if k != "rows"}
        response["sheets"].append(
            {
                **info,
                "row_count": len(details["rows"]),
                "excluded_count": sum(r["_excluded"] for r in details["rows"]),
            }
        )
    return response


def _billing(task, *, detail_ids=None, run_ids=None):
    from foundry.billing_detail import BillingDetailStore
    from foundry.finance_basis import current_window

    store = BillingDetailStore(task)
    latest = {}
    for meta in store.list():
        if detail_ids is not None and meta["id"] not in detail_ids:
            continue
        kind = meta["kind"]
        source = KIND_LABELS[kind]
        latest[kind] = meta
        mapping = store._mapping(meta)
        issues = []

        def add(rule, level, key, message, rows, count=1):
            issues.append(
                _issue(
                    source,
                    {
                        "table": source,
                        "rule": rule,
                        "level": level,
                        "key": key,
                        "message": message,
                        "impact": "收缴率与账龄",
                        "rows": rows,
                        "count": count,
                        "private": True,
                    },
                )
            )

        for column in meta["missing"]:
            add("缺少必填列", "不能计算", column, f"缺少{column}，请确认列名或补充原表", [1])
        for field in meta["fields"]:
            label = field["label"]
            if label in IMPACTS and not field["required"] and field["field"] not in mapping:
                add("缺少建议列", "提醒", label, label + "：" + IMPACTS[label], [1])
        for index, file in enumerate(meta["files"], 1):
            if file.get("sample_count"):
                add(
                    "示例行",
                    "提醒",
                    index,
                    f"第 {index} 份文件中的示例行已排除",
                    file["sample_rows"],
                    file["sample_count"],
                )
        # Proposals/confirmations may change in place. Freeze just the column positions.
        yield {"source": source, "version": meta["id"], "issues": issues, "blocked": bool(meta["missing"]),
               "coverage": {"rows": meta["row_count"]},
               "recheck": {"detail": meta["id"], "columns": {k: meta["columns"].index(v) for k, v in mapping.items()}}}

    window = current_window(task, require_latest=False)
    for brief in store.runs():
        if run_ids is not None and brief["id"] not in run_ids:
            continue
        run = store.read_run(brief["id"])
        if not all(k in latest and latest[k]["id"] == value["id"] for k, value in run["inputs"].items()):
            continue
        stale = bool(window and run.get("period_result_id") != window["id"]) or any(
            store._mapping(latest[k]) != value.get("mapping") for k, value in run["inputs"].items()
        )
        reference = run["result"]["figures"].get("reported", {}).get("collection_rate_current")
        if not window or run.get("period_result_id") == window["id"]:
            yield {**_rate_check(run, reference), "stale": stale}
        quality = run["result"].get("quality")
        yield {
            "source": "收缴核对",
            "version": run["id"],
            "recheck": {"run": run["id"]},
            "stale": stale,
            "blocked": quality is None,
            "issues": [
                _issue(
                    "收缴核对",
                    {
                        "table": "收费明细",
                        "key": q["code"],
                        "rule": {
                            "void_bills": "作废单",
                            "red_letter_lines": "红字冲销",
                            "unreadable_bill_lines": "账单字段异常",
                            "unreadable_receipts": "收款字段异常",
                            "receipts_without_bill": "收款无对应账单",
                            "mixed_fee_bills": "账单含多种费项",
                            "bills_without_property": "账单无对应房产",
                            "repeated_properties": "房产编号重复",
                        }.get(q["code"], q["code"]),
                        "level": "影响结果",
                        "impact": "收缴率",
                        "private": True,
                        "amount": q.get("amount"),
                        "rows": q["lines"],
                        "count": q["rows"],
                    },
                )
                for q in quality or []
            ],
        }


def _rate_check(run, reference):
    source = "本年收缴率核对"
    delta = (reference or {}).get("difference_points")
    issues = []
    if reference and (delta is None or Decimal(delta) != 0):
        origin = " · ".join(filter(None, (reference.get("city"), reference.get("source")))) or "手动填报"
        actual = reference.get("computed")
        reported = Decimal(reference["reported"]) * 100
        text = f"{origin} 填报 {reported:.2f}%。"
        if actual is not None:
            text += f"明细为 {Decimal(actual) * 100:.2f}%，明细减填报为 {delta} 个百分点。"
        else:
            text += "本期无有效分母，不能按零收缴率处理。"
        issues.append(_issue(source, {
            "table": "收费明细", "rule": "本年收缴率不符" if actual is not None else "本年收缴率无法核对",
            "key": "collection_rate_current", "count": 1, "private": True,
            "level": "影响结果", "impact": "收缴率与回款分析", "amount": delta, "unit": "个百分点",
            "message": f'截至 {run["params"]["as_of"]}，{text}请核对城市范围、纳入费项、减免、预收跨期及关联方口径。',
        }))
    return {"source": source, "version": run["id"], "issues": issues, "blocked": delta is None,
            "recheck": {"run": run["id"]}}


def _calendar_checks(task):
    from foundry.finance_basis import current_window
    from foundry.period_quality import date_notice, read_checks
    from foundry.period_result import PeriodResultStore

    current = current_window(task, require_latest=False)
    if not current or current.get("sample"):
        return
    windows = [current]
    if current.get("previous_id") and current["task_id"] == task.id:
        windows.insert(0, PeriodResultStore(task.store.var_root).get(current["previous_id"]))
    # A sheet still needs to be present in the new pack to prove a correction.
    records = {}
    for window in windows:
        checks = read_checks(task, window)
        names = Counter(c["sheet"] for c in checks)
        occurrences = Counter()
        for check in checks:
            sheet = check["sheet"]
            pair = (sheet, check["file"])
            occurrences[pair] += 1
            key = [sheet] if names[sheet] == 1 else [*pair, occurrences[pair]]
            source = "套表日期:" + _id(key)
            issues = []
            if check["count"]:
                issues.append(_issue(source, {
                    "table": sheet, "rule": "无效日期", "key": "calendar", "level": "影响结果",
                    "message": check["file"] + " · " + date_notice(check),
                    "rows": check["cells"], "count": check["count"], "private": True,
                    "impact": "期间归属、账龄和跨月表结构复用",
                }))
            records.setdefault(source, []).append({
                "source": source, "version": window["id"], "issues": issues,
                "dated_cells": check.get("dated_cells"), "blocked": check.get("dated_cells") == 0,
                "valid_positions": check.get("valid_positions"), "invalid_positions": check.get("invalid_positions"),
            })
    for versions in records.values():
        if versions[-1]["version"] == current["id"]:
            yield from versions


def _reconcile(task, details, window):
    from foundry.template_finance import actual_checks

    passed = {}
    checks = actual_checks(task, details, window, passed=passed)
    if checks is None:
        return None
    recheck = {}
    for item in checks:
        identifier = _id(window["period"], item["key"])
        recheck.setdefault(item["rule"], {})[identifier] = len(item["rows"])
    return {
        "recheck": recheck,
        "passed": {_id(window["period"], key): count for key, count in passed.items()},
        "source": "实际执行核对", "version": _id(details["version"], window["id"]),
        "window_id": window["id"], "issues": list(_observations("实际执行", checks)),
    }


def _execution_checks(task, versions):
    """Keep template checks frozen. Pair the latest T4 with a revised close on read."""
    from foundry.finance_basis import current_window
    from foundry.period_result import PeriodResultStore

    if not versions:
        return
    latest = versions[-1]
    window = current_window(task, require_latest=False)
    if not window:
        return
    saved = latest.get("reconciliation")
    if saved and saved["window_id"] == window["id"]:
        if len(versions) > 1 and versions[-2].get("reconciliation"):
            yield versions[-2]["reconciliation"]
        yield saved
        return
    details = _detail(task, "实际执行", latest["version"])
    current = _reconcile(task, details, window)
    if not current:
        return
    if saved and window.get("previous_id"):
        if saved["window_id"] == window["previous_id"]:
            yield saved
        elif task.meta().get("kind") == "monthly":
            previous = PeriodResultStore(task.store.var_root).get(window["previous_id"])
            if previous["task_id"] == task.id:
                prior = _reconcile(task, details, previous)
                if prior:
                    yield prior
    yield current


def _map_checks(task, *, allowed=None, detail_ids=None):
    from foundry.master_map import MasterMapStore

    # Each proposal/confirmation already has an immutable per-source summary.
    for record in MasterMapStore(task).versions()[-2:]:
        for row in record["summary"]["by_source"]:
            if row.get("out_of_scope"):
                continue
            if allowed is not None and row.get("dataset_id") and row["dataset_id"] not in allowed:
                continue
            if detail_ids is not None and row.get("detail_id") and row["detail_id"] not in detail_ids:
                continue
            issues = []
            if row.get("pending_count"):
                issues.append(_issue("项目对照表", {
                    "table": row["label"], "rule": "项目未对应", "key": row["source"],
                    "level": "影响结果", "count": row["pending_count"], "impact": "合同到收款",
                    "amount": row.get("unmatched_amount"), "link": "master-map",
                }))
            yield {"source": "项目对照表:" + row["source"], "version": record["id"], "issues": issues,
                   "recheck": {"map": record["content_hash"]}}


def _control_identity(control, *, workbooks=None):
    """Group by period pattern, but recheck exact workbooks and sheets within a task."""
    from foundry.structure_templates import sheet_pattern

    def side(value):
        if workbooks is not None:
            dataset = value["dataset_id"]
            return (workbooks.get(dataset) or dataset, value["sheet"], value["range"], value["scale"], value.get("sign"))
        return (sheet_pattern(value["sheet"]), value["range"], value["scale"], value.get("sign"))

    left = (sorted((name, side(value)) for name, value in control["inputs"].items())
            if "inputs" in control else side(control["left"]))
    return _id(control["kind"], control["label"], control.get("formula"), control.get("params"),
               left, side(control["right"]), control.get("unit"))


def _control_checks(task, *, allowed=None):
    from foundry.control_recheck import assigned_sources
    from foundry.finance_controls import PASS
    from foundry.finance_service import FinanceStore

    service = FinanceStore(task, snapshot_ids=allowed)
    runs = service._list("control_runs")
    if not runs:
        return
    by_control = defaultdict(list)
    for run in runs:
        for row in run["results"]:
            if row.get("state") == "confirmed":
                by_control[row["control_id"]].append((run["id"], row))
    # Same-name reuploads replace a workbook in finance_controls.superseded_snapshots.
    datasets = service.analysis.published_datasets()
    workbooks = {d["id"]: (d.get("name") or "").strip() for d in datasets}
    assigned = assigned_sources(task)
    reserved = {source for sources in assigned.values() for source in sources}
    seen = defaultdict(int)
    for head in service.finance_controls_list({}, datasets=datasets)["controls"]:
        result = head.get("result")
        if not result or head["state"] != "confirmed":
            continue
        control = head["control"]
        identity = _control_identity(control)
        scope = _control_identity(control, workbooks=workbooks)
        if assigned.get(scope):
            source = assigned[scope].popleft()
        else:
            while True:
                seen[identity] += 1
                source = f"勾稽控制:{identity}:{seen[identity]}"
                if source not in reserved:
                    break

        def record(version, value, blocking):
            # Retain the local decision key; cross-period matching uses the rule above.
            issues = [_issue("勾稽控制", {
                "table": "月结勾稽", "rule": value.get("label") or "勾稽不符", "key": head["id"],
                "level": "影响结果", "impact": "月结", "amount": value.get("difference"),
                "unit": control.get("unit") or "", "message": value.get("reason", ""), "link": "controls",
            })] if blocking else []
            return {"source": source, "version": version, "issues": issues, "blocked": value["status"] != PASS,
                    "recheck": {"control": head["id"], "scope": scope}}

        history = by_control[head["id"]]
        blocking = (head.get("issue") or {}).get("blocking")
        # A reviewed disposition can resolve the last break without another calculation.
        if history and not blocking and history[-1][1]["status"] != PASS:
            yield record(history[-1][0], history[-1][1], True)
        elif len(history) >= 2:
            previous, value = history[-2]
            yield record(previous, value, value["status"] != PASS)
        yield record(result["run_id"], result, blocking)


def _decisions(task):
    path = _root(task) / "decisions.json"
    return _read(path) if path.is_file() else {}


def comparison_tasks(task, *, role="manager", allowed=None):
    """Only ordinary monthly tasks with full workspace access may compare across tasks."""
    from foundry.sample_marker import is_sample

    if allowed is not None or role not in ("manager", "analyst"):
        return {}
    meta = task.meta()
    period = meta.get("period")
    if meta.get("kind") != "monthly" or not period or is_sample(task):
        return {}
    previous = {}
    for other in task.store.list():
        row = other.meta()
        month = row.get("period")
        if row.get("kind") == "monthly" and month and month < period and not is_sample(other):
            previous[month] = other
    return previous


def remediation_cases(task):
    path = _root(task) / "remediation.json"
    return _read(path) if path.exists() else {}


def assignments_for(task):
    assigned = {}
    for case in remediation_cases(task).values():
        if case["events"] and case["events"][-1]["action"] != "close":
            d = case["definition"]
            assigned[d["source"], d["table"], d["rule"]] = case["events"]
    return assigned


def evidence_gap(record, rule):
    if not record:
        return "本期没有该来源的检查记录，请补齐资料并重新检查。"
    if record.get("stale"):
        return "收费明细或计算口径已更新，请重新运行收费数据质量检查。"
    coverage = record.get("coverage", {})
    if record["source"] == "W23":
        if rule == "总账核对差异" and not coverage.get("ledger"):
            return "本次未提供总账核对数据。"
        if rule == "账单被改动" and not coverage.get("previous"):
            return "本次缺少上版应收明细，无法复核账龄改动。"
    if record.get("dated_cells") == 0:
        return "本版已无可核对日期，请核实是否删掉了日期列。"
    if record.get("blocked") or coverage.get("blocked"):
        return "本次检查缺少可比结果，请先补齐资料或完成原核对。"
    if coverage.get("rows") == 0:
        return "本次没有可检查的业务行，空表不能证明已修正。"
    if rule in DEPENDENCIES and "eligible" in coverage and not coverage["eligible"].get(rule):
        return "缺少复算所需的有效字段，请补齐后重新导入。"
    if rule == "实际执行与月结不符" and any(i["rule"] == "实际执行无法核对" for i in record["issues"]):
        return "本版仍有实际执行无法核对，请先核实科目和范围。"
    return ""


def _history(task, role, allowed, *, selection=None):
    # A selected review is resolved on the server for a manager/analyst. It can
    # consult task checks, but never broadens the set of readable datasets.
    if selection and (allowed is None or role not in ("manager", "analyst")
                      or selection[0] not in ("issue", "governance")
                      or not re.fullmatch("[0-9a-f]{32}", selection[1])):
        raise FoundryError("请重新选择问题或整改组。")
    task_checks = role in ("manager", "analyst") and (allowed is None or selection is not None)
    history = defaultdict(list)
    for record in _records(task):
        dataset = record.get("dataset_id")
        if allowed is None or dataset in allowed or (task_checks and not dataset):
            history[record["source"]].append(record)
        elif selection:
            # Never substitute an earlier visible version for the latest one.
            history.pop(record["source"], None)
    if task_checks:
        detail_ids = run_ids = None
        if selection:
            from foundry.context import web_period
            from foundry.period_view import billing_state

            if window := web_period(task):
                if not set(window["snapshot_ids"]) <= allowed:
                    raise FoundryError("当前会话不能核对所选资料。")
                billing = billing_state(task, window)
                detail_ids = {row["id"] for row in billing["details"]}
                run_ids = {row["id"] for row in billing["runs"]}
                if history.get("W23"):
                    from foundry.collection_toolkit import _saved_run

                    try:
                        run = _saved_run(task, "quality", history["W23"][-1]["version"])
                    except FoundryError:
                        run = {}
                    if (run.get("period_result_id") != window["id"] or not run.get("detail_ids")
                            or not set(run["detail_ids"].values()) <= detail_ids):
                        history.pop("W23")
        for stream in (_calendar_checks(task), _billing(task, detail_ids=detail_ids, run_ids=run_ids),
                       _map_checks(task, allowed=allowed, detail_ids=detail_ids), _control_checks(task, allowed=allowed),
                       _execution_checks(task, history.get("实际执行"))):
            for record in stream:
                history[record["source"]].append(record)
    if selection:
        kind, target = selection
        case = remediation_cases(task).get(target) if kind == "governance" else None
        for source, versions in list(history.items()):
            if case and source == case["definition"]["source"]:
                continue
            if not any((item["id"] if kind == "issue" else _id(source, item["table"], item["rule"])) == target
                       for version in versions for item in version["issues"]):
                del history[source]
    if "W23" in history:
        from foundry.billing_quality import inputs
        latest = history["W23"][-1]
        proof = latest.get("coverage", {})
        if proof.get("facts"):
            try:
                actual = inputs(task, {"as_of": proof["as_of"]})[-1]
            except FoundryError:
                actual = None
            if actual != proof["facts"]:
                latest["stale"] = True
    return history


def current_decision(decision, version):
    # Responsibility persists, but an explanation only covers the reviewed observation.
    return {k: v for k, v in decision.items()
            if not any(k.startswith(field) and decision.get(field + "_version", version) != version
                       for field in ("reason", "draft"))}


def list_issues(
    task: Task, *, role="manager", allowed=None, table=None, level=None, department=None, compare_period=None
) -> list[dict]:
    return query(task, role=role, allowed=allowed, table=table, level=level, department=department,
                 compare_period=compare_period)[0]


def query(task, *, role, allowed=None, **filters):
    """Keep the result and its coverage on exactly the same role-filtered observation."""
    history = _history(task, role, allowed)
    return _list_issues(task, history, role=role, allowed=allowed, **filters), history


def _list_issues(task, history, *, role, allowed, table=None, level=None, department=None,
                 compare_period=None, selected_review=False):
    prior = {}
    previous_decisions = {}
    if compare_period:
        previous = comparison_tasks(task, role=role, allowed=allowed).get(compare_period)
        if not previous:
            raise FoundryError("未找到可对比的历史期间")
        prior = _history(previous, role, allowed)
        previous_decisions = _decisions(previous)
    decisions = _decisions(task)
    assignments = {}
    review = (allowed is None or selected_review) and role in ("manager", "analyst")
    if review:
        assignments = assignments_for(task)
    meta = task.meta()
    period = meta.get("period")
    result = []
    # No observation for a source this month is not evidence that its issues were resolved.
    for source, versions in history.items():
        latest = versions[-1]
        earlier = prior.get(source, []) if compare_period else versions[:-1]
        baseline = earlier[-1] if earlier else None

        def keyed(record):
            return {source if source.startswith("勾稽控制:") else i["id"]: i for i in record["issues"]}

        old = keyed(baseline) if baseline else {}
        current = keyed(latest)
        present = {(i["table"], i["rule"]) for i in current.values()}
        gaps = {}
        for key, issue in (old | current).items():
            if issue["private"] and role not in ("manager", "analyst"):
                continue
            state = "已消失" if key not in current else "仍存在" if key in old else "新出现"
            gap = evidence_gap(latest, issue["rule"]) if state == "已消失" or latest.get("stale") else ""
            if (state == "已消失" and not compare_period and not gap and source.startswith("套表日期:")
                    and baseline.get("invalid_positions")):
                from foundry.period_quality import date_repair_gap
                gap = date_repair_gap(baseline["invalid_positions"], latest.get("valid_positions"))
            events = assignments.get((source, issue["table"], issue["rule"]))
            pair = issue["table"], issue["rule"]
            if state == "已消失" and events and not gap and pair not in present:
                from foundry.governance import assignment_gap

                if pair not in gaps:
                    gaps[pair] = assignment_gap(task, versions, issue["rule"], events)
                gap = gaps[pair]
            if gap:
                state = "需重查"
            prior_row = old.get(key, {})
            previous_department = previous_decisions.get(prior_row.get("id"), {}).get("department")
            decision = decisions.get(issue["id"], {})
            assignment = events[-1]["department"] if events else None
            observation = _id(task.id, meta.get("period_result_id"), issue["id"], latest["version"], events)
            revision = _id(observation, decision)
            decision = current_decision(decision, latest["version"])
            if assignment and not decision.get("department"):
                decision["department"] = assignment
            if compare_period and key not in current:
                decision = {"department": previous_department}
            if table and table != issue["table"] or level and level != issue["level"]:
                continue
            if department and department != decision.get("department"):
                continue
            item = {**issue, "change": state, "version": latest["version"], "period": period,
                    "previous_period": compare_period or (period if baseline else None),
                    "previous_version": baseline["version"] if baseline else None,
                    "previous_count": prior_row.get("count"), "previous_amount": prior_row.get("amount"),
                    "previous_unit": prior_row.get("unit"), "previous_department": previous_department,
                    **decision}
            if review:
                item["observation"] = observation
                item["revision"] = revision
                if assignment:
                    item["assigned_department"] = assignment
            if gap:
                item.update(message=gap, amount=None, rows=[], reason="", draft="")
            if not item.get("message"):
                item["message"] = {
                    "超期预收": "对应账期超过收款月份 12 个月，请核查实际收款日期、对应账期和预收约定。",
                    "未归类费项": "请按本企业口径确认物业费本体、增值服务和代收代缴的范围，再检查收缴率。",
                    "账单无对应房产": "请对照应收明细和房产主数据的房产编号，核查缺失、改号和重复编号。",
                }.get(item["rule"], "")
            if role not in ("manager", "analyst"):
                item = {k: v for k, v in item.items() if not k.startswith(("reason_", "draft_", "department_"))}
                item.update(message="", rows=[], reason="", draft="")
            result.append(item)
    return result


class ReviewConflict(FoundryError):
    """The issue or its review changed since the caller read it."""


def decide(task, issue_id, action, value, *, actor, user_id="", allowed=None,
           expected_version=None, expected_revision=None, from_web=False, selected_review=False):
    if action not in ("accept", "department", "draft"):
        raise FoundryError("不支持的问题操作")
    if action != "draft" and actor != "manager":
        raise FoundryError("仅经理可接受问题或指定负责部门")
    if not isinstance(value, str) or not value.strip() or len(value) > (80 if action == "department" else 1000):
        raise FoundryError("请填写接受原因、负责部门或说明，且不要超出长度限制")
    field = {"accept": "reason", "department": "department", "draft": "draft"}[action]
    with exclusive(task.lock_path, timeout=10):
        if task.lifecycle_status() != "active":
            raise ReviewConflict("任务已归档或移入回收站")
        if selected_review:
            if action != "draft" or not expected_revision or allowed is None:
                raise ReviewConflict("请重新选择要起草说明的问题")
            history = _history(task, "analyst", allowed, selection=("issue", issue_id))
            allowed_rows = _list_issues(task, history, role="analyst", allowed=allowed, selected_review=True)
        else:
            allowed_rows = list_issues(task, allowed=allowed)
        issue = next((r for r in allowed_rows if r["id"] == issue_id and r["change"] not in ("已消失", "需重查")), None)
        if ((expected_version is not None and (not issue or expected_version != issue["version"]))
                or (expected_revision is not None and (not issue or expected_revision != issue.get("revision")))):
            raise ReviewConflict("资料或处理记录已更新，请刷新后复核")
        if issue is None:
            raise FoundryError("未找到当前问题")
        # Old clients can still make a first observation. They must refresh before replacing a decision.
        if from_web and (not expected_version or not expected_revision) and (
                issue["previous_version"] or issue.get("assigned_department")
                or issue.get("revision") != _id(issue.get("observation"), {})):
            raise ReviewConflict("请刷新后核对最新资料和处理记录")
        if action == "accept" and issue.get("link"):
            raise FoundryError("请在对应的勾稽控制或项目对照表里处理")
        root = _root(task)
        root.mkdir(parents=True, exist_ok=True)
        decisions = _decisions(task)
        decision = decisions.setdefault(issue_id, {})
        if action in ("accept", "draft"):
            decision[field + "_version"] = issue["version"]
        decision.update({field: value.strip(), field + "_by": user_id or actor, field + "_at": now_iso()})
        write_json_atomic(root / "decisions.json", decisions)
        if "observation" in issue:
            issue["revision"] = _id(issue["observation"], decision)
    return {**issue, **current_decision(decision, issue["version"])}


def export_issues(issues):
    """No raw keys, source values, filenames or free-form notes leave the workspace."""
    book = Workbook()
    sheet = book.active
    sheet.title = "数据问题"
    sheet.append(
        ["来源表", "规则", "级别", "处数", "金额", "单位", "所在行", "影响分析", "负责部门", "版本对比", "处理",
         "当前期间", "对比期间", "上次处数", "上次金额", "上次单位", "上次负责部门"]
    )
    for issue in issues:
        resolved = issue["change"] == "已消失"
        unchecked = issue["change"] == "需重查"
        numbers = []
        for row in issue["rows"]:
            if issue["rule"] == "无效日期" and re.fullmatch(r"[A-Z]{1,3}[0-9]+", str(row)):
                numbers.append(str(row))
                continue
            match = re.search(r"(\d+)\s*行?$", str(row))
            if match:
                numbers.append(match.group(1))
        sheet.append(
            [
                issue["table"],
                issue["rule"],
                issue["level"],
                None if unchecked else 0 if resolved else issue["count"],
                None if resolved or unchecked else issue["amount"],
                issue["unit"],
                "、".join(numbers),
                issue["impact"],
                issue.get("department"),
                issue["change"],
                issue["change"] if resolved or unchecked else "已接受" if issue.get("reason") else "待处理",
                issue.get("period"), issue.get("previous_period"), issue.get("previous_count"),
                issue.get("previous_amount"), issue.get("previous_unit"), issue.get("previous_department"),
            ]
        )
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    from foundry.data_templates import _style

    _style(sheet, 1, [24, 28, 15, 10, 18, 10, 28, 35, 18, 14, 15, 14, 14, 12, 18, 12, 18])
    sheet.auto_filter.ref = sheet.dimensions
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()


def budget_state(task):
    latest = _detail(task, "经营预算")
    choices = latest.get("budgets", {}) if latest else {}
    path = _root(task) / "budget-selection.json"
    decision = _read(path) if path.is_file() else None
    if decision and decision["dataset_id"] != choices.get(decision["budget"]):
        decision = None
    return {"datasets": choices, "selection": decision}


def selected_budget(task, allowed=None):
    """Expose only the current, readable snapshot, never the selecting user's identity."""
    if not (_root(task) / "budget-selection.json").is_file():
        return None
    selection = budget_state(task)["selection"]
    if not selection or (allowed is not None and selection["dataset_id"] not in allowed):
        return None
    return {key: selection[key] for key in ("budget", "dataset_id")}


def select_budget(task, budget, *, actor, user_id):
    if actor != "manager":
        raise FoundryError("只有经理可选择比较预算")
    with exclusive(task.lock_path, timeout=10):
        choices = budget_state(task)["datasets"]
        if budget not in BUDGETS[:2] or budget not in choices:
            raise FoundryError("请选择已导入的年初批复或年中调整预算")
        decision = {"budget": budget, "dataset_id": choices[budget], "by": user_id, "at": now_iso()}
        write_json_atomic(_root(task) / "budget-selection.json", decision)
    return decision


def prefill(task, *, allowed_cities=None):
    """Read confirmed project codes only, scoped to this task and any narrower membership."""
    from foundry.billing_detail import BillingDetailStore
    from foundry.master_map import MasterMapStore

    cities, projects = BillingDetailStore(task).confirmed_cities(), set()
    store = MasterMapStore(task)
    latest = store.state().get("confirmed_version") if store.root.exists() else None
    if latest:
        for item in store.state({"version_id": latest["id"]})["standard_projects"]:
            city = item.get("city")
            if allowed_cities is not None and city not in allowed_cities:
                continue
            projects.add((item["code"], item["name"]))
            if city:
                cities.add(city)
    for sheet in ("合同台账", "旧欠费余额", "收缴预算"):
        details = _detail(task, sheet)
        if details:
            cities.update(
                str(row["城市公司"]) for row in details["rows"] if not row["_excluded"] and row.get("城市公司")
            )
    if allowed_cities is not None:
        cities.intersection_update(allowed_cities)
    return {"cities": sorted(cities), "projects": sorted(projects)}
