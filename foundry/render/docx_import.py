"""Read the semantic parts of a Word package without resolving any external resource."""
from __future__ import annotations

import base64
from io import BytesIO
import re
from zipfile import BadZipFile, ZipFile

from docx.oxml.ns import qn
from lxml import etree as ET

from foundry.errors import FoundryError
from foundry.report_documents import MAX_IMAGE_DATA_URL

from .imports import _LINK


def _xml(package, name):
    parser = ET.XMLParser(load_dtd=False, resolve_entities=False, no_network=True)
    root = ET.fromstring(package.read("word/" + name), parser)
    if root.getroottree().docinfo.doctype:
        raise FoundryError("Word 文稿不允许包含 DTD。")
    return root


def _value(node, tag, default=""):
    item = node.find(qn("w:" + tag))
    return item.get(qn("w:val"), default) if item is not None else default


def _paragraph(p, relationships, package, warnings):
    children = []
    style = p.find(qn("w:pPr"))
    name = _value(style, "pStyle") if style is not None else ""
    heading = re.fullmatch(r"(?:Heading|标题)\s*([1-6])", name, re.I)
    for run in p.iter(qn("w:r")):
        marks = []
        props = run.find(qn("w:rPr"))
        if props is not None:
            for key, kind in (("b", "bold"), ("i", "italic"), ("strike", "strike"), ("u", "underline")):
                if props.find(qn("w:" + key)) is not None and _value(props, key) not in ("0", "false", "none"):
                    marks.append({"type": kind})
        if run.getparent().tag == qn("w:hyperlink"):
            href = relationships.get(run.getparent().get(qn("r:id")), "")
            if _LINK.fullmatch(href):
                marks.append({"type": "link", "attrs": {"href": href}})
        for part in run:
            if part.tag == qn("w:t") and part.text:
                text = part.text
                if props is not None and _value(props, "vertAlign") == "superscript":
                    text = re.sub(r"^\[([a-zA-Z0-9_.:-]+)\]$", r"[^\1]", text)
                children.append({"type": "text", "text": text, "marks": marks})
            elif part.tag == qn("w:tab"):
                children.append({"type": "text", "text": "\t"})
            elif part.tag == qn("w:br"):
                if part.get(qn("w:type")) == "page" and not children:
                    return {"type": "reportPageBreak"}
                children.append({"type": "hardBreak"})
            elif part.tag == qn("w:footnoteReference"):
                children.append({"type": "text", "text": "[^" + part.get(qn("w:id"), "") + "]"})
            elif part.tag == qn("w:drawing"):
                for image in part.iter(qn("a:blip")):
                    target = relationships.get(image.get(qn("r:embed")), "")
                    match = re.fullmatch(r"media/[^/\\]+\.(png|jpe?g)", target, re.I)
                    if match and "word/" + target in package.NameToInfo:
                        blob = package.read("word/" + target)
                        mime = "png" if match[1].lower() == "png" else "jpeg"
                        url = f"data:image/{mime};base64," + base64.b64encode(blob).decode()
                        if len(url) <= MAX_IMAGE_DATA_URL:
                            children.append({"type": "image", "attrs": {"src": url}})
                            continue
                    warnings.append("外部或超限图片未载入，请对照原件核对。")
    if name == "FoundryNote" and children:
        label = children.pop(0).get("text", "").strip().strip("[]^")
        return {"type": "reportNote", "attrs": {"id": label},
                "content": [{"type": "paragraph", "content": children}]}
    if heading:
        return {"type": "heading", "attrs": {"level": int(heading[1])}, "content": children}
    para = {"type": "paragraph", "content": children}
    if name.startswith(("ListBullet", "ListNumber")) or (style is not None and style.find(qn("w:numPr")) is not None):
        return {"type": "bulletList" if name.startswith("ListBullet") else "orderedList",
                "content": [{"type": "listItem", "content": [para]}]}
    return para


def _table(table, paragraph):
    rows = []
    for tr in table.findall(qn("w:tr")):
        cells = []
        for tc in tr.findall(qn("w:tc")):
            props = tc.find(qn("w:tcPr"))
            span = int(_value(props, "gridSpan", "1")) if props is not None else 1
            paragraphs = []
            for p in tc.findall(qn("w:p")):
                paragraphs.append({"type": "paragraph", "content": paragraph(p).get("content", [])})
            cells.append({"type": "tableCell" if rows else "tableHeader", "attrs": {"colspan": span},
                          "content": paragraphs})
        rows.append({"type": "tableRow", "content": cells})
    return {"type": "table", "content": rows}


def import_docx(data, warnings):
    warnings.append("Word 导入采用语义转换；复杂版面、页眉页脚、文本框和分页位置可能损失，需复核。")
    try:
        with ZipFile(BytesIO(data)) as package:
            links = {}
            if "word/_rels/document.xml.rels" in package.NameToInfo:
                links = {r.get("Id"): r.get("Target", "") for r in _xml(package, "_rels/document.xml.rels")}

            def paragraph(p):
                return _paragraph(p, links, package, warnings)

            body = _xml(package, "document.xml").find(qn("w:body"))
            if body is None:
                raise FoundryError("Word 文稿缺少正文。")
            nodes = []
            for child in body:
                if child.tag == qn("w:p"):
                    node = paragraph(child)
                    if nodes and node["type"] in ("bulletList", "orderedList") and nodes[-1]["type"] == node["type"]:
                        nodes[-1]["content"].extend(node["content"])
                    else:
                        nodes.append(node)
                elif child.tag == qn("w:tbl"):
                    nodes.append(_table(child, paragraph))
            if "word/footnotes.xml" in package.NameToInfo:
                for note in _xml(package, "footnotes.xml").findall(qn("w:footnote")):
                    if note.get(qn("w:type"), "normal") == "normal":
                        nodes.append({"type": "reportNote", "attrs": {"id": note.get(qn("w:id"))},
                                      "content": [paragraph(p) for p in note.findall(qn("w:p"))]})
            return {"content": nodes}
    except (BadZipFile, KeyError, ET.XMLSyntaxError, RuntimeError, OSError) as exc:
        raise FoundryError("无法读取 Word 文稿，请检查原件。") from exc
