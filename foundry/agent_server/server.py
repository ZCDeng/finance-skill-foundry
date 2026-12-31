"""One authenticated loopback service per desktop process."""

from __future__ import annotations

import argparse
import asyncio
from functools import partial
import json
import os
from pathlib import Path
import secrets
from uuid import uuid4

from aiohttp import web

from foundry.context import resolve_context
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.task import TaskStore
from . import scenes
from .protocol import PublicReply, answer_input, encode_event

SEATS = {"analysis": "analysis", "period": "period", "followup": "f3", "author": "author"}


def provider_identity(config) -> str:
    base = (config.get("baseUrl") or "").strip().rstrip("/")
    return f"{config.get('providerId') or ''}:{config.get('type') or ''}:{base}"


def search_client(config):
    """Search is opt-in. Never forward the chat credential, files or history."""
    from urllib.parse import urlsplit

    url, key = config.get("searchUrl"), config.get("searchKey")
    if not url or not key:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.query or parts.fragment:
        raise ValueError("Invalid search URL")

    async def search(queries):
        import httpx
        async with httpx.AsyncClient(follow_redirects=False, timeout=10, trust_env=False) as client:
            async with client.stream("POST", url, headers={"Authorization": f"Bearer {key}"},
                                     json={"queries": queries}) as result:
                result.raise_for_status()
                raw = bytearray()
                async for chunk in result.aiter_bytes():
                    if len(raw) + len(chunk) > 48_000:
                        raise ValueError("Search response too large")
                    raw.extend(chunk)
                return json.loads(raw)

    return search


def build_agent(root, session, seat, workspace, config, steering, state, slots=None, publish=None,
                purpose="default", fallback=None):
    from foundry.tool_contracts import tools_for_seat
    from .agent import create_agent
    from .dispatcher import build_tools
    from .models import build_model
    from .model_runtime import ModelRouting, install_meter
    from .subagents import agent_delegate
    from .token_counter import install_token_counter
    from .tool_groups import ToolPages, full_roster, roster_mode

    if fallback and (fallback.get("providerId"), fallback.get("modelId")) == (
            config.get("providerId"), config.get("modelId")):
        fallback = None

    def make_model(route, role):
        model = install_token_counter(build_model(route))
        model.foundry_provider = provider_identity(route)
        return install_meter(model, root, route, role, failover=bool(fallback))

    routing = [ModelRouting(partial(make_model, fallback) if fallback else None)]
    mode = roster_mode(seat, config["contextWindow"])
    delegate = agent_delegate(var_root=root, model_factory=partial(make_model, config, "child"),
                              publish=publish, middlewares=routing)
    tools = build_tools(var_root=root, session_id=session, seat=seat, workspace=workspace,
                        delegate=slots.wrap(delegate) if slots else delegate, search=search_client(config))
    model = make_model(config, purpose)
    pages = None
    roster = list(tools)
    preferred = scenes.selected_tools(scenes.active_context.get()) if seat == "analysis" else ()
    if mode == "grouped" or preferred:
        stages = {item["name"]: item["stage"] for item in tools_for_seat(seat)}
        pages = ToolPages(tools, stages, model)
        tools = pages.initial(preferred, model)
    elif mode == "full":
        tools = full_roster(tools, model)
    agent = create_agent(model=model, tools=tools, seat=seat, session_id=session,
                         var_root=root, steering=steering, state=state, middlewares=routing)
    if pages:
        from agentscope.permission import PermissionBehavior, PermissionRule
        pages.toolkit = agent.toolkit
        for tool in roster:
            if tool.name not in agent.state.permission_context.allow_rules:
                agent._engine.add_rule(PermissionRule(tool_name=tool.name, rule_content=None,
                                       source="foundry-seat", behavior=PermissionBehavior.ALLOW))
    return agent


def workspace_for(root, task_id):
    path = root.resolve().parent / "workspace" / task_id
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
                        workspace_path=workspace_for(root, task.id), web_snapshot_ids=data.get("_web_snapshot_ids"))
    return {"sessionId": sid, "seat": SEATS[data["role"]]}


def resume_analysis(root, task_id, active):
    """Resolve the latest root only. Never widen child or in-flight snapshots."""
    from foundry.analysis import AnalysisStore
    task = TaskStore(root).get(task_id)
    if task.lifecycle_status() != "active":
        raise FoundryError("Inactive task")
    row = next((row for row in reversed(task.sessions()) if row["role"] == "analysis"
                and not row.get("parent_session_id")), None)
    if row is None:
        return register(root, {"taskId": task.id, "role": "analysis"})
    sid = row["session_id"]
    if sid not in active:
        visible = [item["id"] for item in AnalysisStore(task).published_datasets()]
        if set(visible) != set(row.get("snapshot_ids", [])):
            task.update_session_context(sid, snapshot_ids=visible)
    return {"sessionId": sid, "seat": "analysis"}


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
    db = ctx.task.store.db
    saved = (db.get(ctx.task.id, "conversations", sid) if db
             else json.loads(path.read_text()) if path.exists() else None)
    saved = saved or {"events": [], "pending": []}
    return ctx, SEATS[row["role"]], path, saved


def text_input(data):
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise web.HTTPBadRequest(text="请输入消息")
    return text


def _next_turn_index(events) -> int:
    turns = 0
    open_turn = False
    for event in events:
        kind = event.get("type")
        if kind in ("start", "end", "child"):
            continue
        if not open_turn or kind in ("user", "answer"):
            turns += 1
            open_turn = True
    return turns


class Conversations:
    def __init__(self, root):
        self.root = root
        self.active = {}
        self.endpoints = {}
        self.listeners = {}
        self.opening = asyncio.Lock()

    async def children(self, request):
        sid = request.query.get("sessionId")
        if not sid:
            raise web.HTTPBadRequest(text="缺少会话")
        ctx, *_ = await asyncio.to_thread(load_session, self.root, sid)
        if request.query.get("taskId", ctx.task_id) != ctx.task_id:
            raise web.HTTPNotFound()
        key = (ctx.task_id, sid)
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream",
                                               "Cache-Control": "no-store"})
        await response.prepare(request)
        queue = asyncio.Queue(maxsize=256)
        self.listeners.setdefault(key, set()).add(queue)
        try:
            while True:
                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=15)
                except asyncio.TimeoutError:
                    frame = b": keepalive\n\n"
                await response.write(frame)
        except ConnectionResetError:
            return response
        finally:
            self.listeners[key].discard(queue)
            if not self.listeners[key]:
                del self.listeners[key]

    async def publish(self, child, event, *, turn=None):
        record = {"type": "child", "sessionId": child.session_id, "event": event}
        if turn is not None:
            record["turn"] = turn
        parent = child.parent_session_id
        frame = encode_event({"parent": parent, "record": record})
        ctx = await asyncio.to_thread(resolve_context, self.root, session_id=parent)
        for queue in self.listeners.get((ctx.task_id, parent), ()):
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(frame)
        def append():
            directory = ctx.task.root / "conversations"
            if directory.is_dir() and not directory.is_symlink():
                with (directory / f"{parent}.children").open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        await asyncio.to_thread(append)

    async def limits(self, config):
        from .endpoint_preflight import Endpoint, preflight, COMPATIBLE
        from .subagents import InferenceSlots
        if config.get("type") not in COMPATIBLE | {"ollama"}:
            return None
        endpoint = Endpoint.from_config(config)
        if not endpoint.local:
            return None
        slots = 1 if endpoint.kind == "ollama" else None
        try:
            capabilities = await preflight(config)
        except RuntimeError:
            # Chat-only servers may have no discovery API.
            pass
        else:
            if capabilities["contextWindow"]:
                config["contextWindow"] = min(config["contextWindow"], capabilities["contextWindow"])
            slots = capabilities["totalSlots"] or slots
        if slots:
            return self.endpoints.setdefault(endpoint.base_url, InferenceSlots(slots))
        return self.endpoints.get(endpoint.base_url)

    async def create(self, request):
        return web.json_response(await asyncio.to_thread(register, self.root, await request.json()))

    async def resume(self, request):
        task = (await request.json())["taskId"]
        async with self.opening:
            result = await asyncio.to_thread(resume_analysis, self.root, task, set(self.active))
        return web.json_response(result)

    async def history(self, request):
        sid = request.match_info["sid"]
        ctx, seat, path, saved = await asyncio.to_thread(load_session, self.root, sid)
        children = path.with_suffix(".children")
        if children.is_file():
            for line in (await asyncio.to_thread(children.read_text)).splitlines():
                try:
                    saved["events"].append(json.loads(line))
                except json.JSONDecodeError:
                    continue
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
        # Only the authenticated Web queue creates a validated context.
        data.pop("finance_context", None)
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
        bound = scenes.suggest(data.get("finance_context"), data.get("text")) if seat == "analysis" else None
        token = scenes.active_context.set(bound)
        try:
            return await self._stream(response, ctx, seat, path, saved, data, steering, bound)
        finally:
            scenes.active_context.reset(token)

    async def _stream(self, response, ctx, seat, path, saved, data, steering, bound):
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
            if data.get("author") and event["type"] in {"user", "answer"}:
                event = {**event, "author": data["author"], "requestId": data.get("requestId")}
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
        acquired = None
        agent = None
        try:
            await send(encode_event({"type": "start"}))
            config = data["model"]
            from agentscope.message import UserMsg
            from agentscope.state import AgentState

            state = AgentState.model_validate(saved["state"]) if saved.get("state") else None
            if state and state.session_id != ctx.session_id:
                raise FoundryError("Invalid session state")
            slots = await self.limits(config)
            if slots:
                await slots.enter()
                acquired = slots
            publish = partial(self.publish, turn=_next_turn_index(saved["events"]))
            agent = await asyncio.to_thread(build_agent, self.root, ctx.session_id, seat,
                                            workspace_for(self.root, ctx.task_id), config, steering, state, slots, publish,
                                            data.get("purpose", "default"), data.get("fallback"))
            agent.state.session_id = ctx.session_id
            if bound:
                prepared = await scenes.prepare(bound)
                agent.turn_guidance = scenes.prompt(bound, prepared)
                # Retain only method identity and provenance, no second copy of
                # evidence, raw file handles or the private binding.
                agent.state.middle_context.setdefault("finance", {})["last_method"] = {
                    "scene": prepared["scene"],
                    "methods": {m["name"]: m["sha256"] for m in prepared["methods"]},
                    "resources": prepared["resources"],
                }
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
            quota = getattr(getattr(agent, "model", None), "foundry_quota_error", None)
            try:
                await emit({"type": "error", "code": "QuotaError" if quota else type(exc).__name__,
                            "message": quota or "回复未完成，请检查模型配置与任务状态"})
            except ConnectionError:
                pass
        finally:
            if acquired:
                await acquired.leave()
            if path.parent.is_dir():
                if ctx.task.store.db:
                    await asyncio.to_thread(ctx.task.store.db.put, ctx.task.id, "conversations", ctx.session_id, saved)
                await asyncio.to_thread(write_json_atomic, path, saved)
        try:
            await send(encode_event({"type": "end", "pending": len(saved["pending"])}))
        except ConnectionError:
            pass


def create_app(root: Path, token: str):
    @web.middleware
    async def guard(request, handler):
        supplied = request.headers.get("Authorization", "")
        # Browser traffic uses ASGI session + CSRF. Keep the local broker authenticated
        # even for a same-origin client; never grant an opaque or cross-origin request.
        origin = request.headers.get("Origin")
        if ((origin is not None and origin != f"{request.scheme}://{request.host}") or not secrets.compare_digest(
                supplied.encode(), f"Bearer {token}".encode())):
            raise web.HTTPUnauthorized()
        try:
            return await handler(request)
        except (KeyError, ValueError, TypeError, FoundryError):
            raise web.HTTPBadRequest(text="请核对任务、会话与输入参数") from None

    async def probe(request):
        from .endpoint_preflight import preflight
        try:
            return web.json_response(await preflight(await request.json()))
        except RuntimeError:
            raise web.HTTPBadGateway(text="无法连接模型服务") from None

    async def health(request):
        return web.json_response({"ok": True, "protocol": 1})

    app = web.Application(middlewares=[guard])
    sessions = Conversations(root.resolve())
    base = "/api/sessions/{sid:[a-zA-Z0-9_-]+}"
    app.add_routes([web.get("/api/health", health),
                    web.get("/api/children", sessions.children),
                    web.post("/api/preflight", probe),
                    web.post("/api/sessions", sessions.create),
                    web.post("/api/resume", sessions.resume),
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


def legacy_routes(data):
    """Decode the old profile supplied on the private parent pipe, never environment keys."""
    import yaml

    settings = yaml.safe_load(data["settings"]) or {}
    credentials = yaml.safe_load(data["credentials"]) or {}
    refs = credentials.get("refs", credentials)
    selected = settings.get("agent-default-model", {})
    providers = dict(settings.get("llm-pi-ai", {}).get("providers", {}))
    if selected.get("provider") == "deepseek-official" or settings.get("llm-deepseek"):
        providers["deepseek-official"] = settings.get("llm-deepseek", {})
    defaults = {
        "deepseek-official": ("deepseek", "", "DEEPSEEK_API_KEY"),
        "kimi-coding": ("anthropic", "https://api.kimi.com/coding", "KIMI_API_KEY"),
        "minimax-cn": ("minimax", "https://api.minimaxi.com/anthropic", "MINIMAX_API_KEY"),
        "openai": ("openai", "", "OPENAI_API_KEY"),
        "anthropic": ("anthropic", "", "ANTHROPIC_API_KEY"),
        "google": ("gemini", "", "GEMINI_API_KEY"),
    }
    result = {"providers": []}
    for name, spec in providers.items():
        kind, url, key = defaults.get(name, ("openai_compatible", "", ""))
        url = spec.get("baseUrl") or url
        models = {m["id"]: m for m in spec.get("models", []) if m.get("id")}
        if selected.get("provider") == name and selected.get("model"):
            models.setdefault(selected["model"], {})
            result["selected"] = {"provider": name, "model": selected["model"]}
        if not models or (kind == "openai_compatible" and not url):
            raise ValueError("Missing provider endpoint or model")
        ref = spec.get("apiKeyEnv", key)
        result["providers"].append({
            "id": name, "label": spec.get("name") or name, "type": kind, "baseUrl": url,
            "authMode": "api_key" if ref or spec.get("apiKey") else "none",
            "apiKey": refs.get(ref) or spec.get("apiKey") or "",
            "headers": spec.get("headers", {}), "compat": {},
            "models": [{"modelId": mid, "label": m.get("name") or mid,
                        "contextWindow": m.get("contextWindow") or 65536,
                        "supportsThinking": bool(m.get("reasoning", True))}
                       for mid, m in models.items()],
        })
    return result


def main(argv):
    parser = argparse.ArgumentParser(prog="foundry agent-serve")
    parser.add_argument("--var", required=True)
    parser.add_argument("--host", choices=["127.0.0.1"], default="127.0.0.1")
    parser.add_argument("--port", type=int, choices=[0], default=0)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--provider-operation", choices=["import"])
    args = parser.parse_args(argv)
    if args.provider_operation:
        try:
            import sys
            print(json.dumps(legacy_routes(json.load(sys.stdin)), ensure_ascii=False))
            return 0
        except Exception:
            return 1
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
