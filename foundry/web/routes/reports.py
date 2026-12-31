"""Chapter leases, revision-bound comments, manager review and publication."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from foundry.analysis import AnalysisStore
from foundry.errors import FoundryError, WindowBusy
from foundry.report_evidence import check_publication
from foundry.report_collaboration import WorkingCopy, publication, publications
from foundry.task import TaskStore
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()
BASE = "/tasks/{task}/reports/{draft_id}"


class Bound(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content_hash: str = Field(pattern=r"^[a-f0-9]{64}$")


class Lease(Bound):
    token: str | None = Field(default=None, min_length=1, max_length=128)
    release: StrictBool = False


class Change(Bound):
    token: str = Field(min_length=1, max_length=128)
    version: int = Field(ge=0, strict=True)
    content: list[dict] = Field(min_length=1, max_length=20000)


class Revision(Bound):
    parent_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class Comment(Bound):
    text: str = Field(min_length=1, max_length=4000)
    section_id: str | None = None


class Review(Bound):
    accepted: StrictBool


def _copy(user, task, draft_id, *, write=True):
    return WorkingCopy(AnalysisStore(active(user, task, write=write)), draft_id, user.id)


def _audit(user, action, task, draft_id, digest):
    from foundry.web.audit import record
    record(user, action, draft_id, {"task_id": task, "content_hash": digest})


@router.get(BASE + "/working-copy")
def working_copy(task: str, draft_id: str, user: Principal = Depends(principal)):
    return _copy(user, task, draft_id, write=False).view()


@router.get(BASE + "/status")
def status(task: str, draft_id: str, user: Principal = Depends(principal)):
    store = AnalysisStore(active(user, task))
    draft = store.get_draft(draft_id)
    signed = publication(store, draft)
    result = {"published_by": signed["published_by"] if signed else None}
    try:
        check_publication(store, draft)
    except WindowBusy as exc:
        # This is an advisory projection. Never change a prior signed receipt.
        result["evidence_warning"] = str(exc)
    return result


@router.post(BASE + "/sections/{section_id}/lease")
def lease(task: str, draft_id: str, section_id: str, body: Lease, user: Principal = Depends(principal)):
    return _copy(user, task, draft_id).lease(section_id, body.content_hash, body.token, release=body.release)


@router.post(BASE + "/sections/{section_id}")
def save_section(task: str, draft_id: str, section_id: str, body: Change, user: Principal = Depends(principal)):
    return _copy(user, task, draft_id).save(section_id, body.content_hash, body.token, body.version, body.content)


@router.post(BASE + "/revisions")
def revise(task: str, draft_id: str, body: Revision, user: Principal = Depends(principal)):
    draft = _copy(user, task, draft_id).revise(body.content_hash, body.parent_id, user.actor)
    _audit(user, "report.revise", task, draft["id"], draft["content_hash"])
    return draft


@router.post(BASE + "/comments")
def comment(task: str, draft_id: str, body: Comment, user: Principal = Depends(principal)):
    result = _copy(user, task, draft_id).comment(body.content_hash, body.text, body.section_id)
    _audit(user, "report.comment", task, draft_id, body.content_hash)
    return result


@router.post(BASE + "/review")
def review(task: str, draft_id: str, body: Review, user: Principal = Depends(principal)):
    user.require("manager")
    result = _copy(user, task, draft_id).review(body.content_hash, body.accepted)
    _audit(user, "report.approve" if body.accepted else "report.return", task, draft_id, body.content_hash)
    return result


@router.post(BASE + "/publish")
def publish(task: str, draft_id: str, body: Bound, user: Principal = Depends(principal)):
    from foundry.notifications import publish_event

    user.require("manager")
    copy = _copy(user, task, draft_id)
    record = copy.publish(body.content_hash)
    _audit(user, "report.publish", task, draft_id, body.content_hash)
    publish_event(user, copy.store.task, "report_published", record)
    return record


def _published_task(user: Principal, task: str):
    user.require("viewer", "admin", "manager", "analyst")
    result = TaskStore(user.var).get(task)
    if result.lifecycle_status() == "trashed" or (
        user.role in {"viewer", "admin"} and (
            result.lifecycle_status() != "active" or result.meta().get("kind") != "monthly"
        )
    ):
        raise HTTPException(404, "任务不存在。")
    return result


def _receipt(user: Principal, row: dict):
    if user.role in {"manager", "analyst"}:
        return row
    # The reader can see what was signed, not the underlying run claims or fact inventory.
    return {k: row[k] for k in ("id", "draft_id", "title", "content_hash", "published_at", "published_by")}


@router.get("/tasks/{task}/reports/published")
def published(task: str, user: Principal = Depends(principal)):
    return {"reports": [_receipt(user, row) for row in publications(_published_task(user, task))]}


@router.get(BASE + "/published")
def published_revision(task: str, draft_id: str, user: Principal = Depends(principal)):
    store = AnalysisStore(_published_task(user, task))
    try:
        draft = store.get_draft(draft_id)
    except FoundryError as exc:
        raise HTTPException(404, "此修订尚未签发。") from exc
    record = publication(store, draft)
    if not record:
        raise HTTPException(404, "此修订尚未签发。")
    return {"publication": _receipt(user, record), "document": store.report_projection(draft_id)["document"]}
