"""Only sealing creates a request. A monthly request waits for its authorized financial basis."""
from __future__ import annotations

from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.task import now_iso


def receipt_path(task, window_id):
    return task.root / "board-recompute" / (window_id + ".json")


def lock(task, window_id):
    db = task.store.db
    return db.lock("recompute/" + task.id + "/" + window_id) if db else exclusive(task.root / ".board-recompute.lock")


def seal(task, window_id, *, monthly):
    """Record an idempotent intent before making an immutable window visible to readers."""
    path = receipt_path(task, window_id)
    with lock(task, window_id):
        if not path.exists():
            write_json_atomic(path, {"window_id": window_id, "task_id": task.id, "sealed_at": now_iso(),
                                     "state": "awaiting_basis" if monthly else "ready"})


def recompute_previous(service, window_id, basis_id):
    """Rebuild pinned cards of the previous version. Never save an old run on the new dashboard."""
    from foundry import dashboard_recompute as rc
    from foundry.errors import FoundryError
    from foundry.finance_basis import confirmed_basis, current_window
    from foundry.period_result import PeriodResultStore
    from foundry.period_view import PeriodView

    task = service.task
    window = current_window(task)
    result = {"recomputed": [], "failed": []}
    if not window or window["id"] != window_id or not window["previous_id"]:
        return result
    previous = PeriodResultStore(task.store.var_root).get(window["previous_id"])
    if previous["period"] != window["period"] or previous["task_id"] != task.id:
        return result
    board = PeriodView(service, previous).dashboard()
    if not board:
        return result
    read = service.analysis.read_dataset
    datasets = [read(sid) for sid in window["snapshot_ids"]]

    def match(old):
        choices = [r for r in datasets if r.get("name") == old.get("name") and r.get("kind") == old.get("kind")]
        return choices[0]["id"] if len(choices) == 1 else None

    def rerun(rid):
        original = service._named_run(rid)
        recipe = rc.recipe_of(service, original, elsewhere=False)
        bindings, missing = rc.rebind(recipe["bindings"], read, read, match)
        if not bindings or missing or not set(bindings.values()) <= set(window["snapshot_ids"]):
            raise rc.NotRerun("新版缺少唯一匹配的快照，请核对资料")
        move = rc.validate_period_move(recipe, window["period"])
        updated, notes = rc.run_again(service, recipe, bindings, move, elsewhere=True)
        if (updated.get("execution_status") != "succeeded" or updated["id"] == rid
                or not updated.get("bindings") or not set(updated["bindings"].values()) <= set(window["snapshot_ids"])
                or updated.get("period_result_id") not in (None, window_id)
                or updated.get("finance_basis_id") not in (None, basis_id)):
            raise rc.NotRerun("本版计算不完整，未加入看板")
        return original, updated, move, notes, rc.manual_inputs((recipe.get("scenario") or {}).get("inputs"))

    outcomes, cards = {}, []
    for card in board["cards"]:
        if card["state"] not in ("pinned", "accepted"):
            continue
        rid = card["run_id"]
        if rid not in outcomes:
            try:
                outcomes[rid] = rerun(rid)
            except (FoundryError, rc.NotRerun) as error:
                outcomes[rid] = str(error)
        try:
            if isinstance(outcomes[rid], str):
                raise rc.NotRerun(outcomes[rid])
            original, updated, move, notes, manual = outcomes[rid]
            cards.append(rc.moved_card(card, original, updated, move, before=None, said=notes, manual=manual, carried=None))
            result["recomputed"].append(card["id"])
        except (FoundryError, rc.NotRerun) as error:
            result["failed"].append({"card_id": card["id"], "reason": str(error)})
    if cards:
        with service._dashboard_lock():
            if (current_window(task)["id"] != window_id or confirmed_basis(task)["id"] != basis_id
                    or service._dashboard() is not None):
                raise FoundryError("重算期间版本、基数或看板已变化，保留当前成员的修改")
            result["dashboard"] = service._write("dashboards", parent_id=None, bindings={}, cards=cards)
    return result
