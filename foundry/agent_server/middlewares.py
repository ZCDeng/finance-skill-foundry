"""Seat policy, request-scoped evidence and publication gates for AgentScope."""
from __future__ import annotations

import asyncio
import re
from contextlib import aclosing
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4

from agentscope.event import (
    ExternalExecutionResultEvent,
    ReplyEndEvent,
    ReplyStartEvent,
    TextBlockDeltaEvent,
    ToolResultEndEvent,
)
from agentscope.message import Msg, TextBlock, ThinkingBlock, ToolCallBlock, ToolResultBlock, ToolResultState
from agentscope.middleware import MiddlewareBase
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import ToolResponse

from foundry.context import resolve_context
from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION
from foundry.finance_delivery_verification import _public_text_result, verify_delivery, verify_public_text
from foundry.finance_service import FinanceStore
from foundry.host_profile import ANALYSIS_INSTRUCTIONS, F3_INSTRUCTIONS, PERIOD_INSTRUCTIONS

from .compaction import completed_response, facts

SAVE = "save_explanation_draft"
UNVERIFIED = "当前财务完成状态未能验证，请重新核验并保存。"
CAPTURES = {"finance_scenario_run", "prepare_explanation"}
INVALIDATES = {
    "analysis_requirements_save", "finance_context_save", "finance_source_refresh",
    "analysis-refresh", "finance_scenario_save", "finance_profile_revoke", "finance_profile_approve",
    "finance_rules_publish", "workbook_bind", "workbook_apply", "finance_adjustment_save",
    "structure_proposal_confirm", "finance_map_save", "finance_controls_save",
    "finance_control_finding_save", "run_metric", "explain_variance", "analysis-run",
    "analysis-script", "analysis-script-start", "collection_run",
}
SEATS = {
    "period": PERIOD_INSTRUCTIONS,
    "f3": F3_INSTRUCTIONS,
    "analysis": ANALYSIS_INSTRUCTIONS,
    "author": "在当前任务工作区编写和检查分析方法。",
    "childTools": "执行父席位委派的分析，返回依据和限制，不代为交付。",
}


def digest(text):
    return sha256(text.encode()).hexdigest()


def live(deadline):
    try:
        end = datetime.fromisoformat(deadline.replace("Z", "+00:00"))
        return datetime.now(timezone.utc) < end
    except (AttributeError, ValueError, TypeError):
        return False


def _verify(root, session, verifier, spec):
    # Resolve the registered snapshot on every proof, including after a resume.
    ctx = resolve_context(root, session_id=session)
    try:
        store = FinanceStore(ctx.task, snapshot_ids=ctx.snapshot_ids, session_id=session,
                             context_revision=ctx.context_revision, actor="assistant")
        return verifier(store, spec)
    finally:
        if ctx.window:
            ctx.window.close()


def capture_result(session, call, raw):
    """Capture only a successful, unambiguous native tool result."""
    try:
        if call.name == "finance_scenario_run":
            revision = raw["context_revision"]
            if type(revision) is not int or raw["session_id"] != session:
                return None
            record = {**raw, "run_id": raw["id"], "template_id": raw["result"]["template_id"],
                      "scenario_id": raw["result"]["scenario_id"]}
        else:
            record, = (r for r in raw["structure_counts"] if r["kind"] == "model_checks")
            template = raw["save_template_spec"]
            if (template["run_ids"] != [record["run_id"]]
                    or template["requirements_id"] != record["requirements_id"]):
                return None
            revision = None
        captured = {"session_id": session, "tool_name": call.name, "call_id": call.id,
                    "task_id": raw["task_id"], **{k: record[k] for k in
                    ("run_id", "requirements_id", "output_hash", "template_id", "scenario_id")}}
        if all(isinstance(value, str) and value for value in captured.values()):
            return {**captured, "context_revision": revision}
    except (KeyError, TypeError, ValueError):
        pass
    return None


def _bindings(saved, session, key, call_id, *, repair):
    """A repair receipt may constrain later prose, but can never end the loop."""
    c, op, d = saved["completion"], saved["completion_operation"], saved["delivery_contract"]
    status = c["status"]
    if not (
        all(isinstance(v, str) and v for v in (saved["id"], saved["task_id"], saved["requirements_id"],
            saved["content_hash"], c["id"], op["id"], saved["final_response"], key, call_id))
        and isinstance(saved["body"], str) and c["repair_allowed"] is repair
        and saved["id"] == c["draft_id"] == d["draft_id"]
        and saved["task_id"] == c["task_id"] == op["task_id"]
        and saved["requirements_id"] == c["requirements_id"]
        and saved["content_hash"] == c["draft_content_hash"]
        and c["id"] == d["receipt_id"] and status == d["completion_status"]
        and op["session_id"] == session and op["id"] == saved["completion_operation_id"]
        and type(op["current_revision"]) is int and op["current_revision"] == saved["completion_operation_revision"]
        and live(op["deadline_at"])
    ):
        return None
    if repair:
        valid = (status == op["status"] == "repair_available"
                 and c["original_requirements_completed"] is False)
    elif status == "complete":
        valid = (op["status"] == c["response_status"] == c["stop_reason"] == "complete"
                 and c["original_requirements_completed"] is True and saved["quality"]["status"] == "pass")
    elif status == "awaiting_input":
        valid = (op["status"] == status and c["response_status"] == "ended_with_limitations"
                 and c["original_requirements_completed"] is False and c["stop_reason"] == "verified_input_gap")
    else:
        valid = (status in {"needs_review", "awaiting_manager", "needs_requirements"}
                 and op["status"] == "needs_review" and c["original_requirements_completed"] is False)
    if valid:
        return {"session_id": session, "task_id": saved["task_id"], "request_key": key, "call_id": call_id,
                "draft_id": saved["id"], "draft_content_hash": saved["content_hash"], "receipt_id": c["id"],
                "requirements_id": saved["requirements_id"], "completion_status": status,
                "run_ids": saved["run_ids"], "deadline_at": op["deadline_at"]}
    return None


def _public_projection(proof, spec):
    capture, text = spec["capture"], spec["text"]
    bindings = proof["bindings"]
    expected = {k: v for k, v in capture.items() if k != "tool_name" and v is not None}
    expected.update(request_key=spec["request_key"], nonce=spec["nonce"],
                    authority="server_current_native_checks",
                    request_authority="runtime_must_verify_current_request_and_capture",
                    claim_semantics_version=CLAIM_SEMANTICS_VERSION)
    selected = proof["delivered_text"]
    if (proof["schema_version"] == 1 and proof["verified"] is True
            and proof["status"] in {"unchanged", "contradicted"} and isinstance(proof["issues"], list)
            and (proof["status"] != "unchanged" or text == selected)
            and digest(text) == proof["raw_text_sha256"] and digest(selected) == proof["delivered_text_sha256"]
            and all(bindings[k] == v for k, v in expected.items())):
        return selected
    return None


def _split_thinking(content):
    # Match against the assembled prefix so tags split across deltas or text
    # blocks cannot leak. Signed native thinking and tool blocks stay intact.
    texts = [b for b in content if isinstance(b, TextBlock)]
    prefix = "".join(b.text for b in texts)
    match = re.match(r"^\s*<think>(.*?)(?:</think>|\Z)", prefix, re.S)
    if match:
        content.insert(content.index(texts[0]), ThinkingBlock(thinking=match[1]))
        remaining = match.end()
        for block in texts:
            length = len(block.text)
            block.text = block.text[remaining:]
            remaining = max(0, remaining - length)
    return texts


def _sync_provider(agent, model):
    provider = str(getattr(model, "foundry_provider", None) or getattr(model, "provider", None) or type(model).__name__)
    if agent.finance.get("provider", provider) != provider:
        clean_foreign_signatures(agent.state.context)
    agent.finance["provider"] = provider


def clean_foreign_signatures(messages):
    ids = {}
    for msg in messages:
        for block in msg.get_content_blocks():
            if isinstance(block, ThinkingBlock) and block.model_extra:
                for name in ("signature", "encrypted_content", "reasoning_item_id", "redacted_thinking_data"):
                    block.model_extra.pop(name, None)
            if isinstance(block, (ToolCallBlock, ToolResultBlock)) and block.id.startswith("gemini_ts:"):
                block.id = ids.setdefault(block.id, uuid4().hex)


class SeatPermissionMiddleware(MiddlewareBase):
    def __init__(self, seat, tools):
        from foundry.tool_contracts import tools_for_seat

        self.contracts = {row["name"]: row for row in tools_for_seat(seat)}
        if seat == "analysis" and any(t.name == "switch_tool_group" for t in tools):
            self.contracts["switch_tool_group"] = {"mutates_state": True}
        if seat == "childTools" and len(self.contracts) != 45:
            raise ValueError("Invalid childTools roster")

    async def on_check_permission(self, agent, input_kwargs, next_handler):
        if input_kwargs["tool"].name not in self.contracts or agent.terminal or agent.steering:
            return PermissionDecision(behavior=PermissionBehavior.DENY, message="席位或当前请求不允许此操作。")
        return await next_handler()


class FoundryPlanModeMiddleware(MiddlewareBase):
    async def on_check_permission(self, agent, input_kwargs, next_handler):
        name = input_kwargs["tool"].name
        if (agent.plan_mode and name not in {"exit_plan_mode", "switch_tool_group"}
                and agent.permissions.contracts[name]["mutates_state"]):
            return PermissionDecision(behavior=PermissionBehavior.DENY, message="规划中，先提交计划再执行写操作。")
        return await next_handler()

    async def on_acting(self, agent, input_kwargs, next_handler):
        async for part in next_handler():
            if (input_kwargs["tool_call"].name == "exit_plan_mode" and isinstance(part, ToolResponse)
                    and part.state == ToolResultState.SUCCESS):
                agent.plan_mode = False
            yield part


class SeatPromptMiddleware(MiddlewareBase):
    async def on_reply(self, agent, input_kwargs, next_handler):
        # Compression can call the provider before the first reasoning step.
        _sync_provider(agent, agent.model)
        async with aclosing(next_handler()) as stream:
            async for event in stream:
                if isinstance(event, ReplyStartEvent):
                    user = next((m for m in reversed(agent.state.context) if m.role == "user"), None)
                    agent.begin_request(user.id if user else event.reply_id)
                yield event

    async def on_reasoning(self, agent, input_kwargs, next_handler):
        agent.consume_steering()
        prompt = "你是财务助手，当前模型 {{model}}。 " + SEATS[agent.seat]
        if agent.plan_mode:
            prompt += "当前处于规划模式。只能读取资料，计划完成后调用 exit_plan_mode。"
        agent._system_prompt = (prompt.replace("{{model}}", agent.model.model) + "\n" + await facts(agent)
                                + getattr(agent, "turn_guidance", ""))
        async for event in next_handler():
            if isinstance(event, TextBlockDeltaEvent) and agent.steering:
                raise asyncio.CancelledError()
            if isinstance(event, Msg) and agent.steering:
                continue
            yield event


class CompletionLeaseMiddleware(MiddlewareBase):
    async def on_model_call(self, agent, input_kwargs, next_handler):
        if not live(agent.deadline_at):
            return await next_handler(tools=None, tool_choice=None)
        return await next_handler()

    async def on_check_permission(self, agent, input_kwargs, next_handler):
        if not live(agent.deadline_at):
            return PermissionDecision(behavior=PermissionBehavior.DENY, message="工具时限已过，请仅据已有资料收尾。")
        return await next_handler()


class PublicStreamGateMiddleware(MiddlewareBase):
    async def on_reply(self, agent, input_kwargs, next_handler):
        inputs = input_kwargs["inputs"]
        if isinstance(inputs, ExternalExecutionResultEvent):
            for result in inputs.execution_results:
                result.metadata.pop("final_delivery", None)
                result.metadata.pop("raw_json", None)

        # AgentScope yields tool results before _next_action. Hold the native
        # receipt and any following denials until that synchronous final check.
        held = []
        async with aclosing(next_handler()) as stream:
            async for event in stream:
                if held and (not agent.terminal or isinstance(event, ReplyEndEvent)):
                    if not agent.terminal or event.finished_reason != "completed":
                        held[0].metadata.pop("final_delivery", None)
                        held[0].state = ToolResultState.ERROR
                    for item in held:
                        yield item
                    held.clear()
                if held or (isinstance(event, ToolResultEndEvent) and "final_delivery" in event.metadata):
                    held.append(event)
                else:
                    yield event

    async def delivery(self, agent, key, call_id, saved, *, repair=False):
        session = agent.state.session_id
        try:
            expected = _bindings(saved, session, key, call_id, repair=repair)
            if not expected or not agent.current(key):
                return None
            spec = {"request_key": key, "call_id": call_id, "saved_result": saved}
            proof = await asyncio.to_thread(_verify, agent.var_root, session, verify_delivery, spec)
            text = proof["final_response"]
            if (proof["verified"] is True and text == saved["final_response"]
                    and all(proof["bindings"][k] == v for k, v in expected.items())
                    and agent.current(key) and live(expected["deadline_at"])):
                return {"schema_version": 1, "status": "verified", "channel": "tool/result",
                        "final_response": text, "final_response_sha256": digest(text), "bindings": proof["bindings"]}
        except Exception:
            # An unavailable verifier has no authority. Cancellation must propagate.
            return None
        return None

    async def on_model_call(self, agent, input_kwargs, next_handler):
        _sync_provider(agent, input_kwargs["current_model"])
        key = agent.request_key
        capture = agent.finance.get("capture")
        response = await completed_response(await next_handler())
        texts = _split_thinking(response.content)
        raw = "".join(block.text for block in texts)
        if raw:
            selected = None
            if agent.finance.get("delivery_guard") == "failed":
                selected = UNVERIFIED
                if agent.pending_repair:
                    proof = await self.delivery(agent, key, *agent.pending_repair, repair=True)
                    if proof:
                        selected = proof["final_response"]
            elif capture and not agent.steering:
                spec = {"text": raw, "request_key": key, "nonce": uuid4().hex, "capture": capture}
                try:
                    proof = await asyncio.to_thread(_verify, agent.var_root, agent.state.session_id,
                                                    verify_public_text, spec)
                    selected = _public_projection(proof, spec)
                except Exception:
                    selected = None
            if selected is None:
                selected = _public_text_result(raw)["delivered_text"]
            if selected != raw:
                texts[0].text = selected
                for block in texts[1:]:
                    block.text = ""
        if agent.steering:
            # Discard the entire stale step, including its proposed tool calls.
            # on_reasoning consumes the queue before the next model request.
            response.content.clear()
        elif agent.request_key != key or agent.finance.get("capture") is not capture:
            raise asyncio.CancelledError()
        return response
