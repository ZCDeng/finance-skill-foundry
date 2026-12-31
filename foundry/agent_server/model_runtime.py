"""Meter the AgentScope SDK boundary, without replaying an agent reply or tool."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
from copy import deepcopy
from functools import partial

from agentscope.event import ReplyFinishedReason
from agentscope.message import Msg, TextBlock
from agentscope.middleware import MiddlewareBase
from agentscope.model import FinishedReason

from foundry.errors import FoundryError
from .compaction import completed_response
from .middlewares import _sync_provider, clean_foreign_signatures
from .model_usage import Attempt, QuotaError, is_retryable, measured_call


def install_meter(model, root, config, purpose, *, failover):
    # AgentScope 2.0.13 invokes _call_api once per SDK request, including
    # continuations, retries and context summaries. Don't patch the SDK class.
    call_api = model._call_api
    model.foundry_purpose = purpose
    model.foundry_calls = 0
    if failover:
        model.max_retries = 0
    # Avoid unobservable retries below AgentScope in OpenAI/Anthropic clients.
    client = getattr(model, "client", None)
    if hasattr(client, "max_retries"):
        client.max_retries = 0

    async def call(*args, **kwargs):
        model.foundry_calls += 1
        model.foundry_attempt = Attempt()
        model.foundry_quota_error = None
        try:
            return await measured_call(root, config, purpose, partial(call_api, *args, **kwargs),
                                       attempt=model.foundry_attempt)
        except QuotaError as exc:
            # The SDK emits a generic failure event ahead of the exception.
            model.foundry_quota_error = str(exc)
            raise

    model._call_api = call
    return model


class ModelRouting(MiddlewareBase):
    """Inside the public output gate, outside the tool loop. Shared by child agents."""

    def __init__(self, backup=None):
        self.backup = backup

    async def on_reply(self, agent, input_kwargs, next_handler):
        # AgentScope emits a synthetic assistant message for an interrupted
        # turn. Let the server and child job owner handle the stop instead.
        async with aclosing(next_handler()) as stream:
            async for item in stream:
                if isinstance(item, Msg) and item.finished_reason == ReplyFinishedReason.INTERRUPTED:
                    raise asyncio.CancelledError()
                yield item

    async def on_model_call(self, agent, input_kwargs, next_handler):
        primary = input_kwargs["current_model"]
        first = primary.foundry_calls == 0
        try:
            # The enclosing finance gate already requires an aggregate. Observe
            # lazy stream failures here before giving that aggregate to the gate.
            response = await completed_response(await next_handler())
        except Exception as exc:
            if (not self.backup or not first or primary.foundry_calls != 1 or primary.foundry_attempt.has_output
                    or primary.foundry_attempt.error in {"blocked", "cancelled"}
                    or not is_retryable(exc) or agent.steering):
                raise
            backup = await asyncio.to_thread(self.backup, primary.foundry_purpose)
            messages = deepcopy(input_kwargs["messages"])
            if primary.foundry_provider != backup.foundry_provider:
                clean_foreign_signatures(messages)
            if messages and messages[0].role == "system":
                for block in messages[0].get_content_blocks():
                    if isinstance(block, TextBlock):
                        block.text = block.text.replace(f"当前模型 {primary.model}。", f"当前模型 {backup.model}。", 1)
            if await backup.count_tokens(messages, input_kwargs["tools"]) >= backup.context_size:
                raise FoundryError("备用模型的上下文窗口不足") from None
            agent.model = backup
            _sync_provider(agent, backup)
            response = await completed_response(await next_handler(current_model=backup, messages=messages))
        # AgentScope translates cancellation both before and during streaming.
        if response.finished_reason == FinishedReason.INTERRUPTED:
            raise asyncio.CancelledError()
        return response
