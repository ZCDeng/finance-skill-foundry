"""Server-side resolution of a Web turn, repeated at acceptance, dequeue and tool use."""
from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path

from fastapi import HTTPException

from foundry.analysis_visibility import thread
from foundry.context import resolve_context, web_period, web_snapshots
from foundry.errors import FoundryError, WindowBusy
from foundry.finance_basis import basis_state
from foundry.finance_service import FinanceStore
from foundry.identity import current
from foundry.web import turn_references
from foundry.web.routes.blobs import _signature

# Required and optional fields. No browser-provided amount, approval, scope or prompt.
_FIELDS = {
    "basis_comparison": ({"beforePeriodId"}, set()),
    "fact": ({"factId"}, set()),
    "run": ({"runId"}, {"row", "column"}),
    "dataset": ({"snapshotId"}, {"alias"}),
    "attachment": ({"path"}, set()),
    "issue": ({"issueId"}, {"revision"}),
    "governance": ({"groupId", "revision"}, set()),
    "collection_toolkit": ({"tool", "runId"}, {"index", "part"}),
    "collection": ({"runId"}, set()),
    "draft": ({"draftId"}, {"revision"}),
    "aging": ({"agingId", "group", "level", "filters"}, {"row"}),
}
_STALE = "资料、版本或权限已变化，请重新选择后发送"


def _invalid():
    raise FoundryError("引用参数无效，请重新选择")


def _string(value):
    return isinstance(value, str) and 0 < len(value) <= 256 and value.strip() and all(c.isprintable() for c in value)


def _reference(raw):
    if not isinstance(raw, dict) or not _string(kind := raw.get("kind")) or kind not in _FIELDS:
        _invalid()
    required, optional = _FIELDS[kind]
    if not required <= raw.keys() or raw.keys() - required - optional - {"kind", "label"}:
        _invalid()
    ref = {k: v for k, v in raw.items() if k != "label"}
    for key, value in ref.items():
        if key in ("row", "index") or key == "revision" and kind == "draft":
            if type(value) is not int or not 0 <= value < 2**31:
                _invalid()
        elif key == "filters":
            if (not isinstance(value, dict) or len(value) > 16
                    or any(not _string(k) or not (_string(v) or v == "") for k, v in value.items())):
                _invalid()
        elif not _string(value):
            _invalid()
    return ref


def intent(raw):
    if raw is None:
        return {}
    if not isinstance(raw, dict) or raw.keys() - {
        "periodResultId", "expectedContextRevision", "fingerprint", "refs", "scene", "shortcutId"
    }:
        _invalid()
    fields = {}
    for key, value in raw.items():
        if key == "expectedContextRevision":
            if type(value) is not int or not 1 <= value < 2**53:
                _invalid()
        elif key == "refs":
            if not isinstance(value, list) or len(value) > 32:
                _invalid()
            value = [_reference(ref) for ref in value]
        elif not _string(value):
            _invalid()
        fields[key] = value
    if len(_canonical(fields)) > 24576:
        _invalid()
    return fields


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def period(task, requested=None):
    window = web_period(task)
    wid = window["id"] if window else None
    if requested is not None and requested != wid:
        raise WindowBusy("请在任务当前有效的期间版本操作")
    return wid


def _versions(task, window, warnings):
    versions = {}
    if window:
        basis = basis_state(task, window)
        versions["basis"] = [basis["status"], basis["id"], (basis.get("proposal") or {}).get("id")]
        if basis["status"] != "confirmed":
            warnings.append("财务基数尚未确认，不能据此给出经营结论")
        elif basis.get("proposal"):
            warnings.append("财务基数有待审批的提案，本轮沿用已确认版本")
    from foundry import collection_budget, collection_toolkit
    from foundry.billing_detail import BillingDetailStore
    from foundry.data_issues import template_version
    from foundry.period_view import billing_inputs

    store = BillingDetailStore(task)
    inputs = billing_inputs(task, window) if window else {"details": store.list(), "caliber": store.caliber()}
    versions.update(
        details=[{k: d.get(k) for k in ("id", "database_sha256", "confirmation", "shards")}
                 for d in inputs["details"]],
        caliber=inputs["caliber"]["confirmed"],
        thresholds=collection_toolkit._active_thresholds(task).get("version"),
        budget=collection_budget.summary(task),
        effort=template_version(task, "催收成本与回收率"),
    )
    return versions


def receipt(bound):
    return {key: bound[key] for key in ("periodResultId", "scene", "fingerprint", "labels", "warnings") if key in bound}


def _build(user, task, params, *, ctx=None, fixed_ids=None):
    from foundry.agent_server.scenes import normalize

    if (user.var != task.store.var_root or user.organizations or user.role not in {"analyst", "manager"}
            or task.lifecycle_status() != "active"):
        raise HTTPException(403, "当前身份不能使用财务分析")
    scene = normalize(params.get("scene"), params.get("shortcutId"))
    refs = params.get("refs", [])
    aliases = [r["alias"].casefold() for r in refs if "alias" in r]
    if len(set(aliases)) != len(aliases):
        raise FoundryError("同一资料别名只能绑定一次")
    window = web_period(task)
    wid = window["id"] if window else None
    if params.get("periodResultId", wid) != wid:
        raise WindowBusy(_STALE)
    view, records = web_snapshots(task, window)
    datasets = {d["id"]: d for d in records}
    if ctx is not None:
        if (ctx.task_id != task.id or not set(ctx.snapshot_ids) <= datasets.keys()
                or params.get("expectedContextRevision", ctx.context_revision) != ctx.context_revision):
            raise WindowBusy(_STALE)
        # A tool may create a new snapshot. It becomes eligible on a new turn,
        # without changing the already accepted evidence or this turn's ceiling.
        if fixed_ids is not None and not set(fixed_ids) <= set(ctx.snapshot_ids):
            raise WindowBusy(_STALE)
        ids = set(ctx.snapshot_ids if fixed_ids is None else fixed_ids)
        datasets = {key: value for key, value in datasets.items() if key in ids}

    service = FinanceStore(task, snapshot_ids=datasets, actor=user.actor)
    sources = turn_references.Snapshots(service, records)
    labels, warnings, references = [], [], []
    versions = _versions(task, window, warnings)
    if not datasets:
        warnings.append("当前范围没有可见分析快照，不能据此判定没有异常")
    for ref in refs:
        try:
            resolved = turn_references.resolve(service, view, sources, ref)
        except WindowBusy:
            raise WindowBusy(_STALE) from None
        except (FoundryError, OSError, KeyError, ValueError, TypeError, IndexError):
            # Do not reveal inaccessible records, raw values or filesystem paths.
            if params.get("fingerprint"):
                raise WindowBusy(_STALE) from None
            raise FoundryError("所选引用不可用，请核对任务、期间和权限") from None
        labels.append(resolved["label"])
        warnings.extend(resolved["warnings"])
        references.append({"kind": ref["kind"], "evidence": resolved["evidence"]})
    if scene == "custom" and aliases and all(r["kind"] in ("dataset", "attachment") for r in refs):
        selected = {r["evidence"]["snapshotId"] for r in references}
        datasets = {key: datasets[key] for key in selected}
    bound = dict(scene=scene, labels=labels, warnings=list(dict.fromkeys(warnings)), references=references)
    if wid:
        bound["periodResultId"] = wid
    if params.get("shortcutId"):
        bound["shortcutId"] = params["shortcutId"]
    if len(_canonical(bound)) > 24576:
        raise FoundryError("引用内容过多，请减少选中项")
    selection = {k: v for k, v in params.items() if k not in ("fingerprint", "expectedContextRevision", "periodResultId")}
    snapshots = sorted((key, d["data_hash"], d["source_hash"]) for key, d in datasets.items())
    digest = hashlib.sha256(_canonical([task.id, user.role, selection, snapshots, versions, bound])).hexdigest()
    fingerprint = _signature(user, "assistant-context", digest, 0)
    if "fingerprint" in params and not hmac.compare_digest(params["fingerprint"].encode(), fingerprint.encode()):
        raise WindowBusy(_STALE)
    bound.update(fingerprint=fingerprint, snapshotIds=sorted(datasets))
    if sources.origin is not None:
        bound["_origin"] = sources.origin
    if ctx:
        bound.update(_sessionId=ctx.session_id, _intent={**selection, "fingerprint": fingerprint,
                     **({"periodResultId": wid} if wid else {})})
    return bound


def resolve(user, task, params, *, row=None, ctx=None, fixed_ids=None):
    """Apply the same identity and private-thread policy to requests and workers."""
    token = current.set(user)
    scope = thread.set(row)
    try:
        if row is not None and (ctx is None or row["taskId"] != task.id or row["sessionId"] != ctx.session_id):
            raise WindowBusy(_STALE)
        bound = _build(user, task, intent(params), ctx=ctx, fixed_ids=fixed_ids)
        wid = bound.get("periodResultId")
        if wid != period(task) or row is not None and row.get("periodResultId") != wid:
            raise WindowBusy(_STALE)
        return bound
    finally:
        thread.reset(scope)
        current.reset(token)


def recheck(root: Path, session_id: str, bound: dict) -> None:
    """A dispatcher call can run in an inherited child seat but never a different conversation."""
    if not bound:
        return
    from foundry.web.routes.agent import authorize

    user = current.get()
    if not user or user.var != root or not bound.get("_intent"):
        raise FoundryError(_STALE)
    try:
        sid = bound["_sessionId"]
        row = authorize(user, sid)
        ctx = resolve_context(root, session_id=sid)
        if session_id != sid and not any(
            s.get("parent_session_id") == sid and s["session_id"] == session_id for s in ctx.task.sessions()
        ):
            raise FoundryError(_STALE)
        actual = resolve(user, ctx.task, bound["_intent"], row=row, ctx=ctx, fixed_ids=bound["snapshotIds"])
        if any(bound.get(k) != v for k, v in actual.items()):
            raise FoundryError(_STALE)
    except (HTTPException, FoundryError, OSError, ValueError, KeyError, TypeError):
        raise FoundryError(_STALE) from None
