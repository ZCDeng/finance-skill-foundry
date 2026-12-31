"""Blank templates and task-scoped prefill, checks, issue review and exports."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, ConfigDict

from foundry import collection_budget, data_issues, data_templates, governance, governance_evidence, governance_review
from foundry.analysis_data import MAX_SOURCE_BYTES
from foundry.billing_detail import BillingDetailStore, MAX_FILE_BYTES
from foundry.errors import FoundryError
from foundry.import_schema import KIND_LABELS, SHEETS, TEMPLATES, VERSION, fields_for
from foundry.task import TaskStore
from foundry.web import audit
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()
BASE = "/tasks/{task_id}"
ISSUES = BASE + "/data-issues"
TEMPLATES_URL = BASE + "/import-templates"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _attachment(name, data):
    return Response(
        data,
        media_type="application/zip" if name.endswith(".zip") else XLSX,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )


@router.get("/import-templates")
def blank_templates(user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    return [
        {
            "code": code,
            "name": name,
            "purpose": purpose,
            "version": VERSION if code in SHEETS else "原版",
            "sheets": [{"name": sheet, "fields": fields_for(sheet)} for sheet in SHEETS.get(code, ())],
        }
        for code, (name, purpose) in TEMPLATES.items()
    ]


@router.get("/import-templates/{code}")
def download_blank(code: str, prefill: bool = False, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    if prefill:
        raise HTTPException(422, "预填模板需要先选择月结结果")
    if code not in TEMPLATES:
        raise HTTPException(404, "未找到这份导入模板")
    return _attachment(*data_templates.download(code))


@router.get(TEMPLATES_URL)
def templates(task_id: str, user: Principal = Depends(principal)):
    active(user, task_id)
    return blank_templates(user)


@router.get(TEMPLATES_URL + "/{code}")
def download(task_id: str, code: str, prefill: bool = False, user: Principal = Depends(principal)):
    task = active(user, task_id)
    options = data_issues.prefill(task, allowed_cities=user.organizations or None) if prefill else {}
    return _attachment(*data_templates.download(code, **options))


@router.post(TEMPLATES_URL)
def upload(
    task_id: str,
    file: UploadFile,
    kind: str = Form(""),
    mapping: str = Form("{}"),
    user: Principal = Depends(principal),
):
    task = active(user, task_id, write=True)
    name = Path((file.filename or "").replace("\\", "/")).name
    is_detail = kind in KIND_LABELS
    if (
        not name.lower().endswith(".csv" if is_detail else ".xlsx")
        or name.startswith(".")
        or len(name.encode()) > 220
    ):
        raise HTTPException(422, "收费明细请上传 CSV，合同、调整和预算请上传 Excel 工作簿")
    try:
        columns = json.loads(mapping)
        if not isinstance(columns, dict) or any(not isinstance(v, dict) for v in columns.values()):
            raise ValueError
    except ValueError as exc:
        raise HTTPException(422, "列名对应关系格式不正确") from exc
    if columns:
        user.require("manager")
    with TemporaryDirectory(dir=task.root, prefix=".import-") as tmp:
        source = Path(tmp) / name
        with source.open("xb") as stream:
            while chunk := file.file.read(1024 * 1024):
                if stream.tell() + len(chunk) > (MAX_FILE_BYTES if is_detail else MAX_SOURCE_BYTES):
                    raise HTTPException(413, "文件过大，请分开导入")
                stream.write(chunk)
        if is_detail:
            detail = BillingDetailStore(task, actor=user.actor).add(kind, [source], name=source.stem)
            return {
                "version": detail["id"],
                "issues": [
                    item
                    for item in data_issues.list_issues(task)
                    if item["version"] == detail["id"] and item["change"] != "已消失"
                ],
            }
        result = data_issues.import_workbook(task, source, actor=user.actor, mapping=columns)
        if not result:
            raise FoundryError("未识别到合同、往来调整或预算表，请到业务明细导入其他原始台账")
        return result


def _readable(task_id, user):
    user.require("manager", "analyst", "admin", "viewer")
    task = TaskStore(user.var).get(task_id)
    if user.role in ("viewer", "admin") and task.meta().get("kind") != "monthly":
        raise HTTPException(403, "没有该专题权限")
    return task


@router.get(ISSUES)
def issues(
    task_id: str, table: str = "", level: str = "", department: str = "", compare_period: str = "",
    user: Principal = Depends(principal),
):
    task = _readable(task_id, user)
    result, history = data_issues.query(task, role=user.role, table=table, level=level,
                                        department=department, compare_period=compare_period)
    return {
        "issues": result,
        "coverage": governance_evidence.describe_coverage(history, result, allowed=None, role=user.role,
                                                          filtered=bool(table or level or department)),
        "comparison_periods": sorted(data_issues.comparison_tasks(task, role=user.role), reverse=True),
        "collection_budget": collection_budget.summary(task) if user.role in ("manager", "analyst") else None,
        "budgets": data_issues.budget_state(task) if user.role in ("manager", "analyst") else None,
    }


@router.get(ISSUES + "/export")
def export(
    task_id: str,
    table: str = "",
    level: str = "",
    department: str = "",
    change: str = "",
    compare_period: str = "",
    user: Principal = Depends(principal),
):
    task = active(user, task_id)
    result = data_issues.list_issues(task, role=user.role, table=table, level=level, department=department,
                                    compare_period=compare_period)
    return _attachment(
        "数据问题清单.xlsx",
        data_issues.export_issues([r for r in result if not change or r["change"] == change]),
    )


@router.get(ISSUES + "/governance")
def followup(task_id: str, user: Principal = Depends(principal)):
    return governance.report(active(user, task_id))


@router.get(ISSUES + "/governance/export")
def followup_export(task_id: str, user: Principal = Depends(principal)):
    report = governance.report(active(user, task_id))
    payload = governance_review.workbook(report)
    audit.record(user, "governance.export", task_id, {"groups": len(report["groups"])})
    return _attachment("数据整改台账.xlsx", payload)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    token: str


@router.post(ISSUES + "/governance/reviews")
def save_review(task_id: str, spec: ReviewRequest, user: Principal = Depends(principal)):
    task = active(user, task_id, write=True)
    try:
        return governance_review.save_review(task, spec.token, user)
    except data_issues.ReviewConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get(ISSUES + "/governance/reviews/{review_id}")
def read_review(task_id: str, review_id: str, user: Principal = Depends(principal)):
    content = governance_review.read_review(active(user, task_id), review_id)
    if content is None:
        raise HTTPException(404, "未找到该复核快照")
    return _attachment("数据复核快照-" + review_id[:8] + ".xlsx", content)


class Remediation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal["assign", "submit", "return", "close"]
    token: str
    note: str
    owner: str | None = None
    department: str | None = None
    due: str | None = None


@router.post(ISSUES + "/governance/{group_id}")
def advance(task_id: str, group_id: str, spec: Remediation, user: Principal = Depends(principal)):
    task = active(user, task_id, write=True)
    try:
        event = governance.transition(task, group_id, spec.model_dump(), user)
    except data_issues.ReviewConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    audit.record(user, "governance." + spec.action, task_id,
                 {"group": group_id, "version": event["version"], "count": event["count"],
                  "event": data_issues._id(event)})
    return {"ok": True}


class Decision(BaseModel):
    action: Literal["accept", "department", "draft"]
    value: str
    expected_version: str | None = None
    expected_revision: str | None = None


@router.post(ISSUES + "/{issue_id}")
def decision(task_id: str, issue_id: str, spec: Decision, user: Principal = Depends(principal)):
    task = active(user, task_id, write=True)
    if spec.action != "draft":
        user.require("manager")
    try:
        result = data_issues.decide(task, issue_id, spec.action, spec.value, actor=user.actor, user_id=user.id,
                                    expected_version=spec.expected_version, expected_revision=spec.expected_revision, from_web=True)
    except data_issues.ReviewConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    audit.record(user, "issue." + spec.action, task_id, {"issue": issue_id, "version": result["version"]})
    return result


class Budget(BaseModel):
    budget: str


@router.post(TEMPLATES_URL + "/budget")
def budget(task_id: str, spec: Budget, user: Principal = Depends(principal)):
    user.require("manager")
    return data_issues.select_budget(
        active(user, task_id, write=True), spec.budget, actor=user.actor, user_id=user.id
    )


@router.post(TEMPLATES_URL + "/collection-budget")
def collection_mapping(task_id: str, spec: dict, user: Principal = Depends(principal)):
    user.require("manager")
    return collection_budget.confirm(
        active(user, task_id, write=True), spec.get("action"), user.actor, spec=spec, user_id=user.id
    )


@router.get(TEMPLATES_URL + "/collection-budget/rows")
def collection_budget_rows(
    task_id: str, dataset_id: str, key: str, page: int = 1, user: Principal = Depends(principal)
):
    return collection_budget.mapped_rows(active(user, task_id), dataset_id, key, page)
