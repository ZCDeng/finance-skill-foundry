"""Exercise the real AgentScope stream, replacing only the external model endpoint."""
import asyncio
import json
from copy import deepcopy
from unittest.mock import patch

from agentscope.event import ReplyEndEvent, TextBlockDeltaEvent, ToolResultEndEvent
from agentscope.formatter import AnthropicChatFormatter
from agentscope.message import TextBlock, ToolCallBlock, ToolResultState, UserMsg
from agentscope.model import ChatModelBase, ChatResponse

from foundry.agent_server import dispatcher, middlewares
from foundry.agent_server.agent import create_agent
from foundry.finance_claim_semantics import CLAIM_SEMANTICS_VERSION


def call(tool, identity, **arguments):
    return ToolCallBlock(name=tool, id=identity, input=json.dumps(arguments, ensure_ascii=False))


def scenario(initial):
    return [call("finance_scenario_run", "run", spec={"scenario_id": initial["result"]["scenario_id"]})]


def prepare(raw):
    return [call("prepare_explanation", "prepare", spec={"run_ids": [raw["finance_scenario_run"]["id"]]})]


class ScriptedModel(ChatModelBase):
    model = "offline-test"
    provider = "offline"
    formatter = AnthropicChatFormatter()
    context_size = 131072
    max_continuations = 0

    def __init__(self):
        self.requests = []
        self.results = {}
        self.steps = iter(())

    async def __call__(self, **kwargs):
        self.requests.append(deepcopy(kwargs["messages"]))
        step = next(self.steps)
        blocks = step(self.results) if callable(step) else step

        async def stream():
            # Unguarded forwarding of deltas would publish this before verification.
            yield ChatResponse(content=[TextBlock(text="UNVERIFIED_PARTIAL")], is_last=False)
            yield ChatResponse(content=blocks, is_last=True)

        return stream()

    async def count_tokens(self, messages, tools):
        return sum(len(m.get_text_content()) + 1 for m in messages)


class Session:
    """Observe projections and proofs without supplying evidence to the agent."""

    def __init__(self, task, session="finance-test", seat="analysis"):
        self.model = ScriptedModel()
        self.raw = self.model.results
        self.proofs = []
        self.events = []
        self.session = session
        workspace = task.root / "analysis"
        workspace.mkdir(exist_ok=True)
        task.record_session(session, role="followup" if seat == "f3" else seat, workspace_path=workspace)
        options = dict(var_root=task.store.var_root, session_id=session, seat=seat)
        tools = dispatcher.build_tools(**options, workspace=workspace)
        self.agent = create_agent(**options, model=self.model, tools=tools, steering=[])

    def reply(self, *steps, text="核对数据并保存"):
        self.model.steps = iter(steps)
        self.events = []
        project = dispatcher._project
        verify = middlewares.verify_public_text

        def observe(name, result):
            chunk = project(name, result)
            if "raw_json" in chunk.metadata:
                self.raw[name] = json.loads(chunk.metadata["raw_json"])
            return chunk

        def proof(store, spec):
            answer = verify(store, spec)
            self.proofs.append((spec, answer, len(self.events)))
            return answer

        async def run():
            async with asyncio.timeout(45):
                async for event in self.agent.reply_stream(UserMsg("user", text), yield_final_msg=True):
                    self.events.append(event)

        with patch.object(dispatcher, "_project", observe), patch.object(middlewares, "verify_public_text", proof):
            asyncio.run(run())
        end, = [e for e in self.events if isinstance(e, ReplyEndEvent)]
        assert end.finished_reason == "completed"
        assert "UNVERIFIED_PARTIAL" not in self.public
        assert "UNVERIFIED_PARTIAL" not in self.agent.state.model_dump_json()
        assert all("raw_json" not in result.metadata for result in self.tools)
        return self

    @property
    def tools(self):
        return [e for e in self.events if isinstance(e, ToolResultEndEvent)]

    @property
    def public(self):
        return "".join(e.delta for e in self.events if isinstance(e, TextBlockDeltaEvent))

    @property
    def deliveries(self):
        return [e.metadata["final_delivery"] for e in self.tools if "final_delivery" in e.metadata]


def assert_public_round(session, raw, expected, capture):
    assert all(e.state == ToolResultState.SUCCESS for e in session.tools)
    (spec, proof, index), = [r for r in session.proofs if r[0]["text"] == raw]
    assert not any(isinstance(e, TextBlockDeltaEvent) for e in session.events[:index])
    assert spec["capture"]["tool_name"] == capture
    assert proof["status"] == expected
    if expected == "unverifiable":
        assert not proof["verified"] and proof["bindings"] is None
    else:
        assert proof["verified"]
        assert proof["bindings"]["run_id"] == session.raw["finance_scenario_run"]["id"]
        assert proof["bindings"]["claim_semantics_version"] == CLAIM_SEMANTICS_VERSION
    selected = proof["delivered_text"]
    assert (selected == raw) == (expected == "unchanged")
    assert session.public == selected + "已继续准备。"
    messages = session.model.requests[-1]
    wire = asyncio.run(session.model.formatter.format(messages))
    for data in (session.agent.state.model_dump_json(), json.dumps(wire, ensure_ascii=False),
                 json.dumps([msg.model_dump(mode="json") for msg in messages], ensure_ascii=False)):
        assert json.dumps(selected, ensure_ascii=False)[1:-1] in data
        if raw != selected:
            assert json.dumps(raw, ensure_ascii=False)[1:-1] not in data
    return proof


def check_scenario_claim(tmp_path, line, contradicted):
    from test_finance_professional_protocol import _template_case

    manager, _, _, initial = _template_case(tmp_path)
    raw = f"普通进度🙂。\r\n{line}\r\n现在准备说明。"
    session = Session(manager.task).reply(
        scenario(initial),
        lambda result: [TextBlock(text=raw), *prepare(result)],
        [TextBlock(text="已继续准备。")],
    )
    assert len(session.model.requests) == 3 and len(session.tools) == 2
    proof = assert_public_round(session, raw, "contradicted" if contradicted else "unchanged",
                                "finance_scenario_run")
    assert proof["delivered_text"].startswith("普通进度🙂。\r\n")
    assert proof["delivered_text"].endswith("\r\n现在准备说明。")
    assert (line in session.public) != contradicted


def test_check_claim_is_held_through_verification_and_next_request(tmp_path):
    check_scenario_claim(tmp_path, "All 12 model checks `pass` (differences = 0).", True)
