"""Lossless Foundry tool projections. Raw stdout remains the audit record.

The wire format and the conservative numeric fallback mirror DSH model-result.js.
An inline receipt describes one snapshot only. It never authorizes delivery.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from json.encoder import encode_basestring
from typing import Any

MODEL_INLINE_BYTES = 48_000
_META = "_model_projection"
_REF = "$foundry_ref"
_REF_INSTRUCTION = (
    "Objects containing only $foundry_ref repeat the exact value at that JSON pointer in this response. "
    "Resolve references before use. No facts, errors or failed checks were removed. Full original stdout is "
    "retained in the tool record."
)
_TABLE_INSTRUCTION = (
    "Decode result before use: {$r:[n,items]} is an object pairing columns[n] with items; {$v:n} is the exact "
    "recursively decoded values[n]. Other arrays/objects retain their normal meaning. Numeric strings stay "
    "strings. Full raw stdout remains archived. Omitted detail is never evidence of success; obtain facts "
    "with prepare_explanation and provenance with drilldown_fact. For facts use reference_template and "
    "include their run IDs in top-level run_ids when saving."
)
_REPAIR_INSTRUCTION = (
    "Read completion.actions and decoded quality.requirements for this failed save. Preserve every original "
    "requirement and source binding; correct valid requirements before diagnostics or calculation. Follow "
    "support.preflight and items[].execution_specs using an actual context_id covering all required_bindings, "
    "including public_facts. Never invent context_id or rename an account metric. Rerun only runs identified "
    "as incompatible with current requirements; saved_run_ids are history, not proof of current coverage. "
    "Complete requested available drilldown_fact checks. Call prepare_explanation for the intended current "
    "run_ids, then save its short template with the same run_ids, this parent_id and current requirements_id. "
    "Do not reattach an outdated diagnostic run. Recheck the new receipt; a successful repair tool alone is "
    "not delivery. Missing inputs stay unanswered. This snapshot grants no authority or additional time; "
    "native request, deadline and repair limits still apply."
)
_STOP_INSTRUCTION = (
    "Decode result before use: {$r:[n,items]} pairs columns[n] with items; {$v:n} is the exact recursively "
    "decoded values[n]. Numeric strings stay strings. Full raw stdout remains archived. This stopped-save "
    "view omits only the listed document/provenance echoes; omitted detail is never evidence of success. All "
    "returned current diagnostics, requirement gaps, qualifications and completion limits remain in result. "
    "Follow next_action for the current reply; no further tools are authorized by this projection."
)
_FINAL_INSTRUCTION = (
    "Reply now with this exact final_response as plain text. Do not call todo_write, goal, answer_cards, "
    "skills or any other tool after this stopped save. Bookkeeping and requested available drilldowns belong "
    "before the final save. This is a returned snapshot, not renewed authority; original requirements and "
    "review limits remain exactly as recorded."
)
_RECEIPT_INSTRUCTION = (
    "receipt exactly duplicates fields of this returned result for readability; it adds no authority, "
    "currentness, qualification or approval. Decode result for all requirements, source detail and operation "
    "history. Original omissions still apply."
)
_TOO_LARGE = (
    "The tool result is archived but cannot be delivered completely within the model view budget. This is not "
    "evidence that the tool failed or that the task completed. Do not infer any omitted amount, qualification "
    "or receipt. Request a narrower result; use drilldown_fact for one known fact, or read persisted state "
    "before retrying a save."
)


def _invalid_number(source: str):
    raise ValueError(f"not a JSON number: {source}")


def parse_exact_json(raw_json: str) -> Any:
    """Keep all significant digits (including 28-digit amounts) and string types."""
    if not isinstance(raw_json, str):
        raise TypeError("expected raw JSON text, never an already rounded object")
    return json.loads(raw_json, parse_float=Decimal, parse_constant=_invalid_number)


def _number(value: Decimal) -> str:
    if not value.is_finite():
        raise ValueError("non-finite amount")
    if not value:
        return "0"
    if -6 <= value.adjusted() < 21:
        return format(value, "f")
    return format(value, "e")


def _checked_number(source: str) -> int | Decimal:
    # DSH compares JSON.stringify(Number(token)) with the *source token*. A
    # float is used only to veto unsafe compression, never to supply an amount.
    if len(source) < 16 and source.lstrip("-").isdigit() and source != "-0":
        return int(source)
    exact = Decimal(source)
    view = repr(float(source)).removesuffix(".0")
    if _number(Decimal(view)) != source:
        raise ValueError("numeric representation would change")
    return exact


def _object(fields: dict) -> dict:
    # ECMAScript enumerates integer-index properties before other string keys.
    indices = [k for k in fields if k.isascii() and k.isdigit() and len(k) <= 10
               and str(int(k)) == k and int(k) < 2**32 - 1]
    if not indices:
        return fields
    return {k: fields[k] for k in sorted(indices, key=int)} | fields


def _parse_for_dsh(raw: str) -> Any:
    return json.loads(raw, parse_float=_checked_number, parse_int=_checked_number,
                      parse_constant=_invalid_number, object_hook=_object)


def _utf16(text: str) -> bytes:
    return text.encode("utf-16-be", "surrogatepass")


def _length(text: str) -> int:
    return len(text) if text.isascii() else len(_utf16(text)) // 2


def _bytes(text: str) -> int:
    return len(text.encode())


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _quote(text: str) -> str:
    quoted = encode_basestring(text)
    # JSON.stringify escapes unpaired UTF-16 surrogates, but not non-BMP text.
    if not quoted.isascii():
        quoted = quoted.encode("utf-8", "backslashreplace").decode()
    return quoted


def _dump(value: Any, *, canonical: bool = False) -> str:
    if isinstance(value, dict):
        keys = sorted(value, key=_utf16) if canonical else value
        return "{" + ",".join(_quote(k) + ":" + _dump(value[k], canonical=canonical) for k in keys) + "}"
    if isinstance(value, list):
        return "[" + ",".join(_dump(v, canonical=canonical) for v in value) + "]"
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, Decimal):
        return _number(value)
    if isinstance(value, float):
        raise TypeError("binary floats cannot supply Foundry amounts")
    if type(value) is int:
        return str(value)
    return json.dumps(value, allow_nan=False)


def _reserved(value: Any) -> bool:
    if isinstance(value, dict):
        return _META in value or _REF in value or any(map(_reserved, value.values()))
    return isinstance(value, list) and any(map(_reserved, value))


def _pointer(key: str) -> str:
    return key.replace("~", "~0").replace("/", "~1")


def _compact(data: dict, raw: str) -> str:
    seen = {}
    references = 0

    def walk(value, pointer):
        nonlocal references
        if not isinstance(value, (dict, list)):
            return value
        signature = _dump(value, canonical=True)
        if _length(signature) >= 160:
            if signature in seen:
                references += 1
                return {_REF: seen[signature]}
            seen[signature] = pointer
        if isinstance(value, list):
            return [walk(item, f"{pointer}/{i}") for i, item in enumerate(value)]
        return {key: walk(item, f"{pointer}/{_pointer(key)}") for key, item in value.items()}

    projected = walk(data, "#")
    projected[_META] = {
        "schema": "foundry.model-result.v1", "lossless": True, "references": references,
        "instruction": _REF_INSTRUCTION, "raw_sha256": _hash(raw), "raw_chars": _length(raw),
    }
    text = _dump(projected)
    return text if _length(text) < _length(raw) else raw


def _table(data: dict | list, raw: str, minimum: int, omitted: list[str] | None = None) -> dict:
    counts = Counter()
    schemas, seen = {}, {}
    columns, values = [], []

    def key_for(value):
        if isinstance(value, str) and len(value) * 6 + 2 <= minimum:
            return None
        if not isinstance(value, (dict, list, str, Decimal, int)):
            return None
        key = _dump(value)
        return key if _length(key) > minimum else None

    def count(value):
        if isinstance(value, dict) and ("$r" in value or "$v" in value):
            raise ValueError("reserved tabular key")
        if (key := key_for(value)) is not None:
            counts[key] += 1
        if isinstance(value, (dict, list)):
            for item in value.values() if isinstance(value, dict) else value:
                count(item)

    def walk(value, defining=False):
        if not defining and (key := key_for(value)) is not None and counts[key] > 1:
            if key not in seen:
                index = seen[key] = len(values)
                values.append(None)
                values[index] = walk(value, True)
            return {"$v": seen[key]}
        if isinstance(value, list):
            return [walk(item) for item in value]
        if isinstance(value, dict):
            if len(value) >= 3:
                keys = tuple(value)
                if keys not in schemas:
                    schemas[keys] = len(columns)
                    columns.append(list(keys))
                return {"$r": [schemas[keys], [walk(item) for item in value.values()]]}
            return {key: walk(item) for key, item in value.items()}
        return value

    count(data)
    result = walk(data)
    return {
        _META: {
            "schema": "foundry.model-result.v2", "lossless": omitted is None, "full_result": omitted is None,
            "raw_sha256": _hash(raw), "raw_chars": _length(raw),
            "omitted_paths": omitted or [], "instruction": _TABLE_INSTRUCTION,
        },
        "columns": columns, "values": values, "result": result,
    }


def _too_large(tool: str, raw: str) -> dict:
    return {
        "code": "FOUNDRY_MODEL_RESULT_TOO_LARGE", "tool": tool, "model_view_complete": False,
        "raw_sha256": _hash(raw), "raw_bytes": _bytes(raw), "message": _TOO_LARGE,
    }


def _rows(data: Any) -> int | None:
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        if isinstance(data.get("rows"), list):
            return len(data["rows"])
        if "result" in data:
            return _rows(data["result"])
    return None


def _cannot_fit(data: dict | list) -> bool:
    # Even the smallest {"$v":0} costs 8 bytes plus its array delimiter.
    # A repeated array still has to be defined in full once. Avoid building two
    # dictionaries and a reference tree when no lossless encoding can fit.
    rows = data if isinstance(data, list) else data.get("rows")
    if rows is None and isinstance(data.get("result"), dict):
        rows = data["result"].get("rows")
    return (isinstance(rows, list) and len(rows) * 9 > MODEL_INLINE_BYTES
            and all(isinstance(row, dict) and len(row) >= 3 for row in rows))


def _inline_table(data: dict | list, raw: str) -> str | None:
    for minimum in (64, 32):
        text = _dump(_table(data, raw, minimum))
        if _bytes(text) <= MODEL_INLINE_BYTES:
            return text
    return None


def tabular_result(raw_json: str, tool_name: str = "query") -> str:
    """Pack exact JSON as a v2 table or a bounded, explicitly incomplete summary."""
    data = parse_exact_json(raw_json)
    if isinstance(data, (dict, list)) and not _cannot_fit(data) and not _reserved(data):
        try:
            text = _inline_table(data, raw_json)
            if text is not None:
                return text
        except ValueError:  # reserved $r / $v cannot become evidence
            pass
    return _dump({**_too_large(tool_name, raw_json), "total_rows": _rows(data)})


def _strings(*values) -> bool:
    return all(isinstance(v, str) and v for v in values)


def _snapshot_action(data: dict) -> str | None:
    c, op, delivery = (data.get(k) for k in ("completion", "completion_operation", "delivery_contract"))
    if not all(isinstance(item, dict) for item in (c, op, delivery)):
        return None
    if not _strings(data.get("id"), data.get("task_id"), data.get("requirements_id"), data.get("content_hash"),
                    c.get("id"), op.get("id"), op.get("session_id")):
        return None
    revision = op.get("current_revision")
    if (c.get("draft_id") != data["id"] or c.get("task_id") != data["task_id"]
            or c.get("requirements_id") != data["requirements_id"] or c.get("draft_content_hash") != data["content_hash"]
            or delivery.get("draft_id") != data["id"] or delivery.get("receipt_id") != c["id"]
            or delivery.get("completion_status") != c.get("status") or op.get("status") != c.get("status")
            or op.get("task_id") != data["task_id"] or op["id"] != data.get("completion_operation_id")
            or type(revision) is not int or type(data.get("completion_operation_revision")) is not int
            or revision != data["completion_operation_revision"]):
        return None
    try:
        datetime.fromisoformat(op.get("deadline_at"))
    except (TypeError, ValueError):
        return None
    if (c.get("repair_allowed") is False and _strings(data.get("final_response"))
            and c.get("status") in ("complete", "needs_review", "awaiting_input", "timed_out", "cancelled", "failed")):
        return "stop"
    used, limit = c.get("repair_attempts"), c.get("max_repairs")
    if (c.get("status") == "repair_available" and c.get("repair_allowed") is True
            and c.get("original_requirements_completed") is False and revision > 0
            and type(used) is int and type(limit) is int and 0 <= used < limit
            and (op.get("policy") or {}).get("max_repairs") == limit
            and _strings((data["quality"].get("requirements") or {}).get("requirements_id"))):
        return "repair"
    return None


def _direct(packet: dict, data: dict, action: str | None) -> None:
    meta = packet[_META]
    if action == "stop":
        meta["instruction"] = _STOP_INSTRUCTION
        meta["next_action"] = {
            "kind": "final_response_only", "text": data["final_response"], "instruction": _FINAL_INSTRUCTION,
        }
    elif action == "repair":
        c = data["completion"]
        used, limit = c["repair_attempts"], c["max_repairs"]
        meta["next_action"] = {
            "kind": "repair_current_draft", "parent_id": data["id"], "receipt_id": c["id"],
            "saved_requirements_id": data["requirements_id"],
            "requirements_id": data["quality"]["requirements"]["requirements_id"], "saved_run_ids": data["run_ids"],
            "operation_id": data["completion_operation_id"], "operation_revision": data["completion_operation_revision"],
            "repair_budget": {"used": used, "limit": limit, "remaining": limit - used},
            "deadline_at": data["completion_operation"]["deadline_at"], "instruction": _REPAIR_INSTRUCTION,
        }


def _readable(data: dict) -> dict | None:
    c, q = data["completion"], data["quality"]
    if ("receipt" in data or not isinstance(c, dict)
            or not _strings(data.get("id"), data.get("task_id"), data.get("requirements_id"), data.get("content_hash"),
                            c.get("id"), c.get("status"), q.get("status"))
            or not data["run_ids"] or not _strings(*data["run_ids"])
            or not isinstance(q["status_dimensions"], dict) or "claim_semantics_version" not in q
            or not isinstance(data.get("final_response"), str) or not isinstance(data.get("delivery_contract"), dict)
            or not isinstance(q.get("issues"), list) or not isinstance((q.get("readability") or {}).get("issues"), list)):
        return None
    return {
        **{k: data[k] for k in ("id", "task_id", "requirements_id", "run_ids", "content_hash")},
        "quality": {k: q[k] for k in ("status", "issues", "readability", "status_dimensions", "claim_semantics_version")},
        **{k: data[k] for k in ("completion", "final_response", "delivery_contract")},
    }


def _receipt(data: dict, raw: str, action: str | None) -> str | None:
    # The projection drops echoes from a private copy, never from the audit data.
    if (not data.get("id") or not isinstance(data.get("quality"), dict)
            or not isinstance(data["quality"].get("status_dimensions"), (dict, list))
            or not isinstance(data.get("completion"), dict) or not isinstance(data.get("run_ids"), list)):
        return None
    data = deepcopy(data)
    omitted = []

    def drop(obj, key, path):
        if isinstance(obj, dict) and key in obj:
            del obj[key]
            omitted.append(path + "/" + key)

    for key in ("body", "body_template", "claims"):
        drop(data, key, "")
    for key in ("quality", "explanation_check"):
        detail = data.get(key)
        if isinstance(detail, dict):
            for field in ("facts", "evidence_groups", "evidence_labels"):
                drop(detail, field, "/" + key)
            requirements = detail.get("requirements")
            if isinstance(requirements, dict):
                drop(requirements.get("support"), "supported_metrics", "/" + key + "/requirements/support")
    revisions = (data.get("completion_operation") or {}).get("revisions")
    if isinstance(revisions, list):
        for i, revision in enumerate(revisions):
            drop(revision, "payload", f"/completion_operation/revisions/{i}")
    packet = _table(data, raw, 32, omitted)
    if (receipt := _readable(data)) is not None:
        packet["receipt"] = receipt
        packet[_META]["readable_receipt"] = {
            "kind": "convenience_duplicate", "source": "decoded result", "instruction": _RECEIPT_INSTRUCTION,
        }
    _direct(packet, data, action)
    text = _dump(packet)
    if _bytes(text) > MODEL_INLINE_BYTES and "receipt" in packet:
        del packet["receipt"], packet[_META]["readable_receipt"]
        text = _dump(packet)
    return text if _bytes(text) <= MODEL_INLINE_BYTES else None


def save_receipt_result(raw_json: str) -> str | None:
    """An inline v2 receipt when safe, or None to keep the original result path."""
    try:
        data = _parse_for_dsh(raw_json)
        if isinstance(data, dict) and not _reserved(data):
            return _receipt(data, raw_json, _snapshot_action(data))
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        pass
    return None


def _workflow(tool: str, raw: str) -> tuple[str, dict | None]:
    first = raw
    save = tool == "save_explanation_draft"
    if not save and _length(raw) < 4096:
        return raw, None
    data = None
    try:
        data = _parse_for_dsh(raw)
        if isinstance(data, dict) and (save or not _cannot_fit(data)) and not _reserved(data):
            if _length(raw) >= 4096:
                first = _compact(data, raw)
            if save and (action := _snapshot_action(data)):
                receipt = _receipt(data, raw, action)
                if receipt and (action == "repair" or _bytes(receipt) < _bytes(first)):
                    return receipt, None
            if _bytes(first) > MODEL_INLINE_BYTES:
                text = _inline_table(data, raw)
                if text is None and save:
                    text = _receipt(data, raw, None)
                if text is not None:
                    return text, None
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        # A presentation error cannot turn a completed save into a failure.
        pass
    if _bytes(first) <= MODEL_INLINE_BYTES:
        return first, None
    if data is None:
        try:
            data = parse_exact_json(raw)
        except (ValueError, RecursionError):
            pass
    summary = _too_large(tool, raw)
    # DSH's model wire format is frozen. Carry exact counts out of band.
    return _dump(summary), {**summary, "total_rows": _rows(data)}


def _observation(tool: str, raw: str, text: str) -> dict:
    serialized = _dump([{"type": "text", "text": text}])
    return {
        "schema_version": 1, "source": "output.render", "authority": "none", "tool_name": tool,
        "raw_stdout_sha256": _hash(raw), "raw_stdout_bytes": _bytes(raw),
        "rendered_content_sha256": _hash(serialized), "rendered_content_bytes": _bytes(serialized),
        "content_serialization": "JSON.stringify(content)", "rendered_text_bytes": _bytes(text),
        "blocks": [{"index": 0, "type": "text", "text_bytes": _bytes(text), "text_sha256": _hash(text)}],
    }


def project_tool_output(tool_name: str, raw_json: str) -> dict[str, Any]:
    """Return model_text, DSH presentation metadata and untouched raw_json.

    A spill also carries truncation (hash, bytes and exact row count when known).
    This is a presentation adapter, never a terminal delivery or authority check.
    """
    if not isinstance(raw_json, str):
        raise TypeError("raw_json must be stdout text")
    raw = raw_json
    meta: dict[str, Any] = {"filed": []}
    name = tool_name.replace("_", "-")
    from foundry.tool_contracts import _catalog

    period = any(t["name"] == tool_name for t in _catalog()["period"])
    if name in ("emit-brief", "query-locked", "record-reference", "answer-cards", "dashboard-propose"):
        try:
            data = parse_exact_json(raw)
            if isinstance(data, dict):
                if period and isinstance(data.get("text"), str):
                    raw = data["text"]
                    if isinstance(data.get("filed"), list):
                        meta["filed"] = data["filed"]
                elif name == "answer-cards" and isinstance(data.get("text"), str) and isinstance(data.get("cards"), list):
                    raw = data.pop("text")
                    meta["presented"] = data
                elif name == "dashboard-propose" and isinstance(data.get("presented"), dict):
                    meta["presented"] = data.pop("presented")
                    raw = _dump(data)
        except (ValueError, RecursionError):
            pass
    text, truncated = (raw, None) if period else _workflow(tool_name, raw)
    text = text or f"{tool_name} 完成"
    if tool_name in ("prepare_explanation", "save_explanation_draft"):
        meta["model_result_render"] = _observation(tool_name, raw, text)
    result = {"model_text": text, "metadata": meta, "raw_json": raw_json}
    if truncated:
        result["truncation"] = truncated
    return result
