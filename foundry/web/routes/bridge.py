"""Typed browser adapter for the existing task, analysis and finance services."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from foundry import overview, sample_task
from foundry.analysis import AnalysisStore
from foundry.analysis_data import json_value
from foundry.analysis_deliverables import export_path
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.task import TaskStore, sha256_bytes
from foundry.web.deps import Principal, principal
from . import analysis, billing, files, finance, tasks

router = APIRouter()


class Call(BaseModel):
    model_config = ConfigDict(extra="forbid")
    args: list = Field(default_factory=list, max_length=8)


def preferences(user, method, patch=None):
    defaults = dict(technical=False, brief_open=True, start="overview", accent="blue", samples_read=[],
                    skipped_steps={}, people=[], current_person="", tried=[], tips_open=True, legacy_tools=False)
    folder = user.var / "users" / user.id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "preferences.json"
    steps = user.var / "skipped_steps.json"
    with exclusive(user.var / ".preferences.lock"):
        saved = json.loads(path.read_text()) if path.is_file() else {}
        if method.startswith("appearance"):
            if method == "appearanceSet":
                if patch not in ("system", "light", "dark"):
                    raise HTTPException(422, "无效外观")
                saved["appearance"] = patch
                write_json_atomic(path, saved)
            return {"appearance": saved.get("appearance", "system")}
        if method.startswith("firstLook"):
            if method == "firstLookDone":
                saved["done"] = True
                write_json_atomic(path, saved)
            return {"done": saved.get("done", False)}
        if method == "preferencesSet":
            if not isinstance(patch, dict) or set(patch) - defaults.keys():
                raise HTTPException(422, "无效偏好设置")
            if "skipped_steps" in patch:
                user.require("manager")
                changes = patch["skipped_steps"]
                if not isinstance(changes, dict):
                    raise HTTPException(422, "无效任务设置")
                for key, values in changes.items():
                    tasks.active(user, key)
                    if not isinstance(values, list) or not all(isinstance(s, str) for s in values):
                        raise HTTPException(422, "无效步骤")
                updated = json.loads(steps.read_text()) if steps.is_file() else {}
                for key, values in changes.items():
                    if values:
                        updated[key] = values
                    else:
                        updated.pop(key, None)
                write_json_atomic(steps, updated)
            saved.update({k: v for k, v in patch.items() if k not in ("people", "current_person", "skipped_steps")})
            write_json_atomic(path, saved)
        if steps.is_file():
            defaults["skipped_steps"] = json.loads(steps.read_text())
        return {key: saved.get(key, default) for key, default in defaults.items()}


@lru_cache(maxsize=64)
def _page(source, digest, sheet, focus, row, column):
    from foundry.workbook_tiles import indexed_sheet
    data = source.read_bytes()
    if sha256_bytes(data) != digest:
        raise FoundryError("工作簿内容已改变")
    return json_value(indexed_sheet(data, sheet).page(start_row=row, start_col=column, focus_range=focus))


def preview(user, method, task_id, key, request=None, source=None):
    task = tasks.active(user, task_id)
    store = AnalysisStore(task)
    payload = {}
    if method == "sourceLocatorOpen":
        from foundry.finance_service import FinanceStore
        payload = FinanceStore(task, actor=user.actor).open_source_locator(key)
        locator = payload.get("locator") or {}
        if payload.get("status") != "ok" or not locator.get("preview_available"):
            return payload
        if locator.get("kind") in {"csv", "json"}:
            dataset = store.read_dataset(locator["dataset_id"])
            index = locator.get("row_index", locator.get("source_row"))
            if type(index) is not int or not 1 <= index <= len(dataset["rows"]):
                return {"status": "locator_unavailable"}
            return {**payload, "viewer": "snapshot", "snapshot": {
                "name": dataset["name"], "row": json_value(dataset["rows"][index - 1])}}
        if locator.get("kind") != "xlsx":
            return {**payload, "viewer": "pdf" if locator.get("kind") == "pdf" else "snapshot"}
        key = locator["source_hash"]
        source = {"sheet": locator["sheet"], "focus_range": locator.get("excel_range", "").rsplit("!", 1)[-1]}
        payload["viewer"] = "workbook"
    if method == "previewOpen" and request != ".xlsx":
        raise HTTPException(422, "请选择工作簿")
    data = request if method == "previewPage" else source or {}
    if not isinstance(data, dict) or data.keys() - {"sheet", "focus_range", "start_row", "start_col", "run_id"}:
        raise HTTPException(422, "无效工作表参数")
    if "run_id" in data:
        path = next((store.output_path(data["run_id"], out["path"])["path"]
                     for out in store.get_run(data["run_id"]).get("outputs", []) if out["sha256"] == key), None)
        if not path:
            raise FoundryError("此运行没有该文件")
        path = Path(path)
    else:
        dataset = next((d for d in store.published_datasets() if d.get("source_hash") == key), None)
        if dataset:
            path = store._inside(store.root / "datasets" / dataset["id"] / "source.xlsx")
        else:
            path = task.artifact_path(key, ext=".xlsx")
    if not path.is_file():
        raise HTTPException(404, "工作簿不可用")
    page = _page(path, key, data.get("sheet"), data.get("focus_range") or None,
                 data.get("start_row", 1), data.get("start_col", 1))
    if method == "previewPage":
        return page
    return {**payload, "task": task.id, "sha256": key, "page": page,
            "excel_range": (payload.get("locator") or {}).get("excel_range")}


def open_file(user, method, task_id, key, extra=None):
    task = tasks.active(user, task_id)
    if method == "libraryFile":
        if key["kind"] == "workbook":
            return files.download(user, overview.workbook_output_path(task, key["id"]))
        if key["kind"] == "dashboard":
            from foundry.dashboard_snapshot import snapshot_path
            return files.download(user, snapshot_path(task, key["id"]))
        if key["kind"] != "export":
            raise HTTPException(422, "未知成果格式")
        key, extra = key["sha"], key["format"]
    if method == "deliverableOpen":
        if extra not in (".xlsx", ".md", ".pdf", ".docx", ".html"):
            raise HTTPException(422, "未知附件格式")
        path = task.artifact_path(key, ext=extra)
    elif method == "analysisOpenOutput":
        path = AnalysisStore(task).output_path(key, extra)["path"]
    else:
        path = export_path(AnalysisStore(task), key, extra)
    return files.download(user, path)


def stage_export(user, dest):
    # Only a server-chosen file in a private scratch directory can cross this boundary.
    if not dest.is_file() or dest.is_symlink():
        raise HTTPException(404, "导出未生成文件")
    from uuid import uuid4
    handle = uuid4().hex
    target = files.folder(user, "downloads") / handle / dest.name
    target.parent.mkdir(mode=0o700, parents=True)
    shutil.copyfile(dest, target)
    return {"path": handle, "filename": target.name, "opened": handle}


def transfer(user, method, task_id, spec, name=None):
    user.require("manager")
    tasks.active(user, task_id, write=True)
    if method in {"masterMapImport", "reportTemplatePublish", "financeSourceRefresh"}:
        path = files.resolve_file(user, spec.get("path"))
        command = {"masterMapImport": "master-map-import", "reportTemplatePublish": "report-template-publish",
                   "financeSourceRefresh": "finance-source-refresh"}[method]
        return finance.execute(user, task_id, command, {**spec, "path": str(path)})
    with TemporaryDirectory(prefix="foundry-export-") as scratch:
        if method == "rollforwardExport":
            command, spec = "workbook-rollforward-export", {"run_id": spec}
            dest = Path(scratch) / "下月副本.xlsx"
        elif method == "billingDrillExport":
            from foundry.billing_detail import BillingDetailStore
            from foundry.billing_drill import Drill, export
            dest = Path(scratch) / "收缴明细.xlsx"
            store = BillingDetailStore(tasks.active(user, task_id), actor=user.actor)
            result = export(Drill(store, spec["run"]), spec["figure"], spec["path"], str(dest))
            return {"exported": True, "rows": result["rows"], **stage_export(user, dest)}
        else:
            command, dest = "master-map-export", Path(scratch) / "项目对照表.xlsx"
        result = finance.execute(user, task_id, command, {**(spec or {}), "destination": str(dest)})
        return {**result, "exported": True, **stage_export(user, dest)}


def export_workbook(user, task_id, window_id):
    from foundry.sheet import workbook_bytes
    from foundry.window import WindowStore
    task = tasks.active(user, task_id, write=True)
    if window_id not in {row["window_id"] for row in task.windows()}:
        raise HTTPException(404, "未找到该期间")
    window = WindowStore(user.var).get(window_id)
    return task.register_bytes(window_id=window.id, kind="export", data=workbook_bytes(window, task=task.meta()),
                               cause="export:xlsx", session_id=None, ext=".xlsx").row


def templates(user):
    from foundry.data_templates import export_templates
    with TemporaryDirectory(dir=user.var) as scratch:
        root = Path(scratch) / "templates"
        export_templates(root)
        archive = shutil.make_archive(str(root), "zip", root)
        return {"folder": "templates", **files.download(user, Path(archive))}


def invoke(user, method, args):
    if method in {"appearanceGet", "appearanceSet", "preferencesGet", "preferencesSet", "firstLookGet", "firstLookDone"}:
        return preferences(user, method, *args)
    if method == "appInfo":
        return {"version": "Web", "data_folder": user.workspace_id}
    if user.role in {"viewer", "admin"}:
        from .collaboration import published
        if method == "analysisState":
            return published(user, args[0])
        if method == "financeCall" and args[1] == "dashboard-read":
            return published(user, args[0], board_only=True)
        if method == "tasks":
            return tasks.tasks("active", user)
    user.require("manager", "analyst")
    if method == "tasks":
        return tasks.tasks((args and args[0]) or "active", user)
    if method == "task":
        return tasks.show(args[0], user)
    if method == "taskNew":
        return tasks.create(tasks.NewTask(title=args[0], period=args[1] if len(args) > 1 else None), user)
    if method in {"taskRename", "taskArchive", "taskRestore", "taskTrash", "taskPurge", "taskEmpty"}:
        return tasks.lifecycle(user, method, *args)
    if method.startswith("taskSample"):
        user.require("manager")
        if method == "taskSampleReference":
            return tasks.reference(bool(args and args[0] is True), user)
        if method == "taskSampleBilling":
            return sample_task.add_billing_to(user.var, tasks.active(user, args[0], write=True).id)
        handler = {"taskSample": sample_task.create_sample_task, "taskSampleNext": sample_task.create_next_month_sample,
                   "taskSampleRemove": sample_task.remove_samples}.get(method)
        if handler:
            return handler(user.var)
    if method == "overview":
        return json_value(overview.overview(TaskStore(user.var)))
    if method == "gallery":
        return tasks.gallery(user)
    if method == "libraryDetail":
        return json_value(overview.library_detail(tasks.active(user, args[0]), args[1]))
    if method == "deliverableText":
        return tasks.active(user, args[0]).artifact_text(args[1])
    if method == "templatesExport":
        return templates(user)
    if method == "exportWorkbook":
        return export_workbook(user, *args)
    if method in {"libraryFile", "deliverableOpen", "analysisExportOpen", "analysisOpenOutput"}:
        return open_file(user, method, *args)
    if method in {"masterMapImport", "reportTemplatePublish", "financeSourceRefresh",
                  "masterMapExport", "rollforwardExport", "billingDrillExport"}:
        return transfer(user, method, *args)
    if method in analysis.COMMANDS:
        return analysis.call(user, method, *args)
    if method == "analysisAddFiles":
        return analysis.add(user, *args)
    if method == "financeCall":
        return finance.call(*args, user=user)
    if method == "billingCall":
        return billing.call(*args, user=user)
    if method == "billingAdd":
        return billing.add(user, *args)
    if method == "previewClose":
        return {"stopped": True}
    if method in {"previewOpen", "previewPage", "sourceLocatorOpen"}:
        return preview(user, method, *args)
    if method in {"reportImport", "reportSource", "reportPreview", "reportCancel", "reportProgress",
                  "analysisExport", "dashboardExport"}:
        from .render import bridge_render
        return bridge_render(user, method, args)
    if method == "timingLog":
        with (user.var / "timings.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps({"user": user.id, "event": args[0]}, ensure_ascii=False) + "\n")
        return {"written": True}
    raise HTTPException(404, "未知操作")


@router.post("/bridge/{method}")
def bridge(method: str, call: Call, request: Request, user: Principal = Depends(principal)):
    try:
        result = invoke(user, method, call.args)
        if method in {"analysisSave", "analysisRun", "analysisDraft", "analysisAddFiles", "billingAdd",
                      "taskRename", "taskArchive", "taskRestore", "taskTrash", "taskSampleBilling",
                      "dashboardExport", "financeSourceRefresh", "masterMapImport"} or (
                method == "financeCall" and call.args[1] not in finance.NO_TASK_REFRESH) or (
                method == "billingCall" and call.args[1] in billing.WRITES):
            request.state.changed_task = call.args[0]
            request.state.board_changed = method == "financeCall" and call.args[1] == "dashboard-save"
        return result
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise HTTPException(422, "请核对操作参数") from error
