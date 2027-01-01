"""ASGI entry point. Run with uvicorn foundry.web.app:app --host 127.0.0.1."""
from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse

from foundry.errors import FoundryError, WindowBusy
from .sessions import Sessions
from .maintenance import lifespan
from .deps import check_origin, open_session, protect
from .routes import (admin, admin_assistant, admin_explanation, agent, analysis, billing, blobs, bridge, guidance,
                     collaboration, collection, excel_bridge, files, finance,
                     integrations, legacy_period, passwords, period_results, render, reports, tasks, templates, workbooks)


def create_app(var: Path | None = None, *, accounts=None, local=None):
    server = FastAPI(title="FA Foundry", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                     dependencies=[Depends(check_origin)])
    server.state.root = Path(var or os.environ.get("FOUNDRY_VAR", "var")).resolve()
    server.state.sessions = Sessions(server.state.root)
    server.state.chats = {}
    server.state.changes = collaboration.Changes()
    server.state.accounts = accounts if accounts is not None else json.loads(os.getenv("FOUNDRY_ACCOUNTS") or "{}")
    server.state.local = local if local is not None else os.getenv("FOUNDRY_LOCAL", "1") == "1"

    @server.middleware("http")
    async def private(request, call_next):
        response = await call_next(request)
        if request.method in ("POST", "PUT", "DELETE") and response.status_code < 300:
            user = getattr(request.state, "principal", None)
            tid = getattr(request.state, "changed_task", None)
            if not tid and "/tasks/" in request.url.path:
                tid = request.path_params.get("task_id") or request.path_params.get("task")
            if tid and user:
                command = request.path_params.get("command")
                board = (getattr(request.state, "board_changed", False) or request.url.path.endswith("/cards")
                         or command == "dashboard-save")
                if not ("/finance/" in request.url.path and command in finance.NO_TASK_REFRESH):
                    await server.state.changes.changed(user, tid, "board" if board else "refresh")
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @server.exception_handler(FoundryError)
    async def refusal(request, exc):
        message = str(exc).replace(str(server.state.root), "[工作空间]")
        code = 409 if isinstance(exc, WindowBusy) or "FINANCE_BASIS_UNCONFIRMED" in message else 422
        return JSONResponse({"detail": getattr(exc, "detail", message)}, status_code=code)

    @server.get("/api/health")
    def health():
        return {"ok": True}

    server.add_api_route("/api/session", open_session, methods=["GET"])

    from .routes import scoped
    server.include_router(scoped.router, prefix="/api", dependencies=[Depends(protect)])

    @server.delete("/api/session", dependencies=[Depends(protect)])
    def logout(request: Request, response: Response):
        server.state.sessions.pop(request.cookies["foundry_session"], None)
        response.delete_cookie("foundry_session", path="/api")
        return {"ok": True}

    server.include_router(passwords.public)
    admin.oidc(server)
    server.include_router(excel_bridge.assets)
    server.include_router(integrations.machine_router, prefix="/api")
    for module in (passwords, admin, admin_assistant, admin_explanation, guidance, tasks, files, analysis, finance,
                   billing, render, reports, blobs, excel_bridge,
                   period_results, templates, collaboration, collection, integrations, legacy_period, workbooks, agent, bridge):
        server.include_router(module.router, prefix="/api", dependencies=[Depends(protect)])
    return server


app = create_app()
