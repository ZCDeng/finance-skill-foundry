"""Construct a single AgentScope model from a resolved provider and model entry."""

from __future__ import annotations

from copy import deepcopy

import httpx
from agentscope import credential, model
from agentscope.formatter import DashScopeChatFormatter
from agentscope.message import Msg, ThinkingBlock, ToolCallBlock, ToolResultBlock

from .endpoint_preflight import COMPATIBLE, Endpoint, positive_int, remove_auth
from .openai_compat import OpenAICompatChatModel, ReasoningOpenAICompatFormatter


_NATIVE = {
    "dashscope": (model.DashScopeChatModel, credential.DashScopeCredential),
    "deepseek": (model.DeepSeekChatModel, credential.DeepSeekCredential),
    "openai": (model.OpenAIChatModel, credential.OpenAICredential),
    "anthropic": (model.AnthropicChatModel, credential.AnthropicCredential),
    "zhipu": (model.ZhipuChatModel, credential.ZhipuCredential),
    "moonshot": (model.MoonshotChatModel, credential.MoonshotCredential),
    "minimax": (model.MiniMaxChatModel, credential.MiniMaxCredential),
}


class _OllamaChatModel(model.OllamaChatModel):
    async def _call_api(self, model_name, messages, tools=None, tool_choice=None, **kwargs):
        # AgentScope replaces its entire options dictionary with caller options.
        options = {}
        if self.parameters.max_tokens is not None:
            options["num_predict"] = self.parameters.max_tokens
        if self.parameters.temperature is not None:
            options["temperature"] = self.parameters.temperature
        options.update(kwargs.pop("options", {}))
        options["num_ctx"] = self.context_size
        if tool_choice and tool_choice.mode == "none":
            tools = tool_choice = None
        return await super()._call_api(model_name, messages, tools, tool_choice, options=options, **kwargs)


def build_model(config: dict, *, probe: bool = False, reply_limit: int = 128) -> model.ChatModelBase:
    """Use the selected model's explicit budget and the provider's native formatter."""
    endpoint = Endpoint.from_config(config)
    name = (config.get("modelId") or "").strip()
    context = positive_int(config.get("contextWindow"))
    if not name or not context:
        raise ValueError("modelId and a positive contextWindow are required")
    kind, url = endpoint.kind, endpoint.base_url
    key = endpoint.api_key or "keyless-placeholder"
    hooks = {} if endpoint.api_key else {"request": [remove_auth]}
    common = {"model": name, "context_size": context}
    compat = config.get("compat") or {}
    if probe:
        common.update(stream=False, max_retries=0)

    if kind == "ollama":
        if probe:
            common["parameters"] = _OllamaChatModel.Parameters(max_tokens=reply_limit)
        return _OllamaChatModel(
            credential=credential.OllamaCredential(host=url),
            client_kwargs={
                "headers": endpoint.request_headers(),
                "event_hooks": hooks,
                "trust_env": not endpoint.local,
                "follow_redirects": False,
            },
            **common,
        )
    if kind == "gemini":
        if probe:
            common["parameters"] = model.GeminiChatModel.Parameters(max_tokens=reply_limit)
        options = {"headers": endpoint.headers, "base_url": url}
        if not endpoint.api_key or endpoint.local:
            # Otherwise genai can prefer aiohttp and bypass HTTPX hooks.
            options["httpx_async_client"] = httpx.AsyncClient(event_hooks=hooks, trust_env=not endpoint.local)
        if url.endswith(("/v1", "/v1beta")):
            options["base_url"], options["api_version"] = url.rsplit("/", 1)
        return model.GeminiChatModel(
            credential=credential.GeminiCredential(api_key=key),
            client_kwargs={"http_options": options},
            **common,
        )

    # Never let an SDK follow a redirect outside the approved endpoint.
    # Each SDK owns its transport type (Anthropic 2.x uses httpx2).
    if kind in {"anthropic", "minimax"}:
        from anthropic import DefaultAsyncHttpxClient
    else:
        from openai import DefaultAsyncHttpxClient
    kwargs = {"default_headers": endpoint.headers, "http_client": DefaultAsyncHttpxClient(
        event_hooks=hooks, trust_env=not endpoint.local, follow_redirects=False,
    )}
    if probe:
        kwargs["max_retries"] = 0
    if kind in COMPATIBLE:
        cls, credentials = OpenAICompatChatModel, credential.OpenAICredential
        common["formatter"] = ReasoningOpenAICompatFormatter(
            reasoning_content=compat.get("reasoningContent", config.get("supportsThinking", True)),
            input_types=["text/plain", "image/*"],
        )
        common["compat"] = compat
    else:
        cls, credentials = _NATIVE[kind]
        if kind == "dashscope" and config.get("supportsThinking"):
            common["formatter"] = DashScopeChatFormatter(input_types=["text/plain", "application/x-thinking"])
        if kind == "openai" and compat.get("useResponses"):
            cls = model.OpenAIResponseModel
    params = {}
    if kind in COMPATIBLE and compat.get("maxTokens"):
        params["max_tokens"] = compat["maxTokens"]
    if probe:
        params["max_tokens"] = min(reply_limit, params.get("max_tokens", reply_limit))
    if config.get("reasoningEffort") and "reasoning_effort" in cls.Parameters.model_fields:
        params["reasoning_effort"] = config["reasoningEffort"]
    if params:
        common["parameters"] = cls.Parameters(**params)
    return cls(credential=credentials(api_key=key, base_url=url), client_kwargs=kwargs, **common)


def sanitize_history(messages: list[Msg], previous_provider: str, next_provider: str) -> list[Msg]:
    """On a provider change, remove nonportable signatures without mutating the source session.

    Pass stable provider identifiers, not model IDs. Gemini stores an opaque
    signature in place of the call ID, so both sides of each pair need a new ID.
    """
    if not previous_provider or previous_provider == next_provider:
        return messages
    clean = deepcopy(messages)
    used = {block.id for msg in clean for block in msg.content}
    replacements = {}
    serial = 0
    for msg in clean:
        for block in msg.content:
            if isinstance(block, ThinkingBlock) and block.model_extra:
                block.model_extra.pop("signature", None)
                block.model_extra.pop("encrypted_content", None)
            if isinstance(block, (ToolCallBlock, ToolResultBlock)) and block.id.startswith("gemini_ts:"):
                if block.id not in replacements:
                    serial += 1
                    while f"call_replay_{serial}" in used:
                        serial += 1
                    replacements[block.id] = f"call_replay_{serial}"
                block.id = replacements[block.id]
    return clean
