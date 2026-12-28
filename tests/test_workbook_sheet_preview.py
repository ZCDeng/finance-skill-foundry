from __future__ import annotations

import io
import json
import re
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import Workbook

from foundry.errors import FoundryError
from foundry.finance_files import FinanceFiles
from foundry.task import TaskStore, sha256_bytes
from foundry.workbook_preview import preview_workbook_sheet


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.title = "利润表"
    sheet["A1"] = "标题"
    sheet["O60"] = "=1+1"
    sheet["P60"] = "=O60*2"
    sheet["Q60"] = 123.456
    sheet["R60"] = "合并"
    sheet.merge_cells("R60:T61")
    sheet["AN100"] = "末尾"
    book.create_sheet("空表")
    data = io.BytesIO()
    book.save(data)
    path = tmp_path / "sample.xlsx"
    with ZipFile(data) as source, ZipFile(path, "w") as target:
        for name in source.namelist():
            value = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                value = re.sub(rb"1\+1</f><v(?:\s*/>|></v>)", b"1+1</f><v>2.00</v>", value)
                value = value.replace(b"<v>123.456</v>", b"<v>123.45600000000000001</v>")
            target.writestr(name, value)
    return path


def test_focus_is_centered_and_values_are_archival(workbook):
    page = preview_workbook_sheet(workbook, sheet_name="利润表", focus_range="$O$60:Q62")
    assert page["sheets"] == ["利润表", "空表"]
    assert page["sheet_bounds"] == dict(min_row=1, max_row=100, min_col=1, max_col=40)
    assert page["merged_spans"] == [dict(min_row=60, min_col=18, row_span=2, col_span=3)]
    bounds = page["bounds"]
    assert abs(bounds["min_row"] + bounds["max_row"] - 122) <= 1
    assert abs(bounds["min_col"] + bounds["max_col"] - 32) <= 1
    assert len(page["cells"]) == 40 * 12
    cells = {cell["address"]: cell for cell in page["cells"]}
    assert cells["O60"]["formula"] == "=1+1"
    assert cells["O60"]["exact"] == "2.00"
    assert float(cells["O60"]["cached_value"]) == 2
    assert cells["P60"]["formula"] == "=O60*2"
    assert cells["P60"]["cached_value"] is None
    assert not cells["P60"]["cached_value_available"]
    assert cells["Q60"]["exact"] == "123.45600000000000001"
    assert cells["S61"]["merged"]
    assert str(workbook.parent) not in json.dumps(page)


def test_sheet_edges_wide_focus_and_paging(workbook):
    assert preview_workbook_sheet(workbook, sheet_name="空表")["range"] == "A1:A1"
    assert preview_workbook_sheet(workbook, focus_range="AN100")["range"] == "AC61:AN100"
    assert preview_workbook_sheet(workbook, focus_range="A1:AN100")["range"] == "A1:AN100"
    assert preview_workbook_sheet(workbook, start_row=81, start_col=37)["range"] == "AK81:AN100"
    for spec in ({"sheet_name": "unknown"}, {"focus_range": "A0"}, {"focus_range": "A101"},
                 {"focus_range": "A1:B2,C1"}, {"start_col": 41}, {"start_row": -1}):
        with pytest.raises(FoundryError):
            preview_workbook_sheet(workbook, **spec)


def test_task_digest_integrity_and_symlinks(tmp_path, workbook):
    store = TaskStore(tmp_path / "store")
    task = store.create(title="August")
    files = FinanceFiles(task)
    data = workbook.read_bytes()
    digest = sha256_bytes(data)
    task.register_bytes(window_id="w", kind="export", data=data, ext=".xlsx", cause="test")
    spec = {"sha256": digest, "prefetch": True}
    result = files.sheet_preview(spec)
    assert result["source_hash"] == digest
    assert [page["sheet"] for page in result["prefetched"]] == ["空表"]
    for bad in ({"sha256": ".."}, {"sha256": "0" * 64}, {**spec, "path": str(workbook)}):
        with pytest.raises(FoundryError):
            files.sheet_preview(bad)
    with pytest.raises(FoundryError):
        FinanceFiles(store.create(title="other")).sheet_preview(spec)
    source = task.artifact_path(digest, ext=".xlsx")
    source.write_bytes(data + b"tampered")
    with pytest.raises(FoundryError):
        files.sheet_preview(spec)
    source.unlink()
    source.symlink_to(workbook)
    with pytest.raises(FoundryError):
        files.sheet_preview(spec)
