"""Task invalidations carry no financial values. Readers refetch authorized views."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
import os
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict

from foundry import dashboards
from foundry.analysis import _hash
from foundry.certified import card_cells, detail_row
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.notifications import publish_event
from foundry.report_collaboration import publications
from foundry.task import TaskStore
from foundry.web.audit import record
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()


class Changes:
    def __init__(self):
        self.clients = defaultdict(set)
        self.redis = None
        if url := os.environ.get("FOUNDRY_REDIS_URL"):
            from redis.asyncio import Redis
            self.redis = Redis.from_url(url, decode_responses=True, socket_connect_timeout=3)

    def key(self, user, tid):
        return f"foundry:{user.workspace_id}:task:{tid}"

    async def changed(self, user, tid, kind="refresh"):
        key = self.key(user, tid)
        if self.redis:
            await self.redis.publish(key, kind)
        for queue in self.clients.get(key, ()):
            if kind == "refresh" and not queue.empty():
                queue.get_nowait()
            if queue.empty():
                queue.put_nowait(kind)

    @asynccontextmanager
    async def watch(self, user, tid):
        key = self.key(user, tid)
        if self.redis:
            async with self.redis.pubsub() as subscriber:
                await subscriber.subscribe(key)
                async def receive():
                    message = await subscriber.get_message(ignore_subscribe_messages=True, timeout=15)
                    return message["data"] if message else None
                yield receive
            return
        queue = asyncio.Queue(maxsize=1)
        self.clients[key].add(queue)
        try:
            async def receive():
                try:
                    return await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    return None
            yield receive
        finally:
            self.clients[key].discard(queue)
            if not self.clients[key]:
                self.clients.pop(key, None)


@router.get("/tasks/{task_id}/events")
async def stream(request: Request, task_id: str, user: Principal = Depends(principal)):
    if user.role in {"viewer", "admin"}:
        _published_task(user, task_id)
    else:
        active(user, task_id)
    async def send():
        async with request.app.state.changes.watch(user, task_id) as receive:
            yield ": connected\n\n"
            while True:
                event = await receive()
                if request.cookies.get("foundry_session") not in request.app.state.sessions:
                    yield 'data: {"event":"expired"}\n\n'
                    break
                if event == "board":
                    yield 'data: {"event":"board"}\n\n'
                else:
                    yield 'data: {"event":"refresh"}\n\n' if event else ": keepalive\n\n"
    return StreamingResponse(send(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


def _published_task(user, task_id):
    task = TaskStore(user.var).get(task_id)
    from foundry.finance_basis import current_window
    example = task.meta().get("kind") != "monthly" and (current_window(task) or {}).get("sample")
    if task.lifecycle_status() != "active" or (task.meta().get("kind") != "monthly" and not example):
        raise HTTPException(404, "未发布")
    return task


def public_board(service, board):
    """Approval does not give project-level readers the card's property or bill selectors."""
    from foundry.dashboard_snapshot import accepted
    if not board:
        return None
    read = service._dashboard_runs()
    visible = []
    for card in board["cards"]:
        if not accepted(card) or card.get("recompute_failed"):
            continue
        select = card["select"]
        try:
            run = read(card["run_id"])
        except FoundryError:
            continue
        rows = dashboards.matching_rows(run["result"]["rows"], select.get("match", {}))
        if not rows or any(detail_row(row) for _, row in rows):
            continue
        visible.append(card)
    return {**board, "cards": visible}


def published(user, task_id, board_only=False):
    task = _published_task(user, task_id)
    service = FinanceStore(task)
    current = public_board(service, service._dashboard())
    if board_only:
        return {"dashboard": current}
    return published_state(service, (current or {}).get("cards", []), publications(task))


def _published_kinds(result):
    """Keep the approved cell's menu destination without exposing the revision or inputs."""
    from foundry.finance_driver_templates import TEMPLATE_ID
    fields = {c["name"] if isinstance(c, dict) else c for c in result.get("columns", [])}
    scenario = result.get("scenario_kind")
    if "driver_model" in result:
        scenario = "driver_model"
    elif {"week_start", "week_end", "closing_cash"} <= fields:
        scenario = "cash_13_weeks"
    elif "bucket" in fields and "detail_rows" in result:
        scenario = "receivables_aging"
    elif "expected_entries" in result:
        scenario = "transaction_review"
    routing = {"scenario_kind": scenario}
    if result.get("metric_id") in ("management_pnl", "statement_read", "ratio", "account_total"):
        routing["metric_id"] = result["metric_id"]
    if result.get("template_id") == TEMPLATE_ID:
        routing["template_id"] = TEMPLATE_ID
    return routing


def published_state(service, cards, reports):
    """Project only approved cells and signed drafts from the caller's authorized selection."""
    task = service.task
    drafts = []
    for signed in reports:
        draft = service.analysis.get_draft(signed["draft_id"])
        drafts.append({**{k: draft.get(k) for k in ("id", "title", "body", "created_at")},
                       "publication_status": "published"})
    runs, sources = {}, {}
    for card in cards:
        if card["run_id"] not in sources:
            sources[card["run_id"]] = service.analysis.get_run(card["run_id"])
        full = sources[card["run_id"]]
        result = full["result"]
        run = runs.setdefault(full["id"], {"id": full["id"], "execution_status": "succeeded",
                "theme": full.get("theme"), "engine": full.get("engine"), "bindings": {},
                "created_at": full.get("created_at"), "outputs": [], "diagnostics": [],
                "result": {"method": result.get("method"), **_published_kinds(result),
                           "columns": [], "rows": {}}})
        select = card["select"]
        for index, column, row in card_cells(card, full):
            item = run["result"]["rows"].setdefault(index, {})
            if result.get("scenario_kind") == "collection_health" and column == "value":
                for key in ("display_value", "metric_key", "entity", "scenario", "level", "level_label"):
                    if key in row:
                        item[key] = row[key]
            for field in [*select.get("match", {}), select.get("label"), "unit", column]:
                if field and field in row:
                    item[field] = row[field]
    for run in runs.values():
        run["result"]["rows"] = list(run["result"]["rows"].values())
        run["result"]["columns"] = [{"name": key, "type": "VARCHAR"} for key in
                                     sorted({k for r in run["result"]["rows"] for k in r})]
    return {"task_id": task.id, "analyses": [], "datasets": [], "methods": [],
            "drafts": drafts[::-1], "runs": list(runs.values())}


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["propose", "pin", "accept", "order", "remove"]
    card_id: str | None = None
    card: dict | None = None
    version: str | None = None
    order: list[str] | None = None


def update_card(service, data, user):
    if data.action == "propose" and data.card_id:
        raise HTTPException(422, "提案只能新增卡片")
    if data.action in ("accept", "remove", "order"):
        user.require("manager")
    with service._dashboard_lock():
        current = service._dashboard() or {"cards": [], "id": None}
        cards = current["cards"].copy()
        by_id = {item["id"]: item for item in cards}
        if data.action == "order":
            if (data.version != current["id"] or not data.order or len(data.order) != len(cards)
                    or set(data.order) != set(by_id)):
                raise HTTPException(409, {"message": "看板顺序已改变", "current": current["id"]})
            cards = [by_id[key] for key in data.order]
        elif not data.card_id and data.action in {"pin", "propose"}:
            new = dashboards.normalize_card(data.card, run_of=service._dashboard_runs(), previous=None,
                    proposer=user.id, state="pinned" if data.action == "pin" else "explore")
            if any(dashboards.signature(c) == dashboards.signature(new) for c in cards):
                raise HTTPException(409, "该卡片已存在")
            cards.append(new)
        else:
            item = by_id.get(data.card_id)
            if item is None or not data.version or _hash(item) != data.version:
                raise HTTPException(409, {"message": "这张卡片已改变，请重新读取", "current": item})
            if data.action == "remove":
                cards.remove(item)
            else:
                if data.action == "pin" and item["state"] != "explore":
                    raise HTTPException(409, "只能钉上未固定的提案")
                if data.action == "accept" and item["state"] != "pinned":
                    raise HTTPException(409, "只能认可已钉上的卡片")
                cards[cards.index(item)] = dashboards.normalize_card(
                    {**item, "accepted_by": user.id}, run_of=service._dashboard_runs(), previous=item,
                    proposer=user.id, state="accepted" if data.action == "accept" else "pinned")
        if len(cards) > dashboards.MAX_CARDS:
            raise FoundryError("看板卡片数超限")
        return service._write("dashboards", parent_id=current["id"], bindings={}, cards=cards)


@router.get("/tasks/{task_id}/cards")
def read_cards(task_id: str, user: Principal = Depends(principal)):
    service = FinanceStore(active(user, task_id), actor=user.actor)
    board = service._dashboard() or {"id": None, "cards": []}
    return {**board, "versions": {c["id"]: _hash(c) for c in board["cards"]}}


@router.post("/tasks/{task_id}/cards")
def modify(task_id: str, body: Operation, user: Principal = Depends(principal)):
    task = active(user, task_id, write=True)
    board = update_card(FinanceStore(task, actor=user.actor), body, user)
    record(user, "card." + body.action, task_id, {"revision": board["id"], "card": body.card_id})
    if body.action == "accept":
        publish_event(user, task, "dashboard_accepted", board)
    return {**board, "versions": {c["id"]: _hash(c) for c in board["cards"]}}


def apply_board_edit(task, user, data):
    """Translate the original editor's board into a single scoped operation when possible."""
    service = FinanceStore(task, actor=user.actor)
    base_id = data.get("parent_id")
    old = service._read("dashboards", base_id)["cards"] if base_id else []
    cards = data.get("cards")
    if not isinstance(cards, list) or not all(isinstance(card, dict) for card in cards):
        raise HTTPException(422, "看板需要卡片列表")
    old_by_id = {item["id"]: item for item in old}
    new_by_id = {c["id"]: c for c in cards if c.get("id")}
    added = [c for c in cards if not c.get("id")]
    removed = old_by_id.keys() - new_by_id.keys()
    common = old_by_id.keys() & new_by_id.keys()
    def representation(card):
        return {k: card.get(k) for k in ("kind", "run_id", "state", "select", "title", "template", "note")}
    changed = [key for key in common if representation(old_by_id[key]) != representation(new_by_id[key])]
    operation = None
    if len(added) == 1 and not changed and not removed and added[0].get("state") == "pinned":
        operation = Operation(action="pin", card=added[0])
    elif not added and not changed and len(removed) == 1:
        key = next(iter(removed))
        operation = Operation(action="remove", card_id=key, version=_hash(old_by_id[key]))
    elif not added and len(changed) == 1 and not removed:
        key = changed[0]
        previous, updated = old_by_id[key], new_by_id[key]
        action = {"pinned": "pin", "accepted": "accept"}.get(updated.get("state"))
        if action and representation({**previous, "state": updated["state"]}) == representation(updated):
            operation = Operation(action=action, card_id=key, version=_hash(previous))
    elif not added and not removed and not changed and base_id:
        operation = Operation(action="order", order=list(new_by_id), version=base_id)
    if operation:
        return update_card(service, operation, user)
    user.require("manager")
    return service.dashboard_save(data)


def recompute_after_confirmation(user, service, window_id, basis_id):
    """A confirmation may release an existing seal. Reconfirmation never creates a job."""
    from foundry.finance_basis import current_window, _history
    window = current_window(service.task, require_latest=False)
    if not window or window["id"] != window_id or window["task_id"] != service.task.id:
        return
    if window.get("sample") or window["close_status"] not in {"external_closed", "post_close_adjusted"}:
        return
    first = next((row for row in _history(service.task, window) if row["status"] == "confirmed"), None)
    if first and first["id"] == basis_id:
        consume_seal(user, service, window_id, basis_id)


def consume_seal(user, service, window_id, basis_id=None):
    """Claim by window before computing. Neither reads nor a crash can repeat an attempted calculation."""
    from foundry.board_schedule import lock, receipt_path, recompute_previous
    from foundry.fsutil import write_json_atomic
    from foundry.period_result import read_json
    from foundry.task import now_iso

    task = service.task
    marker = receipt_path(task, window_id)
    with lock(task, window_id):
        receipt = read_json(marker, {})
        if (receipt.get("state") != ("awaiting_basis" if basis_id else "ready")
                or receipt.get("window_id") != window_id or receipt.get("task_id") != task.id):
            return
        receipt.update(state="running", basis_id=basis_id, started_at=now_iso())
        write_json_atomic(marker, receipt)
    try:
        current = service._dashboard()
        if current:
            result = service.dashboard_recompute({"parent_id": current["id"]})
        elif basis_id:
            result = recompute_previous(service, window_id, basis_id)
        else:
            result = {"recomputed": [], "failed": []}
    except FoundryError as error:
        result = {"failed": [{"reason": str(error)}], "recomputed": []}
    receipt.update(state="failed" if result["failed"] else "completed", finished_at=now_iso(),
                   recomputed=result["recomputed"], failed=result["failed"])
    write_json_atomic(marker, receipt)
    record(user, "dashboard.recompute", task.id, {"window_id": window_id, "basis_id": basis_id,
            "count": len(result["recomputed"]), "failed": len(result["failed"])})
    if result.get("dashboard") and result["recomputed"]:
        publish_event(user, task, "recomputed", result["dashboard"])
