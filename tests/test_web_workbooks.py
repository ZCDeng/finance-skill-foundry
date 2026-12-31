from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from foundry.analysis import AnalysisStore
from foundry.task import TaskStore
from foundry.web.deps import Principal, principal
from foundry.web.routes import workbooks
from foundry.workbook_preview import preview_workbook_sheet
from foundry.workbook_tiles import indexed_sheet, univer_data


def book_bytes(*, uncached=True):
    wb = Workbook()
    ws = wb.active
    ws.title = "11·城市公司明细表"
    ws.freeze_panes = "B2"
    ws.merge_cells("A1:C1")
    ws["A1"] = "城市公司收入"
    ws["B2"] = 347
    ws["B2"].number_format = '#,##0.00'
    ws["C3"] = "=B2*2"
    ws["D4"] = 123456789
    if uncached:
        ws["A5"] = "=B3"
    buf = BytesIO()
    wb.save(buf)
    edited = BytesIO()
    with ZipFile(buf) as source, ZipFile(edited, "w", compression=ZIP_DEFLATED) as dest:
        for name in source.namelist():
            data = source.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = data.replace(b'<f>B2*2</f><v></v>', b'<f>B2*2</f><v>694</v>')
                data = data.replace(b'>123456789<', b'>123456789012345678<')
            dest.writestr(name, data)
    return edited.getvalue()


def test_archive_and_univer_match_without_executable_formulas():
    source = book_bytes()
    sheet = indexed_sheet(source, "11·城市公司明细表")
    page = sheet.page(focus_range="C3")
    old = preview_workbook_sheet(source, focus_range="C3")
    assert page["focus_bounds"] == old["focus_bounds"]
    for current, previous in zip(page["cells"], old["cells"], strict=True):
        for key in ["formula", "cached_value", "exact", "number_format", "merged"]:
            assert current[key] == previous[key]
    snapshot = univer_data(page, book_id="archive", freeze=sheet.freeze)["sheets"]["source"]
    assert snapshot["freeze"]["xSplit"] == snapshot["freeze"]["ySplit"] == 1
    assert snapshot["mergeData"] == [dict(startRow=0, endRow=0, startColumn=0, endColumn=2)]
    cells = snapshot["cellData"]
    assert cells[1][1]["s"]["n"]["pattern"] == '#,##0.00'
    assert cells[2][2] == {"t": 2, "v": 694}
    assert cells[3][3] == {"t": 1, "v": "123456789012345678"}
    assert 4 not in cells
    assert sheet.total(1, 4, 1, 4) == {"sum": "123456789012346719", "count": 3}
    assert sheet.find("城市公司") == [dict(row=1, column=1, address="A1")]


def test_read_only_grid_does_not_accept_writes(tmp_path):
    var = tmp_path / "var"
    task = TaskStore(var).create(title="只读底表")
    file = tmp_path / "ledger.xlsx"
    file.write_bytes(book_bytes(uncached=False))
    dataset = AnalysisStore(task).add_dataset(file, name="套表")
    app = FastAPI()
    app.include_router(workbooks.router)
    app.dependency_overrides[principal] = lambda: Principal(var, "tester")
    url = f'/tasks/{task.id}/workbooks/{dataset["source_hash"]}'
    with TestClient(app) as client:
        page = client.get(url, params={"sheet": "11·城市公司明细表", "focus": "C3"})
        assert page.status_code == 200, page.text
        assert page.json()["inspect"]["C3"]["exact"] == "694"
        for method in ("POST", "PUT", "DELETE", "PATCH"):
            assert client.request(method, url, json={"value": 4}).status_code == 405
        assert client.get(url, params={"sheet":"11·城市公司明细表"}).json()["inspect"]["C3"]["exact"] == "694"


def test_chart_preview_has_no_side_effects_and_pin_saves_a_real_run(tmp_path):
    user = Principal(tmp_path / "var", "tester")
    task = TaskStore(user.var).create(title="比较城市")
    store = AnalysisStore(task)
    path = tmp_path / "income.csv"
    path.write_text("city,income\nA,120\nB,112\nA,15\n", encoding="utf-8")
    dataset = store.add_dataset(path, name="收入")
    form = workbooks.Chart(dataset=dataset["id"], dimension="city", measure="income", theme="finance")
    from foundry.errors import FoundryError
    with pytest.raises(FoundryError):
        workbooks.preview_chart(task.id, form.model_copy(update={"measure":"missing"}), user)
    rows = workbooks.preview_chart(task.id, form, user)["rows"]
    assert [int(r["amount"]) for r in rows] == [135, 112]
    assert not store._list("runs") and not store._list("analyses")
    result = workbooks.pin_chart(task.id, form, user)
    assert store.get_run(result["run_id"])["analysis_id"] == result["analysis_id"]
    assert workbooks.FinanceStore(task)._dashboard()["cards"][0]["run_id"] == result["run_id"]


def test_bridge_first_page_and_univer_reuse_one_readonly_index(tmp_path):
    from web_helpers import call, client, create
    data = book_bytes(uncached=False)
    source = tmp_path / "表格.xlsx"
    source.write_bytes(data)
    c = client(tmp_path)
    task = TaskStore(tmp_path).get(create(c))
    dataset = AnalysisStore(task).add_dataset(source, name=source.name)
    result = call(c, "previewOpen", task.id, dataset["source_hash"], ".xlsx")
    assert result.status_code == 200, result.text[:200]
    page = result.json()["page"]
    assert indexed_sheet(data, None) is indexed_sheet(data, page["sheet"])
    assert next(item["exact"] for item in page["cells"] if item["row"] == 3 and item["column"] == 3) == "694"


def test_univer_formats_long_decimals_without_rounding_the_archived_value():
    book = Workbook()
    sheet = book.active
    sheet["A1"] = 12345
    sheet["A1"].number_format = "#,##0.00;[Red]-#,##0.00"
    sheet["B1"] = 23456
    sheet["B1"].number_format = "0.00%"
    sheet["C1"] = 34567
    sheet["C1"].number_format = "#,##0.00"
    source, result = BytesIO(), BytesIO()
    book.save(source)
    with ZipFile(source) as archive, ZipFile(result, "w", compression=ZIP_DEFLATED) as out:
        for name in archive.namelist():
            data = archive.read(name)
            if name == "xl/worksheets/sheet1.xml":
                data = data.replace(b">12345<", b">9203.590399999999<")
                data = data.replace(b">23456<", b">0.9015607752862741<")
                data = data.replace(b">34567<", b">123456789012345678<")
            out.writestr(name, data)
    page = indexed_sheet(result.getvalue(), sheet.title).page()
    cells = univer_data(page, book_id="archive")["sheets"]["source"]["cellData"][0]
    assert cells[0]["v"] == "9,203.59"
    assert cells[1]["v"] == "90.16%"
    assert cells[2]["v"] == "123456789012345678"
    assert page["cells"][0]["exact"] == "9203.590399999999"
    assert page["cells"][1]["exact"] == "0.9015607752862741"
