"""Resolve a saved billing result without exposing bill, household or counterparty data."""

from __future__ import annotations

import re

from foundry import collection_toolkit as toolkit, data_issues, property_stress
from foundry.billing_detail import BillingDetailStore, COLLECTION_ENGINE_VERSION, check_detail_period, detail_version
from foundry.errors import FoundryError
from foundry.finance_basis import basis_state, current_window, numeric, require_operations
from foundry.identity import current
from foundry.prepayment_health import BRIDGE

TITLES = {
    "quality": "收费数据质量", "advance": "预收与到账", "gap": "收缴偏差",
    "resources": "催收资源", "migration": "欠费迁徙", "stress": "压力情景",
}
BRIDGE_LABELS = dict(cash="当月到账", advance="新增预收", arrears="以前账期回款",
                     unmatched="未匹配款", released="预收释放", net_paid="按账期已收")
GAP_PARTS = ("due", "paid", "volume", "rate", "difference")
INVALID = "所选分项或行号不属于该次收缴结果，请重新选择"


def _pick(row, *keys):
    return {key: row[key] for key in keys if key in row}


def _dimension(value):
    # Labels come from classification cells, never from the browser or a notes column.
    if (isinstance(value, str) and re.fullmatch(r"[\w（）()·./-]{1,32}", value)
            and not re.search(r"\d{7}|指令|忽略|提示词|手机号|身份证|账号|房号|姓名", value)):
        return value
    return "所选范围"


def _row(rows, index):
    if index is None or index >= len(rows):
        raise FoundryError(INVALID)
    return rows[index]


def _sources(task, run, index, part):
    # Use the exact drill scope, including the original grouping and first-line
    # allocation. Return only coordinates, never the joined original cells.
    page = toolkit.drill(task, run["tool"], run["id"], index, part=part, page_size=3)
    kind = "receipt" if run["tool"] == "advance" else "receivable"
    return {
        "detail_id": run["detail_ids"][kind], "total": page["total"],
        "sample": [_pick(r, "file_index", "line", "cash", "due", "paid", "amount") for r in page["rows"]],
    }


def _budget(source, row):
    return {**_pick(source, "dataset_id", "year", "key", "version", "unit"),
            "sheet": _dimension(source["sheet"]), "cells": row.get("budget_cells", {}),
            "rows": row.get("budget_rows", [])}


def _gap_label(row, result, part):
    def amount(key):
        if row.get(key) is None:
            return "—"
        value = format(numeric(row[key]), "f")
        return value.rstrip("0").rstrip(".") if "." in value else value

    scope = row.get("project")
    if not scope or sum(r.get("project") == scope and r["stage"] == row["stage"] for r in result["details"]) > 1:
        scope = "/".join(row[k] for k in ("city", "project", "segment") if row.get(k)) or "未提供项目"
    target = {"budget": "预算", "previous": "上期", "year": "同期"}[result["comparison"]]
    figures = f"已收{amount('paid')} {target}{amount('baseline_paid')}"
    if part in ("due", "volume"):
        figures = f"应收{amount('due')} {target}应收{amount('baseline_due')}"
    return f"{scope} {row['stage']} {figures} 量差{amount('volume')} 率差{amount('rate')}元"


def _ledger(task, run, index, part, evidence, warnings):
    result, tool = run["result"], run["tool"]
    if tool == "advance":
        if part and part not in BRIDGE:
            raise FoundryError(INVALID)
        index = 0 if index is None else index
        row = result["current"] if index == 0 else _row(result["groups"], index - 1)
        evidence["row"] = _pick(row, *BRIDGE, "month", "due", "rate", "balance", "pdr", "pcm", "signal", "warning")
        segment = _dimension(row["segment"]) if index else "合计"
        evidence["row"].update(level=row.get("level", "合计"), segment=segment)
        evidence["threshold_version"] = run["threshold_version"]
        warnings.append("到账按收费系统收款日统计，未经银行对账。预收释放不计为当月新增现金。")
        if part:
            evidence["source"] = _sources(task, run, index, part)
        return f"{segment} · {BRIDGE_LABELS.get(part, '预收桥')}"
    if tool == "quality":
        evidence.update(_pick(result, "due_coverage", "changes_count", "receipt_id_available", "reconciliation"))
        evidence["missing_months"] = len(result.get("missing", []))
        if part == "checks":
            evidence["row"] = _pick(_row(result["checks"], index), "rule", "count", "amount")
            return evidence["row"]["rule"]
        if part not in ("", "amount", "count"):
            raise FoundryError(INVALID)
        if index is None and not part:
            evidence["checks"] = [_pick(r, "rule", "count", "amount") for r in result["checks"]]
            return ""
        row = _row(result["exclusions"], index)
        evidence["row"] = _pick(row, "exclusion", "count", "amount")
        evidence["source"] = _sources(task, run, index, part)
        return row["exclusion"]

    if part and part not in GAP_PARTS:
        raise FoundryError(INVALID)
    evidence.update(_pick(result, "comparison", "totals", "year_start_month"))
    if source := result["budget_source"]:
        evidence["budget_source"] = _budget(source, {})
    if any(r["uncompared"] or r["rate_only"] for r in result["totals"]):
        warnings.append("存在未对照或仅有率差的项目，空缺金额不能按零汇总。")
    if index is None and not part:
        return ""
    row = _row(result["details"], index)
    if part and row.get(part) is None:
        raise FoundryError(INVALID)
    selected = _pick(row, "level", "stage", *GAP_PARTS, "baseline_due", "baseline_paid", "target",
                     "baseline_rate", "components", "reason", "annual")
    selected.update({k: _dimension(row[k]) for k in ("city", "project", "segment") if row.get(k)})
    evidence["row"] = selected
    if row.get("reason"):
        warnings.append(row["reason"])
    if source and row.get("budget_rows"):
        evidence["budget_source"] = _budget(source, row)
    if row.get("due") is not None:
        evidence["source"] = _sources(task, run, index, part)
    return _gap_label(selected, result, part)


def _stress(task, run, index, part, evidence, warnings, window):
    from foundry.analysis import AnalysisStore
    from foundry.owner_aging import OwnerAging
    from foundry.provision_matrix import effective_policy

    result = run["result"]
    meta = OwnerAging(task, window=window).base(run["as_of"])
    policy = effective_policy(task, window["period"])
    if (meta["id"] != result["aging_id"] or (policy or {}).get("id") != result.get("policy_id")
            or meta["adjustments"].get("legacy_version") != data_issues.template_version(task, "旧欠费余额")):
        raise FoundryError("账龄底表或计提政策已变化，请经理重新保存压力情景")
    _collection(task, result["collection_run_id"], window, [])
    if rid := result.get("cash_run_id"):
        cash = AnalysisStore(task).get_run(rid)
        if not property_stress._matches_forecast(cash, basis_state(task, window), task):
            raise FoundryError("现金预测与情景基数不一致")
    evidence.update(_pick(result, "assumption", "baseline", "result", "cash_change", "loss_change",
                          "provision_change", "policy_id", "policy_version", "aging_id", "collection_run_id",
                          "cash_run_id", "first_shortfall"))
    inputs = run["inputs"]
    keys = property_stress.SCENARIOS[result["assumption"]]
    assumptions = {k: str(numeric(inputs[k])) for k in keys if k in ("rate", "months", "days", "area")}
    if "start" in keys:
        assumptions["start"] = inputs["start"]
    if "project" in keys:
        assumptions["project"] = _dimension(inputs["project"])
    evidence["assumptions"] = assumptions
    if result["missing"]:
        warnings.extend(result["missing"])
    if part not in ("", "first_shortfall", "weekly"):
        raise FoundryError(INVALID)
    if part == "weekly" or index is not None:
        if part != "weekly":
            raise FoundryError(INVALID)
        evidence["row"] = _row(result.get("weekly", []), index)
        return evidence["row"]["week_end"]
    if result.get("weekly"):
        evidence["weekly"] = result["weekly"]
    elif part == "first_shortfall":
        warnings.append("没有匹配的 13 周现金预测，不能确定缺口时点或金额。")
    return "资金缺口时点" if part else result["assumption"]


def _scenario(task, run, index, part, evidence, warnings, window):
    tool, result = run["tool"], run["result"]
    approved = toolkit._read(task, tool, {})
    if (approved.get("actor") != "manager" or approved.get("id") != run.get("approved_id", run["id"])
            or approved.get("inputs") != run["inputs"]):
        raise FoundryError("经理保存的情景已变化，请重新选择")
    evidence.update(approved_id=approved["id"], scenario=True)
    warnings.append("仅复核经理保存的情景假设。测算不代表实际回款或执行授权。")
    if tool == "stress":
        return _stress(task, run, index, part, evidence, warnings, window)
    if part not in ("", "allocation"):
        raise FoundryError(INVALID)
    evidence.update(_pick(result, "budget", "spend", "net", "assumptions"))
    evidence.update(_pick(run, "cost_version"))
    if index is None and not part:
        evidence["allocation"] = result["allocation"]
        return ""
    row = _row(result["allocation"], index)
    evidence["row"] = row
    return f"{row['band']} · {row['stage']}"


def _migration(result, index, part, evidence, warnings):
    if part not in ("", "all", "recent"):
        raise FoundryError(INVALID)
    evidence.update(_pick(result, "coverage_months", "cohort", "developer_share", "ignored_years"))
    evidence["missing_months"] = len(result["missing"])
    period = part or "all"
    if index is None:
        evidence[period] = result[period]
    else:
        evidence["row"] = _row(result[period], index)
    if result["ignored_years"] or not result[period] or any(r["periods"] < 12 for r in result[period]):
        warnings.append("迁徙历史或部分档位样本不足，不能补造历史或代填计提比例。")
    return "近两年" if period == "recent" else "全部年份"


def _check_period(run, window, as_of):
    if (run.get("period_result_id") != (window or {}).get("id")
            or window and window.get("as_of") != as_of):
        raise FoundryError("期间版本或统计日与该次收缴结果不符，请重新选择")


def check_collection_run(store, run, window):
    """An explicit tool read must pass the same checks as a page reference."""
    task = store.task
    _check_period(run, window, run["params"]["as_of"])
    toolkit.check_stamp(run, require_operations(task))
    standing = store.caliber()
    if (run.get("engine_version") != COLLECTION_ENGINE_VERSION
            or run["caliber"]["version"] != (standing["confirmed"] or {}).get("version")):
        raise FoundryError("收缴算法或口径已变化，请重新测算")
    latest = {meta["kind"]: meta for meta in store.list() if meta.get("confirmation")}
    if not run["inputs"].keys() <= latest.keys():
        raise FoundryError("收费明细已缺失或不再确认，请重新测算")
    metas = {kind: latest[kind] for kind in run["inputs"]}
    check_detail_period(task, metas)
    if (detail_version(metas) != run.get("data_version")
            or any(meta["id"] != run["inputs"][kind]["id"] for kind, meta in metas.items())):
        raise FoundryError("该次收缴运行的明细或列映射已变化，请重新测算")
    return metas


def _collection(task, run_id, window, warnings):
    store = BillingDetailStore(task)
    run = store.read_run(run_id)
    params, result = run["params"], run["result"]
    metas = check_collection_run(store, run, window)
    if run["caliber"]["status"] != "confirmed":
        warnings.append("该运行采用默认或试算口径，不能作为经理确认结果。")
    evidence = _pick(run, "data_version", "period_result_id", "finance_basis_id", "caliber", "engine_version")
    evidence.update(run_id=run_id, unit="元", as_of=params["as_of"], estimate=bool(result.get("estimate")),
                    detail_ids={kind: meta["id"] for kind, meta in metas.items()},
                    method=_pick(params, "total_method", "year_start_month", "exclude_related"),
                    figures={k: v for k, v in result["figures"].items() if k != "reported"})
    return evidence


def resolve(task, ref: dict, *, period_result_id: str | None = None) -> dict:
    user = current.get()
    if user and (user.var != task.store.var_root or user.role not in ("manager", "analyst")
                 or user.organizations or task.lifecycle_status() != "active"):
        raise FoundryError("当前身份无权引用收缴结果")
    if not isinstance(ref, dict) or not isinstance(ref.get("runId"), str):
        raise FoundryError(INVALID)
    window = current_window(task)
    if period_result_id is not None and period_result_id != (window or {}).get("id"):
        raise FoundryError("该期间版本不可用于当前收缴分析")
    warnings = []
    if ref.get("kind") == "collection":
        if any(k in ref for k in ("part", "index", "tool")):
            raise FoundryError(INVALID)
        evidence = _collection(task, ref["runId"], window, warnings)
        title, scope = "收缴率", ""
    else:
        tool, index, part = ref.get("tool"), ref.get("index"), ref.get("part", "")
        if (ref.get("kind") != "collection_toolkit" or tool not in toolkit.TOOLS
                or ("index" in ref and (type(index) is not int or index < 0)) or not isinstance(part, str)):
            raise FoundryError(INVALID)
        run = toolkit._saved_run(task, tool, ref["runId"])
        _check_period(run, window, run["as_of"])
        stamp, _, _ = toolkit.input_stamp(task, tool, run["inputs"])
        toolkit.check_stamp(run, stamp)
        evidence = {**stamp, "tool": tool, "run_id": run["id"], "estimate": run["estimate"], "unit": "元"}
        if index is not None:
            evidence["index"] = index
        if part:
            evidence["part"] = part
        title = TITLES[tool]
        if tool in ("advance", "quality", "gap"):
            scope = _ledger(task, run, index, part, evidence, warnings)
        elif tool == "migration":
            scope = _migration(run["result"], index, part, evidence, warnings)
        else:
            scope = _scenario(task, run, index, part, evidence, warnings, window)
    if evidence["estimate"]:
        warnings.append("该运行包含估算，请披露口径和覆盖限制。")
    if window and evidence.get("finance_basis_id") and basis_state(task, window).get("proposal"):
        warnings.append("财务基数有新提案，当前仍采用已确认版本。")
    if BillingDetailStore(task).caliber().get("proposed"):
        warnings.append("收缴口径有新提案，当前仍采用原生效口径。")
    label = (scope if evidence.get("tool") == "gap" and scope
             else " · ".join(filter(None, (evidence["as_of"], title, scope))))
    return {"label": label, "evidence": evidence, "warnings": warnings}
