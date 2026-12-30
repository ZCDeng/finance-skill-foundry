"""Exchange declared files with the networkless script worker over a private Unix socket."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import select
import socket
import socketserver
import tempfile
import time

from foundry import runner

SOCKET = "/run/foundry-script/worker.sock"
MAX_HEADER = 16 * 1024**2
MAX_INPUT = 512 * 1024**2
FIELDS = ("status", "stdout", "stderr", "exit_code", "outputs", "environment")


def _send(conn, data, root, files):
    header = json.dumps(data, ensure_ascii=False, allow_nan=False).encode() + b"\n"
    if len(header) > MAX_HEADER:
        raise ValueError("脚本清单过大")
    conn.sendall(header)
    for item in files:
        fd = os.open(root / item["path"], os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as source:
            if item["size"] and conn.sendfile(source, count=item["size"]) != item["size"]:
                raise ValueError("脚本文件传输不完整")


def _header(stream):
    raw = stream.readline(MAX_HEADER + 1)
    if len(raw) > MAX_HEADER or not raw.endswith(b"\n"):
        raise ValueError("脚本工作进程响应不完整")
    header = json.loads(raw)
    if not isinstance(header, dict):
        raise ValueError("无效的脚本请求")
    return header


def _receive(stream, root, files, *, inputs=False):
    # Both ends create a fresh directory. Never unpack an archive or follow an
    # absolute path sent by the other end, even for a private worker.
    remaining = MAX_INPUT if inputs else runner.MAX_OUTPUT_BYTES
    if not isinstance(files, list) or (not inputs and len(files) > runner.MAX_OUTPUT_FILES):
        raise ValueError("脚本文件数量超限")
    for item in files:
        path = Path(item["path"])
        size = item["size"]
        if (not path.parts or path.is_absolute() or ".." in path.parts or str(path) != item["path"]
                or (inputs and (len(path.parts) < 2 or path.parts[0] not in {"inputs", "uploads"}))
                or type(size) is not int or not 0 <= size <= remaining):
            raise ValueError("脚本文件路径无效或大小超限")
        remaining -= size
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        digest = hashlib.sha256()
        with dest.open("xb") as out:
            while size:
                block = stream.read(min(size, 1024**2))
                if not block:
                    raise ValueError("脚本文件传输不完整")
                out.write(block)
                digest.update(block)
                size -= len(block)
        if digest.hexdigest() != item["sha256"]:
            raise ValueError("脚本文件校验失败")


def execute(address, result, workspace, output, timeout, cancel_check, context):
    files = [row for row in result["inputs"] if Path(row["path"]).parts[0] in {"inputs", "uploads"}]
    if sum(item["size"] for item in files) > MAX_INPUT:
        raise ValueError("本次脚本输入超过 512 MiB，请缩小数据范围")
    request = {"code": result["code"], "language": result["language"], "context": context,
               "timeout": timeout, "inputs": files}
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(30)
        conn.connect(address)
        _send(conn, request, workspace, files)
        deadline = time.monotonic() + timeout + 5
        while not select.select([conn], [], [], 0.1)[0]:
            if cancel_check and cancel_check():
                return {**result, "status": "cancelled"}
            if time.monotonic() >= deadline:
                return {**result, "status": "timeout", "stderr": "脚本工作进程等待超时"}
        with conn.makefile("rb") as stream:
            reply = _header(stream)
            _receive(stream, output, reply["outputs"])
            return {**result, **{key: reply[key] for key in FIELDS}}


class Handler(socketserver.StreamRequestHandler):
    timeout = 30

    def handle(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            (root / "inputs").mkdir()
            request = _header(self.rfile)
            _receive(self.rfile, root, request["inputs"], inputs=True)

            def disconnected():
                return bool(select.select([self.connection], [], [], 0)[0])

            if disconnected():
                return
            result = runner.run_script(root, request["code"], language=request["language"], timeout=request["timeout"],
                                       context=request["context"], cancel_check=disconnected)
            if not disconnected():
                _send(self.connection, {k: result[k] for k in FIELDS}, Path(result.get("workspace", root)), result["outputs"])


def serve():
    # Refuse to expose a socket until a real child has passed the kernel self-test.
    if os.getenv("FOUNDRY_SCRIPT_SOCKET") or runner.runner_capabilities()["backend"] != "linux-nsjail":
        raise SystemExit("脚本工作进程需要本机 Linux nsjail 隔离")
    with tempfile.TemporaryDirectory() as root:
        check = runner.run_script(Path(root), "print(42)", timeout=3)
        if check["status"] != "succeeded" or check["stdout"] != "42\n":
            raise SystemExit("脚本隔离自检失败 " + check["stderr"][:500])
    os.umask(0o077)
    Path(SOCKET).unlink(missing_ok=True)
    with socketserver.UnixStreamServer(SOCKET, Handler) as server:
        server.serve_forever()


if __name__ == "__main__":
    serve()
