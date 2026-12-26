"""项目对照表 (master_map): task-scoped versions, matching, confirmation, snapshot registry and c2c loader.

A property company's contract ledger, billing system, GL income and budget rarely spell project names
the same way. This module holds each task's immutable proposal and confirmation versions under::

    <task>/analysis/master_maps/.lock
    <task>/analysis/master_maps/index.json
    <task>/analysis/master_maps/versions/<version_id>.json

Every proposal or confirmation is written once and never rewritten. Confirmation requires the manager
window (no session), an exact ``version_id`` and ``content_hash`` checked under the task master-map
lock, files a canonical CSV snapshot dataset containing ``version_id`` and ``content_hash`` columns
(reusing an existing confirmed snapshot of the same content hash), widens top-level sessions so open
assistant conversations can immediately read the confirmed snapshot, and then files the confirmed
mapping to the chosen reusable template shelf outside the task lock.

Downstream calculations (``contract_to_cash``) verify a snapshot strictly through the confirmed
registration files under ``<task>/analysis/master_maps/versions/`` — never via ``metadata.kind``.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import io
import json
import re
import shutil
import time
import unicodedata
import uuid
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from foundry.analysis import AnalysisStore, _assert_id, _hash
from foundry.analysis_data import json_value
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.master_map_templates import (
    MasterMapShelf,
    clean_label,
    learns,
    public_template,
    shelf_for,
)
from foundry.structure_proposal import normalize_header
from foundry.structure_records import MANAGER, resolve_source
from foundry.task import Task, now_iso

KIND = "master_map"
MASTER_MAP_VERSION = 1
VERSION_DOMAIN = "foundry.finance.master_map.version.v1"
INDEX_DOMAIN = "foundry.finance.master_map.index.v1"

SOURCES = ("contract", "billing", "income", "budget")
SOURCE_LABELS = {"contract": "合同", "billing": "收费", "income": "收入", "budget": "预算"}
SOURCE_ALIASES = {
    "contract": "contract",
    "合同": "contract",
    "合同台账": "contract",
    "billing": "billing",
    "收费": "billing",
    "收费明细": "billing",
    "收费汇总": "billing",
    "账单": "billing",
    "income": "income",
    "收入": "income",
    "确认收入": "income",
    "budget": "budget",
    "预算": "budget",
}

SOURCE_LEVELS = ("city", "office", "project", "phase", "building", "")
SOURCE_LEVEL_LABELS = {
    "": "",
    "city": "城市公司",
    "office": "管理处",
    "project": "项目",
    "phase": "分期",
    "building": "楼栋",
}
SOURCE_LEVEL_ALIASES = {
    "": "",
    "city": "city",
    "城市公司": "city",
    "office": "office",
    "管理处": "office",
    "project": "project",
    "项目": "project",
    "phase": "phase",
    "分期": "phase",
    "building": "building",
    "楼栋": "building",
}

TREATMENTS = ("map", "exclude", "unmatched", "needs_allocation", "conflict")
TREATMENT_LABELS = {
    "map": "对应",
    "exclude": "不纳入",
    "unmatched": "未匹配",
    "needs_allocation": "需要分摊",
    "conflict": "冲突",
}
TREATMENT_ALIASES = {
    "map": "map",
    "对应": "map",
    "exclude": "exclude",
    "不纳入": "exclude",
    "unmatched": "unmatched",
    "未匹配": "unmatched",
    "needs_allocation": "needs_allocation",
    "需要分摊": "needs_allocation",
    "conflict": "conflict",
    "冲突": "conflict",
}

STATUS_LABELS = {
    "from_template": "来自模板",
    "exact": "名称一致",
    "normalized": "去掉前缀后缀后一致",
    "candidate": "有候选，待你选",
    "unmatched": "未匹配",
    "conflict": "冲突",
    "needs_allocation": "需要分摊",
    "absent_this_period": "本期没出现",
    "manual": "手工指定",
}

FILTERS = frozenset({"all", "pending", "candidate", "conflict", "unmatched", "absent", "excluded", "mapped"})

MAX_PROJECTS = 20_000
MAX_MAPPINGS = 20_000
MAX_KEY_LEN = 200
MAX_CODE_LEN = 100
MAX_NAME_LEN = 200
MAX_SHORT_LEN = 100
MAX_NOTE_LEN = 500
CANDIDATE_THRESHOLD = 0.45
MAX_CANDIDATES = 3
DEFAULT_LIMIT = 100
MAX_LIMIT = 500

SNAPSHOT_COLUMNS = (
    "source",
    "source_level",
    "system_name",
    "source_key",
    "display_name",
    "action",
    "project_code",
    "project_name",
    "city",
    "business_format",
    "reason",
    "effective_from",
    "effective_to",
    "version_id",
    "content_hash",
)

_PARENS_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]|【[^】]*】")
_DOT_PREFIX_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9]{1,12}(?:城市公司|分公司|公司|市|区)?[·•・]+")
_DASH_PREFIX_RE = re.compile(r"^[\u4e00-\u9fff]{2,8}(?:城市公司|分公司|公司|市|区)?[-—/:]+")
_COMMON_SUFFIXES = (
    "物业管理服务中心",
    "物业服务中心",
    "物业管理处",
    "物业服务处",
    "物业项目部",
    "物业处",
    "服务中心",
    "管理处",
    "项目部",
)
_AUTO_KEY_CANDIDATES = ("项目", "项目名称", "管理处", "project", "project_name", "项目名")


# --- normalization & validation helpers -------------------------------------------------------


def normalize_project_name(text: Any) -> str:
    """Normalize a project name for fuzzy/canonical matching.

    Applies NFKC full/half-width folding, strips whitespace, removes parenthesized notes,
    strips city/branch prefixes (e.g. ``海口·``, ``北京-``), and removes common property-management
    office suffixes without emptying the stem.
    """
    raw = unicodedata.normalize("NFKC", str(text if text is not None else ""))
    cleaned = re.sub(r"\s+", "", raw)
    if not cleaned:
        return ""
    cleaned = _PARENS_RE.sub("", cleaned)
    for _ in range(3):
        updated = _DOT_PREFIX_RE.sub("", cleaned, count=1)
        if updated and updated != cleaned:
            cleaned = updated
            continue
        updated = _DASH_PREFIX_RE.sub("", cleaned, count=1)
        if updated and updated != cleaned:
            cleaned = updated
            continue
        break
    changed = True
    while changed:
        changed = False
        for suffix in _COMMON_SUFFIXES:
            if cleaned.endswith(suffix) and len(cleaned) > len(suffix):
                cleaned = cleaned[: -len(suffix)]
                changed = True
                break
    return cleaned.casefold()


def normalize_source(value: Any) -> str:
    raw = clean_label(value, "来源", 40, required=True)
    mapped = SOURCE_ALIASES.get(raw) or SOURCE_ALIASES.get(raw.casefold())
    if not mapped:
        raise FoundryError(f"不支持的来源「{raw}」，仅支持：contract（合同）、billing（收费）、income（收入）、budget（预算）")
    return mapped


def normalize_source_level(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return ""
    raw = clean_label(value, "来源层级", 40, required=False)
    mapped = SOURCE_LEVEL_ALIASES.get(raw)
    if mapped is None:
        mapped = SOURCE_LEVEL_ALIASES.get(raw.casefold())
    if mapped is None:
        raise FoundryError(f"不支持的来源层级「{raw}」，可选：城市公司/管理处/项目/分期/楼栋")
    return mapped


def normalize_treatment(value: Any, *, default: str = "unmatched") -> str:
    if value is None or str(value).strip() == "":
        return default
    raw = clean_label(value, "处理方式", 40, required=False)
    mapped = TREATMENT_ALIASES.get(raw) or TREATMENT_ALIASES.get(raw.casefold())
    if not mapped:
        raise FoundryError(f"不支持的处理方式「{raw}」，可选：map（对应）、exclude（不纳入）、unmatched（未匹配）、needs_allocation（需要分摊）、conflict（冲突）")
    return mapped


def _parse_decimal(value: Any) -> Decimal | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return dec if dec.is_finite() else None


def _money_str(value: Decimal | None) -> str | None:
    if value is None:
        return None
    normalized = value.quantize(Decimal("0.01"))
    return format(normalized, "f")


def _clean_projects(raw_projects: Any) -> list[dict[str, str]]:
    if raw_projects is None:
        return []
    if not isinstance(raw_projects, list):
        raise FoundryError("standard_projects 必须是数组")
    if len(raw_projects) > MAX_PROJECTS:
        raise FoundryError(f"标准项目最多 {MAX_PROJECTS:,} 条")
    seen_codes: set[str] = set()
    cleaned: list[dict[str, str]] = []
    for index, item in enumerate(raw_projects, start=1):
        if not isinstance(item, dict):
            raise FoundryError(f"standard_projects 第 {index} 项必须是对象")
        code = clean_label(item.get("code"), f"第 {index} 条标准项目编号", MAX_CODE_LEN, required=True)
        folded = code.casefold()
        if folded in seen_codes:
            raise FoundryError(f"标准项目编号重复：{code}")
        seen_codes.add(folded)
        name = clean_label(item.get("name"), f"标准项目 {code} 名称", MAX_NAME_LEN, required=True)
        city = clean_label(item.get("city"), f"标准项目 {code} 城市公司", MAX_SHORT_LEN, required=False)
        fmt = clean_label(item.get("format"), f"标准项目 {code} 业态", MAX_SHORT_LEN, required=False)
        note = clean_label(item.get("note"), f"标准项目 {code} 备注", MAX_NOTE_LEN, required=False)
        cleaned.append({"code": code, "name": name, "city": city, "format": fmt, "note": note})
    return cleaned


def _clean_candidates(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw[:MAX_CANDIDATES]:
        if not isinstance(item, dict):
            continue
        code = clean_label(item.get("project_code"), "候选标准项目编号", MAX_CODE_LEN, required=False)
        if not code:
            continue
        name = clean_label(item.get("project_name"), "候选标准项目名称", MAX_NAME_LEN, required=False)
        city = clean_label(item.get("city"), "候选城市公司", MAX_SHORT_LEN, required=False)
        score = item.get("score")
        score_val = float(score) if isinstance(score, (int, float, Decimal)) and not isinstance(score, bool) else None
        out.append({"project_code": code, "project_name": name, "city": city, **({"score": round(score_val, 4)} if score_val is not None else {})})
    return out


def _clean_mappings(raw_mappings: Any) -> list[dict[str, Any]]:
    """Normalize direct mappings, detecting one-to-many splits (needs_allocation) and key conflicts."""
    if raw_mappings is None:
        return []
    if not isinstance(raw_mappings, list):
        raise FoundryError("mappings 必须是数组")
    if len(raw_mappings) > MAX_MAPPINGS:
        raise FoundryError(f"对应关系超过上限 {MAX_MAPPINGS:,} 行")

    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    order: list[tuple[str, str]] = []
    for index, item in enumerate(raw_mappings, start=1):
        if not isinstance(item, dict):
            raise FoundryError(f"mappings 第 {index} 项必须是对象")
        source = normalize_source(item.get("source"))
        key = clean_label(item.get("key"), f"第 {index} 条来源 key", MAX_KEY_LEN, required=True)
        source_level = normalize_source_level(item.get("source_level"))
        system_name = clean_label(item.get("system_name"), f"第 {index} 条系统名称", MAX_SHORT_LEN, required=False)
        display_name = clean_label(item.get("display_name"), f"第 {index} 条来源显示名", MAX_NAME_LEN, required=False)
        reason = clean_label(item.get("reason"), f"第 {index} 条原因或备注", MAX_NOTE_LEN, required=False)
        effective_from = clean_label(item.get("effective_from"), f"第 {index} 条生效起", 40, required=False)
        effective_to = clean_label(item.get("effective_to"), f"第 {index} 条生效止", 40, required=False)

        raw_codes = item.get("project_codes")
        if isinstance(raw_codes, list) and len({str(c).strip() for c in raw_codes if str(c).strip()}) > 1:
            codes_list = sorted({clean_label(c, "标准项目编号", MAX_CODE_LEN, required=True) for c in raw_codes if str(c).strip()})
            treatment = "needs_allocation"
            project_code = ""
            if not reason:
                reason = f"一对多拆分（{', '.join(codes_list)}）本轮不支持，列入需要分摊"
        else:
            project_code = clean_label(item.get("project_code"), f"第 {index} 条标准项目编号", MAX_CODE_LEN, required=False)
            default_treatment = "map" if project_code else "unmatched"
            treatment = normalize_treatment(item.get("treatment"), default=default_treatment)
            if treatment in {"exclude", "unmatched", "needs_allocation", "conflict"}:
                project_code = ""

        raw_amount = item.get("amount")
        dec_amount = _parse_decimal(raw_amount)
        amount = _money_str(dec_amount) if dec_amount is not None else None
        candidates = _clean_candidates(item.get("candidates"))
        learned_from = item.get("learned_from_task")
        learned_from_task = str(learned_from).strip() if isinstance(learned_from, str) and learned_from.strip() else None

        raw_status = str(item.get("status") or "").strip()
        if raw_status in STATUS_LABELS:
            status = raw_status
        elif treatment == "needs_allocation":
            status = "needs_allocation"
        elif treatment == "conflict":
            status = "conflict"
        elif treatment == "unmatched":
            status = "candidate" if candidates else "unmatched"
        else:
            status = "manual"

        entry = {
            "source": source,
            "source_level": source_level,
            "system_name": system_name,
            "key": key,
            "display_name": display_name,
            "project_code": project_code,
            "treatment": treatment,
            "reason": reason,
            "effective_from": effective_from,
            "effective_to": effective_to,
            "amount": amount,
            "status": status,
            "candidates": candidates,
            "learned_from_task": learned_from_task,
        }
        pair = (source, key)
        if pair not in grouped:
            order.append(pair)
            grouped[pair] = []
        grouped[pair].append(entry)

    result: list[dict[str, Any]] = []
    for pair in order:
        entries = grouped[pair]
        if len(entries) == 1:
            result.append(entries[0])
            continue
        # Multiple entries for the same (source, key): check for 1-to-many split vs conflict.
        mapped_codes = sorted({e["project_code"] for e in entries if e["project_code"]})
        treatments = {e["treatment"] for e in entries}
        display_names = {e["display_name"] for e in entries if e["display_name"]}
        amounts = [_parse_decimal(e["amount"]) for e in entries if _parse_decimal(e["amount"]) is not None]
        total_amount = _money_str(sum(amounts, Decimal(0))) if amounts else None
        base = dict(entries[0])
        base["amount"] = total_amount
        if len(mapped_codes) > 1 or "needs_allocation" in treatments:
            base["project_code"] = ""
            base["treatment"] = "needs_allocation"
            base["status"] = "needs_allocation"
            base["reason"] = base["reason"] or f"同一来源 key 指向多个标准项目（{', '.join(mapped_codes)}），本轮不支持一对多拆分，列入需要分摊"
            base["candidates"] = [{"project_code": c, "project_name": ""} for c in mapped_codes[:MAX_CANDIDATES]]
            result.append(base)
        elif len(treatments) > 1 or len(display_names) > 1 or "conflict" in treatments:
            base["project_code"] = ""
            base["treatment"] = "conflict"
            base["status"] = "conflict"
            base["reason"] = base["reason"] or "同一来源 key 存在重复冲突，请人工确认"
            result.append(base)
        else:
            result.append(base)

    if len(result) > MAX_MAPPINGS:
        raise FoundryError(f"对应关系超过上限 {MAX_MAPPINGS:,} 行")
    return result


def compute_content_hash(standard_projects: list[dict[str, Any]], mappings: list[dict[str, Any]]) -> str:
    """Stable SHA-256 hash over canonical standard_projects and mappings."""
    canonical_projects = sorted(
        (
            {
                "code": p.get("code") or "",
                "name": p.get("name") or "",
                "city": p.get("city") or "",
                "format": p.get("format") or "",
                "note": p.get("note") or "",
            }
            for p in standard_projects
        ),
        key=lambda p: p["code"],
    )
    canonical_mappings = sorted(
        (
            {
                "source": m.get("source") or "",
                "source_level": m.get("source_level") or "",
                "system_name": m.get("system_name") or "",
                "key": m.get("key") or "",
                "display_name": m.get("display_name") or "",
                "project_code": m.get("project_code") or "",
                "treatment": m.get("treatment") or "",
                "reason": m.get("reason") or "",
                "effective_from": m.get("effective_from") or "",
                "effective_to": m.get("effective_to") or "",
            }
            for m in mappings
        ),
        key=lambda m: (m["source"], m["key"], m["project_code"], m["treatment"]),
    )
    return _hash({"standard_projects": canonical_projects, "mappings": canonical_mappings})


def _validate_for_confirmation(standard_projects: list[dict[str, Any]], mappings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return validation errors that block confirmation (empty list means confirmable)."""
    errors: list[dict[str, Any]] = []
    project_codes = {p["code"] for p in standard_projects}
    if len(mappings) > MAX_MAPPINGS:
        errors.append({"code": "too_many_mappings", "message": f"对应关系超过上限 {MAX_MAPPINGS:,} 行"})
    seen: set[tuple[str, str]] = set()
    for row in mappings:
        pair = (row["source"], row["key"])
        if pair in seen:
            errors.append({"code": "duplicate_key", "source": row["source"], "key": row["key"], "message": f"重复的来源 key：{row['source']}/{row['key']}"})
        seen.add(pair)
        treatment = row["treatment"]
        if treatment == "exclude" and not (row.get("reason") or "").strip():
            errors.append({
                "code": "exclude_missing_reason",
                "source": row["source"],
                "key": row["key"],
                "message": f"来源「{SOURCE_LABELS.get(row['source'], row['source'])}」的「{row['key']}」选择了不纳入，必须填写原因",
            })
        elif treatment == "map":
            code = (row.get("project_code") or "").strip()
            if not code or code not in project_codes:
                errors.append({
                    "code": "unknown_project_code",
                    "source": row["source"],
                    "key": row["key"],
                    "project_code": code,
                    "message": f"来源「{SOURCE_LABELS.get(row['source'], row['source'])}」的「{row['key']}」指向的标准项目编号「{code}」不存在",
                })
        elif treatment in {"needs_allocation", "conflict"} and (row.get("project_code") or "").strip():
            errors.append({
                "code": "blocked_treatment_has_project",
                "source": row["source"],
                "key": row["key"],
                "message": f"「{row['key']}」处于 {TREATMENT_LABELS.get(treatment, treatment)} 状态，不可纳入标准项目",
            })
    return errors


def _summarize(standard_projects: list[dict[str, Any]], mappings: list[dict[str, Any]],
               source_descriptors: list[dict[str, Any]] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Compute counts, per-source breakdown, and unmatched items list."""
    by_source_map: dict[str, dict[str, Any]] = {}
    descriptor_by_source: dict[str, dict[str, Any]] = {}
    for desc in source_descriptors or []:
        src = desc.get("source")
        if src:
            descriptor_by_source[src] = desc

    for desc in source_descriptors or []:
        src = desc.get("source")
        if src and src not in by_source_map:
            if desc.get("out_of_scope"):
                by_source_map[src] = {
                    "source": src,
                    "label": SOURCE_LABELS.get(src, src),
                    "out_of_scope": True,
                    "key_count": int(desc.get("key_count") or 0),
                }
            else:
                by_source_map[src] = _empty_source_summary(src, desc)

    unmatched_items: list[dict[str, Any]] = []
    totals = {
        "total": 0,
        "mapped": 0,
        "pending": 0,
        "candidate": 0,
        "conflict": 0,
        "needs_allocation": 0,
        "unmatched": 0,
        "excluded": 0,
        "absent": 0,
        "unmatched_amount": Decimal(0),
    }

    for row in mappings:
        src = row["source"]
        if src not in by_source_map:
            by_source_map[src] = _empty_source_summary(src, descriptor_by_source.get(src))
        bucket = by_source_map[src]
        if bucket.get("out_of_scope"):
            continue
        treatment = row["treatment"]
        status = row.get("status") or ""
        amt = _parse_decimal(row.get("amount")) or Decimal(0)

        bucket["key_count"] += 1
        totals["total"] += 1
        if status == "absent_this_period":
            bucket["absent_count"] += 1
            totals["absent"] += 1
        if treatment == "map":
            bucket["mapped_count"] += 1
            totals["mapped"] += 1
        elif treatment == "exclude":
            bucket["excluded_count"] += 1
            totals["excluded"] += 1
        else:
            bucket["pending_count"] += 1
            totals["pending"] += 1
            bucket["_unmatched_amount"] += abs(amt)
            totals["unmatched_amount"] += abs(amt)
            if treatment == "conflict":
                bucket["conflict_count"] += 1
                totals["conflict"] += 1
            elif treatment == "needs_allocation":
                bucket["needs_allocation_count"] += 1
                totals["needs_allocation"] += 1
            elif status == "candidate":
                bucket["candidate_count"] += 1
                totals["candidate"] += 1
            else:
                bucket["unmatched_count"] += 1
                totals["unmatched"] += 1
            unmatched_items.append({
                "source": src,
                "key": row["key"],
                "display_name": row.get("display_name") or "",
                "treatment": treatment,
                "status": status,
                "amount": row.get("amount"),
                "reason": row.get("reason") or "",
            })

    by_source = []
    for src in [*SOURCES, *(s for s in by_source_map if s not in SOURCES)]:
        if src not in by_source_map:
            continue
        bucket = dict(by_source_map[src])
        if not bucket.get("out_of_scope"):
            raw_amt = bucket.pop("_unmatched_amount", Decimal(0))
            bucket["unmatched_amount"] = _money_str(raw_amt) or "0.00"
        by_source.append(bucket)

    counts = {
        **{k: v for k, v in totals.items() if k != "unmatched_amount"},
        "project_count": len(standard_projects),
        "unmatched_amount": _money_str(totals["unmatched_amount"]) or "0.00",
    }
    return {"counts": counts, "by_source": by_source}, unmatched_items


def _empty_source_summary(source: str, desc: dict[str, Any] | None = None) -> dict[str, Any]:
    desc = desc or {}
    return {
        "source": source,
        "label": SOURCE_LABELS.get(source, source),
        **({"dataset_id": desc["dataset_id"]} if desc.get("dataset_id") else {}),
        **({"detail_id": desc["detail_id"]} if desc.get("detail_id") else {}),
        **({"key_column": desc["key_column"]} if desc.get("key_column") else {}),
        "out_of_scope": False,
        "key_count": 0,
        "mapped_count": 0,
        "pending_count": 0,
        "candidate_count": 0,
        "conflict_count": 0,
        "needs_allocation_count": 0,
        "unmatched_count": 0,
        "excluded_count": 0,
        "absent_count": 0,
        "_unmatched_amount": Decimal(0),
    }


# --- source reading & matching ----------------------------------------------------------------


def _resolve_column(dataset: dict[str, Any], requested: str | None, *, required: bool,
                    auto_candidates: tuple[str, ...] = ()) -> str | None:
    headers = [str(col["name"]) for col in (dataset.get("schema") or []) if isinstance(col, dict) and col.get("name")]
    if not headers and dataset.get("rows"):
        headers = [str(k) for k in dataset["rows"][0].keys()]
    header_by_fold = {h.casefold(): h for h in headers}
    header_by_norm = {normalize_header(h).casefold(): h for h in headers}
    # Map original headers from structure declaration to derived column names.
    structure = (dataset.get("transformation") or {}).get("structure") or {}
    decl_cols = (structure.get("declaration") or {}).get("columns") or []
    derived_map: dict[str, str] = {}
    for col in decl_cols:
        if not isinstance(col, dict):
            continue
        derived = str(col.get("name") or col.get("derived_name") or "").strip()
        if not derived and col.get("letter") and col.get("header"):
            candidate = f"col_{col['letter']}_{normalize_header(col['header'])}"
            if candidate in headers:
                derived = candidate
        if derived and derived in headers:
            for alias in (col.get("header"), col.get("display")):
                if alias:
                    derived_map[normalize_header(alias).casefold()] = derived

    if requested:
        req = str(requested).strip()
        if req in headers:
            return req
        if req.casefold() in header_by_fold:
            return header_by_fold[req.casefold()]
        norm = normalize_header(req).casefold()
        if norm in header_by_norm:
            return header_by_norm[norm]
        if norm in derived_map:
            return derived_map[norm]
        raise FoundryError(f"资料「{dataset.get('name') or dataset.get('id')}」找不到列「{req}」，可用列：{', '.join(headers)}")

    for candidate in auto_candidates:
        if candidate in headers:
            return candidate
        norm = normalize_header(candidate).casefold()
        if norm in header_by_norm:
            return header_by_norm[norm]
        if norm in derived_map:
            return derived_map[norm]
    if required:
        raise FoundryError(f"资料「{dataset.get('name') or dataset.get('id')}」请指定 key_column，可用列：{', '.join(headers)}")
    return None


def _count_dataset_keys(analysis: AnalysisStore, dataset_id: str, key_column: str | None) -> int:
    """Count distinct non-empty keys in a dataset without returning any key values (for out-of-scope summaries)."""
    try:
        dataset = analysis.read_dataset(dataset_id)
        col = _resolve_column(dataset, key_column, required=False, auto_candidates=_AUTO_KEY_CANDIDATES)
        if not col:
            return int(dataset.get("row_count") or len(dataset.get("rows") or []))
        seen = set()
        for row in dataset.get("rows") or []:
            val = str(row.get(col) if row.get(col) is not None else "").strip()
            if val:
                seen.add(val)
        return len(seen)
    except FoundryError:
        return 0


def _extract_from_dataset(analysis: AnalysisStore, spec: dict[str, Any], source: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    dataset_id = _assert_id(str(spec.get("dataset_id") or ""))
    dataset = analysis.read_dataset(dataset_id)
    key_col = _resolve_column(dataset, spec.get("key_column"), required=True, auto_candidates=_AUTO_KEY_CANDIDATES)
    name_col = _resolve_column(dataset, spec.get("name_column"), required=False)
    city_col = _resolve_column(dataset, spec.get("city_column"), required=False)
    amount_col = _resolve_column(dataset, spec.get("amount_column"), required=False)
    code_col = _resolve_column(dataset, spec.get("project_code_column"), required=False)
    format_col = _resolve_column(dataset, spec.get("format_column"), required=False)

    order: list[str] = []
    buckets: dict[str, dict[str, Any]] = {}
    for row in dataset.get("rows") or []:
        raw_key = row.get(key_col)
        if raw_key is None:
            continue
        key = clean_label(raw_key, "来源 key", MAX_KEY_LEN, required=False)
        if not key:
            continue
        if key not in buckets:
            if len(order) >= MAX_MAPPINGS:
                raise FoundryError(f"来源「{SOURCE_LABELS.get(source, source)}」不同 key 超过上限 {MAX_MAPPINGS:,} 行")
            order.append(key)
            buckets[key] = {
                "key": key,
                "display_names": [],
                "cities": [],
                "project_codes": [],
                "formats": [],
                "amount": Decimal(0),
                "has_amount": False,
            }
        bucket = buckets[key]
        if name_col and row.get(name_col) not in (None, ""):
            val = clean_label(row.get(name_col), "来源显示名", MAX_NAME_LEN, required=False)
            if val and val not in bucket["display_names"]:
                bucket["display_names"].append(val)
        if city_col and row.get(city_col) not in (None, ""):
            val = clean_label(row.get(city_col), "城市公司", MAX_SHORT_LEN, required=False)
            if val and val not in bucket["cities"]:
                bucket["cities"].append(val)
        if code_col and row.get(code_col) not in (None, ""):
            val = clean_label(row.get(code_col), "项目编号", MAX_CODE_LEN, required=False)
            if val and val not in bucket["project_codes"]:
                bucket["project_codes"].append(val)
        if format_col and row.get(format_col) not in (None, ""):
            val = clean_label(row.get(format_col), "业态", MAX_SHORT_LEN, required=False)
            if val and val not in bucket["formats"]:
                bucket["formats"].append(val)
        if amount_col and row.get(amount_col) not in (None, ""):
            dec = _parse_decimal(row.get(amount_col))
            if dec is not None:
                bucket["amount"] += dec
                bucket["has_amount"] = True

    entries = [buckets[k] for k in order]
    descriptor = {
        "source": source,
        "dataset_id": dataset_id,
        "dataset_name": dataset.get("name") or "",
        "key_column": key_col,
        "source_level": normalize_source_level(spec.get("source_level")),
        "system_name": clean_label(spec.get("system_name"), "系统名称", MAX_SHORT_LEN, required=False),
        "out_of_scope": False,
        "key_count": len(entries),
    }
    return entries, descriptor


def _extract_from_detail(task: Task, spec: dict[str, Any], source: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from foundry import duckdb_offline
    from foundry.billing_detail import BillingDetailStore, _amount as _detail_amount

    detail_id = str(spec.get("detail_id") or "").strip()
    billing = BillingDetailStore(task)
    meta = billing.get(detail_id)
    columns = list(meta.get("columns") or [])
    confirmed_map = (meta.get("confirmation") or {}).get("mapping") or {}
    key_col = spec.get("key_column") or confirmed_map.get("project")
    if not key_col:
        key_col = next((c for c in columns if c in _AUTO_KEY_CANDIDATES), None)
    if not key_col or key_col not in columns:
        raise FoundryError(f"收费明细「{meta.get('name')}」找不到列「{key_col or '项目'}」")

    def db_col(col: str) -> str:
        return f"c{columns.index(col) + 1}"

    key_expr = db_col(key_col)
    amount_col = spec.get("amount_column") or confirmed_map.get("amount_net") or confirmed_map.get("amount_gross")
    if amount_col and amount_col not in columns:
        raise FoundryError(f"收费明细「{meta.get('name')}」找不到金额列「{amount_col}」")

    amt_expr = f"sum(coalesce({_detail_amount(db_col(amount_col))}, 0))" if amount_col else "NULL"
    conn = duckdb_offline.connect(str(billing.database_path(meta["id"])), read_only=True)
    try:
        rows = conn.execute(
            f"SELECT trim(CAST({key_expr} AS VARCHAR)) AS k, {amt_expr} AS amt "
            f"FROM raw WHERE {key_expr} IS NOT NULL AND trim(CAST({key_expr} AS VARCHAR)) <> '' "
            f"GROUP BY k ORDER BY k LIMIT {MAX_MAPPINGS + 1}"
        ).fetchall()
    finally:
        conn.close()
    if len(rows) > MAX_MAPPINGS:
        raise FoundryError(f"收费明细不同 key 超过上限 {MAX_MAPPINGS:,} 行，请勿把房产编号当项目列导入对照表")
    entries = []
    for raw_key, amt in rows:
        key = clean_label(raw_key, "来源 key", MAX_KEY_LEN, required=False)
        if not key:
            continue
        dec = _parse_decimal(amt)
        entries.append({
            "key": key,
            "display_names": [],
            "cities": [],
            "project_codes": [],
            "formats": [],
            "amount": dec if dec is not None else Decimal(0),
            "has_amount": dec is not None,
        })
    descriptor = {
        "source": source,
        "detail_id": meta["id"],
        "detail_name": meta.get("name") or "",
        "key_column": key_col,
        "source_level": normalize_source_level(spec.get("source_level")),
        "system_name": clean_label(spec.get("system_name"), "系统名称", MAX_SHORT_LEN, required=False),
        "out_of_scope": False,
        "key_count": len(entries),
    }
    return entries, descriptor


def _build_projects_from_contract(
    contract_entries: list[dict[str, Any]],
    *,
    has_code_column: bool,
) -> list[dict[str, str]]:
    """Generate initial standard_projects from contract source when no template/projects exist."""
    projects: list[dict[str, str]] = []
    used_codes: set[str] = set()
    seq = 1

    def next_code() -> str:
        nonlocal seq
        while True:
            cand = f"P{seq:04d}"
            seq += 1
            if cand.casefold() not in used_codes:
                used_codes.add(cand.casefold())
                return cand

    for entry in contract_entries:
        # Duplicate entity conflict on the same name key: do not silently merge into one project.
        if len(entry["cities"]) > 1:
            continue
        if has_code_column and entry["project_codes"]:
            if len(entry["project_codes"]) > 1:
                continue
            code = entry["project_codes"][0]
            if code.casefold() in used_codes:
                continue
            used_codes.add(code.casefold())
        else:
            if len(entry["display_names"]) > 1:
                continue
            code = next_code()
        name = entry["display_names"][0] if entry["display_names"] else entry["key"]
        city = entry["cities"][0] if entry["cities"] else ""
        fmt = entry["formats"][0] if entry["formats"] else ""
        projects.append({"code": code, "name": name, "city": city, "format": fmt, "note": ""})
    return projects


def _match_entries(
    extracted: list[tuple[dict[str, Any], list[dict[str, Any]]]],
    standard_projects: list[dict[str, str]],
    template_latest: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Run the 4-stage automatic matching order plus absent_this_period tracking."""
    by_code: dict[str, dict[str, str]] = {p["code"]: p for p in standard_projects}
    by_code_fold: dict[str, dict[str, str]] = {p["code"].casefold(): p for p in standard_projects}
    by_name: dict[str, list[dict[str, str]]] = {}
    by_norm: dict[str, list[dict[str, str]]] = {}
    norm_projects: list[tuple[dict[str, str], str]] = []
    for proj in standard_projects:
        by_name.setdefault(proj["name"], []).append(proj)
        norm = normalize_project_name(proj["name"])
        if norm:
            by_norm.setdefault(norm, []).append(proj)
        norm_projects.append((proj, norm))

    template_mappings: dict[tuple[str, str], dict[str, Any]] = {}
    template_source_task = (template_latest or {}).get("source_task_id")
    for row in ((template_latest or {}).get("content") or {}).get("mappings") or []:
        if row.get("treatment") in {"map", "exclude"} and row.get("source") and row.get("key"):
            template_mappings[(row["source"], row["key"])] = row

    mappings: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()

    for descriptor, entries in extracted:
        source = descriptor["source"]
        source_level = descriptor.get("source_level") or ""
        system_name = descriptor.get("system_name") or ""

        for entry in entries:
            key = entry["key"]
            pair = (source, key)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            display_name = entry["display_names"][0] if entry["display_names"] else ""
            amount = _money_str(entry["amount"]) if entry["has_amount"] else None

            # 0. Same-source duplicate entity / duplicate name conflict check
            if len(entry["cities"]) > 1 or len(entry["project_codes"]) > 1 or len(entry["display_names"]) > 1:
                conflict_cands = [
                    {"project_code": p["code"], "project_name": p["name"], "city": p["city"]}
                    for p in (by_name.get(key) or by_norm.get(normalize_project_name(key)) or [])[:MAX_CANDIDATES]
                ]
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": "",
                    "treatment": "conflict",
                    "reason": "同一来源中该名称对应多个不同城市或实体，存在重名冲突，未自动合并",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "conflict",
                    "candidates": conflict_cands,
                    "learned_from_task": None,
                })
                continue

            # 1. Selected template match (from_template)
            tpl = template_mappings.get(pair)
            if tpl is not None:
                tpl_treatment = tpl.get("treatment")
                tpl_code = tpl.get("project_code") or ""
                if tpl_treatment == "map" and tpl_code in by_code:
                    mappings.append({
                        "source": source,
                        "source_level": source_level or tpl.get("source_level") or "",
                        "system_name": system_name or tpl.get("system_name") or "",
                        "key": key,
                        "display_name": display_name or tpl.get("display_name") or "",
                        "project_code": tpl_code,
                        "treatment": "map",
                        "reason": tpl.get("reason") or "",
                        "effective_from": tpl.get("effective_from") or "",
                        "effective_to": tpl.get("effective_to") or "",
                        "amount": amount,
                        "status": "from_template",
                        "candidates": [],
                        "learned_from_task": tpl.get("learned_from_task") or template_source_task,
                    })
                    continue
                if tpl_treatment == "exclude":
                    mappings.append({
                        "source": source,
                        "source_level": source_level or tpl.get("source_level") or "",
                        "system_name": system_name or tpl.get("system_name") or "",
                        "key": key,
                        "display_name": display_name or tpl.get("display_name") or "",
                        "project_code": "",
                        "treatment": "exclude",
                        "reason": tpl.get("reason") or "",
                        "effective_from": tpl.get("effective_from") or "",
                        "effective_to": tpl.get("effective_to") or "",
                        "amount": amount,
                        "status": "from_template",
                        "candidates": [],
                        "learned_from_task": tpl.get("learned_from_task") or template_source_task,
                    })
                    continue

            # 2. Exact match on code or name (or explicit project_code_column)
            explicit_code = entry["project_codes"][0] if len(entry["project_codes"]) == 1 else ""
            code_match = (
                by_code.get(key)
                or by_code_fold.get(key.casefold())
                or (by_code.get(explicit_code) if explicit_code else None)
            )
            if code_match is not None:
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": code_match["code"],
                    "treatment": "map",
                    "reason": "",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "exact",
                    "candidates": [],
                    "learned_from_task": None,
                })
                continue

            exact_names = by_name.get(key) or []
            if len(exact_names) == 1:
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": exact_names[0]["code"],
                    "treatment": "map",
                    "reason": "",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "exact",
                    "candidates": [],
                    "learned_from_task": None,
                })
                continue
            if len(exact_names) > 1:
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": "",
                    "treatment": "conflict",
                    "reason": f"标准项目中存在多个同名项目「{key}」，未自动合并，请人工选择",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "conflict",
                    "candidates": [
                        {"project_code": p["code"], "project_name": p["name"], "city": p["city"]}
                        for p in exact_names[:MAX_CANDIDATES]
                    ],
                    "learned_from_task": None,
                })
                continue

            # 3. Normalized name match
            norm_key = normalize_project_name(key)
            norm_matches = by_norm.get(norm_key) or [] if norm_key else []
            if len(norm_matches) == 1:
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": norm_matches[0]["code"],
                    "treatment": "map",
                    "reason": "",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "normalized",
                    "candidates": [],
                    "learned_from_task": None,
                })
                continue
            if len(norm_matches) > 1:
                mappings.append({
                    "source": source,
                    "source_level": source_level,
                    "system_name": system_name,
                    "key": key,
                    "display_name": display_name,
                    "project_code": "",
                    "treatment": "conflict",
                    "reason": f"「{key}」去掉前后缀后与多个标准项目重名，请人工选择",
                    "effective_from": "",
                    "effective_to": "",
                    "amount": amount,
                    "status": "conflict",
                    "candidates": [
                        {"project_code": p["code"], "project_name": p["name"], "city": p["city"]}
                        for p in norm_matches[:MAX_CANDIDATES]
                    ],
                    "learned_from_task": None,
                })
                continue

            # 4. Similarity candidates (difflib.SequenceMatcher, >= CANDIDATE_THRESHOLD, top 3, never auto-mapped)
            scored: list[tuple[float, dict[str, str]]] = []
            key_fold = key.casefold()
            for proj, norm_proj in norm_projects:
                ratio_norm = (
                    difflib.SequenceMatcher(None, norm_key, norm_proj).ratio()
                    if norm_key and norm_proj
                    else 0.0
                )
                ratio_raw = difflib.SequenceMatcher(None, key_fold, proj["name"].casefold()).ratio()
                score = max(ratio_norm, ratio_raw)
                if score >= CANDIDATE_THRESHOLD:
                    scored.append((score, proj))
            scored.sort(key=lambda item: (-item[0], item[1]["code"]))
            candidates = [
                {
                    "project_code": p["code"],
                    "project_name": p["name"],
                    "city": p["city"],
                    "score": round(score, 4),
                }
                for score, p in scored[:MAX_CANDIDATES]
            ]
            mappings.append({
                "source": source,
                "source_level": source_level,
                "system_name": system_name,
                "key": key,
                "display_name": display_name,
                "project_code": "",
                "treatment": "unmatched",
                "reason": "",
                "effective_from": "",
                "effective_to": "",
                "amount": amount,
                "status": "candidate" if candidates else "unmatched",
                "candidates": candidates,
                "learned_from_task": None,
            })

    # 5. Template entries that did not appear in this period's sources -> absent_this_period
    for pair, tpl in template_mappings.items():
        if pair in seen_pairs:
            continue
        tpl_treatment = tpl.get("treatment")
        tpl_code = tpl.get("project_code") or ""
        if tpl_treatment == "map" and tpl_code not in by_code:
            continue
        mappings.append({
            "source": pair[0],
            "source_level": tpl.get("source_level") or "",
            "system_name": tpl.get("system_name") or "",
            "key": pair[1],
            "display_name": tpl.get("display_name") or "",
            "project_code": tpl_code if tpl_treatment == "map" else "",
            "treatment": tpl_treatment,
            "reason": tpl.get("reason") or "",
            "effective_from": tpl.get("effective_from") or "",
            "effective_to": tpl.get("effective_to") or "",
            "amount": None,
            "status": "absent_this_period",
            "candidates": [],
            "learned_from_task": tpl.get("learned_from_task") or template_source_task,
        })

    if len(mappings) > MAX_MAPPINGS:
        raise FoundryError(f"对应关系超过上限 {MAX_MAPPINGS:,} 行")
    return mappings


# --- store ------------------------------------------------------------------------------------


def _resolve_analysis(task_or_analysis: Any) -> AnalysisStore:
    if isinstance(task_or_analysis, AnalysisStore):
        return task_or_analysis
    if isinstance(task_or_analysis, Task):
        return AnalysisStore(task_or_analysis)
    task = getattr(task_or_analysis, "task", None)
    if isinstance(task, Task):
        return AnalysisStore(task)
    raise FoundryError("expected a Task or AnalysisStore")


class MasterMapStore:
    """Task-scoped 项目对照表 versions, proposals, confirmation and paginated reads."""

    def __init__(
        self,
        task: Task,
        *,
        snapshot_ids: list[str] | set[str] | None = None,
        session_id: str | None = None,
        actor: str | None = None,
    ) -> None:
        self.task = task
        self.analysis = AnalysisStore(task)
        self.allowed = None if snapshot_ids is None else set(snapshot_ids)
        self.session_id = session_id
        self.actor = resolve_source(actor)
        self.root = self.analysis._inside(self.analysis.root / "master_maps")
        self.versions_dir = self.analysis._inside(self.root / "versions")
        self.index_path = self.analysis._inside(self.root / "index.json")
        self.lock_path = self.analysis._inside(self.root / ".lock")

    # --- path & record IO ------------------------------------------------------------------------

    def _version_path(self, version_id: str) -> Path:
        _assert_id(version_id)
        return self.analysis._inside(self.versions_dir / f"{version_id}.json")

    def _read_version_file(self, path: Path) -> dict[str, Any]:
        self.analysis._inside(path)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FoundryError(f"项目对照表版本记录不可读：{path.name}") from exc
        if not isinstance(record, dict):
            raise FoundryError("项目对照表版本记录格式错误")
        check = dict(record)
        digest = check.pop("_integrity_hash", None)
        if not digest or digest != _hash(check) or record.get("task_id") != self.task.id:
            raise FoundryError("项目对照表版本记录完整性校验失败")
        if record.get("id") != path.stem:
            raise FoundryError("项目对照表版本编号与文件名不一致")
        return record

    def _write_immutable_version(self, record: dict[str, Any]) -> dict[str, Any]:
        """Write an immutable version JSON file; caller holds self.lock_path."""
        path = self._version_path(record["id"])
        if path.exists():
            raise FoundryError("项目对照表版本文件已存在，禁止覆盖")
        payload = {k: v for k, v in json_value(record).items() if k != "_integrity_hash"}
        payload["_integrity_hash"] = _hash(payload)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(path, payload)
        return payload

    def _read_index(self) -> dict[str, Any]:
        if not self.index_path.is_file():
            return {
                "schema_version": 1,
                "domain": INDEX_DOMAIN,
                "task_id": self.task.id,
                "latest_version_id": None,
                "latest_proposal_id": None,
                "current_confirmed_id": None,
                "version_ids": [],
                "confirmed_ids": [],
                "template_receipts": {},
            }
        try:
            record = json.loads(self.index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise FoundryError("项目对照表索引不可读") from exc
        check = dict(record) if isinstance(record, dict) else {}
        digest = check.pop("_integrity_hash", None)
        if not digest or digest != _hash(check) or record.get("task_id") != self.task.id:
            raise FoundryError("项目对照表索引完整性校验失败")
        return record

    def _write_index(self, index: dict[str, Any]) -> dict[str, Any]:
        payload = {k: v for k, v in json_value(index).items() if k != "_integrity_hash"}
        payload["_integrity_hash"] = _hash(payload)
        self.root.mkdir(parents=True, exist_ok=True)
        write_json_atomic(self.index_path, payload)
        return payload

    def versions(self) -> list[dict[str, Any]]:
        if not self.versions_dir.is_dir():
            return []
        rows = [self._read_version_file(path) for path in self.versions_dir.glob("*.json")]
        return sorted(rows, key=lambda r: (int(r.get("version", 0)), int(r.get("created_ns", 0)), str(r.get("created_at") or ""), r["id"]))

    def get_version(self, version_id: str) -> dict[str, Any]:
        path = self._version_path(version_id)
        if not path.is_file():
            raise FoundryError(f"找不到项目对照表版本：{version_id}")
        return self._read_version_file(path)

    def _refuse_child_session(self, action: str) -> None:
        if not self.session_id:
            return
        session = next((row for row in self.task.sessions() if row.get("session_id") == self.session_id), None)
        if session and session.get("parent_session_id"):
            raise FoundryError(f"子会话只读，不能{action}；请返回父会话操作")

    def _manager_window_only(self, action: str) -> None:
        if self.session_id:
            raise FoundryError(f"{action}只能在经理窗口里执行，不能从会话调用")
        if self.actor != MANAGER:
            raise FoundryError(f"只有经理可以{action}")

    # --- propose ---------------------------------------------------------------------------------

    def propose(self, spec: Any) -> dict[str, Any]:
        self._refuse_child_session("提议项目对照表")
        if not isinstance(spec, dict):
            raise FoundryError("propose spec must be a JSON object")

        origin = str(spec.get("origin") or "propose").strip()
        if origin not in {"propose", "excel_import"}:
            origin = "propose"

        can_learn = learns(self.task)
        template_id = str(spec.get("template_id") or "").strip() or None
        template_header: dict[str, Any] | None = None
        template_latest: dict[str, Any] | None = None
        template_skipped_reason: str | None = None

        if template_id:
            if not can_learn:
                template_skipped_reason = "reference_task"
                template_id = None
            else:
                shelf = shelf_for(self.task)
                template_header = shelf.read(template_id)
                if template_header.get("disabled"):
                    raise FoundryError("所选项目对照表模板已停用，请先启用或选择其他模板")
                template_latest = shelf.latest(template_id)

        raw_sources = spec.get("sources")
        has_sources = isinstance(raw_sources, list) and len(raw_sources) > 0
        raw_projects = spec.get("standard_projects")
        raw_mappings = spec.get("mappings")

        if not has_sources and raw_mappings is None and raw_projects is None:
            raise FoundryError("提议项目对照表需要提供 sources，或直接提供 standard_projects / mappings")

        source_descriptors: list[dict[str, Any]] = []
        extracted: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        contract_entries: list[dict[str, Any]] = []
        contract_has_code = False

        if has_sources:
            for item in raw_sources:
                if not isinstance(item, dict):
                    raise FoundryError("sources 的每一项必须是对象")
                src = normalize_source(item.get("source"))
                dataset_id = item.get("dataset_id")
                detail_id = item.get("detail_id")
                if dataset_id and detail_id:
                    raise FoundryError("每个来源只能指定 dataset_id 或 detail_id 之一")
                if not dataset_id and not detail_id:
                    raise FoundryError(f"来源「{SOURCE_LABELS.get(src, src)}」必须提供 dataset_id 或 detail_id")
                if dataset_id:
                    ds_id = _assert_id(str(dataset_id))
                    if self.allowed is not None and ds_id not in self.allowed:
                        # Out-of-scope source: return count only, never leak keys.
                        count = _count_dataset_keys(self.analysis, ds_id, item.get("key_column"))
                        source_descriptors.append({
                            "source": src,
                            "dataset_id": ds_id,
                            "out_of_scope": True,
                            "key_count": count,
                        })
                        continue
                    entries, desc = _extract_from_dataset(self.analysis, item, src)
                else:
                    entries, desc = _extract_from_detail(self.task, item, src)
                source_descriptors.append(desc)
                extracted.append((desc, entries))
                if src == "contract":
                    contract_entries = entries
                    contract_has_code = bool(item.get("project_code_column"))

        # Assemble standard_projects
        if raw_projects is not None:
            standard_projects = _clean_projects(raw_projects)
        elif template_latest is not None:
            tpl_projects = ((template_latest.get("content") or {}).get("standard_projects")) or []
            standard_projects = _clean_projects(tpl_projects)
        elif contract_entries:
            standard_projects = _build_projects_from_contract(contract_entries, has_code_column=contract_has_code)
        else:
            standard_projects = []

        # Assemble mappings
        if has_sources and raw_mappings is None:
            mappings = _match_entries(extracted, standard_projects, template_latest)
        else:
            mappings = _clean_mappings(raw_mappings)
            # If template_latest exists on direct mappings, fill learned_from_task when unchanged.
            if template_latest is not None:
                tpl_map = {
                    (r.get("source"), r.get("key")): r
                    for r in ((template_latest.get("content") or {}).get("mappings") or [])
                }
                for row in mappings:
                    if row.get("learned_from_task"):
                        continue
                    prior = tpl_map.get((row["source"], row["key"]))
                    if prior and prior.get("treatment") == row["treatment"] and prior.get("project_code") == row["project_code"]:
                        row["learned_from_task"] = prior.get("learned_from_task") or template_latest.get("source_task_id")

        content_hash = compute_content_hash(standard_projects, mappings)
        summary, unmatched_items = _summarize(standard_projects, mappings, source_descriptors)
        validation_issues = _validate_for_confirmation(standard_projects, mappings)

        with exclusive(self.lock_path, timeout=15):
            index = self._read_index()
            existing_versions = self.versions()
            next_number = (existing_versions[-1]["version"] + 1) if existing_versions else 1
            version_id = uuid.uuid4().hex
            record = {
                "id": version_id,
                "version_id": version_id,
                "task_id": self.task.id,
                "schema_version": 1,
                "domain": VERSION_DOMAIN,
                "version": next_number,
                "kind": "proposal",
                "status": "proposed",
                "origin": origin,
                "created_at": now_iso(),
                "created_ns": time.time_ns(),
                "created_by": self.actor,
                "session_id": self.session_id,
                "parent_version_id": index.get("latest_version_id"),
                "confirmed_from_version_id": None,
                "confirmed_by": None,
                "confirmed_at": None,
                "template_id": template_id,
                "template_name": (template_header or {}).get("name") or "",
                "template_version": (template_latest or {}).get("version"),
                "content_hash": content_hash,
                "content": {
                    "standard_projects": standard_projects,
                    "mappings": mappings,
                },
                "sources": source_descriptors,
                "summary": summary,
                "unmatched_items": unmatched_items,
                "validation_issues": validation_issues,
            }
            stored = self._write_immutable_version(record)
            index["latest_version_id"] = version_id
            index["latest_proposal_id"] = version_id
            index["version_ids"] = [*index.get("version_ids", []), version_id]
            self._write_index(index)

        return {
            "version_id": stored["id"],
            "id": stored["id"],
            "version": stored["version"],
            "status": "proposed",
            "origin": stored["origin"],
            "content_hash": stored["content_hash"],
            "created_at": stored["created_at"],
            "created_by": stored["created_by"],
            "template_id": stored["template_id"],
            "template_name": stored["template_name"],
            "template_version": stored["template_version"],
            **({"template_skipped_reason": template_skipped_reason} if template_skipped_reason else {}),
            "summary": stored["summary"],
            "counts": stored["summary"]["counts"],
            "by_source": stored["summary"]["by_source"],
            "unmatched_items": stored["unmatched_items"],
            "validation_issues": stored["validation_issues"],
            "standard_projects": standard_projects,
            "mappings": mappings,
        }

    # --- confirm ---------------------------------------------------------------------------------

    def confirm(self, spec: Any) -> dict[str, Any]:
        self._manager_window_only("确认项目对照表")
        if not isinstance(spec, dict):
            raise FoundryError("confirm spec must be a JSON object")

        version_id = str(spec.get("version_id") or "").strip()
        content_hash = str(spec.get("content_hash") or "").strip()
        if not version_id or not content_hash:
            raise FoundryError("确认项目对照表必须提供 version_id 和 content_hash")
        _assert_id(version_id)

        can_learn = learns(self.task)
        save_template_flag = spec.get("save_template", True)
        explicit_template_id = spec.get("template_id")
        template_id = str(explicit_template_id).strip() if isinstance(explicit_template_id, str) and explicit_template_id.strip() else None
        template_name = str(spec.get("template_name") or "").strip() or None
        template_scope = str(spec.get("template_scope") or "").strip()
        settings = spec.get("settings")
        if settings is not None and not isinstance(settings, dict):
            raise FoundryError("settings 必须是 JSON 对象")

        reused = False
        reused_snapshot = False
        with exclusive(self.lock_path, timeout=15):
            index = self._read_index()
            target = self.get_version(version_id)
            if target.get("content_hash") != content_hash:
                raise FoundryError("对照表内容哈希与目标版本不符，可能已被修改，请刷新后重试")

            current_confirmed_id = index.get("current_confirmed_id")
            current_confirmed = self.get_version(current_confirmed_id) if current_confirmed_id else None
            latest_id = index.get("latest_version_id")

            # Idempotent retry of the exact same confirmation (still latest in the task).
            is_same_confirmed_retry = (
                current_confirmed is not None
                and latest_id == current_confirmed["id"]
                and current_confirmed["content_hash"] == content_hash
                and (
                    current_confirmed["id"] == version_id
                    or current_confirmed.get("confirmed_from_version_id") == version_id
                )
                and self._snapshot_matches(current_confirmed)
            )
            if is_same_confirmed_retry:
                confirmed_record = current_confirmed
                reused = True
                reused_snapshot = True
            else:
                if latest_id != version_id:
                    raise FoundryError("该提议版本已被更新的提议或确认取代，请刷新后确认最新版本")
                if target.get("kind") == "confirmation":
                    # Already confirmed as latest, and snapshot check above failed -> re-verify/refuse
                    if not self._snapshot_matches(target):
                        raise FoundryError("该已确认版本的快照文件已损坏或丢失，请重新提议并确认")
                    confirmed_record = target
                    reused = True
                    reused_snapshot = True
                else:
                    content = target.get("content") or {}
                    standard_projects = _clean_projects(content.get("standard_projects") or [])
                    mappings = _clean_mappings(content.get("mappings") or [])
                    recomputed_hash = compute_content_hash(standard_projects, mappings)
                    if recomputed_hash != content_hash:
                        raise FoundryError("对照表版本内容哈希校验不一致，拒绝确认")

                    validation_errors = _validate_for_confirmation(standard_projects, mappings)
                    if validation_errors:
                        messages = "；".join(item["message"] for item in validation_errors[:5])
                        raise FoundryError(f"对照表存在阻塞项，无法确认：{messages}")

                    # Pre-validate target template before filing snapshot/version.
                    target_template_id = template_id
                    if target_template_id is None and save_template_flag and "template_id" not in spec and not template_name:
                        target_template_id = target.get("template_id")
                    if can_learn and save_template_flag and target_template_id:
                        shelf = shelf_for(self.task)
                        hdr = shelf.read(target_template_id)
                        if hdr.get("disabled"):
                            raise FoundryError("所选项目对照表模板已停用，请先启用或选择其他模板")

                    existing_versions = self.versions()
                    next_number = (existing_versions[-1]["version"] + 1) if existing_versions else 1
                    confirmed_id = uuid.uuid4().hex
                    summary, unmatched_items = _summarize(standard_projects, mappings, target.get("sources"))

                    # Reuse an existing confirmed snapshot with the same content_hash if still intact.
                    prior_snap = self._reusable_snapshot_by_hash(content_hash)
                    if prior_snap is not None:
                        snapshot_dataset_id = prior_snap["snapshot_dataset_id"]
                        snapshot_source_hash = prior_snap["snapshot_source_hash"]
                        snapshot_row_count = prior_snap.get("snapshot_row_count", 0)
                        reused_snapshot = True
                    else:
                        csv_bytes, row_count = self._build_snapshot_csv(
                            standard_projects, mappings, version_id=confirmed_id, content_hash=content_hash
                        )
                        dataset = self._file_snapshot(
                            csv_bytes,
                            version_id=confirmed_id,
                            version_number=next_number,
                            content_hash=content_hash,
                        )
                        snapshot_dataset_id = dataset["id"]
                        snapshot_source_hash = dataset["source_hash"]
                        snapshot_row_count = row_count

                    now = now_iso()
                    confirmed_record = self._write_immutable_version({
                        "id": confirmed_id,
                        "version_id": confirmed_id,
                        "task_id": self.task.id,
                        "schema_version": 1,
                        "domain": VERSION_DOMAIN,
                        "version": next_number,
                        "kind": "confirmation",
                        "status": "confirmed",
                        "origin": "confirm",
                        "created_at": now,
                        "created_ns": time.time_ns(),
                        "created_by": MANAGER,
                        "session_id": None,
                        "parent_version_id": target["id"],
                        "confirmed_from_version_id": target["id"],
                        "confirmed_by": MANAGER,
                        "confirmed_at": now,
                        "template_id": template_id or (target.get("template_id") if save_template_flag and "template_id" not in spec and not template_name else None),
                        "template_name": template_name or target.get("template_name") or "",
                        "template_version": None,
                        "content_hash": content_hash,
                        "content": {
                            "standard_projects": standard_projects,
                            "mappings": mappings,
                        },
                        "sources": target.get("sources") or [],
                        "summary": summary,
                        "unmatched_items": unmatched_items,
                        "snapshot_dataset_id": snapshot_dataset_id,
                        "snapshot_source_hash": snapshot_source_hash,
                        "snapshot_row_count": snapshot_row_count,
                    })
                    index["latest_version_id"] = confirmed_id
                    index["current_confirmed_id"] = confirmed_id
                    index["version_ids"] = [*index.get("version_ids", []), confirmed_id]
                    index["confirmed_ids"] = [*index.get("confirmed_ids", []), confirmed_id]
                    self._write_index(index)

        # Outside master-map lock: widen top-level sessions and file template shelf version.
        _widen_top_level_sessions(self.task, confirmed_record["snapshot_dataset_id"])

        template_result: dict[str, Any] | None = None
        if can_learn and save_template_flag:
            effective_tpl_id = template_id
            if effective_tpl_id is None and not template_name and "template_id" not in spec:
                effective_tpl_id = confirmed_record.get("template_id")
            if effective_tpl_id or template_name:
                template_result = self._commit_to_template_shelf(
                    confirmed_record,
                    template_id=effective_tpl_id,
                    template_name=template_name,
                    template_scope=template_scope,
                    settings=settings,
                )
                with exclusive(self.lock_path, timeout=15):
                    index = self._read_index()
                    receipts = dict(index.get("template_receipts") or {})
                    receipts[confirmed_record["id"]] = {
                        "template_id": template_result["template"]["id"],
                        "template_name": template_result["template"]["name"],
                        "template_version": template_result["version"]["version"],
                    }
                    index["template_receipts"] = receipts
                    self._write_index(index)

        dataset = self.analysis.read_dataset(confirmed_record["snapshot_dataset_id"])
        return {
            "version_id": confirmed_record["id"],
            "id": confirmed_record["id"],
            "version": confirmed_record["version"],
            "status": "confirmed",
            "confirmed_by": confirmed_record["confirmed_by"],
            "confirmed_at": confirmed_record["confirmed_at"],
            "confirmed_from_version_id": confirmed_record["confirmed_from_version_id"],
            "content_hash": confirmed_record["content_hash"],
            "snapshot_dataset_id": confirmed_record["snapshot_dataset_id"],
            "snapshot_source_hash": confirmed_record["snapshot_source_hash"],
            "snapshot_row_count": confirmed_record.get("snapshot_row_count", 0),
            "dataset": {k: dataset.get(k) for k in ("id", "name", "source_hash", "row_count")},
            "summary": confirmed_record["summary"],
            "unmatched_items": confirmed_record.get("unmatched_items") or [],
            "template": template_result,
            "reused": reused,
            "reused_snapshot": reused_snapshot,
        }

    def _commit_to_template_shelf(
        self,
        confirmed_record: dict[str, Any],
        *,
        template_id: str | None,
        template_name: str | None,
        template_scope: str,
        settings: dict[str, Any] | None,
    ) -> dict[str, Any]:
        shelf = shelf_for(self.task)
        if template_id:
            header = shelf.read(template_id)
        else:
            header = shelf.create(
                template_name,
                template_scope,
                source_task_id=self.task.id,
                created_for_version=confirmed_record["id"],
            )
            template_id = header["id"]

        content = confirmed_record.get("content") or {}
        settled_mappings = [
            {
                "source": m["source"],
                "source_level": m.get("source_level") or "",
                "system_name": m.get("system_name") or "",
                "key": m["key"],
                "display_name": m.get("display_name") or "",
                "project_code": m.get("project_code") or "",
                "treatment": m["treatment"],
                "reason": m.get("reason") or "",
                "effective_from": m.get("effective_from") or "",
                "effective_to": m.get("effective_to") or "",
            }
            for m in (content.get("mappings") or [])
            if m.get("treatment") in {"map", "exclude"}
        ]
        tpl_content = {
            "standard_projects": content.get("standard_projects") or [],
            "mappings": settled_mappings,
        }
        tpl_version = shelf.add_version(
            template_id,
            content=tpl_content,
            content_hash=confirmed_record["content_hash"],
            source_task_id=self.task.id,
            source_version_id=confirmed_record["id"],
        )
        if settings is not None:
            header = shelf.save_settings(template_id, settings)
        else:
            header = shelf.read(template_id)
        return {
            "template": public_template(shelf, header, include_settings=True),
            "version": {
                "version": tpl_version["version"],
                "created_at": tpl_version.get("created_at"),
                "source_task_id": tpl_version.get("source_task_id"),
                "source_version_id": tpl_version.get("source_version_id"),
                "content_hash": tpl_version.get("content_hash"),
            },
        }

    def _snapshot_matches(self, record: dict[str, Any]) -> bool:
        ds_id = record.get("snapshot_dataset_id")
        expected_hash = record.get("snapshot_source_hash")
        if not ds_id or not expected_hash:
            return False
        try:
            dataset = self.analysis.read_dataset(ds_id)
        except FoundryError:
            return False
        return dataset.get("source_hash") == expected_hash

    def _reusable_snapshot_by_hash(self, content_hash: str) -> dict[str, Any] | None:
        for row in reversed(self.versions()):
            if (
                row.get("kind") == "confirmation"
                and row.get("confirmed_by") == MANAGER
                and row.get("content_hash") == content_hash
                and self._snapshot_matches(row)
            ):
                return row
        return None

    def _build_snapshot_csv(
        self,
        standard_projects: list[dict[str, str]],
        mappings: list[dict[str, Any]],
        *,
        version_id: str,
        content_hash: str,
    ) -> tuple[bytes, int]:
        """Build canonical CSV bytes containing strictly whitelisted columns (no personal info)."""
        projects_by_code = {p["code"]: p for p in standard_projects}
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(SNAPSHOT_COLUMNS)
        row_count = 0
        for row in sorted(mappings, key=lambda m: (m["source"], m["key"])):
            treatment = row["treatment"]
            if treatment not in {"map", "exclude"}:
                continue
            code = row.get("project_code") or "" if treatment == "map" else ""
            proj = projects_by_code.get(code) or {}
            writer.writerow([
                row["source"],
                row.get("source_level") or "",
                row.get("system_name") or "",
                row["key"],
                row.get("display_name") or "",
                treatment,
                code,
                proj.get("name") or "",
                proj.get("city") or "",
                proj.get("format") or "",
                row.get("reason") or "",
                row.get("effective_from") or "",
                row.get("effective_to") or "",
                version_id,
                content_hash,
            ])
            row_count += 1
        return buffer.getvalue().encode("utf-8"), row_count

    def _file_snapshot(
        self,
        csv_bytes: bytes,
        *,
        version_id: str,
        version_number: int,
        content_hash: str,
    ) -> dict[str, Any]:
        staging = self.analysis._inside(self.root / f".staging-{uuid.uuid4().hex}")
        staging.mkdir(parents=True, exist_ok=False)
        try:
            path = staging / f"master_map_v{version_number}_{version_id[:8]}.csv"
            path.write_bytes(csv_bytes)
            column_types = {col: "VARCHAR" for col in SNAPSHOT_COLUMNS}
            meta = {
                "kind": KIND,
                "column_types": column_types,
                KIND: {
                    "version_id": version_id,
                    "version": version_number,
                    "content_hash": content_hash,
                    "master_map_version": MASTER_MAP_VERSION,
                },
            }
            return self.analysis.add_dataset(
                path,
                name="项目对照表",
                metadata=meta,
                allow_duplicate=True,
            )
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    # --- state (filtered, searched, paginated) ---------------------------------------------------

    def state(self, spec: dict[str, Any] | None = None) -> dict[str, Any]:
        spec = spec or {}
        if not isinstance(spec, dict):
            raise FoundryError("state spec must be a JSON object")

        filter_name = str(spec.get("filter") or "all").strip().casefold()
        if filter_name not in FILTERS:
            raise FoundryError(f"不支持的筛选条件「{filter_name}」，可选：{', '.join(sorted(FILTERS))}")

        source_filter = spec.get("source")
        if source_filter not in (None, ""):
            source_filter = normalize_source(source_filter)
        else:
            source_filter = None

        search_text = str(spec.get("search") or "").strip()
        offset = spec.get("offset", 0)
        limit = spec.get("limit", DEFAULT_LIMIT)
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise FoundryError("offset 必须是非负整数")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
            raise FoundryError(f"limit 必须是 1 到 {MAX_LIMIT} 的整数")

        requested_version_id = str(spec.get("version_id") or "").strip() or None
        requested_template_id = str(spec.get("template_id") or "").strip() or None

        index = self._read_index()
        all_versions = self.versions()
        by_id = {v["id"]: v for v in all_versions}
        latest_version = by_id.get(index.get("latest_version_id")) if index.get("latest_version_id") else (all_versions[-1] if all_versions else None)
        confirmed_version = by_id.get(index.get("current_confirmed_id")) if index.get("current_confirmed_id") else None
        active_version = by_id.get(requested_version_id) if requested_version_id else latest_version
        if requested_version_id and active_version is None:
            raise FoundryError(f"找不到项目对照表版本：{requested_version_id}")

        if latest_version is None:
            overall_status = "none"
        elif confirmed_version is not None and latest_version["id"] == confirmed_version["id"]:
            overall_status = "confirmed"
        else:
            overall_status = "proposed"

        can_learn = learns(self.task)
        shelf = shelf_for(self.task) if can_learn else None
        include_settings = self.actor == MANAGER and not self.session_id
        templates = (
            [public_template(shelf, h, include_settings=include_settings) for h in shelf.list()]
            if shelf is not None
            else []
        )

        receipts = index.get("template_receipts") or {}
        selected_template_id = (
            requested_template_id
            or ((receipts.get(active_version["id"]) or {}).get("template_id") if active_version else None)
            or (active_version.get("template_id") if active_version else None)
        )
        selected_template = None
        if selected_template_id and shelf is not None:
            try:
                selected_template = public_template(shelf, shelf.read(selected_template_id), include_settings=include_settings)
            except FoundryError:
                selected_template = None

        if active_version is None:
            return {
                "schema_version": 1,
                "task_id": self.task.id,
                "status": "none",
                "current_version": None,
                "confirmed_version": None,
                "latest_proposal": None,
                "snapshot_dataset_id": None,
                "standard_projects": [],
                "template": selected_template,
                "templates": templates,
                "learns_template": can_learn,
                "by_source": [],
                "counts": {
                    "total": 0, "mapped": 0, "pending": 0, "candidate": 0,
                    "conflict": 0, "needs_allocation": 0, "unmatched": 0,
                    "excluded": 0, "absent": 0, "project_count": 0, "unmatched_amount": "0.00",
                },
                "filter": filter_name,
                "source_filter": source_filter,
                "search": search_text,
                "offset": offset,
                "limit": limit,
                "total": 0,
                "has_more": False,
                "items": [],
            }

        content = active_version.get("content") or {}
        standard_projects = list(content.get("standard_projects") or [])
        all_mappings = list(content.get("mappings") or [])
        sources_meta = list(active_version.get("sources") or [])

        # Enforce session snapshot scope: out-of-scope sources hide all their keys and return count only.
        out_of_scope_sources: set[str] = set()
        visible_descriptors: list[dict[str, Any]] = []
        if self.allowed is not None:
            for desc in sources_meta:
                src = desc.get("source")
                ds_id = desc.get("dataset_id")
                if desc.get("out_of_scope"):
                    out_of_scope_sources.add(src)
                    visible_descriptors.append({
                        "source": src,
                        "out_of_scope": True,
                        "key_count": int(desc.get("key_count") or 0),
                    })
                elif ds_id and ds_id not in self.allowed:
                    out_of_scope_sources.add(src)
                    key_count = sum(1 for m in all_mappings if m.get("source") == src)
                    if not key_count:
                        key_count = int(desc.get("key_count") or 0)
                    visible_descriptors.append({
                        "source": src,
                        "out_of_scope": True,
                        "key_count": key_count,
                    })
                else:
                    visible_descriptors.append(desc)
        else:
            visible_descriptors = sources_meta

        visible_mappings = [m for m in all_mappings if m.get("source") not in out_of_scope_sources]
        if "contract" in out_of_scope_sources:
            referenced_codes = {
                m.get("project_code")
                for m in visible_mappings
                if m.get("project_code")
            } | {
                c.get("project_code")
                for m in visible_mappings
                for c in (m.get("candidates") or [])
                if isinstance(c, dict) and c.get("project_code")
            }
            visible_projects = [p for p in standard_projects if p["code"] in referenced_codes]
        else:
            visible_projects = standard_projects
        visible_summary, _ = _summarize(visible_projects, visible_mappings, visible_descriptors)
        proj_lookup = {p["code"]: p for p in visible_projects}

        filtered = [
            row
            for row in visible_mappings
            if _matches_filter(row, filter_name)
            and (source_filter is None or row.get("source") == source_filter)
            and _matches_search(row, search_text, proj_lookup)
        ]
        filtered.sort(key=_item_sort_key)
        page = [
            {
                **row,
                "source_label": SOURCE_LABELS.get(row["source"], row["source"]),
                "treatment_label": TREATMENT_LABELS.get(row["treatment"], row["treatment"]),
                "status_label": STATUS_LABELS.get(row.get("status") or "", row.get("status") or ""),
                "project_name": (proj_lookup.get(row.get("project_code") or "") or {}).get("name") or "",
            }
            for row in filtered[offset : offset + limit]
        ]

        latest_proposal = None
        if latest_version and latest_version.get("kind") == "proposal":
            latest_proposal = _version_summary(latest_version, index, receipts)

        return {
            "schema_version": 1,
            "task_id": self.task.id,
            "status": overall_status,
            "current_version": _version_summary(active_version, index, receipts),
            "confirmed_version": _version_summary(confirmed_version, index, receipts) if confirmed_version else None,
            "latest_proposal": latest_proposal,
            "snapshot_dataset_id": confirmed_version.get("snapshot_dataset_id") if confirmed_version else None,
            "standard_projects": visible_projects,
            "template": selected_template,
            "templates": templates,
            "learns_template": can_learn,
            "by_source": visible_summary["by_source"],
            "counts": visible_summary["counts"],
            "filter": filter_name,
            "source_filter": source_filter,
            "search": search_text,
            "offset": offset,
            "limit": limit,
            "total": len(filtered),
            "has_more": offset + len(page) < len(filtered),
            "items": page,
        }


def _version_summary(record: dict[str, Any], index: dict[str, Any], receipts: dict[str, Any]) -> dict[str, Any]:
    current_confirmed_id = index.get("current_confirmed_id")
    latest_id = index.get("latest_version_id")
    if record["id"] == current_confirmed_id:
        eff_status = "confirmed"
    elif record["id"] == latest_id and record.get("kind") == "proposal":
        eff_status = "proposed"
    else:
        eff_status = "superseded"
    receipt = receipts.get(record["id"]) or {}
    return {
        "id": record["id"],
        "version_id": record["id"],
        "version": record["version"],
        "kind": record.get("kind"),
        "status": eff_status,
        "origin": record.get("origin"),
        "created_at": record.get("created_at"),
        "created_by": record.get("created_by"),
        "confirmed_by": record.get("confirmed_by"),
        "confirmed_at": record.get("confirmed_at"),
        "confirmed_from_version_id": record.get("confirmed_from_version_id"),
        "content_hash": record.get("content_hash"),
        "template_id": receipt.get("template_id") or record.get("template_id"),
        "template_name": receipt.get("template_name") or record.get("template_name") or "",
        "template_version": receipt.get("template_version") or record.get("template_version"),
        "snapshot_dataset_id": record.get("snapshot_dataset_id"),
        "snapshot_source_hash": record.get("snapshot_source_hash"),
        "snapshot_row_count": record.get("snapshot_row_count"),
        "counts": (record.get("summary") or {}).get("counts") or {},
    }


def _matches_filter(row: dict[str, Any], filter_name: str) -> bool:
    treatment = row.get("treatment")
    status = row.get("status")
    if filter_name == "all":
        return True
    if filter_name == "pending":
        return treatment in {"unmatched", "conflict", "needs_allocation"}
    if filter_name == "candidate":
        return treatment == "unmatched" and status == "candidate"
    if filter_name == "unmatched":
        return treatment == "unmatched" and status != "candidate"
    if filter_name == "conflict":
        return treatment in {"conflict", "needs_allocation"}
    if filter_name == "absent":
        return status == "absent_this_period"
    if filter_name == "excluded":
        return treatment == "exclude"
    if filter_name == "mapped":
        return treatment == "map"
    return True


def _matches_search(row: dict[str, Any], search: str, proj_lookup: dict[str, dict[str, str]]) -> bool:
    if not search:
        return True
    needle = search.casefold()
    proj = proj_lookup.get(row.get("project_code") or "") or {}
    fields = (
        row.get("key") or "",
        row.get("display_name") or "",
        row.get("project_code") or "",
        proj.get("name") or "",
        proj.get("city") or "",
        row.get("system_name") or "",
        row.get("reason") or "",
    )
    return any(needle in str(field).casefold() for field in fields)


def _item_sort_key(row: dict[str, Any]) -> tuple:
    amt = _parse_decimal(row.get("amount")) or Decimal(0)
    is_pending = row.get("treatment") in {"unmatched", "conflict", "needs_allocation"}
    unmatched_amt = abs(amt) if is_pending else Decimal(-1)
    return (-unmatched_amt, -abs(amt), str(row.get("key") or ""), str(row.get("source") or ""))


def _widen_top_level_sessions(task: Task, dataset_id: str) -> None:
    try:
        sessions = task.sessions()
    except FoundryError:
        return
    for row in sessions:
        if row.get("parent_session_id"):
            continue
        session_id = row.get("session_id")
        if not session_id:
            continue
        try:
            task.update_session_context(session_id, snapshot_ids=[dataset_id])
        except FoundryError:
            continue


# --- cross-module registry & contract_to_cash contract ----------------------------------------


def _confirmed_records(analysis: AnalysisStore) -> list[dict[str, Any]]:
    store = MasterMapStore(analysis.task)
    return [
        row
        for row in store.versions()
        if row.get("kind") == "confirmation"
        and row.get("confirmed_by") == MANAGER
        and row.get("snapshot_dataset_id")
        and row.get("snapshot_source_hash")
    ]


def confirmed_snapshot(task_or_analysis: Any, dataset_id: str) -> dict[str, Any] | None:
    """Return the confirmed master-map registration for ``dataset_id``, or None.

    Checks only the manager-confirmed version records under ``<task>/analysis/master_maps/versions/``
    and verifies the live dataset's ``source_hash`` against ``snapshot_source_hash``. Never trusts
    ``metadata.kind``.
    """
    if not isinstance(dataset_id, str) or not dataset_id.strip():
        return None
    analysis = _resolve_analysis(task_or_analysis)
    try:
        _assert_id(dataset_id)
    except FoundryError:
        return None
    matched = [row for row in _confirmed_records(analysis) if row.get("snapshot_dataset_id") == dataset_id]
    if not matched:
        return None
    record = matched[-1]
    try:
        dataset = analysis.read_dataset(dataset_id)
    except FoundryError:
        return None
    if dataset.get("source_hash") != record.get("snapshot_source_hash"):
        return None
    return record


def latest_confirmed_snapshot(task_or_analysis: Any) -> dict[str, Any] | None:
    """Return the task's latest manager-confirmed master-map registration (verified on disk), or None."""
    analysis = _resolve_analysis(task_or_analysis)
    confirmed = _confirmed_records(analysis)
    if not confirmed:
        return None
    record = confirmed[-1]
    try:
        dataset = analysis.read_dataset(record["snapshot_dataset_id"])
    except FoundryError:
        return None
    if dataset.get("source_hash") != record.get("snapshot_source_hash"):
        return None
    return record


def load_mapping_for_c2c(task_or_analysis: Any, dataset_id: str) -> dict[str, Any]:
    """Load a confirmed 项目对照表 snapshot into the structure ``calculate_contract_to_cash`` reads.

    Refuses any dataset not registered as a manager-confirmed snapshot (including forged metadata.kind).
    ``refs`` carry 1-based ``row_index`` and physical ``source_row = row_index + 1`` so ``drilldown_fact``
    lands on the exact CSV row.
    """
    analysis = _resolve_analysis(task_or_analysis)
    record = confirmed_snapshot(analysis, dataset_id)
    if record is None:
        raise FoundryError("这份资料不是已确认的项目对照表快照，请先由经理确认项目对照表")
    dataset = analysis.read_dataset(dataset_id)
    projects: dict[str, dict[str, str]] = {}
    for proj in ((record.get("content") or {}).get("standard_projects") or []):
        code = str(proj.get("code") or "").strip()
        if code:
            projects[code] = {
                "name": str(proj.get("name") or ""),
                "city": str(proj.get("city") or ""),
                "format": str(proj.get("format") or ""),
            }
    keys: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, row in enumerate(dataset.get("rows") or [], start=1):
        action = str(row.get("action") or "").strip()
        if action not in {"map", "exclude"}:
            continue
        source = str(row.get("source") or "").strip()
        key = str(row.get("source_key") or "").strip()
        if not source or not key:
            continue
        project_code = str(row.get("project_code") or "").strip() if action == "map" else ""
        if action == "map" and project_code and project_code not in projects:
            projects[project_code] = {
                "name": str(row.get("project_name") or ""),
                "city": str(row.get("city") or ""),
                "format": str(row.get("business_format") or ""),
            }
        keys[(source, key)] = {
            "project_id": project_code or None,
            "action": action,
            "reason": str(row.get("reason") or ""),
            "refs": [{"dataset_id": dataset_id, "row_index": idx, "source_row": idx + 1}],
        }
    return {
        "version": record,
        "projects": projects,
        "keys": keys,
    }


def master_map_staleness(task_or_analysis: Any, dataset_id: str) -> dict[str, Any]:
    """Judge whether a master-map snapshot is registered and still current."""
    analysis = _resolve_analysis(task_or_analysis)
    confirmed = _confirmed_records(analysis)
    matched = [row for row in confirmed if row.get("snapshot_dataset_id") == dataset_id]
    if not matched:
        return {
            "stale": True,
            "registered": False,
            "reasons": [{"code": "not_registered", "message": "这份资料不是已确认的项目对照表快照"}],
        }
    record = matched[-1]
    latest = confirmed[-1]
    reasons: list[dict[str, Any]] = []
    try:
        dataset = analysis.read_dataset(dataset_id)
    except FoundryError:
        reasons.append({"code": "snapshot_missing", "message": "项目对照表快照文件丢失或已损坏"})
    else:
        if dataset.get("source_hash") != record.get("snapshot_source_hash"):
            reasons.append({"code": "snapshot_hash_mismatch", "message": "项目对照表快照哈希与确认登记不符"})
    if latest["id"] != record["id"] and latest.get("snapshot_dataset_id") != dataset_id:
        reasons.append({
            "code": "newer_confirmed_version",
            "message": f"项目对照表已有更新的已确认版本（第 {latest['version']} 版）",
        })
    return {
        "stale": bool(reasons),
        "registered": True,
        "version_id": record["id"],
        "version": record["version"],
        "latest_version_id": latest["id"],
        "reasons": reasons,
    }


__all__ = [
    "FILTERS",
    "KIND",
    "MASTER_MAP_VERSION",
    "MAX_KEY_LEN",
    "MAX_MAPPINGS",
    "MAX_PROJECTS",
    "SNAPSHOT_COLUMNS",
    "SOURCES",
    "SOURCE_LABELS",
    "SOURCE_LEVELS",
    "SOURCE_LEVEL_LABELS",
    "STATUS_LABELS",
    "TREATMENTS",
    "TREATMENT_LABELS",
    "MasterMapStore",
    "compute_content_hash",
    "confirmed_snapshot",
    "latest_confirmed_snapshot",
    "load_mapping_for_c2c",
    "master_map_staleness",
    "normalize_project_name",
    "normalize_source",
    "normalize_source_level",
    "normalize_treatment",
]
