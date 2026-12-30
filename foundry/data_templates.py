"""Downloadable blank and workspace-prefilled import templates."""
from __future__ import annotations

import csv
import io
import shutil
import zipfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from foundry.errors import FoundryError
from foundry.import_schema import COLUMNS, EXAMPLES, OPTIONS, SHEETS, TEMPLATES, VERSION, fields_for



def templates_dir() -> Path:
    from foundry.resources import resource_dir

    return resource_dir("data_templates")


def template_names() -> list[str]:
    names = sorted(path.name for path in templates_dir().glob("*.xlsx"))
    if not names:
        raise FoundryError("the data templates are missing from this installation")
    return names


def export_templates(destination: Path) -> dict:
    """Copy the templates into a new or empty folder; an export never overwrites a file."""
    destination = Path(destination).expanduser()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise FoundryError("choose a new or empty folder for the templates")
    names = template_names()
    destination.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copy2(templates_dir() / name, destination / name)
    return {"folder": str(destination), "files": names}


def filename(code: str) -> str:
    if code not in TEMPLATES:
        raise FoundryError("未找到这份导入模板")
    return f"补充数据模板_{TEMPLATES[code][0]}.xlsx"


def _style(sheet, header: int, widths: list[int]) -> None:
    sheet.freeze_panes = f"A{header + 1}"
    sheet.sheet_view.showGridLines = False
    sheet.row_dimensions[header].height = 25
    for i, size in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = size
        cell = sheet.cell(header, i)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1D504A")
        cell.alignment = Alignment(vertical="center")


def _dropdown(sheet, letter, formula):
    validation = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True,
                                errorStyle="warning", errorTitle="请核对分类", error="可以保留原值，导入后再确认分类。")
    sheet.add_data_validation(validation)
    validation.add(f"{letter}5:{letter}100004")


def build_template(code: str) -> Workbook:
    name, purpose = TEMPLATES[code]
    book = Workbook()
    cover = book.active
    cover.title = "00·封面与填写说明"
    cover.append([name, code, VERSION, purpose])
    cover.append(["来源系统", None, "导出时间", None, "统计截止日", None])
    cover.append(["金额单位", "元", "预算年度" if code == "T4" else "币种", None if code == "T4" else "人民币"])
    cover.append(["填报规则", "空白不等于零。示例行不参与计算，请先删除。可保留原有分类，导入后再对应。"])
    if code == "T1":
        cover.append(["导出范围", "按年份分别导出全部账单，包括已结清和作废账单。建议导出至少五年。"])
        cover.append(["格式", "金额用元，不带千分位。日期按 2026-08-31 填写。请勿导出姓名、电话和证件号。"])
        cover.append(["如何交付", "使用附带的空白 CSV 表头导出，样例仅供参考。本工作簿不是数据导入文件。"])
    elif code == "T10":
        cover.append(["单位成本", "每处理一万元欠费的成本（元）。回收率填 0 到 1 之间的小数，已发生的实际情况单独填。"])
    elif code == "T2":
        cover.append(["单据关联", "核销、转出、争议、免收期对应应收单，退款、押金对应收款单。无单号时填写房产编号、收费项目和账期。"])
        cover.append(["旧欠费余额", "仅填写导出范围以前的欠费。未提供的调整不能视为零。"])
    elif code == "T3":
        cover.append(["计费基础", "计费面积与月单价同时填写，或填写年化合同额。两种都填时互相核对。"])
        cover.append(["核对范围", "收入、账单、实收和应收余额仅用于核对。12 个月内到期按合同到期日计算。"])
    elif code == "T4":
        cover.append(["版本和单位", "填写预算年度和统一的金额单位（元或万元）。年初批复、年中调整分开保存，滚动预测单列。"])
        cover.append(["实际执行", "整表选填，仅用于核对月结结果。全年数不分摊到月，收缴率目标使用小数。"])
    cover.append(["工作表", "字段", "必填程度", "含义", "示例", "缺少时的影响"])
    header = cover.max_row
    for sheet in SHEETS[code]:
        cols = COLUMNS[sheet]
        for field in fields_for(sheet):
            cover.append([sheet, field["name"], field["requirement"], field["description"], field["example"], field["impact"]])
        if code == "T1":
            continue
        target = book.create_sheet(sheet)
        target.append([sheet, code, VERSION])
        target.append(["金额单位见说明页，日期按 2026-08-31 填写。"])
        target.append([])
        target.append(cols)
        example = [EXAMPLES[f] for f in cols]
        if sheet == "调整明细":
            example[cols.index("收款单号")] = None
        example[0] = f"示例·{example[0]}"
        target.append(example)
        _style(target, 4, [max(16, len(f) * 2 + 6) for f in cols])
        target.auto_filter.ref = f"A4:{get_column_letter(len(cols))}5"
        for i, field in enumerate(cols, 1):
            if field in OPTIONS:
                _dropdown(target, get_column_letter(i), '"' + ",".join(OPTIONS[field]) + '"')
    _style(cover, header, [24, 25, 18, 46, 22, 46])
    cover["A1"].font = Font(bold=True, size=15, color="1D504A")
    return book


def _prefill(book, cities, projects):
    if not cities and not projects:
        return
    reference = book.create_sheet("预填参考")
    reference.append(["城市公司", "标准项目编号", "标准项目名称"])
    for i, city in enumerate(cities, 2):
        reference.cell(i, 1, city).data_type = "s"
    for i, project in enumerate(projects, 2):
        for j, value in enumerate(project, 2):
            reference.cell(i, j, str(value)).data_type = "s"
    _style(reference, 1, [28, 22, 35])
    for sheet in book.worksheets[1:-1]:
        for cell in sheet[4]:
            key = cell.value
            if key in ("组织", "城市公司") and cities:
                _dropdown(sheet, cell.column_letter, f"'预填参考'!$A$2:$A${len(cities) + 1}")
            if key in ("项目编号", "项目") and projects:
                col = "B" if key == "项目编号" else "C"
                _dropdown(sheet, cell.column_letter, f"'预填参考'!${col}$2:${col}${len(projects) + 1}")


def billing_csv(sheet: str, *, sample: bool) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(COLUMNS[sheet])
    if sample:
        for i in range(1, 4):
            row = [EXAMPLES[f] for f in COLUMNS[sheet]]
            row[0] = f"示例{i}·{row[0]}"
            writer.writerow(row)
    return stream.getvalue().encode("utf-8-sig")


def download(code: str, *, cities=(), projects=()) -> tuple[str, bytes]:
    name = filename(code)
    data = (templates_dir() / name).read_bytes()
    if cities or projects:
        book = load_workbook(io.BytesIO(data))
        _prefill(book, cities, projects)
        stream = io.BytesIO()
        book.save(stream)
        data = stream.getvalue()
    if code != "T1":
        return name, data
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
        for sheet in SHEETS["T1"]:
            archive.writestr(sheet + ".csv", billing_csv(sheet, sample=False))
            archive.writestr(f"示例/{sheet}.csv", billing_csv(sheet, sample=True))
    return name[:-5] + ".zip", stream.getvalue()
