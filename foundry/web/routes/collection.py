"""Collection quality and migration do not require an approved operating basis."""

from fastapi import APIRouter, Depends

from foundry import collection_toolkit
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()
PATH = "/tasks/{task_id}/collection/{tool}"


@router.get(PATH)
def state(task_id: str, tool: str, user: Principal = Depends(principal),
          window_id: str | None = None, run_id: str | None = None):
    return collection_toolkit.state(active(user, task_id), tool, window_id=window_id, run_id=run_id)


@router.post(PATH)
def run(task_id: str, tool: str, spec: dict, user: Principal = Depends(principal),
        window_id: str | None = None):
    task = active(user, task_id, write=True)
    if spec.get("action") in ("confirm", "classify") or tool in ("stress", "resources"):
        user.require("manager")
    return collection_toolkit.execute(
        task, tool, spec, actor=user.actor, user_id=user.id, window_id=window_id
    )


@router.get(PATH + "/drill")
def drill(
    task_id: str,
    tool: str,
    run_id: str,
    index: int,
    part: str = "",
    page: int = 1,
    page_size: int = 50,
    user: Principal = Depends(principal),
):
    return collection_toolkit.drill(
        active(user, task_id),
        tool,
        run_id,
        index,
        part=part,
        page=page,
        page_size=page_size,
    )
