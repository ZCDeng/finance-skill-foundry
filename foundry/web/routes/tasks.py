from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from foundry import cli, overview, sample_task
from foundry.analysis_data import json_value
from foundry.task import TaskStore
from foundry.web.deps import Principal, principal
from foundry.window import WindowStore

router = APIRouter()


class NewTask(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    period: str | None = Field(default=None, max_length=30)


def active(user: Principal, task_id: str, *, write=False):
    user.require("manager", "analyst")
    task = TaskStore(user.var).get(task_id)
    if write and task.lifecycle_status() != "active":
        raise HTTPException(409, "任务已归档或移入回收站，请先恢复")
    return task


@router.get("/tasks")
def tasks(lifecycle: str = "active", user: Principal = Depends(principal)):
    if user.role in {"viewer", "admin"}:
        from foundry.period_result import PeriodResultStore
        examples = {row["task_id"] for row in PeriodResultStore(user.var).references()}
        return [{**task.meta(), "kind": "monthly", "windows": 0} for task in TaskStore(user.var).list()
                if task.meta()["kind"] == "monthly" or task.id in examples]
    user.require("manager", "analyst")
    version = cli._pack_version()
    return [{**task.meta(), "windows": len(task.windows()), **cli._sample_fields(task, version)}
            for task in TaskStore(user.var).list(lifecycle)]


@router.post("/tasks", status_code=201)
def create(data: NewTask, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    task = TaskStore(user.var).create(title=data.title, period=data.period or None, make_current=False)
    return {"id": task.id}


@router.post("/samples/reference")
def reference(rebuild: bool = False, user: Principal = Depends(principal)):
    user.require("manager")
    return sample_task.create_reference_task(user.var, rebuild=rebuild)


@router.get("/tasks/{task_id}")
def show(task_id: str, user: Principal = Depends(principal)):
    task = active(user, task_id)
    windows = []
    for row in task.windows():
        window = WindowStore(user.var).get(row["window_id"])
        inputs = [{**entry, "origin_path": Path(entry["origin_path"]).name if entry.get("origin_path") else None}
                  for entry in cli._window_inputs(window)]
        windows.append({**row, "state": window.state, "inputs": inputs})
    return {"task": task.meta(), "windows": windows, "deliverables": task.deliverables(),
            "sessions": [{k: row[k] for k in ("session_id", "role", "opened_at") if k in row}
                         for row in task.sessions()]}


def gallery(user):
    user.require("manager", "analyst")
    rows = json_value(overview.library(TaskStore(user.var)))
    order = ("export", "draft", "workbook", "dashboard", "chart", "collection", "deliverable")

    def key(row):
        ordinal = (row.get("row") or row.get("draft") or {}).get("seq", 0)
        if row["type"] == "export":
            ordinal = row["exported"]["revision"]
        return order.index(row["type"]), -ordinal, row["key"]

    return sorted(sorted(rows, key=key), key=lambda row: row["at"], reverse=True)


def lifecycle(user, method, task_id, value=None):
    user.require("manager")
    store = TaskStore(user.var)
    if method in {"taskEmpty", "taskPurge"}:
        stage, ids = (task_id, value) if method == "taskEmpty" else ("trashed", [task_id])
        if stage not in ("archived", "trashed") or not isinstance(ids, list) or not ids:
            raise HTTPException(422, "请明确选择任务及状态")
        selected = [store.get(key) for key in dict.fromkeys(ids)]
        if any(task.lifecycle_status() != stage for task in selected):
            raise HTTPException(409, "任务状态已改变")
        if stage == "trashed":
            from foundry import workspace_policy
            days = workspace_policy.read(user.var, "storage")["trash_retention_days"]
            if any(workspace_policy.retained(task, days) for task in selected):
                raise HTTPException(409, f"任务尚在回收站保留期内（{days} 天），不能永久删除")
            for task in selected:
                cli._refuse_purge(user.var, task)
            for task in selected:
                cli._purge_task(user.var, task.id)
        else:
            for task in selected:
                task.set_lifecycle_status("trashed")
        return {"task_ids": [task.id for task in selected],
                "lifecycle_status": "purged" if stage == "trashed" else "trashed"}
    task = store.get(task_id)
    if method == "taskRename":
        return {"task_id": task.id, "title": active(user, task_id, write=True).rename(value)["title"]}
    state = {"taskArchive": "archived", "taskTrash": "trashed", "taskRestore": "active"}[method]
    return {"task_id": task.id, "lifecycle_status": task.set_lifecycle_status(state)["lifecycle_status"]}
