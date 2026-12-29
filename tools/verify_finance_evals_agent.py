"""Observe real AgentScope turns. Launched by verify_finance_evals over a private pipe."""
from __future__ import annotations

import asyncio
import hashlib
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from foundry.agent_server.token_counter import configure_offline
    configure_offline()

from agentscope import event as ev
from agentscope.message import Msg, ToolResultState, UserMsg
from agentscope.middleware import MiddlewareBase
from agentscope.tool import ToolResponse

from foundry.agent_server.protocol import PublicReply
from foundry.method_skills import METHOD_ENTRY_IDS, bundled_skill_manifest, method_root
from foundry.task import TaskStore
from tools import verify_finance_evals as scoring
from tools.verify_method_skill_session_agent import AnalysisTools, catalog, response_text, sha


def now():
    return datetime.now(timezone.utc).isoformat()


def build_agent(config, var, item, observer):
    """Same analysis seat, token counter and tool paging as agent_server.server.build_agent."""
    from foundry.agent_server.agent import create_agent
    from foundry.agent_server.dispatcher import build_tools
    from foundry.agent_server.models import build_model
    from foundry.agent_server.server import provider_identity, search_client
    from foundry.agent_server.subagents import agent_delegate
    from foundry.agent_server.token_counter import install_token_counter
    from foundry.agent_server.tool_groups import ToolPages, full_roster, roster_mode
    from foundry.tool_contracts import tools_for_seat

    session = item["sessionId"]
    deadline_at = datetime.fromtimestamp(observer.deadline["expires_at_epoch_ms"] / 1000, timezone.utc)

    def make_model():
        created = install_token_counter(build_model(config))
        created.foundry_provider = provider_identity(config)
        return created

    delegate = agent_delegate(var_root=var, model_factory=make_model,
                              middlewares=[observer], deadline_at=deadline_at)
    tools = build_tools(var_root=var, session_id=session, seat="analysis",
                        workspace=Path(item["workspace"]), delegate=delegate,
                        search=search_client(config))
    model = make_model()
    pages = None
    if roster_mode("analysis", config["contextWindow"]) == "grouped":
        roster = tools
        pages = ToolPages(tools, {t["name"]: t["stage"] for t in tools_for_seat("analysis")}, model)
        tools = pages.initial()
    else:
        tools = full_roster(tools, model)
    agent = create_agent(model=model, tools=tools, seat="analysis", session_id=session,
                         var_root=var, steering=[], middlewares=[observer])
    if pages:
        from agentscope.permission import PermissionBehavior, PermissionRule
        pages.toolkit = agent.toolkit
        # Match the server's seat allowlist for tools on later pages.
        for tool in roster:
            if tool.name not in agent.state.permission_context.allow_rules:
                agent._engine.add_rule(PermissionRule(tool_name=tool.name, rule_content=None,
                                       source="foundry-seat", behavior=PermissionBehavior.ALLOW))
    agent.deadline_at = deadline_at
    return agent


class Observation(MiddlewareBase):
    """Measure actual dispatch, including concurrent tools; do not infer execution from proposed calls."""

    def __init__(self, item, model, timeout, limit, save):
        if type(limit) is not int or not 1 <= limit <= 80 or not 0 < timeout < math.inf:
            raise ValueError("Invalid case time or tool budget")
        self.model, self.save = model, save
        self.session = item["sessionId"]
        self.started = time.monotonic_ns()
        self.deadline = {"schema_version": 1, "limit_ms": timeout * 1000, "max_tool_turns": limit,
                         "started_monotonic_ns": str(self.started), "exceeded": False, "events": [],
                         "expires_at_epoch_ms": time.time_ns() // 1_000_000 + timeout * 1000}
        self.row = {"id": item["id"], "slot": item.get("slot"), "attempt": item.get("attempt", 1),
                    "session_id": self.session, "task_id": item["taskId"], "input_sha256": item["inputSha256"],
                    "started_at": now(), "calls": [], "tool_events": [], "catalog": [], "events": [],
                    "messages": [], "turn_errors": [], "provider_retries": [], "deadline": self.deadline,
                    "usage": {"status": "unavailable", "requests": None, "input_tokens": None, "output_tokens": None}}
        self.calls = set()
        self.models = 0
        self.usage = []
        self.mark("deadline_armed")

    def elapsed(self):
        return (time.monotonic_ns() - self.started) / 1e6

    def mark(self, phase, **details):
        self.deadline["current_phase"] = phase
        self.deadline["events"].append({"phase": phase, "elapsed_ms": self.elapsed(),
                                       "monotonic_ns": str(time.monotonic_ns()), **details})

    def check(self, phase):
        if self.deadline.get("budget_closed"):
            self.mark("admission_rejected", requested_phase=phase, reason="budget_closed")
            self.save()
            raise RuntimeError("case budget closed")
        if self.elapsed() >= self.deadline["limit_ms"]:
            self.deadline.update(exceeded=True, phase=phase)
            raise TimeoutError

    async def on_reply(self, agent, input_kwargs, next_handler):
        from contextlib import aclosing

        async with aclosing(next_handler()) as stream:
            async for item in stream:
                if isinstance(item, ev.ModelCallEndEvent):
                    self.usage.append((item.input_tokens, item.output_tokens))
                yield item

    async def on_model_call(self, agent, input_kwargs, next_handler):
        self.check("model_admission")
        self.models += 1
        actual = input_kwargs["current_model"].model
        if actual != self.model["model"]:
            self.row["error"] = "model identity changed"
            raise ValueError(self.row["error"])
        session_id = agent.state.session_id if agent is not None else self.session
        identity = {"session_id": session_id, "call_id": f"{session_id}:model:{self.models}",
                    "provider": self.model["provider"], "model": actual}
        self.mark("model_start", **identity)
        self.save()

        def end():
            self.mark("model_end", **identity)
            self.save()

        async def stream(response):
            try:
                async for chunk in response:
                    self.check("model_stream")
                    yield chunk
            finally:
                end()

        self.check("model_dispatch")
        try:
            response = await next_handler()
        except BaseException:
            end()
            raise
        if hasattr(response, "__aiter__"):
            return stream(response)
        end()
        self.check("model_return")
        return response

    def tool_event(self, phase, identity, arguments, **details):
        events = self.row["tool_events"]
        events.append({**identity, "phase": phase, "seq": len(events) + 1, "monotonic_ns": str(time.monotonic_ns()),
                       "arguments": arguments, "arguments_sha256": scoring._sha(arguments), **details})
        self.mark("tool_" + phase, **identity)
        self.save()

    async def on_acting(self, agent, input_kwargs, next_handler):
        self.check("tool_admission")
        tool = input_kwargs["tool_call"]
        session_id = agent.state.session_id if agent is not None else self.session
        identity = {"session_id": session_id, "call_id": tool.id, "name": tool.name}
        key = (session_id, tool.id)
        if key in self.calls or len(self.calls) >= self.deadline["max_tool_turns"]:
            reason = "duplicate_call" if key in self.calls else "tool_limit"
            self.row["error"] = (f"tool turn limit exceeded: {self.deadline['max_tool_turns']}"
                                 if reason == "tool_limit" else reason)
            self.row["completed"] = False
            self.mark("admission_rejected", requested_phase="tool_admission", reason=reason, **identity)
            self.save()
            raise ValueError(reason)
        self.calls.add(key)
        arguments = json.loads(tool.input)
        self.tool_event("start", identity, arguments)
        self.check("tool_dispatch")
        async for part in next_handler():
            self.check("tool_return")
            if isinstance(part, ToolResponse):
                text = response_text(part)
                failed = part.state != ToolResultState.SUCCESS
                call = {"call_id": tool.id, "name": tool.name, "arguments": arguments, "isError": failed}
                if session_id != self.session:
                    call["session_id"] = session_id
                if failed:
                    call["error"] = text
                elif tool.name == "skill":
                    call.update(content_sha256=sha(text), value={"content": text})
                else:
                    call["value"] = {"stdout": text}
                    if tool.name == "method-resource":
                        value = json.loads(text)
                        if (value.get("skill") == arguments.get("skill")
                                and value.get("resource") == arguments.get("resource")
                                and sha(value["content"]) == value["sha256"]):
                            call["content_sha256"] = value["sha256"]
                self.row["calls"].append(call)
                self.tool_event("end", identity, arguments, is_error=failed, result_sha256=scoring._sha(call),
                                content_sha256=call.get("content_sha256"))
            yield part

    async def turn(self, agent, question):
        reply = PublicReply()
        row = self.row
        final, terminal = [], None
        direct_mock = not hasattr(agent, "_reply_middlewares")
        async for item in agent.reply_stream(UserMsg("user", question), yield_final_msg=True):
            self.check("reply_stream")
            if isinstance(item, ev.ReplyEndEvent):
                if item.session_id != self.session:
                    raise ValueError("foreign reply")
                terminal = "error" if item.error else str(item.finished_reason)
                row["events"].append({"type": "turn/end", "data": {"reason": {"kind": terminal}}})
            elif isinstance(item, ev.ModelCallEndEvent) and direct_mock:
                self.usage.append((item.input_tokens, item.output_tokens))
            elif isinstance(item, ev.ToolResultEndEvent) and item.state != ToolResultState.SUCCESS:
                # Permission denials and rejected terminal proofs can occur outside on_acting.
                if not any(c["call_id"] == item.tool_call_id and c["isError"] for c in row["calls"]):
                    row["events"].append({"type": "error", "call_id": item.tool_call_id, "state": str(item.state)})
            for event in reply.events(item):
                if event["type"] == "delivery":
                    proof = event["proof"]
                    text = proof["final_response"]
                    if (sha(text) != proof["final_response_sha256"]
                            or proof.get("bindings", {}).get("session_id") != self.session):
                        raise ValueError("final delivery digest mismatch")
                    final = [text]
                elif event["type"] == "text" and isinstance(item, Msg):
                    final.append(event["text"])
                row["events"].append(event)
        # The SDK uses zeroes when a stream omits usage. Do not treat them as verified zero cost.
        if self.usage and len(self.usage) == self.models and all(n > 0 for n, _ in self.usage):
            row["usage"].update(status="reported", requests=len(self.usage),
                                input_tokens=sum(n for n, _ in self.usage), output_tokens=sum(n for _, n in self.usage))
        elif self.models:
            row["usage"].update(requests=self.models, reason="missing or incomplete SDK token counts")
        if final:
            row["messages"].append({"role": "assistant", "content": [{"type": "text", "text": "".join(final)}]})
        if terminal != "completed" or reply.pending or row.get("error") or not self.models:
            raise RuntimeError("incomplete model turn")

    async def execute(self, item, config, var):
        row = self.row
        self.save()
        try:
            async with asyncio.timeout((self.deadline["limit_ms"] - self.elapsed()) / 1000):
                self.mark("record_session_start")
                register(var, item)
                self.check("agent_create")
                self.mark("agent_create_start")
                self.save()
                agent = build_agent(config, var, item, self)
                self.check("catalog")
                self.mark("agent_create_end")
                paths = await catalog()
                row["catalog"] = [{"name": name, "provider": "bundled"} for name in paths]
                row["catalog_complete"] = set(paths) == set(METHOD_ENTRY_IDS)
                self.check("followup")
                await self.turn(agent, item["question"])
                self.check("completion")
                row["completed"] = True
        except Exception as exc:
            row["completed"] = False
            if self.elapsed() >= self.deadline["limit_ms"]:
                self.deadline.update(exceeded=True, phase=self.deadline.get("phase", self.deadline["current_phase"]))
                self.mark("deadline_fired")
                row["error"] = f"case {item['id']} exceeded {self.deadline['limit_ms'] / 1000:g}s"
            else:
                # Provider exceptions can contain headers, payloads and secret URLs.
                row.setdefault("error", f"{type(exc).__name__} during {self.deadline['current_phase']}")
            row["events"].append({"type": "turn.failed", "error": row["error"]})
        finally:
            from foundry.agent_server.subagents import Subagents

            lingering = [task for (_, owner, _), task in list(Subagents.active.items()) if owner == self.session]
            for task in lingering:
                task.cancel()
            if lingering:
                await asyncio.gather(*lingering, return_exceptions=True)
            row.update(completed_at=now(), duration_ms=math.ceil(self.elapsed()))
            row["turn_errors"] = [{"index": i, "event": e} for i, e in enumerate(row["events"])
                                  if e["type"] in {"turn.failed", "error"}]
            if row["turn_errors"]:
                row["completed"] = False
            self.mark("execution_end")
            self.deadline.update(budget_closed=True, execution_ended=True, budget_closed_ms=row["duration_ms"])
            self.mark("budget_closed")
            self.save()


def register(var, item):
    task = TaskStore(var).get(item["taskId"])
    task.record_session(item["sessionId"], role="analysis", workspace_path=Path(item["workspace"]),
                        leader_verbatim=item.get("question") or None)


def collect_state(foundry, path, row):
    started = time.monotonic()
    try:
        limit = 16 * 1024 * 1024
        override = os.environ.get("FOUNDRY_OBSERVER_MAX_BUFFER_BYTES", "")
        if override.isdecimal() and 0 < int(override) <= limit:
            limit = int(override)
        command = [foundry, "--var", str(path.parent / "var"), "--task", row["task_id"], "analysis-state"]
        with tempfile.TemporaryFile() as output:
            subprocess.run(command, stdout=output, stderr=subprocess.DEVNULL, timeout=30, check=True)
            if output.tell() > limit:
                raise BufferError
            output.seek(0)
            data = output.read()
        state = json.loads(data)
        target = path.parent / f"state-{sha(row['id'])[:20]}.json"
        with target.open("xb") as file:
            file.write(data)
        row.update(state_snapshot={"path": target.name, "sha256": hashlib.sha256(data).hexdigest()},
                   final_draft=(state.get("drafts") or [None])[-1], runs_seen=len(state.get("runs", [])))
    except (ValueError, OSError, BufferError, subprocess.SubprocessError) as exc:
        row["state_error"] = f"analysis-state: {type(exc).__name__}"
    row["evidence_collection_ms"] = (time.monotonic() - started) * 1000


def checkpoint(path, row):
    draft = row.get("final_draft")
    answer = scoring._final_answer_text(row)
    compact = {key: row.get(key) for key in ("id", "session_id", "task_id", "input_sha256", "started_at", "completed_at",
                                             "completed", "duration_ms", "deadline", "error", "turn_errors")}
    compact.update(calls=len(row["calls"]), tool_errors=scoring._case_tool_errors(row),
                   final_answer_sha256=sha(answer) if answer else None,
                   final_draft={"id": draft["id"], "run_ids": draft.get("run_ids", []),
                                "claims": len(draft.get("claims", [])),
                                "body_sha256": sha(draft["body"]) if draft.get("body") else None} if draft else None)
    with path.with_name(path.name + ".checkpoint.jsonl").open("a") as file:
        file.write(json.dumps(compact, ensure_ascii=False) + "\n")


async def observe(payload):
    from foundry.method_skills import evaluation_methods

    with evaluation_methods(Path(payload["foundry"]), Path(payload["methodRoot"])):
        return await _observe(payload)


async def _observe(payload):
    path = Path(payload["report"])
    var = path.parent / "var"
    config, cases = payload["model"], payload["cases"]
    report = {"status": "running", "model": scoring.model_selection(config), "deadline_policy": "absolute-case-v1",
              "runtime": {"pid": os.getpid(), "ppid": os.getppid(), "executable": sys.executable,
                          "bundled_root": str(method_root()), "model_config": scoring.model_fingerprint(config),
                          "observer": Path(__file__).name, **scoring.sdk_identity()},
              "explicit_loads": [], "cases": []}

    progress = path.with_name(path.name + ".active")
    if path.exists() or progress.exists():
        raise FileExistsError("cannot overwrite an observation")

    def write(target, data):
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False) + "\n")
        temp.replace(target)

    def save_active():
        write(progress, {"status": "running", "deadline_policy": report["deadline_policy"], "cases": [observer.row]})

    write(path, report)
    try:
        if Path(payload["methodRoot"]).resolve() != method_root().resolve():
            raise ValueError("method root mismatch")
        first = cases[0]
        explicit = first if first.get("explicit") else {**first, "sessionId": "methods-" + first["sessionId"], "question": ""}
        started_at = now()
        register(var, explicit)
        tools = AnalysisTools(var, explicit["sessionId"], Path(explicit["workspace"]))
        report["explicit_loads"] = await tools.explicit_loads(payload["ids"])
        scoring._verify_method_loads(report, bundled_skill_manifest())
        if first.get("explicit"):
            report["cases"].append({"id": first["id"], "session_id": first["sessionId"], "task_id": first["taskId"],
                                    "completed": True, "calls": [], "started_at": started_at, "completed_at": now(),
                                    "catalog": [{"name": name, "provider": "bundled"} for name in await catalog()]})
        write(path, report)
        for item in cases:
            if item.get("explicit"):
                continue
            observer = Observation(item, report["model"], payload["timeoutSeconds"], payload.get("maxToolTurns", 80), save_active)
            await observer.execute(item, config, var)
            if observer.deadline["exceeded"]:
                # Cancellation may leave a thread or tool descendant alive. The
                # independent supervisor owns group termination and later slots.
                return
            collect_state(payload["foundry"], path, observer.row)
            checkpoint(path, observer.row)
            observer.deadline["runtime_terminated"] = True
            observer.mark("runtime_terminated")
            report["cases"].append(observer.row)
            write(path, report)
            progress.unlink()
        report["status"] = "completed"
    except Exception as exc:
        if progress.exists():
            report["cases"].append(observer.row)
            progress.unlink()
        report.update(status="failed", error=f"observer failed: {type(exc).__name__}")
    write(path, report)


if __name__ == "__main__":
    asyncio.run(observe(json.load(sys.stdin)))
