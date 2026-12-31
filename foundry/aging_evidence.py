"""Resolve an aging selection against the current authorized monthly base."""

from __future__ import annotations

import re

from foundry.errors import FoundryError
from foundry.finance_basis import current_window
from foundry.owner_aging import OwnerAging
from foundry.period_view import billing_inputs

_FILTERS = {"city", "project", "property_type", "space_status", "fee_item", "bucket"}
_GROUPS = {"owner": "小业主", "related": "关联方", "institution": "机构客户"}


def _label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 80 or not value.isprintable():
        raise FoundryError("请核对账龄汇总范围")
    if re.search(r"\d{10,}", value):
        raise FoundryError("账龄引用不能包含个人标识")
    return value


def resolve(task, ref, *, period_result_id=None):
    group, level = ref.get("group"), ref.get("level")
    filters = ref.get("filters")
    if (
        group not in _GROUPS
        or level not in ("city", "project")
        or not isinstance(filters, dict)
        or filters.keys() - _FILTERS
    ):
        raise FoundryError("只支持城市公司和项目账龄汇总")
    filters = {k: _label(v) for k, v in filters.items() if v != ""}
    window = current_window(task)
    if not window or window["task_id"] != task.id or period_result_id != window["id"]:
        raise FoundryError("账龄底表与期间不一致")
    aging = OwnerAging(task, window=window)
    meta = aging.base()
    source = billing_inputs(task, window)
    current_ids = {row["kind"]: row["id"] for row in source["details"] if row.get("confirmation")}
    if (
        ref.get("agingId") != meta["id"]
        or (source["caliber"].get("confirmed") or {}).get("version") != meta["caliber_version"]
        or any(current_ids.get(k) != value for k, value in meta["detail_ids"].items())
    ):
        raise FoundryError("底表、收费明细或口径已更新，请核对最新账龄")
    # Use the same filter and stable order as the page, with no household or bill rows.
    report = aging.run({"group": group, "level": level, **filters}, role="assistant")
    if report["id"] != meta["id"]:
        raise FoundryError("账龄底表已更新，请重新选择")
    evidence = {
        "agingId": meta["id"],
        "group": group,
        "level": level,
        "filters": filters,
        "asOf": report["as_of"],
        "unit": report["unit"],
        "caliberVersion": report["caliber_version"],
        "basisId": report["finance_basis_id"],
        "scheme": report["scheme"],
    }
    label = f"{_GROUPS[group]}账龄 · {report['as_of']}"
    index = ref.get("row")
    if index is None:
        evidence.update(summary=report["summary"], buckets=report["buckets"])
        label += " · 筛选合计" if filters else " · 合计"
    else:
        if type(index) is not int or not 0 <= index < len(report["rows"]):
            raise FoundryError("账龄结果行已变化，请重选")
        row = report["rows"][index]
        names = [_label(row[key]) for key in ("city", "project") if row.get(key)]
        label += " · " + (" / ".join(names) or f"第 {index + 1} 行")
        evidence.update(
            row=index,
            scope=names,
            summary={
                key: row[key] for key in ("balance", "households", "average", "over_3y_ratio", "opening")
            },
        )
    return {
        "label": label,
        "evidence": evidence,
        "warnings": [] if report["rows"] else ["本次筛选没有正余额记录，不能据此判定无欠费异常"],
    }
