"""Plain-text compaction. A model summary never supplies financial authority."""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
from contextlib import aclosing

from agentscope.message import SystemMsg, TextBlock, UserMsg
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse, FinishedReason

from foundry.billing_detail import BillingDetailStore
from foundry.context import resolve_context
from foundry.errors import FoundryError


def _window_facts(root, session_id):
    try:
        ctx = resolve_context(root, session_id=session_id)
        try:
            confirmed = BillingDetailStore(ctx.task, actor="assistant").caliber()["confirmed"]
            return {
                "task_id": ctx.task_id, "window_id": ctx.window_id,
                "state": ctx.window.state if ctx.window else None,
                "context_revision": ctx.context_revision, "snapshot_ids": ctx.snapshot_ids,
            }, (confirmed or {}).get("version")
        finally:
            if ctx.window:
                ctx.window.close()
    except (FoundryError, OSError, ValueError, KeyError):
        # Never fall back to the operator's current task or a proposed caliber.
        return {"state": "unavailable"}, None


async def facts(agent):
    window, caliber = await asyncio.to_thread(_window_facts, agent.var_root, agent.state.session_id)
    return json.dumps({
        "WindowFacts": window, "caliber_version": caliber,
        "run_id": (agent.finance.get("capture") or {}).get("run_id"),
        "delivery_guard": agent.finance.get("delivery_guard", "unverified"),
        "deadline_at": agent.deadline_at,
    }, ensure_ascii=False, separators=(",", ":"))


async def completed_response(result) -> ChatResponse:
    """Only the SDK's aggregate has the authoritative text, signatures and usage."""
    if inspect.isasyncgen(result):
        complete = None
        async with aclosing(result):
            async for chunk in result:
                if chunk.is_last:
                    complete = chunk
        result = complete
    if not isinstance(result, ChatResponse) or not result.is_last:
        raise RuntimeError("Incomplete AgentScope model stream")
    return result


async def _summary(model, previous, messages, instructions):
    prompt = "仅用纯文本按目标、已完成、待核实、下一步四项简短摘要。保留资料标识，不推断完成状态。"
    if instructions:
        prompt += "\n" + str(instructions.hint)
    inputs = [SystemMsg(name="system", content=prompt)]
    if previous:
        inputs.append(UserMsg(name="user", content=previous))
    inputs.extend(messages)
    limit = model.context_size * .85
    # Drop whole messages, never a tool result without its paired call.
    while len(inputs) > 1 and await model.count_tokens(messages=inputs, tools=None) > limit:
        inputs.pop(1)
    if len(inputs) == 1:
        return ""
    result = await completed_response(await model(messages=inputs, tools=None, tool_choice=None))
    if result.finished_reason != FinishedReason.COMPLETED:
        return ""
    return "".join(b.text for b in result.content if isinstance(b, TextBlock)).strip()


class FinanceCompactionMiddleware(MiddlewareBase):
    async def on_compress_context(self, agent, input_kwargs, next_handler):
        cfg = input_kwargs["context_config"] or agent.context_config
        model, state = agent.model, agent.state
        prepared = await agent._prepare_model_input()
        if await model.count_tokens(**prepared) < cfg.trigger_ratio * model.context_size:
            return

        # One SDK assistant message can span many tool rounds. Its own splitter
        # keeps pending calls and never strands a result without its call.
        overhead = await model.count_tokens(
            messages=prepared["messages"][:1 + bool(state.summary)], tools=prepared["tools"]
        )
        earlier, recent = await agent._split_context_for_compression(
            overhead + cfg.reserve_ratio * model.context_size, prepared["tools"]
        )

        summary = ""
        if earlier or state.summary:
            try:
                summary = await _summary(model, state.summary, earlier, input_kwargs["instructions"])
                if summary and await model.count_tokens(
                    messages=[UserMsg(name="user", content=summary)], tools=None
                ) > model.context_size * .25:
                    summary = ""
            except Exception:
                summary = ""
                logging.getLogger(__name__).warning("Finance context summary unavailable")
        # Refresh *after* the await, including on an empty or failed summary.
        authority = await facts(agent)
        state.summary = (summary or "历史已压缩，继续前请用工具核实依据。") + "\n" + authority
        state.context[:] = recent
