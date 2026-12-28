"""Chat Completions adaptations for gateways and local Jinja chat templates."""

from __future__ import annotations

from contextlib import aclosing, asynccontextmanager
from datetime import datetime
from uuid import uuid4

from agentscope.formatter import DeepSeekChatFormatter
from agentscope.message import Msg, TextBlock, ThinkingBlock
from agentscope.model import ChatResponse, OpenAIChatModel


class ReasoningOpenAICompatFormatter(DeepSeekChatFormatter):
    """Reuse AgentScope's native text, hint, tool and reasoning grouping."""

    reasoning_content: bool = True

    async def format(self, msgs: list[Msg]) -> list[dict]:
        messages = await super().format(msgs)
        for message in messages:
            message.pop("name", None)
            if not self.reasoning_content:
                message.pop("reasoning_content", None)
            if message.get("content") is None:
                message["content"] = ""
        return messages


class _InlineThinking:
    """Only hold a possible tag prefix between deltas, never a whole answer."""

    def __init__(self):
        self.private = False
        self.pending = ""
        self.block_id = uuid4().hex

    def _block(self, text):
        if self.private:
            return ThinkingBlock(id=self.block_id, thinking=text)
        return TextBlock(id=self.block_id, text=text)

    def feed(self, text):
        text = self.pending + text
        self.pending = ""
        while text:
            tag = "</think>" if self.private else "<think>"
            before, match, after = text.partition(tag)
            if not match:
                start = before.rfind("<")
                if start >= 0 and tag.startswith(before[start:]):
                    self.pending = before[start:]
                    before = before[:start]
            if before:
                yield self._block(before)
            if match:
                self.private = not self.private
                self.block_id = uuid4().hex
            text = after

    def split(self, blocks, *, final=False):
        for block in blocks:
            if isinstance(block, TextBlock):
                yield from self.feed(block.text)
            else:
                yield block
        if final and self.pending:
            yield self._block(self.pending)
            self.pending = ""


@asynccontextmanager
async def _normalized_stream(response, step):
    """Repair tool fragments before AgentScope turns them into start events."""
    async with response as stream:
        yield _normalize_tools(stream, step)


async def _normalize_tools(stream, step):
    ids, names, pending = {}, {}, {}
    async for chunk in stream:
        for choice in chunk.choices:
            if choice.index != 0 or choice.delta is None:
                continue
            delta = choice.delta
            ready = []
            for position, call in enumerate(delta.tool_calls or []):
                index = call.index if call.index is not None else position
                if call.id:
                    ids.setdefault(index, call.id)
                fn = call.function
                if fn is None:
                    if index not in names:
                        pending.setdefault(index, [])
                    continue
                if fn.name:
                    names.setdefault(index, fn.name)
                if index not in names:
                    pending.setdefault(index, []).append(fn.arguments or "")
                    continue
                call.index = index
                call.id = ids.setdefault(index, f"call_{step}_{index}")
                fn.name = names[index]
                fn.arguments = "".join(pending.pop(index, [])) + (fn.arguments or "")
                ready.append(call)
            delta.tool_calls = ready
            if choice.finish_reason and pending:
                raise ValueError("Tool call ended without a function name")
        yield chunk


def _next_step(messages):
    # One AgentScope assistant message may contain several tool rounds.
    # Count serialized turns and avoid reusing IDs after history compression.
    turns = [msg["tool_calls"] for msg in messages if msg.get("tool_calls")]
    used = {call["id"].rpartition("_")[0] for calls in turns for call in calls}
    step = len(turns) + 1
    while f"call_{step}" in used:
        step += 1
    return step


class OpenAICompatChatModel(OpenAIChatModel):
    """Keep AgentScope retry, usage, EOF and accumulation semantics."""

    def __init__(self, *, compat: dict, **kwargs):
        self.max_tokens_field = compat.get("maxTokensField", "max_tokens")
        if self.max_tokens_field not in {"max_tokens", "max_completion_tokens"}:
            raise ValueError("Invalid compat.maxTokensField")
        self.stream_options = compat.get("streamOptions", True)
        self.omit_none = compat.get("omitReasoningEffortNone", True)
        super().__init__(**kwargs)

    async def _call_api(self, model_name, messages, tools=None, tool_choice=None, **kwargs):
        # The native model unconditionally adds stream_options and picks a
        # token field. Build this request before the SDK serializes it.
        params = self.parameters
        options = {
            "model": model_name,
            "messages": await self.formatter.format(messages),
            "stream": self.stream,
        }
        if params.temperature is not None:
            options["temperature"] = params.temperature
        if params.top_p is not None:
            options["top_p"] = params.top_p
        if self.extra_body:
            options["extra_body"] = dict(self.extra_body)
        if params.thinking_enable is False:
            options["reasoning_effort"] = "none"
        elif params.reasoning_effort:
            options["reasoning_effort"] = params.reasoning_effort
        options.update(kwargs)
        limit = options.pop("max_completion_tokens", params.max_tokens)
        limit = options.pop("max_tokens", limit)
        if limit is not None:
            options[self.max_tokens_field] = limit
        if self.omit_none and options.get("reasoning_effort") == "none":
            options.pop("reasoning_effort")
        if self.stream and self.stream_options:
            options.setdefault("stream_options", {"include_usage": True})
        else:
            options.pop("stream_options", None)
        definitions, choice = self._format_tools(tools, tool_choice)
        if definitions:
            options["tools"] = definitions
            if not params.parallel_tool_calls:
                options["parallel_tool_calls"] = False
        if choice is not None:
            options["tool_choice"] = choice

        step = _next_step(options["messages"])
        start = datetime.now()
        response = await self.client.chat.completions.create(**options)
        if self.stream:
            return self._split_stream(start, _normalized_stream(response, step))
        for choice in response.choices:
            for index, call in enumerate(choice.message.tool_calls or []):
                call.id = call.id or f"call_{step}_{index}"
        result = self._parse_completion_response(start, response)
        result.content = list(_InlineThinking().split(result.content, final=True))
        return result

    async def _split_stream(self, start, stream):
        splitter = _InlineThinking()
        async with aclosing(super()._parse_stream_response(start, stream)) as chunks:
            async for chunk in chunks:
                chunk.content = list(splitter.split(chunk.content))
                yield chunk
        if splitter.pending:
            yield ChatResponse(id=chunk.id, content=list(splitter.split([], final=True)), is_last=False)
