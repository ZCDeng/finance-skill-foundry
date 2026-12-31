"""Collection-budget shapes live in a workspace. Monetary values stay in their source task."""

from __future__ import annotations

import re
from collections import defaultdict

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string, get_column_letter

from foundry import data_issues as issues
from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.finance_basis import numeric
from foundry.fsutil import write_json_atomic
from foundry.import_schema import MONTHS, OPTIONS
from foundry.locking import exclusive
from foundry.sample_marker import is_sample
from foundry.task import now_iso

METRICS = OPTIONS["指标"]
DIMENSIONS = ("区域", "城市公司", "项目")
HISTORY = tuple("历史欠费" + m for m in METRICS)
FIELDS = (*DIMENSIONS, "业态", "阶段", *METRICS, *HISTORY, "指标", *MONTHS, "全年")


def _path(task):
    return issues._root(task) / "collection_budget.json"


def _shelf_path(task):
    return task.store.var_root / (
        "collection_budget_sample.json" if is_sample(task) else "collection_budget.json"
    )


def _shelf(task):
    path = _shelf_path(task)
    return issues._read(path) if path.exists() else {"templates": {}, "skipped": []}


def state(task):
    path = _path(task)
    return issues._read(path) if path.exists() else {}


def _header(value):
    return re.sub(r"\s+", "", str(value or ""))


def _shape(sheet, headers):
    return issues._id(re.sub(r"20\d\d年|\d+月", "#", sheet), headers)


def _stage(value):
    if not value or value in ("当期", "当年", "本年"):
        return "当期"
    if value in ("历史欠费", "往年欠费", "清欠", "历史"):
        return "历史欠费"
    raise FoundryError("预算阶段应为当期或历史欠费")


def _regions(book):
    # Only use explicit same-workbook links. Never guess geography from names.
    regions = defaultdict(set)
    for ws in book:
        for line, cells in enumerate(ws.iter_rows(max_row=min(120, ws.max_row), values_only=True), 1):
            header = [_header(v) for v in cells]
            if not {"区域", "城市公司"} <= set(header):
                continue
            i, j = header.index("区域"), header.index("城市公司")
            for row in ws.iter_rows(min_row=line + 1, values_only=True):
                region, city = (str(row[n] or "").strip() for n in (i, j))
                if city and region and not re.search("合计|总计|小计", city + region):
                    regions[city].add(region)
            break
    return {city: next(iter(values)) for city, values in regions.items() if len(values) == 1}


def _read_table(ws, line, mapping, unit):
    rows = []
    metrics = set(mapping).intersection((*METRICS, *HISTORY))
    long = "指标" in mapping
    if not set(mapping).intersection(DIMENSIONS) or not (
        long and set(mapping).intersection((*MONTHS, "全年")) or metrics and not long
    ):
        raise FoundryError("请指定组织列和预算指标列，按指标分行还须指定月份或全年列")
    for idx, cells in enumerate(ws.iter_rows(min_row=line + 1, values_only=True), line + 1):
        row = {k: _cell_text(cells[i]) for k, i in mapping.items()}
        entity = next((row.get(k) for k in DIMENSIONS if row.get(k)), None)
        if not entity or "小计" in _header(entity) or _header(entity).startswith("示例"):
            continue
        if re.search("合计|总计", _header(entity)):
            if rows:
                break
            continue
        if long and row.get("指标") not in METRICS:
            raise FoundryError(f"第 {idx} 行的收缴预算指标无法识别")
        if long or any(row[m] is not None for m in metrics):
            rows.append({**row, "_row": idx, "_unit": unit})
    return rows


def _cell_text(value):
    if value is None:
        return None
    return str(value).strip() or None


def _proposal(book, year, sheet, line, headers, mapping, rows, unit, *, standard=False):
    shape = _shape(sheet, headers)
    key = issues._id(shape, mapping, standard)
    regions = _regions(book) if "区域" in mapping else {}
    metrics = (
        sorted({r["指标"] for r in rows})
        if "指标" in mapping
        else sorted(set(mapping).intersection((*METRICS, *HISTORY)))
    )
    return dict(
        year=year,
        sheet=sheet,
        header=line,
        kind="long" if "指标" in mapping else "wide",
        mapping=mapping,
        shape=shape,
        key=key,
        standard=standard,
        unit=unit,
        metrics=metrics,
        rows=rows,
        regions=regions,
        columns={k: f"{get_column_letter(i + 1)} · {headers[i]}" for k, i in mapping.items()},
        count=len(rows),
        first_row=rows[0]["_row"],
        last_row=rows[-1]["_row"],
        sheets=book.sheetnames,
    )


def inspect(book, name, sheets, year, *, task=None):
    cover = book.worksheets[0]
    if cover["C3"].value == "预算年度" and cover["D3"].value:
        year = str(cover["D3"].value)[:4]
    declared = cover["B3"].value if cover["A3"].value == "金额单位" else None
    table = sheets.get("收缴预算")
    # A company's wide budget can also be called 收缴预算. Keep T4 row
    # checks authoritative whenever the sheet actually has an indicator column.
    standard = table if table and "指标" in table["columns"] else None
    if standard and not table["blocked"]:
        valid = [dict(r) for r in table["rows"] if not r["_excluded"]]
        if valid:
            ws = book[table["source_sheet"]]
            line = next(
                (
                    i
                    for i, cells in enumerate(ws.iter_rows(max_row=valid[0]["_row"] - 1, values_only=True), 1)
                    if "指标" in [_header(c) for c in cells]
                ),
                1,
            )
            headers = [_header(v) for v in next(ws.iter_rows(min_row=line, max_row=line, values_only=True))]
            mapping = {k: column_index_from_string(v) - 1 for k, v in table["columns"].items()}
            for i, h in enumerate(headers):
                if h in ("阶段", "收缴阶段", "账款阶段"):
                    mapping["阶段"] = i
                    for row in valid:
                        row["阶段"] = next((v for k, v in row["_unused"].items() if _header(k) == h), None)
            return _proposal(
                book,
                year,
                ws.title,
                line,
                headers,
                mapping,
                valid,
                table["unit"],
                standard=True,
            )
    if not table and not re.search("预算|BUD", name + "".join(book.sheetnames), re.I):
        return None
    templates = _shelf(task)["templates"] if task else {}
    unit = declared or "元"
    for ws in book:
        if "封面" in ws.title or standard and ws.title == standard["source_sheet"]:
            continue
        for idx, cells in enumerate(ws.iter_rows(max_row=min(120, ws.max_row), values_only=True), 1):
            headers = [_header(c) for c in cells]
            remembered = templates.get(_shape(ws.title, headers), {})
            mapping = {}
            if remembered and not remembered.get("standard"):
                mapping = remembered["mapping"]
            else:
                for i, h in enumerate(headers):
                    field = {
                        "项目名称": "项目",
                        "收缴阶段": "阶段",
                        "账款阶段": "阶段",
                    }.get(h, h)
                    field = re.sub(r"^往年欠费", "历史欠费", field)
                    field = re.sub(r"^当期", "", field)
                    if "BUD" in h.upper() and "本年账单收缴率" in h:
                        field = "收缴率目标"
                    if field in (*DIMENSIONS, "业态", "阶段", *METRICS, *HISTORY):
                        if field in mapping:
                            mapping = {}
                            break
                        mapping[field] = i
            if not set(mapping).intersection(DIMENSIONS) or not set(mapping).intersection(
                (*METRICS, *HISTORY, "指标")
            ):
                continue
            values = _read_table(ws, idx, mapping, unit)
            if values:
                return _proposal(book, year, ws.title, idx, headers, mapping, values, unit)
    return dict(
        year=year,
        kind="absent",
        sheets=book.sheetnames,
        unit=unit,
        blocked_sheet=standard["source_sheet"] if standard else None,
    )


def _manual(task, row, spec):
    sheet, line, columns = spec.get("sheet"), spec.get("header"), spec.get("mapping")
    if (
        not sheet
        or sheet not in row.get("sheets", [])
        or type(line) is not int
        or line < 1
        or not isinstance(columns, dict)
    ):
        raise FoundryError("请指定工作表、表头行号与列")
    if sheet == row.get("blocked_sheet"):
        raise FoundryError("请先解决收缴预算模板的导入问题")
    if not set(columns) <= set(FIELDS):
        raise FoundryError("未知的收缴预算字段")
    store = AnalysisStore(task)
    data = store.read_dataset(row["dataset_id"])
    source = store._inside(store.root / "datasets" / row["dataset_id"] / data["source_file"])
    book = load_workbook(source, data_only=True, read_only=True)
    try:
        ws = book[sheet]
        if line > ws.max_row:
            raise FoundryError("表头行超出工作表范围")
        headers = [_header(v) for v in next(ws.iter_rows(min_row=line, max_row=line, values_only=True))]
        try:
            mapping = {k: column_index_from_string(str(v).strip().upper()) - 1 for k, v in columns.items()}
        except ValueError:
            raise FoundryError("请填写 Excel 列号，如 A、B、AA") from None
        if len(set(mapping.values())) != len(mapping) or any(
            i >= len(headers) or not headers[i] for i in mapping.values()
        ):
            raise FoundryError("指定的列重复、为空或超出工作表范围")
        values = _read_table(ws, line, mapping, row["unit"])
        if not values:
            raise FoundryError("所选范围没有可用预算")
        return _proposal(book, row["year"], sheet, line, headers, mapping, values, row["unit"])
    finally:
        book.close()


def register(task, suggestion, dataset_id):
    if not suggestion:
        return None
    with exclusive(task.lock_path, timeout=10):
        path = _path(task)
        path.parent.mkdir(exist_ok=True, parents=True)
        shelf = _shelf(task)
        template = shelf["templates"].get(suggestion.get("shape"))
        confirmed = bool(
            template
            and template["key"] == suggestion.get("key")
            and not any(template.get("year", "") <= y <= suggestion["year"] for y in shelf["skipped"])
        )
        if confirmed and "区域" in suggestion["mapping"]:
            options = {str(r["区域"]) for r in suggestion["rows"] if r.get("区域")}
            for city, region in shelf.get("assignments", {}).get(suggestion["shape"], {}).items():
                if region and region not in options:
                    confirmed = False
                    continue
                if city in suggestion["regions"] and suggestion["regions"][city] != region:
                    confirmed = False
                    continue
                suggestion["regions"][city] = region
        row = {
            **suggestion,
            "dataset_id": dataset_id,
            "confirmed": confirmed,
            "reused": confirmed,
        }
        write_json_atomic(path, {"current": row})
    return summary(task)


def summary(task):
    row = state(task).get("current", {})
    hidden = row.get("year") in _shelf(task)["skipped"]
    message = ""
    if not hidden and row.get("kind") == "absent":
        message = "预算表里没有收缴预算，收缴偏差暂按上年同期对照"
    elif not hidden and "收缴率目标" in row.get("metrics", []) and "预算应收" not in row["metrics"]:
        message = "缺预算应收，只算率差"
    region_names = (
        sorted({str(r["区域"]) for r in row.get("rows", []) if r.get("区域")})
        if "区域" in row.get("mapping", {})
        else []
    )
    cities = []
    if region_names and not hidden:
        from foundry.billing_detail import BillingDetailStore

        cities = sorted(BillingDetailStore(task).confirmed_cities())
    return {
        **{k: v for k, v in row.items() if k not in ("rows", "shape")},
        "region_names": region_names,
        "cities": cities,
        "message": message,
        "skipped": hidden,
        "confirmed": bool(row.get("confirmed") and not hidden),
    }


def confirm(task, action, actor, *, spec=None, user_id=""):
    if actor != "manager":
        raise FoundryError("只有经理可以确认收缴预算映射")
    with exclusive(task.lock_path, timeout=10):
        row = state(task).get("current")
        if not row:
            raise FoundryError("请先导入预算表")
        if spec is not None and (
            spec.get("dataset_id") != row["dataset_id"] or spec.get("key") != row.get("key")
        ):
            raise FoundryError("预算表或对应关系已更新，请刷新后确认")
        if not re.fullmatch(r"20\d{2}", row["year"]):
            raise FoundryError("请在预算模板说明页填写预算年度或指定任务期间")
        if action == "map":
            row = {
                **_manual(task, row, spec or {}),
                "dataset_id": row["dataset_id"],
                "confirmed": False,
            }
        else:
            shelf_path = _shelf_path(task)
            with exclusive(shelf_path.with_suffix(".lock"), timeout=10):
                shelf = _shelf(task)
                if action == "skip":
                    shelf["skipped"] = sorted(set(shelf["skipped"] + [row["year"]]))
                    row["confirmed"] = False
                elif action == "confirm" and row.get("shape"):
                    if row["unit"] not in ("元", "万元"):
                        raise FoundryError("请核对预算金额单位")
                    if spec and spec.get("regions"):
                        from foundry.billing_detail import BillingDetailStore

                        regions = spec["regions"]
                        options = {str(r["区域"]) for r in row["rows"] if r.get("区域")}
                        if (
                            not isinstance(regions, dict)
                            or not set(regions) <= BillingDetailStore(task).confirmed_cities()
                            or any(not isinstance(v, str) or v and v not in options for v in regions.values())
                        ):
                            raise FoundryError("请根据本次导入的区域和已确认的城市公司核对归属")
                        row["regions"].update(regions)
                        shelf.setdefault("assignments", {}).setdefault(row["shape"], {}).update(regions)
                    shelf["templates"][row["shape"]] = {
                        k: row[k] for k in ("key", "mapping", "standard", "year")
                    }
                    row.update(
                        confirmed=True,
                        confirmed_by=user_id or actor,
                        confirmed_at=now_iso(),
                    )
                    shelf["skipped"] = [y for y in shelf["skipped"] if y != row["year"]]
                else:
                    raise FoundryError("未找到可确认的收缴预算")
                write_json_atomic(shelf_path, shelf)
        write_json_atomic(_path(task), {"current": row})
    return summary(task)


def _number(value, metric, unit):
    if metric == "收缴率目标":
        rate = numeric(str(value).removesuffix("%")) / (100 if str(value).endswith("%") else 1)
        if not 0 <= rate <= 1:
            raise FoundryError("收缴率目标须为 0 到 1 的小数或百分比")
        return rate
    return numeric(value) * (10000 if unit == "万元" else 1)


def _values(row, months):
    if "指标" not in row:
        for field in (*METRICS, *HISTORY):
            if row.get(field) is not None:
                historical = field in HISTORY
                yield (
                    ("历史欠费" if historical else _stage(row.get("阶段"))),
                    field.removeprefix("历史欠费"),
                    row[field],
                    True,
                )
        return
    metric = row["指标"]
    annual = not any(row.get(m) is not None for m in MONTHS)
    if annual:
        value = row.get("全年")
    elif metric == "收缴率目标":
        value = row.get(months[-1])
    elif all(row.get(m) is not None for m in months):
        value = sum(numeric(row[m]) for m in months)
    else:
        raise FoundryError("月度预算不完整，不能把空白月份当作零")
    if value is not None:
        yield _stage(row.get("阶段")), metric, value, annual


def confirmed_input(task, at):
    data = state(task).get("current") or {}
    if not data.get("confirmed") or data["year"] != at[:4] or data["year"] in _shelf(task)["skipped"]:
        raise FoundryError("请先确认本年度的收缴预算对应关系")
    # The shape key alone survives edits to amounts and regional assignments.
    return data, issues._id(data)


def comparison(task, at):
    data, version = confirmed_input(task, at)
    months = MONTHS[: int(at[5:7])]
    grouped = {}
    for r in data.get("rows", []):
        dimensions = {k: str(r[k]).strip() for k in (*DIMENSIONS, "业态") if r.get(k)}
        for stage, metric, value, annual in _values(r, months):
            k = (*dimensions.items(), stage)
            target = grouped.setdefault(k, {**dimensions, "阶段": stage, "annual": annual, "rows": []})
            if metric in target or target["annual"] != annual:
                raise FoundryError("同一范围和阶段的预算指标重复或期间不一致")
            target[metric] = _number(value, metric, r["_unit"])
            target["rows"].append(r["_row"])
            # Amounts use the year-to-date cells. A target rate uses only the final month.
            if "指标" in r:
                keys = ["全年"] if annual else months[-1:] if metric == "收缴率目标" else months
            else:
                history_key = "历史欠费" + metric
                keys = [history_key if stage == "历史欠费" and r.get(history_key) is not None else metric]
            target.setdefault("cells", {})[metric] = [
                get_column_letter(data["mapping"][key] + 1) + str(r["_row"]) for key in keys
            ]
            if region := target.get("区域"):
                cities = {c for c, v in data["regions"].items() if v == region}
                if region not in data["regions"]:
                    cities.add(region)
                target["cities"] = sorted(cities)
    source = {k: data.get(k) for k in ("sheet", "dataset_id", "key", "year", "columns", "unit")}
    return list(grouped.values()), {**source, "version": version}


def mapped_rows(task, dataset_id, key, page):
    """Inspect each included row before confirmation without publishing workbook extras."""
    row = state(task).get("current") or {}
    if not key or row.get("key") != key or row.get("dataset_id") != dataset_id:
        raise FoundryError("预算表或对应关系已更新，请刷新后核对")
    if page < 1 or not row.get("rows"):
        raise FoundryError("请选择有效的收缴预算明细页")
    fields = sorted(row["mapping"], key=row["mapping"].get)
    size = 50
    records = row["rows"][(page - 1) * size : page * size]
    return dict(
        columns=["原行号", *fields],
        rows=[[r["_row"], *(r.get(k) for k in fields)] for r in records],
        page=page,
        page_size=size,
        total=len(row["rows"]),
    )
