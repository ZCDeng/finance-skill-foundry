"""Render only Foundry documents. Never print a source HTML upload verbatim."""
from __future__ import annotations

from .worker import render

RECEIPT = (
    ("marker", "文稿标记"), ("draft_id", "草稿版本"), ("content_mode", "导出模式"),
    ("projection_hash", "投影 SHA-256"), ("content_hash", "内容 SHA-256"),
    ("publication_status", "发布状态"), ("review_status", "复核状态"),
    ("reproducibility_status", "可复现状态"),
)


def report_bytes(document: dict, title: str, *, pdf=False, preview=False, projection=None) -> bytes:
    projection = projection or {}
    options = {"print": pdf or preview, "sources": projection.get("sources", [])}
    for key, _ in RECEIPT:
        if key in projection:
            first, *rest = key.split("_")
            options[first + "".join(part.title() for part in rest)] = projection[key]
    return render("pdf" if pdf else "html", document=document, title=title, options=options)
