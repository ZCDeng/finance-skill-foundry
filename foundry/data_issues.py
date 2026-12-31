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
from foundry.import_checks import check_workbook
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


def _write(task, source, version, issues, *, details=None, dataset_id=None, reconciliation=None):
    root = _root(task)
    record = {
        "source": source,
        "version": version,
        "dataset_id": dataset_id,
        "created_at": now_iso(),
        "issues": [_issue(source, item) for item in issues],
    }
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


def record_issues(task: Task, source: str, version: str, issues: list[dict]) -> dict:
    """Record a complete quality run, including an empty run that resolves older issues."""
    if not source or not version or not isinstance(issues, list):
        raise FoundryError("需要来源、运行版本和完整问题列表")
    return _write(task, source, version, issues)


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
                        reconciliation=reconciliation)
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


def _billing(task):
    from foundry.billing_detail import BillingDetailStore
    from foundry.finance_basis import current_window

    store = BillingDetailStore(task)
    latest = {}
    for meta in store.list():
        kind = meta["kind"]
        source = KIND_LABELS[kind]
        latest[kind] = meta["id"]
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
            if label in IMPACTS and not field["required"] and field["field"] not in store._mapping(meta):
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
        yield {"source": source, "version": meta["id"], "issues": issues}

    window = current_window(task, require_latest=False)
    for brief in store.runs():
        run = store.read_run(brief["id"])
        if not all(latest.get(k) == value["id"] for k, value in run["inputs"].items()):
            continue
        reference = run["result"]["figures"].get("reported", {}).get("collection_rate_current")
        if reference and (not window or run.get("period_result_id") == window["id"]):
            yield _rate_check(run, reference)
        quality = run["result"].get("quality", [])
        yield {
            "source": "收缴核对",
            "version": run["id"],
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
                for q in quality
            ],
        }


def _rate_check(run, reference):
    source = "本年收缴率核对"
    delta = reference.get("difference_points")
    issues = []
    if delta is None or Decimal(delta) != 0:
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
    return {"source": source, "version": run["id"], "issues": issues}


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
            records.setdefault(source, []).append({"source": source, "version": window["id"], "issues": issues})
    for versions in records.values():
        if versions[-1]["version"] == current["id"]:
            yield from versions


def _reconcile(task, details, window):
    from foundry.template_finance import actual_checks

    checks = actual_checks(task, details, window)
    if checks is None:
        return None
    return {
        "source": "实际执行核对", "version": _id(details["version"], window["id"]),
        "window_id": window["id"], "issues": [_issue("实际执行", item) for item in checks],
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


def _map_checks(task):
    from foundry.master_map import MasterMapStore

    # Each proposal/confirmation already has an immutable per-source summary.
    for record in MasterMapStore(task).versions()[-2:]:
        for row in record["summary"]["by_source"]:
            if row.get("out_of_scope"):
                continue
            issues = []
            if row.get("pending_count"):
                issues.append(_issue("项目对照表", {
                    "table": row["label"], "rule": "项目未对应", "key": row["source"],
                    "level": "影响结果", "count": row["pending_count"], "impact": "合同到收款",
                    "amount": row.get("unmatched_amount"), "link": "master-map",
                }))
            yield {"source": "项目对照表:" + row["source"], "version": record["id"], "issues": issues}


def _control_identity(control):
    """The same check has new dataset and control IDs next month."""
    from foundry.structure_templates import sheet_pattern

    def side(value):
        return (sheet_pattern(value["sheet"]), value["range"], value["scale"], value.get("sign"))

    left = (sorted((name, side(value)) for name, value in control["inputs"].items())
            if "inputs" in control else side(control["left"]))
    return _id(control["kind"], control["label"], control.get("formula"), control.get("params"),
               left, side(control["right"]), control.get("unit"))


def _control_checks(task):
    from foundry.finance_controls import PASS
    from foundry.finance_service import FinanceStore

    service = FinanceStore(task)
    runs = service._list("control_runs")
    if not runs:
        return
    by_control = defaultdict(list)
    for run in runs:
        for row in run["results"]:
            if row.get("state") == "confirmed":
                by_control[row["control_id"]].append((run["id"], row))
    seen = defaultdict(int)
    for head in service.finance_controls_list({})["controls"]:
        result = head.get("result")
        if not result or head["state"] != "confirmed":
            continue
        control = head["control"]
        identity = _control_identity(control)
        seen[identity] += 1
        source = f"勾稽控制:{identity}:{seen[identity]}"

        def record(version, value, blocking):
            # Retain the local decision key; cross-period matching uses the rule above.
            issues = [_issue("勾稽控制", {
                "table": "月结勾稽", "rule": value.get("label") or "勾稽不符", "key": head["id"],
                "level": "影响结果", "impact": "月结", "amount": value.get("difference"),
                "unit": control.get("unit") or "", "message": value.get("reason", ""), "link": "controls",
            })] if blocking else []
            return {"source": source, "version": version, "issues": issues}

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


def _history(task, role, allowed):
    history = defaultdict(list)
    for record in _records(task):
        if allowed is None or record.get("dataset_id") in allowed:
            history[record["source"]].append(record)
    if allowed is None and role in ("manager", "analyst"):
        for stream in (_calendar_checks(task), _billing(task), _map_checks(task), _control_checks(task),
                       _execution_checks(task, history.get("实际执行"))):
            for record in stream:
                history[record["source"]].append(record)
    return history


def list_issues(
    task: Task, *, role="manager", allowed=None, table=None, level=None, department=None, compare_period=None
) -> list[dict]:
    prior = {}
    previous_decisions = {}
    if compare_period:
        previous = comparison_tasks(task, role=role, allowed=allowed).get(compare_period)
        if not previous:
            raise FoundryError("未找到可对比的历史期间")
        prior = _history(previous, role, allowed)
        previous_decisions = _decisions(previous)
    history = _history(task, role, allowed)
    decisions = _decisions(task)
    period = task.meta().get("period")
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
        for key, issue in (old | current).items():
            if issue["private"] and role not in ("manager", "analyst"):
                continue
            state = "已消失" if key not in current else "仍存在" if key in old else "新出现"
            prior_row = old.get(key, {})
            previous_department = previous_decisions.get(prior_row.get("id"), {}).get("department")
            decision = decisions.get(issue["id"], {})
            # An acceptance belongs to the observation reviewed by the manager.
            # A different upload or calculation still needs its own review.
            if decision.get("reason_version", latest["version"]) != latest["version"]:
                decision = {k: v for k, v in decision.items() if not k.startswith("reason")}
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
            if not item.get("message"):
                item["message"] = {
                    "超期预收": "对应账期超过收款月份 12 个月，请核查实际收款日期、对应账期和预收约定。",
                    "未归类费项": "请按本企业口径确认物业费本体、增值服务和代收代缴的范围，再检查收缴率。",
                    "账单无对应房产": "请对照应收明细和房产主数据的房产编号，核查缺失、改号和重复编号。",
                }.get(item["rule"], "")
            if role not in ("manager", "analyst"):
                item.update(message="", rows=[], reason="", draft="")
            result.append(item)
    return result


def decide(task, issue_id, action, value, *, actor, user_id="", allowed=None):
    if action not in ("accept", "department", "draft"):
        raise FoundryError("不支持的问题操作")
    if action != "draft" and actor != "manager":
        raise FoundryError("仅经理可接受问题或指定负责部门")
    if not isinstance(value, str) or not value.strip() or len(value) > (80 if action == "department" else 1000):
        raise FoundryError("请填写接受原因、负责部门或说明，且不要超出长度限制")
    allowed_rows = list_issues(task, allowed=allowed)
    issue = next((r for r in allowed_rows if r["id"] == issue_id and r["change"] != "已消失"), None)
    if issue is None:
        raise FoundryError("未找到当前问题")
    if action == "accept" and issue.get("link"):
        raise FoundryError("请在对应的勾稽控制或项目对照表里处理")
    field = {"accept": "reason", "department": "department", "draft": "draft"}[action]
    with exclusive(task.lock_path, timeout=10):
        root = _root(task)
        root.mkdir(parents=True, exist_ok=True)
        decisions = _decisions(task)
        decision = decisions.setdefault(issue_id, {})
        if action == "accept":
            decision["reason_version"] = issue["version"]
        decision.update({field: value.strip(), field + "_by": user_id or actor, field + "_at": now_iso()})
        write_json_atomic(root / "decisions.json", decisions)
    return {**issue, **decision}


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
        resolved = issue["change"] == "已消失" and issue.get("previous_period") != issue.get("period")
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
                0 if resolved else issue["count"],
                None if resolved else issue["amount"],
                issue["unit"],
                "、".join(numbers),
                issue["impact"],
                issue.get("department"),
                issue["change"],
                "已消失" if issue["change"] == "已消失" else "已接受" if issue.get("reason") else "待处理",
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
