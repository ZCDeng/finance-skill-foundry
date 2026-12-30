"""Expose opaque user-scoped handles only. Downloads are never browser-supplied paths."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import FileResponse

from foundry.web.deps import Principal, principal

router = APIRouter()
MAX_BYTES = 4 * 1024**3


def folder(user: Principal, kind: str) -> Path:
    return user.var / "transfers" / user.id / kind


def resolve_file(user: Principal, handle: str, kind="uploads") -> Path:
    if not isinstance(handle, str) or not re.fullmatch("[a-f0-9]{32}", handle):
        raise HTTPException(404, "文件不存在")
    directory = folder(user, kind) / handle
    files = list(directory.glob("*"))
    if len(files) != 1 or not files[0].is_file() or files[0].resolve() != files[0]:
        raise HTTPException(404, "文件不存在")
    return files[0]


def download(user: Principal, source: Path, name: str | None = None):
    source = Path(source)
    if not source.is_file() or not source.resolve().is_relative_to(user.var.resolve()):
        raise HTTPException(404, "没有可下载的文件")
    handle = uuid4().hex
    dest = folder(user, "downloads") / handle / (Path(name).name if name else source.name)
    dest.parent.mkdir(mode=0o700, parents=True)
    shutil.copyfile(source, dest)
    return {"path": handle, "filename": dest.name, "opened": handle}


@router.post("/files")
def upload(file: UploadFile, user: Principal = Depends(principal)):
    user.require("manager", "analyst")
    name = Path((file.filename or "").replace("\\", "/")).name
    if not name or name.startswith(".") or len(name.encode()) > 240 or any(ord(c) < 32 for c in name):
        raise HTTPException(422, "文件名无效")
    handle = uuid4().hex
    dest = folder(user, "uploads") / handle / name
    dest.parent.mkdir(mode=0o700, parents=True)
    try:
        with dest.open("xb") as stream:
            while chunk := file.file.read(1024**2):
                if stream.tell() + len(chunk) > MAX_BYTES:
                    raise HTTPException(413, "文件过大，请按城市公司分开上传")
                stream.write(chunk)
        if not dest.stat().st_size:
            raise HTTPException(422, "文件为空")
        from foundry.import_schema import check_sensitive_headers
        check_sensitive_headers(dest)
        return {"path": handle, "name": name}
    except Exception:
        shutil.rmtree(dest.parent, ignore_errors=True)
        raise


@router.get("/files")
def fetch(path: str, user: Principal = Depends(principal)):
    source = resolve_file(user, path, "downloads")
    return FileResponse(source, media_type="application/octet-stream",
                        filename=source.name)
