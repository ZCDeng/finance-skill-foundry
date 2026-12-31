"""Read the exact saved report and recheck its dependencies without changing the archive."""
from __future__ import annotations

from foundry.analysis import AnalysisStore
from foundry.analysis_visibility import thread
from foundry.context import web_period
from foundry.errors import FoundryError, WindowBusy
from foundry.finance_controls import superseded_snapshots
from foundry.finance_explanations import _facts_for_run
from foundry.finance_requirements import latest_requirements
from foundry.financial_evidence import recipe_run_ids
from foundry.identity import current

_MAX_REFS = 12
_UNAVAILABLE = "所选文稿修订不可用，请在当前任务和期间重新选择。"
_STALE = "文稿引用的资料已更新或来源无法核验，请按当前资料复算并生成新修订。"


def _has_evidence(draft):
    # The ordinary text editor can implicitly inherit the current requirements.
    # That alone does not make a note a financial report.
    return (any(draft.get(key) for key in ("run_ids", "fact_ids", "evidence_recipes", "consistency_sources"))
            or any(c.get("run_id") or c.get("dataset_id") for c in draft.get("claims", ()))
            or bool((draft.get("document") or {}).get("sources")))


def _current_view(store, period_result_id=None):
    from foundry.finance_service import FinanceStore
    from foundry.period_view import PeriodView

    window = web_period(store.task)
    if period_result_id is not None and (not window or window["id"] != period_result_id):
        raise WindowBusy(_UNAVAILABLE)
    if not window:
        return None
    return PeriodView(FinanceStore(store.task), window)


def _verified_runs(store, draft, view):
    allowed = view.allowed if view else None
    if view and not next(view._drafts([draft]), None):
        raise WindowBusy("文稿或引用来源不属于当前期间版本，请在新版复算后再引用。")
    if not _has_evidence(draft):
        return []

    snapshots = store.draft_snapshots(draft)
    hashes = {}
    if snapshots:
        datasets = view.datasets if view else store.published_datasets()
        replaced = superseded_snapshots(store.task, datasets, allowed=allowed)
        # A renamed sheet can still be derived from a replaced workbook.
        replaced.update(d["id"] for d in datasets if (d.get("metadata") or {}).get("derived_from") in replaced)
        if snapshots & replaced:
            raise WindowBusy(_STALE)
        for snapshot in snapshots:
            data = store.read_dataset(snapshot)
            hashes[snapshot] = (data["data_hash"], data["source_hash"])
    for source in (draft.get("document") or {}).get("sources", []):
        if store.read_report_source(source["id"])["source"]["sha256"] != source["sha256"]:
            raise WindowBusy(_STALE)

    if draft.get("requirements_id"):
        latest = latest_requirements(store, allowed)
        if not latest or latest["id"] != draft["requirements_id"]:
            raise WindowBusy("文稿引用的分析要求已有新版，请按新要求复核后生成修订。")

    facts = draft.get("fact_ids") or []
    if not all(isinstance(fid, str) for fid in facts):
        raise WindowBusy(_STALE)
    missing = set(facts)
    run_ids = list(dict.fromkeys([
        *draft["run_ids"],
        *(claim["run_id"] for claim in draft["claims"] if claim.get("run_id")),
        *recipe_run_ids(draft.get("evidence_recipes")),
    ]))
    for rid in run_ids:
        run = store.get_run(rid)
        if (run["id"] != rid or run["execution_status"] != "succeeded" or not run.get("output_hash")
                or (view and not view.includes(run))):
            raise WindowBusy(_STALE)
        if run.get("basis_outdated"):
            raise WindowBusy("文稿引用的经营分析基于旧财务基数，请按已确认的基数复算。")
        for alias, sid in run["bindings"].items():
            if hashes.get(sid) != (run.get("input_hashes", {}).get(alias), run.get("source_hashes", {}).get(alias)):
                raise WindowBusy(_STALE)
        if missing:
            missing.difference_update(fact["id"] for fact in _facts_for_run(run, {}))
    if missing:
        raise WindowBusy(_STALE)
    return run_ids


def check_publication(store, draft):
    """Run inside the publication lock. Source-free notes retain the normal review path."""
    if not _has_evidence(draft):
        return
    try:
        _verified_runs(store, draft, _current_view(store))
    except WindowBusy:
        raise
    except (FoundryError, OSError) as exc:
        raise WindowBusy(_STALE) from exc


def _session_snapshots(task):
    user = current.get()
    if user and (user.var != task.store.var_root or user.organizations or user.role not in {"manager", "analyst"}):
        raise FoundryError(_UNAVAILABLE)
    scope = thread.get()
    if scope is None:
        return None
    if scope.get("taskId") != task.id:
        raise FoundryError(_UNAVAILABLE)
    session = next((s for s in task.sessions() if s["session_id"] == scope.get("sessionId")), None)
    if not session:
        raise FoundryError(_UNAVAILABLE)
    return set(session.get("snapshot_ids") or [])


def resolve(task, ref: dict, *, period_result_id: str | None = None) -> dict:
    """Use the immutable record sequence as revision, never the current list position."""
    from foundry.report_collaboration import publication

    if not isinstance(ref, dict) or ref.get("kind") != "draft":
        raise FoundryError(_UNAVAILABLE)
    allowed = _session_snapshots(task)
    store = AnalysisStore(task)
    try:
        draft = store.get_draft(ref.get("draftId"))
        if draft["id"] != ref["draftId"] or not store.draft_readable(draft, allowed):
            raise FoundryError(_UNAVAILABLE)
        if "revision" in ref and (type(ref["revision"]) is not int or ref["revision"] != draft["seq"]):
            raise FoundryError(_UNAVAILABLE)
        view = _current_view(store, period_result_id)
        run_ids = _verified_runs(store, draft, view)
        signed = publication(store, draft)
        children = (d for d in store._list("drafts")
                    if d.get("parent_id") == draft["id"] and store.draft_readable(d, allowed))
        newer = next(view._drafts(children) if view else children, None)
    except WindowBusy:
        raise
    except (FoundryError, OSError):
        raise FoundryError(_UNAVAILABLE) from None

    warnings = ["所选修订已有新版。本轮只引用所选稿，修改前请先比较新版。"] if newer else []
    facts = draft.get("fact_ids") or []
    if not run_ids:
        warnings.append("此稿未绑定计算运行，不能据此认定数字已核实。")
    if len(run_ids) > _MAX_REFS or len(facts) > _MAX_REFS:
        warnings.append("引用较多，仅展示部分编号。请按所选修订核对完整引用。")
    return {
        "label": f"文稿修订 {draft['seq']} · {draft['id'][:8]}",
        "evidence": {
            "draftId": draft["id"], "revision": draft["seq"], "contentHash": draft["content_hash"],
            "published": signed is not None, "requirementsId": draft.get("requirements_id") if run_ids else None,
            "runIds": run_ids[:_MAX_REFS], "runCount": len(run_ids),
            "factIds": facts[:_MAX_REFS], "factCount": len(facts), "claimCount": len(draft["claims"]),
        },
        "warnings": warnings,
    }
