"""Task-bound chat. Persist thread membership separately from model state."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager, closing, nullcontext
from dataclasses import replace
import hashlib
import sqlite3
import time
from uuid import uuid4
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from foundry.agent_server import model_usage, providers, server
from foundry.agent_server.endpoint_preflight import preflight
from foundry.analysis import AnalysisStore
from foundry.analysis_visibility import owns_private, thread, publish
from foundry.context import web_period, web_snapshots
from foundry.db import repository
from foundry.errors import FoundryError, WindowBusy
from foundry.identity import current
from foundry.task import TaskStore, now_iso
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.tool_contracts import finance_shortcuts
from foundry.web.deps import Principal, principal, registered_identity
from foundry.web import accounts, turn_context
from . import analysis, files, tasks
from .bridge import Call

router = APIRouter()


def _public_thread(row):
    return {k: v for k, v in row.items() if k != "_opening"}


def threads(user, *, internal=False):
    db = repository(user.var)
    if db:
        records = db.items("", "threads")
    else:
        path = user.var / "threads.json"
        records = json.loads(path.read_text()) if path.exists() else {}
    return records if internal else {k: _public_thread(v) for k, v in records.items()}


def visible(user, row):
    if user.role == "viewer" or row["preset"] == "viewer":
        return user.role == "viewer" and row["preset"] == "viewer" and owns_private(user, row)
    return user.role in {"manager", "analyst"} and (row["shared"] or owns_private(user, row))


def _turn_allowed(user):
    # A queued turn can outlive its HTTP session. Check the shared membership
    # overrides before the model call and again on every active turn heartbeat.
    path = user.var / "members.json"
    try:
        overrides = json.loads(path.read_text())
        account = overrides.get(user.id)
        return account is None or (not account.get("disabled") and user.role in accounts.roles_for(account)
                                   and not account.get("organizations"))
    except FileNotFoundError:
        return True
    except (OSError, ValueError, AttributeError, TypeError, KeyError, HTTPException):
        return False


def accessible_task(user, task_id):
    if user.organizations or not _turn_allowed(user):
        raise HTTPException(403, "成员权限已改变，请重新登录")
    if user.role != "viewer":
        return tasks.active(user, task_id, write=True)
    task = TaskStore(user.var).get(task_id)
    if task.lifecycle_status() != "active":
        raise HTTPException(404, "任务不可用")
    return task


def authorize(user, sid):
    row = threads(user).get(sid)
    if not row or not visible(user, row):
        raise HTTPException(404, "对话不存在")
    task = accessible_task(user, row["taskId"])
    if row.get("periodResultId") != turn_context.period(task):
        raise WindowBusy("对话所属期间已变化，请重新打开对话")
    return row


def _request_id(value):
    if value is None:
        return uuid4().hex
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise HTTPException(422, "请求编号无效")
    return value


def open_thread(user, task_id, *, seat="analysis", shared=False, title="", resume=False, window=None,
                context=None, opening=None):
    task = accessible_task(user, task_id)
    params = turn_context.intent(context)
    wid = turn_context.period(task, params.get("periodResultId"))
    viewer = user.role == "viewer"
    if viewer and (seat != "analysis" or shared or window or params.keys() - {"periodResultId"}):
        raise HTTPException(403, "只读账户仅可查询已认可卡片及已发布报告")
    if seat != "analysis" and params.keys() - {"periodResultId"}:
        raise HTTPException(422, "仅分析对话支持选中引用")
    if window and wid:
        raise HTTPException(409, "月度分析不能混用其他窗口")
    if window and (not isinstance(window, str) or window not in {r["window_id"] for r in task.windows()}):
        raise HTTPException(404, "该期间不属于此任务")
    origin = None
    if not viewer and params.keys() - {"periodResultId", "expectedContextRevision"}:
        origin = turn_context.resolve(user, task, params).get("_origin")
    if origin:
        # A client cannot choose this session. Reauthorize the server-owned
        # provenance instead of granting a fresh thread access to private data.
        row = authorize(user, origin)
        if (shared or window or row["shared"] or row["owner"] != user.id or row["taskId"] != task_id
                or row["preset"] != server.SEATS.get(seat) or row.get("periodResultId") != wid):
            raise WindowBusy("原对话与当前任务或期间不一致，请重新选择")
        # The preview above checked the current task view. An idle origin may
        # predate a same-period upload. Use the attachment/queue lock before
        # adopting that view, never widen an active or explicitly pinned turn.
        if params.get("fingerprint") and "expectedContextRevision" not in params:
            with Inbox(user.var, row).change() as state:
                if state["current"] or state["queue"]:
                    ctx, *_ = server.load_session(user.var, origin)
                else:
                    ctx, *_ = refresh_session(user.var, origin, row=row)
        else:
            ctx, *_ = server.load_session(user.var, origin)
        turn_context.resolve(user, task, params, row=row, ctx=ctx)
        return row
    db = task.store.db
    with db.lock("threads") if db else exclusive(user.var / ".threads.lock"):
        records = threads(user, internal=True)
        # A retried harnessOpen must reach the original inbox's durable request
        # claim, not allocate another session and start a second model turn.
        if opening:
            request_hash = hashlib.sha256(opening.encode()).hexdigest()
            for item in records.values():
                if (item["taskId"] == task.id and owns_private(user, item) and not item["shared"]
                        and item.get("_opening") == request_hash):
                    if item.get("periodResultId") != wid or item["preset"] != server.SEATS.get(seat):
                        raise WindowBusy("请求编号已用于其他对话")
                    return _public_thread(item)
        if resume:
            for item in sorted(records.values(), key=lambda r: r.get("created_at", ""), reverse=True):
                if (item["taskId"] == task.id and owns_private(user, item)
                        and item["preset"] == ("viewer" if viewer else "analysis") and not item["shared"]
                        and item.get("periodResultId") == wid):
                    if not viewer:
                        ctx, *_ = server.load_session(user.var, item["sessionId"])
                        if params.get("expectedContextRevision", ctx.context_revision) != ctx.context_revision:
                            raise WindowBusy("对话范围已变化，请刷新")
                    return _public_thread(item)
        if params.get("expectedContextRevision", 1) != 1:
            raise WindowBusy("对话范围已变化，请刷新")
        # Viewer threads deliberately have no registered analysis/tool seat.
        if viewer:
            result = {"sessionId": uuid4().hex, "seat": "viewer"}
        else:
            _, datasets = web_snapshots(task, web_period(task))
            result = server.register(user.var, {"role": seat, "taskId": task.id, "windowId": window,
                                                "_web_snapshot_ids": [d["id"] for d in datasets]})
        if turn_context.period(task) != wid:
            raise WindowBusy("期间版本已变化，请刷新")
        sid = result["sessionId"]
        item = {"taskId": task.id, "sessionId": sid, "owner": user.id, "preset": result["seat"],
                **({} if shared else {"ownerRole": user.role}),
                **({"_opening": request_hash} if opening else {}),
                **({"periodResultId": wid} if wid else {}),
                "shared": shared, "title": title or ("团队对话" if shared else "我的对话"), "created_at": now_iso()}
        if db:
            db.put("", "threads", sid, item, immutable=True)
        else:
            records[sid] = item
            write_json_atomic(user.var / "threads.json", records)
        return _public_thread(item)


class Stream:
    """The journal is authoritative. Notifications only reduce local wake-up latency."""
    def __init__(self, root=None, row=None, redis=None):
        self.root, self.row = root, row
        self.db = repository(root) if root else None
        self.redis = redis if self.db else None
        self.frames = []
        self.ready = asyncio.Event()
        if row:
            self.sid = row["sessionId"]
            self.task_id = row["taskId"]
            self.name = "chat/" + self.sid
            if self.redis:
                self.topic = f"foundry:{self.db.workspace}:chat:{self.task_id}:{self.sid}"
            self.path = root / "threads" / self.task_id / f"{self.sid}.sqlite"

    @contextmanager
    def local(self):
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            yield db

    def read(self, cursor=0):
        if not self.row:
            return self.frames[cursor:]
        if self.db:
            return self.db.events(self.task_id, self.name, cursor)
        with self.local() as db:
            return [(i, json.loads(text)) for i, text in db.execute(
                "SELECT id,payload FROM events WHERE id>? ORDER BY id", (cursor,))]

    @property
    def sequence(self):
        if not self.row:
            return len(self.frames)
        if self.db:
            return self.db.last_event(self.task_id, self.name)
        with self.local() as db:
            return db.execute("SELECT COALESCE(MAX(id),0) FROM events").fetchone()[0]

    def _append(self, event):
        if not self.row:
            self.frames.append((len(self.frames) + 1, event))
        elif self.db:
            self.db.append(self.task_id, self.name, event)
        else:
            with self.local() as db:
                db.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(event, ensure_ascii=False),))

    def emit(self, event):
        self._append(event)
        self.ready.set()

    async def write(self, frame):
        event = json.loads(frame.removeprefix(b"data: "))
        await asyncio.to_thread(self._append, event)
        self.ready.set()
        if self.redis:
            from redis.exceptions import RedisError
            try:
                await self.redis.publish(self.topic, "read")
            except RedisError:
                # The committed frame is still replayable from PostgreSQL.
                pass

    async def listen(self, sid, cursor):
        if self.row and sid != self.sid:
            raise HTTPException(404, "对话不存在")
        async with self.redis.pubsub() if self.redis else nullcontext() as subscriber:
            if subscriber:
                await subscriber.subscribe(self.topic)
            while True:
                self.ready.clear()
                for number, event in await asyncio.to_thread(self.read, cursor):
                    cursor = number
                    data = json.dumps({"sessionId": sid, "event": event}, ensure_ascii=False)
                    yield f"id: {cursor}\ndata: {data}\n\n"
                if subscriber:
                    if not await subscriber.get_message(timeout=15):
                        yield ": keepalive\n\n"
                else:
                    try:
                        await asyncio.wait_for(self.ready.wait(), timeout=2 if self.row else 15)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"


class Inbox:
    """Durable request claims and ordered turns, scoped to one task/thread."""
    def __init__(self, root, row):
        self.sid = row["sessionId"]
        self.task = row["taskId"]
        self.path = root / "threads" / self.task / (self.sid + ".json")
        self.db = repository(root)
        self.shared = row["shared"]

    def read(self):
        if self.db:
            state = self.db.get(self.task, "inboxes", self.sid)
        else:
            state = json.loads(self.path.read_text()) if self.path.exists() else None
        return state or {"queue": [], "seen": {}, "current": None}

    @contextmanager
    def change(self):
        with self.db.lock("inbox/" + self.sid) if self.db else exclusive(self.path.with_suffix(".lock")):
            state = self.read()
            if state["current"] and state["current"]["expires"] < time.time():
                # A lost worker may already have performed a tool write. Never replay that turn.
                state["current"] = None
            yield state
            if self.db:
                self.db.put(self.task, "inboxes", self.sid, state)
            else:
                write_json_atomic(self.path, state)

    @staticmethod
    def request_key(state, user, request_id):
        legacy = json.dumps([user.id, request_id])
        return legacy if legacy in state["seen"] else json.dumps([user.id, user.role, request_id])

    def enqueue(self, user, payload, *, binding=None):
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        with self.change() as state:
            key = self.request_key(state, user, payload["requestId"])
            if key in state["seen"]:
                if state["seen"][key] != digest:
                    raise HTTPException(409, "请求编号已用于另一条消息")
                return {"submitted": True, "duplicate": True}
            busy = bool(state["current"] or state["queue"])
            if busy and not self.shared:
                raise HTTPException(409, "当前对话正在回复")
            if len(state["queue"]) >= 32:
                raise HTTPException(429, "排队消息过多")
            state["seen"][key] = digest
            # Keep only selectors and the signature, never model projections or raw sources.
            queued = {**payload, "context": binding} if binding else payload
            state["queue"].append({"author": user.id, "role": user.role, "workspace": user.workspace_id,
                                   "actor": "assistant", "data": queued, "key": uuid4().hex})
            return {"submitted": True, "queued": busy, "requestId": payload["requestId"]}

    def claim(self):
        with self.change() as state:
            if state["current"] or not state["queue"]:
                return None
            item = state["queue"].pop(0)
            state["current"] = {"author": item["author"], "role": item["role"], "key": item["key"],
                                "expires": time.time() + 60, "controls": []}
            return item

    def control(self, user, command):
        with self.change() as state:
            running = state["current"]
            if not running:
                raise HTTPException(409, "当前没有正在进行的回复")
            if user.id != running["author"] or user.role != running.get("role", user.roles[0]):
                user.require("manager")
            running["controls"].append(command)

    def heartbeat(self, key, *, finish=False):
        with self.change() as state:
            running = state["current"]
            if not running or running["key"] != key:
                return None
            commands = running["controls"]
            if finish:
                state["current"] = None
            else:
                running.update(expires=time.time() + 60, controls=[])
            return commands


def refresh_session(root, sid, *, row=None):
    ctx, seat, path, saved = server.load_session(root, sid)
    if seat == "analysis" and not saved["pending"]:
        window = web_period(ctx.task)
        if row and row.get("periodResultId") != (window or {}).get("id"):
            raise WindowBusy("期间版本已变化，请刷新")
        _, datasets = web_snapshots(ctx.task, window)
        ids = [item["id"] for item in datasets]
        if not set(ctx.snapshot_ids) <= set(ids):
            raise WindowBusy("请重新打开当前版本的对话")
        if set(ids) != set(ctx.snapshot_ids):
            ctx.task.update_session_context(sid, snapshot_ids=ids)
            return server.load_session(root, sid)
    return ctx, seat, path, saved


def viewer_text(task, question):
    """No model, tool catalogue, raw snapshots or draft bindings on the viewer path."""
    from foundry.dashboards import matching_rows
    from foundry.finance_service import FinanceStore
    from foundry.report_collaboration import publications
    from .collaboration import public_board, published_state

    service = FinanceStore(task)
    lines = []
    window = web_period(task)
    if window:
        from foundry.period_view import PeriodView
        selected = PeriodView(service, window)
        reports, board = selected.reports(), selected.dashboard(public=True)
    else:
        reports, board = publications(task), service._dashboard()
    for publication in reports:
        draft = service.analysis.get_draft(publication["draft_id"])
        if "报告" in question or "文稿" in question or draft["title"] in question:
            lines.append(draft["title"] + "\n" + draft["body"])
    board = public_board(service, board) or {}
    cards = [card for card in board.get("cards", []) if card["kind"] == "figure"
             and ("看板" in question or "卡片" in question or card["title"] in question)]
    runs = {run["id"]: run for run in published_state(service, cards, [])["runs"]}
    for card in cards:
        select = card["select"]
        rows = matching_rows(runs[card["run_id"]]["result"]["rows"], select["match"])
        if len(rows) == 1 and select["column"] in rows[0][1]:
            row = rows[0][1]
            lines.append(f"{card['title']} {row.get('display_value', row[select['column']])}")
    return "\n".join(lines) or "只读查询未找到符合条件的已认可卡片或已发布文稿。"


def _models_for_turn(root, row, data, *, include_fallback=False):
    """Resolve at execution too, so disabling a queued model takes effect."""
    purpose = data.get("purpose") or ("draft" if row["preset"] == "author" else "analysis")
    policy = providers.profiles(root).get("policy") or {}
    profile, name = data.get("model_profile_id"), data.get("model")
    if not profile and not name and purpose != "default":
        choice = policy.get(purpose) or {}
        profile, name = choice.get("provider"), choice.get("model")
    primary = providers.resolve(root, profile, name)
    fallback = policy.get("fallback")
    backup = None
    if include_fallback and fallback and (
        fallback["provider"], fallback["model"]
    ) != (primary.get("providerId"), primary.get("modelId")):
        try:
            backup = providers.resolve(root, fallback["provider"], fallback["model"])
        except FoundryError:
            # An unavailable standby must not prevent a healthy primary call.
            pass
    return {"purpose": purpose, "model": primary, "fallback": backup}


class Chat(server.Conversations):
    def __init__(self, root, redis=None, *, state=None):
        super().__init__(root)
        self.state = state
        self.redis = redis
        self.streams = {}
        self.workers = {}

    def channel(self, sid, row=None):
        if sid not in self.streams:
            if row is None:
                raise FoundryError("未注册对话")
            self.streams[sid] = Stream(self.root, row, self.redis)
        return self.streams[sid]

    async def publish(self, child, event, *, turn=None):
        sid = child.parent_session_id
        channel = self.streams.get(sid)
        if not channel:
            raise FoundryError("子会话缺少已授权的父对话")
        task = await asyncio.to_thread(TaskStore(self.root).get, channel.task_id)
        members = await asyncio.to_thread(task.sessions)
        if not any(s["session_id"] == child.session_id and s.get("parent_session_id") == sid for s in members):
            raise FoundryError("子会话不属于当前任务和父对话")
        record = {"type": "child", "sessionId": child.session_id, "turn": turn, "event": event}
        await channel.write(server.encode_event(record))

    def wake(self, row):
        sid = row["sessionId"]
        if sid not in self.workers or self.workers[sid].done():
            self.workers[sid] = asyncio.create_task(self._drain(row))

    async def start(self, user, sid, body):
        row = await asyncio.to_thread(authorize, user, sid)
        request_id = _request_id(body.get("requestId"))
        profile, model = body.get("model_profile_id") or body.get("provider"), body.get("model")
        if any(value is not None and not isinstance(value, str) for value in (profile, model)):
            raise HTTPException(422, "只能选择服务端已登记的模型")
        data = {"requestId": request_id, "text": body.get("text"), "answers": body.get("answers"),
                "model_profile_id": profile, "model": model}
        params = turn_context.intent(body.get("context"))
        if row["preset"] not in ("analysis", "viewer") and params.keys() - {"periodResultId"}:
            raise HTTPException(422, "仅分析对话支持选中引用")
        if params:
            if row["preset"] == "viewer" and params.keys() - {"periodResultId"}:
                raise HTTPException(403, "只读用户不能引用分析资料")
            if params.get("periodResultId", row.get("periodResultId")) != row.get("periodResultId"):
                raise WindowBusy("对话与所选期间不匹配")
            data["context"] = params
        if "purpose" in body:
            if body["purpose"] not in ("default", "analysis", "draft"):
                raise HTTPException(422, "模型使用场景无效")
            data["purpose"] = body["purpose"]
        inbox = Inbox(self.root, row)
        binding = bound = None
        async with self.opening:
            state = await asyncio.to_thread(inbox.read)
            if inbox.request_key(state, user, request_id) not in state["seen"]:
                pending = []
                if row["preset"] != "viewer":
                    if params.get("refs") and not params.get("fingerprint"):
                        raise WindowBusy("请先预览并确认选中的引用")
                    if state["current"] or state["queue"] or "expectedContextRevision" in params:
                        ctx, _, _, saved = await asyncio.to_thread(server.load_session, self.root, sid)
                    else:
                        ctx, _, _, saved = await asyncio.to_thread(refresh_session, self.root, sid, row=row)
                    pending = saved["pending"]
                if pending:
                    if not isinstance(data["answers"], list) or len(data["answers"]) != len(pending):
                        raise HTTPException(409, "请先回答当前问题")
                elif not isinstance(data["text"], str) or not data["text"].strip() or data["answers"] is not None:
                    raise HTTPException(422, "请输入消息")
                if row["preset"] != "viewer":
                    bound = await asyncio.to_thread(turn_context.resolve, user, ctx.task, params, row=row, ctx=ctx)
                    binding = {**bound["_intent"], "expectedContextRevision": ctx.context_revision}
                    await asyncio.to_thread(model_usage.check_quota, user.var)
                    await asyncio.to_thread(_models_for_turn, user.var, row, data)
            ack = await asyncio.to_thread(inbox.enqueue, user, data, binding=binding)
            self.wake(row)
            if bound:
                ack["context"] = turn_context.receipt(bound)
            return ack

    def _authorize_turn(self, row, item):
        # Browser identity is captured when enqueuing. The worker may use only
        # that role while it remains granted, and is never a human approver.
        user = Principal(self.root, item["author"], item["role"], item["workspace"], "assistant")
        if self.state is not None and self.root != self.state.root:
            active = registered_identity(self.state, user, accounts.records(self.state), queued=True)
            user = replace(active, actor="assistant")
        if authorize(user, row["sessionId"]) != row:
            raise WindowBusy("对话已变化，请重新选择")
        return user

    async def _turn(self, row, item, channel, steering):
        user = await asyncio.to_thread(self._authorize_turn, row, item)
        identity_token = current.set(user)
        scope = thread.set(row)
        data = dict(item["data"])
        sid = row["sessionId"]
        try:
            if row["preset"] == "viewer":
                task = await asyncio.to_thread(accessible_task, user, row["taskId"])
                text = await asyncio.to_thread(viewer_text, task, data["text"])
                for event in [{"type": "start"}, {"type": "user", "text": data["text"],
                               "author": user.id, "requestId": data["requestId"]},
                              {"type": "text", "text": text}, {"type": "end", "pending": 0}]:
                    await channel.write(server.encode_event(event))
                return
            params = turn_context.intent(data.pop("context", None))
            if not params.get("fingerprint") or "expectedContextRevision" not in params:
                raise WindowBusy("排队消息缺少有效的资料版本，请重新发送")
            ctx, seat, path, saved = await asyncio.to_thread(server.load_session, self.root, sid)
            data["finance_context"] = await asyncio.to_thread(
                turn_context.resolve, user, ctx.task, params, row=row, ctx=ctx)
            ctx = replace(ctx, snapshot_ids=tuple(data["finance_context"]["snapshotIds"]))
            await asyncio.to_thread(model_usage.check_quota, user.var)
            if saved["events"] and not await asyncio.to_thread(lambda: channel.sequence):
                # Preserve history from sessions created before the durable event journal.
                for event in saved["events"]:
                    await channel.write(server.encode_event(event))
                children = path.with_suffix(".children")
                if children.is_file():
                    for line in (await asyncio.to_thread(children.read_text)).splitlines():
                        if line:
                            await channel.write(server.encode_event(json.loads(line)))
            if (bool(saved["pending"]) != isinstance(data["answers"], list)
                    or (saved["pending"] and len(saved["pending"]) != len(data["answers"]))):
                raise FoundryError("待回答的问题已变化，请刷新后重新发送")
            config = await asyncio.to_thread(_models_for_turn, user.var, row, data, include_fallback=True)
            await self.stream(channel, ctx, seat, path, saved, {**data, "author": user.id, **config}, steering)
        finally:
            thread.reset(scope)
            current.reset(identity_token)

    async def _drain(self, row):
        sid = row["sessionId"]
        channel = self.channel(sid, row)
        inbox = Inbox(self.root, row)
        while True:
            async with self.opening:
                item = await asyncio.to_thread(inbox.claim)
                if not item:
                    self.workers.pop(sid, None)
                    return
            steering = []
            run = asyncio.create_task(self._turn(row, item, channel, steering))
            self.active[sid] = run, steering
            try:
                while not run.done():
                    done, _ = await asyncio.wait([run], timeout=0.5)
                    if done:
                        break
                    commands = await asyncio.to_thread(inbox.heartbeat, item["key"])
                    if commands is None:
                        run.cancel()
                        break
                    try:
                        await asyncio.to_thread(self._authorize_turn, row, item)
                    except (HTTPException, FoundryError):
                        run.cancel()
                        break
                    for command in commands:
                        if command["action"] == "stop":
                            run.cancel()
                        else:
                            steering.append(command["text"])
                await run
            except asyncio.CancelledError:
                run.cancel()
                if asyncio.current_task().cancelling():
                    raise
                await channel.write(server.encode_event({"type": "stopped"}))
            except Exception as exc:
                message = "对话未完成，请核对当前问题或模型配置"
                if isinstance(exc, WindowBusy):
                    message = "资料或期间已变化，请重新选择后发送"
                elif isinstance(exc, model_usage.QuotaError):
                    message = "当前额度不足，排队消息未执行"
                elif isinstance(exc, HTTPException) and exc.status_code in (403, 404):
                    message = "对话或成员权限已变化，排队消息未执行"
                await channel.write(server.encode_event({"type": "error", "message": message}))
                await channel.write(server.encode_event({"type": "end", "pending": 0}))
            finally:
                if not run.done():
                    run.cancel()
                    await asyncio.gather(run, return_exceptions=True)
                self.active.pop(sid, None)
                await asyncio.to_thread(inbox.heartbeat, item["key"], finish=True)


def chat(request, user):
    chats = request.app.state.chats
    if user.var not in chats:
        chats[user.var] = Chat(user.var, request.app.state.changes.redis, state=request.app.state)
    return chats[user.var]


@router.get("/children")
async def events(request: Request, sessionId: str, user: Principal = Depends(principal),
                 last_event_id: int | None = Header(None)):
    row = await asyncio.to_thread(authorize, user, sessionId)
    if request.query_params.get("taskId", row["taskId"]) != row["taskId"]:
        raise HTTPException(404, "任务不匹配")
    if last_event_id is not None and not 0 <= last_event_id < 2**63:
        raise HTTPException(422, "事件编号无效")
    service = chat(request, user)
    channel = service.channel(sessionId, row)
    cursor = await asyncio.to_thread(lambda: channel.sequence) if last_event_id is None else last_event_id
    service.wake(row)
    async def authorized_events():
        cookie = request.cookies.get("foundry_session")
        async for frame in channel.listen(sessionId, cursor):
            if cookie not in request.app.state.sessions:
                break
            try:
                await asyncio.to_thread(authorize, user, sessionId)
            except (HTTPException, FoundryError):
                break
            yield frame
    return StreamingResponse(authorized_events(), media_type="text/event-stream",
                             headers={"X-Accel-Buffering": "no"})


@router.post("/tasks/{task_id}/assistant-context")
def preview(task_id: str, body: dict, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    task = accessible_task(user, task_id)
    return turn_context.receipt(turn_context.resolve(user, task, turn_context.intent(body)))


@router.get("/tasks/{task_id}/threads")
def listing(task_id: str, user: Principal = Depends(principal), periodResultId: str | None = None):
    task = accessible_task(user, task_id)
    wid = turn_context.period(task, periodResultId)
    return [row for row in threads(user).values()
            if row["taskId"] == task_id and visible(user, row) and row.get("periodResultId") == wid]


@router.post("/tasks/{task_id}/threads")
def create(task_id: str, body: dict, user: Principal = Depends(principal)):
    context = {"periodResultId": body["periodResultId"]} if "periodResultId" in body else {}
    return open_thread(user, task_id, shared=body.get("shared") is True,
                       title=str(body.get("title", ""))[:100], context=context)


def attachments(user, task_id, handles, sid=None):
    task = accessible_task(user, task_id)
    user.require("manager", "analyst")
    if not isinstance(handles, list) or not 1 <= len(handles) <= 32:
        raise HTTPException(422, "一次最多加入 32 个附件")
    wid = turn_context.period(task)
    # The importer may rebind this task between registration and archiving.
    with exclusive(user.var / "period_results" / "import.lock"):
        if sid is not None and (not isinstance(sid, str) or authorize(user, sid)["taskId"] != task_id):
            raise HTTPException(404, "附件任务不匹配")
        if turn_context.period(task) != wid:
            raise WindowBusy("期间已变化，请重新添加附件")
        ids = _archive(user, task, handles)
    for item in threads(user).values():
        if (item["taskId"] == task_id and item.get("periodResultId") == wid
                and item["preset"] == "analysis" and visible(user, item)
                and (not sid or item["sessionId"] == sid)):
            inbox = Inbox(user.var, item)
            with inbox.change() as state:
                if not state["current"] and not state["queue"]:
                    refresh_session(user.var, item["sessionId"], row=item)
    return ids


def _archive(user, task, handles):
    ids = []
    for handle in handles:
        source = files.resolve_file(user, handle)
        if source.suffix.lower() in {".xlsx", ".csv"}:
            receipt = analysis.add(user, task.id, [handle])[0]
            if receipt.get("duplicate_of"):
                # The ordinary upload service deduplicates across the task.
                # An identical attachment from a prior version needs a new binding.
                _, visible = web_snapshots(task, web_period(task))
                allowed = {d["id"] for d in visible}
                if receipt["id"] not in allowed:
                    receipt = AnalysisStore(task).add_dataset(source, name=source.name, allowed=allowed)
            ids.append(receipt["id"])
        elif source.suffix.lower() in {".docx", ".pdf"}:
            from foundry.render.host import import_source
            from foundry.report_documents import report_document_markdown
            store = AnalysisStore(task)
            item = store.add_report_source(source)["source"]
            imported = import_source(store, item["id"])
            with TemporaryDirectory(dir=user.var) as folder:
                md = Path(folder) / "reference.md"
                md.write_text(report_document_markdown(imported["document"]), encoding="utf-8")
                store.add_dataset(md, name=source.name, allow_duplicate=True,
                                  metadata={"report_source_id": item["id"], "needs_review": True})
            ids.append(item["id"])
        else:
            raise HTTPException(422, "不支持的附件格式")
    return ids


@router.post("/tasks/{task_id}/threads/{sid}/runs/{run_id}/publish")
def publish_run(task_id: str, sid: str, run_id: str, user: Principal = Depends(principal)):
    row = authorize(user, sid)
    if row["taskId"] != task_id or row["owner"] != user.id or row["shared"]:
        raise HTTPException(403, "只能发布本人私有对话的运行")
    task = tasks.active(user, task_id, write=True)
    return publish(task, AnalysisStore(task).get_run(run_id), row, user)


async def handle(method: str, body: Call, request: Request, user: Principal = Depends(principal)):
    args = body.args
    if user.role == "viewer":
        if method not in {"agentResume", "agentHistory", "agentSend", "agentControl", "harnessStatus"}:
            raise HTTPException(403, "只读用户不能使用分析工具")
    else:
        user.require("manager", "analyst", "admin")
    if method == "providersList":
        return await asyncio.to_thread(providers.public, user.var)
    if method in ("providerPreflight", "providerDiscoverModels"):
        if len(args) != 2 or not all(isinstance(value, str) and value for value in args):
            raise HTTPException(422, "只能选择服务端已登记的模型")
        config = await asyncio.to_thread(providers.resolve, user.var, *args)
        try:
            async with asyncio.timeout(12):
                result = await preflight(config)
        except (RuntimeError, ValueError, TimeoutError):
            raise HTTPException(422, "服务商未返回模型目录，请联系组织管理员检查连接或进行调用测试") from None
        # The personal settings page can verify registered entries but cannot
        # discover disabled or unregistered models from an upstream listing.
        catalogue = await asyncio.to_thread(providers.public, user.var)
        enabled = {m["modelId"] for p in catalogue["providers"] if p["id"] == args[0] for m in p["models"]}
        names = [name for name in result["models"] if name in enabled and not providers.contains_credential(config, name)]
        return names if method == "providerDiscoverModels" else {**result, "models": names}
    if method == "harnessStatus":
        return {"wiring": {"state": "ready"}, "consequence": None, "origin": None}
    if not args or not isinstance(args[0], str):
        raise HTTPException(422, "缺少任务或对话")
    service = chat(request, user)
    if method == "agentResume" and len(args) in (1, 2):
        return await asyncio.to_thread(open_thread, user, args[0], resume=True,
                                       context=args[1] if len(args) == 2 else None)
    if method == "agentAttach" and len(args) in (2, 3):
        return await asyncio.to_thread(attachments, user, *args)
    if method == "harnessOpen" and len(args) in (2, 3) and isinstance(args[1], str):
        seed = args[2] if len(args) > 2 and isinstance(args[2], dict) else {}
        opening = _request_id(seed.get("requestId")) if seed.get("submit") is True and seed.get("verbatim") else None
        params = turn_context.intent(seed.get("context"))
        if opening and params.get("refs") and not params.get("fingerprint"):
            raise WindowBusy("请先预览并确认选中的引用")
        item = await asyncio.to_thread(open_thread, user, args[1], seat=args[0], window=seed.get("windowId"),
                                       context=params, opening=opening)
        if opening:
            payload = {"text": seed["verbatim"], "requestId": opening, "context": params}
            if "purpose" in seed:
                payload["purpose"] = seed["purpose"]
            result = await service.start(user, item["sessionId"], payload)
            return {**item, **result}
        return {**item, "draft": seed.get("verbatim")}
    sid = args[0]
    row = await asyncio.to_thread(authorize, user, sid)
    if method == "agentHistory":
        channel = service.channel(sid, row)
        state = await asyncio.to_thread(Inbox(user.var, row).read)
        if state["queue"] or (state["current"] and state["current"]["expires"] < time.time()):
            service.wake(row)
        viewer = row["preset"] == "viewer"
        if viewer:
            saved = {"pending": [], "events": []}
        else:
            ctx, _, path, saved = await asyncio.to_thread(server.load_session, user.var, sid)
        recorded = await asyncio.to_thread(channel.read)
        history = [event for _, event in recorded if event["type"] not in {"start", "end"}]
        if not history and not viewer:
            history = list(saved["events"])
            if (children := path.with_suffix(".children")).is_file():
                history.extend(json.loads(line) for line in children.read_text().splitlines() if line)
        return {**row, "seat": row["preset"], "shortcuts": [] if viewer else finance_shortcuts(), "events": history,
                **({} if viewer else {"contextRevision": ctx.context_revision}),
                "memberId": user.id, "canManage": user.role == "manager",
                "turnAuthor": (state.get("current") or {}).get("author"),
                "running": bool(state["current"] or state["queue"]), "pending": len(saved["pending"]),
                "lastEventId": recorded[-1][0] if recorded else 0}
    if method == "agentPublishRun" and len(args) == 2 and isinstance(args[1], str):
        return await asyncio.to_thread(publish_run, row["taskId"], sid, args[1], user)
    if method == "agentSend" and len(args) == 2 and isinstance(args[1], dict):
        return await service.start(user, sid, args[1])
    if method == "agentControl" and len(args) >= 2:
        if args[1] == "stop":
            command = {"action": "stop"}
        elif args[1] == "steer" and len(args) == 3 and isinstance(args[2], str) and args[2].strip():
            command = {"action": "steer", "text": args[2]}
        else:
            raise HTTPException(422, "未知对话操作")
        await asyncio.to_thread(Inbox(user.var, row).control, user, command)
        return {"ok": True}
    raise HTTPException(422, "对话操作参数有误")


def endpoint(name):
    async def route(body: Call, request: Request, user: Principal = Depends(principal)):
        return await handle(name, body, request, user)
    return route


for name in ("providersList", "providerPreflight", "providerDiscoverModels", "agentResume", "agentAttach",
             "agentHistory", "agentSend", "agentControl", "agentPublishRun", "harnessOpen", "harnessStatus"):
    router.add_api_route("/bridge/" + name, endpoint(name), methods=["POST"])
