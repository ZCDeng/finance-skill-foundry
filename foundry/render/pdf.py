"""Print the validated layout in Chromium. Recover page-located text with PDFium."""
from __future__ import annotations

import html
import json
from threading import Lock

from foundry.errors import FoundryError

_pdfium = Lock()  # PDFium is not thread safe, even for separate documents.


def print_pdf(page, title: str, marker: str | None) -> bytes:
    header = f"{marker} · {title}"
    if marker:
        label = header if len(header) <= 96 else header[:95] + "…"
        # CSS string escaping is separate from the Playwright argument encoding.
        quoted = json.dumps(label, ensure_ascii=False).replace(r"\n", r"\A ").replace(r"\r", r"\A ")
        page.evaluate("""css => {
            const style = document.createElement('style');
            style.textContent = css;
            document.head.appendChild(style);
        }""", '@page {margin:20mm; @top-left {content: ' + quoted +
              ';color:#666;font:9pt "Noto Sans SC",sans-serif;}}')
    return page.pdf(
        format="A4", print_background=True, prefer_css_page_size=True, display_header_footer=True,
        margin={k: "20mm" for k in ("top", "bottom", "left", "right")},
        header_template='<div></div>' if marker else (
            '<div style="font:9pt sans-serif;margin:0 20mm;width:170mm;white-space:nowrap;'
            f'overflow:hidden;text-overflow:ellipsis;color:#666">{html.escape(title)}</div>'),
        footer_template='<div style="font:9pt sans-serif;width:100%;text-align:center;color:#666">'
                        '<span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    )


def extract_pages(data: bytes) -> list[str]:
    import pypdfium2 as pdfium

    with _pdfium:
        try:
            with pdfium.PdfDocument(data) as pdf:
                if len(pdf) > 500:
                    raise FoundryError("PDF 超过 500 页，请分段导入。")
                pages = []
                total = 0
                for page in pdf:
                    try:
                        text_page = page.get_textpage()
                        total += text_page.count_chars()
                        if total > 1_000_000:
                            raise FoundryError("PDF 正文超过容量，请分段导入。")
                        pages.append(text_page.get_text_bounded().strip())
                    finally:
                        page.close()
                return pages
        except pdfium.PdfiumError as exc:
            raise FoundryError("无法读取 PDF，请确认文件完整且未加密。") from exc
