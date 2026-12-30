"""Short-lived signed URLs for the same workspace/user-scoped handles as /files."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import secrets
import shutil
import time
from urllib.parse import urlencode
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from foundry.blobstore import BlobStore
from foundry.import_schema import check_sensitive_headers
from foundry.web.deps import Principal, principal
from foundry.web.routes.files import MAX_BYTES, folder, resolve_file

router = APIRouter()
_LOCAL_KEY = secrets.token_bytes(32)


def _signature(user, method, name, expires):
    configured = os.environ.get("FOUNDRY_TRANSFER_KEY")
    if configured and len(configured.encode()) < 32:
        raise HTTPException(503, "文件签名密钥长度不足")
    key = configured.encode() if configured else _LOCAL_KEY
    payload = json.dumps(["transfer-v1", user.workspace_id, user.id, method, name, expires]).encode()
    return hmac.digest(key, payload, hashlib.sha256).hex()


def _check(user, method, name, expires, signature):
    if expires <= time.time() or not hmac.compare_digest(
        _signature(user, method, name, expires).encode(), signature.encode()
    ):
        raise HTTPException(403, "文件签名无效或已过期")


@router.post("/blobs/presign")
def presign(method: str, name: str, user: Principal = Depends(principal)):
    if method == "PUT":
        user.require("manager", "analyst")
        if (not name or name.startswith(".") or "/" in name or "\\" in name or len(name.encode()) > 240
                or any(ord(c) < 32 for c in name)):
            raise HTTPException(422, "文件名无效")
    elif method == "GET":
        resolve_file(user, name, "downloads")
    else:
        raise HTTPException(422, "仅允许 PUT 或 GET")
    expires = int(time.time()) + 300
    params = {"name": name, "expires": expires, "signature": _signature(user, method, name, expires)}
    return {"method": method, "url": "/api/blobs/transfer?" + urlencode(params), "expires": expires}


@router.put("/blobs/transfer")
async def upload(request: Request, name: str, expires: int, signature: str, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    _check(user, "PUT", name, expires, signature)
    handle = uuid4().hex
    path = folder(user, "uploads") / handle / name
    path.parent.mkdir(mode=0o700, parents=True)
    try:
        with path.open("xb") as stream:
            async for part in request.stream():
                if stream.tell() + len(part) > MAX_BYTES:
                    raise HTTPException(413, "文件过大，请按城市公司分开上传")
                await asyncio.to_thread(stream.write, part)
            if not stream.tell():
                raise HTTPException(422, "文件为空")
        await asyncio.to_thread(check_sensitive_headers, path)
        digest = await asyncio.to_thread(BlobStore(user.var).put, path)
        return {"path": handle, "name": name, "sha256": digest}
    except BaseException:
        shutil.rmtree(path.parent, ignore_errors=True)
        raise


@router.get("/blobs/transfer")
def download(name: str, expires: int, signature: str, user: Principal = Depends(principal)):
    _check(user, "GET", name, expires, signature)
    path = resolve_file(user, name, "downloads")
    store = BlobStore(user.var)
    return FileResponse(store.read_only(store.put(path)), filename=path.name, media_type="application/octet-stream",
                        headers={"Cache-Control": "private, no-store"})
