"""Offline context budgeting for the AgentScope daemon."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agentscope.message import ContentBlock, Msg
    from agentscope.model import ChatModelBase


_CACHE = Path(__file__).resolve().parents[1] / "resources" / "tiktoken_cache"


def configure_offline() -> None:
    """Call before importing AgentScope or loading an encoding in the server."""
    os.environ["TIKTOKEN_CACHE_DIR"] = str(_CACHE)
    os.environ["OTEL_SDK_DISABLED"] = "true"
    for name in tuple(os.environ):
        if name.startswith("OTEL_EXPORTER_"):
            del os.environ[name]

    # tiktoken deletes and downloads corrupt entries. Fail before its loader
    # runs, including when the manifest itself is missing an encoding.
    checksums = (_CACHE / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    expected = {key: digest for digest, key in (line.split() for line in checksums)}
    for encoding in ("cl100k_base", "o200k_base"):
        url = f"https://openaipublic.blob.core.windows.net/encodings/{encoding}.tiktoken"
        key = hashlib.sha1(url.encode()).hexdigest()  # tiktoken's cache filename
        if hashlib.sha256((_CACHE / key).read_bytes()).hexdigest() != expected.get(key):
            raise RuntimeError(f"Invalid offline tiktoken cache checksum for {encoding}")


def install_token_counter(model: ChatModelBase) -> ChatModelBase:
    """Override only this model, including models without an OpenAI name."""
    configure_offline()
    import tiktoken

    encoding = tiktoken.get_encoding("o200k_base")

    async def count_tokens(messages: list[Msg], tools: list[dict] | None = None) -> int:
        # Mirror ChatModelBase.count_tokens in 2.0.13, including nested hints,
        # tool results and the per-attachment allowance for non-text payloads.
        texts: list[str] = []
        attachment_tokens = 0

        def add(block: ContentBlock) -> None:
            nonlocal attachment_tokens
            match block.type:
                case "text":
                    texts.append(block.text)
                case "thinking":
                    texts.append(block.thinking)
                case "tool_call":
                    texts.append(block.input)
                case "hint" | "tool_result":
                    content = block.hint if block.type == "hint" else block.output
                    if isinstance(content, str):
                        texts.append(content)
                    else:
                        for item in content:
                            add(item)
                case "data":
                    attachment_tokens += 2000

        for message in messages:
            for block in message.get_content_blocks():
                add(block)
        if tools:
            from .tool_groups import wire_schemas
            texts.append(json.dumps(wire_schemas(model, tools), ensure_ascii=False))
        # Treat literal special-token strings from user files as ordinary text.
        return len(encoding.encode_ordinary("".join(texts))) + attachment_tokens

    model.count_tokens = count_tokens
    return model
