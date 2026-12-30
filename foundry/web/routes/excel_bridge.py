"""Mount Office.js on the same HTTPS origin and identity as the Web application."""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from foundry.analysis_data import json_value
from foundry.context import resolve_context
from foundry.excel_bridge import ExcelBridgeApp, MAX_BODY_BYTES, STATIC_FILES
from foundry.locking import exclusive
from foundry.web.deps import Principal, principal
from .tasks import active

router = APIRouter()
assets = APIRouter()
ROOT = Path(__file__).resolve().parents[3] / "excel-addin"


@assets.get("/excel/{asset}")
def static(asset: str):
    if "/" + asset not in STATIC_FILES:
        raise HTTPException(404)
    if asset == "manifest.xml":
        origin = os.getenv("FOUNDRY_PUBLIC_ORIGIN", "").rstrip("/")
        if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", origin):
            raise HTTPException(503, "请配置加载项的 HTTPS 服务地址")
        source = (ROOT / asset).read_text().replace("https://foundry.invalid", origin)
        return Response(source, media_type="application/xml")
    return FileResponse(ROOT / asset)


def execute(user, tid, method, command, raw):
    task = active(user, tid, write=method == "POST")
    if command in ("apply-output", "ack-output"):
        user.require("manager")
    sid = "excel-" + sha256(f"{tid}/{user.id}".encode()).hexdigest()[:32]
    with exclusive(task.root / ".excel-session.lock"):
        if not any(row["session_id"] == sid for row in task.sessions()):
            task.record_session(sid, role="analysis")
    ctx = resolve_context(user.var, task_id=tid, session_id=sid)
    bridge = ExcelBridgeApp(var_root=user.var, token_authority=None)
    return json_value(bridge.execute(ctx, method, "/api/" + command, raw))


@router.api_route("/tasks/{task_id}/excel/{command}", methods=["GET", "POST"])
async def excel(task_id: str, command: str, request: Request, user: Principal = Depends(principal)):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BODY_BYTES:
            raise HTTPException(413, "工作簿请求超过上限")
        data.extend(chunk)
    return await run_in_threadpool(execute, user, task_id, request.method, command, bytes(data))
