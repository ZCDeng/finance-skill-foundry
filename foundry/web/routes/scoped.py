"""Restricted members use an explicit allowlist of projections, never general task APIs."""
from __future__ import annotations

from typing import Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from foundry import certified, scoped_analysis as scoped
from foundry.errors import FoundryError
from foundry.period_result import PeriodResultStore
from foundry.web.audit import record
from foundry.web.deps import Principal, principal

router = APIRouter(prefix="/scoped")


def restricted(user: Principal = Depends(principal)):
    if not user.organizations or user.role not in {"viewer", "admin", "manager", "analyst"}:
        raise HTTPException(403, "需要限定组织的成员账号")
    return user


def unavailable():
    raise HTTPException(404, "无权查看或该期间、版本或明细不存在")


def resolve(user, period, version):
    if version <= 0:
        unavailable()
    try:
        return certified.select_window(user.var, period, version)
    except FoundryError:
        unavailable()


def project(user, window):
    try:
        result = scoped.projection(user, window)
    except (FoundryError, duckdb.Error):
        unavailable()
    if not result["figures"] and not result["collection"] and not result["aging"]:
        unavailable()
    return result


@router.get("/periods")
def periods(user: Principal = Depends(restricted)):
    visible = []
    for window in PeriodResultStore(user.var).windows():
        try:
            if scoped.figures(user, window) or scoped.collection(user, window) or scoped.aging(user, window):
                visible.append({"period": window["period"], "version": window["version"]})
        except (FoundryError, duckdb.Error):
            continue
    return {"periods": visible}


@router.get("/analysis")
def analysis(period: str, version: int, user: Principal = Depends(restricted)):
    return project(user, resolve(user, period, version))


def download(user, window, content, kind):
    record(user, "scoped.export", window["id"], {"kind": kind})
    filename = f"{kind}-{window['period']}-v{window['version']}.csv"
    return Response(content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/export")
def export(period: str, version: int, source_id: str | None = None, user: Principal = Depends(restricted)):
    window = resolve(user, period, version)
    result = project(user, window)
    if source_id is not None:
        result["figures"] = [r for r in result["figures"] if r["source_id"] == source_id]
        result["totals"] = result["comparisons"] = []
    if not result["figures"]:
        unavailable()
    return download(user, window, scoped.export_figures(result, window), "figures")


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    period: str
    version: int = Field(gt=0, strict=True)


class DrillQuery(Query):
    path: list[str | None] = Field(default_factory=list, max_length=3)
    figure: Literal["collection_rate_current", "collection_rate_month", "arrears_recovery_rate",
                    "collection_rate_total"] = scoped.DEFAULT_RATE
    export: bool = False


@router.post("/collection")
def collection(body: DrillQuery, user: Principal = Depends(restricted)):
    if user.role == "viewer" or (len(body.path) > 1 and user.role == "admin"):
        raise HTTPException(403, "房产与账单明细需要财务经理或财务分析师权限")
    window = resolve(user, body.period, body.version)
    try:
        result = scoped.collection(user, window, body.figure, body.path, export=body.export)
    except (FoundryError, duckdb.Error):
        unavailable()
    if not result:
        unavailable()
    if body.export:
        return download(user, window, scoped.export_collection(result, window, body.path), "collection")
    return result


class Question(Query):
    question: str = Field(min_length=1, max_length=150)
    previous_source: str | None = Field(default=None, max_length=64)


@router.post("/ask")
def ask(body: Question, user: Principal = Depends(restricted)):
    window = resolve(user, body.period, body.version)
    answers = scoped.ask(project(user, window), body.question, body.previous_source)
    return {"answers": answers, "notice": scoped.NOTICE}


class AgingQuery(Query):
    path: list[str] = Field(default_factory=list, max_length=3)
    export: bool = False


@router.post("/aging")
def aging(body: AgingQuery, user: Principal = Depends(restricted)):
    if user.role == "viewer" or (len(body.path) > 1 and user.role == "admin"):
        raise HTTPException(403, "房产与账单明细需要财务经理或财务分析师权限")
    if any(not name.strip() for name in body.path):
        unavailable()
    window = resolve(user, body.period, body.version)
    try:
        result = scoped.aging(user, window, body.path)
    except (FoundryError, duckdb.Error):
        unavailable()
    if not result:
        unavailable()
    if body.export:
        return download(user, window, scoped.export_aging(result, window, body.path), "aging")
    return result
