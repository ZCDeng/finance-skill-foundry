"""Run one level of analysis children under JobStore's frozen registrations."""
from __future__ import annotations

import asyncio
import contextvars
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from agentscope.event import ReplyFinishedReason
from agentscope.message import Msg, ToolCallBlock, ToolResultBlock, UserMsg
from agentscope.state import AgentState
from agentscope.tool import ToolBase

from foundry.analysis_jobs import TERMINAL, JobStore
from foundry.context import CallContext
from foundry.errors import FoundryError


@dataclass(frozen=True)
class ChildRequest:
    """Construct a fresh agent with these tools and history, then send prompt once."""

    session_id: str
    parent_session_id: str
    job_id: str
    workspace: Path
    mode: str
    label: str
    prompt: str
    context: list[Msg]
    tools: list[ToolBase]
    seat: str = "child"
    max_depth: int = 1


Delegate = Callable[[ChildRequest], Awaitable[str]]


def agent_delegate(*, var_root: Path, model_factory: Callable, publish=None,
                   middlewares=(), deadline_at=None) -> Delegate:
    """Use the same configured model factory, never the parent's mutable agent."""
    from .agent import create_agent

    async def run(request: ChildRequest) -> str:
        model = await asyncio.to_thread(model_factory)
        child = create_agent(
            model=model, tools=request.tools, seat=request.seat, session_id=request.session_id,
            var_root=var_root, steering=[], middlewares=middlewares,
            state=AgentState(session_id=request.session_id, context=request.context),
        )
        if deadline_at is not None:
            child.deadline_at = deadline_at
        message = UserMsg("user", request.prompt)
        if publish is None:
            reply = await child.reply(message)
        else:
            from .protocol import PublicReply
            public = PublicReply()
            reply = None
            await publish(request, {"type": "start"})
            try:
                async for item in child.reply_stream(message, yield_final_msg=True):
                    if isinstance(item, Msg):
                        reply = item
                    for event in public.events(item):
                        await publish(request, event)
            finally:
                await publish(request, {"type": "end", "pending": 0})
            if reply is None:
                raise FoundryError("child did not finish")
        if reply.finished_reason != ReplyFinishedReason.COMPLETED:
            raise FoundryError(f"child stopped before completion: {reply.finished_reason}")
        return reply.get_text_content()

    return run


def fork_context(state: AgentState) -> list[Msg]:
    """Copy paired calls, including signatures. Never synthesize interrupt results."""
    history = []
    for source in state.context:
        msg = source.model_copy(deep=True)
        if msg.id == state.reply_id and msg.role == "assistant":
            # Match Agent.interrupt_reply by ID, not by ToolCallState. A batch
            # may contain both completed pairs and several outstanding calls.
            pending = {}
            for index, block in enumerate(msg.content):
                if isinstance(block, ToolCallBlock):
                    pending[block.id] = index
                elif isinstance(block, ToolResultBlock):
                    pending.pop(block.id, None)
            missing = set(pending.values())
            msg.content = [block for i, block in enumerate(msg.content) if i not in missing]
            if not msg.content:
                continue
        history.append(msg)
    return history


class Subagents:
    """One parent runtime. Child text cannot select a terminal job status."""

    # The HTTP service rebuilds toolkits between turns. Keep a strong reference
    # until settlement and let a later turn drain the same owner's running job.
    active: dict[tuple[Path, str, str], asyncio.Task] = {}

    def __init__(self, delegate: Delegate | None, child_tools: Callable[[str], list[ToolBase]]):
        self.delegate = delegate
        self.child_tools = child_tools

    async def call(self, context: CallContext, name: str, args: dict, state: AgentState | None) -> dict:
        store = await asyncio.to_thread(JobStore, context.task)
        owner = context.session_id
        if name == "analysis-job-cancel":
            job = await asyncio.to_thread(store.cancel, args["job"], session_id=owner)
            if job["kind"] != "child" or job["status"] in TERMINAL:
                return job
            task = self.active.get((store.root, owner, job["id"]))
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            # Also covers a task cancelled before its first scheduling turn.
            return await self._settle(store, job, "cancelled", {"reason": "cancelled by parent"})

        retry = name == "analysis-job-retry"
        if retry:
            previous = await asyncio.to_thread(store.get, args["job"], session_id=owner)
            if previous["kind"] == "script":
                return await asyncio.to_thread(store.retry, args["job"], context)
            spec = previous["spec"]
        else:
            spec = args
        if self.delegate is None:
            raise FoundryError("child execution is unavailable")
        history = []
        if spec.get("mode") == "fork":
            if not isinstance(state, AgentState) or state.session_id != owner:
                raise FoundryError("fork requires this session's live parent state")
            if retry and previous["context_revision"] != context.context_revision:
                raise FoundryError("cannot fork newer history into an older frozen context")
            history = fork_context(state)

        def provision():
            if retry:
                return store.retry(args["job"], context, runtime_pid=os.getpid())
            return store.create(context, "child", spec, runtime_pid=os.getpid())

        creation = asyncio.create_task(asyncio.to_thread(provision))
        try:
            job = await asyncio.shield(creation)
            request = ChildRequest(
                session_id=job["child_session_id"], parent_session_id=owner, job_id=job["id"],
                workspace=Path(job["context"]["workspace_path"]), mode=job["spec"]["mode"],
                label=job["spec"]["label"], prompt=job["spec"]["prompt"],
                context=history, tools=await asyncio.to_thread(self.child_tools, job["child_session_id"]),
            )
            job = await asyncio.to_thread(
                store.started, job["id"], session_id=owner,
                child_session_id=request.session_id, runtime_pid=os.getpid(),
            )
            if job["status"] != "running" or job["cancel_requested"]:
                return await self._settle(store, job, "cancelled", {})
            key = (store.root, owner, job["id"])
            task = asyncio.create_task(self._run(store, job, request), context=contextvars.Context())
            self.active[key] = task
            task.add_done_callback(lambda _: self.active.pop(key, None))
            return job
        except asyncio.CancelledError:
            await self._settle(store, await creation, "cancelled", {})
            raise
        except Exception as exc:
            if creation.exception() is None:
                await self._settle(store, creation.result(), "failed", {"error": str(exc)})
            raise

    @staticmethod
    async def _settle(store: JobStore, job: dict, status: str, result: dict) -> dict:
        return await asyncio.to_thread(
            store.settle, job["id"], status, result,
            session_id=job["session_id"], child_session_id=job["child_session_id"],
        )

    async def _run(self, store: JobStore, job: dict, request: ChildRequest) -> None:
        try:
            output = await self.delegate(request)
            if asyncio.current_task().cancelling():
                raise asyncio.CancelledError
            if not isinstance(output, str):
                raise FoundryError("child runner must return the final text")
            await self._settle(store, job, "completed", {"output": output})
        except asyncio.CancelledError:
            await self._settle(store, job, "cancelled", {"reason": "child interrupted"})
            raise
        except Exception as exc:
            await self._settle(store, job, "failed", {"error": str(exc)[:2000]})


class InferenceSlots:
    """Keep a foreground slot free, or queue children until a single GPU is idle."""

    def __init__(self, total: int):
        if total < 1:
            raise ValueError("Slot count must be positive")
        self.total = total
        self.foreground = self.background = self.waiting = 0
        self.changed = asyncio.Condition()

    async def enter(self):
        async with self.changed:
            self.waiting += 1
            try:
                await self.changed.wait_for(lambda: self.background + self.foreground < self.total)
                self.foreground += 1
            finally:
                self.waiting -= 1
                self.changed.notify_all()

    async def leave(self):
        async with self.changed:
            self.foreground -= 1
            self.changed.notify_all()

    def wrap(self, delegate):
        async def run(request):
            async with self.changed:
                await self.changed.wait_for(lambda: (
                    self.waiting == 0 and self.background < max(1, self.total - 1)
                    and self.foreground + self.background < self.total
                ))
                self.background += 1
            try:
                return await delegate(request)
            finally:
                async with self.changed:
                    self.background -= 1
                    self.changed.notify_all()
        return run
