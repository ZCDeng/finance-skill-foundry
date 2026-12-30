import asyncio
import json
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from foundry.agent_server import providers, server
from foundry.analysis import AnalysisStore
from foundry.task import TaskStore
from foundry.web.app import create_app
from foundry.web.deps import Principal
from foundry.web.routes.agent import Chat, Inbox, Stream, open_thread
from web_helpers import call, create


def test_shared_queue_author_replay_restart_idempotence(tmp_path, monkeypatch):
    from agentscope.message import AssistantMsg
    from agentscope.state import AgentState

    async def verify():
        a = Principal(tmp_path, "a", "analyst", actor="assistant")
        b = Principal(tmp_path, "b", "analyst", actor="assistant")
        task = TaskStore(tmp_path).create(title="八月")
        row = open_thread(a, task.id, shared=True)
        sid = row["sessionId"]
        running, release = asyncio.Event(), asyncio.Event()
        calls = []

        class Agent:
            def __init__(self, state):
                self.state = state or AgentState()

            async def reply_stream(self, trigger, yield_final_msg):
                calls.append(trigger)
                running.set()
                await release.wait()
                yield AssistantMsg("assistant", "已核对")

        monkeypatch.setattr(server, "build_agent", lambda *args: Agent(args[6]))
        monkeypatch.setattr(providers, "resolve", lambda *args: {"type": "test"})
        chat = Chat(tmp_path)
        data = {"text": "第一问", "requestId": "one", "apiKey": "must-not-persist"}
        await chat.start(a, sid, data)
        await asyncio.wait_for(running.wait(), timeout=20)
        assert (await chat.start(b, sid, {"text": "第二问", "requestId": "one"}))["queued"]
        with pytest.raises(HTTPException) as denied:
            Inbox(tmp_path, row).control(b, {"action": "stop"})
        assert denied.value.status_code == 403
        assert len(calls) == 1
        release.set()
        await chat.workers[sid]
        journal = Stream(tmp_path, row)
        frames = journal.read()
        assert [item["author"] for _, item in frames if item["type"] == "user"] == ["a", "b"]
        assert [item["type"] for _, item in frames] == ["start", "user", "text", "end"] * 2
        stream = journal.listen(sid, frames[3][0])
        assert (await anext(stream)).startswith(f"id: {frames[4][0]}\n")
        await stream.aclose()
        assert "must-not-persist" not in json.dumps(Inbox(tmp_path, row).read())
        restarted = Chat(tmp_path)
        assert (await restarted.start(a, sid, data))["duplicate"]
        await restarted.workers[sid]
        assert len(calls) == 2
        with pytest.raises(HTTPException) as conflict:
            await restarted.start(a, sid, {**data, "text": "换了内容"})
        assert conflict.value.status_code == 409
        assert not Stream(tmp_path, open_thread(b, task.id)).read()

    asyncio.run(verify())


def test_only_registered_child_can_emit_to_parent(tmp_path):
    async def verify():
        user = Principal(tmp_path, "a")
        task = TaskStore(tmp_path).create(title="八月")
        a, b = [open_thread(user, task.id) for _ in range(2)]
        chat = Chat(tmp_path)
        first, second = [chat.channel(r["sessionId"], r) for r in (a, b)]
        task.record_session("kid", role="analysis", parent_session_id=a["sessionId"])
        child = SimpleNamespace(parent_session_id=a["sessionId"], session_id="kid")
        await chat.publish(child, {"type": "end"})
        assert first.read()[0][1]["sessionId"] == "kid" and not second.read()
        child.parent_session_id = b["sessionId"]
        from foundry.errors import FoundryError
        with pytest.raises(FoundryError):
            await chat.publish(child, {"type": "text"})
        assert not second.read()

    asyncio.run(verify())


def test_attachment_refresh_and_owner_only_publication(tmp_path):
    accounts = {key: {"id": key, "workspace": "city", "role": role} for key, role in
                [("a", "analyst"), ("b", "manager"), ("v", "viewer")]}
    app = create_app(tmp_path, accounts=accounts)
    first, second, viewer = [TestClient(app) for _ in accounts]
    for c, key in zip((first, second, viewer), accounts):
        res = c.get("/api/session", headers={"Authorization": "Bearer " + key})
        c.headers["X-CSRF-Token"] = res.json()["csrfToken"]
    tid = create(first)
    sid = call(first, "agentResume", tid).json()["sessionId"]
    file = first.post("/api/files", files={"file": ("sample.csv", b"project,amount\nx,29\n")}).json()
    ds, = call(first, "agentAttach", tid, [file["path"]], sid).json()
    task = TaskStore(tmp_path / "workspaces/city/var").get(tid)
    session = next(s for s in task.sessions() if s["session_id"] == sid)
    assert ds in session["snapshot_ids"]
    store = AnalysisStore(task)
    kwargs = {"session_id": sid, "context_revision": session["context_revision"]}
    revision = store.save_analysis({"question": "私有试算", "bindings": {"ledger": ds},
                                    "sql": "SELECT sum(amount) AS total FROM ledger"}, **kwargs)
    run = store.run_analysis(revision["id"], **kwargs)
    assert run["execution_status"] == "succeeded", run.get("error")
    assert call(first, "analysisState", tid).json()["runs"][0]["id"] == run["id"]
    assert not call(second, "analysisState", tid).json()["runs"]
    assert not call(second, "analysisState", tid).json()["analyses"]
    path = f"/api/tasks/{tid}/threads/{sid}/runs/{run['id']}/publish"
    assert second.post(path).status_code == 404
    assert first.post(path).json()["published_by"] == "a"
    assert call(second, "analysisState", tid).json()["runs"][0]["id"] == run["id"]
    restricted = call(viewer, "agentResume", tid).json()
    assert restricted["preset"] == "viewer"
    assert call(viewer, "agentHistory", restricted["sessionId"]).json()["shortcuts"] == []
    assert call(viewer, "agentHistory", sid).status_code == 404
    assert call(viewer, "agentAttach", tid, ["x"]).status_code == 403
    assert call(viewer, "harnessOpen", "period", tid).status_code == 403
    assert not any(s["session_id"] == restricted["sessionId"] for s in task.sessions())


def test_viewer_only_queries_approved_surfaces_without_a_provider(tmp_path, monkeypatch):
    async def verify():
        user = Principal(tmp_path, "reader", role="viewer", actor="assistant")
        task = TaskStore(tmp_path).create(title="月度")
        row = open_thread(user, task.id)
        sid = row["sessionId"]
        monkeypatch.setattr(providers, "resolve", lambda *a: pytest.fail("viewer cannot start model tools"))
        chat = Chat(tmp_path)
        await chat.start(user, sid, {"text": "查询未签发报告", "requestId": "lookup"})
        await chat.workers[sid]
        history = chat.channel(sid).read()
        assert [e["type"] for _, e in history] == ["start", "user", "text", "end"]
        assert "只读查询未找到" in history[2][1]["text"]
    asyncio.run(verify())


def test_model_catalog_never_exposes_credentials_in_nested_models(tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "profiles", lambda _: {
        "providers": [{"id": "p", "models": [{"modelId": "m", "apiKey": "secret", "headers": {"a": "secret"}}]}],
        "selected": {"provider": "p", "model": "m", "apiKey": "secret"}})
    assert "secret" not in json.dumps(providers.public(tmp_path))


def test_role_change_stops_running_turn_and_rechecks_queued_author(tmp_path, monkeypatch):
    from foundry.fsutil import write_json_atomic

    async def verify():
        a = Principal(tmp_path, "a", "analyst", actor="assistant")
        b = Principal(tmp_path, "b", "analyst", actor="assistant")
        task = TaskStore(tmp_path).create(title="权限变更")
        row = open_thread(a, task.id, shared=True)
        sid = row["sessionId"]
        started = asyncio.Event()
        cancelled = asyncio.Event()
        sent = []

        async def stream(self, channel, ctx, seat, path, saved, data, steering):
            sent.append(data["author"])
            started.set()
            try:
                await asyncio.sleep(4)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        monkeypatch.setattr(providers, "resolve", lambda *args: {"type": "test"})
        monkeypatch.setattr(Chat, "stream", stream)
        chat = Chat(tmp_path)
        await chat.start(a, sid, {"text": "正在进行", "requestId": "1"})
        await asyncio.wait_for(started.wait(), 3)
        assert (await chat.start(b, sid, {"text": "已经排队", "requestId": "2"}))["queued"]
        write_json_atomic(tmp_path / "members.json", {
            "a": {"role": "viewer", "organizations": []},
            "b": {"role": "analyst", "organizations": ["海口"]},
        })
        await asyncio.wait_for(chat.workers[sid], 3)
        assert cancelled.is_set() and sent == ["a"]
        assert Inbox(tmp_path, row).read()["current"] is None
    asyncio.run(verify())
