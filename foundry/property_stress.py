"""Isolated what-if effects. No result is registered as a finance run or an accepted card."""

from __future__ import annotations

from decimal import Decimal

from foundry.billing_quality import ZERO, facts
from foundry.collection_effort import SCENARIO
from foundry.errors import FoundryError
from foundry.finance_basis import confirmed_basis, numeric
from foundry.owner_aging import yuan
from foundry.prepayment_health import ratio

SCENARIOS = {
    "开发商集中违约": ("rate", "months", "counterparty"),
    "降费": ("rate", "start", "project"),
    "空置上升": ("area", "rate"),
    "老旧小区改造": ("rate", "months"),
    "业委会换届": ("rate", "days"),
    "改为先服务后收费": ("start", "project"),
}


def calculate(base, spec):
    name = spec.get("scenario")
    if name not in SCENARIOS or any(spec.get(k) in (None, "") for k in SCENARIOS[name]):
        raise FoundryError("请填完所选情景的冲击幅度和适用范围")
    values = {k: numeric(spec[k]) for k in SCENARIOS[name] if k in ("rate", "months", "area", "days")}
    if any(v < 0 for v in values.values()) or values.get("rate", 0) > 1:
        raise FoundryError("冲击为非负值，比例须介于 0 与 1 之间")
    if any(values[k] != int(values[k]) for k in ("months", "days") if k in values):
        raise FoundryError("持续月数和天数须为整数")
    at = base["as_of"]
    if "start" in SCENARIOS[name]:
        from datetime import date

        try:
            start = date.fromisoformat(str(spec["start"]) + "-01")
        except ValueError as exc:
            raise FoundryError("起始月应为 YYYY-MM") from exc
        offset = max(0, (start.year - int(at[:4])) * 12 + start.month - int(at[5:7]) - 1)
    else:
        offset = 0
    rate = values.get("rate", ZERO)
    duration = values.get("months", Decimal(12))
    horizon = Decimal(max(0, 3 - offset))
    cash = loss = income = delta_due = advance = ZERO
    if name == "开发商集中违约":
        exposure = base["related"]
        loss = exposure * rate * min(duration, 12) / 12
        cash = -exposure * rate * min(duration, 3) / 12
    elif name == "降费":
        delta_due = -base["monthly_due"] * rate * horizon / 3
        income = -base["monthly_due"] * rate * max(0, 12 - offset)
        cash = -base["monthly_paid"] * rate * horizon
    elif name == "空置上升":
        if values["area"] > base["area"] or base["area"] < 0:
            raise FoundryError("新增空置面积不能超过计费面积，需先导入计费面积列")
        portion = values["area"] / base["area"] if base["area"] else ZERO
        cash = (base["monthly_due"] * rate - base["monthly_paid"]) * portion * 3
        loss = max(ZERO, -cash)
    elif name == "老旧小区改造":
        cash = (base["monthly_due"] * rate - base["monthly_paid"]) * min(3, duration)
    elif name == "业委会换届":
        loss = base["arrears"] * rate
        cash = -base["monthly_paid"] * 3 * min(values["days"], 91) / 91
    else:
        advance = -max(ZERO, min(base["advance"], base["new_advance"] * horizon))
        cash = advance
    revenue = base.get("revenue")
    gross = base.get("gross")
    actual = {
        "cash_13w": None,
        "receipts_3m": base["monthly_paid"] * 3,
        "receivable": base["monthly_due"],
        "rate": ratio(base["monthly_paid"], base["monthly_due"]),
        "advance": base["advance"],
        "provision": base.get("provision"),
        "revenue": revenue,
        "gross_margin": ratio(gross, revenue) if revenue and gross is not None else None,
    }
    scenario = {
        **actual,
        "receipts_3m": actual["receipts_3m"] + cash,
        "receivable": actual["receivable"] + delta_due,
        "advance": base["advance"] + advance,
        "provision": actual["provision"] + loss if actual["provision"] is not None else None,
    }
    if name != "改为先服务后收费" and (cash or delta_due):
        scenario["rate"] = ratio(scenario["receipts_3m"], scenario["receivable"] * 3)
    if revenue is not None:
        scenario["revenue"] = revenue + income
        if gross is not None:
            scenario["gross_margin"] = ratio(gross + income, revenue + income)
    for row in (actual, scenario):
        threshold = base.get("threshold")
        if row is scenario and income and revenue and threshold is not None:
            threshold = ratio(threshold * revenue, revenue + income)
        row["break_even_rate"] = threshold
        row["headroom"] = (row["rate"] - threshold) * 100 if threshold is not None and row["rate"] is not None else None
    return {
        "evidence_label": SCENARIO,
        "scenario": True,
        "assumption": name,
        "baseline": actual,
        "result": scenario,
        "cash_change": cash,
        "loss_change": loss,
        "income_change": income,
        "method": "冲击以当月收缴运行外推三个月，停付按关联欠费逐月折算。距生死线为情景收缴率减去生死线收缴率（百分点）。",
    }


def _matching_collection(store, spec, basis, meta, project):
    """Only an approved run with the very same ledger and mappings can drive the scenario."""
    requested = spec.get("collection_run_id")
    candidates = [requested] if requested else [r["id"] for r in reversed(store.runs())
                                                if r["as_of"] == meta["as_of"]]
    for rid in candidates:
        record = store.read_run(rid)
        if (record.get("period_result_id") != basis["window_id"] or record.get("finance_basis_id") != basis["id"]
                or record["params"]["as_of"] != meta["as_of"] or record["caliber"]["status"] != "confirmed"
                or record["caliber"]["version"] != meta["caliber_version"]
                or {k: v["id"] for k, v in record["inputs"].items()} != meta["detail_ids"]
                or any(v["mapping"] != meta["confirmations"][k]["mapping"] for k, v in record["inputs"].items())):
            continue
        if not project:
            return record, record["result"]["figures"]
        group = next((g for g in record["result"].get("groups", []) if g["key"] == {"project": project}), None)
        if group:
            return record, group["figures"]
    scope = "，并按项目单独分组，核对项目名称" if project else ""
    raise FoundryError("请先使用本版本的财务基数、收费明细、已确认口径和相同统计日运行收缴率" + scope)


def _aging_exposure(aging, meta, policy, counterparty, year_start):
    # Aggregate first. Keep individual owners, projects and invoices out of the saved scenario.
    with aging.connection(meta) as db:
        specific = counterparty and counterparty != "全部关联方"
        if specific and "counterparty" not in {r[0] for r in db.execute("DESCRIBE entries").fetchall()}:
            raise FoundryError("该底表没有对手方，请先重新生成账龄底表")
        match = "(counterparty=? OR project=?)" if specific else "true"
        balances = db.execute(f"""
            SELECT party, bucket, sum(balance),
                sum(balance) FILTER (WHERE party='related' AND months>=0 AND {match}),
                sum(balance) FILTER (WHERE party IN ('owner','related') AND period < ?::DATE)
            FROM entries WHERE balance>0 GROUP BY party,bucket
        """, ([counterparty, counterparty] if specific else []) + [year_start + "-01"]).fetchall()
    totals = dict(outstanding=ZERO, related=ZERO, arrears=ZERO, provision=ZERO if policy else None,
                  related_reserve=ZERO, arrears_reserve=ZERO)
    for party, bucket, balance, related, old in balances:
        totals["outstanding"] += balance
        totals["related"] += related or ZERO
        totals["arrears"] += old or ZERO
        if policy:
            rate = numeric(policy["rates"][party][bucket])
            totals["provision"] += balance * rate
            totals["related_reserve"] += (related or ZERO) * rate
            totals["arrears_reserve"] += (old or ZERO) * rate
    if counterparty and not totals["related"]:
        raise FoundryError("所选对手方在该统计日的关联方底表中没有未收余额")
    return totals


def _business_inputs(task, spec, params, project, meta):
    """Area and newly received advances are absent from the saved collection summaries."""
    values = {"area": ZERO, "new_advance": ZERO}
    name = spec["scenario"]
    if name not in ("空置上升", "改为先服务后收费"):
        return values
    with facts(task, spec) as (db, metas, current, _):
        if ({k: m["id"] for k, m in metas.items()} != meta["detail_ids"]
                or any(current[k] != v for k, v in params.items())):
            raise FoundryError("收费明细或口径已更新，请重新生成底表并运行收缴率")
        if name == "空置上升":
            values["area"] = db.execute("""
                SELECT sum(area) FROM bills WHERE selected AND exclusion IS NULL
                  AND period=getvariable('as_of_month') AND (? OR NOT related)
            """, [not params["exclude_related"]]).fetchone()[0] or ZERO
        else:
            values["new_advance"] = db.execute("""
                SELECT coalesce(sum(p.amount-p.refund),0) FROM payments p JOIN bills b USING(bill_id)
                WHERE b.selected AND b.exclusion IS NULL AND NOT p.deposit AND b.project=?
                  AND p.date BETWEEN getvariable('as_of_month') AND getvariable('as_of')
                  AND b.period>getvariable('as_of_month') AND (? OR NOT related)
            """, [project, not params["exclude_related"]]).fetchone()[0]
    return values


def _apply_policy(measurement, base, spec, policy, meta):
    if not policy:
        measurement["provision_change"] = None
        return
    name = spec["scenario"]
    change = ZERO
    if name == "开发商集中违约":
        # Move just the affected tranche to full loss. Its existing allowance is already in the baseline.
        change = measurement["loss_change"] * (1 - base["related_reserve"] / base["related"])
        measurement["method"] += " 停付部分按全损计，扣除底表中对应份额已测算的准备。"
    elif name == "业委会换届":
        change = -base["arrears_reserve"] * numeric(spec["rate"])
        measurement["method"] += " 免除往年欠费形成直接损失，同时转回该部分按政策测算的准备。"
    elif name in ("空置上升", "老旧小区改造"):
        current = meta["buckets"]["owner"][1]
        change = max(ZERO, -measurement["cash_change"]) * numeric(policy["rates"]["owner"][current])
        measurement["method"] += f" 新增未收按小业主「{current}」档估算准备。"
    measurement["provision_change"] = change
    measurement["result"]["provision"] = base["provision"] + change if change else base["provision"]


def run(task, spec):
    from foundry import data_issues
    from foundry.analysis import AnalysisStore
    from foundry.billing_quality import inputs
    from foundry.collection_metrics import _m_break_even
    from foundry.finance_basis import current_window
    from foundry.owner_aging import OwnerAging
    from foundry.provision_matrix import check_buckets, effective_policy

    basis = confirmed_basis(task)
    if not basis:
        raise FoundryError("请先确认财务基数")
    window = current_window(task)
    if spec.get("window_version", window["version"]) != window["version"]:
        raise FoundryError("请在当前期间版本运行压力情景")
    name = spec.get("scenario")
    if not isinstance(name, str) or name not in SCENARIOS or any(
            not str(spec.get(k) if spec.get(k) is not None else "").strip() for k in SCENARIOS[name]):
        raise FoundryError("请填完所选情景的冲击幅度和适用范围")
    store, metas, params, _, _ = inputs(task, spec)
    if params["as_of"] != window["as_of"] or window["currency"] != "CNY":
        raise FoundryError("压力情景需要与期间结果相同的统计日和人民币口径")
    aging = OwnerAging(task, window=window)
    meta = aging.base(params["as_of"])
    if (basis["window_id"] != meta["window_id"] or spec.get("aging_id", meta["id"]) != meta["id"]
            or meta["detail_ids"] != {k: m["id"] for k, m in metas.items()}
            or meta["confirmations"] != {k: m["confirmation"] for k, m in metas.items()}
            or meta["caliber_version"] != (store.caliber()["confirmed"] or {}).get("version")
            or any(meta["adjustments"].get(k) != data_issues.template_version(task, label)
                   for k, label in (("adjustment_version", "调整明细"), ("legacy_version", "旧欠费余额")))):
        raise FoundryError("账龄底表与本期收费明细、调整或口径版本不一致，请重新生成底表")
    project = spec.get("project") if "project" in SCENARIOS[name] else None
    counterparty = spec.get("counterparty") if name == "开发商集中违约" else None
    collection, figures = _matching_collection(store, spec, basis, meta, project)
    policy = effective_policy(task, window["period"])
    missing = []
    if policy:
        check_buckets(policy["rates"], meta)
    else:
        missing.append("本期没有已确认的有效计提政策，坏账准备和变动留空。")
    exposure = _aging_exposure(aging, meta, policy, counterparty, collection["result"]["window"]["year_start"])
    business = _business_inputs(task, spec, params, project, meta)
    items = basis["items"]
    financial = {k: numeric(v["value"]) if k in ("expense_ratio", "gross_margin") else yuan(v["value"], v["unit"])
                 for k, v in items.items() if k in ("revenue", "cost", "period_expense", "gross_profit",
                                                   "gross_margin", "expense_ratio", "provision")}
    threshold = _m_break_even(financial, {})
    if threshold is None:
        missing.append("请在财务基数中补齐毛利率与期间费用率或对应金额，距生死线暂留空。")
    if not financial.get("revenue"):
        missing.append("财务基数缺少可用收入，无法测算收入与毛利率。")
    gross = financial.get("gross_profit")
    if gross is None and financial.get("revenue") is not None and "cost" in financial:
        gross = financial["revenue"] - financial["cost"]
    base = {**exposure, **business, "as_of": params["as_of"], "monthly_due": numeric(figures["month_receivable"]),
            "monthly_paid": numeric(figures["month_collected"]), "advance": numeric(figures["advance_balance"]),
            "revenue": financial.get("revenue"), "gross": gross, "threshold": threshold[0] if threshold else None}
    if not base["monthly_due"]:
        missing.append("本月收缴运行缺少应收分母，收缴率与距生死线留空。")
    measurement = calculate(base, spec)
    _apply_policy(measurement, base, spec, policy, meta)
    measurement.update(estimate=True, missing=missing, book_provision=financial.get("provision"),
                       window_id=window["id"], window_version=window["version"], finance_basis_id=basis["id"],
                       aging_id=meta["id"], outstanding=base["outstanding"], collection_run_id=collection["id"],
                       caliber_version=meta["caliber_version"], policy_id=policy["id"] if policy else None,
                       policy_version=policy["version"] if policy else None)
    if meta["adjustments"].get("warning"):
        measurement["warnings"] = [meta["adjustments"]["warning"]]
    rid = spec.get("cash_run_id")
    if not rid:
        choices = forecasts(task)
        if len(choices) == 1:
            rid = choices[0]["id"]
        else:
            missing.append("请指定一份同基数的现金预测。" if choices else "缺少同版本、同统计日的 13 周现金预测，请先运行现金预测。")
    if rid:
        forecast = AnalysisStore(task).get_run(rid)
        if not _matches_forecast(forecast, basis, task):
            raise FoundryError("现金预测与当前财务基数版本不一致，或已包含其他情景假设")
        return weekly_projection(measurement, forecast, {k: spec[k] for k in SCENARIOS[name]}, params["as_of"])
    return measurement


def _matches_forecast(run, basis, task):
    from foundry.finance_service import FinanceStore
    result = run.get("result") or {}
    if (run.get("execution_status") != "succeeded" or run.get("finance_basis_id") != basis["id"]
            or run.get("period_result_id") != basis["window_id"] or run.get("engine") != "finance"
            or result.get("domain") != "foundry.finance.scenario_result.v1" or not result.get("scenario_id")
            or result.get("parent_scenario_id") or result.get("scenario_diff")
            or any(a.get("value") for a in result.get("assumptions", []))):
        return False
    # The finance engine stores the kind in the immutable scenario, not in the cash result.
    scenario = FinanceStore(task)._read("scenarios", result["scenario_id"])
    return scenario["kind"] == "cash_13_weeks" and not scenario["inputs"].get("scenario")


def forecasts(task):
    from foundry.analysis import AnalysisStore
    basis = confirmed_basis(task, required=False)
    if not basis:
        return []
    from foundry.finance_basis import current_window
    as_of = current_window(task)["as_of"]
    out = []
    for candidate in reversed(AnalysisStore(task)._list("runs")):
        if _matches_forecast(candidate, basis, task):
            evidence = candidate["result"]["evidence"]
            if evidence["actual_cutoff"] != as_of or evidence["scope"]["currency"] != "CNY":
                continue
            out.append({"id": candidate["id"], "organization": evidence["scope"]["organization"],
                        "start": evidence["horizon_start"], "end": evidence["horizon_end"]})
    return out


def weekly_projection(measurement, forecast, spec, as_of):
    """Retain the confirmed forecast's actual payment schedule. Allocate the shock only to affected weeks."""
    from datetime import date, timedelta

    result = forecast["result"]
    evidence = result["evidence"]
    rows_ = result["rows"]
    scope = evidence["scope"]
    if len(rows_) != 13 or evidence["actual_cutoff"] != as_of or scope["currency"] != "CNY":
        raise FoundryError("需要同一统计日、人民币口径的完整 13 周现金预测")
    start = date.fromisoformat(evidence["horizon_start"])
    stop = start + timedelta(days=91)
    first = start
    if spec.get("start"):
        first = max(start, date.fromisoformat(str(spec["start"])+"-01"))
    if "days" in spec:
        stop = min(stop, start + timedelta(days=int(numeric(spec["days"]))))
    if "months" in spec:
        from calendar import monthrange
        months = min(4, int(numeric(spec["months"])))
        year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
        stop = min(stop, date(year, month + 1, min(start.day, monthrange(year, month+1)[1])))
    weighted = []
    for i, row in enumerate(rows_):
        day = start + timedelta(days=i*7)
        if row["week_start"] != day.isoformat() or row["week_end"] != (day+timedelta(days=6)).isoformat():
            raise FoundryError("现金预测周次不连续")
        overlap = max(0, (min(stop, day+timedelta(days=7))-max(first, day)).days)
        receipts = yuan(row["receipts"], scope["unit"])
        weighted.append((row, max(receipts, ZERO)*overlap))
    total = sum((value for _, value in weighted), ZERO)
    delta = measurement["cash_change"]
    if delta and not total:
        raise FoundryError("冲击区间没有计划回款，不能自动分配冲击")
    previous = cumulative = ZERO
    weekly = []
    for row, value in weighted:
        cumulative += value
        change = (delta*cumulative/total).quantize(Decimal("0.01")) if total else ZERO
        received = yuan(row["receipts"], scope["unit"])
        adjusted = received + change - previous
        if change < previous and adjusted < 0:
            raise FoundryError("冲击金额超过该周计划回款，请核对范围或冲击幅度")
        closing = yuan(row["closing_cash"], scope["unit"])
        weekly.append({"week_end": row["week_end"], "planned": received, "adjusted": adjusted,
                       "baseline_cash": closing, "ending_cash": closing + change if change else closing})
        previous = change
    if "baseline" in measurement:
        measurement["baseline"]["cash_13w"] = weekly[-1]["baseline_cash"]
        measurement["result"]["cash_13w"] = weekly[-1]["ending_cash"]
    measurement.update(cash_run_id=forecast["id"], weekly=weekly,
                       first_shortfall=next((row["week_end"] for row in weekly if row["ending_cash"] < 0), None))
    measurement["method"] += " 周末现金以所选预测为基准，冲击按影响天数与计划回款加权分配，原支付计划不变。"
    return measurement
