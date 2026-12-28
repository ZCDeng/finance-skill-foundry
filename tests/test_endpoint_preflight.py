from __future__ import annotations

import asyncio
import socket
import time

import httpx
import pytest

from foundry.agent_server.endpoint_preflight import preflight


def config(**options):
    return {
        "type": "openai_compatible",
        "baseUrl": "http://127.0.0.1:8000/v1/",
        "modelId": "selected",
        "authMode": "none",
        "contextWindow": 65536,
        **options,
    }


@pytest.fixture
def requests(monkeypatch):
    seen = []
    routes = {}

    async def send(self, request, **kwargs):
        seen.append(request)
        status, body = routes[request.url.path]
        return httpx.Response(status, json=body, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    return seen, routes


@pytest.mark.parametrize(("reported", "expected"), [(32768, 32768), (None, 65536), (-1, 65536)])
def test_props_404_uses_selected_model_or_registration(requests, reported, expected):
    seen, routes = requests
    routes["/v1/models"] = (
        200,
        {
            "data": [
                {"id": "other", "max_model_len": 8192},
                {"id": "selected", "max_model_len": reported},
            ]
        },
    )
    routes["/props"] = (404, {})
    result = asyncio.run(preflight(config()))
    assert [r.url.path for r in seen] == ["/v1/models", "/props"]
    assert result["contextWindow"] == expected
    assert result["models"] == ["other", "selected"]
    assert result["totalSlots"] is None


@pytest.mark.parametrize("host", ["localhost", "10.0.0.7", "172.16.0.1", "192.168.1.33", "[::1]"])
def test_private_endpoint_reads_actual_slot_settings(requests, host):
    seen, routes = requests
    routes["/llm/v1/models"] = (200, {"data": [{"id": "selected", "max_model_len": 131072}]})
    routes["/llm/props"] = (200, {"default_generation_settings": {"n_ctx": 32768}, "total_slots": 1})
    result = asyncio.run(preflight(config(baseUrl=f"http://{host}/llm/v1")))
    assert result["contextWindow"] == 32768 and result["totalSlots"] == 1
    assert len(seen) == 2


@pytest.mark.parametrize("host", ["api.example.org", "localhost.example.org", "8.8.8.8", "172.32.0.1"])
def test_remote_gateway_discovery_does_not_probe_props(requests, host):
    seen, routes = requests
    routes["/api/v3/models"] = (200, {"data": [{"id": "other"}, {"id": "other"}]})
    result = asyncio.run(
        preflight(
            config(
                baseUrl=f"https://{host}/api/v3",
                modelId="",
                authMode="api_key",
                apiKey="fixture",
                headers={"X-Tenant": "unit"},
            )
        )
    )
    assert result["models"] == ["other"]
    assert len(seen) == 1
    assert seen[0].headers["authorization"] == "Bearer fixture"
    assert seen[0].headers["x-tenant"] == "unit"


@pytest.mark.parametrize(
    ("kind", "path", "key"),
    [
        ("anthropic", "/v1/models", "x-api-key"),
        ("minimax", "/anthropic/v1/models", "x-api-key"),
        ("gemini", "/v1beta/models", "x-goog-api-key"),
        ("dashscope", "/compatible-mode/v1/models", "authorization"),
        ("zhipu", "/api/paas/v4/models", "authorization"),
        ("deepseek", "/models", "authorization"),
    ],
)
def test_native_discovery_uses_vendor_protocol(requests, kind, path, key):
    seen, routes = requests
    routes[path] = (
        200,
        {"models": [{"name": "models/selected", "inputTokenLimit": 32768}]}
        if kind == "gemini"
        else {"data": [{"id": "selected"}]},
    )
    result = asyncio.run(preflight(config(type=kind, baseUrl="", authMode="api_key", apiKey="fixture")))
    assert result["models"] == ["selected"]
    assert seen[0].headers[key].endswith("fixture")
    if kind == "gemini":
        assert result["contextWindow"] == 32768
    if key == "x-api-key":
        assert "anthropic-version" in seen[0].headers


def test_ollama_discovery_without_selected_model_skips_show(requests):
    seen, routes = requests
    routes["/api/tags"] = (200, {"models": [{"name": "local:latest"}]})
    result = asyncio.run(preflight(config(type="ollama", baseUrl="", modelId="")))
    assert result["models"] == ["local:latest"]
    assert result["totalSlots"] == 1
    assert len(seen) == 1


def test_auth_rejection_never_echoes_response_or_secret(requests):
    _, routes = requests
    routes["/v1/models"] = (401, {"error": "fixture secret"})
    with pytest.raises(RuntimeError, match="401") as error:
        asyncio.run(preflight(config(authMode="api_key", apiKey="fixture secret")))
    assert "fixture" not in str(error.value)


def test_offline_loopback_fails_quickly():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        start = time.perf_counter()
        with pytest.raises(RuntimeError):
            asyncio.run(preflight(config(baseUrl=url)))
        elapsed = time.perf_counter() - start
        print(f"refused {elapsed * 1000:.1f} ms")
        assert elapsed < 0.5


def test_ollama_show_can_confirm_a_registered_model_without_tags(requests):
    _, routes = requests
    routes["/api/tags"] = (404, {})
    routes["/api/show"] = (200, {"model_info": {"qwen2.context_length": 16384}})
    result = asyncio.run(preflight(config(type="ollama", baseUrl="http://localhost:11434")))
    assert result == {"models": ["selected"], "contextWindow": 16384, "totalSlots": 1}


def test_malformed_optional_settings_do_not_override_valid_catalog(requests):
    _, routes = requests
    routes["/v1/models"] = (200, {"data": [{"id": "selected", "max_model_len": 32768}]})
    routes["/props"] = (200, {"default_generation_settings": "unsupported", "total_slots": True})
    result = asyncio.run(preflight(config()))
    assert result["contextWindow"] == 32768 and result["totalSlots"] is None
