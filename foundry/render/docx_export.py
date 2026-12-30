"""A4 Word export with editable text, tables, source receipts and embedded fonts."""
from __future__ import annotations

import base64
from io import BytesIO
import re
import uuid

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from lxml import etree as ET
from PIL import Image

from foundry.errors import FoundryError
from foundry.report_documents import negative_figure
from foundry.report_visuals import document_visuals, visual_pngs

from .report_html import RECEIPT
from .worker import font_path

SANS = "Noto Sans SC"
MONO = "IBM Plex Mono"
NEGATIVE = RGBColor.from_string("94463D")


def _fonts(doc):
    # OOXML embedded font parts use a per-font GUID and the obfuscated-font content type.
    table = doc.part.part_related_by(RT.FONT_TABLE)
    root = parse_xml(table.blob)
    for i, (family, name) in enumerate(((SANS, "noto-sans-sc/NotoSansSC-report.ttf"),
                                         (MONO, "ibm-plex-mono/IBMPlexMono-Regular.ttf"))):
        key = uuid.uuid4()
        data = bytearray(font_path(name).read_bytes())
        for j, mask in enumerate(key.bytes[::-1] * 2):
            data[j] ^= mask
        part = Part(PackURI(f"/word/fonts/font{i}.odttf"),
                    "application/vnd.openxmlformats-officedocument.obfuscatedFont", bytes(data), doc.part.package)
        font = ET.SubElement(root, qn("w:font"), {qn("w:name"): family})
        ET.SubElement(font, qn("w:embedRegular"), {
            qn("r:id"): table.relate_to(part, RT.FONT), qn("w:fontKey"): "{" + str(key).upper() + "}"})
    table._blob = ET.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)


def _field(p, code):
    item = OxmlElement("w:fldSimple")
    item.set(qn("w:instr"), code)
    p._p.append(item)


def _text(node):
    return node.get("text", "") + "".join(_text(n) for n in node.get("content", []))


def _picture(p, data, label):
    try:
        with Image.open(BytesIO(data)) as im:
            if im.format not in {"JPEG", "PNG"} or im.width * im.height > 24_000_000:
                raise FoundryError("图片格式或尺寸无效。")
            width = min(165, 220 * im.width / im.height)
            im.verify()
        shape = p.add_run().add_picture(BytesIO(data), width=Mm(width))
        shape._inline.docPr.set("descr", label)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise FoundryError("文稿含损坏或过大的图片。") from exc


def _inline(p, nodes, *, figure=False, red=False, bold=False):
    for node in nodes:
        kind = node["type"]
        if kind == "image":
            attrs = node["attrs"]
            _picture(p, base64.b64decode(attrs["src"].split(",", 1)[1]), attrs.get("alt", ""))
        elif kind == "hardBreak":
            p.add_run().add_break()
        elif kind == "text":
            marks = {m["type"]: m.get("attrs") for m in node.get("marks", [])}
            text = node["text"]
            tokens = [text] if figure else re.split(r"(\[\^[A-Za-z0-9_.:-]+\]|[\d%]+)", text)
            for token in filter(None, tokens):
                note = token.startswith("[^") and token.endswith("]")
                run = p.add_run(token.replace("[^", "[", 1) if note else token)
                run.font.name = MONO if figure or re.fullmatch(r"[\d%]+", token) or "code" in marks else SANS
                run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), SANS)
                if note:
                    run.font.superscript = True
                if red:
                    run.font.color.rgb = NEGATIVE
                if bold or "bold" in marks:
                    run.bold = True
                if "italic" in marks:
                    run.italic = True
                if "underline" in marks:
                    run.underline = True
                if "strike" in marks:
                    run.font.strike = True
                if "link" in marks:
                    href = marks["link"]["href"]
                    link = OxmlElement("w:hyperlink")
                    if href.startswith("#"):
                        link.set(qn("w:anchor"), href[1:])
                    else:
                        link.set(qn("r:id"), p.part.relate_to(href, RT.HYPERLINK, is_external=True))
                    link.append(run._r)
                    p._p.append(link)
        else:
            _inline(p, node.get("content", []), figure=figure, red=red, bold=bold)


def _table(doc, node):
    attrs = node.get("attrs", {})
    caption = " / ".join(attrs[k] for k in ("caption", "period", "currency", "unit") if attrs.get(k))
    if caption:
        doc.add_paragraph(caption, "Caption")
    rows = [row.get("content", []) for row in node.get("content", [])]
    width = max(map(len, rows), default=0)
    for start in range(1, max(2, width), 5):
        if not width:
            break
        if start > 1:
            doc.add_paragraph("续表", "Caption")
        table = doc.add_table(rows=0, cols=1 + min(5, width - start))
        table.style = "Table Grid"
        for index, cells in enumerate(rows):
            row = table.add_row()
            pr = row._tr.get_or_add_trPr()
            if index == 0:
                pr.append(OxmlElement("w:tblHeader"))
            pr.append(OxmlElement("w:cantSplit"))
            weighted = index == 0 or bool(cells and re.match("合计|小计|总计|总额|total|subtotal", _text(cells[0]), re.I))
            for col, (cell, item) in enumerate(zip(row.cells, [*cells[:1], *cells[start:start + 5]])):
                value = _text(item).strip()
                figure = col > 0 and index > 0 and bool(re.match(r"^[(（]?[-+−]?[¥￥$]?\s*\d", value))
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(2)
                if figure or item.get("attrs", {}).get("textAlign") == "right":
                    p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                _inline(p, item.get("content", []), figure=figure, red=figure and negative_figure(value), bold=weighted)
                for run in p.runs:
                    run.font.size = Pt(9)


def export_docx(projection: dict) -> bytes:
    document = projection["document"]
    title = projection["title"]
    doc = Document()
    doc.core_properties.author = "FA Foundry"
    doc.core_properties.title = title[:255]
    section = doc.sections[0]
    section.page_width, section.page_height = Mm(210), Mm(297)
    section.left_margin = section.right_margin = section.top_margin = section.bottom_margin = Mm(20)
    section.header_distance = section.footer_distance = Mm(10)
    style = doc.styles["Normal"]
    style.font.name, style.font.size = SANS, Pt(11)
    style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), SANS)
    doc.styles.add_style("FoundryNote", WD_STYLE_TYPE.PARAGRAPH).font.size = Pt(9)
    _fonts(doc)
    marker = projection.get("marker")
    section.header.paragraphs[0].text = " · ".join(filter(None, (
        marker, title, projection.get("content_mode"), projection.get("projection_hash", "")[:12])))
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _field(footer, "PAGE")
    footer.add_run(" / ")
    _field(footer, "NUMPAGES")
    if marker:
        doc.add_paragraph(marker).runs[0].bold = True
    doc.add_heading(title, 0)
    metadata = document.get("metadata", {})
    line = " / ".join(metadata[k] for k in ("company", "period", "currency", "unit") if metadata.get(k))
    if line:
        doc.add_paragraph(line, "Subtitle")

    def receipt():
        for key, label in RECEIPT:
            if projection.get(key):
                doc.add_paragraph(f"{label}：{projection[key]}", "Caption")
        for source in projection.get("sources", [])[:12]:
            doc.add_paragraph("授权来源：" + source, "Caption")
        for v in document_visuals(document):
            if v["kind"] != "flow":
                doc.add_paragraph(f"图表依据：{v['title']}；归档图：{v['chart_id']}；计算：{v['run_id']}；"
                                  f"快照 SHA-256：{v['snapshot_hash']}", "Caption")

    images = iter(visual_pngs(document))

    def block(node, style=None):
        kind, children, attrs = node["type"], node.get("content", []), node.get("attrs", {})
        if kind == "table":
            _table(doc, node)
        elif kind == "reportPageBreak":
            doc.add_page_break()
        elif kind == "reportVisual":
            _picture(doc.add_paragraph(), next(images), attrs["visual"]["title"])
        elif kind == "reportNote":
            p = doc.add_paragraph(style="FoundryNote")
            p.add_run(f"[{attrs.get('id', '1')}]").font.superscript = True
            _inline(p, children)
        elif kind in ("bulletList", "orderedList"):
            for item in children:
                for child in item.get("content", []):
                    block(child, "List Number" if kind == "orderedList" else "List Bullet")
        elif kind == "heading":
            _inline(doc.add_heading(level=attrs["level"]), children)
        elif kind == "horizontalRule":
            doc.add_paragraph("─" * 28)
        else:
            p = doc.add_paragraph(style="Quote" if kind == "blockquote" else style)
            _inline(p, [node] if kind == "image" else children)

    management = projection["content_mode"] == "management"
    if not management:
        receipt()
        _field(doc.add_paragraph(), r'TOC \o "1-2" \h')
    for node in document["content"]:
        block(node)
    if management:
        receipt()
    out = BytesIO()
    doc.save(out)
    return out.getvalue()
