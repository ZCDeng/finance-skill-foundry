"""Read unchanged template and company workbooks into one checked set of source rows."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl.utils import get_column_letter

from foundry.analysis_data import MAX_COLUMNS, MAX_ROWS
from foundry.errors import FoundryError
from foundry.import_schema import (
    ADJUSTMENTS,
    IMPACTS,
    MONTHS,
    OPTIONS,
    REQUIREMENTS,
    TEMPLATE_OF,
    TEMPLATES,
    header_mapping,
    recognize_sheet,
    requirement_text,
)

NUMBERS = frozenset(
    (
        "单位成本",
        "预计回收率",
        "实际单位成本",
        "实际回收率",
        *MONTHS,
        "全年",
        "金额",
        "账期年份",
        "未收余额",
        "户数",
        "计费面积",
        "单价",
        "年化合同额",
        "空置率",
        "酬金比例",
        "税率",
        "本年确认收入",
        "本年账单（含税）",
        "本年实收",
        "应收账款余额",
    )
)
DATES = frozenset(("日期", "截至日", "合同起始日", "合同到期日"))
KEYS = {
    "催收成本与回收率": ("账龄档", "催收阶段"),
    "合同台账": ("城市公司", "项目", "合同起始日", "合同到期日"),
    "旧欠费余额": ("项目", "账期年份", "城市公司", "收费项目", "产权归属"),
    "调整明细": ("调整类型", "日期", "应收单号", "收款单号", "房产编号", "收费项目", "账期"),
    "经营预算": ("组织", "项目", "管理科目", "预算版本"),
    "收缴预算": ("城市公司", "项目", "业态", "指标"),
    "实际执行": ("组织", "项目", "管理科目"),
}


def number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    return result if result.is_finite() and result.adjusted() < 30 else None


MONEY = {"合同台账": "年化合同额", "旧欠费余额": "未收余额", "调整明细": "金额"}
DEPENDENCIES = {
    "年化合同额不符": ("计费面积", "单价", "年化合同额"),
    "应收余额偏低": ("本年账单（含税）", "本年实收", "应收账款余额"),
    "月度合计与全年不符": (*MONTHS, "全年"),
}


def template_coverage(details):
    """One observation per source row, even if it failed multiple business rules."""
    rows = details["rows"]
    field = MONEY.get(details["name"])
    valid_unit = details["unit"] in ("元", "万元") and not details["blocked"]
    excluded = [r for r in rows if r["_excluded"]]
    amounts = [number(r.get(field)) for r in excluded] if field and valid_unit else []
    known = [a for a in amounts if a is not None]
    eligible = {rule: sum(all(number(r.get(col)) is not None for col in fields) for r in rows)
                for rule, fields in DEPENDENCIES.items() if set(fields).intersection(details["columns"])}
    amount = str(sum(known, Decimal(0))) if known else None
    if not excluded and valid_unit and field in details["columns"]:
        amount = "0"
    return {"rows": len(rows), "excluded": len(excluded), "blocked": details["blocked"],
            "field": field, "unit": details["unit"] if valid_unit else None,
            "excluded_amount": amount,
            "unpriced": len(excluded) - len(known) if field else None, "eligible": eligible}


def _plain(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip() or None
    return value


def _missing(sheet, present):
    return [
        requirement_text(group)
        for group in REQUIREMENTS[sheet]
        if not any(all(name in present for name in alt) for alt in group)
    ]


def _identify(ws, overrides):
    best = None
    for i, row in enumerate(ws.iter_rows(max_row=min(ws.max_row, 20), values_only=True), 1):
        sheet = recognize_sheet(ws.title, row)
        if not sheet:
            continue
        mapping = header_mapping(sheet, row)
        if mapping and (best is None or len(mapping) > best[0]):
            best = (len(mapping), sheet, i, row)
    if not best:
        return None
    _, sheet, i, header = best
    return sheet, i, header, header_mapping(sheet, header, overrides.get(sheet))


def check_workbook(book, *, period: str | None, overrides: dict | None = None) -> dict:
    """Keep source coordinates alongside normalized names, including unmapped extra columns."""
    cover = book.worksheets[0]
    declared = cover["B3"].value if cover["A3"].value == "金额单位" else None
    year = cover["D3"].value if cover["C3"].value == "预算年度" else None
    year = str(year or period or "")[:4]
    results = {}
    for ws in book:
        if "封面" in ws.title or ws.title == "预填参考":
            continue
        if (ws.max_column or 0) > MAX_COLUMNS or (ws.max_row or 0) > MAX_ROWS + 1:
            raise FoundryError("工作表超过行数或列数限制")
        found = _identify(ws, overrides or {})
        if not found:
            continue
        sheet, index, header, mapping = found
        if sheet in results:
            raise FoundryError(f"有多个工作表对应「{sheet}」，请分别导入")
        units = set()
        if declared:
            units.add(str(declared))
        for cells in ws.iter_rows(max_row=index, values_only=True):
            for cell in cells:
                units.update(
                    re.findall(r"(?:金额单位|(?<!单价)单位)\s*[:：]\s*(万元|元)|[（(](万元|元)[)）]", str(cell))
                )
        normalized = {unit if isinstance(unit, str) else "".join(unit) for unit in units}
        unit = next(iter(normalized), "元")
        bad_unit = len(normalized) > 1 or unit not in ("万元", "元")
        results[sheet] = _check_sheet(ws, sheet, index, header, mapping, unit, bad_unit, year)
    return results


def _check_sheet(ws, sheet, index, header, mapping, unit, bad_unit, year):
    table = TEMPLATE_OF[sheet]
    impact = TEMPLATES[table][1]
    unused = {i: str(name) for i, name in enumerate(header) if name and i not in mapping.values()}
    issues, rows = [], []
    stats = {name: {"blank": 0, "zero": 0} for name in mapping}
    missing = _missing(sheet, mapping)
    projects, contracts = defaultdict(list), defaultdict(list)
    blocked = bool(missing or bad_unit)
    if sheet == "经营预算" and not re.fullmatch(r"20\d\d", year):
        missing.append("预算年度（填写说明页或任务期间）")
        blocked = True

    def report(rule, level, key, lines, message, amount=None):
        issues.append(
            {
                "rule": rule,
                "level": level,
                "key": str(key),
                "rows": lines,
                "table": sheet,
                "message": message,
                "impact": impact,
                "unit": unit,
                "amount": str(amount) if amount is not None else None,
                "private": sheet == "调整明细",
            }
        )

    for name in missing:
        report("缺少必填列", "不能计算", name, [index], f"请补充{name}")
    if bad_unit:
        report("金额单位混用", "不能计算", "unit", [index], "请对整份文件统一使用元或万元")
    if unused:
        report("未使用列", "提醒", "extra", [index], "未使用列：" + "、".join(unused.values()))
    if sheet == "合同台账":
        for field in ("合同编号", "计费方式", "续约状态"):
            if field not in mapping:
                report("缺少建议列", "提醒", field, [index], field + "：" + IMPACTS[field])

    for line, cells in enumerate(ws.iter_rows(min_row=index + 1, values_only=True), index + 1):
        first = next((str(v).strip() for v in cells if v is not None and str(v).strip()), "")
        if not first:
            continue
        if sheet == "合同台账" and (
            re.match(r"^(?:合\s*计|小计|总计)(?:[（(]|$)", first)
            or (len(first) > 25 and sum(v is not None for v in cells) == 1)
        ):
            continue
        if first.startswith("示例"):
            report("示例行", "提醒", first, [line], "示例行已排除，请在交付前删除")
            continue
        row = {field: _plain(cells[pos]) for field, pos in mapping.items()}
        key = (row.get("合同编号") if sheet == "合同台账" else None) or tuple(row.get(k) for k in KEYS[sheet])
        present = {field for field, value in row.items() if value is not None}
        invalid = _missing(sheet, present)
        if sheet == "调整明细" and row.get("调整类型") in ADJUSTMENTS:
            doc = "应收单号" if row["调整类型"] in ADJUSTMENTS[:4] else "收款单号"
            if not row.get(doc) and not all(row.get(k) for k in ("房产编号", "收费项目", "账期")):
                invalid.append(doc + "或房产编号＋收费项目＋账期")
        for field, value in row.items():
            if value is None:
                stats[field]["blank"] += 1
                continue
            if field in NUMBERS:
                parsed = number(value)
                if parsed is None:
                    invalid.append(field + "格式错误")
                elif parsed == 0:
                    stats[field]["zero"] += 1
            if field in DATES:
                try:
                    row[field] = date.fromisoformat(str(value).replace("/", "-")).isoformat()
                except ValueError:
                    invalid.append(field + "格式错误")
            if field in OPTIONS and value not in OPTIONS[field]:
                report(field + "未归类", "提醒", key, [line], f"原值「{str(value)[:80]}」需要确认分类")
                if field in ("调整类型", "指标", "预算版本"):
                    invalid.append(field + "未确认")
        if sheet == "合同台账":
            if row.get("合同编号"):
                contracts[str(row["合同编号"])].append(line)
            if row.get("项目"):
                projects[str(row["项目"])].append(line)
            if not invalid and row["合同到期日"] < row["合同起始日"]:
                invalid.append("合同到期日早于起始日")
            area, price, annual = (number(row.get(f)) for f in ("计费面积", "单价", "年化合同额"))
            if None not in (area, price, annual):
                # Allow for the supplied monthly price being rounded to four decimal places.
                scale = 10000 if unit == "万元" else 1
                expected = area * price * 12 / scale
                difference = abs(expected - annual)
                if difference > (abs(area) * Decimal("0.0006") + Decimal("0.01")) / scale:
                    report(
                        "年化合同额不符",
                        "影响结果",
                        key,
                        [line],
                        f"{ws.title}!{get_column_letter(mapping['年化合同额'] + 1)}{line} 填报 {annual:,f} {unit}，"
                        f"按计费面积 {area:,f} ㎡ × 月单价 {price:f} 元 × 12 "
                        f"复算为 {expected:,f} {unit}，填报额偏{'高' if annual > expected else '低'} {difference:,f} {unit}。"
                        "请核对计费面积、月单价、金额单位及是否另含其他收费项目。",
                        difference,
                    )
            billed, paid, balance = (
                number(row.get(f)) for f in ("本年账单（含税）", "本年实收", "应收账款余额")
            )
            if None not in (billed, paid, balance) and billed - paid > balance:
                report(
                    "应收余额偏低",
                    "提醒",
                    key,
                    [line],
                    "应收账款余额小于本年账单减本年实收",
                    billed - paid - balance,
                )
        if table == "T4":
            amounts = [number(row.get(m)) for m in MONTHS]
            annual = number(row.get("全年"))
            if (
                row.get("指标") != "收缴率目标"
                and annual is not None
                and None not in amounts
                and sum(amounts) != annual
            ):
                report(
                    "月度合计与全年不符",
                    "影响结果",
                    key,
                    [line],
                    "保留各月原值，请核对全年合计",
                    abs(sum(amounts) - annual),
                )
        if invalid and not blocked:
            amount = next(
                (
                    number(row.get(f))
                    for f in ("金额", "未收余额", "年化合同额", "全年")
                    if number(row.get(f)) is not None
                ),
                None,
            )
            report("行未计入", "影响结果", key, [line], "、".join(invalid), amount)
        rows.append(
            {
                **row,
                "_row": line,
                "_unit": unit,
                "_excluded": blocked or bool(invalid),
                "_unused": {f: _plain(cells[i]) for i, f in unused.items()},
            }
        )
    for groups, rule in ((projects, "同名项目"), (contracts, "重复合同编号")):
        for key, lines in groups.items():
            if len(lines) > 1:
                report(rule, "提醒", key, lines, "请核对是否分期或重复")
    return {
        "name": sheet,
        "source_sheet": ws.title,
        "template": table,
        "unit": unit,
        "year": year,
        "columns": {k: get_column_letter(v + 1) for k, v in mapping.items()},
        "unused": list(unused.values()),
        "stats": stats,
        "missing": missing,
        "blocked": blocked,
        "rows": rows,
        "issues": issues,
    }
