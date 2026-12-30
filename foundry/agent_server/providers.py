"""Server-managed model profiles. No credentials or destination overrides from chat."""
from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import socket
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from foundry.errors import FoundryError
from foundry.fsutil import write_text_atomic
from .endpoint_preflight import Endpoint


def validate_destination(url: str, allow=()):
    parsed = urlsplit(url)
    host = parsed.hostname
    if (not host or parsed.scheme not in {"https", "http"} or parsed.username is not None
            or parsed.query or parsed.fragment or "\\" in url):
        raise FoundryError("模型地址格式无效")
    if host in allow:
        return
    try:
        addresses = {ipaddress.ip_address(entry[4][0]) for entry in socket.getaddrinfo(host, parsed.port)}
    except (OSError, ValueError) as exc:
        raise FoundryError("无法解析模型地址") from exc
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise FoundryError("模型地址属于受限网络")
    if parsed.scheme != "https":
        raise FoundryError("远程模型需要 HTTPS")


def _cipher():
    key = os.environ.get("FOUNDRY_PROFILE_KEY")
    if not key:
        raise FoundryError("未配置模型密钥存储")
    return Fernet(key.encode())


def install(var: Path, catalogue: dict):
    """Provision via the operator console, with the key mounted separately."""
    encoded = _cipher().encrypt(json.dumps(catalogue, allow_nan=False).encode())
    var.mkdir(mode=0o700, exist_ok=True, parents=True)
    write_text_atomic(var / "profiles.enc", encoded.decode())


def profiles(var):
    source = var / "profiles.enc"
    if not source.exists():
        return {"providers": []}
    try:
        return json.loads(_cipher().decrypt(source.read_bytes()))
    except InvalidToken as exc:
        raise FoundryError("模型密钥存储无法打开") from exc


def public(var):
    catalogue = profiles(var)
    allowed = {"id", "label", "type", "authMode", "compat", "baseUrl"}
    model_fields = {"modelId", "label", "contextWindow", "reasoningEffort", "supportsThinking"}
    result = []
    for profile in catalogue["providers"]:
        row = {key: profile[key] for key in allowed if key in profile}
        models = [{key: item[key] for key in model_fields if key in item} for item in profile["models"]]
        result.append({**row, "models": models, "hasKey": bool(profile.get("apiKey")),
                       "hasHeaders": bool(profile.get("headers"))})
    selected = catalogue.get("selected")
    if selected:
        selected = {key: selected[key] for key in ("provider", "model") if key in selected}
    return {"providers": result, "selected": selected}


def resolve(var, profile_id=None, model=None):
    data = profiles(var)
    selected = data.get("selected") or {}
    profile_id = profile_id or selected.get("provider")
    profile = next((p for p in data["providers"] if p["id"] == profile_id), None)
    if not profile:
        raise FoundryError("请让管理员配置模型服务")
    model = model or (selected.get("model") if profile_id == selected.get("provider") else None)
    option = next((m for m in profile["models"] if m["modelId"] == model), None)
    if not option:
        raise FoundryError("模型不在此服务的清单中")
    config = {**profile, **option, "providerId": profile_id}
    allow = set(os.getenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "").split(","))
    validate_destination(Endpoint.from_config(config).base_url, allow)
    if config.get("searchUrl"):
        validate_destination(config["searchUrl"], allow)
    return config


if __name__ == "__main__":
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Read a server model catalogue from stdin")
    parser.add_argument("--var", required=True, type=Path)
    install(parser.parse_args().var, json.load(sys.stdin))
