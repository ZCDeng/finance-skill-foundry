"""Workspace-scoped immutable objects. Filesystem by default, optional HTTPS object gateway."""
from __future__ import annotations

import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlsplit

from foundry.errors import FoundryError


def enabled(var_root: Path) -> bool:
    return bool(os.environ.get("FOUNDRY_BLOB_ROOT") or os.environ.get("FOUNDRY_BLOB_URL")
                or (Path(var_root) / "period_results").is_dir())


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_key(key: str) -> str:
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key):
        raise FoundryError("invalid object digest")
    return key


class BlobStore:
    def __init__(self, var_root: Path):
        var = Path(var_root).resolve()
        self.scope = hashlib.sha256(str(var).encode()).hexdigest()
        configured = os.environ.get("FOUNDRY_BLOB_ROOT")
        self.root = Path(configured).resolve() / self.scope if configured else var / "objects"
        self.cache = var / ".object-cache"
        self.endpoint = urlsplit(os.environ.get("FOUNDRY_BLOB_URL", ""))
        if self.endpoint.geturl() and (self.endpoint.scheme != "https" or not self.endpoint.hostname
                or self.endpoint.username or self.endpoint.query or self.endpoint.fragment):
            raise FoundryError("FOUNDRY_BLOB_URL must be an HTTPS object gateway without credentials or query")

    @staticmethod
    def _publish(source, dest, key):
        dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as output:
            temp = Path(output.name)
            try:
                shutil.copyfileobj(source, output, length=1024**2)
                output.close()
                if digest(temp) != key:
                    raise FoundryError("object digest mismatch")
                temp.chmod(0o400)
                os.replace(temp, dest)
            finally:
                temp.unlink(missing_ok=True)

    def _remote(self, method, key, path=None):
        url = self.endpoint
        connection = http.client.HTTPSConnection(url.hostname, url.port, timeout=30)
        headers = {}
        token = os.environ.get("FOUNDRY_BLOB_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        target = f"{url.path.rstrip('/')}/{self.scope}/{key}"
        try:
            if method == "PUT":
                headers.update({"If-None-Match": "*", "Content-Length": str(path.stat().st_size)})
                with path.open("rb") as stream:
                    connection.request(method, target, body=stream, headers=headers)
            else:
                connection.request(method, target, headers=headers)
            response = connection.getresponse()
            if method == "PUT" and response.status == 412:
                return
            if response.status not in (200, 201, 204):
                raise FoundryError(f"object gateway {method} returned HTTP {response.status}")
            if method == "GET":
                self._publish(response, path, key)
        finally:
            connection.close()

    def put(self, path: Path, expected: str | None = None) -> str:
        key = digest(path)
        if expected is not None and key != expected:
            raise FoundryError("source digest mismatch")
        if self.endpoint.hostname:
            self._remote("PUT", key, path)
        else:
            target = self.root / key[:2] / key
            if not target.exists():
                with path.open("rb") as stream:
                    self._publish(stream, target, key)
            elif target.is_symlink() or digest(target) != key:
                raise FoundryError("stored object digest mismatch")
        return key

    def read_only(self, key: str) -> Path:
        target = self.cache / check_key(key)
        if target.is_symlink():
            raise FoundryError("object cache cannot be a symlink")
        if not target.exists() or digest(target) != key:
            if self.endpoint.hostname:
                self._remote("GET", key, target)
            else:
                with (self.root / key[:2] / key).open("rb") as stream:
                    self._publish(stream, target, key)
        target.chmod(0o400)
        return target
