"""Validated model centre commands and explicit, credential-free projections."""
from __future__ import annotations

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from foundry.errors import FoundryError
from . import providers
from .endpoint_preflight import COMPATIBLE

WEB_TYPES = {"openai", "anthropic", "deepseek", "dashscope", "openai_compatible"}
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128, pattern=r"^[^\p{C}]+$")]
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^[\w][\w.:@+/-]*$")]
Price = Annotated[float, Field(ge=0, le=1e12)]
Count = Annotated[int, Field(gt=0, le=2**53 - 1)]


def _safe_id(value: str) -> str:
    if any(segment in ("", ".", "..") for segment in value.split("/")):
        raise ValueError("模型标识无效")
    return value


ModelId = Annotated[Identifier, AfterValidator(_safe_id)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True)


class Choice(Strict):
    provider: Identifier
    model: ModelId


class Policy(Strict):
    analysis: Choice | None = None
    draft: Choice | None = None
    fallback: Choice | None = None
    monthlyTokenLimit: Count | None = None
    monthlyCostLimit: float | None = Field(default=None, gt=0, le=1e12)


class Provider(Strict):
    id: Identifier | None = None
    label: Label
    type: Identifier
    baseUrl: str = Field(max_length=2048)
    authMode: Literal["api_key", "none"]
    enabled: bool = True
    apiKey: SecretStr | None = None


class Model(Strict):
    modelId: ModelId
    label: Label
    enabled: bool = True
    contextWindow: int = Field(gt=0, le=2**31 - 1)
    reasoningEffort: Literal["low", "medium", "high"] | None = None
    supportsThinking: bool = False
    capabilities: list[Label] = Field(default_factory=list, max_length=32)
    inputPrice: Price | None = None
    outputPrice: Price | None = None


class Versioned(Strict):
    revision: str = Field(min_length=1, max_length=128)


class SaveProvider(Versioned):
    action: Literal["saveProvider"]
    provider: Provider


class Discover(Versioned):
    providerId: Identifier


class Probe(Discover):
    modelId: ModelId


class DeleteProvider(Discover):
    action: Literal["deleteProvider"]


class SaveModel(Discover):
    action: Literal["saveModel"]
    model: Model


class DeleteModel(Probe):
    action: Literal["deleteModel"]


class SavePolicy(Versioned):
    action: Literal["savePolicy"]
    selected: Choice | None
    policy: Policy


Mutation = Annotated[SaveProvider | DeleteProvider | SaveModel | DeleteModel | SavePolicy, Field(discriminator="action")]


def _choice(row):
    if row is None:
        return None
    return Choice(provider=row["provider"], model=row["model"]).model_dump()


def _mode(row):
    return row.get("authMode", "api_key" if row.get("apiKey") else "none")


def _model(row, kind):
    fields = {key: row[key] for key in Model.model_fields if key in row}
    fields.setdefault("label", row["modelId"])
    fields.setdefault("contextWindow", 65536)
    fields.setdefault("supportsThinking", kind in COMPATIBLE)
    return Model.model_validate(fields).model_dump()


def view(data, revision):
    """Read legacy defaults without copying nested credentials into a response."""
    result = []
    for row in data["providers"]:
        item = Provider(id=row["id"], label=row.get("label") or row["id"], type=row["type"],
                        baseUrl=row.get("baseUrl") or "", authMode=_mode(row), enabled=row.get("enabled", True))
        if item.baseUrl:
            providers.endpoint({"type": item.type, "baseUrl": item.baseUrl})
        result.append({**item.model_dump(exclude={"apiKey"}), "hasKey": bool(row.get("apiKey")),
                       "models": [_model(m, item.type) for m in row["models"]]})
    policy = data.get("policy") or {}
    clean = Policy(**{name: _choice(policy.get(name)) for name in ("analysis", "draft", "fallback")},
                   monthlyTokenLimit=policy.get("monthlyTokenLimit"), monthlyCostLimit=policy.get("monthlyCostLimit"))
    return {"revision": revision, "providers": result, "selected": _choice(data.get("selected")),
            "policy": clean.model_dump(), "keyStoreReady": providers.key_store_ready()}


def _unreferenced(data, provider_id, model_id=None):
    policy = data.get("policy") or {}
    for choice in (data.get("selected"), policy.get("analysis"), policy.get("draft"), policy.get("fallback")):
        if choice and choice["provider"] == provider_id and (model_id is None or model_id == choice["model"]):
            raise FoundryError("默认模型或策略正在使用此项，请先更改或清除相应选择")


def _check_effort(kind, model):
    if model.get("reasoningEffort") and kind not in providers.REASONING_TYPES:
        raise FoundryError("此服务类型不支持推理强度参数，请先清除该参数。实际支持情况以具体模型为准")


def _provider(data, provider_id):
    for row in data["providers"]:
        if row["id"] == provider_id:
            return row
    raise FoundryError("服务商不存在，请刷新后核对")


def _check_public_fields(row, fields):
    # Credentials pasted into a visible field would also leak via public chat
    # choices, usage entries or audit IDs. Reject such a write before saving.
    key = row.get("apiKey")
    if key and any(key == text or (len(key) >= 8 and key in text) for text in fields):
        raise FoundryError("请勿在服务名称、地址或模型信息中填写密钥")


def _save_provider(data, item):
    previous = _provider(data, item.id) if "id" in item.model_fields_set else {}
    if item.type not in WEB_TYPES and item.type != previous.get("type"):
        raise FoundryError("此服务商类型只支持在服务器登记")
    if previous and not item.enabled:
        _unreferenced(data, item.id)
    changed = (item.type != previous.get("type") or item.baseUrl != (previous.get("baseUrl") or "")
               or item.authMode != _mode(previous))
    # Only a stable endpoint and authentication mode may inherit server-only
    # credentials (including arbitrary legacy headers and model overrides).
    models = previous.get("models", [])
    if changed:
        models = [_model(m, item.type) for m in models]
        row = {"models": models}
    else:
        row = dict(previous)
    row.update(item.model_dump(exclude={"apiKey", "id"}), id=item.id or uuid4().hex)
    if "apiKey" in item.model_fields_set:
        key = item.apiKey.get_secret_value() if item.apiKey else ""
        if (item.authMode != "api_key" or not 1 <= len(key) <= 8192
                or not key.isascii() or not key.isprintable() or " " in key):
            raise FoundryError("密钥格式无效，请检查认证方式并重新输入")
        row["apiKey"] = key
    elif item.authMode == "api_key" and not row.get("apiKey"):
        raise FoundryError("新增或更改服务地址、类型或认证方式时请重新输入密钥")
    elif item.authMode == "none":
        row.pop("apiKey", None)
    _check_public_fields(row, (item.label, item.baseUrl))
    for model in models:
        _check_effort(item.type, model)
    providers.validate_config(row)
    if previous:
        data["providers"][data["providers"].index(previous)] = row
    else:
        data["providers"].append(row)
    return {"providerId": row["id"], "enabled": item.enabled, "keyUpdated": item.apiKey is not None}


def apply(data, command):
    """Apply one operation to the private snapshot. Return audit-safe metadata."""
    if isinstance(command, SavePolicy):
        policy = command.policy
        for choice in (command.selected, policy.analysis, policy.draft, policy.fallback):
            if choice and not providers.available(data, choice.provider, choice.model):
                raise FoundryError("只能选择已启用的服务商和模型")
        data["selected"] = command.selected.model_dump() if command.selected else None
        data["policy"] = policy.model_dump()
        return {"defaultSet": bool(command.selected), "fallbackSet": bool(policy.fallback)}
    if isinstance(command, SaveProvider):
        return _save_provider(data, command.provider)
    provider = _provider(data, command.providerId)
    if isinstance(command, DeleteProvider):
        _unreferenced(data, provider["id"])
        data["providers"].remove(provider)
        return {"providerId": provider["id"]}

    models = provider["models"]
    model_id = command.model.modelId if isinstance(command, SaveModel) else command.modelId
    existing = next((m for m in models if m["modelId"] == model_id), None)
    if isinstance(command, DeleteModel):
        if not existing:
            raise FoundryError("模型不存在，请刷新后核对")
        _unreferenced(data, provider["id"], model_id)
        models.remove(existing)
    else:
        model = command.model.model_dump()
        if not model["enabled"]:
            _unreferenced(data, provider["id"], model_id)
        _check_public_fields(provider, (model_id, model["label"], *model["capabilities"]))
        _check_effort(provider["type"], model)
        if existing:
            existing.update(model)
        else:
            models.append(model)
    return {"providerId": provider["id"], "modelId": model_id}
