"""Read one immutable result window without changing the shared monthly task."""
from __future__ import annotations

from functools import cached_property

from foundry.analysis_visibility import PrivateAnalysis
from foundry.billing_detail import BillingDetailStore
from foundry.errors import FoundryError
from foundry.finance_basis import annotate, basis_state
from foundry.finance_close_status import _exceptions_block
from foundry.finance_controls import dataset_ids
from foundry.finance_service import FinanceStore
from foundry.overview import _collection_todo
from foundry.report_collaboration import publication
from foundry.structure_records import PENDING_ACKNOWLEDGEMENT, PENDING_CONFIRMATION


def billing_inputs(task, window):
    """Only metadata is frozen. The raw detail files and run records stay in one place."""
    store = BillingDetailStore(task)
    details = [row for row in store.list() if window.get("sample")
               or row.get("period_result_id") == window["id"]
               or not row.get("period_result_id") and not window.get("previous_id")]
    return {"details": details, "caliber": store.caliber()}


def billing_state(task, window):
    from foundry.period_result import read_json

    store = BillingDetailStore(task)
    runs = [r for r in store.runs() if window.get("sample") or r.get("period_result_id") == window["id"]]
    if window.get("sample") or task.meta().get("period_result_id") == window["id"]:
        inputs = billing_inputs(task, window)
    else:
        # Historical versions predating the freeze still have the immutable
        # input names and mappings on each run. Never substitute live settings.
        inputs = read_json(task.store.var_root / "period_results" / window["id"] / "billing.json",
                           {"details": [], "caliber": None})
    return {**inputs, "runs": runs}


class PeriodView:
    def __init__(self, service, window):
        self.service = service
        self.window = window
        self.analysis = service.analysis
        self.sample = bool(window.get("sample"))

    @cached_property
    def datasets(self):
        return self.analysis.published_datasets()

    @cached_property
    def bounds(self):
        # Old unbound notes did not carry a window id. Import attaches all
        # snapshots under the task lock, giving an unambiguous sequence range
        # even for revisions made in the same second. Bindings take precedence.
        ids = set(self.window["snapshot_ids"])
        start = min((d["seq"] for d in self.datasets if d["id"] in ids), default=None)
        end = next((d["seq"] for d in self.datasets if start is not None and d["seq"] > start
                    and (d.get("metadata") or {}).get("period_result_id") not in (None, self.window["id"])), None)
        return start, end

    @cached_property
    def allowed(self):
        return set(self.window["snapshot_ids"]) | {d["id"] for d in self.datasets if self._in_window(d)}

    @cached_property
    def active(self):
        basis = basis_state(self.service.task, self.window)
        return basis["id"] if basis["status"] == "confirmed" else None

    @cached_property
    def billing(self):
        return billing_state(self.service.task, self.window)

    def _in_window(self, row):
        if self.sample:
            return True
        owner = row.get("period_result_id")
        if owner:
            return owner == self.window["id"]
        start, end = self.bounds
        return start is not None and row.get("seq", 0) >= start and (end is None or row["seq"] < end)

    def includes(self, row):
        if self.sample:
            return True
        if row.get("period_result_id") and not self._in_window(row):
            return False
        sources = set((row.get("bindings") or {}).values())
        return sources <= self.allowed if sources else self._in_window(row)

    def _run(self, row):
        # AnalysisStore normally annotates against the live task. A historical
        # view must compare against the basis approved for that window.
        if not row.get("finance_basis_id"):
            return row
        copy = dict(row)
        copy.pop("basis_outdated", None)
        copy.pop("basis_label", None)
        return annotate(self.service.task, copy, self.active)

    def dashboard(self, *, public=False, run_ids=None):
        if self.sample:
            board = self.service._dashboard()
        else:
            board = next((b for b in reversed(self.service._list("dashboards")) if self._in_window(b)), None)
        if not board:
            return None
        cards = []
        readable = {}
        for card in board["cards"]:
            if public and card["state"] != "accepted":
                continue
            if run_ids is not None:
                if card["run_id"] not in run_ids:
                    continue
            else:
                try:
                    rid = card["run_id"]
                    if rid not in readable:
                        readable[rid] = self.includes(self.analysis.get_run(rid))
                    if not readable[rid]:
                        continue
                except PrivateAnalysis:
                    continue
            cards.append(card)
        return {**board, "cards": cards}

    def _drafts(self, drafts, run_ids=None):
        snapshots = {}
        for draft in drafts:
            if run_ids is not None and not set(draft.get("run_ids") or []) <= run_ids:
                continue
            try:
                sources = self.analysis.draft_snapshots(draft, cache=snapshots)
            except FoundryError:
                # A private parent or unavailable claim is never evidence of
                # membership in this window.
                continue
            if not sources <= self.allowed:
                continue
            if (not sources or draft.get("period_result_id")) and not self._in_window(draft):
                continue
            yield draft

    def reports(self, drafts=None):
        if drafts is None:
            drafts = self._drafts(self.analysis._list("drafts"))
        return sorted((r for d in drafts if (r := publication(self.analysis, d))), key=lambda r: r["seq"], reverse=True)

    def state(self):
        cache = {}
        state = self.analysis.state(self.allowed, cache=cache)
        state["datasets"] = [d for d in state["datasets"] if d["id"] in self.allowed]
        state["superseded_datasets"] = [sid for sid in state["superseded_datasets"] if sid in self.allowed]
        state["analyses"] = [a for a in state["analyses"] if self.includes(a)]
        state["requirements"] = [r for r in state["requirements"] if self.includes(r)]
        state["runs"] = [self._run(r) for r in state["runs"] if self.includes(r)]
        run_ids = {r["id"] for r in state["runs"]}
        state["evidence_checks"] = [c for c in state["evidence_checks"]
                                    if (c.get("location") or {}).get("run_id") in run_ids
                                    and set((c.get("bindings") or {}).values()) <= self.allowed]
        drafts = list(self._drafts(state["drafts"], run_ids))
        reports = self.reports(drafts)
        listed = {d["id"] for d in drafts}
        versions = {}
        state["completions"] = [r for r in self.analysis.completions_in_view(
            state["completions"], self.allowed, readable_ids=listed, versions=versions, cache=cache)
            if r and self.includes(r)]
        state["drafts"] = [self.analysis.draft_in_view(
            d, self.allowed, readable_ids=listed, versions=versions, cache=cache) for d in drafts]
        signed = {row["draft_id"]: row for row in reports}
        for draft in state["drafts"]:
            if receipt := signed.get(draft["id"]):
                draft.update(publication_status="published", published_by=receipt["published_by"],
                             published_at=receipt["published_at"], review_status="accepted")
        return state, self.dashboard(run_ids=run_ids), reports

    def calculation_options(self, state):
        """Supply only the fields needed by forms, using this view's snapshot ceiling."""
        scoped = FinanceStore(self.service.task, snapshot_ids={d["id"] for d in state["datasets"]},
                              actor=self.service.actor)
        contexts = [{key: row[key] for key in ("id", "name", "bindings", "scopes")}
                    for row in scoped._list("contexts") if row.get("bindings")]
        ids = {row["id"] for row in contexts}
        scenarios = []
        if ids:
            for row in scoped._list("scenarios"):
                if row["context_id"] in ids and row["kind"] in {"collection_health", "driver_model"}:
                    item = {k: row[k] for k in ("id", "context_id", "kind", "label", "created_at")}
                    item["template_id"] = (row.get("inputs") or {}).get("template_id")
                    scenarios.append(item)
        return {"contexts": contexts, "scenarios": scenarios}

    def collection(self):
        if not self.active:
            return False
        return any((r.get("period_result_id") == self.window["id"] and r.get("finance_basis_id") == self.active)
                   or (self.sample and not r.get("period_result_id"))
                   for r in self.billing["runs"])

    def progress(self, state, board, reports):
        task = self.service.task
        scoped = FinanceStore(task, snapshot_ids=self.allowed, actor=self.service.actor)
        controls = [row for row in scoped.finance_controls_list({})["controls"]
                    if set(dataset_ids(row["control"])) <= self.allowed and row.get("state") == "confirmed"]
        ran = any((row.get("result") or {}).get("status") in ("pass", "break", "error") for row in controls)
        differences = _exceptions_block(controls)
        # Pending external follow-up still belongs in the to-do list even
        # after the manager has recorded a disposition.
        breaks = [row for row in controls if (row.get("result") or {}).get("status") == "break"]
        decisions = sum(bool((row.get("issue") or {}).get("disposition")) for row in breaks)
        todo = [{"kind": "exceptions", "text": item["text"], "target": "controls"}
                for item in differences["items"] if item["blocking"]]
        structure = scoped._structure_reader()
        for d in state["datasets"]:
            if d["id"] in state["superseded_datasets"]:
                continue
            if structure(d["id"], verified=d) in (PENDING_CONFIRMATION, PENDING_ACKNOWLEDGEMENT):
                todo.append({"kind": "structure", "text": f"{d['name']} 的表结构等你确认", "target": "structure"})
        todo.extend(_collection_todo(task, state=self.billing))
        if any(c["state"] == "pinned" for c in (board or {}).get("cards", [])):
            todo.append({"kind": "review", "text": "看板卡片待认可", "target": "dashboard"})
        latest = next((d for d in reversed(state["drafts"]) if d.get("publication_status") != "archived"), None)
        if latest and not any(r["id"] == latest["id"] for r in reports) and latest.get("publication_status") != "published":
            todo.append({"kind": "review", "text": f"《{latest['title']}》待复核", "target": "drafts"})
        return {"task": {"id": task.id, "title": task.meta()["title"], "period": self.window["period"]},
                "reconciliation": {"differences": len(breaks), "decisions": decisions},
                "todo": todo, "blocks": [{"key": "controls", "label": "控制",
                                         "state": "done" if ran else "not_started"}, differences]}
