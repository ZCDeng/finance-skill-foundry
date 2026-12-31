"""Finance inputs derived from checked template rows. Check-only cells stay out of calculations."""

from __future__ import annotations

import csv
import tempfile
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from foundry.analysis import AnalysisStore
from foundry.finance_controls import PASS, compare_amounts
from foundry.finance_metrics import FLOW_SIGNS, _active_row, _states_its_side
from foundry.finance_model import (
    UNIT_FACTORS,
    normalize_finance_dataset,
    resolve_extra_fields,
)
from foundry.finance_requirements import METRIC_LABELS
from foundry.import_schema import CHECK_ONLY, MONTHS

CONTRACT_COLUMNS = {
    "contract_id": "合同编号",
    "project": "项目",
    "city": "城市公司",
    "start": "合同起始日",
    "end": "合同到期日",
    "area": "计费面积",
    "price": "单价",
    "annual_amount": "年化合同额",
    "vacancy_rate": "空置率",
    "fee_mode": "计费方式",
    "pricing_kind": "定价方式",
}
ACCOUNT_ALIASES = {label: key for key in FLOW_SIGNS for label in METRIC_LABELS[key]}


def management_account(value, aliases=ACCOUNT_ALIASES):
    name = str(value).strip()
    return aliases.get(name.lower(), name)


def publish_contracts(task, details, source):
    if details["blocked"] or not any(not row["_excluded"] for row in details["rows"]):
        return None
    names = [name for name in details["columns"] if name not in CHECK_ONLY]
    columns = {key: name for key, name in CONTRACT_COLUMNS.items() if name in names}
    if "annual_amount" in columns:
        columns["annual_amount_unit"] = details["unit"]
    with tempfile.TemporaryDirectory(dir=task.root) as folder:
        path = Path(folder) / "物业服务合同台账_已校验.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=[*names, "source_row", "source_locator"]
            )
            writer.writeheader()
            for row in details["rows"]:
                if not row["_excluded"]:
                    writer.writerow(
                        {
                            **{name: row.get(name) for name in names},
                            "source_row": row["_row"],
                            "source_locator": f"{details['source_sheet']}!{row['_row']}",
                        }
                    )
        return AnalysisStore(task).add_dataset(
            path,
            name=path.name,
            allow_duplicate=True,
            metadata={
                "kind": "contract_ledger",
                "template_version": details["version"],
                "source_dataset_id": source,
                "contract_columns": columns,
                "source_sheet": details["source_sheet"],
                "source_columns": details["columns"],
                "unit": details["unit"],
            },
        )["id"]


def _close_amounts(task, window):
    """Use only the attached close pack. Never sum overlapping snapshots of the same account."""
    store = AnalysisStore(task)
    totals = defaultdict(lambda: defaultdict(Decimal))
    by_project = defaultdict(lambda: defaultdict(Decimal))
    # One-sheet XLSX files can have both a raw table and its confirmed projection.
    sources = {
        sid: store._read(store.root / "datasets" / sid / "meta.json")
        for sid in window["snapshot_ids"]
    }
    originals = {
        source.get("metadata", {}).get("derived_from") for source in sources.values()
    }
    for sid, source in sources.items():
        if sid in originals or source.get("kind") == "workbook":
            continue
        dataset = store.read_dataset(sid)
        scope = {"period": window["period"], "currency": "CNY", "unit": window["unit"]}
        extras = resolve_extra_fields(dataset, {}, ["project", "项目", "项目名称"])
        result = normalize_finance_dataset(
            dataset, scope, policy={"target_unit": "元"}, extra_fields=extras
        )
        for fact in result["rows"]:
            if fact["scenario"].casefold() not in ("", "actual", "实际", "实际执行"):
                continue
            if (
                not _active_row(fact)
                or fact["line_type"] != "fact"
                or fact["posting_status"] != "posted"
            ):
                continue
            project = str(
                fact.get("project") or fact.get("项目") or fact.get("项目名称") or ""
            ).strip()
            account = management_account(fact["management_account"])
            amount = Decimal(fact["amount"])
            if _states_its_side(fact) and account in FLOW_SIGNS:
                amount = -Decimal(fact["signed_amount"]) * FLOW_SIGNS[account]
            totals[(fact["organization"], project, account)][sid] += amount
            if project:
                by_project[(fact["organization"], "", account)][sid] += amount
    # When no explicit organization total is supplied, compare to its project sum.
    for key, values in by_project.items():
        totals.setdefault(key, values)
    return totals


def actual_checks(task, details, window, *, passed=None):
    """Reconcile the current month only, at the declared organization/project/account grain."""
    if details["blocked"] or not details["rows"]:
        return None
    if not window or window["period"][:4] != details["year"]:
        return None
    month = MONTHS[int(window["period"][-2:]) - 1]
    groups = defaultdict(list)
    for row in details["rows"]:
        if not row["_excluded"] and row.get(month) is not None:
            groups[
                (
                    str(row["组织"]),
                    str(row.get("项目") or ""),
                    management_account(row["管理科目"]),
                )
            ].append(row)
    if not groups:
        return None
    actual = _close_amounts(task, window) if window["currency"] == "CNY" else {}
    issues = []
    for key, rows in groups.items():
        cell = f"{details['source_sheet']}!{details['columns'][month]}{rows[0]['_row']}"
        label = " · ".join(
            filter(None, (window["period"], *key[:2], str(rows[0]["管理科目"]), cell))
        )
        item = {
            "table": "实际执行",
            "key": key,
            "rows": [r["_row"] for r in rows],
            "unit": "元",
            "impact": "预实差异使用月结结果",
            "level": "提醒",
        }
        matches = actual.get(key, {})
        if len(matches) != 1:
            reason = "多个来源" if matches else "无对应明细"
            issues.append(
                {
                    **item,
                    "rule": "实际执行无法核对",
                    "message": f"{label}，月结{reason}，请核对范围和科目",
                }
            )
            continue
        amount = sum(Decimal(str(r[month])) * UNIT_FACTORS[r["_unit"]] for r in rows)
        close = next(iter(matches.values()))
        status, difference = compare_amounts(amount, close)
        if status == PASS:
            if passed is not None:
                passed[key] = len(rows)
        else:
            issues.append(
                {
                    **item,
                    "rule": "实际执行与月结不符",
                    "amount": format(difference.normalize(), "f"),
                    "message": f"{label}，实际执行 {amount:f} 元，月结 {close:f} 元。按月结结果分析。",
                }
            )
    return issues
