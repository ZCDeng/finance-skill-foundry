"""Check the Web assistant's actual queue and provider boundary."""
import asyncio
import json

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from foundry.agent_server import providers
from foundry.agent_server.models import build_model
from foundry.task import TaskStore
from foundry.web.deps import Principal
from foundry.web.routes.agent import Chat, Inbox, open_thread


def choice(model):
    return {"provider": "sample", "model": model}


def catalogue():
    return {
        "providers": [{
            "id": "sample", "type": "openai_compatible", "baseUrl": "https://example.invalid/v1",
            "apiKey": "test-only-private", "models": [
                dict(modelId=name, contextWindow=8192) for name in ("base", "analysis", "draft", "backup")
            ],
        }],
        "selected": choice("base"),
        "policy": {"analysis": choice("analysis"), "draft": choice("draft"), "fallback": choice("backup")},
    }


def test_policy_follows_turn_purpose_and_explicit_override(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "example.invalid")
    providers.install(tmp_path, catalogue())
    calls = []

    async def stream(channel, ctx, seat, path, saved, data, steering):
        calls.append((data.get("purpose"), data["model"]["modelId"], (data.get("fallback") or {}).get("modelId")))

    async def verify():
        user = Principal(tmp_path, "analyst", "analyst", actor="assistant")
        tid = TaskStore(tmp_path).create(title="模型策略").id
        row = open_thread(user, tid)
        chat = Chat(tmp_path)
        chat.stream = stream
        sid = row["sessionId"]
        for options in ({}, {"purpose": "draft"}, {"purpose": "default"},
                        {**choice("backup"), "purpose": "draft"}):
            await chat.start(user, sid, {"text": "核对", **options, "fallback": {"apiKey": "ignored"}})
            await chat.workers[sid]
        assert calls == [("analysis", "analysis", "backup"), ("draft", "draft", "backup"),
                         ("default", "base", "backup"), ("draft", "backup", None)]
        with pytest.raises(HTTPException) as invalid:
            await chat.start(user, sid, {"text": "核对", "purpose": "arbitrary"})
        assert invalid.value.status_code == 422
        assert "test-only-private" not in json.dumps(Inbox(tmp_path, row).read())

    asyncio.run(verify())


@pytest.mark.parametrize("kind", ["openai", "openai_compatible", "anthropic", "deepseek"])
def test_reasoning_effort_reaches_model(kind):
    router = build_model(dict(type=kind, modelId="test-model", contextWindow=32768, reasoningEffort="high",
                              baseUrl="https://example.invalid/v1", apiKey="sample"))
    assert router.parameters.reasoning_effort == "high"


@pytest.mark.parametrize("kind", ["openai_compatible", "openai", "anthropic", "deepseek", "dashscope"])
def test_probe_uses_real_adapter_counts_usage_once_and_does_not_send_workspace_data(tmp_path, monkeypatch, kind):
    from foundry.agent_server import model_probe, model_usage
    from test_openai_compat_wire import loopback
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "127.0.0.1")
    with loopback(kind) as (url, requests):
        c = dict(type=kind, baseUrl=url + "/v1", providerId="probe", modelId="local", contextWindow=32768,
                 apiKey="sample", inputPrice=2, outputPrice=4)
        result = asyncio.run(model_probe.test_model(tmp_path, c))
        assert result["ok"] and result["latencyMs"] >= 0
        assert len(requests) == 1
        path, headers, body = requests[0]
        assert path == ("/v1/messages" if kind == "anthropic" else "/v1/chat/completions")
        assert "tools" not in body and len(body["messages"]) == 1
        assert body.get("max_completion_tokens", body.get("max_tokens")) == 128
        assert "OK" in str(body["messages"])
        assert "sample" in (headers.get("x-api-key") or headers.get("authorization"))
        stats = model_usage.summary(tmp_path)
        assert stats["totals"]["calls"] == 1
        assert stats["recent"][0]["purpose"] == "test"
        assert stats["totals"]["inputTokens"] == stats["totals"]["outputTokens"] == 1
        assert "sample" not in json.dumps(stats)


def test_member_preflight_is_restricted_to_the_workspace_catalogue(tmp_path, monkeypatch):
    from foundry.web.routes import agent
    from web_helpers import call, client

    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "example.invalid")
    catalog = catalogue()
    catalog["providers"][0]["models"].append(dict(modelId="hidden", enabled=False))
    providers.install(tmp_path, catalog)
    c = client(tmp_path)

    async def upstream(config):
        return {"models": ["base", "hidden", "unregistered", config["apiKey"]], "contextWindow": 8192}

    monkeypatch.setattr(agent, "preflight", upstream)
    assert call(c, "providersList").json()["routes"] == {"analysis": choice("analysis"), "draft": choice("draft")}
    assert call(c, "providerDiscoverModels", "sample", "base").json() == ["base"]
    assert call(c, "providerPreflight", "sample", "base").json()["models"] == ["base"]

    async def failure(config):
        raise RuntimeError(config["apiKey"])

    monkeypatch.setattr(agent, "preflight", failure)
    refused = call(c, "providerPreflight", "sample", "base")
    assert refused.status_code == 422 and "test-only-private" not in refused.text
