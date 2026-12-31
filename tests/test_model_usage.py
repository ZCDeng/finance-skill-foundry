"""Workspace metering without a provider account or a network connection."""
import asyncio
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from cryptography.fernet import Fernet

from foundry.agent_server import model_usage as usage, providers
from foundry.errors import FoundryError


CONFIG = dict(providerId="demo", modelId="chat", inputPrice=2, outputPrice=5,
              apiKey="private-key", headers={"Authorization": "private-auth"})


def response(inputs=10, outputs=4):
    return SimpleNamespace(content=["private-answer"],
                           usage=SimpleNamespace(input_tokens=inputs, output_tokens=outputs))


async def answer():
    return response()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_PROFILE_KEY", Fernet.generate_key().decode())
    return tmp_path / "var"


def limits(root, **policy):
    providers.install(root, {"policy": policy, "providers": []})


def test_usage_by_model_month_and_workspace_is_private(workspace, monkeypatch):
    now = datetime.fromisoformat("2026-12-31T15:59:58+00:00")
    monkeypatch.setattr(usage, "_now", lambda: now.astimezone(usage.SHANGHAI))

    async def error():
        raise httpx.HTTPStatusError("private-prompt", request=httpx.Request("POST", "https://example.invalid"),
                                    response=httpx.Response(429))

    async def run():
        result = await usage.measured_call(workspace, CONFIG, "test", answer)
        assert result.content == ["private-answer"]
        with pytest.raises(httpx.HTTPStatusError):
            await usage.measured_call(workspace, CONFIG, "analysis", error)
        alt = dict(CONFIG, providerId="another", outputPrice=None)
        await usage.measured_call(workspace, alt, "private-prompt", answer)
    asyncio.run(run())
    data = usage.summary(workspace)
    assert data["month"] == "2026-12"
    assert data["totals"] == dict(calls=3, failures=1, inputTokens=20, outputTokens=8, cost=.00004,
                                  unpriced=2, avgLatencyMs=data["totals"]["avgLatencyMs"])
    assert {r["provider"]: r["calls"] for r in data["rows"]} == {"demo": 2, "another": 1}
    assert [r["error"] for r in data["recent"]] == [None, "rate_limit", None]
    assert data["recent"][1]["inputTokens"] is None
    assert data["recent"][2]["purpose"] == "test"
    assert all(r["at"].startswith("2026-12-31T23:59") and r["latencyMs"] >= 0 for r in data["recent"])
    assert all(b"private-" not in f.read_bytes() for f in workspace.rglob("*") if f.is_file())
    now = datetime.fromisoformat("2026-12-31T16:00:00+00:00")
    assert usage.summary(workspace)["totals"]["calls"] == 0
    assert usage.summary(workspace, "2026-12") == data
    assert usage.summary(workspace.parent / "other", "2026-12")["rows"] == []


@pytest.mark.parametrize("month", ["", "2026-1", "2026-13", "2026-00", "0000-01", "../03", "2026-02-01"])
def test_invalid_month(workspace, month):
    with pytest.raises(FoundryError):
        usage.summary(workspace, month)


@pytest.mark.parametrize("policy", [{"monthlyTokenLimit": 14}, {"monthlyCostLimit": .00004}])
def test_quota_held_until_stream_finishes_then_rechecked(workspace, policy):
    limits(workspace, **policy)
    calls = []

    async def stream():
        yield response(10, 1)
        await asyncio.sleep(.03)
        yield response()

    async def request():
        calls.append(1)
        return stream()

    async def consume():
        chunks = await usage.measured_call(workspace, CONFIG, "draft", request)
        return [item async for item in chunks]

    async def run():
        return await asyncio.gather(consume(), consume(), return_exceptions=True)

    results = asyncio.run(run())
    assert len(calls) == 1
    assert sum(isinstance(result, FoundryError) for result in results) == 1
    assert sum(isinstance(result, list) and len(result) == 2 for result in results) == 1
    with pytest.raises(FoundryError):
        usage.check_quota(workspace)
    assert usage.summary(workspace)["totals"]["outputTokens"] == 4
    assert usage.summary(workspace)["totals"]["calls"] == 1


def test_cost_quota_fails_closed_without_pricing_or_usage(workspace):
    limits(workspace, monthlyCostLimit=1)
    with pytest.raises(FoundryError, match="价格|单价"):
        asyncio.run(usage.measured_call(workspace, dict(CONFIG, inputPrice=None), "test", answer))
    assert usage.summary(workspace)["totals"]["calls"] == 0

    async def unknown():
        return SimpleNamespace(usage=None, content=["ok"])

    asyncio.run(usage.measured_call(workspace, CONFIG, "test", unknown))
    with pytest.raises(FoundryError):
        usage.check_quota(workspace)
    limits(workspace, monthlyTokenLimit=1000)
    with pytest.raises(FoundryError):
        asyncio.run(usage.measured_call(workspace, CONFIG, "test", answer))
    limits(workspace)
    asyncio.run(usage.measured_call(workspace, CONFIG, "test", answer))
    assert usage.summary(workspace)["totals"]["unpriced"] == 1


def test_cancelled_stream_and_failed_request_release_lock(workspace):
    limits(workspace, monthlyTokenLimit=100)
    started = asyncio.Event()

    async def stream():
        yield response()
        started.set()
        await asyncio.Event().wait()

    async def request():
        return stream()

    async def consume():
        async for _ in await usage.measured_call(workspace, CONFIG, "analysis", request):
            pass

    async def failure():
        raise TimeoutError("private-prompt")

    async def run():
        task = asyncio.create_task(consume())
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(TimeoutError):
            await usage.measured_call(workspace, CONFIG, "analysis", failure)
        await usage.measured_call(workspace, CONFIG, "analysis", answer)

    asyncio.run(run())
    data = usage.summary(workspace)
    assert [r["error"] for r in data["recent"]] == [None, "timeout", "cancelled"]
    assert data["totals"]["inputTokens"] == 20
    assert data["totals"]["failures"] == 2


def test_closing_unread_stream_finalizes_attempt_and_releases_quota(workspace):
    limits(workspace, monthlyTokenLimit=100)
    closed = []

    class Stream:
        def __aiter__(self):
            raise AssertionError("Closing an unread request must not pull more content")

        async def aclose(self):
            closed.append(True)

    async def invoke():
        return Stream()

    async def run():
        result = await usage.measured_call(workspace, CONFIG, "analysis", invoke)
        await result.aclose()
        assert closed == [True]
        await asyncio.wait_for(usage.measured_call(workspace, CONFIG, "draft", answer), timeout=1)

    asyncio.run(run())
    assert [item["error"] for item in usage.summary(workspace)["recent"]] == [None, "cancelled"]


def test_failed_request_with_reported_usage_is_charged(workspace):
    limits(workspace, monthlyTokenLimit=14)

    async def request():
        error = RuntimeError("private-error")
        error.usage = {"prompt_tokens": 10, "completion_tokens": 4}
        raise error

    with pytest.raises(RuntimeError):
        asyncio.run(usage.measured_call(workspace, CONFIG, "analysis", request))
    with pytest.raises(FoundryError):
        usage.check_quota(workspace)
    assert usage.summary(workspace)["totals"]["cost"] == .00004


def test_failed_stream_cleanup_cannot_replace_cancellation(workspace):
    class Stream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise asyncio.CancelledError

        async def aclose(self):
            raise ConnectionError("error while closing transport")

    async def request():
        return Stream()

    async def run():
        chunks = await usage.measured_call(workspace, CONFIG, "analysis", request)
        with pytest.raises(asyncio.CancelledError):
            await anext(chunks)

    asyncio.run(run())
    assert usage.summary(workspace)["recent"][0]["error"] == "cancelled"


def test_legacy_unpriced_usage_blocks_new_cost_limit_but_not_token_only_limit(workspace):
    asyncio.run(usage.measured_call(workspace, dict(CONFIG, outputPrice=None), "analysis", answer))
    limits(workspace, monthlyCostLimit=.01)
    with pytest.raises(FoundryError, match="未计价"):
        usage.check_quota(workspace)
    limits(workspace, monthlyTokenLimit=28)
    asyncio.run(usage.measured_call(workspace, CONFIG, "analysis", answer))
    with pytest.raises(FoundryError, match="Token"):
        usage.check_quota(workspace)


def test_filter_and_partial_output_are_not_retryable(workspace):
    partial = TimeoutError()
    partial.partial_output = True
    assert not usage.is_retryable(partial)

    async def request():
        return dict(finished_reason="content_filter", usage=dict(input_tokens=10, output_tokens=0))

    asyncio.run(usage.measured_call(workspace, CONFIG, "analysis", request))
    row = usage.summary(workspace)["recent"][0]
    assert row["error"] == "blocked" and not row["ok"]
    assert row["outputTokens"] == 0 and row["cost"] == .00002
