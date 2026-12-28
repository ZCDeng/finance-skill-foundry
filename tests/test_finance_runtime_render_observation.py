"""Rendering exposes byte counts and digests, never delivery authority or text."""
import hashlib
import json

import pytest

from foundry.model_result import project_tool_output


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.mark.parametrize("name", ["prepare_explanation", "save_explanation_draft"])
def test_render_observation_is_bound_to_public_content_and_cannot_affect_delivery(name):
    raw = json.dumps({"facts": [], "status": "unverified", "body": "公开结果：仍未完成。" * 8000},
                     ensure_ascii=False)
    view = project_tool_output(name, raw)
    text = view["model_text"]
    assert text != raw
    blocks = json.dumps([{"type": "text", "text": text}], ensure_ascii=False, separators=(",", ":"))
    observed = view["metadata"]["model_result_render"]
    assert observed["raw_stdout_sha256"] == digest(raw)
    assert observed["raw_stdout_bytes"] == len(raw.encode())
    assert observed["rendered_content_sha256"] == digest(blocks)
    assert observed["rendered_content_bytes"] == len(blocks.encode())
    assert observed["rendered_text_bytes"] == len(text.encode())
    assert observed["blocks"] == [{"index": 0, "type": "text", "text_bytes": len(text.encode()),
                                    "text_sha256": digest(text)}]
    assert observed["tool_name"] == name
    assert observed["authority"] == "none"
    assert "公开结果" not in json.dumps(observed, ensure_ascii=False)
    assert "final_delivery" not in view["metadata"]
    assert "model_result_render" not in project_tool_output("analysis-state", raw)["metadata"]
