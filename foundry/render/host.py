"""One report conversion at a time per user and task, with a final archive boundary."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError, WindowBusy
from foundry.report_documents import validate_report_document

from .report_html import report_bytes


@dataclass
class Job:
    phase: str = ""
    cancelled: bool = False
    committing: bool = False

    def step(self, phase: str, *, commit=False):
        with _lock:
            if self.cancelled:
                raise FoundryError("已取消文档转换。")
            self.phase = phase
            self.committing = commit


_lock = Lock()
_jobs: dict[tuple, Job] = {}


def status(key: tuple, *, cancel=False):
    with _lock:
        job = _jobs.get(key)
        if not cancel:
            return {"task": key[-1], "phase": job.phase if job else ""}
        if job and job.committing:
            return {"cancelled": False, "finishing": True}
        if job:
            job.cancelled = True
        return {"cancelled": bool(job)}


@contextmanager
def converting(key: tuple):
    with _lock:
        if key in _jobs:
            raise WindowBusy("此任务正在转换文档，请等待完成或先取消。")
        _jobs[key] = job = Job()
    try:
        yield job
        job.step("")
    finally:
        with _lock:
            del _jobs[key]


def import_source(store: AnalysisStore, source_id: str, *, sheet=None, range_ref=None,
                  ocr=False, job: Job | None = None) -> dict:
    from .imports import convert
    info = store.read_report_source(source_id)
    source = info["source"]
    if source["format"] == "xlsx":
        return store.read_report_xlsx(source_id, sheet=sheet, range_ref=range_ref)
    if source["format"] == "pptx":
        return store.read_report_pptx(source_id)
    return convert(Path(info["path"]).read_bytes(), source, ocr=ocr, job=job)


def preview(store, document, title, job):
    if not isinstance(title, str) or len(title) > 1000:
        raise FoundryError("文稿标题无效。")
    job.step("生成打印预览")
    clean = validate_report_document(document, registered_source_ids=store._registered_report_source_ids())
    return {"html": report_bytes(clean, title, preview=True).decode()}


def export_draft(store: AnalysisStore, draft_id: str, fmt: str, mode: str, job: Job) -> dict:
    if fmt not in ("md", "xlsx", "docx", "html", "pdf") or mode not in ("management", "audit"):
        raise FoundryError("不支持的文稿格式或导出模式。")
    if fmt in ("md", "xlsx"):
        job.step("保存导出记录", commit=True)
        return store.export_draft(draft_id, fmt, mode=mode)
    job.step("生成导出文件")
    projection = store.report_projection(draft_id, mode)
    if fmt == "docx":
        from .docx_export import export_docx
        data = export_docx(projection)
    else:
        data = report_bytes(projection["document"], projection["title"], pdf=fmt == "pdf", projection=projection)
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / f"report.{fmt}"
        path.write_bytes(data)
        job.step("保存导出记录", commit=True)
        return store.register_report_export(draft_id, fmt, path, content_mode=mode,
                                            projection_hash=projection["projection_hash"], _projection=projection)
