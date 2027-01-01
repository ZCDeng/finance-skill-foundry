"""Collection quality and migration do not require an approved operating basis."""

from fastapi import APIRouter, Depends

from foundry import collection_toolkit
from foundry.finance_basis import numeric
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()
PATH = "/tasks/{task_id}/collection/{tool}"


def _rate_changes(rows):
    # The saved "rate" is a monetary contribution. Rank the rate itself
    # against the saved comparator before rounding for display.
    changes = {}
    for i, row in enumerate(rows):
        if any(row.get(k) is None for k in ("paid", "due", "baseline_paid", "baseline_due", "rate")):
            continue
        due, base = numeric(row["due"]), numeric(row["baseline_due"])
        if due > 0 and base > 0:
            changes[i] = (numeric(row["paid"]) / due - numeric(row["baseline_paid"]) / base) * 100
    ranks = {v: rank for rank, v in enumerate(sorted(set(changes.values())))}
    return {i: {"rank": ranks[v], "declined": v < 0, "points": format(v, ".4f")} for i, v in changes.items()}


@router.get(PATH)
def state(task_id: str, tool: str, user: Principal = Depends(principal),
          window_id: str | None = None, run_id: str | None = None, rate_changes: bool = False):
    result = collection_toolkit.state(active(user, task_id), tool, window_id=window_id, run_id=run_id)
    last = result.get("last")
    if rate_changes and tool == "gap" and last and not last.get("basis_outdated"):
        saved = last["result"]
        if saved.get("comparison") in ("year", "previous"):
            result["rateChanges"] = _rate_changes(saved["details"])
    return result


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
