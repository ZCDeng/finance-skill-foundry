"""Existing period workflow, using file handles instead of host paths."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from foundry.analysis_data import json_value
from foundry.brief import emit_brief
from foundry.errors import FoundryError
from foundry.query import query_locked
from foundry.questions import record_questions
from foundry.references import record_reference
from foundry.web.audit import record
from foundry.web.deps import Principal, principal
from foundry.window import WindowStore
from .files import resolve_file
from .tasks import active

router = APIRouter()
BASE = "/tasks/{task_id}/windows"


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files: dict[str, str] = Field(default_factory=dict, max_length=100)
    questions: list[dict] = Field(default_factory=list)
    references: list[dict] = Field(default_factory=list)
    text: str = Field(default="", max_length=2000)
    tables: list[str] = Field(default_factory=list)
    split_by: str | None = None


@router.post(BASE)
def create(task_id: str, user: Principal = Depends(principal)):
    task = active(user, task_id, write=True)
    with WindowStore(user.var).create() as window:
        window.bind_task(task.id)
        task.bind_window(window.id)
        record(user, "window.create", window.id, {"task_id": task.id})
        return {"id": window.id, "state": window.state}


@router.post(BASE + "/{window_id}/{operation}")
def action(task_id: str, window_id: str, data: Input,
           operation: Literal["import", "re-import", "lock", "record-questions", "record-reference",
                              "emit-brief", "workpaper", "query-locked"],
           user: Principal = Depends(principal)):
    task = active(user, task_id, write=operation != "workpaper")
    if window_id not in {row["window_id"] for row in task.windows()}:
        raise HTTPException(404, "未登记该期间窗口")
    with WindowStore(user.var).get(window_id) as window:
        if window.task_id != task.id:
            raise HTTPException(403, "该期间窗口不属于当前任务")
        if operation in {"import", "re-import"}:
            if not data.files:
                raise FoundryError("请选择表格")
            paths = {key: resolve_file(user, handle) for key, handle in data.files.items()}
            defaults = {key: paths.pop(key) for key in ("coa", "map", "units", "aux") if key in paths}
            named = [{"id": name, "path": str(path)} for name, path in paths.items()]
            if operation == "import":
                window.import_tables(named=named, **defaults)
            else:
                with window.reimport(named=named, **defaults) as successor:
                    successor.bind_task(task.id)
                    task.bind_window(successor.id, reason="reimport")
                    record(user, "window.re-import", successor.id, {"prior": window_id})
                    return {"id": successor.id, "state": successor.state}
        elif operation == "lock":
            user.require("manager")
            window.lock()
            from foundry.board_schedule import seal
            from foundry.finance_service import FinanceStore
            from .collaboration import consume_seal
            seal(task, window.id, monthly=False)
            consume_seal(user, FinanceStore(task, actor=user.actor), window.id)
        elif operation == "record-questions":
            record_questions(window, data.questions)
        elif operation == "record-reference":
            record_reference(window, data.references)
        elif operation == "emit-brief":
            user.require("manager")
            text = emit_brief(window)
        elif operation == "workpaper":
            if not window.workpaper_path.is_file():
                raise FoundryError("请先出具结论稿")
            text = window.workpaper_path.read_text()
        else:
            text = query_locked(window, data.text, required_table_ids=data.tables, split_by=data.split_by)
        if operation != "workpaper":
            record(user, "window." + operation, window.id, {"task_id": task.id})
        result = {"id": window.id, "state": window.state}
        if operation in {"query-locked", "emit-brief", "workpaper"}:
            result["text"] = text
        return json_value(result)
