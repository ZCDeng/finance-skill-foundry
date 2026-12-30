"""Authenticated render endpoints. Browser file arguments are scoped handles only."""
from __future__ import annotations

import base64
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from foundry import dashboard_snapshot
from foundry.analysis import AnalysisStore
from foundry.analysis_data import MAX_SOURCE_BYTES
from foundry.analysis_deliverables import export_path
from foundry.finance_service import FinanceStore
from foundry.render import host
from foundry.render.dashboard_render import render_snapshot
from foundry.web import audit
from foundry.web.deps import Principal, principal
from .files import download, resolve_file, upload
from .tasks import active

router = APIRouter()


def _import(store, user, options, job):
    if not isinstance(options, dict) or set(options) - {"sourceId", "sheet", "range", "ocr", "path", "name"}:
        raise HTTPException(422, "无效的文稿导入选项。")
    if not isinstance(options.get("ocr", False), bool) or any(
        key in options and (not isinstance(options[key], str) or len(options[key]) > 200)
        for key in ("sheet", "range")
    ):
        raise HTTPException(422, "无效的工作表、区域或识别选项。")
    if ("path" in options) == ("sourceId" in options):
        raise HTTPException(422, "请提供一个上传文件或文稿来源。")
    source_id = options.get("sourceId")
    if "path" in options:
        path = resolve_file(user, options["path"])
        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise HTTPException(413, "文稿超过 32 MiB。")
        job.step("保存原始文件")
        source_id = store.add_report_source(path)["source"]["id"]
    job.step("解析文稿结构")
    return host.import_source(store, source_id, sheet=options.get("sheet"), range_ref=options.get("range"),
                              ocr=options.get("ocr", False), job=job)


def bridge_render(user: Principal, method: str, args: list) -> dict:
    if not isinstance(args, list) or not args or not isinstance(args[0], str):
        raise HTTPException(422, "缺少任务。")
    task_id, *values = args
    task = active(user, task_id, write=method in ("reportImport", "reportTemplatePublish", "analysisExport", "dashboardExport"))
    key = (user.var, user.workspace_id, user.id, task_id)
    store = AnalysisStore(task)
    if method in ("reportProgress", "reportCancel") and not values:
        return host.status(key, cancel=method == "reportCancel")
    if method == "reportSource" and len(values) == 1:
        info = store.read_report_source(values[0])
        return {"source": info["source"], "data_base64": base64.b64encode(Path(info["path"]).read_bytes()).decode()}
    if method == "reportTemplatePublish" and len(values) == 1 and isinstance(values[0], dict):
        user.require("manager")
        source = resolve_file(user, values[0].get("path"))
        return FinanceStore(task, actor=user.actor).report_template_publish(
            {"path": str(source), "label": values[0].get("label") or source.stem})
    if method == "dashboardExport" and len(values) == 2:
        user.require("manager")
        fmt, model = values
        if fmt not in ("pdf", "pptx", "xlsx"):
            raise HTTPException(422, "无效的看板导出格式。")
        if not isinstance(model, dict):
            raise HTTPException(422, "需要看板快照")
        result = dashboard_snapshot.save(task, {"format": fmt, "model": {**model, "signed_by": user.id}},
                                         actor=user.actor, renderer=render_snapshot)
        record = result["snapshot"]
        receipt = download(user, Path(result["path"]), record["filename"])
        audit.record(user, "dashboard.export", task.id, {"format": fmt, "board_id": record["board_id"],
                     "snapshot_id": record["id"], "sha256": record["sha256"]})
        return {"exported": True, "format": fmt, "snapshot_id": record["id"],
                "download_url": f"/api/tasks/{task_id}/dashboard/download/{record['id']}", **receipt}
    with host.converting(key) as job:
        if method == "reportImport" and len(values) == 1:
            return _import(store, user, values[0], job)
        if method == "reportPreview" and len(values) == 2:
            return host.preview(store, *values, job)
        if method == "analysisExport" and len(values) in (2, 3):
            draft_id, fmt = values[:2]
            mode = "management" if len(values) == 2 or values[2] is None else values[2]
            result = host.export_draft(store, draft_id, fmt, mode, job)
            file = Path(result.pop("path"))
            receipt = download(user, file)
            audit.record(user, "report.export", task.id, {"draft_id": draft_id, "format": fmt,
                         "mode": mode, "sha256": result["sha256"]})
            return {**result, **receipt,
                    "download_url": f"/api/tasks/{task_id}/reports/download/{result['sha256']}/{fmt}"}
    raise HTTPException(422, "无效的文稿操作或参数。")


@router.post("/tasks/{task}/reports/import")
async def import_report(task: str, request: Request, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        async with request.form(max_files=1, max_fields=5) as form:
            options = dict(form)
            file = options.pop("file", None)
            if file is not None:
                if not hasattr(file, "file") or "path" in options or "sourceId" in options:
                    raise HTTPException(422, "请选择一个文件。")
                if file.size and file.size > MAX_SOURCE_BYTES:
                    raise HTTPException(413, "文稿超过 32 MiB。")
                options.update(await run_in_threadpool(upload, file, user))
            if options.get("ocr") in ("true", "false"):
                options["ocr"] = options["ocr"] == "true"
    else:
        try:
            options = await request.json()
        except ValueError as exc:
            raise HTTPException(422, "无效的文稿导入选项。") from exc
    return await run_in_threadpool(bridge_render, user, "reportImport", [task, options])


@router.get("/tasks/{task}/reports/sources/{source_id}")
def source(task: str, source_id: str, user: Principal = Depends(principal)):
    return bridge_render(user, "reportSource", [task, source_id])


@router.post("/tasks/{task}/reports/preview")
def preview(task: str, body: dict, user: Principal = Depends(principal)):
    return bridge_render(user, "reportPreview", [task, body.get("document"), body.get("title")])


@router.post("/tasks/{task}/reports/cancel")
def cancel(task: str, user: Principal = Depends(principal)):
    return bridge_render(user, "reportCancel", [task])


@router.get("/tasks/{task}/reports/progress")
def progress(task: str, user: Principal = Depends(principal)):
    return bridge_render(user, "reportProgress", [task])


@router.post("/tasks/{task}/reports/templates")
def template(task: str, file: UploadFile, user: Principal = Depends(principal)):
    user.require("manager")
    return bridge_render(user, "reportTemplatePublish", [task, upload(file, user)])


@router.post("/tasks/{task}/reports/export")
def export(task: str, body: dict, user: Principal = Depends(principal)):
    return bridge_render(user, "analysisExport", [task, body.get("id"), body.get("format"), body.get("mode")])


@router.post("/tasks/{task}/dashboard/export")
def dashboard(task: str, body: dict, user: Principal = Depends(principal)):
    return bridge_render(user, "dashboardExport", [task, body.get("format"), body.get("snapshot")])


@router.get("/tasks/{task}/reports/download/{sha}/{fmt}")
def report_download(task: str, sha: str, fmt: str, user: Principal = Depends(principal)):
    path = export_path(AnalysisStore(active(user, task)), sha, fmt)
    return FileResponse(path, filename=path.name)


@router.get("/tasks/{task}/dashboard/download/{snapshot_id}")
def dashboard_download(task: str, snapshot_id: str, user: Principal = Depends(principal)):
    user.require("manager")
    path = dashboard_snapshot.snapshot_path(active(user, task), snapshot_id)
    return FileResponse(path, filename=path.name)
