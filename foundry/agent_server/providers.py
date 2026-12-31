"""Server-managed model profiles. No credentials or destination overrides from chat."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from foundry.errors import FoundryError
from foundry.fsutil import write_text_atomic
from .endpoint_preflight import COMPATIBLE, Endpoint

REASONING_TYPES = COMPATIBLE | {"openai", "anthropic", "deepseek"}


def _destination(url: str):
    try:
        parsed = urlsplit(url)
        if (not parsed.hostname or parsed.scheme not in {"https", "http"} or parsed.username is not None
                or parsed.port == 0 or "%" in parsed.netloc or parsed.netloc.endswith(":")
                or any(c in url for c in "\\?#") or any(c.isspace() or ord(c) < 32 for c in url)):
            raise ValueError
        return parsed
    except (ValueError, TypeError, AttributeError):
        raise FoundryError("模型地址格式无效") from None


def validate_destination(url: str, allow=()):
    parsed = _destination(url)
    host = parsed.hostname
    if host in allow:
        return
    try:
        addresses = {ipaddress.ip_address(entry[4][0]) for entry in socket.getaddrinfo(host, parsed.port)}
    except (OSError, ValueError, OverflowError):
        raise FoundryError("无法解析模型地址") from None
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        raise FoundryError("模型地址属于受限网络")
    if parsed.scheme != "https":
        raise FoundryError("远程模型需要 HTTPS")


def endpoint(config: dict) -> Endpoint:
    if config.get("baseUrl"):
        _destination(config["baseUrl"])
    try:
        result = Endpoint.from_config(config)
    except (ValueError, TypeError, AttributeError):
        raise FoundryError("请检查服务商类型、模型地址及认证配置") from None
    _destination(result.base_url)
    return result


def validate_config(config: dict):
    allow = {s.strip().lower() for s in os.getenv("FOUNDRY_ALLOWED_MODEL_HOSTS", "").split(",")}
    validate_destination(endpoint(config).base_url, allow)
    if config.get("searchUrl"):
        validate_destination(config["searchUrl"], allow)


def contains_credential(config: dict, text: str) -> bool:
    """Keep secrets out of reflected upstream model IDs and diagnostics."""
    values = (config.get("apiKey"), config.get("searchKey"), *(config.get("headers") or {}).values())
    return any(isinstance(value, str) and value and value in text for value in values)


def _cipher():
    key = os.environ.get("FOUNDRY_PROFILE_KEY")
    if not key:
        raise FoundryError("未配置模型密钥存储")
    try:
        return Fernet(key.encode())
    except ValueError:
        raise FoundryError("模型密钥存储配置无效") from None


def key_store_ready() -> bool:
    try:
        _cipher()
    except FoundryError:
        return False
    return True


def revision(var: Path) -> str:
    """Fingerprint the randomized ciphertext, including operator and legacy writes."""
    source = var / "profiles.enc"
    return hashlib.sha256(source.read_bytes() if source.exists() else b"").hexdigest()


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
        data = json.loads(_cipher().decrypt(source.read_bytes()))
        if not isinstance(data, dict) or not isinstance(data.get("providers"), list):
            raise ValueError
        return data
    except (InvalidToken, ValueError):
        raise FoundryError("模型密钥存储无法打开") from None


def available(data, profile_id, model):
    return any(p["id"] == profile_id and p.get("enabled", True) is True
               and any(m["modelId"] == model and m.get("enabled", True) is True for m in p["models"])
               for p in data["providers"])


def selection(catalogue):
    choice = catalogue.get("selected") or {}
    if available(catalogue, choice.get("provider"), choice.get("model")):
        return {"provider": choice["provider"], "model": choice["model"]}
    return None


def public(var):
    catalogue = profiles(var)
    allowed = {"id", "label", "type", "authMode"}
    model_fields = {"modelId", "label", "contextWindow", "reasoningEffort", "supportsThinking"}
    compat_fields = {"maxTokens", "maxTokensField", "streamOptions", "omitReasoningEffortNone",
                     "reasoningContent", "useResponses"}
    result = []
    for profile in catalogue["providers"]:
        if profile.get("enabled", True) is not True:
            continue
        row = {key: profile[key] for key in allowed if key in profile}
        if profile.get("baseUrl"):
            _destination(profile["baseUrl"])
            row["baseUrl"] = profile["baseUrl"]
        if "compat" in profile:
            row["compat"] = {k: v for k, v in (profile["compat"] or {}).items()
                             if k in compat_fields and isinstance(v, (int, str, float))}
        models = [{key: item[key] for key in model_fields if key in item}
                  for item in profile["models"] if item.get("enabled", True) is True]
        result.append({**row, "models": models, "hasKey": bool(profile.get("apiKey")),
                       "hasHeaders": bool(profile.get("headers"))})
    routes = {}
    for name in ("analysis", "draft"):
        choice = (catalogue.get("policy") or {}).get(name)
        if choice and available(catalogue, choice.get("provider"), choice.get("model")):
            routes[name] = {"provider": choice["provider"], "model": choice["model"]}
    return {"providers": result, "selected": selection(catalogue), "routes": routes}


def enabled_provider(data, profile_id):
    profile = next((p for p in data["providers"] if p["id"] == profile_id), None)
    if not profile:
        raise FoundryError("请让管理员配置模型服务")
    if profile.get("enabled", True) is not True:
        raise FoundryError("此服务商已停用")
    return profile


def resolve(var, profile_id=None, model=None):
    data = profiles(var)
    selected = data.get("selected") or {}
    profile_id = profile_id or selected.get("provider")
    profile = enabled_provider(data, profile_id)
    model = model or (selected.get("model") if profile_id == selected.get("provider") else None)
    option = next((m for m in profile["models"] if m["modelId"] == model), None)
    if not option:
        raise FoundryError("模型不在此服务的清单中")
    if option.get("enabled", True) is not True:
        raise FoundryError("此模型已停用")
    # A model option cannot override the approved destination or its credentials.
    fields = {"modelId", "label", "contextWindow", "reasoningEffort", "supportsThinking",
              "capabilities", "inputPrice", "outputPrice", "compat"}
    config = {**profile, **{k: v for k, v in option.items() if k in fields}, "providerId": profile_id}
    config.pop("models", None)
    if config.get("type") not in REASONING_TYPES:
        config.pop("reasoningEffort", None)
    validate_config(config)
    return config


if __name__ == "__main__":
    import argparse
    import sys
    from foundry.locking import exclusive

    parser = argparse.ArgumentParser(description="Read a server model catalogue from stdin")
    parser.add_argument("--var", required=True, type=Path)
    var = parser.parse_args().var
    data = json.load(sys.stdin)
    with exclusive(var / ".profiles.lock"):
        install(var, data)
