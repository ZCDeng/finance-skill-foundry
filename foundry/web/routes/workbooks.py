"""Read-only grid windows and controlled charts over published task snapshots."""
from __future__ import annotations

import re
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from foundry.analysis import AnalysisStore
from foundry.analysis_sql import execute_sql, quote_identifier
from foundry.errors import FoundryError
from foundry.finance_basis import analysis_stamp
from foundry.finance_service import FinanceStore
from foundry.task import sha256_bytes
from foundry.web.deps import Principal, principal
from foundry.workbook_tiles import indexed_sheet, univer_data
from .tasks import active

router = APIRouter()
_BOOK = "/tasks/{task_id}/workbooks/{digest}"


def _sheet(user, task_id, digest, sheet):
    task = active(user, task_id)
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise FoundryError("无效工作簿标识")
    store = AnalysisStore(task)
    dataset = next((d for d in store.published_datasets() if d["source_hash"] == digest), None)
    if dataset:
        meta = dataset
        source = store._inside(store.root / "datasets" / meta["id"] / meta["source_file"])
        if source.suffix.lower() not in {".xlsx", ".xlsm"}:
            raise FoundryError("请选择工作簿资料")
    else:
        source = task.artifact_path(digest, ext=".xlsx")
    data = source.read_bytes()
    if sha256_bytes(data) != digest:
        raise FoundryError("工作簿内容已改变")
    return indexed_sheet(data, sheet)


@router.get(_BOOK)
def grid(task_id: str, digest: str, sheet: str, row: int = Query(1, ge=1), column: int = Query(1, ge=1),
         focus: str | None = None, user: Principal = Depends(principal)):
    source = _sheet(user, task_id, digest, sheet)
    page = source.page(row, column, focus, height=64, width=32)
    data = univer_data(page, book_id=digest, freeze=source.freeze)
    return {"workbook": data, "bounds": page["bounds"], "focus": page["focus_bounds"],
            "inspect": {c["address"]: c for c in page["cells"] if c["kind"] != "blank"}}


@router.get(_BOOK + "/search")
def search(task_id: str, digest: str, sheet: str, text: str = Query(min_length=1, max_length=200),
           user: Principal = Depends(principal)):
    return {"matches": _sheet(user, task_id, digest, sheet).find(text)}


@router.get(_BOOK + "/sum")
def total(task_id: str, digest: str, sheet: str, top: int, bottom: int, left: int, right: int,
          user: Principal = Depends(principal)):
    return _sheet(user, task_id, digest, sheet).total(top, bottom, left, right)


class Chart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str
    dimension: str = Field(min_length=1, max_length=200)
    measure: str = Field(min_length=1, max_length=200)
    aggregate: Literal["sum", "count", "avg", "max", "min"] = "sum"
    theme: Literal["finance", "operations"]


def _query(task, query):
    store = AnalysisStore(task)
    dataset = store.read_dataset(query.dataset)
    columns = {field["name"] for field in dataset["schema"]}
    if dataset["kind"] != "table" or not {query.dimension, query.measure} <= columns:
        raise FoundryError("请选择已发布表格中的字段")
    bindings = {"source_table": query.dataset}
    analysis_stamp(task, query.theme, bindings)
    dimension, measure = quote_identifier(query.dimension), quote_identifier(query.measure)
    sql = (f'SELECT {dimension} AS category, {query.aggregate}({measure}) AS amount '
           f'FROM source_table WHERE {dimension} IS NOT NULL GROUP BY {dimension} '
           'ORDER BY amount DESC NULLS LAST, category LIMIT 50')
    spec = dict(question=f"{query.measure} · 按{query.dimension}分组（{query.aggregate}）", sql=sql,
                theme=query.theme, bindings=bindings, max_rows=50, timeout_seconds=30)
    return store, dataset, spec


@router.post("/tasks/{task_id}/charts/preview")
def preview_chart(task_id: str, data: Chart, user: Principal = Depends(principal)):
    task = active(user, task_id)
    _, dataset, spec = _query(task, data)
    result = execute_sql({"source_table": dataset}, spec, var_root=task.store.var_root)
    if "error" in result:
        raise FoundryError(result["error"])
    return result["result"]


@router.post("/tasks/{task_id}/charts/pin")
def pin_chart(task_id: str, data: Chart, user: Principal = Depends(principal)):
    user.require("manager")
    task = active(user, task_id, write=True)
    store, _, spec = _query(task, data)
    revision = store.save_analysis(spec)
    run = store.run_analysis(revision["id"])
    if run["execution_status"] != "succeeded":
        raise FoundryError(run.get("error") or "计算失败，未钉到看板")
    finance = FinanceStore(task, actor=user.actor)
    board = finance._dashboard() or {}
    card = {"kind": "rank", "run_id": run["id"], "state": "pinned", "title": spec["question"][:100],
            "select": {"match": {}, "label": "category", "column": "amount", "limit": 50}}
    saved = finance.dashboard_save({"parent_id": board.get("id"), "cards": [*board.get("cards", []), card]})
    return {"analysis_id": revision["id"], "run_id": run["id"], "dashboard_id": saved["id"]}
