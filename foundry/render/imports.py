"""Inert conversion of untrusted originals into validated, task-owned report nodes."""
from __future__ import annotations

import re

from foundry.errors import FoundryError
from foundry.report_documents import MAX_IMAGE_DATA_URL, report_document_from_markdown_body, validate_report_document

_IMAGE = re.compile(r"data:image/(?:png|jpeg);base64,[a-zA-Z0-9+/=]+")
_LINK = re.compile(r"(?:https?|mailto):[^\s]+|#[A-Za-z0-9_.:-]+")


def _paragraph(value):
    return {"type": "paragraph", "content": [{"type": "text", "text": value}]}


def _image(src, warnings):
    if len(src) <= MAX_IMAGE_DATA_URL and _IMAGE.fullmatch(src):
        return True
    warnings.append("外部、超限或不支持的图片未载入，请对照原件核对。")
    return False


def _markdown(text, warnings):
    def replace(match):
        if _image(match[2], warnings):
            return match[0]
        return match[1]

    text = re.sub(r'^!\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)$', replace, text, flags=re.M)
    return report_document_from_markdown_body(text)


def _html(text, warnings):
    from bs4 import BeautifulSoup, Comment, NavigableString

    soup = BeautifulSoup(text, "html.parser")
    if soup.find(["script", "iframe", "object", "embed", "form"]) or soup.find(
        lambda node: any(a.startswith("on") for a in node.attrs)
    ):
        warnings.append("已移除脚本、表单和活动内容。")
    for tag in soup.select("head,script,style,noscript,iframe,object,embed,form,svg,template"):
        tag.decompose()
    if soup.select_one("figure.report-visual"):
        warnings.append("导入的图表已保留为精确数据与说明；请在本任务内重新绑定计算后插入。")
    for tag in soup.select(".report-visual-data summary"):
        tag.decompose()

    marks = {"strong": "bold", "b": "bold", "i": "italic", "em": "italic",
             "s": "strike", "del": "strike", "u": "underline", "code": "code"}

    def inline(parent, styles=()):
        result = []
        for tag in parent.children:
            if isinstance(tag, Comment):
                continue
            if isinstance(tag, NavigableString):
                value = re.sub(r"\s+", " ", str(tag))
                result.append({"type": "text", "text": value, **({"marks": list(styles)} if styles else {})})
            elif tag.name == "br":
                result.append({"type": "hardBreak"})
            elif tag.name == "img":
                src = tag.get("src", "")
                if _image(src, warnings):
                    result.append({"type": "image", "attrs": {"src": src, "alt": tag.get("alt", "")[:300],
                                                              "title": tag.get("title", "")[:300]}})
            elif tag.name == "sup" and "report-note-ref" in tag.get("class", []):
                label = tag.get("data-note-id") or tag.get_text(strip=True).strip("[]^")
                result.append({"type": "text", "text": f"[^{label}]"})
            else:
                extra = ()
                if tag.name in marks:
                    extra = ({"type": marks[tag.name]},)
                elif tag.name == "a" and _LINK.fullmatch(tag.get("href", "")):
                    extra = ({"type": "link", "attrs": {"href": tag["href"]}},)
                result.extend(inline(tag, styles + extra))
        return result

    def table(tag):
        attrs = {}
        if tag.caption:
            attrs["caption"] = tag.caption.get_text(strip=True)
        if tag.parent.name == "figure":
            meta = [p.get_text(strip=True) for p in tag.parent.select(".table-meta")]
            if meta and meta[-1] != "续表":
                attrs.update(zip(("period", "currency", "unit"), meta[-1].split(" / ")))
        rows = []
        for tr in tag.find_all("tr"):
            cells = []
            for cell in tr.find_all(["td", "th"], recursive=False):
                spans = {k: int(cell[k]) for k in ("colspan", "rowspan") if cell.get(k, "").isdigit()}
                if "num" in cell.get("class", []) or re.search(r"text-align:\s*right", cell.get("style", "")):
                    spans["textAlign"] = "right"
                cells.append({"type": "tableHeader" if cell.name == "th" else "tableCell", "attrs": spans,
                              "content": [{"type": "paragraph", "content": inline(cell)}]})
            rows.append({"type": "tableRow", "content": cells})
        return {"type": "table", "attrs": attrs, "content": rows}

    def blocks(parent):
        for tag in parent.children:
            if isinstance(tag, Comment):
                continue
            if isinstance(tag, NavigableString):
                if tag.strip():
                    yield _paragraph(tag.strip())
                continue
            name, classes = tag.name, tag.get("class", [])
            if name == "table":
                yield table(tag)
            elif name == "figure" and "financial-table" in classes and tag.table:
                yield table(tag.table)
            elif name == "aside" and "report-note" in classes:
                note = tag.get("data-note-id") or (tag.sup.get_text(strip=True) if tag.sup else "1")
                if tag.sup:
                    tag.sup.decompose()
                yield {"type": "reportNote", "attrs": {"id": note},
                       "content": [{"type": "paragraph", "content": inline(p)} for p in tag.find_all("p") or [tag]]}
            elif name in ("ul", "ol"):
                yield {"type": "orderedList" if name == "ol" else "bulletList",
                       "content": [{"type": "listItem", "content": list(blocks(li))}
                                   for li in tag.find_all("li", recursive=False)]}
            elif name == "hr" or "report-page-break" in classes:
                yield {"type": "horizontalRule" if name == "hr" else "reportPageBreak"}
            elif name == "pre":
                yield {**_paragraph(tag.get_text()), "type": "codeBlock"}
            elif name == "blockquote":
                yield {"type": "blockquote", "content": list(blocks(tag))}
            elif re.fullmatch("h[1-6]", name):
                yield {"type": "heading", "attrs": {"level": int(name[1])}, "content": inline(tag)}
            elif name == "img":
                if _image(tag.get("src", ""), warnings):
                    yield {"type": "image", "attrs": {"src": tag["src"], "alt": tag.get("alt", "")[:300]}}
            elif name == "p" or name == "figcaption":
                yield {"type": "paragraph", "content": inline(tag)}
            else:
                yield from blocks(tag)

    article = soup.select_one(".report-body")
    metadata = {}
    kicker = soup.select_one(".report-cover .report-kicker")
    if kicker:
        values = kicker.get_text(strip=True).split(" / ")
        if len(values) == 4:
            metadata = dict(zip(("company", "period", "currency", "unit"), values))
    return {"content": list(blocks(article or soup.body or soup)), "metadata": metadata}


def _pdf(data, source, warnings, job):
    from .ocr_http import recognize
    from .pdf import extract_pages

    warnings.append("PDF 导入按可选择文字抽取；复杂表格、扫描页和跨栏顺序需复核。")
    nodes = []
    for number, page in enumerate(extract_pages(data), 1):
        if not page:
            warnings.append(f"第 {number} 页未识别到可选择文字，可能需要 OCR 重试。")
        for line in page.splitlines():
            if line.strip():
                nodes.append({**_paragraph(line), "attrs": {"page": str(number)}})
    if job:
        job.step("检查 OCR 识别服务")
    text, warning = recognize(data)
    warnings.append(warning)
    if text:
        try:
            extra = _markdown(text, warnings)["content"]
            draft = [*nodes, {**_paragraph("OCR 补充草稿（页码未知，需核对）"), "type": "heading",
                               "attrs": {"level": 2}}, *extra]
            validate_report_document({"schema_version": 1, "template_version": "annual-v1", "content": draft})
            nodes = draft
            warnings.append("OCR 未提供逐页定位；已保留原页抽取内容，补充草稿需与原 PDF 核对后采用。")
        except (FoundryError, ValueError, RecursionError):
            warnings.append("OCR 补充草稿无法导入；已保留原页和可提取文字。")
    return {"content": nodes}


def convert(data: bytes, source: dict, *, ocr=False, job=None):
    fmt = source["format"]
    warnings = []
    try:
        if fmt == "pdf":
            # As in ReportHost, PDF extraction always needs review and therefore
            # tries the optional adapter even without an explicit OCR retry.
            doc = _pdf(data, source, warnings, job)
        elif fmt == "docx":
            from .docx_import import import_docx
            doc = import_docx(data, warnings)
        elif fmt == "html":
            doc = _html(data.decode("utf-8-sig"), warnings)
        elif fmt == "md":
            doc = _markdown(data.decode("utf-8-sig"), warnings)
        else:
            raise FoundryError("不支持的文稿格式。")
        title = source["name"]
        for node in doc["content"]:
            node.setdefault("attrs", {})["source_id"] = source["id"]
            if title == source["name"] and node["type"] == "heading":
                title = "".join(n.get("text", "") for n in node.get("content", []))[:300] or title
        document = validate_report_document(
            {**doc, "schema_version": 1, "template_version": "annual-v1", "sources": [source]},
            registered_source_ids={source["id"]},
        )
    except (ValueError, TypeError, RecursionError, KeyError, IndexError) as exc:
        raise FoundryError("文稿结构无效或超过容量。") from exc
    return {"source": source, "document": document, "title": title,
            "warnings": list(dict.fromkeys(warnings)), "needsReview": bool(warnings)}
