"""Workspace-local SDK accounting. Never persist an SDK object, request, exception or credential."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
import sqlite3
from time import monotonic
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from foundry.errors import FoundryError, WindowBusy
from foundry.locking import exclusive
from . import providers

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _now():
    return datetime.now(SHANGHAI)


class QuotaError(FoundryError):
    """Only fixed, user-safe explanations for refused requests."""


@contextmanager
def _ledger(root):
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(root / "model-usage.sqlite", timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("""CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY, month TEXT, at TEXT, provider TEXT, model TEXT, purpose TEXT,
                error TEXT, latencyMs INTEGER, inputTokens INTEGER, outputTokens INTEGER, cost TEXT,
                hasOutput INTEGER)""")
            db.execute("CREATE INDEX IF NOT EXISTS calls_month ON calls(month,id)")
            yield db
    except (OSError, sqlite3.Error) as exc:
        raise FoundryError("无法读写模型用量记录") from exc


def _stats():
    return dict(calls=0, failures=0, inputTokens=0, outputTokens=0, cost=Decimal(0),
                unpriced=0, avgLatencyMs=0)


def summary(root: Path, month: str | None = None) -> dict:
    month = _now().isoformat()[:7] if month is None else month
    try:
        if not isinstance(month, str) or date.fromisoformat(f"{month}-01").isoformat()[:7] != month:
            raise ValueError
    except ValueError:
        raise FoundryError("月份应为 YYYY-MM") from None

    totals = _stats()
    groups = {}
    recent = []
    with _ledger(root) as db:
        records = db.execute("""SELECT at, provider, model, purpose, error, latencyMs, inputTokens,
                             outputTokens, cost FROM calls WHERE month=? ORDER BY id DESC""", (month,))
        for record in records:
            provider, model = record["provider"], record["model"]
            key = provider, model
            if key not in groups:
                groups[key] = dict(provider=provider, model=model, **_stats())
            for row in (totals, groups[key]):
                row["calls"] += 1
                row["failures"] += record["error"] is not None
                row["inputTokens"] += record["inputTokens"] or 0
                row["outputTokens"] += record["outputTokens"] or 0
                row["cost"] += Decimal(record["cost"] or 0)
                row["unpriced"] += record["cost"] is None
                row["avgLatencyMs"] += record["latencyMs"]
            if len(recent) < 50:
                recent.append({**record, "ok": record["error"] is None,
                               "cost": float(record["cost"]) if record["cost"] is not None else None})
    for row in (totals, *groups.values()):
        row["cost"] = float(row["cost"])
        row["avgLatencyMs"] = round(row["avgLatencyMs"] / max(1, row["calls"]))
    return dict(month=month, totals=totals, rows=list(groups.values()), recent=recent)


def _limits(root):
    policy = providers.profiles(root).get("policy") or {}
    return policy.get("monthlyTokenLimit"), policy.get("monthlyCostLimit")


def _check(root, month, tokens, cost):
    if tokens is None and cost is None:
        return
    # A failed connection with no usage and no output is not evidence of a
    # billable completion. Partial output and any reported usage do count.
    used = 0
    spent = Decimal(0)
    with _ledger(root) as db:
        for row in db.execute("""SELECT inputTokens, outputTokens, cost FROM calls WHERE month=?
                               AND (error IS NULL OR hasOutput OR inputTokens IS NOT NULL OR outputTokens IS NOT NULL)""",
                              (month,)):
            if None in (row["inputTokens"], row["outputTokens"]):
                raise QuotaError("本月存在用量未知的调用，无法核实剩余额度")
            used += row["inputTokens"] + row["outputTokens"]
            if cost is not None and row["cost"] is None:
                raise QuotaError("本月存在未计价的调用，无法核实剩余费用额度")
            spent += Decimal(row["cost"] or 0)
    if tokens is not None and used >= tokens:
        raise QuotaError("本月模型 Token 额度已用尽")
    if cost is not None and spent >= Decimal(str(cost)):
        raise QuotaError("本月模型费用额度已用尽")


def check_quota(root: Path) -> None:
    """An advisory check for web routes. SDK admission always checks again under the lock."""
    _check(root, _now().isoformat()[:7], *_limits(root))


async def _admit(root, config, stack):
    limits = await asyncio.to_thread(_limits, root)
    if limits != (None, None):
        # Final usage is known only at exhaustion of the stream. Serialize just
        # capped workspaces, across both coroutines and server processes.
        while True:
            try:
                stack.enter_context(exclusive(root / ".model-usage.lock", timeout=0))
                break
            except WindowBusy:
                await asyncio.sleep(.05)
        limits = await asyncio.to_thread(_limits, root)
        if limits[1] is not None and None in (config.get("inputPrice"), config.get("outputPrice")):
            raise QuotaError("设置费用额度后需先补充模型输入和输出单价")
    now = _now()
    if limits != (None, None):
        await asyncio.to_thread(_check, root, now.isoformat()[:7], *limits)
    return now.isoformat(timespec="milliseconds")


def _category(exc):
    if isinstance(exc, (asyncio.CancelledError, GeneratorExit)):
        return "cancelled"
    status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and status >= 400:
        if status >= 500:
            return "service"
        return {401: "auth", 403: "auth", 408: "timeout", 429: "rate_limit"}.get(status, "request")
    # SDK exception messages can contain prompts and keys. Use only status and type.
    name = type(exc).__name__
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)) or name == "APITimeoutError":
        return "timeout"
    if isinstance(exc, (ConnectionError, httpx.NetworkError, httpx.RemoteProtocolError)) or name == "APIConnectionError":
        return "network"
    return {"RateLimitError": "rate_limit", "InternalServerError": "service",
            "AuthenticationError": "auth", "ContentBlockedError": "blocked"}.get(name, "unknown")


def is_retryable(exc) -> bool:
    if getattr(exc, "partial_output", False) or getattr(exc, "requires_review", False):
        return False
    return _category(exc) in {"rate_limit", "timeout", "network", "service"}


def _field(obj, key):
    return obj.get(key) if isinstance(obj, dict) else getattr(obj, key, None)


@dataclass
class Attempt:
    """Observe cumulative SDK snapshots, including trailing usage-only deltas."""
    inputs: int | None = None
    outputs: int | None = None
    has_output: bool = False
    error: str | None = None

    def observe(self, item):
        self.has_output |= bool(_field(item, "content"))
        if _field(item, "finished_reason") == "interrupted":
            self.error = "cancelled"
        elif _field(item, "finished_reason") == "content_filter":
            self.error = "blocked"
        usage = _field(item, "usage")
        if usage is not None:
            for key, aliases in (("inputs", ("input_tokens", "prompt_tokens")),
                                 ("outputs", ("output_tokens", "completion_tokens"))):
                for alias in aliases:
                    count = _field(usage, alias)
                    if type(count) is int and 0 <= count < 2**63:
                        setattr(self, key, count)
                        break
            self.has_output |= bool(self.outputs)

    def failed(self, exc):
        # Some providers report billable usage even on failed requests.
        if _field(exc, "usage") is not None:
            self.observe(exc)
        self.has_output |= bool(getattr(exc, "partial_output", False))
        if self.error is None or isinstance(exc, (asyncio.CancelledError, GeneratorExit)):
            self.error = _category(exc)

    def record(self, root, config, purpose, at, start):
        latency = round((monotonic() - start) * 1000)
        price_in, price_out = config.get("inputPrice"), config.get("outputPrice")
        cost = None
        if None not in (self.inputs, self.outputs, price_in, price_out):
            cost = str((self.inputs * Decimal(str(price_in)) + self.outputs * Decimal(str(price_out))) / 1_000_000)
        if purpose not in ("analysis", "draft", "default", "test", "child", "admin"):
            purpose = "default"
        provider = config.get("providerId") or config.get("type") or "unknown"
        with _ledger(root) as db:
            db.execute("""INSERT INTO calls (month,at,provider,model,purpose,error,latencyMs,
                          inputTokens,outputTokens,cost,hasOutput) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                       (at[:7], at, provider, config.get("modelId") or "unknown", purpose, self.error,
                        latency, self.inputs, self.outputs, cost, self.has_output))


async def measured_call(root: Path, config: dict, purpose: str, invoke: Callable, *, attempt=None) -> Any:
    """Meter one SDK invocation, holding admission until its last stream delta."""
    task = asyncio.current_task()
    if task and task.cancelling():
        raise asyncio.CancelledError()
    attempt = attempt or Attempt()
    with ExitStack() as stack:
        at = await _admit(root, config, stack)
        start = monotonic()

        def finish():
            try:
                attempt.record(root, config, purpose, at, start)
            except FoundryError:
                if attempt.error != "cancelled":
                    raise

        stack.callback(finish)
        try:
            result = await invoke()
            if not hasattr(result, "__aiter__"):
                attempt.observe(result)
                return result
        except BaseException as exc:
            attempt.failed(exc)
            raise

        pending = stack.pop_all()

    async def stream():
        with pending:
            try:
                # Arm cleanup even if a caller closes before reading a delta.
                yield
                async for chunk in result:
                    attempt.observe(chunk)
                    yield chunk
            except BaseException as exc:
                attempt.failed(exc)
                raise
            finally:
                close = getattr(result, "aclose", None)
                if close:
                    try:
                        await close()
                    except BaseException as exc:
                        if attempt.error is None or isinstance(exc, asyncio.CancelledError):
                            attempt.failed(exc)
                            raise

    observed = stream()
    await anext(observed)
    return observed
