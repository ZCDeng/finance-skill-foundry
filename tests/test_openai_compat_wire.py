"""Exercise the real SDK clients over TCP, including the second model call."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from statistics import median
from threading import Thread
from time import perf_counter

import pytest
from agentscope.message import AssistantMsg, TextBlock, ThinkingBlock, ToolCallBlock, ToolResultBlock, UserMsg
from agentscope.tool import ToolChoice

from foundry.agent_server.endpoint_preflight import preflight
from foundry.agent_server.models import build_model


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "check",
            "description": "Check a number",
            "parameters": {"type": "object", "properties": {"amount": {"type": "integer"}}},
        },
    }
]


def tool(index=0, *, name=None, args="", call_id=None):
    return {"index": index, "id": call_id, "type": "function", "function": {"name": name, "arguments": args}}


def sse(deltas, finish="stop", usage=False):
    events = []
    for delta in [*deltas, {}]:
        events.append(
            {
                "id": "chatcmpl-fixture",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": "local",
                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
            }
        )
    events[-1]["choices"][0]["finish_reason"] = finish
    if usage:
        events.append(
            {
                "id": "chatcmpl-fixture",
                "choices": [],
                "usage": {"prompt_tokens": 51, "completion_tokens": 7, "total_tokens": 58},
            }
        )
    return (
        "".join("data: " + json.dumps(event, ensure_ascii=False) + "\n\n" for event in events)
        + "data: [DONE]\n\n"
    )


def ollama_stream(first):
    message = {"role": "assistant", "content": "" if first else "核实100"}
    if first:
        message.update(
            thinking="草算9999", tool_calls=[{"function": {"name": "check", "arguments": {"amount": 100}}}]
        )
    return json.dumps({"model": "local", "message": message, "done": True, "done_reason": "stop"}) + "\n"


@contextmanager
def loopback(kind, *, stream=None):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.answer()

        def do_POST(self):
            self.answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

        def answer(self, body=None):
            requests.append((self.path, self.headers, body))
            status, mime = 200, "application/json"
            if self.path == "/api/tags":
                payload = {"models": [{"name": "local"}]}
            elif self.path == "/api/show":
                payload = {"model_info": {"general.architecture": "llama", "llama.context_length": 131072}}
            elif self.path == "/api/chat":
                mime = "application/x-ndjson"
                payload = ollama_stream(body["messages"][-1]["role"] != "tool")
            elif self.path == "/v1/models":
                item = {"id": "local"}
                if kind == "openai_compatible":
                    item["max_model_len"] = 32768
                payload = {"data": [item]}
            elif self.path == "/props" and kind == "polystrata_local":
                payload = {"n_ctx": 65536, "total_slots": 2}
            elif self.path == "/v1/messages":
                payload = {
                    "id": "msg_fixture",
                    "type": "message",
                    "role": "assistant",
                    "model": "local",
                    "content": [{"type": "text", "text": "ok"}],
                    "stop_reason": "end_turn",
                    "usage": {"input_tokens": 1, "output_tokens": 1},
                }
            elif self.path == "/v1beta/models/local:generateContent":
                payload = {
                    "candidates": [
                        {"content": {"role": "model", "parts": [{"text": "ok"}]}, "finishReason": "STOP"}
                    ]
                }
            elif self.path == "/v1/chat/completions":
                mime = "text/event-stream"
                if kind == "openai_compatible" and "stream_options" in body:
                    status, payload, mime = 400, {"error": "unsupported stream_options"}, "application/json"
                elif not body["stream"] and kind != "polystrata_local":
                    mime = "application/json"
                    payload = {
                        "id": "full",
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": "ok"},
                            }
                        ],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                    }
                elif not body["stream"]:
                    payload = {
                        "id": "full",
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "tool_calls",
                                "message": {
                                    "role": "assistant",
                                    "content": "<think>内部</think>文本",
                                    "tool_calls": [tool(name="check", args="{}")],
                                },
                            }
                        ],
                    }
                    mime = "application/json"
                elif stream is not None:
                    payload = stream
                elif body["messages"][-1]["role"] == "tool":
                    payload = sse([{"content": s} for s in "<think>草算9999</think>核实100"])
                else:
                    payload = sse(
                        [
                            {"content": "<thi"},
                            {"content": "nk>草算9999</t"},
                            {"content": "hink>"},
                            {"tool_calls": [tool(args='{"amount":')]},
                            {"tool_calls": [tool(name="check", args="10")]},
                            {"tool_calls": [tool(args="0}")]},
                        ],
                        "tool_calls",
                        usage="stream_options" in body,
                    )
            else:
                status, payload = 404, {"error": "unsupported"}
            data = (payload if isinstance(payload, str) else json.dumps(payload)).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


async def call(router, history, **kwargs):
    stream = await router(history, tools=TOOLS, **kwargs)
    chunks = [chunk async for chunk in stream]
    assert chunks[-1].is_last and not any(chunk.is_last for chunk in chunks[:-1])
    return chunks[-1], [b for chunk in chunks[:-1] for b in chunk.content]


@pytest.mark.parametrize(
    ("kind", "context", "slots"),
    [
        ("ollama", 49152, 1),
        ("openai_compatible", 32768, None),
        ("polystrata_local", 65536, 2),
    ],
)
def test_keyless_discovery_and_tool_round_trip(kind, context, slots, monkeypatch):
    monkeypatch.setenv("OLLAMA_API_KEY", "ambient")
    monkeypatch.setenv("OPENAI_API_KEY", "ambient")

    async def run():
        config = {
            "type": kind,
            "modelId": "local",
            "contextWindow": 49152,
            "supportsThinking": True,
            "authMode": "none",
            "apiKey": "unused",
            "baseUrl": url if kind == "ollama" else url + "/v1",
            "headers": {"X-Workspace": "unit", "aUtHoRiZaTiOn": "Bearer unused", "x-api-key": "unused"},
            "compat": {"streamOptions": kind != "openai_compatible", "maxTokens": 128},
        }
        timings = []
        for _ in range(7):
            before = perf_counter()
            found = await preflight(config)
            timings.append(1000 * (perf_counter() - before))
            assert found == {"contextWindow": context, "totalSlots": slots, "models": ["local"]}
        print(f"{kind} median {median(timings):.1f} ms")
        assert median(timings) < 50
        config["contextWindow"] = found["contextWindow"]
        router = build_model(config)
        history = [UserMsg("user", "核实金额")]
        first, deltas = await call(router, history)
        thought, check = first.content
        assert isinstance(thought, ThinkingBlock) and thought.thinking == "草算9999"
        assert isinstance(check, ToolCallBlock) and check.name == "check"
        assert all(b.name == "check" for b in deltas if isinstance(b, ToolCallBlock))
        amount = json.loads(check.input)["amount"]
        assert amount == 100
        result = ToolResultBlock(id=check.id, name=check.name, state="success", output=str(amount))
        history.append(AssistantMsg("assistant", [*first.content, result]))
        if kind == "ollama":
            second, _ = await call(router, history, tool_choice=ToolChoice(mode="none"))
        else:
            assert check.id == "call_1_0"
            second, deltas = await call(router, history, reasoning_effort="none")
            assert isinstance(second.content[0], ThinkingBlock)
            assert second.content[0].thinking == "草算9999"
            assert "".join(b.text for b in deltas if isinstance(b, TextBlock)) == "核实100"
            assert len([b for b in deltas if isinstance(b, ThinkingBlock)]) > 1
        assert second.content[-1].text == "核实100"
        if kind == "polystrata_local":
            assert first.usage.input_tokens == 51 and first.usage.output_tokens == 7

    with loopback(kind) as (url, requests):
        asyncio.run(run())
    for _, headers, _ in requests:
        assert "Authorization" not in headers and "x-api-key" not in headers
        assert headers["x-workspace"] == "unit"
    first, second = [body for path, _, body in requests if path in {"/v1/chat/completions", "/api/chat"}]
    assert first["tools"][0]["function"]["name"] == "check"
    assistant, result = second["messages"][-2:]
    assert result["role"] == "tool" and result["content"] == "100"
    if kind == "ollama":
        assert all(body["options"]["num_ctx"] == context for body in (first, second))
        assert result["tool_name"] == "check" and not second.get("tools")
        assert all(body == {"model": "local"} for path, _, body in requests if path == "/api/show")
    else:
        assert sum(path == "/props" for path, _, _ in requests) == 7
        assert first["max_tokens"] == 128 and "max_completion_tokens" not in first
        assert "reasoning_effort" not in second
        assert all(isinstance(msg["content"], str) and "name" not in msg for msg in second["messages"])
        assert assistant["reasoning_content"] == "草算9999"
        assert assistant["tool_calls"][0]["id"] == result["tool_call_id"] == "call_1_0"


def test_parallel_tool_ids_buffered_arguments_and_compat_switches():
    stream = sse(
        [
            {"reasoning_content": "私有"},
            {"tool_calls": [tool(1, args='{"a":'), tool(0, call_id="explicit", args="{")]},
            {"tool_calls": [tool(0, name="first", args="}"), tool(1, name="second", args="1")]},
            {"tool_calls": [tool(1, args="}", call_id="late-id")]},
        ],
        "tool_calls",
        usage=True,
    )

    async def run():
        router = build_model(
            {
                "type": "polystrata_local",
                "baseUrl": url,
                "authMode": "api_key",
                "apiKey": "fixture",
                "modelId": "local",
                "contextWindow": 32768,
                "compat": {"maxTokensField": "max_completion_tokens", "omitReasoningEffortNone": False},
            }
        )
        history = [
            AssistantMsg(
                "agent",
                [
                    ToolCallBlock(id="call_1_0", name="check", input="{}"),
                    ToolResultBlock(id="call_1_0", name="check", output="OK"),
                ],
            )
        ]
        response, deltas = await call(router, history, max_tokens=72, reasoning_effort="none")
        assert response.content[0].thinking == "私有"
        assert [(b.id, b.name, b.input) for b in response.content[1:]] == [
            ("explicit", "first", "{}"),
            ("call_2_1", "second", '{"a":1}'),
        ]
        assert [(b.id, b.name) for b in deltas[1:]] == [
            ("explicit", "first"),
            ("call_2_1", "second"),
            ("call_2_1", "second"),
        ]

    with loopback("polystrata_local", stream=stream) as (url, requests):
        asyncio.run(run())
    _, headers, body = requests[0]
    assert headers["Authorization"] == "Bearer fixture"
    assert body["reasoning_effort"] == "none"
    assert body["max_completion_tokens"] == 72 and "max_tokens" not in body
    assert body["stream_options"] == {"include_usage": True}


def test_nonstream_tool_repair_and_inline_thinking():
    async def run():
        router = build_model(
            {"type": "polystrata_local", "baseUrl": url, "modelId": "m", "contextWindow": 4096}
        )
        router.stream = False
        result = await router([UserMsg("user", "hello")], tools=TOOLS)
        private, public, tool_call = result.content
        assert (private.thinking, public.text, tool_call.id) == ("内部", "文本", "call_1_0")

    with loopback("polystrata_local") as (url, _):
        asyncio.run(run())


@pytest.mark.parametrize(
    "kind", ["anthropic", "minimax", "gemini", "openai", "dashscope", "deepseek", "zhipu", "moonshot"]
)
def test_native_keyless_proxy_never_sends_placeholder(kind):
    async def run():
        router = build_model(
            {
                "type": kind,
                "baseUrl": url if kind == "gemini" else url + "/v1",
                "authMode": "none",
                "apiKey": "",
                "modelId": "local",
                "contextWindow": 16384,
                "headers": {"x-test": "unit"},
            }
        )
        router.stream = False
        result = await router([UserMsg("user", "hello")])
        assert result.content[-1].text == "ok"

    with loopback(kind) as (url, requests):
        asyncio.run(run())
    assert len(requests) == 1
    path, headers, _ = requests[0]
    assert "placeholder" not in path
    assert headers["x-test"] == "unit"
    assert not {"authorization", "x-api-key", "x-goog-api-key"} & {key.lower() for key in headers}


def test_call_steps_count_multiple_tool_rounds_in_one_assistant_message():
    # AgentScope can accumulate several reasoning steps in one reply message.
    fragment = tool(name="check", args="{}")
    del fragment["id"]
    stream = sse([{"tool_calls": [fragment]}], "tool_calls")

    async def run():
        router = build_model(
            {"type": "polystrata_local", "baseUrl": url, "modelId": "m", "contextWindow": 4096}
        )
        blocks = []
        for previous in ("call_1_0", "call_2_0"):
            blocks.extend(
                [
                    ToolCallBlock(id=previous, name="check", input="{}"),
                    ToolResultBlock(id=previous, name="check", output="done"),
                ]
            )
        response, _ = await call(router, [AssistantMsg("agent", blocks)])
        assert response.content[0].id == "call_3_0"

    with loopback("polystrata_local", stream=stream) as (url, _):
        asyncio.run(run())


def test_partial_tags_and_unterminated_private_text_are_never_exposed():
    stream = sse([{"content": s} for s in ["a < b", "<think>内部", "</think>b", "<think>剩余</thi"]])

    async def run():
        router = build_model(
            {"type": "polystrata_local", "baseUrl": url, "modelId": "m", "contextWindow": 4096}
        )
        response, deltas = await call(router, [UserMsg("user", "hello")])
        assert "".join(b.text for b in deltas if isinstance(b, TextBlock)) == "a < bb"
        assert [b.thinking for b in response.content if isinstance(b, ThinkingBlock)] == ["内部", "剩余</thi"]

    with loopback("polystrata_local", stream=stream) as (url, _):
        asyncio.run(run())


@pytest.mark.parametrize(
    ("stream", "error"),
    [
        (sse([{"tool_calls": [tool(args="{}")]}], "tool_calls"), ValueError),
        (sse([{"content": "partial"}], finish=None), EOFError),
    ],
)
def test_malformed_streams_do_not_become_successful_calls(stream, error):
    async def run():
        router = build_model(
            {"type": "polystrata_local", "baseUrl": url, "modelId": "m", "contextWindow": 4096}
        )
        with pytest.raises(error):
            await call(router, [UserMsg("user", "hello")])

    with loopback("polystrata_local", stream=stream) as (url, _):
        asyncio.run(run())
