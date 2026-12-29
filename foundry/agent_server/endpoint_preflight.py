"""Endpoint settings shared by the SDK clients and read-only capability probes."""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address, ip_network
from urllib.parse import urlsplit

import httpx


_DEFAULT_URLS = {
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "deepseek": "https://api.deepseek.com",
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
    "moonshot": "https://api.moonshot.cn/v1",
    "minimax": "https://api.minimax.io/anthropic",
    "ollama": "http://127.0.0.1:11434",
    "polystrata_local": "http://127.0.0.1:8080/v1",
    "openai_compatible": "",
}
COMPATIBLE = {"openai_compatible", "polystrata_local"}
_AUTH_HEADERS = {"authorization", "x-api-key", "x-goog-api-key"}
_PRIVATE_NETWORKS = tuple(map(ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def _is_local(host: str) -> bool:
    if host.rstrip(".") == "localhost":
        return True
    try:
        address = ip_address(host)
    except ValueError:
        # Do not resolve arbitrary public hostnames to decide whether to probe /props.
        return False
    return address.is_loopback or any(address in network for network in _PRIVATE_NETWORKS)


@dataclass(frozen=True, repr=False)
class Endpoint:
    kind: str
    base_url: str
    headers: dict[str, str]
    api_key: str | None
    local: bool

    @classmethod
    def from_config(cls, config: dict) -> Endpoint:
        kind = config.get("type")
        if kind not in _DEFAULT_URLS:
            raise ValueError("Unsupported provider type")
        url = (config.get("baseUrl") or _DEFAULT_URLS[kind]).strip().rstrip("/")
        parts = urlsplit(url)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username is not None
            or parts.query
            or parts.fragment
            or "\\" in url
        ):
            raise ValueError("Expected an HTTP(S) baseUrl without credentials, query or fragment")
        if not parts.path and kind in COMPATIBLE | {"openai"}:
            url += "/v1"
        if kind in {"anthropic", "minimax"}:
            url = url.removesuffix("/v1")
        if kind == "ollama":
            url = url.removesuffix("/api")

        key = (config.get("apiKey") or "").strip()
        mode = config.get("authMode", "api_key" if key else "none")
        if mode == "api_key" and not key:
            raise ValueError("apiKey is required in api_key mode")
        if mode not in {"api_key", "none"}:
            raise ValueError("Invalid authMode")
        headers = {k: v for k, v in (config.get("headers") or {}).items() if k.lower() not in _AUTH_HEADERS}
        return cls(kind, url, headers, key if mode == "api_key" else None, _is_local(parts.hostname))

    def request_headers(self) -> dict[str, str]:
        headers = self.headers.copy()
        if self.kind in {"anthropic", "minimax"}:
            headers.setdefault("anthropic-version", "2023-06-01")
            if self.api_key:
                headers["x-api-key"] = self.api_key
        elif self.api_key:
            if self.kind == "gemini":
                headers["x-goog-api-key"] = self.api_key
            else:
                headers["authorization"] = f"Bearer {self.api_key}"
        return headers


async def remove_auth(request: httpx.Request) -> None:
    """SDKs may inject placeholders or ambient credentials after client creation."""
    for name in _AUTH_HEADERS:
        request.headers.pop(name, None)


def positive_int(value: object) -> int | None:
    return value if type(value) is int and value > 0 else None


async def _probe(client: httpx.AsyncClient, url: str, *, body: dict | None = None, optional=False) -> dict:
    try:
        response = await client.request("POST" if body else "GET", url, json=body)
        if not response.is_success:
            if optional:
                return {}
            raise RuntimeError(f"Model endpoint returned HTTP {response.status_code}")
        data = response.json()
        if isinstance(data, dict):
            return data
    except httpx.HTTPError:
        if not optional:
            raise RuntimeError("Cannot reach model endpoint") from None
    except ValueError:
        pass
    if optional:
        return {}
    raise RuntimeError("Invalid model endpoint response")


def _catalog(data: dict) -> list[dict]:
    entries = data.get("data", data.get("models"))
    if not isinstance(entries, list):
        raise RuntimeError("Invalid model catalog")
    return [entry for entry in entries if isinstance(entry, dict)]


async def _ollama(client, endpoint, selected, context):
    base = endpoint.base_url
    if selected:
        show = await _probe(client, base + "/api/show", body={"model": selected})
        info = show.get("model_info") or {}
        arch = info.get("general.architecture")
        limit = positive_int(info.get(f"{arch}.context_length")) or next(
            (n for k, v in info.items() if k.endswith(".context_length") and (n := positive_int(v))),
            None,
        )
        # num_ctx is a requested allocation, not necessarily the model's maximum.
        if limit:
            context = min(context or limit, limit)
    tags = await _probe(client, base + "/api/tags", optional=bool(selected))
    if selected and not isinstance(tags.get("models"), list):
        return [selected], context, 1 if endpoint.local else None
    models = [entry.get("name") or entry.get("model") for entry in _catalog(tags)]
    return models, context, 1 if endpoint.local else None


async def _models(client, endpoint, selected, context):
    kind, base = endpoint.kind, endpoint.base_url
    if kind in {"anthropic", "minimax"}:
        base += "/v1"
    elif kind == "gemini" and not base.endswith(("/v1", "/v1beta")):
        base += "/v1beta"
    listing = await _probe(client, base + "/models")
    models = []
    for entry in _catalog(listing):
        name = entry.get("id") or entry.get("name")
        if not isinstance(name, str) or not name:
            continue
        if kind == "gemini":
            name = name.removeprefix("models/")
        models.append(name)
        if name == selected:
            context = (
                positive_int(entry.get("max_model_len"))
                or positive_int(entry.get("inputTokenLimit"))
                or context
            )
    slots = None
    if kind in COMPATIBLE and endpoint.local:
        props = await _probe(client, base.removesuffix("/v1") + "/props", optional=True)
        settings = props.get("default_generation_settings")
        nested = positive_int(settings.get("n_ctx")) if isinstance(settings, dict) else None
        context = positive_int(props.get("n_ctx")) or nested or context
        slots = positive_int(props.get("total_slots"))
    return models, context, slots


async def preflight(config: dict) -> dict:
    """Discover IDs, the selected model's context and known static slots.

    A missing modelId requests discovery only. Unknown limits stay unset so
    that callers can distinguish them from a reported single-slot engine.
    """
    endpoint = Endpoint.from_config(config)
    discover = _ollama if endpoint.kind == "ollama" else _models
    async with httpx.AsyncClient(
        headers=endpoint.request_headers(),
        timeout=httpx.Timeout(2.0, connect=0.25) if endpoint.local else 5.0,
        trust_env=not endpoint.local,
        follow_redirects=False,
    ) as client:
        models, context, slots = await discover(
            client,
            endpoint,
            config.get("modelId"),
            positive_int(config.get("contextWindow")),
        )
    return {
        "contextWindow": context,
        "totalSlots": slots,
        "models": list(dict.fromkeys(name for name in models if isinstance(name, str) and name)),
    }
