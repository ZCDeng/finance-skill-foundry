"""Only public, verified outputs may cross the desktop bridge."""

from __future__ import annotations

import json
from dataclasses import dataclass, field


def encode_event(event: dict) -> bytes:
    data = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return f"data: {data}\n\n".encode()


@dataclass
class PublicReply:
    pending: list[dict] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=dict)

    def events(self, item):
        from agentscope import event as ev
        from agentscope.message import Msg, TextBlock, ToolResultBlock

        if isinstance(item, ev.ThinkingBlockStartEvent):
            yield {"type": "thinking"}
        elif isinstance(item, ev.ToolCallStartEvent):
            index = self.calls.setdefault(item.tool_call_id, len(self.calls))
            yield {"type": "tool", "index": index, "name": item.tool_call_name}
        elif isinstance(item, ev.ToolResultEndEvent):
            index = self.calls.setdefault(item.tool_call_id, len(self.calls))
            result = {"type": "result", "index": index, "state": str(item.state)}
            presented = item.metadata.get("presented") or {}
            if isinstance(presented, dict) and isinstance(presented.get("cards"), list):
                # Chart coordinates are browser numbers. Keep the ledger, model
                # projection and exact display strings untouched.
                from foundry.model_result import _dump
                result["cards"] = json.loads(_dump(presented["cards"]))
            if item.metadata.get("filed"):
                result["filed"] = [{k: row[k] for k in ("sha256", "ext", "seq") if k in row}
                                   for row in item.metadata["filed"] if isinstance(row, dict)]
            yield result
        elif isinstance(item, ev.RequireExternalExecutionEvent):
            for call in item.tool_calls:
                if call.name != "ask_user_question":
                    raise ValueError("Unsupported external tool")
                args = json.loads(call.input)
                self.pending.append({"reply": item.reply_id, "id": call.id, "args": args})
                yield {"type": "question", "index": len(self.pending) - 1, "args": args}
        elif isinstance(item, ev.ReplyEndEvent) and item.error:
            raise RuntimeError("Model reply failed")
        elif isinstance(item, Msg) and not self.pending:
            # Deltas and raw tool outputs can contain unverified amounts. Wait for
            # the gate's final message, never serialize the SDK message itself.
            for block in item.content:
                if isinstance(block, ToolResultBlock) and block.metadata.get("final_delivery"):
                    yield {"type": "delivery", "proof": block.metadata["final_delivery"]}
                    return
            for block in item.content:
                if isinstance(block, TextBlock) and block.text:
                    yield {"type": "text", "text": block.text}


def answer_input(pending: list[dict], answers: list):
    from agentscope.event import ExternalExecutionResultEvent
    from agentscope.message import ToolResultBlock, ToolResultState

    if not pending or not isinstance(answers, list) or len(pending) != len(answers):
        raise ValueError("Expected one answer per question")
    return ExternalExecutionResultEvent(
        reply_id=pending[0]["reply"],
        execution_results=[
            ToolResultBlock(id=q["id"], name="ask_user_question",
                            state=ToolResultState.SUCCESS,
                            output=json.dumps(a, ensure_ascii=False))
            for q, a in zip(pending, answers, strict=True)
        ],
    )
