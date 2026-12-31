"""Calendar and city collection checks over a single immutable monthly result."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
import re

from openpyxl.utils import get_column_letter

_DATE = re.compile(
    r"(?<![0-9A-Za-z_-])(?:([12][0-9]{3})([-/])([0-9]{1,2})\2([0-9]{1,2})(?![0-9A-Za-z_-])"
    r"|([12][0-9]{3})年([0-9]{1,2})月([0-9]{1,2})日)"
)
MAX_LOCATIONS = 100


def invalid_date(text):
    """Return only the invalid token, never the surrounding source text."""
    for match in _DATE.finditer(text):
        parts = match.group(1, 3, 4) if match[1] else match.group(5, 6, 7)
        try:
            date(*map(int, parts))
        except ValueError:
            return match[0]
    return None


def _rate(value):
    raw = str(value).strip().replace("％", "%")
    if not re.fullmatch(r"(?:[0-9]+(?:[.][0-9]*)?|[.][0-9]+)%?", raw):
        return None
    number = Decimal(raw.removesuffix("%"))
    if number > (100 if raw.endswith("%") else 1):
        return None
    return str(number / 100 if raw.endswith("%") else number)


def inspect_sheet(sheet):
    # Ignore stale Excel dimensions, including sheets formatted to row 1,048,576.
    sheet.reset_dimensions()
    columns = None
    rates = {}
    count, cells, examples = 0, [], []
    dated = 0
    for i, row in enumerate(sheet.iter_rows(values_only=True), 1):
        for j, value in enumerate(row, 1):
            if isinstance(value, date):
                dated += 1
            if not isinstance(value, str) or not _DATE.search(value):
                continue
            dated += 1
            bad = invalid_date(value)
            if bad:
                count += 1
                if len(cells) < MAX_LOCATIONS:
                    cells.append(f"{get_column_letter(j)}{i}")
                if len(examples) < 3 and bad not in examples:
                    examples.append(bad)
        if i <= 20 and columns is None:
            headers = [re.sub(r"\s+", "", str(v)) for v in row]
            if headers.count("城市公司") == headers.count("本年收缴率") == 1:
                columns = headers.index("城市公司"), headers.index("本年收缴率")
                continue
        if columns and len(row) > max(columns):
            city, col = columns
            name = row[city].strip() if isinstance(row[city], str) else ""
            if name:
                # Ambiguity must survive even if only one of two entries is numeric.
                rates[name] = None if name in rates else {
                    "value": _rate(row[col]), "source": f"{sheet.title}!{get_column_letter(col + 1)}{i}"}
    return {"sheet": sheet.title, "dated_cells": dated, "count": count, "cells": cells, "dates": examples, "rates": rates}


def date_notice(check):
    examples = "、".join(check["dates"])
    return (f'{check["sheet"]} 有 {check["count"]} 个单元格含无效日期（{examples}）。'
            f'请回查原始凭证或报表截止日，更正后重新导入。')


def read_checks(task, window):
    from foundry.finance_basis import window_path
    from foundry.period_result import read_json

    if not window or window.get("sample"):
        return []
    return read_json(window_path(task, window) / "analysis" / "period_quality.json", [])


def collection_reference(store, stamp, metas, params):
    """Resolve only a unique, same-date workbook value for the selected property master."""
    from foundry.finance_basis import current_window

    if not stamp.get("period_result_id") or store.session_id or "collection_rate_current" in params["reported"]:
        return None, None
    window = current_window(store.task)
    if not window or window["id"] != stamp["period_result_id"]:
        return None, None
    tables = [c["rates"] for c in read_checks(store.task, window) if c["rates"]]
    if not tables:
        return None, "本期没有可匹配的城市收缴率。请确认套表含“城市公司”和“本年收缴率”两列，或手填后重新计算。"
    if window["as_of"] != params["as_of"] or window["period"] != params["as_of"][:7] or params["year_start_month"] != 1:
        return None, "统计截止日或起始月与套表不一致，未自动核对本年收缴率。"
    master = metas.get("property")
    cities = store.confirmed_cities(master) if master else set()
    if len(cities) != 1:
        return None, "所选房产主数据未锁定唯一城市公司，请分城市核对或手填同口径收缴率。"
    city, = cities
    found = [t[city] for t in tables if city in t]
    if len(found) > 1 or (found and found[0] is None):
        return None, "套表中同一城市公司有多项本年收缴率，未自动取数，请核对后手填。"
    if not found or found[0]["value"] is None:
        return None, "套表中没有该城市公司可识别的本年收缴率，请核对名称与百分比格式。"
    return {**found[0], "city": city}, None
