from __future__ import annotations

import asyncio
import base64

import pytest
from agentscope import formatter, model
from agentscope.message import AssistantMsg, ThinkingBlock, ToolCallBlock, ToolResultBlock, UserMsg

from foundry.agent_server.models import build_model, sanitize_history
from foundry.agent_server.openai_compat import OpenAICompatChatModel, ReasoningOpenAICompatFormatter


def config(kind, **options):
    return {
        "type": kind,
        "baseUrl": "https://example.invalid",
        "authMode": "api_key",
        "apiKey": "fixture",
        "modelId": "example",
        "contextWindow": 49152,
        **options,
    }


@pytest.mark.parametrize(
    ("kind", "model_class", "formatter_class"),
    [
        ("dashscope", model.DashScopeChatModel, formatter.DashScopeChatFormatter),
        ("deepseek", model.DeepSeekChatModel, formatter.DeepSeekChatFormatter),
        ("openai", model.OpenAIChatModel, formatter.OpenAIChatFormatter),
        ("anthropic", model.AnthropicChatModel, formatter.AnthropicChatFormatter),
        ("gemini", model.GeminiChatModel, formatter.GeminiChatFormatter),
        ("zhipu", model.ZhipuChatModel, formatter.ZhipuChatFormatter),
        ("moonshot", model.MoonshotChatModel, formatter.MoonshotChatFormatter),
        ("minimax", model.MiniMaxChatModel, formatter.MiniMaxChatFormatter),
        ("ollama", model.OllamaChatModel, formatter.OllamaChatFormatter),
        ("openai_compatible", OpenAICompatChatModel, ReasoningOpenAICompatFormatter),
        ("polystrata_local", OpenAICompatChatModel, ReasoningOpenAICompatFormatter),
    ],
)
def test_native_routes(kind, model_class, formatter_class):
    router = build_model(config(kind, headers={"X-Tenant": "unit"}))
    assert isinstance(router, model_class)
    assert isinstance(router.formatter, formatter_class)
    assert router.model == "example"
    assert router.context_size == 49152
    assert router.stream
    if kind == "ollama":
        assert router.credential.host == "https://example.invalid"
    elif kind == "gemini":
        assert router.client_kwargs["http_options"]["base_url"] == "https://example.invalid"
    else:
        assert router.credential.base_url.startswith("https://example.invalid")


def test_openai_responses_and_local_defaults():
    responses = build_model(config("openai", compat={"useResponses": True}))
    assert isinstance(responses, model.OpenAIResponseModel)
    local = build_model(config("polystrata_local", baseUrl="", authMode="none", apiKey=""))
    assert local.credential.base_url == "http://127.0.0.1:8080/v1"
    assert local.credential.api_key.get_secret_value()
    assert build_model(config("ollama", baseUrl="")).credential.host == "http://127.0.0.1:11434"


def history(call_id="call_1_0"):
    return [
        UserMsg("user", "核实"),
        AssistantMsg(
            "agent",
            [
                ThinkingBlock(thinking="草算", signature="signed", encrypted_content="opaque"),
                ToolCallBlock(id=call_id, name="check", input="{}"),
                ToolResultBlock(id=call_id, name="check", output="100", state="success"),
            ],
        ),
    ]


@pytest.mark.parametrize("kind", ["dashscope", "deepseek", "openai_compatible"])
def test_reasoning_survives_tool_replay(kind):
    router = build_model(config(kind, supportsThinking=True))
    messages = asyncio.run(router.formatter.format(history()))
    assert messages[1]["reasoning_content"] == "草算"
    assert messages[1]["tool_calls"][0]["id"] == messages[2]["tool_call_id"] == "call_1_0"
    assert messages[2]["content"] == "100"


def test_reasoning_replay_can_be_disabled():
    for kind in ("dashscope", "openai_compatible"):
        router = build_model(config(kind, supportsThinking=False))
        assert "reasoning_content" not in asyncio.run(router.formatter.format(history()))[1]
    router = build_model(
        config("openai_compatible", supportsThinking=True, compat={"reasoningContent": False})
    )
    assert "reasoning_content" not in asyncio.run(router.formatter.format(history()))[1]


def test_native_formatters_can_replay_preserved_signatures():
    anthropic = build_model(config("anthropic"))
    messages = sanitize_history(history(), "account-a", "account-a")
    formatted = asyncio.run(anthropic.formatter.format(messages))
    assert formatted[1]["content"][0]["signature"] == "signed"

    gemini = build_model(config("gemini"))
    messages = sanitize_history(history("gemini_ts:YWJj"), "account-b", "account-b")
    formatted = asyncio.run(gemini.formatter.format(messages))
    assert formatted[1]["parts"][1]["thought_signature"] == b"abc"
    clean = sanitize_history(messages, "account-b", "account-c")
    formatted = asyncio.run(gemini.formatter.format(clean))
    assert "thought_signature" not in formatted[1]["parts"][1]


def test_only_provider_changes_remove_signatures_and_rekey_pairs():
    signed_id = "gemini_ts:" + base64.b64encode(b"thought").decode()
    original = history(signed_id)
    original[1].content.extend(history("call_replay_1")[1].content[1:])
    original[1].content.extend(history("gemini_ts:b3RoZXI=")[1].content[1:])
    snapshot = [msg.model_dump() for msg in original]
    for kind in ("anthropic", "gemini", "openai"):
        same = sanitize_history(original, kind, kind)
        assert [msg.model_dump() for msg in same] == snapshot
    clean = sanitize_history(original, "gemini", "deepseek")
    assert [msg.model_dump() for msg in original] == snapshot
    thought, first, result, normal, normal_result, other, other_result = clean[1].content
    assert thought.thinking == "草算"
    assert not {"signature", "encrypted_content"} & set(thought.model_extra or {})
    assert first.id == result.id
    assert normal.id == normal_result.id == "call_replay_1"
    assert other.id == other_result.id
    assert len({first.id, normal.id, other.id}) == 3
    assert "gemini_ts:" not in clean[1].model_dump_json()
    assert signed_id.split(":")[1] not in clean[1].model_dump_json()


@pytest.mark.parametrize(
    "bad",
    [
        {"type": "unknown"},
        {"modelId": " "},
        {"contextWindow": 0},
        {"contextWindow": True},
        {"authMode": "auto"},
        {"apiKey": ""},
        {"baseUrl": "file:///private"},
        {"baseUrl": "https://user:secret@example.invalid/v1"},
        {"baseUrl": ""},
        {"compat": {"maxTokensField": "invalid"}},
    ],
)
def test_invalid_config_fails_closed(bad):
    with pytest.raises(ValueError) as error:
        build_model(config("openai_compatible", **bad))
    assert "secret" not in str(error.value)
