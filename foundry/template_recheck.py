"""Prove that template repairs cover the business records flagged at assignment."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date

from foundry.import_checks import DATES, DEPENDENCIES, KEYS, NUMBERS, number
from foundry.import_schema import OPTIONS

_DUPLICATES = {"重复合同编号": "合同编号", "同名项目": "项目"}
_STRUCTURE = {"缺少建议列", "缺少必填列", "金额单位混用", "未使用列", "示例行"}
_BUDGETS = {"经营预算", "收缴预算", "实际执行"}


def _valid(field, value):
    if value is None:
        return False
    if field in OPTIONS:
        return value in OPTIONS[field]
    if field in NUMBERS:
        return number(value) is not None
    if field in DATES:
        try:
            date.fromisoformat(str(value))
        except ValueError:
            return False
    return True


def _identity_fields(table, row, rule):
    fields = KEYS[table]
    if table == "旧欠费余额":
        fields = (*fields, "截至日")
    if table == "合同台账":
        if row.get("合同编号") and rule != "重复合同编号":
            fields = ("合同编号", "城市公司", "项目编号", "项目")
            if rule == "同名项目":
                fields = fields[:-1]
        elif rule == "同名项目" and row.get("项目编号"):
            fields = ("城市公司", "项目编号", "合同起始日", "合同到期日")
        elif (rule == "行未计入" and all(_valid(k, row.get(k)) for k in ("合同起始日", "合同到期日"))
              and row["合同起始日"] > row["合同到期日"]):
            fields = ("城市公司", "项目编号", "项目")
    # Do not require a malformed key to retain its old value after correction.
    return tuple(f for f in fields if _valid(f, row.get(f)))


def _key(row, fields):
    return tuple(str(row.get(f, "")) for f in fields)


def _required(old, row, rule):
    if rule in DEPENDENCIES:
        return DEPENDENCIES[rule]
    if rule in _DUPLICATES:
        return (_DUPLICATES[rule],)
    if rule.endswith("未归类"):
        return (rule.removesuffix("未归类"),)
    if rule == "缺少建议列":
        return tuple(f for f in ("合同编号", "计费方式", "续约状态") if f not in old["columns"])
    if rule == "行未计入":
        return tuple(f for f in old["columns"] if row.get(f) is not None and not _valid(f, row[f]))
    return ()


def _distinct(rows):
    # Removing identical copies is a valid duplicate repair. Distinct projects or
    # contracts that shared the offending value still have to be accounted for.
    return {tuple((k, str(v)) for k, v in sorted(row.items()) if not k.startswith("_")): row
            for row in rows}.values()


def repair_gap(task, rule, start, latest):
    from foundry.data_issues import _detail

    table = latest["source"]
    old = _detail(task, table, start["version"])
    new = _detail(task, table, latest["version"])
    if table in _BUDGETS and old.get("year") and old["year"] != new.get("year"):
        return "预算年度已变化，请复核原年度记录。"
    if rule == "示例行" and not old["rows"]:
        return "" if any(not r["_excluded"] for r in new["rows"]) else "请用有效业务数据替换示例行。"

    locations = {line for item in start["issues"] if item["rule"] == rule for line in item["rows"]}
    targets = defaultdict(dict)
    for row in old["rows"]:
        if rule not in _STRUCTURE and row["_row"] not in locations:
            continue
        fields = _identity_fields(table, row, rule)
        if not fields:
            return "原问题行没有可匹配的业务标识，无法核实是否已修正。"
        required = targets[fields].setdefault(_key(row, fields), set())
        required.update(_required(old, row, rule))
    if not targets:
        return "无法找到分派时的业务记录，请核对原表。"

    original = _distinct(old["rows"]) if rule in _DUPLICATES else old["rows"]
    for fields, requirements in targets.items():
        # Count all original rows sharing the affected key so a surviving sibling
        # cannot replace a removed bad row. Excel row numbers may change.
        needed = Counter(k for r in original if (k := _key(r, fields)) in requirements)
        available = Counter()
        for row in new["rows"]:
            k = _key(row, fields)
            if k not in requirements or row["_excluded"]:
                continue
            if all(_valid(field, row.get(field)) for field in requirements[k]):
                available[k] += 1
        if needed - available:
            return "分派时的问题行缺少对应的有效记录，请核对原业务标识和复核字段。"
    return ""
