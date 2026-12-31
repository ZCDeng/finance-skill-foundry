"""Small rectangular reads from immutable XLSX snapshots. No spreadsheet calculation engine."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from decimal import Decimal, InvalidOperation, localcontext
from functools import lru_cache
from types import SimpleNamespace
from xml.etree import ElementTree as ET
from zipfile import BadZipFile
import re

from openpyxl.styles.numbers import BUILTIN_FORMATS, is_date_format
from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.cell import coordinate_to_tuple
from openpyxl.utils.datetime import MAC_EPOCH, WINDOWS_EPOCH, from_excel

from foundry.analysis_data import MAX_SOURCE_BYTES, _open_xlsx_archive
from foundry.errors import FoundryError
from foundry.workbook_preview import (
    DEFAULT_COLUMNS, DEFAULT_ROWS, _cell_preview, _display, _range_text, _resolve_range,
)

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_LINK = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
_ROW = re.compile(rb'<(?:[\w.-]+:)?row\s[^>]*?\br=["\'](\d+)["\']')
_DATA = re.compile(rb'<((?:[\w.-]+:)?sheetData)\b[^>]*>')


def _text(node):
    return "".join(t.text or "" for t in node.iter(_NS + "t"))


def _formats(archive):
    if "xl/styles.xml" not in archive.namelist():
        return ["General"]
    styles = ET.fromstring(archive.read("xl/styles.xml"))
    formats = {**BUILTIN_FORMATS, **{
        int(n.attrib["numFmtId"]): n.attrib["formatCode"] for n in styles.iter(_NS + "numFmt")
    }}
    return [formats.get(int(n.get("numFmtId", "0")), "General")
            for n in styles.findall(_NS + "cellXfs/" + _NS + "xf")] or ["General"]


class IndexedSheet:
    """Keep one immutable sheet's XML and row offsets, not a million Cell objects."""

    def __init__(self, data: bytes, sheet: str | None):
        if len(data) > MAX_SOURCE_BYTES:
            raise FoundryError("workbook exceeds 32 MiB limit")
        with _open_xlsx_archive(data) as archive:
            book = ET.fromstring(archive.read("xl/workbook.xml"))
            props = book.find(_NS + "workbookPr")
            self.epoch = MAC_EPOCH if props is not None and props.get("date1904") in ("true", "1") else WINDOWS_EPOCH
            links = {r.get("Id"): r.attrib["Target"] for r in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
                     if r.get("Type", "").endswith("/worksheet")}
            sheets = {s.attrib["name"]: links[s.attrib[_LINK]] for s in book.iter(_NS + "sheet") if s.get(_LINK) in links}
            self.sheets = list(sheets)
            self.name = sheet if sheet is not None else next(iter(sheets), None)
            if self.name not in sheets:
                raise FoundryError("no such worksheet")
            target = sheets[self.name]
            self.xml = archive.read(target.lstrip("/") if target.startswith("/") else "xl/" + target)
            self.strings = [_text(s) for s in ET.fromstring(archive.read("xl/sharedStrings.xml")).iter(_NS + "si")] \
                if "xl/sharedStrings.xml" in archive.namelist() else []
            self.formats = _formats(archive)
        start = _DATA.search(self.xml)
        if not start:
            raise FoundryError("工作表缺少数据区")
        self.head = self.xml[:start.end()]
        self.empty = self.head.endswith(b"/>")
        end = start.end() if self.empty else self.xml.rfind(b"</" + start[1] + b">")
        if end < start.end():
            raise FoundryError("工作表数据区不完整")
        self.tail = self.xml[end:]
        shell = ET.fromstring(self.head + self.tail)
        dim = shell.find(_NS + "dimension")
        self.numbers = []
        self.offsets = []
        for match in _ROW.finditer(self.xml, start.end(), end):
            self.numbers.append(int(match[1]))
            self.offsets.append(match.start())
        self.offsets.append(end)
        if dim is None:
            columns = re.findall(rb'<(?:[\w.-]+:)?c\s+r="([A-Z]+)\d+"', self.xml)
            from openpyxl.utils import column_index_from_string
            self.max_column = column_index_from_string(max(columns, key=lambda x: (len(x), x), default=b"A").decode())
            self.max_row = self.numbers[-1] if self.numbers else 1
        else:
            _, _, self.max_column, self.max_row = range_boundaries(dim.attrib["ref"])
        if not 1 <= self.max_column <= 16384 or not 1 <= self.max_row <= 1048576:
            raise FoundryError("工作表尺寸无效")
        self.merges = []
        for element in shell.iter(_NS + "mergeCell"):
            left, top, right, bottom = range_boundaries(element.attrib["ref"])
            self.merges.append(dict(min_row=top, min_col=left, row_span=bottom-top+1, col_span=right-left+1))
        pane = shell.find(".//" + _NS + "pane")
        self.freeze = (0, 0)
        if pane is not None and pane.get("state") in ("frozen", "frozenSplit"):
            self.freeze = int(float(pane.get("xSplit", 0))), int(float(pane.get("ySplit", 0)))

    def _cells(self, first, last, left, right):
        low, high = bisect_left(self.numbers, first), bisect_right(self.numbers, last)
        for i in range(low, high, 48):
            rows = self.xml[self.offsets[i]:self.offsets[min(high, i + 48)]]
            xml = ET.fromstring(self.head + rows + self.tail)
            for cell in xml.iter(_NS + "c"):
                address = cell.attrib["r"]
                row, col = coordinate_to_tuple(address)
                if not left <= col <= right:
                    continue
                kind = cell.get("t", "n")
                raw = cell.findtext(_NS+"v")
                expr = cell.find(_NS+"f")
                formula = "=" + (expr.text or "") if expr is not None else None
                if raw and kind == "s":
                    raw = self.strings[int(raw)]
                elif kind == "inlineStr":
                    raw = _text(cell)
                elif raw and kind == "b":
                    raw = raw == "1"
                elif raw and kind == "n":
                    raw = Decimal(raw)
                    if not raw.is_finite() or abs(raw.adjusted()) > 1000:
                        raise FoundryError("单元格数值超出支持范围")
                yield row, col, raw, kind, formula, self.formats[int(cell.get("s", 0))]

    def page(self, start_row=1, start_col=1, focus_range=None, height=DEFAULT_ROWS, width=DEFAULT_COLUMNS):
        limits = dict(min_row=1, min_col=1, max_row=self.max_row, max_col=self.max_column)
        focus = _resolve_range(self, focus_range) if focus_range else None
        bounds = {}
        for axis, first, count in (("row", start_row, height), ("col", start_col, width)):
            lo, hi = f"min_{axis}", f"max_{axis}"
            if type(first) is not int or not 1 <= first <= limits[hi]:
                raise FoundryError("invalid worksheet page")
            if focus:
                count = max(count, focus[hi]-focus[lo]+1)
                first = max(1, min((focus[lo]+focus[hi]-count+1)//2, limits[hi]-count+1))
            bounds[lo], bounds[hi] = first, min(limits[hi], first+count-1)
        top, bottom, left, right = (bounds[k] for k in ("min_row", "max_row", "min_col", "max_col"))
        merged = set()
        for m in self.merges:
            for r in range(max(top, m["min_row"]), min(bottom+1, m["min_row"]+m["row_span"])):
                for c in range(max(left, m["min_col"]), min(right+1, m["min_col"]+m["col_span"])):
                    merged.add((r, c))
        taken = {(r,c):(v,k,f,fmt) for r,c,v,k,f,fmt in self._cells(top,bottom,left,right)}
        cells = []
        for r in range(top, bottom+1):
            for c in range(left, right+1):
                value, kind, formula, fmt = taken.get((r,c), (None,"n",None,"General"))
                address = get_column_letter(c)+str(r)
                exact = {address:value} if isinstance(value,Decimal) else {}
                date = bool(exact and is_date_format(fmt))
                if date:
                    value = from_excel(float(value),self.epoch)
                cell = SimpleNamespace(row=r,column=c,coordinate=address,number_format=fmt,is_date=date,
                                       value=formula or value,data_type="f" if formula else kind)
                preview = _cell_preview(cell,value,exact,(r,c) in merged)
                if formula:
                    preview["display"] = preview["cached_value"] or ""
                elif date:
                    preview["display"] = _display(value)
                cells.append(preview)
        return dict(sheets=self.sheets,sheet=self.name,sheet_bounds=limits,bounds=bounds,range=_range_text(bounds),
                    focus_bounds=focus,merged_spans=self.merges,cells=cells,page_rows=height,page_columns=width)

    def find(self, text):
        query = text.casefold()
        matches = []
        for row,col,value,_,formula,_ in self._cells(1,self.max_row,1,self.max_column):
            if query in str(value if value is not None else "").casefold() or query in (formula or "").casefold():
                matches.append({"address":get_column_letter(col)+str(row),"row":row,"column":col})
                if len(matches) == 100:
                    break
        return matches

    def total(self, first, last, left, right):
        if not (1 <= first <= last <= self.max_row and 1 <= left <= right <= self.max_column):
            raise FoundryError("框选范围超出工作表")
        with localcontext() as ctx:
            ctx.prec = 64
            count, amount = 0, Decimal(0)
            for _,_,value,_,_,fmt in self._cells(first,last,left,right):
                if isinstance(value,Decimal) and not is_date_format(fmt):
                    count += 1
                    amount += value
        return {"sum":format(amount,"f"),"count":count}


def indexed_sheet(data: bytes, name: str | None) -> IndexedSheet:
    # The initial bridge preview requests the first sheet by position. Univer
    # then asks for the same sheet by name. Use a single indexed instance.
    if name is None:
        name = first_sheet(data)
    return _indexed(data, name)


@lru_cache(maxsize=2)
def first_sheet(data: bytes) -> str:
    try:
        with _open_xlsx_archive(data) as archive:
            links = {r.get("Id") for r in ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
                     if r.get("Type", "").endswith("/worksheet")}
            return next(row.attrib["name"] for row in ET.fromstring(archive.read("xl/workbook.xml")).iter(_NS+"sheet")
                        if row.get(_LINK) in links)
    except (StopIteration, KeyError, ValueError, BadZipFile, ET.ParseError) as exc:
        raise FoundryError("无法读取工作表的归档数据") from exc


@lru_cache(maxsize=2)
def _indexed(data: bytes, name: str) -> IndexedSheet:
    try:
        return IndexedSheet(data, name)
    except (KeyError, ValueError, IndexError, BadZipFile, ET.ParseError, InvalidOperation) as exc:
        raise FoundryError("无法读取工作表的归档数据") from exc


def univer_data(page, *, book_id, freeze=(0,0)):
    """Only literal cell values enter the grid. Keep formulas and unrounded values in the inspector."""
    rows, columns = {}, {}
    for cell in page["cells"]:
        exact = cell["exact"]
        if not cell["display"] and exact is None:
            continue
        numeric = exact is not None and cell["kind"] in ("number","formula") and not is_date_format(cell["number_format"])
        amount = Decimal(exact) if numeric else None
        if amount is not None and len(amount.as_tuple().digits) <= 15 and abs(amount.adjusted()) < 308:
            entry = {"v":float(exact),"t":2}
            if cell["number_format"] != "General":
                entry["s"] = {"n":{"pattern":cell["number_format"]}}
        elif amount is not None and amount != amount.to_integral_value() and cell["number_format"] != "General":
            # Avoid a lossy JS number. Render the inspector's formatted decimal
            # right-aligned (Univer HorizontalAlign.RIGHT), leaving XML and sums exact.
            entry = {"v": cell["display"], "t": 1, "s": {"ht": 3}}
        else:
            entry = {"v":exact if numeric else cell["display"],"t":1}
        if exact is not None and len(exact) > 14:
            columns[cell["column"]-1] = {"w":min(320, len(exact)*10+22)}
        rows.setdefault(cell["row"]-1,{})[cell["column"]-1] = entry
    bounds = page["sheet_bounds"]
    x,y = freeze
    sheet = dict(id="source",name=page["sheet"],columnCount=bounds["max_col"],rowCount=bounds["max_row"],
                 defaultColumnWidth=126,defaultRowHeight=27,cellData=rows,columnData=columns,
                 freeze=dict(xSplit=x,ySplit=y,startRow=y or -1,startColumn=x or -1),
                 mergeData=[dict(startRow=m["min_row"]-1,startColumn=m["min_col"]-1,
                                 endRow=m["min_row"]+m["row_span"]-2,endColumn=m["min_col"]+m["col_span"]-2)
                            for m in page["merged_spans"]])
    return dict(id=book_id,name="归档工作簿",locale="zhCN",appVersion="1.7.0",styles={},sheetOrder=["source"],
                sheets={"source":sheet})
