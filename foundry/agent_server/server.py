"""One authenticated loopback service per desktop process."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

from aiohttp import web

from foundry.context import resolve_context
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.task import TaskStore
from .protocol import PublicReply, answer_input, encode_event

SEATS = {"analysis": "analysis", "period": "period", "followup": "f3", "author": "author"}


def build_agent(root, session, seat, workspace, config, steering, state):
    from agentscope.credential import OpenAICredential
    from agentscope.model import OpenAIChatModel
    from .agent import create_agent
    from .dispatcher import build_tools
    from .token_counter import install_token_counter

    url = config["baseUrl"]
    if urlsplit(url).hostname != "127.0.0.1":
        raise ValueError("Expected a loopback model")
    from .subagents import agent_delegate

    def make_model():
        model = OpenAIChatModel(OpenAICredential(api_key="local", base_url=url),
                                config["modelId"], context_size=config.get("contextWindow", 128000))
        return install_token_counter(model)

    tools = build_tools(var_root=root, session_id=session, seat=seat, workspace=workspace,
                        delegate=agent_delegate(var_root=root, model_factory=make_model))
    return create_agent(model=make_model(), tools=tools, seat=seat, session_id=session,
                        var_root=root, steering=steering, state=state)


def workspace_for(root, task_id):
    path = root.parent / "workspace" / task_id
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.resolve() != path:
        raise FoundryError("Workspace cannot be a symlink")
    return path


def register(root, data):
    task = TaskStore(root).get(data["taskId"])
    if task.lifecycle_status() != "active" or data["role"] not in SEATS:
        raise FoundryError("Invalid task or seat")
    sid = uuid4().hex
    task.record_session(sid, role=data["role"], window_id=data.get("windowId"),
                        workspace_path=workspace_for(root, task.id))
    return {"sessionId": sid, "seat": SEATS[data["role"]]}


def load_session(root, sid):
    ctx = resolve_context(root, session_id=sid)
    row = next(row for row in ctx.task.sessions() if row["session_id"] == sid)
    if row.get("parent_session_id") or ctx.task.lifecycle_status() != "active":
        raise FoundryError("Not an active desktop session")
    directory = ctx.task.root / "conversations"
    directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink():
        raise FoundryError("Invalid session directory")
    path = directory / f"{sid}.json"
    saved = json.loads(path.read_text()) if path.exists() else {"events": [], "pending": []}
    return ctx, SEATS[row["role"]], path, saved


def text_input(data):
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="请输入消息")
    return text


class Conversations:
    def __init__(self, root):
        self.root = root
        self.active = {}

    async def create(self, request):
        return web.json_response(await asyncio.to_thread(register, self.root, await request.json()))

    async def history(self, request):
        sid = request.match_info["sid"]
        ctx, seat, _, saved = await asyncio.to_thread(load_session, self.root, sid)
        from foundry.tool_contracts import finance_shortcuts
        return web.json_response({"sessionId": sid, "seat": seat, "taskId": ctx.task_id,
                                  "shortcuts": finance_shortcuts(),
                                  "events": saved["events"], "running": sid in self.active,
                                  "pending": len(saved["pending"])})

    async def control(self, request):
        sid = request.match_info["sid"]
        if sid not in self.active:
            raise web.HTTPConflict(text="当前没有正在进行的回复")
        task, steering = self.active[sid]
        if request.match_info["action"] == "stop":
            task.cancel()
        else:
            text = text_input(await request.json())
            if task.done() or sid not in self.active or self.active[sid][0] is not task:
                raise web.HTTPConflict(text="本轮回复已经完成")
            steering.append(text)
        return web.json_response({"ok": True})

    async def turn(self, request):
        sid = request.match_info["sid"]
        data = await request.json()
        answering = request.match_info["action"] == "answer"
        if not answering:
            text_input(data)
        if sid in self.active:
            raise web.HTTPConflict(text="本轮回复尚未完成")
        steering = []
        self.active[sid] = asyncio.current_task(), steering
        try:
            ctx, seat, path, saved = await asyncio.to_thread(load_session, self.root, sid)
            if bool(saved["pending"]) != answering:
                raise web.HTTPConflict(text="请先核对待回答的问题")
            if answering and len(data["answers"]) != len(saved["pending"]):
                raise web.HTTPBadRequest(text="回答数量不匹配")
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                                   "Cache-Control": "no-store"})
            await response.prepare(request)
            await self.stream(response, ctx, seat, path, saved, data, steering)
            return response
        finally:
            self.active.pop(sid, None)

    async def stream(self, response, ctx, seat, path, saved, data, steering):
        disconnected = False

        async def send(frame):
            nonlocal disconnected
            if disconnected:
                return
            try:
                await response.write(frame)
            except ConnectionError:
                disconnected = True
                raise

        async def emit(event):
            frame = encode_event(event)
            saved["events"].append(event)
            await send(frame)

        def abort_state(current_agent):
            if current_agent is not None:
                from agentscope.agent import Agent

                list(Agent.interrupt_reply(current_agent.state, getattr(current_agent, "name", seat)))
                saved["pending"] = []
                saved["state"] = current_agent.state.model_dump(mode="json")

        reply = PublicReply()
        agent = None
        try:
            await send(encode_event({"type": "start"}))
            config = data["model"]
            from agentscope.message import UserMsg
            from agentscope.state import AgentState

            state = AgentState.model_validate(saved["state"]) if saved.get("state") else None
            if state and state.session_id != ctx.session_id:
                raise FoundryError("Invalid session state")
            agent = await asyncio.to_thread(build_agent, self.root, ctx.session_id, seat,
                                            workspace_for(self.root, ctx.task_id), config, steering, state)
            agent.state.session_id = ctx.session_id
            if saved["pending"]:
                trigger = answer_input(saved["pending"], data["answers"])
                await emit({"type": "answer", "answers": data["answers"]})
            else:
                trigger = UserMsg("user", data["text"])
                await emit({"type": "user", "text": data["text"]})
            async for item in agent.reply_stream(trigger, yield_final_msg=True):
                for event in reply.events(item):
                    await emit(event)
            saved["pending"] = reply.pending
            saved["state"] = agent.state.model_dump(mode="json")
        except (asyncio.CancelledError, ConnectionError):
            abort_state(agent)
            try:
                await emit({"type": "stopped"})
            except ConnectionError:
                pass
        except Exception as exc:
            abort_state(agent)
            # Provider exceptions may contain a request including credentials.
            try:
                await emit({"type": "error", "code": type(exc).__name__,
                            "message": "回复未完成，请检查模型配置与任务状态"})
            except ConnectionError:
                pass
        finally:
            if path.parent.is_dir():
                await asyncio.to_thread(write_json_atomic, path, saved)
        try:
            await send(encode_event({"type": "end", "pending": len(saved["pending"])}))
        except ConnectionError:
            pass


def create_app(root: Path, token: str):
    @web.middleware
    async def guard(request, handler):
        supplied = request.headers.get("Authorization", "")
        if "Origin" in request.headers or not secrets.compare_digest(
                supplied.encode(), f"Bearer {token}".encode()):
            raise web.HTTPUnauthorized()
        try:
            return await handler(request)
        except (KeyError, ValueError, TypeError, FoundryError):
            raise web.HTTPBadRequest(text="请核对任务、会话与输入参数") from None

    async def health(request):
        return web.json_response({"ok": True, "protocol": 1})

    app = web.Application(middlewares=[guard])
    sessions = Conversations(root.resolve())
    base = "/api/sessions/{sid:[a-zA-Z0-9_-]+}"
    app.add_routes([web.get("/api/health", health),
                    web.post("/api/sessions", sessions.create),
                    web.get(base, sessions.history),
                    web.post(base + "/{action:turn|answer}", sessions.turn),
                    web.post(base + "/{action:steer|stop}", sessions.control)])
    return app


async def serve(args):
    token = secrets.token_urlsafe(32)
    runner = web.AppRunner(create_app(Path(args.var), token), access_log=None,
                           handle_signals=True, shutdown_timeout=3)
    await runner.setup()
    try:
        site = web.TCPSite(runner, args.host, args.port)
        await site.start()
        print(json.dumps({"port": runner.addresses[0][1], "token": token}), flush=True)
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


def main(argv):
    parser = argparse.ArgumentParser(prog="foundry agent-serve")
    parser.add_argument("--var", required=True)
    parser.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    parser.add_argument("--port", type=int, choices=[0], default=0)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)
    os.umask(0o077)
    from .token_counter import configure_offline
    configure_offline()
    if args.self_test:
        from .agent import create_agent
        from .dispatcher import build_tools
        print(json.dumps({"ok": callable(create_agent) and callable(build_tools)}))
        return 0
    try:
        asyncio.run(serve(args))
    except (KeyboardInterrupt, SystemExit):
        pass
    return 0
