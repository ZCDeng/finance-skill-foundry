"""AgentScope 2.0.13 reply loop with a native, verified tool-result exit."""
from __future__ import annotations

import json
from contextvars import ContextVar
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agentscope.agent import Agent, ContextConfig, InjectionConfig
from agentscope.agent._utils import Exit
from agentscope.event import (
    ReplyEndEvent,
    ReplyFinishedReason,
    ToolResultDataDeltaEvent,
    ToolResultEndEvent,
    ToolResultTextDeltaEvent,
)
from agentscope.message import HintBlock, TextBlock, ToolResultState, UserMsg
from agentscope.permission import PermissionBehavior, PermissionRule
from agentscope.state import AgentState
from agentscope.tool import ToolBase, Toolkit

from foundry.finance_completion_operations import DEFAULT_TIMEOUT_SECONDS

from .compaction import FinanceCompactionMiddleware
from .middlewares import (
    CAPTURES,
    INVALIDATES,
    SAVE,
    SEATS,
    UNVERIFIED,
    CompletionLeaseMiddleware,
    FoundryPlanModeMiddleware,
    PublicStreamGateMiddleware,
    SeatPermissionMiddleware,
    SeatPromptMiddleware,
    capture_result,
    digest,
    live,
)

_tool_call = ContextVar("foundry_tool_call")


def current_tool_call() -> tuple[str, str]:
    """Dispatcher-only (request_key, call_id), isolated across concurrent tools."""
    return _tool_call.get()


def _raw_result(result):
    raw = result.metadata.pop("raw_json", None)
    rendered = result.output if isinstance(result.output, str) else "".join(
        b.text for b in result.output if isinstance(b, TextBlock)
    )
    if raw is None:
        raw = rendered
    try:
        if "model_result_render" in result.metadata:
            observation = result.metadata["model_result_render"]
            if (observation["tool_name"] != result.name or observation["raw_stdout_sha256"] != digest(raw)
                    or observation["blocks"][0]["text_sha256"] != digest(rendered)):
                return {}
        value = json.loads(raw)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError):
        return {}
    return value if isinstance(value, dict) else {}


class FinanceControlledAgent(Agent):
    def __init__(self, *, model, tools, seat, session_id, var_root, steering, state=None,
                 middlewares=(), plan_mode=None):
        self.seat = "childTools" if seat == "child" else seat
        if self.seat not in SEATS or not session_id or (state and state.session_id != session_id):
            raise ValueError("Invalid finance seat or session")
        self.var_root = Path(var_root)
        self.steering = steering
        self.terminal = None
        self.pending_repair = None
        self.gate = PublicStreamGateMiddleware()
        self.permissions = SeatPermissionMiddleware(self.seat, tools)
        registered = []
        for tool in tools:
            contract = self.permissions.contracts.get(tool.name)
            if contract is None:
                continue
            if contract["mutates_state"] or tool.name in {SAVE, "exit_plan_mode"}:
                tool.is_concurrency_safe = False
            registered.append(tool)
        super().__init__(
            name=self.seat, model=model, toolkit=Toolkit(tools=registered), system_prompt=SEATS[self.seat],
            state=state or AgentState(session_id=session_id), offloader=None,
            middlewares=[self.permissions, FoundryPlanModeMiddleware(), SeatPromptMiddleware(), self.gate,
                         FinanceCompactionMiddleware(), *middlewares, CompletionLeaseMiddleware()],
            context_config=ContextConfig(
                compression_tool_enabled=False,
                # Leave room for the full finance schemas and seat prompt at 64K.
                trigger_ratio=0.9 if self.seat == "analysis" and model.context_size == 65536 else 0.8,
            ),
            injection_config=InjectionConfig(inject_runtime_state=False),
        )
        if plan_mode is not None:
            self.plan_mode = plan_mode
        # Use ordinary SDK rules: explicit denies and safety asks still win.
        for tool in registered:
            rule = PermissionRule(tool_name=tool.name, rule_content=None, source="foundry-seat",
                                  behavior=PermissionBehavior.ALLOW)
            if rule not in self.state.permission_context.allow_rules.get(tool.name, []):
                self._engine.add_rule(rule)

    @property
    def finance(self):
        return self.state.middle_context.setdefault("finance", {})

    @property
    def plan_mode(self):
        return self.finance.get("plan_mode", False)

    @plan_mode.setter
    def plan_mode(self, enabled):
        self.finance["plan_mode"] = bool(enabled)

    @property
    def request_key(self):
        return self.finance.get("request_key")

    @property
    def deadline_at(self):
        return self.finance.get("deadline_at")

    @deadline_at.setter
    def deadline_at(self, value):
        self.finance["deadline_at"] = value.isoformat() if isinstance(value, datetime) else value

    def current(self, key):
        return bool(key and self.request_key == key and not self.steering and live(self.deadline_at))

    def begin_request(self, message_id):
        seq = self.finance.get("seq", 0) + 1
        if self.request_key or self.deadline_at is None:
            self.deadline_at = datetime.now(timezone.utc) + timedelta(seconds=DEFAULT_TIMEOUT_SECONDS)
        self.finance.update(seq=seq, request_key=f"{self.state.session_id}:message:{message_id}:seq:{seq}",
                            capture=None, delivery_guard="unverified")
        self.terminal = None
        self.pending_repair = None

    def consume_steering(self):
        if self.steering:
            if self._get_last_msg() is None:
                updated = UserMsg(name="user", content="\n".join(self.steering))
                self.state.context.append(updated)
            else:
                updated = HintBlock(hint="\n".join(self.steering))
                self.state.append_context(self.name, [updated])
            self.begin_request(updated.id)
            self.steering.clear()

    async def _execute_tool_call(self, tool_call, kept_rules=None):
        key, name = self.request_key, tool_call.name
        if name in CAPTURES | INVALIDATES:
            self.finance["capture"] = None
            self.finance["capture_call"] = tool_call.id
            self.pending_repair = None
        stream = super()._execute_tool_call(tool_call, kept_rules)
        while True:
            # Do not leave a tool's identity installed while yielding to the
            # server or another task (the SDK also uses a concurrent queue).
            token = _tool_call.set((key, tool_call.id))
            try:
                event = await anext(stream, None)
            finally:
                _tool_call.reset(token)
            if event is None:
                break
            if name == SAVE and isinstance(event, (ToolResultTextDeltaEvent, ToolResultDataDeltaEvent)):
                continue  # The unverified draft must never reach the public stream.
            if isinstance(event, ToolResultEndEvent):
                result = await self._finish_result(key, tool_call)
                event.metadata = deepcopy(result.metadata)
                event.state = result.state
            yield event

    async def _finish_result(self, key, call):
        msg = self._get_last_msg()
        result = next(b for b in reversed(msg.get_content_blocks("tool_result")) if b.id == call.id)
        forged = "final_delivery" in result.metadata
        result.metadata.pop("final_delivery", None)
        raw = _raw_result(result) if call.name in CAPTURES or call.name == SAVE else {}
        result.metadata.pop("raw_json", None)
        if (call.name in CAPTURES and self.finance.get("capture_call") == call.id
                and result.state == ToolResultState.SUCCESS and self.current(key)):
            self.finance["capture"] = capture_result(self.state.session_id, call, raw)
        if call.name != SAVE or self.terminal:
            return result

        self.finance["delivery_guard"] = "failed"
        self.pending_repair = None
        if result.state != ToolResultState.SUCCESS:
            return result
        result.output = UNVERIFIED
        proof = None if forged else await self.gate.delivery(self, key, call.id, raw)
        if proof and self.current(key) and live(proof["bindings"]["deadline_at"]):
            result.output = proof["final_response"]
            result.metadata["final_delivery"] = proof
            self.finance["delivery_guard"] = "verified"
            self.terminal = (result, deepcopy(proof))
        elif (isinstance(raw.get("completion"), dict)
              and raw["completion"].get("repair_allowed") is True and not forged):
            self.pending_repair = (call.id, raw)
            result.output = json.dumps(raw["completion"], ensure_ascii=False)
        else:
            result.state = ToolResultState.ERROR
        return result

    def _next_action(self, final_msg=None):
        if self.terminal:
            result, proof = self.terminal
            bindings = proof["bindings"]
            if (self.finance.get("delivery_guard") == "verified"
                    and self.current(bindings["request_key"]) and live(bindings["deadline_at"])
                    and result.state == ToolResultState.SUCCESS and result.output == proof["final_response"]
                    and result.metadata.get("final_delivery") == proof):
                msg = self._get_last_msg()
                msg.finished_reason = ReplyFinishedReason.COMPLETED
                return Exit(exit_msg=msg, exit_events=[ReplyEndEvent(
                    session_id=self.state.session_id, reply_id=self.state.reply_id,
                    finished_reason=ReplyFinishedReason.COMPLETED,
                )])
            result.metadata.pop("final_delivery", None)
            result.output, result.state = UNVERIFIED, ToolResultState.ERROR
            self.finance["delivery_guard"] = "failed"
            self.terminal = None
        return super()._next_action(final_msg)


def create_agent(*, model, tools: list[ToolBase], seat: str, session_id: str, var_root: Path,
                 steering: list[str], state: AgentState | None = None, middlewares=(),
                 plan_mode: bool | None = None) -> FinanceControlledAgent:
    """Resume by supplying the deserialized AgentState and the same seat and session."""
    return FinanceControlledAgent(model=model, tools=tools, seat=seat, session_id=session_id, var_root=var_root,
                                  steering=steering, state=state, middlewares=middlewares, plan_mode=plan_mode)
