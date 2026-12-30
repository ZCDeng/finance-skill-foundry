"""Optional administrator-configured OCR. The service sees PDF bytes, never server paths."""
from __future__ import annotations

import json
import os

import httpx

UNCONFIGURED = "未找到本机 OCR Studio；已保留 PDF 原页，可在安装后重试识别。"


def recognize(data: bytes) -> tuple[str, str]:
    url = os.getenv("FOUNDRY_OCR_URL")
    if not url:
        return "", UNCONFIGURED
    try:
        with httpx.stream("POST", url, files={"file": ("source.pdf", data, "application/pdf")},
                          follow_redirects=False, trust_env=False, timeout=180) as response:
            response.raise_for_status()
            raw = bytearray()
            for block in response.iter_bytes():
                raw.extend(block)
                if len(raw) > 8_000_000:
                    raise ValueError
        result = json.loads(raw)
        if (not isinstance(result, dict) or result.get("partial") or result.get("ok") is False
                or not isinstance(result.get("markdown"), str)):
            raise ValueError
        text = result["markdown"].strip()
        if len(text) > 1_000_000:
            return "", "识别正文超过文稿容量，请按章节拆分；原始 PDF 已保留。"
        if not text:
            return "", "OCR 未提取出正文，原始 PDF 已保留。"
        return text, "OCR 结果需要核对金额、表格顺序与附注；可逐页对照原始 PDF。"
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
        return "", "OCR Studio 暂不可用；已保留原页和可提取文字，可稍后重试。"
