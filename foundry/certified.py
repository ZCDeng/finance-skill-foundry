"""Deterministic, read-only exports of confirmed figures, scoped before serialization."""
from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
import hashlib
import io
from urllib.parse import urlencode

from foundry.analysis import AnalysisStore
from foundry.analysis_visibility import PrivateAnalysis
from foundry.dashboards import matching_rows
from foundry.errors import FoundryError
from foundry.finance_basis import FIELDS, _history
from foundry.period_result import PeriodResultStore, valid_period
from foundry.report_collaboration import publications
from foundry.task import TaskStore


COLUMNS = ("period", "version", "kind", "metric", "organization", "value", "unit", "evidence_label",
           "confirmed_by", "confirmed_at", "source_id", "link")


def select_window(var, period, version):
    valid_period(period)
    store = PeriodResultStore(var)
    versions = [w for w in store.windows() if w["period"] == period]
    if version == 0:
        versions = [w for w in store.references() if w["period"] == period]
    window = next((w for w in versions if version is None or w["version"] == version), None)
    if not window:
        raise FoundryError("不存在该期间版本")
    return window


def _source_id(*parts):
    return hashlib.sha256("\x00".join(map(str, parts)).encode()).hexdigest()[:32]


def _number(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _organization(row, fallback=None):
    return str(row.get("organization_id") or row.get("organization") or row.get("city") or
               row.get("entity") or fallback or "")


def detail_row(row):
    return (any(row.get(k) is not None for k in ("property_id", "bill_id", "owner_id", "房产编号", "应收单号"))
            or row.get("level") in ("property", "bill", "owner", "房产", "账单"))


def visible_organization(row, organizations, fallback=None):
    """Resolve grants against the row, never a title, locator or filter chosen by a client."""
    if detail_row(row) or row.get("is_total") or row.get("level") in ("group", "total", "集团", "合计"):
        return None
    org = _organization(row)
    project = str(row.get("project_id") or row.get("project") or "")
    # A named entity must not re-label an explicitly attributed row from a different organization.
    if fallback and org and fallback not in (org, project):
        return None
    if org and org in organizations:
        return org
    if project and project in organizations:
        return project
    if not org and not project and fallback in organizations:
        return fallback
    return None


def scoped_metric(metric, column):
    # A card title and a free-form evidence note can discuss a different company.
    # Use only supported metric identifiers and controlled display labels.
    names = {"revenue": "收入", "cost": "成本", "actual": "实际", "baseline": "基准",
             "contribution": "差异贡献", "value": "指标值", "collection_rate_current": "当期收缴率",
             "collection_rate_month": "本月收缴率", "arrears_recovery_rate": "清欠率",
             "collection_rate_total": "综合收缴率"}
    if isinstance(metric, str) and (metric in FIELDS or metric in names or metric in FIELDS.values()):
        return metric
    return names.get(column, FIELDS.get(column, "已认可指标"))


def card_cells(card, run, *, organizations=()):
    from foundry.dashboard_snapshot import accepted
    if (not accepted(card)
            or card.get("recompute_failed") or card.get("kind") not in ("figure", "rank", "bridge")):
        return
    select = card["select"]
    found = matching_rows(run["result"]["rows"], select.get("match", {}))
    if organizations:
        # Keep original row indices for evidence. A hidden company must never
        # displace a visible row from the approved ranking in a restricted view.
        found = [(i, row) for i, row in found if visible_organization(row, organizations)]
    column = select.get("column")
    if card["kind"] == "rank":
        found = [(i, row) for i, row in found if _number(row.get(column)) is not None
                 and row.get(select.get("label")) not in (None, "")]
        found.sort(key=lambda pair: _number(pair[1][column]), reverse=select.get("order", "desc") == "desc")
        found = found[:select.get("limit", 10)]
    for index, row in found:
        for field in ([column] if column else ["actual", "baseline", "contribution"]):
            if _number(row.get(field)) is not None:
                yield index, field, row


def figures(var, period, version=None, *, organizations=(), role="manager", source_id=None):
    window = select_window(var, period, version)
    task = TaskStore(var).get(window["task_id"])
    analysis = AnalysisStore(task)
    snapshots = set(window["snapshot_ids"])
    items = {}
    runs = {}
    allowed_orgs = set(organizations)

    def load(rid, owner=task.id):
        if (owner, rid) not in runs:
            reader = analysis if owner == task.id else AnalysisStore(task.store.get(owner))
            try:
                r = reader.get_run(rid)
            except PrivateAnalysis:
                runs[(owner, rid)] = None
                return None
            belongs = (r.get("period_result_id") == window["id"] if r.get("period_result_id") else
                       bool(r.get("bindings")) and set(r["bindings"].values()) <= snapshots)
            runs[(owner, rid)] = r if belongs and r["execution_status"] == "succeeded" else None
        return runs[(owner, rid)]

    def add(kind, identity, run, index, column, metric, signer, at, *, entity=None, label=None, original_rows=None):
        if not run or not signer or not at or type(index) is not int or not isinstance(column, str):
            return
        rows = run["result"].get("rows", [])
        if not 0 <= index < len(rows) or not isinstance(rows[index], dict):
            return
        row = rows[index]
        org = _organization(row, entity)
        if allowed_orgs:
            org = visible_organization(row, allowed_orgs, entity)
            if not org:
                return
        value = row.get(column)
        if _number(value) is None or detail_row(row):
            return
        ident = _source_id(window["id"], kind, identity, run["id"], index, column, metric)
        if source_id and ident != source_id:
            return
        url = "/?" + urlencode(dict(certified_source=ident, period=period, version=window["version"]))
        evidence = label or ("估算" if row.get("estimate") else "计算结果")
        if window.get("close_status") == "preliminary_closed" and not row.get("estimate"):
            evidence = "初步"
        item = dict(period=period, version=window["version"], kind=kind, metric=metric,
                    organization=org, value=str(value), unit=row.get("unit") or window["unit"],
                    evidence_label=evidence, confirmed_by=signer, confirmed_at=at, source_id=ident, link=url)
        if allowed_orgs:
            if kind != "basis":
                item["metric"] = scoped_metric(row.get("metric_key"), column)
                item["evidence_label"] = "估算" if row.get("estimate") else (
                    "初步" if window.get("close_status") == "preliminary_closed" else "计算结果")
            if item["unit"] not in ("元", "千元", "万元", "亿元", "%", "％", "户", "天", "月", "笔", "倍", "人", "㎡"):
                return
        if source_id and role in ("manager", "analyst") and not allowed_orgs:
            refs = (row.get("evidence") or {}).get(column) or row.get("source_rows") or []
            item["source"] = dict(task_id=run["task_id"], run_id=run["id"], row=original_rows[index] if original_rows else index, column=column,
                                  locators=[r["source_locator"] for r in refs if isinstance(r, dict) and r.get("source_locator")])
        items[ident] = item

    basis = next((b for b in reversed(_history(task, window)) if b["status"] == "confirmed"), None)
    if basis and role != "viewer":
        for entity, refs in [("", basis["items"]), *basis["entities"].items()]:
            for key, ref in refs.items():
                r = load(ref["run_id"], ref["task_id"])
                add("basis", basis["id"], r, ref["row"], ref["column"], key,
                    basis["confirmed_by"], basis["confirmed_at"], entity=entity, label="财务基数")

    from foundry.finance_service import FinanceStore
    from foundry.period_view import PeriodView
    board = PeriodView(FinanceStore(task), window).dashboard(public=True)
    active_basis = basis.get("id") if basis else None
    if board:
        for card in board["cards"]:
            if not (r := load(card["run_id"])):
                continue
            if r.get("finance_basis_id") and r["finance_basis_id"] != active_basis:
                continue
            accepted = card.get("accepted") or {}
            for index, col, row in card_cells(card, r, organizations=allowed_orgs):
                add("card", card["id"], r, index, col, row.get("metric_key") or card["title"],
                    accepted.get("by") or board.get("accepted_by") or ("示例预置" if window.get("sample") else None),
                    accepted.get("at"))

    # Only consume manager-approved cells, never the entire topic run.
    from foundry.period_publications import rows_for
    for publication in rows_for(window, var / "period_results", limited=True):
        projection = publication.get("projection")
        if not projection:
            continue
        card, projected = projection["card"], projection["run"]
        run = {**projected, "id": publication["run_id"], "task_id":publication["task_id"]}
        for index, col, row in card_cells(card, projected, organizations=allowed_orgs):
            metric = row.get("metric_key") or (col if allowed_orgs else card["title"])
            add("card", card["id"], run, index, col, metric, publication["published_by"],
                publication["published_at"], original_rows=projection.get("source_rows"))

    for publication in publications(task):
        if publication.get("period_result_id") not in (None, window["id"]):
            continue
        for claim in publication.get("claims", []):
            if not isinstance(claim, dict) or not claim.get("run_id") or claim["run_id"] not in publication.get("run_ids", []):
                continue
            r = load(claim["run_id"])
            col, index = claim.get("column"), claim.get("row")
            if r and type(index) is int and 0 <= index < len(r["result"]["rows"]):
                row = r["result"]["rows"][index]
                if r.get("finance_basis_id") and r["finance_basis_id"] != active_basis:
                    continue
                if claim.get("value") is not None and _number(claim["value"]) != _number(row.get(col)):
                    continue
                add("report", publication["id"], r, index, col, row.get("metric_key") or col,
                    publication["published_by"], publication["published_at"], label=claim.get("evidence_label"))
    return sorted(items.values(), key=lambda r: (r["kind"], r["metric"], r["organization"], r["source_id"]))


def as_csv(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(COLUMNS)
    for row in rows:
        fields = []
        for key in COLUMNS:
            text = str(row[key])
            if key != "value" and text.lstrip().startswith(("=", "+", "-", "@")):
                text = "'" + text
            fields.append(text)
        writer.writerow(fields)
    return output.getvalue()


def scoped_totals(rows, organizations):
    """Only add comparable, confirmed entity figures. Exclude ratios, subtotals and repeated entities."""
    from decimal import localcontext

    if not organizations:
        return []
    groups = {}
    for item in rows:
        if (item["organization"] not in organizations or item["kind"] != "basis"
                or item["evidence_label"] != "财务基数" or item["unit"] not in {"元", "万元", "亿元"}
                or item["metric"] not in {"revenue", "cost", "gross_profit", "operating_profit",
                                          "ar_end", "ar_begin", "period_expense", "provision", "impairment"}):
            continue
        key = (item["period"], item["version"], item["metric"], item["unit"])
        groups.setdefault(key, []).append(item)
    result = []
    for (period, version, metric, unit), group in groups.items():
        # A partially reported group is not a certified total.
        if len(group) < 2 or len(group) != len(set(organizations)) or {r["organization"] for r in group} != set(organizations):
            continue
        with localcontext() as context:
            context.prec = 60
            value = sum(Decimal(r["value"]) for r in group)
        result.append({"metric": metric, "value": str(value), "unit": unit, "period": period, "version": version,
                       "source_ids": [r["source_id"] for r in group]})
    return result
