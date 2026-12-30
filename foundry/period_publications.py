"""Read-only period cards. The signed projection never copies a topic's raw dataset."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import uuid

from foundry import dashboards
from foundry.analysis import _hash
from foundry.dashboard_snapshot import accepted, ranked
from foundry.errors import FoundryError
from foundry.period_result import read_json


def _numeric(value):
    try:
        return Decimal(str(value)).is_finite()
    except InvalidOperation:
        return False


def _display_row(row, fields):
    from foundry.certified import detail_row
    if detail_row(row):
        raise FoundryError("请汇总到项目或城市后再发布，不能公开账单或房产明细")
    return {k:row[k] for k in fields if k in row and isinstance(row[k], (str, int, float, bool))}


def projection(publication, original, source, selection):
    """Freeze exactly the cells approved by the manager, not any future revision."""
    result = original["result"]
    rows = result.get("rows", [])
    title = publication["title"][:dashboards.MAX_TITLE]
    if not rows:
        raise FoundryError("结果没有可展示的行")
    if publication["kind"] == "card":
        if source["kind"] in dashboards.WHAT_IF or source.get("recompute_failed"):
            raise FoundryError("情景卡或重算失败的卡片不能发布为事实")
        kind = source["kind"]
        select = dashboards.normalize_select(kind, source["select"], original)
        chosen = [r for _,r in dashboards.matching_rows(rows, select["match"])]
    else:
        index = selection.row
        if not 0 <= index < len(rows):
            raise FoundryError("来源行不存在")
        column = selection.column
        if not column or not _numeric(rows[index].get(column)):
            raise FoundryError("请选择要认可的数值列和对应行")
        kind = "rank" if selection.label else "figure"
        select = {"column": column, "match": {}}
        if selection.label:
            if selection.label == column:
                raise FoundryError("分组和数值须为不同列")
            select.update(label=selection.label, limit=dashboards.MAX_RANK, order="desc")
            dashboards.normalize_select(kind, select, original)
        chosen = [rows[index]]
    if kind == "rank":
        chosen = [r for r,_ in ranked({"select":select}, original)]
    fields = {"unit", "entity", "organization", "organization_id", "city", "metric_key", "metric", "scenario",
              "period", "project", "project_id", "estimate", "is_total", "level"}
    if kind=="bridge":
        fields.update(("baseline","actual","contribution"))
        chosen = [r for r in chosen if r.get("metric") in ("revenue","cost","expense","profit")]
    else:
        fields.add(select["column"])
        if kind == "rank":
            fields.add(select["label"])
        elif len(chosen)!=1 or not _numeric(chosen[0].get(select["column"])):
            raise FoundryError("该数字不能用于期间看板")
    # Keep a card-specific view id: one run can publish two disjoint selections.
    ident = uuid.uuid4().hex
    values = [_display_row(r, fields) for r in chosen]
    for value in values:
        value.setdefault("period",publication["period"])
    positions = {id(row):i for i,row in enumerate(rows)}
    columns = [{"name":k,"type":"VARCHAR"} for k in sorted({k for r in values for k in r})]
    run = dict(id=ident,analysis_id=ident,theme=publication["theme"],created_at=original["created_at"],
               execution_status="succeeded", engine=original.get("engine"), bindings={},outputs=[],diagnostics=[],
               result={"rows":values,"columns":columns,"method":result.get("method")})
    draft = dict(kind=kind,title=title,select={**select,"match":{}},state="accepted",run_id=ident,
                 accepted_by=publication["published_by"],note="专题 · "+original["id"])
    card = dashboards.normalize_card(draft, run_of=lambda _:run, previous=None, proposer="manager")
    return {"run":run,"card":card, "source_rows":[positions[id(r)] for r in chosen]}


def rows_for(window, root, *, limited=False):
    if window.get("sample"):
        return []
    rows = read_json(root / window["id"] / "publications.json", [])
    active = None
    if any(p.get("finance_basis_id") for p in rows):
        history = read_json(root / window["id"] / "basis.json", [])
        active = next((v["id"] for v in reversed(history) if v["status"] == "confirmed"), None)
    output=[]
    for row in rows:
        if "projection" in row and row.get("digest") != _hash({k:v for k,v in row.items() if k!="digest"}):
            raise FoundryError("专题发布记录校验失败")
        if row.get("finance_basis_id") and row["finance_basis_id"] != active:
            row = {k:v for k,v in row.items() if k!="projection"}
            row.update(basis_outdated=True,accepted=False)
        if not limited or row.get("accepted"):
            output.append(row)
    return output


def snapshot_board(store):
    """Overlay approved, immutable topic cells only for the selected monthly task."""
    board, run_of = store._dashboard(), store._dashboard_runs()
    meta=store.task.meta()
    if meta.get("kind")!="monthly" or not meta.get("period_result_id"):
        return board,run_of
    from foundry.finance_basis import current_window
    window=current_window(store.task)
    rows=rows_for(window, store.task.store.var_root/"period_results", limited=True)
    views=[p["projection"] for p in rows if p.get("projection") and accepted(p["projection"]["card"])]
    if not views:
        return board,run_of
    runs={v["run"]["id"]:v["run"] for v in views}
    cards=[*(board or {}).get("cards",[]),*(v["card"] for v in views)]
    return {"id":(board or {}).get("id") or window["id"],"cards":cards}, lambda rid:runs[rid] if rid in runs else run_of(rid)
