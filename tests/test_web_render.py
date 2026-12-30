"""W4 end-to-end fixtures, including the actual Word package, PDF and workbook."""
import base64
from io import BytesIO
import json
import os
from zipfile import ZipFile

from fastapi.testclient import TestClient
from openpyxl import load_workbook
from PIL import Image
import pytest

from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError
from foundry.render import host, ocr_http
from foundry.render.pdf import extract_pages
from foundry.report_documents import report_document_from_markdown_body, report_document_markdown
from foundry.task import TaskStore
from foundry.web.app import create_app
from web_helpers import call, client
from test_dashboard_snapshot import _model
from test_dashboard_snapshot import board as dashboard_fixture  # noqa: F401 - pytest fixture
from test_report_visuals import document, quantitative

BODY = """# 华宸经营报告

预算差异见附注[^n1]。

| 项目 | 金额 |
| --- | --- |
| 营业利润 | -98,765.43 |
| 合计 | 125,012.20 |

[^n1]: 含税口径，未抵销。
"""


@pytest.fixture
def report(tmp_path, monkeypatch):
    monkeypatch.delenv("FOUNDRY_OCR_URL", raising=False)
    task = TaskStore(tmp_path).create(title="华宸")
    store = AnalysisStore(task)
    draft = store.save_draft({"title": "华宸经营报告", "document": report_document_from_markdown_body(BODY)})
    return client(tmp_path), task, draft


def _browser():
    if os.environ.get("FOUNDRY_RENDER_SOCKET"):
        return
    from foundry.render.worker import ROOT
    if not (ROOT / "app/node_modules/.bin/rolldown").exists():
        pytest.skip("Install app dependencies or configure the isolated render container")


def _ok(response):
    assert response.status_code == 200, response.text[:300]
    return response.json()


@pytest.mark.parametrize("fmt", ["md", "xlsx", "docx", "html", "pdf"])
def test_five_format_round_trip(report, fmt):
    if fmt in ("pdf", "html"):
        _browser()
    c, task, draft = report
    path = f"/api/tasks/{task.id}/reports"
    info = _ok(call(c, "analysisExport", task.id, draft["id"], fmt, "management"))
    assert info["projection_hash"] == AnalysisStore(task).report_projection(draft["id"])["projection_hash"]
    assert task.id not in info["path"]
    data = c.get(info["download_url"]).content
    assert c.get("/api/files", params={"path": info["path"]}).content == data
    parsed = _ok(c.post(path + "/import", files={"file": ("业务报告." + fmt, data)}))
    assert parsed["source"]["sha256"] == info["sha256"]
    original = _ok(call(c, "reportSource", task.id, parsed["source"]["id"]))
    assert base64.b64decode(original["data_base64"]) == data
    body = json.dumps(parsed["document"], ensure_ascii=False)
    assert all(v in body for v in ("-98,765.43", "125,012.20", "含税口径"))
    if fmt == "xlsx":
        book = load_workbook(BytesIO(data))
        cells = [c for c in book["财务表格"]["E"] if c.value == "-98,765.43"]
        assert cells and cells[0].font.color.rgb == "FF94463D"
        assert "含税口径" in book["附注"]["B2"].value
        reread = _ok(call(c, "reportImport", task.id,
                          {"sourceId": parsed["source"]["id"], "sheet": "财务表格", "range": "A1:E7"}))
        assert "-98,765.43" in str(reread["document"])
    if fmt == "docx":
        with ZipFile(BytesIO(data)) as package:
            xml = package.read("word/document.xml").decode()
            assert 'w:val="94463D"' in xml and 'w:tblHeader' in xml
            assert 'w:top="1134"' in xml and "superscript" in xml
            assert "PAGE" in package.read("word/footer1.xml").decode()
            assert package.read("word/fontTable.xml").count(b"embedRegular") == 2
    if fmt == "html":
        assert 'class="num neg"' in data.decode() and "IBM Plex Mono" in data.decode()
    if fmt == "pdf":
        assert ocr_http.UNCONFIGURED in parsed["warnings"]
        assert all("分析草稿·待复核" in page for page in extract_pages(data))
        assert all(n["attrs"]["page"] for n in parsed["document"]["content"])
        import pypdfium2
        with pypdfium2.PdfDocument(data) as pdf:
            rgb = pdf[0].render(scale=2).to_pil().convert("RGB")
            assert any(color == (148, 70, 61) for _, color in rgb.getcolors(rgb.width * rgb.height))
    if fmt in {"docx", "html", "md"}:
        markdown = report_document_markdown(parsed["document"])
        assert "[^n1]: 含税口径" in markdown and "预算差异见附注[^n1]" in markdown


def test_import_inert_source_binding_and_rejections(report):
    c, task, _ = report
    path = f"/api/tasks/{task.id}/reports"
    text = '<script>danger()</script><img src="file:///etc/passwd"><p>自有资金</p><a href="javascript:bad()">文字</a>'
    handle = _ok(c.post("/api/files", files={"file": ("参考.html", text)}))
    result = _ok(call(c, "reportImport", task.id, handle))
    body = report_document_markdown(result["document"])
    assert result["warnings"] and "自有资金" in body and all(s not in body for s in ("danger", "file:", "javascript:"))
    for opts in [{"path": "/etc/passwd"}, {"sourceId": "../x"}, {"ocr": 1}, {"path": handle["path"], "sourceId": "a"*32}]:
        assert call(c, "reportImport", task.id, opts).status_code in (404, 422)
    assert c.post(path + "/export", json={"format": "txt", "id": "0"*32}).status_code == 422
    assert c.post(path + "/preview", json={"document": {}, "title": 1}).status_code == 422
    assert c.post(path + "/import", files={"file": ("bad.docx", b"broken")}).status_code == 422
    assert c.post(path + "/import", files={"file": ("bad.pdf", b"broken")}).status_code == 422
    other = task.store.create(title="另一任务")
    assert call(c, "reportSource", other.id, result["source"]["id"]).status_code == 422


def test_read_only_user_cannot_import_preview_or_download(tmp_path):
    account = {"id": "guest", "workspace": "ws", "role": "viewer"}
    c = TestClient(create_app(tmp_path, accounts={"key": account}))
    session = _ok(c.get("/api/session", headers={"Authorization": "Bearer key"}))
    c.headers["X-CSRF-Token"] = session["csrfToken"]
    for method in ("reportPreview", "reportImport", "reportSource", "analysisExport", "dashboardExport"):
        assert call(c, method, "a"*32, {}).status_code == 403
    assert c.get("/api/tasks/x/reports/download/" + "a"*64 + "/pdf").status_code == 403


def test_cancellation_is_local_and_cannot_interrupt_a_commit():
    key = ("workspace", "user", "task")
    with pytest.raises(FoundryError, match="已取消"):
        with host.converting(key) as job:
            job.step("解析文稿结构")
            assert host.status(key)["phase"] == "解析文稿结构"
            assert not host.status(("workspace", "other", "task"), cancel=True)["cancelled"]
            assert host.status(key, cancel=True)["cancelled"]
            job.step("保存", commit=True)
    assert not host.status(key)["phase"]
    with host.converting(key) as job:
        job.step("保存", commit=True)
        assert host.status(key, cancel=True) == {"cancelled": False, "finishing": True}


def test_server_ocr_keeps_original_and_ignores_sidecars(report, monkeypatch):
    from contextlib import contextmanager
    import httpx

    c, task, _ = report
    monkeypatch.setenv("FOUNDRY_OCR_URL", "http://configured.invalid/recognize")
    monkeypatch.setattr("foundry.render.pdf.extract_pages", lambda data: ["原始文字", ""])
    result = {"ok": True, "markdown": "发票金额 500.22"}

    @contextmanager
    def request(method, url, **kwargs):
        assert url == os.environ["FOUNDRY_OCR_URL"] and kwargs["files"]["file"][1] == b"%PDF-test"
        assert not kwargs["follow_redirects"]
        yield httpx.Response(200, json=result, request=httpx.Request(method, url))

    monkeypatch.setattr(ocr_http.httpx, "stream", request)
    data = _ok(c.post(f"/api/tasks/{task.id}/reports/import", files={"file": ("扫描.pdf", b"%PDF-test")}))
    nodes = data["document"]["content"]
    assert nodes[0]["attrs"]["page"] == "1" and "原始文字" in str(nodes[0])
    assert "500.22" in str(nodes[-1]) and "page" not in nodes[-1]["attrs"]
    result.update(partial=True, sidecar_path="/etc/passwd")
    assert ocr_http.recognize(b"%PDF-test")[0] == ""


def test_png_for_word_preserves_visual_and_embeds_image(report):
    _browser()
    from foundry.render.docx_export import export_docx

    content = document(quantitative())
    binary = export_docx({"title": "分区", "content_mode": "audit", "document": content})
    with ZipFile(BytesIO(binary)) as archive:
        png = archive.read("word/media/image1.png")
        assert Image.open(BytesIO(png)).width >= 1000
        assert "归档图" in archive.read("word/document.xml").decode()


def test_real_dashboard_capture_and_download(dashboard_fixture):  # noqa: F811
    _browser()
    task, manager, run, saved = dashboard_fixture
    c = client(task.store.var_root)
    model = _model(manager, saved, run)
    for fmt in ("pdf", "pptx", "xlsx"):
        result = _ok(call(c, "dashboardExport", task.id, fmt, model))
        data = c.get(result["download_url"]).content
        assert data == c.get("/api/files", params={"path": result["path"]}).content
        if fmt == "pdf":
            pages = extract_pages(data)
            assert len(pages) == 1 and "华宸物业" in pages[0]
        elif fmt == "pptx":
            with ZipFile(BytesIO(data)) as archive:
                png = next(name for name in archive.namelist() if name.endswith(".png"))
                assert Image.open(BytesIO(archive.read(png))).size == (2246, 1588)
        else:
            assert "看板快照" in load_workbook(BytesIO(data)).sheetnames
