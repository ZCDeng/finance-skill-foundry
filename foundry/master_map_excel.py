"""项目对照表 Excel 往返: safe import (producing a proposal) and formula-safe atomic export.

Import:
- Validates ZIP safety via ``analysis_data._open_xlsx_archive`` and reads via openpyxl
  ``read_only=True, data_only=True``.
- Recognizes only the agreed worksheets (「标准项目」 and 「对应关系」) and Chinese headers.
- Streams rows with an explicit counter (never trusting ``sheet.max_row``), refusing > 20,000 rows.
- Scans worksheet XML for formulas lacking cached values, error cells, and merged cells that cause
  blank keys or required fields.
- Rejects control characters (``clean_label``) and keys longer than 200 characters.
- Always produces a ``proposed`` version — never auto-confirms.

Export:
- Writes a 3-sheet workbook: 「封面与填写说明」「标准项目」「对应关系」 with Excel data-validation
  dropdowns for standard project code, source, source level and treatment.
- Writes every text cell through ``workbook_bindings._apply_cell(cell, text, "text")`` so
  formula-like text (``=SUM(A1)``, ``+1+1``, ``-1``, ``@cmd``) is stored strictly as literal text.
- Requires an absolute ``.xlsx`` destination path and replaces it atomically via ``os.replace``.
"""

from __future__ import annotations

import io
import os
import uuid
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET
from zipfile import BadZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import range_boundaries
from openpyxl.worksheet.datavalidation import DataValidation

from foundry.analysis_data import MAX_SOURCE_BYTES, _open_xlsx_archive
from foundry.errors import FoundryError
from foundry.master_map import (
    MAX_CODE_LEN,
    MAX_KEY_LEN,
    MAX_MAPPINGS,
    MAX_NAME_LEN,
    MAX_NOTE_LEN,
    MAX_PROJECTS,
    MAX_SHORT_LEN,
    SOURCE_LABELS,
    SOURCE_LEVEL_LABELS,
    TREATMENT_LABELS,
    MasterMapStore,
    normalize_source,
    normalize_source_level,
    normalize_treatment,
)
from foundry.master_map_templates import clean_label
from foundry.workbook_bindings import _apply_cell

COVER_SHEET = "封面与填写说明"
PROJECTS_SHEET = "标准项目"
MAPPINGS_SHEET = "对应关系"

PROJECT_HEADERS = ("标准项目编号", "标准项目名称", "城市公司", "业态", "备注")
MAPPING_HEADERS = (
    "来源",
    "来源层级",
    "系统名称",
    "来源 key",
    "来源显示名",
    "标准项目编号",
    "处理方式",
    "原因或备注",
    "生效起",
    "生效止",
)

_NS = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_HEAD_FILL = PatternFill("solid", fgColor="EDEDED")


# --- XML pre-scan (zip-safe, read-only) -------------------------------------------------------


def _sheet_member_map(archive) -> dict[str, str]:
    try:
        workbook_xml = ET.fromstring(archive.read("xl/workbook.xml"))
        rels_xml = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    except (KeyError, ET.ParseError) as exc:
        raise FoundryError(f"Excel 工作簿结构损坏：{exc}") from exc
    rels = {r.attrib.get("Id"): r.attrib.get("Target", "") for r in rels_xml}
    sheets = workbook_xml.find("s:sheets", _NS)
    if sheets is None:
        return {}
    result: dict[str, str] = {}
    for sheet in sheets:
        name = sheet.attrib.get("name", "")
        rid = sheet.attrib.get(_REL_ID, "")
        target = rels.get(rid, "")
        if name and target:
            member = target.lstrip("/") if target.startswith("/") else "xl/" + target.lstrip("/")
            result[name] = member
    return result


def _inspect_sheet_xml(archive, sheet_name: str, member: str) -> list[tuple[int, int, int, int]]:
    """Verify no uncached formulas or error cells exist and return merged-cell boundaries."""
    try:
        xml_bytes = archive.read(member)
    except KeyError as exc:
        raise FoundryError(f"工作表「{sheet_name}」数据缺失") from exc
    merged_ranges: list[tuple[int, int, int, int]] = []
    cell_tag = "{" + _NS["s"] + "}c"
    merge_tag = "{" + _NS["s"] + "}mergeCell"
    try:
        for _, elem in ET.iterparse(io.BytesIO(xml_bytes), events=("end",)):
            if elem.tag == cell_tag:
                formula = elem.find("s:f", _NS)
                value = elem.find("s:v", _NS)
                if formula is not None and (value is None or value.text is None):
                    coord = elem.attrib.get("r") or ""
                    raise FoundryError(
                        f"工作表「{sheet_name}」单元格 {coord} 含有无缓存值的公式，请先在 Excel 中计算并保存后再导入"
                    )
                if elem.attrib.get("t") == "e":
                    coord = elem.attrib.get("r") or ""
                    raise FoundryError(f"工作表「{sheet_name}」单元格 {coord} 存在公式错误值")
                elem.clear()
            elif elem.tag == merge_tag:
                ref = elem.attrib.get("ref") or ""
                if ref:
                    try:
                        merged_ranges.append(range_boundaries(ref))
                    except ValueError:
                        pass
                elem.clear()
    except ET.ParseError as exc:
        raise FoundryError(f"工作表「{sheet_name}」XML 解析失败：{exc}") from exc
    return merged_ranges


def _in_merged(merged_ranges: list[tuple[int, int, int, int]], row: int, col: int) -> bool:
    return any(min_c <= col <= max_c and min_r <= row <= max_r for min_c, min_r, max_c, max_r in merged_ranges)


# --- import -----------------------------------------------------------------------------------


def _cell_text(value: Any, label: str, maximum: int, *, required: bool = False) -> str:
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = str(value)
    elif isinstance(value, float) and value.is_integer():
        text = str(int(value))
    elif hasattr(value, "isoformat"):
        text = value.isoformat()
    else:
        text = str(value)
    return clean_label(text, label, maximum, required=required)


def _match_headers(raw_row: tuple[Any, ...], expected: tuple[str, ...], sheet_name: str) -> dict[str, int]:
    cleaned: list[str] = []
    for cell in raw_row:
        if cell is None:
            cleaned.append("")
        else:
            cleaned.append(clean_label(cell, f"「{sheet_name}」表头", 100, required=False))
    # Trim trailing blank cells in the header row.
    while cleaned and cleaned[-1] == "":
        cleaned.pop()
    if not cleaned:
        raise FoundryError(f"工作表「{sheet_name}」第 1 行表头为空")
    expected_map = {h.casefold(): h for h in expected}
    col_index: dict[str, int] = {}
    unknown: list[str] = []
    for idx, name in enumerate(cleaned):
        if not name:
            continue
        canonical = expected_map.get(name.casefold())
        if canonical is None:
            unknown.append(name)
            continue
        if canonical in col_index:
            raise FoundryError(f"工作表「{sheet_name}」表头重复：{canonical}")
        col_index[canonical] = idx
    if unknown:
        raise FoundryError(f"工作表「{sheet_name}」包含未约定的表头：{', '.join(unknown)}；约定表头为：{', '.join(expected)}")
    missing = [h for h in expected if h not in col_index]
    if missing:
        raise FoundryError(f"工作表「{sheet_name}」缺少约定表头：{', '.join(missing)}")
    return col_index


def parse_master_map_excel(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    """Read and validate a 项目对照表 Excel workbook into ``standard_projects`` and ``mappings``."""
    source = Path(str(path or "")).expanduser()
    if source.is_symlink():
        raise FoundryError("导入文件不能是符号链接")
    if not source.exists() or not source.is_file():
        raise FoundryError(f"找不到要导入的 Excel 文件：{source.name}")
    if source.suffix.lower() != ".xlsx":
        raise FoundryError("仅支持导入 .xlsx 格式的项目对照表")
    size = source.stat().st_size
    if size > MAX_SOURCE_BYTES:
        raise FoundryError("导入文件超过 32 MiB 限制")
    data = source.read_bytes()

    try:
        archive = _open_xlsx_archive(data)
    except BadZipFile as exc:
        raise FoundryError(f"不是有效的 .xlsx 文件：{exc}") from exc

    try:
        members = _sheet_member_map(archive)
        missing_sheets = [name for name in (PROJECTS_SHEET, MAPPINGS_SHEET) if name not in members]
        if missing_sheets:
            raise FoundryError(f"Excel 缺少约定工作表：{'、'.join(missing_sheets)}（仅认「{PROJECTS_SHEET}」与「{MAPPINGS_SHEET}」）")
        proj_merged = _inspect_sheet_xml(archive, PROJECTS_SHEET, members[PROJECTS_SHEET])
        map_merged = _inspect_sheet_xml(archive, MAPPINGS_SHEET, members[MAPPINGS_SHEET])
    finally:
        archive.close()

    try:
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise FoundryError(f"无法打开 Excel 工作簿：{exc}") from exc

    try:
        projects = _read_projects_sheet(book[PROJECTS_SHEET], proj_merged)
        mappings = _read_mappings_sheet(book[MAPPINGS_SHEET], map_merged)
    finally:
        book.close()

    return {"standard_projects": projects, "mappings": mappings}


def _read_projects_sheet(sheet, merged_ranges: list[tuple[int, int, int, int]]) -> list[dict[str, str]]:
    iterator = sheet.iter_rows(values_only=True)
    header_row = next(iterator, None)
    if header_row is None:
        raise FoundryError(f"工作表「{PROJECTS_SHEET}」为空")
    cols = _match_headers(header_row, PROJECT_HEADERS, PROJECTS_SHEET)
    projects: list[dict[str, str]] = []
    seen_codes: set[str] = set()
    data_count = 0
    for excel_row, values in enumerate(iterator, start=2):
        # Count every scanned row so forged max_row or bloated sheets are stopped immediately.
        data_count += 1
        if data_count > MAX_PROJECTS:
            raise FoundryError(f"工作表「{PROJECTS_SHEET}」超过上限 {MAX_PROJECTS:,} 行")
        row_vals = list(values)

        def get(name: str) -> Any:
            idx = cols[name]
            return row_vals[idx] if idx < len(row_vals) else None

        if all(get(h) is None or str(get(h)).strip() == "" for h in PROJECT_HEADERS):
            continue

        code_col = cols["标准项目编号"] + 1
        name_col = cols["标准项目名称"] + 1
        raw_code = get("标准项目编号")
        raw_name = get("标准项目名称")
        if (raw_code is None or str(raw_code).strip() == "") and _in_merged(merged_ranges, excel_row, code_col):
            raise FoundryError(f"「{PROJECTS_SHEET}」第 {excel_row} 行存在合并单元格导致标准项目编号为空，请取消合并后重试")
        if (raw_name is None or str(raw_name).strip() == "") and _in_merged(merged_ranges, excel_row, name_col):
            raise FoundryError(f"「{PROJECTS_SHEET}」第 {excel_row} 行存在合并单元格导致标准项目名称为空，请取消合并后重试")

        code = _cell_text(raw_code, f"「{PROJECTS_SHEET}」第 {excel_row} 行标准项目编号", MAX_CODE_LEN, required=True)
        if code.casefold() in seen_codes:
            raise FoundryError(f"「{PROJECTS_SHEET}」第 {excel_row} 行标准项目编号重复：{code}")
        seen_codes.add(code.casefold())
        name = _cell_text(raw_name, f"「{PROJECTS_SHEET}」第 {excel_row} 行标准项目名称", MAX_NAME_LEN, required=True)
        city = _cell_text(get("城市公司"), f"「{PROJECTS_SHEET}」第 {excel_row} 行城市公司", MAX_SHORT_LEN)
        fmt = _cell_text(get("业态"), f"「{PROJECTS_SHEET}」第 {excel_row} 行业态", MAX_SHORT_LEN)
        note = _cell_text(get("备注"), f"「{PROJECTS_SHEET}」第 {excel_row} 行备注", MAX_NOTE_LEN)
        projects.append({"code": code, "name": name, "city": city, "format": fmt, "note": note})
    return projects


def _read_mappings_sheet(sheet, merged_ranges: list[tuple[int, int, int, int]]) -> list[dict[str, Any]]:
    iterator = sheet.iter_rows(values_only=True)
    header_row = next(iterator, None)
    if header_row is None:
        raise FoundryError(f"工作表「{MAPPINGS_SHEET}」为空")
    cols = _match_headers(header_row, MAPPING_HEADERS, MAPPINGS_SHEET)
    mappings: list[dict[str, Any]] = []
    data_count = 0
    for excel_row, values in enumerate(iterator, start=2):
        data_count += 1
        if data_count > MAX_MAPPINGS:
            raise FoundryError(f"工作表「{MAPPINGS_SHEET}」超过上限 {MAX_MAPPINGS:,} 行")
        row_vals = list(values)

        def get(name: str) -> Any:
            idx = cols[name]
            return row_vals[idx] if idx < len(row_vals) else None

        if all(get(h) is None or str(get(h)).strip() == "" for h in MAPPING_HEADERS):
            continue

        key_col = cols["来源 key"] + 1
        src_col = cols["来源"] + 1
        raw_key = get("来源 key")
        raw_src = get("来源")
        if (raw_key is None or str(raw_key).strip() == "") and _in_merged(merged_ranges, excel_row, key_col):
            raise FoundryError(f"「{MAPPINGS_SHEET}」第 {excel_row} 行存在合并单元格导致空 key，请取消合并后重试")
        if (raw_src is None or str(raw_src).strip() == "") and _in_merged(merged_ranges, excel_row, src_col):
            raise FoundryError(f"「{MAPPINGS_SHEET}」第 {excel_row} 行存在合并单元格导致来源为空，请取消合并后重试")

        if raw_key is None or str(raw_key).strip() == "":
            raise FoundryError(f"「{MAPPINGS_SHEET}」第 {excel_row} 行「来源 key」不能为空")
        key = _cell_text(raw_key, f"「{MAPPINGS_SHEET}」第 {excel_row} 行来源 key", MAX_KEY_LEN, required=True)
        source = normalize_source(_cell_text(raw_src, f"「{MAPPINGS_SHEET}」第 {excel_row} 行来源", 40, required=True))
        source_level = normalize_source_level(_cell_text(get("来源层级"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行来源层级", 40))
        system_name = _cell_text(get("系统名称"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行系统名称", MAX_SHORT_LEN)
        display_name = _cell_text(get("来源显示名"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行来源显示名", MAX_NAME_LEN)
        project_code = _cell_text(get("标准项目编号"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行标准项目编号", MAX_CODE_LEN)
        raw_treatment = _cell_text(get("处理方式"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行处理方式", 40)
        treatment = normalize_treatment(raw_treatment, default="map" if project_code else "unmatched")
        reason = _cell_text(get("原因或备注"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行原因或备注", MAX_NOTE_LEN)
        effective_from = _cell_text(get("生效起"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行生效起", 40)
        effective_to = _cell_text(get("生效止"), f"「{MAPPINGS_SHEET}」第 {excel_row} 行生效止", 40)
        mappings.append({
            "source": source,
            "source_level": source_level,
            "system_name": system_name,
            "key": key,
            "display_name": display_name,
            "project_code": project_code if treatment == "map" else "",
            "treatment": treatment,
            "reason": reason,
            "effective_from": effective_from,
            "effective_to": effective_to,
        })
    return mappings


def import_master_map_excel(store: MasterMapStore, spec: Any) -> dict[str, Any]:
    """Import an Excel workbook as a new proposed master-map version (manager window only)."""
    store._manager_window_only("导入项目对照表 Excel")
    if not isinstance(spec, dict):
        raise FoundryError("import spec must be a JSON object")
    path = spec.get("path")
    if not isinstance(path, str) or not path.strip():
        raise FoundryError("导入需要提供 Excel 文件路径 path")
    parsed = parse_master_map_excel(path)
    proposal_spec: dict[str, Any] = {
        "origin": "excel_import",
        "standard_projects": parsed["standard_projects"],
        "mappings": parsed["mappings"],
    }
    if spec.get("template_id"):
        proposal_spec["template_id"] = spec["template_id"]
    return store.propose(proposal_spec)


# --- export -----------------------------------------------------------------------------------


def _write_text_row(sheet, row_index: int, values: list[str], *, bold: bool = False, fill=None) -> None:
    for col_index, text in enumerate(values, start=1):
        cell = sheet.cell(row=row_index, column=col_index)
        _apply_cell(cell, str(text), "text")
        if bold:
            cell.font = Font(bold=True)
        if fill is not None:
            cell.fill = fill
        cell.alignment = Alignment(vertical="center")


def export_master_map_excel(store: MasterMapStore, spec: Any) -> dict[str, Any]:
    """Export the current or specified master-map version to an absolute .xlsx path atomically."""
    store._manager_window_only("导出项目对照表 Excel")
    if not isinstance(spec, dict):
        raise FoundryError("export spec must be a JSON object")
    raw_dest = spec.get("destination")
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        raise FoundryError("导出需要提供绝对 .xlsx 路径 destination")
    target = Path(raw_dest).expanduser()
    if not target.is_absolute() or target.suffix.lower() != ".xlsx":
        raise FoundryError("destination 必须是以 .xlsx 结尾的绝对路径")
    if target.is_symlink():
        raise FoundryError("destination 不能是符号链接")

    version_id = str(spec.get("version_id") or "").strip() or None
    if version_id:
        version_record = store.get_version(version_id)
    else:
        all_versions = store.versions()
        version_record = all_versions[-1] if all_versions else None

    content = (version_record or {}).get("content") or {}
    projects = list(content.get("standard_projects") or [])
    mappings = list(content.get("mappings") or [])

    book = Workbook()

    # 1. Cover / Instructions sheet
    cover = book.active
    cover.title = COVER_SHEET
    cover_lines = [
        "项目对照表（填写与导入说明）",
        "",
        "用途",
        "1. 维护标准项目清单，并将合同、收费、收入、预算各系统中的项目名称/编号对应到统一标准项目。",
        "2. 导出修改后，在经理窗口通过「导入 Excel」生成新一版提议，核对后点击「确认对照表」生效。",
        "",
        "填写要求",
        "1. 不要改「标准项目」「对应关系」工作表名称，也不要改第 1 行表头。",
        "2. 不要合并单元格，不要在表中使用公式（请填写纯文本值）。",
        "3. 「对应关系」中处理方式选择「不纳入」时，必须在「原因或备注」列写明原因。",
        "4. 一条来源 key 只能对应一个标准项目；需要分摊的一对多拆分本轮暂不支持。",
        f"5. 对应关系上限 {MAX_MAPPINGS:,} 行，单个来源 key 最多 {MAX_KEY_LEN} 字。",
    ]
    if version_record:
        cover_lines.extend([
            "",
            f"导出版本：第 {version_record['version']} 版（{version_record['id']}）",
            f"内容哈希：{version_record.get('content_hash') or ''}",
        ])
    for idx, line in enumerate(cover_lines, start=1):
        _write_text_row(cover, idx, [line], bold=(idx == 1 or line in {"用途", "填写要求"}))
    cover.column_dimensions["A"].width = 96

    # 2. Standard Projects sheet
    proj_sheet = book.create_sheet(PROJECTS_SHEET)
    _write_text_row(proj_sheet, 1, list(PROJECT_HEADERS), bold=True, fill=_HEAD_FILL)
    for idx, proj in enumerate(projects, start=2):
        _write_text_row(proj_sheet, idx, [
            proj.get("code") or "",
            proj.get("name") or "",
            proj.get("city") or "",
            proj.get("format") or "",
            proj.get("note") or "",
        ])
    for col_idx, header in enumerate(PROJECT_HEADERS, start=1):
        proj_sheet.column_dimensions[proj_sheet.cell(1, col_idx).column_letter].width = max(16, len(header) * 2 + 4)
    proj_sheet.freeze_panes = "A2"

    # 3. Mappings sheet
    map_sheet = book.create_sheet(MAPPINGS_SHEET)
    _write_text_row(map_sheet, 1, list(MAPPING_HEADERS), bold=True, fill=_HEAD_FILL)
    for idx, row in enumerate(mappings, start=2):
        _write_text_row(map_sheet, idx, [
            SOURCE_LABELS.get(row.get("source") or "", row.get("source") or ""),
            SOURCE_LEVEL_LABELS.get(row.get("source_level") or "", row.get("source_level") or ""),
            row.get("system_name") or "",
            row.get("key") or "",
            row.get("display_name") or "",
            row.get("project_code") or "",
            TREATMENT_LABELS.get(row.get("treatment") or "", row.get("treatment") or ""),
            row.get("reason") or "",
            row.get("effective_from") or "",
            row.get("effective_to") or "",
        ])
    for col_idx, header in enumerate(MAPPING_HEADERS, start=1):
        map_sheet.column_dimensions[map_sheet.cell(1, col_idx).column_letter].width = max(14, len(header) * 2 + 4)
    map_sheet.freeze_panes = "A2"

    # Excel dropdown data validations
    max_dv_row = min(max(len(mappings) + 200, 1000), MAX_MAPPINGS + 1)
    max_proj_row = min(max(len(projects) + 200, 1000), MAX_PROJECTS + 1)

    dv_source = DataValidation(type="list", formula1='"合同,收费,收入,预算"', allow_blank=False)
    dv_level = DataValidation(type="list", formula1='"城市公司,管理处,项目,分期,楼栋"', allow_blank=True)
    dv_project = DataValidation(type="list", formula1=f"={PROJECTS_SHEET}!$A$2:$A${max_proj_row}", allow_blank=True)
    dv_treatment = DataValidation(type="list", formula1='"对应,不纳入"', allow_blank=True)
    for dv, col_letter in (
        (dv_source, "A"),
        (dv_level, "B"),
        (dv_project, "F"),
        (dv_treatment, "G"),
    ):
        map_sheet.add_data_validation(dv)
        dv.add(f"{col_letter}2:{col_letter}{max_dv_row}")

    target.parent.mkdir(parents=True, exist_ok=True)
    scratch = target.with_name(f".{target.stem}-{uuid.uuid4().hex}.xlsx")
    try:
        book.save(scratch)
        os.replace(scratch, target)
    finally:
        book.close()
        scratch.unlink(missing_ok=True)

    return {
        "path": str(target),
        "version_id": version_record["id"] if version_record else None,
        "version": version_record["version"] if version_record else None,
        "project_count": len(projects),
        "mapping_count": len(mappings),
    }


__all__ = [
    "COVER_SHEET",
    "MAPPING_HEADERS",
    "MAPPINGS_SHEET",
    "PROJECT_HEADERS",
    "PROJECTS_SHEET",
    "export_master_map_excel",
    "import_master_map_excel",
    "parse_master_map_excel",
]
