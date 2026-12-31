"""Period-scoped analysis routes. Workspace, user and role come only from the session."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from foundry import provision_matrix
from foundry.analysis import MAX_SOURCE_BYTES
from foundry.errors import FoundryError
from foundry.finance_basis import basis_state, require_operations
from foundry.finance_service import FinanceStore
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.notifications import publish_event
from foundry.owner_aging import OwnerAging
from foundry.period_result import PeriodResultStore, read_json
from foundry.task import now_iso
from foundry.web.deps import Principal, principal

router = APIRouter(prefix="/period-results")


def _target(user, window_id, *, write=False):
    if write:
        user.require("manager", "analyst")
    store = PeriodResultStore(user.var)
    window = store.resolve(window_id)
    task = store.tasks.get(window["task_id"])
    if write and (not window.get("sample") and task.meta().get("period_result_id") != window_id
                  or task.lifecycle_status() != "active"):
        raise HTTPException(409, "请在当前有效的月度版本操作")
    return window, FinanceStore(task, actor=user.actor)


@router.get("")
def index(user: Principal = Depends(principal)):
    store = PeriodResultStore(user.var)
    tasks = [t.meta() for t in store.tasks.list()]
    references = store.references()
    by_task = {w["task_id"]: w["id"] for w in references}
    tasks = [dict(t, kind="monthly", sample=True, period_result_id=by_task[t["id"]])
             if t["id"] in by_task else t for t in tasks]
    windows = [*store.windows(), *references]
    if user.role == "admin":
        windows = [{**w, "warnings": [item for item in w.get("warnings", [])
                                      if not isinstance(item, dict) or item.get("code") != "invalid_calendar_date"]}
                   for w in windows]
    if user.role == "viewer":
        tasks = [t for t in tasks if t["kind"] == "monthly"]
        windows = [{k: v for k, v in w.items() if k not in ("snapshot_ids", "warnings", "source_system")}
                   for w in windows]
    return {"windows": windows, "tasks": tasks}


@router.post("/import")
def import_period(files: list[UploadFile] = File(...), period: str = Form(...), as_of: str = Form(...),
                  currency: str = Form(...), unit: str = Form(...), close_status: str = Form(...),
                  source_system: str = Form(...), direction: str | None = Form(None),
                  column_roles: str | None = Form(None), user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    try:
        roles = json.loads(column_roles) if column_roles else {}
    except ValueError:
        raise HTTPException(422, "列角色必须为 JSON 对象") from None
    paths = []
    with tempfile.TemporaryDirectory() as directory:
        for i, upload in enumerate(files):
            name = Path(upload.filename or "").name
            if not name or name in (".", "..") or len(name.encode()) > 240:
                raise HTTPException(422, "文件名无效")
            path = Path(directory) / str(i) / name
            path.parent.mkdir()
            data = upload.file.read(MAX_SOURCE_BYTES + 1)
            if len(data) > MAX_SOURCE_BYTES:
                raise HTTPException(413, "单份套表不能超过 32 MiB")
            path.write_bytes(data)
            paths.append(path)
        store = PeriodResultStore(user.var)
        result = store.import_result(
            paths, period=period, as_of=as_of, currency=currency, unit=unit, close_status=close_status,
            source_system=source_system, imported_by=user.id, actor=user.actor, column_roles=roles, direction=direction)
        publish_event(user, store.tasks.get(result["task_id"]), "period_imported", result)
        return result


class Attach(BaseModel):
    task_id: str


@router.post("/{window_id}/attach")
def attach(window_id: str, data: Attach, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    return PeriodResultStore(user.var).attach(window_id, data.task_id)


@router.get("/{window_id}/basis/compare/{previous_id}")
def compare_basis(window_id: str, previous_id: str, user: Principal = Depends(principal)):
    from foundry.basis_comparison import resolve
    user.require("manager", "analyst")
    _, service = _target(user, window_id)
    return resolve(service.task, {"beforePeriodId": previous_id}, period_result_id=window_id)


@router.get("/{window_id}/basis")
def basis(window_id: str, user: Principal = Depends(principal)):
    user.require("manager", "analyst", "admin", "viewer")
    window, service = _target(user, window_id)
    public = user.role in {"viewer", "admin"}
    state = basis_state(service.task, window, include_history=not public)
    if public:
        return {"status": state["status"], "pending": [], "fields": {}, "items": {}}
    return state


@router.get("/{window_id}/view")
def view(window_id: str, user: Principal = Depends(principal), board_only: bool = False):
    from foundry.period_view import PeriodView
    from .collaboration import public_board, published_state
    from .reports import _receipt

    user.require("manager", "analyst", "admin", "viewer")
    window, service = _target(user, window_id)
    if service.task.lifecycle_status() != "active":
        raise HTTPException(404, "任务不可用")
    selected = PeriodView(service, window)
    if user.role in {"viewer", "admin"}:
        board = public_board(service, selected.dashboard(public=True))
        if board_only:
            return {"dashboard": board}
        reports = selected.reports()
        state = published_state(service, (board or {}).get("cards", []), reports)
        return {"state": state, "dashboard": board, "reports": [_receipt(user, row) for row in reports]}
    if board_only:
        return {"dashboard": selected.dashboard()}
    state, board, reports = selected.state()
    return {"state": state, "dashboard": board, "reports": reports,
            "calculation_options": selected.calculation_options(state),
            "progress": selected.progress(state, board, reports), "collection": selected.collection()}


@router.get("/{window_id}/billing")
def billing(window_id: str, user: Principal = Depends(principal)):
    from foundry.period_view import billing_state

    user.require("manager", "analyst")
    window, service = _target(user, window_id)
    if service.task.lifecycle_status() != "active":
        raise HTTPException(404, "任务不可用")
    with exclusive(service.task.lock_path):
        return billing_state(service.task, window)


@router.post("/{window_id}/basis/propose")
def propose(window_id: str, data: dict, request: Request, user: Principal = Depends(principal)):
    _, service = _target(user, window_id, write=True)
    result = service.finance_basis_propose(data, by=user.id)
    from foundry.web.audit import record
    record(user, "finance-basis-propose", result["id"], {"window_id": window_id})
    request.state.changed_task = service.task.id
    return result


@router.post("/{window_id}/basis/confirm")
def confirm(window_id: str, data: dict, request: Request, user: Principal = Depends(principal)):
    user.require("manager")
    _, service = _target(user, window_id, write=True)
    result = service.finance_basis_confirm(data, by=user.id)
    from foundry.web.audit import record
    record(user, "finance-basis-confirm", result["id"], {"window_id": window_id})
    from .collaboration import recompute_after_confirmation
    recompute_after_confirmation(user, service, window_id, result["id"])
    publish_event(user, service.task, "basis_confirmed", result)
    request.state.changed_task = service.task.id
    return result


@router.post("/{window_id}/aging/build")
def build_aging(window_id: str, data: dict, user: Principal = Depends(principal)):
    window, service = _target(user, window_id, write=True)
    return OwnerAging(service.task, window=window).build(data)


@router.get("/{window_id}/aging/base")
def aging_base(window_id: str, as_of: str | None = None, user: Principal = Depends(principal)):
    user.require("manager", "analyst", "admin")
    window, service = _target(user, window_id)
    return OwnerAging(service.task, window=window).base(as_of)


@router.get("/{window_id}/aging")
def aging(window_id: str, group: str = "owner", level: str = "city", as_of: str | None = None,
          city: str | None = None, project: str | None = None, property_id: str | None = None,
          property_type: str | None = None, space_status: str | None = None, fee_item: str | None = None,
          bucket: str | None = None, user: Principal = Depends(principal)):
    if level in ("bill", "property") or property_id:
        user.require("manager", "analyst")
    window, service = _target(user, window_id)
    result = OwnerAging(service.task, window=window).run(
        dict(group=group, level=level, as_of=as_of, city=city, project=project, property_id=property_id,
             property_type=property_type, space_status=space_status, fee_item=fee_item, bucket=bucket),
        role=user.role, organizations=user.organizations)
    if user.role == "viewer":
        return {**{k: result[k] for k in ("as_of", "unit", "rows", "summary", "buckets")},
                "top": [], "reconciliation": {"ar_gross": {}, "ar_over_1y": {}}}
    return result


@router.get("/{window_id}/provision-policy")
def policy_list(window_id: str, user: Principal = Depends(principal)):
    user.require("manager", "analyst", "admin")
    _, service = _target(user, window_id)
    return {"policies": provision_matrix.policies(service.task)}


@router.post("/{window_id}/provision-policy/propose")
def policy_propose(window_id: str, data: dict, user: Principal = Depends(principal)):
    if "source_policy_id" in data:
        user.require("manager")
    _, service = _target(user, window_id, write=True)
    return service.provision_policy_propose(data, by=user.id)


@router.post("/{window_id}/provision-policy/confirm")
def policy_confirm(window_id: str, data: dict, user: Principal = Depends(principal)):
    user.require("manager")
    _, service = _target(user, window_id, write=True)
    result = service.provision_policy_confirm(data, by=user.id)
    from foundry.web.audit import record
    record(user, "provision-policy-confirm", result["id"], {"window_id": window_id})
    return result


@router.post("/{window_id}/provision")
def provision(window_id: str, data: dict, user: Principal = Depends(principal)):
    _, service = _target(user, window_id, write=True)
    return provision_matrix.run(service, data)


@router.post("/{window_id}/provision/{run_id}/{kind}")
def follow_up(window_id: str, run_id: str, kind: Literal["journal", "adjustment"],
              user: Principal = Depends(principal)):
    _, service = _target(user, window_id, write=True)
    return provision_matrix.follow_up(service, run_id, kind, by=user.id)


@router.get("/{window_id}/provision-journals")
def provision_journals(window_id: str, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    window, service = _target(user, window_id)
    return {"drafts": provision_matrix.journal_drafts(service, window)}


@router.post("/{window_id}/provision-journals/{draft_id}/{action}")
def review_journal(window_id: str, draft_id: str, action: Literal["edit", "confirm"],
                   data: dict, user: Principal = Depends(principal)):
    if action == "confirm":
        user.require("manager")
    _, service = _target(user, window_id, write=True)
    result = provision_matrix.review_journal(service, draft_id, action, data, by=user.id)
    from foundry.web.audit import record
    record(user, "provision-journal-" + action, draft_id,
           {"window_id": window_id, "revision": result["revision"], "run_id": result["source_run_id"]})
    return result


class Publication(Attach):
    accept: bool = False
    row: int = Field(default=0,ge=0,strict=True)
    column: str | None = Field(default=None,max_length=200)
    label: str | None = Field(default=None,max_length=200)
    kind: Literal["run", "chart", "card"]
    source_id: str


@router.get("/{window_id}/publications")
def publications(window_id: str, user: Principal = Depends(principal)):
    store = PeriodResultStore(user.var)
    window = store.resolve(window_id)
    from foundry.period_publications import rows_for
    return {"publications": rows_for(window, store.root, limited=user.role in ("viewer","admin"))}


@router.post("/{window_id}/publications")
def publish(window_id: str, data: Publication, request: Request, user: Principal = Depends(principal)):
    from foundry.analysis import _hash
    from foundry.analysis_visibility import _publication
    from foundry.dashboard_snapshot import accepted
    from foundry.period_publications import projection, rows_for
    from foundry.web.audit import record
    user.require("manager")
    window, _ = _target(user, window_id, write=True)
    if window.get("sample"):
        raise FoundryError("示例窗口不能接收真实专题发布")
    store = PeriodResultStore(user.var)
    task = store.tasks.get(data.task_id)
    if (task.meta().get("period_result_id") != window_id or task.meta()["kind"] != "topic"
            or task.lifecycle_status() != "active"):
        raise FoundryError("请选择引用本期版本的有效专题")
    service = FinanceStore(task, actor=user.actor)
    source = {}
    if data.kind == "card":
        source = next((c for c in (service._dashboard() or {}).get("cards", []) if c["id"] == data.source_id), None)
        if not source:
            raise FoundryError("看板卡片不存在")
    elif data.kind == "chart":
        source = service._read("charts", data.source_id)
    run = service._named_run(source.get("run_id") or data.source_id)
    if run["execution_status"] != "succeeded":
        raise FoundryError("只能发布成功的运行结果")
    revision = service.analysis.get_analysis(run["analysis_id"])
    theme = run.get("theme") or revision.get("theme", "finance")
    if theme == "operations":
        stamp = require_operations(task, run["bindings"])
        if stamp["finance_basis_id"] != run.get("finance_basis_id"):
            raise FoundryError("请先按当前财务基数重算")
    if (run.get("result") or {}).get("scenario_kind") in ("industry_stress", "collection_forecast"):
        raise FoundryError("压力情景和催收测算不能发布为实际数")
    if run.get("private_thread") and not _publication(task,run["id"]):
        raise FoundryError("请先将私有运行发布到任务")
    # A newly attached version does not move the original inputs to that version.
    for sid in set(run["bindings"].values()):
        meta = service.analysis._read(service.analysis.root / "datasets" / sid / "meta.json")
        wid = (meta.get("metadata") or {}).get("period_result_id")
        if wid and wid!=window_id:
            raise FoundryError("运行来源与发布期间不一致")
    approved = data.accept or (data.kind=="card" and accepted(source))
    identity = data.model_dump(include={"kind","task_id","source_id"})
    row = {**identity, "period":window["period"], "title": source.get("title") or source.get("label") or revision["question"],
           "theme": theme, "published_by": user.id, "published_at": now_iso(), "run_id": run["id"],
           "accepted": approved,"finance_basis_id":run.get("finance_basis_id")}
    if approved:
        row["projection"] = projection(row, run, source, data)
        row["digest"] = _hash(row)
    path = store.root / window_id / "publications.json"
    with exclusive(store.root / "import.lock"), exclusive(path.with_suffix(".lock")):
        if store.current(window["period"])["id"]!=window_id:
            raise FoundryError("期间版本已有变化，请重新读取")
        rows = read_json(path, [])
        prior = next((item for item in rows if all(item[k] == v for k,v in identity.items())), None)
        if prior and (prior.get("projection") or not approved):
            return {"publications": rows_for(window,store.root)}
        if prior:
            rows.remove(prior)
        rows.append(row)
        write_json_atomic(path, rows)
    request.state.changed_task = window["task_id"]
    record(user,"topic.publish",window_id,{**identity,"accepted":approved})
    return {"publications": rows_for(window,store.root)}


class Owner(BaseModel):
    step: Literal["import", "finance", "operations", "report"]
    owner: str = Field(max_length=120)


@router.get("/{window_id}/owners")
def owners(window_id: str, user: Principal = Depends(principal)):
    window, service = _target(user, window_id)
    path = service.task.root / "owners.json"
    if not window.get("sample") and service.task.meta().get("period_result_id") != window_id:
        path = user.var / "period_results" / window_id / "owners.json"
    return {"owners": read_json(path, dict.fromkeys(
        ("import", "finance", "operations", "report"), ""))}


@router.post("/{window_id}/owners")
def assign(window_id: str, data: Owner, user: Principal = Depends(principal)):
    user.require("manager")
    _, service = _target(user, window_id, write=True)
    with exclusive(user.var / "period_results" / "import.lock"), exclusive(service.task.lock_path):
        _target(user, window_id, write=True)
        state = owners(window_id, user)
        state["owners"][data.step] = data.owner.strip()
        write_json_atomic(service.task.root / "owners.json", state["owners"])
        return state
