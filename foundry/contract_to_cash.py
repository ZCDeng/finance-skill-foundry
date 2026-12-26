"""Contract to cash: what contracts should bill, what was billed, collected, recognised and budgeted.

One row per project. Every comparison is a screening difference, not a finding: a contract price
may be an average or change mid-period, a bill may belong to an earlier contract that is not in
the ledger, and the ledger's 本年 columns are a cumulative window that must be declared. The
calculation therefore keeps each stage's two sides apart, adds a stage total only over projects
that have both sides, and says how many projects that is.

Pure: rows in, result out. The finance service binds snapshots, checks that a mapping snapshot is
a confirmed version and that a billing rollup is registered, and decides which rules the manager
confirmed.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

from foundry.errors import FoundryError

C2C_VERSION = 1
UNIT_FACTORS = {"元": Decimal(1), "万元": Decimal(10000)}
SOURCES = ("contract", "billing", "income", "budget")
MEASURES = ("billed", "collected", "income", "budget")
MEASURE_SOURCE = {"billed": "billing", "collected": "billing", "income": "income", "budget": "budget"}
RULES = ("proration", "vacancy", "tax_rate", "fee_ratio", "tolerance")
MAX_REFS_PER_ROW = 5000
FEE_MODE_COMMISSION = ("酬金",)
PRICE_CLAUSE_STABLE = ("无", "固定", "不调")
SCREENING_PRICING = ("总价", "包干总额", "按户", "按车位", "按次", "阶梯", "公共服务", "政府购买")

# Every money column is decimal and named *_amount so the evidence layer reads it as an amount of
# its own metric, never as revenue/profit or a generic amount/value column.
PROJECT_COLUMNS = (
    ("row_type", "string"), ("project_id", "string"), ("project", "string"), ("city", "string"),
    ("c2c_stage", "string"),
    ("c2c_accrued_full_amount", "decimal"), ("c2c_vacancy_adjustment_amount", "decimal"),
    ("c2c_accrued_amount", "decimal"), ("c2c_billed_gross_amount", "decimal"),
    ("c2c_relief_amount", "decimal"), ("c2c_billed_net_amount", "decimal"),
    ("c2c_under_billed_amount", "decimal"), ("c2c_over_billed_amount", "decimal"),
    ("c2c_billing_gap_net_amount", "decimal"), ("c2c_billing_coverage_rate", "decimal"),
    ("c2c_collected_amount", "decimal"), ("c2c_bill_uncollected_amount", "decimal"),
    ("c2c_bill_collection_rate", "decimal"), ("c2c_collection_basis", "string"),
    ("c2c_billed_ex_tax_amount", "decimal"), ("c2c_recognized_income_amount", "decimal"),
    ("c2c_income_gap_amount", "decimal"), ("c2c_expected_commission_amount", "decimal"),
    ("c2c_budget_amount", "decimal"), ("c2c_budget_gap_amount", "decimal"),
    ("c2c_budget_completion_rate", "decimal"), ("c2c_time_progress_rate", "decimal"),
    ("c2c_contract_count", "integer"), ("c2c_covered_projects", "integer"),
    ("c2c_total_projects", "integer"), ("c2c_fee_mode", "string"), ("c2c_notes", "string"),
    ("comparison_status", "string"), ("currency", "string"), ("unit", "string"),
)
# Which rule each column leans on. A column resting on a rule the manager has not confirmed is
# an estimate, not an answered amount.
RULE_DEPENDENCIES = {
    "c2c_vacancy_adjustment_amount": ("vacancy",),
    "c2c_accrued_amount": ("vacancy", "proration"),
    "c2c_accrued_full_amount": ("proration",),
    "c2c_under_billed_amount": ("vacancy", "proration", "tolerance"),
    "c2c_over_billed_amount": ("vacancy", "proration", "tolerance"),
    "c2c_billing_gap_net_amount": ("vacancy", "proration"),
    "c2c_billing_coverage_rate": ("vacancy", "proration"),
    "c2c_billed_ex_tax_amount": ("tax_rate",),
    "c2c_income_gap_amount": ("tax_rate",),
    "c2c_expected_commission_amount": ("tax_rate", "fee_ratio"),
}
# Amounts the finance engine states directly (registered in ENGINE_OUTPUT_AMOUNTS and NATIVE_METRICS).
# c2c_recognized_income_amount is left out on purpose: income still answers only via a source recipe,
# and never stands in for formal P&L revenue.
C2C_ENGINE_AMOUNTS = tuple(
    name for name, kind in PROJECT_COLUMNS
    if kind == "decimal" and name.endswith("_amount") and name != "c2c_recognized_income_amount"
)
DEFAULT_RULES = {
    "proration": "daily",
    "vacancy": {"mode": "charge"},
    "tax_rate": None,
    "fee_ratio": None,
    "tolerance": {"ratio": "0.005", "minimum": "100"},
}


def calculate_contract_to_cash(
    inputs: dict,
    rows_by_alias: dict[str, list[dict]],
    *,
    mapping: dict | None = None,
    confirmed_rules: set[str] | frozenset[str] = frozenset(),
) -> dict:
    """Compute the project rows, stage totals and the contract-level working.

    rows_by_alias holds source-shaped rows (each with a `source` reference). mapping, when the
    sources do not share one key, is {"projects": {id: {...}}, "keys": {(source, key): {...}}}
    from a confirmed mapping snapshot.
    """
    with localcontext() as context:
        # Same precision the finance service runs under; quantizing a rate to 28 places needs it.
        context.prec = 80
        return _calculate(inputs, rows_by_alias, mapping, confirmed_rules)


def _calculate(inputs, rows_by_alias, mapping, confirmed_rules):
    if not isinstance(inputs, dict):
        raise FoundryError("contract_to_cash inputs must be an object")
    period = _period(inputs.get("period"))
    as_of = _date(inputs.get("as_of") or period[1], "as_of")
    rules = _rules(inputs)
    output_unit = str(inputs.get("output_unit") or "元")
    if output_unit not in UNIT_FACTORS:
        raise FoundryError("output_unit must be 元 or 万元")
    notes: list[dict] = []
    contracts_spec = _object(inputs.get("contracts"), "contracts")
    contract_alias = _alias(contracts_spec, rows_by_alias, "contracts")
    columns = _object(contracts_spec.get("columns"), "contracts.columns")
    for needed in ("project", "start", "end"):
        if not columns.get(needed):
            raise FoundryError(f"contracts.columns.{needed} is required")
    keys = _Keys(mapping)
    if mapping is None and _needs_mapping(inputs, contract_alias):
        raise FoundryError(
            "measures come from tables other than the contract ledger; bind a confirmed 项目对照表 "
            "snapshot as map, or point every measure at the contract ledger"
        )

    projects: dict[str, dict] = {}

    def project(pid: str, name: str | None = None, city: str | None = None) -> dict:
        item = projects.setdefault(pid, {
            "project_id": pid, "project": name or keys.name(pid) or pid, "city": city or keys.city(pid),
            "contracts": [], "refs": [], "measures": defaultdict(lambda: None),
            "measure_rows": defaultdict(list), "notes": [],
        })
        if city and not item["city"]:
            item["city"] = city
        return item

    details, excluded = [], []
    for raw in rows_by_alias[contract_alias]:
        detail = _contract(raw, columns, period, rules, contracts_spec)
        key = _text(raw.get(columns["project"]))
        resolved = keys.resolve("contract", key)
        if resolved.get("excluded") or not resolved.get("project_id"):
            excluded.append({**detail, "reason": resolved.get("reason") or "合同的项目没有对应到标准项目",
                             "source_key": key, "source_rows": [raw["source"]]})
            continue
        detail["project_id"] = resolved["project_id"]
        if detail.get("reason"):
            excluded.append({**detail, "source_rows": [raw["source"]]})
            continue
        item = project(resolved["project_id"], resolved.get("project_name") or key,
                       _text(raw.get(columns.get("city"))) if columns.get("city") else None)
        item["contracts"].append(detail)
        item["refs"].append(raw["source"])
        item["refs"].extend(resolved.get("refs", []))
        detail["source_rows"] = [raw["source"]]
        details.append(detail)

    measures = _object(inputs.get("measures") or {}, "measures")
    unmatched: dict[str, dict] = {}
    for name in MEASURES:
        spec = measures.get(name)
        if not spec:
            continue
        spec = _object(spec, f"measures.{name}")
        alias = _alias(spec, rows_by_alias, f"measures.{name}")
        _check_window(name, spec, period)
        factor = _unit_factor(spec.get("unit"), f"measures.{name}.unit")
        amount_column = spec.get("amount_column")
        if not amount_column:
            raise FoundryError(f"measures.{name}.amount_column is required")
        same_row = alias == contract_alias
        key_column = columns["project"] if same_row else spec.get("key_column")
        if not key_column:
            raise FoundryError(f"measures.{name}.key_column is required")
        source = MEASURE_SOURCE[name]
        for raw in rows_by_alias[alias]:
            if not _in_window(raw, spec, period):
                continue
            amount = _amount(raw.get(amount_column), f"{name} {amount_column}")
            if amount is None:
                continue
            amount *= factor
            key = _text(raw.get(key_column))
            if name == "budget" and spec.get("level") == "city":
                # A budget kept by city company is compared at that level; its key is the city.
                target = projects.setdefault(f"city:{key}", {
                    "project_id": f"city:{key}", "project": None, "city": key, "contracts": [], "refs": [],
                    "measures": defaultdict(lambda: None), "measure_rows": defaultdict(list), "notes": [],
                    "city_only": True})
                current = target["measures"]["budget"]
                target["measures"]["budget"] = amount if current is None else current + amount
                target["refs"].append(raw["source"])
                continue
            resolved = keys.resolve("contract" if same_row else source, key)
            if resolved.get("excluded"):
                continue
            pid = resolved.get("project_id")
            if not pid:
                bucket = unmatched.setdefault(f"{source}:{key}", {
                    "source": source, "source_key": key, "measure": name, "amount": Decimal(0),
                    "reason": "来源 key 没有对应到标准项目", "source_rows": []})
                bucket["amount"] += amount
                bucket["source_rows"].append(raw["source"])
                continue
            target = project(pid, resolved.get("project_name") or key)
            current = target["measures"][name]
            target["measures"][name] = amount if current is None else current + amount
            for extra in ("gross_column", "relief_column"):
                column = spec.get(extra) if name == "billed" else None
                value = _amount(raw.get(column), f"{name} {column}") if column else None
                if value is not None:
                    slot = f"billed_{extra.split('_')[0]}"
                    previous = target["measures"][slot]
                    target["measures"][slot] = value * factor if previous is None else previous + value * factor
            if spec.get("period_column"):
                target["measure_rows"][name].append((_text(raw.get(spec["period_column"])), amount))
            target["refs"].append(raw["source"])
            target["refs"].extend(resolved.get("refs", []))

    rows = []
    project_rows = [p for p in projects.values() if not p.get("city_only")]
    for item in sorted(project_rows, key=lambda p: (p["city"] or "", p["project"] or "", p["project_id"])):
        rows.append(_project_row(item, measures, rules, period, output_unit, notes))
    chain_gap = [row for row in rows if row["row_type"] == "chain_gap"]
    main = [row for row in rows if row["row_type"] == "project"]
    city_rows = _city_rows(projects, main, measures, period, output_unit)
    totals = _stage_totals([*main, *chain_gap], len(project_rows), output_unit)

    for bucket in unmatched.values():
        excluded.append({**bucket, "amount": _out(bucket["amount"], output_unit), "unit": output_unit})
    unmatched_total = sum((b["amount"] for b in unmatched.values()), Decimal(0))
    if unmatched_total:
        notes.append(_note("warning", "unmatched_amount",
                           f"未对应到标准项目的金额合计 {_display(unmatched_total, output_unit)}，不在任何项目行和合计里"))
    defaulted = [rule for rule in RULES if rule not in (inputs.get("rules") or {}) and rule not in inputs]
    if defaulted:
        notes.append(_note("info", "default_rules", f"使用了默认口径：{'、'.join(defaulted)}"))
    if (measures.get("collected") or {}).get("basis", "unconfirmed") == "unconfirmed" and measures.get("collected"):
        notes.append(_note("warning", "collection_basis_unconfirmed",
                           "已收的口径未确认，收缴率按「实收 ÷ 账单」计，不计本期账单未收"))
    unconfirmed = sorted(set(RULES) - set(confirmed_rules))
    out_rows = [*main, *chain_gap, *city_rows, *totals]
    for row in out_rows:
        estimated = sorted({
            column for column, deps in RULE_DEPENDENCIES.items()
            if row.get(column) is not None and set(deps) & set(unconfirmed)
        })
        if estimated:
            row["c2c_estimated_columns"] = estimated
    for entry in [*details, *excluded]:
        for k, v in list(entry.items()):
            if isinstance(v, Decimal):
                entry[k] = _out(v, output_unit) if k.endswith("_amount") or k == "monthly_fee" else _plain(v)
    return {
        "columns": [{"name": name, "type": kind} for name, kind in PROJECT_COLUMNS],
        "rows": out_rows,
        "detail_rows": details,
        "excluded_detail_rows": excluded,
        "diagnostics": notes,
        "unmatched_amount": _out(unmatched_total, output_unit),
        "assumptions": _assumptions(rules, measures),
        "rule_sources": {rule: ("manager" if rule in confirmed_rules else
                                "default" if rule in defaulted else "assistant") for rule in RULES},
        "rule_dependencies": {k: list(v) for k, v in RULE_DEPENDENCIES.items()},
        "scenario_kind": "contract_to_cash",
        "period": {"start": period[0].isoformat(), "end": period[1].isoformat()},
        "as_of": as_of.isoformat(),
        "calculation": {"engine": "contract_to_cash", "version": C2C_VERSION},
        "unit": output_unit,
        "currency": "CNY",
    }


# Contract working.


def _contract(raw: dict, columns: dict, period: tuple[dt.date, dt.date], rules: dict, spec: dict) -> dict:
    get = lambda name: raw.get(columns[name]) if columns.get(name) else None  # noqa: E731
    detail: dict[str, Any] = {
        "contract_id": _text(get("contract_id")) or None,
        "project_key": _text(get("project")),
        "fee_mode": _text(get("fee_mode")) or None,
        "flags": [],
    }
    try:
        start, end = _date(get("start"), "合同起始日"), _date(get("end"), "合同到期日")
    except FoundryError:
        detail["reason"] = "缺合同起始日或到期日"
        return detail
    detail.update(start=start.isoformat(), end=end.isoformat())
    if end < start:
        detail["reason"] = "合同到期日早于起始日"
        return detail
    area = _amount(get("area"), "面积")
    price = _amount(get("price"), "单价")
    annual_unit = _unit_factor(columns.get("annual_amount_unit") or spec.get("annual_amount_unit") or "元",
                               "contracts.columns.annual_amount_unit")
    annual = _amount(get("annual_amount"), "年化合同额")
    annual = annual * annual_unit if annual is not None else None
    if area is not None and price is not None and area > 0 and price > 0:
        monthly = area * price
        detail["basis"] = "area_price"
        if annual:
            deviation = abs(monthly * 12 - annual) / annual
            if deviation > Decimal("0.01"):
                detail["flags"].append(f"面积×单价与年化合同额相差 {_pct(deviation)}")
    elif annual:
        monthly = annual / 12
        detail["basis"] = "annual_amount"
    else:
        detail["reason"] = "缺面积和单价，也缺年化合同额"
        return detail
    accrued, months = Decimal(0), Decimal(0)
    for year, month in _months(period):
        days = calendar.monthrange(year, month)[1]
        first, last = dt.date(year, month, 1), dt.date(year, month, days)
        overlap = (min(end, last, period[1]) - max(start, first, period[0])).days + 1
        if overlap <= 0:
            continue
        if rules["proration"] == "monthly":
            accrued += monthly
            months += 1
        else:
            # Numerator first: 3,100 × 16 ÷ 31 is exactly 1,600, a quotient taken first is not.
            accrued += monthly * overlap / days
            months += Decimal(overlap) / Decimal(days)
    vacancy_rate = _amount(get("vacancy_rate"), "空置率")
    mode = rules["vacancy"]["mode"]
    adjustment = Decimal(0)
    if mode != "charge":
        if vacancy_rate is None:
            detail["flags"].append("缺空置率，空置调整按 0")
        else:
            share = Decimal(1) if mode == "none" else Decimal(1) - _ratio(rules["vacancy"].get("charge_ratio"), "vacancy.charge_ratio")
            adjustment = accrued * vacancy_rate * share
    clause = _text(get("price_clause"))
    if clause and not any(word in clause for word in PRICE_CLAUSE_STABLE):
        detail["flags"].append("单价可能期间内变动")
    pricing = " ".join(filter(None, [_text(get("pricing_kind")), detail["fee_mode"] or ""]))
    if any(word in pricing for word in SCREENING_PRICING):
        detail["flags"].append("筛查口径")
    if vacancy_rate is not None and mode != "charge":
        detail["flags"].append("空置率是台账基准日的时点值")
    detail.update(
        area=area, price=price, monthly_fee=monthly, effective_months=months,
        accrued_full_amount=accrued, vacancy_adjustment_amount=adjustment,
        accrued_amount=accrued - adjustment, starts_mid_period=start > period[0],
        commission=any(word in (detail["fee_mode"] or "") for word in FEE_MODE_COMMISSION),
    )
    return detail


def _project_row(item: dict, measures: dict, rules: dict, period, unit: str, notes: list[dict]) -> dict:
    contracts = item["contracts"]
    m = item["measures"]
    row_notes: list[str] = []
    accrued_full = _sum(c["accrued_full_amount"] for c in contracts) if contracts else None
    adjustment = _sum(c["vacancy_adjustment_amount"] for c in contracts) if contracts else None
    accrued = _sum(c["accrued_amount"] for c in contracts) if contracts else None
    billed_net = m["billed"]
    relief = m["billed_relief"]
    gross = m["billed_gross"]
    if billed_net is not None and gross is None:
        gross = billed_net + relief if relief is not None else billed_net
        if relief is None:
            row_notes.append("没有账单原额和减免，按账单净额比较")
    if billed_net is not None and relief is None and m["billed_gross"] is not None:
        relief = m["billed_gross"] - billed_net
    under = over = gap = coverage = None
    row_type = "project"
    if accrued is not None and gross is not None:
        tolerance = max(accrued * _ratio(rules["tolerance"].get("ratio"), "tolerance.ratio"),
                        _amount(rules["tolerance"].get("minimum"), "tolerance.minimum") or Decimal(0))
        gap = accrued - gross
        under = gap if gap > tolerance else Decimal(0)
        over = -gap if -gap > tolerance else Decimal(0)
        coverage = gross / accrued if accrued else None
        monthly = _sum(c["monthly_fee"] for c in contracts)
        if monthly and any(c["starts_mid_period"] for c in contracts):
            implied = gross / monthly
            effective = accrued_full / monthly
            if implied - effective > 1:
                row_type = "chain_gap"
                row_notes.append(
                    f"账单隐含 {_num(implied)} 个月，合同只覆盖 {_num(effective)} 个月，可能缺少前一份合同"
                )
        if _overlapping(contracts):
            row_notes.append("同一项目合同期重叠，应计费可能重复")
    if contracts and m["billed"] is None and measures.get("billed"):
        row_notes.append("有合同没有账单")
    if not contracts and m["billed"] is not None:
        row_notes.append("有账单没有合同")
    ends = [c["end"] for c in contracts if c.get("end")]
    if ends and item["measure_rows"].get("billed"):
        last = max(ends)[:7]
        after = _sum(amount for label, amount in item["measure_rows"]["billed"] if label and label[:7] > last)
        if after:
            row_notes.append(f"到期后仍有账单 {_display(after, unit)}")
        months = {label[:7] for label, _ in item["measure_rows"]["billed"] if label}
        if months and len(months) < len(list(_months(period))):
            row_notes.append("账单月份少于期间月数，可能按季或按年出账")

    collected = m["collected"]
    basis = (measures.get("collected") or {}).get("basis", "unconfirmed") if measures.get("collected") else None
    rate = collected / billed_net if collected is not None and billed_net else None
    uncollected = billed_net - collected if basis == "bill" and collected is not None and billed_net is not None else None

    commission = bool(contracts) and all(c["commission"] for c in contracts)
    mixed = bool(contracts) and not commission and any(c["commission"] for c in contracts)
    fee_mode = "酬金制" if commission else "包干/酬金混合" if mixed else "包干制" if contracts else None
    tax = rules["tax_rate"]
    billed_spec, income_spec = measures.get("billed") or {}, measures.get("income") or {}
    billed_ex = income_ex = income_gap = expected = None
    if billed_net is not None:
        if billed_spec.get("tax_included", True):
            billed_ex = billed_net / (1 + tax) if tax is not None else None
        else:
            billed_ex = billed_net
    income = m["income"]
    if income is not None:
        income_ex = income / (1 + tax) if income_spec.get("tax_included") and tax is not None else (
            None if income_spec.get("tax_included") else income)
    if billed_net is not None and income is not None and tax is None and billed_spec.get("tax_included", True):
        row_notes.append(f"账单 ÷ 收入 = {_num(billed_net / income) if income else '—'}，税率未确认，不比较收入")
    if commission:
        if billed_ex is not None and rules["fee_ratio"] is not None:
            expected = billed_ex * rules["fee_ratio"]
            if income_ex is not None:
                income_gap = income_ex - expected
        if billed_ex and income_ex is not None and income_ex / billed_ex > Decimal("0.3"):
            row_notes.append("酬金制可能按总额确认收入")
    elif mixed:
        row_notes.append("包干制与酬金制合同混在一个项目，不比较收入")
    elif billed_ex is not None and income_ex is not None:
        income_gap = income_ex - billed_ex

    budget_spec = measures.get("budget") or {}
    budget = m["budget"] if budget_spec.get("level", "project") == "project" else None
    budget_gap = completion = progress = None
    if budget is not None and income_ex is not None and budget:
        if budget_spec.get("budget_period", "period") == "annual":
            completion = income_ex / budget
            progress = Decimal(len(list(_months(period)))) / 12
        else:
            budget_gap = income_ex - budget
            completion = income_ex / budget
    flags = sorted({flag for c in contracts for flag in c["flags"]})
    row = {
        "row_type": row_type, "project_id": item["project_id"], "project": item["project"],
        "city": item["city"], "c2c_stage": None,
        "c2c_accrued_full_amount": _out(accrued_full, unit), "c2c_vacancy_adjustment_amount": _out(adjustment, unit),
        "c2c_accrued_amount": _out(accrued, unit), "c2c_billed_gross_amount": _out(gross, unit),
        "c2c_relief_amount": _out(relief, unit), "c2c_billed_net_amount": _out(billed_net, unit),
        "c2c_under_billed_amount": _out(under, unit), "c2c_over_billed_amount": _out(over, unit),
        "c2c_billing_gap_net_amount": _out(gap, unit), "c2c_billing_coverage_rate": _rate(coverage),
        "c2c_collected_amount": _out(collected, unit), "c2c_bill_uncollected_amount": _out(uncollected, unit),
        "c2c_bill_collection_rate": _rate(rate), "c2c_collection_basis": basis,
        "c2c_billed_ex_tax_amount": _out(billed_ex, unit), "c2c_recognized_income_amount": _out(income_ex, unit),
        "c2c_income_gap_amount": _out(income_gap, unit), "c2c_expected_commission_amount": _out(expected, unit),
        "c2c_budget_amount": _out(budget, unit), "c2c_budget_gap_amount": _out(budget_gap, unit),
        "c2c_budget_completion_rate": _rate(completion), "c2c_time_progress_rate": _rate(progress),
        "c2c_contract_count": len(contracts), "c2c_covered_projects": None, "c2c_total_projects": None,
        "c2c_fee_mode": fee_mode, "c2c_notes": "；".join([*row_notes, *flags]) or None,
        "comparison_status": None, "currency": "CNY", "unit": unit,
        "source_rows": _refs(item["refs"]),
    }
    return row


def _city_rows(projects: dict, main: list[dict], measures: dict, period, unit: str) -> list[dict]:
    spec = measures.get("budget") or {}
    if spec.get("level") != "city":
        return []
    out = []
    for pid, item in sorted(projects.items()):
        if not item.get("city_only"):
            continue
        city = item["city"]
        members = [row for row in main if row["city"] == city and row["c2c_recognized_income_amount"] is not None]
        budget = item["measures"]["budget"]
        income = _sum(_dec(row["c2c_recognized_income_amount"]) * UNIT_FACTORS[unit] for row in members) if members else None
        completion = income / budget if income is not None and budget else None
        annual = spec.get("budget_period", "period") == "annual"
        out.append({
            **{name: None for name, _ in PROJECT_COLUMNS}, "row_type": "city", "project_id": pid, "city": city,
            "c2c_budget_amount": _out(budget, unit), "c2c_recognized_income_amount": _out(income, unit),
            "c2c_budget_gap_amount": None if annual or income is None or budget is None else _out(income - budget, unit),
            "c2c_budget_completion_rate": _rate(completion),
            "c2c_time_progress_rate": _rate(Decimal(len(list(_months(period)))) / 12) if annual else None,
            "c2c_covered_projects": len(members), "currency": "CNY", "unit": unit,
            "c2c_notes": "预算只到城市公司，收入按该城市已有收入的项目加总",
            "source_rows": _refs(item["refs"]),
        })
    return out


STAGES = (
    ("accrued_to_billed", "合同应计 → 账单", ("c2c_accrued_amount", "c2c_billed_gross_amount"),
     ("c2c_accrued_full_amount", "c2c_vacancy_adjustment_amount", "c2c_accrued_amount", "c2c_billed_gross_amount",
      "c2c_relief_amount", "c2c_billed_net_amount", "c2c_under_billed_amount", "c2c_over_billed_amount",
      "c2c_billing_gap_net_amount")),
    ("billed_to_collected", "账单 → 已收", ("c2c_billed_net_amount", "c2c_collected_amount"),
     ("c2c_billed_net_amount", "c2c_collected_amount", "c2c_bill_uncollected_amount")),
    ("billed_to_income", "账单 → 收入", ("c2c_billed_ex_tax_amount", "c2c_recognized_income_amount"),
     ("c2c_billed_ex_tax_amount", "c2c_recognized_income_amount", "c2c_income_gap_amount")),
    ("income_to_budget", "收入 → 预算", ("c2c_recognized_income_amount", "c2c_budget_amount"),
     ("c2c_recognized_income_amount", "c2c_budget_amount", "c2c_budget_gap_amount")),
)


def _stage_totals(main: list[dict], total_projects: int, unit: str) -> list[dict]:
    out = []
    for stage, label, pair, summed in STAGES:
        # A chain gap is about what the contracts should bill; the project's bills, collections
        # and income still compare as usual.
        indexed = [(idx, row) for idx, row in enumerate(main)
                   if all(row.get(column) is not None for column in pair)
                   and not (stage == "accrued_to_billed" and row["row_type"] == "chain_gap")]
        if not indexed:
            continue
        members = [row for _, row in indexed]
        sums = {column: _sum(_dec(row[column]) for row in members if row.get(column) is not None)
                if any(row.get(column) is not None for row in members) else None for column in summed}
        factor = UNIT_FACTORS[unit]
        raw = {k: (v * factor if v is not None else None) for k, v in sums.items()}
        row = {name: None for name, _ in PROJECT_COLUMNS}
        row.update({k: _out(v, unit) for k, v in raw.items()})
        if stage == "accrued_to_billed" and raw["c2c_accrued_amount"]:
            row["c2c_billing_coverage_rate"] = _rate(raw["c2c_billed_gross_amount"] / raw["c2c_accrued_amount"])
        if stage == "billed_to_collected" and raw["c2c_billed_net_amount"]:
            row["c2c_bill_collection_rate"] = _rate(raw["c2c_collected_amount"] / raw["c2c_billed_net_amount"])
        if stage == "income_to_budget" and raw["c2c_budget_amount"]:
            row["c2c_budget_completion_rate"] = _rate(raw["c2c_recognized_income_amount"] / raw["c2c_budget_amount"])
        # Not a group figure: the total covers the projects that have both sides, and says so.
        # Stage totals point to their project rows rather than carrying thousands of source_rows.
        row.update({
            "row_type": "stage_total", "c2c_stage": stage, "project": f"{label}（已覆盖 {len(members)}/{total_projects} 个项目）",
            "c2c_contract_count": sum(row_["c2c_contract_count"] for row_ in members),
            "c2c_covered_projects": len(members), "c2c_total_projects": total_projects,
            "comparison_status": "complete" if len(members) == total_projects else "partial",
            "currency": "CNY", "unit": unit,
            "c2c_notes": "只加总两边都有数的项目；项目行是依据",
            "project_row_indices": [idx for idx, _ in indexed],
        })
        out.append(row)
    return out


# Inputs.


class _Keys:
    """Source key -> standard project, from a confirmed mapping or, without one, the key itself."""

    def __init__(self, mapping: dict | None):
        self.mapping = mapping
        self.projects = (mapping or {}).get("projects") or {}
        self.keys = (mapping or {}).get("keys") or {}

    def resolve(self, source: str, key: str) -> dict:
        if not key:
            return {"reason": "来源 key 为空"}
        if self.mapping is None:
            return {"project_id": key, "project_name": key}
        entry = self.keys.get((source, key))
        if entry is None:
            return {}
        if entry.get("action") == "exclude":
            return {"excluded": True, "reason": entry.get("reason") or "对照表标为不纳入"}
        pid = entry.get("project_id")
        return {"project_id": pid, "project_name": self.name(pid), "refs": entry.get("refs", [])}

    def name(self, pid: str) -> str | None:
        return (self.projects.get(pid) or {}).get("name")

    def city(self, pid: str) -> str | None:
        return (self.projects.get(pid) or {}).get("city")


def _needs_mapping(inputs: dict, contract_alias: str) -> bool:
    measures = inputs.get("measures") or {}
    return any(isinstance(spec, dict) and spec.get("alias") not in (None, contract_alias)
               for spec in measures.values())


def _rules(inputs: dict) -> dict:
    given = {**(inputs.get("rules") or {}), **{rule: inputs[rule] for rule in RULES if rule in inputs}}
    rules = {**DEFAULT_RULES, **given}
    if rules["proration"] not in ("daily", "monthly"):
        raise FoundryError("proration must be daily or monthly")
    vacancy = rules["vacancy"]
    if isinstance(vacancy, str):
        vacancy = {"mode": vacancy}
    if not isinstance(vacancy, dict) or vacancy.get("mode") not in ("charge", "none", "ratio"):
        raise FoundryError("vacancy.mode must be charge, none or ratio")
    if vacancy["mode"] == "ratio":
        _ratio(vacancy.get("charge_ratio"), "vacancy.charge_ratio")
    rules["vacancy"] = vacancy
    rules["tax_rate"] = None if rules["tax_rate"] in (None, "") else _ratio(rules["tax_rate"], "tax_rate")
    rules["fee_ratio"] = None if rules["fee_ratio"] in (None, "") else _ratio(rules["fee_ratio"], "fee_ratio")
    tolerance = rules["tolerance"]
    if not isinstance(tolerance, dict):
        raise FoundryError("tolerance must be an object with ratio and minimum")
    rules["tolerance"] = {**DEFAULT_RULES["tolerance"], **tolerance}
    return rules


def _check_window(name: str, spec: dict, period: tuple[dt.date, dt.date]) -> None:
    """A cumulative column (the ledger's 本年 is 1–8 月) must say what window it covers."""
    if spec.get("period_column"):
        return
    window = spec.get("cumulative")
    if name == "budget" and spec.get("budget_period") == "annual":
        return
    if not isinstance(window, dict) or not window.get("start") or not window.get("end"):
        raise FoundryError(
            f"measures.{name} has no period column; state the cumulative window it covers as "
            "cumulative.start and cumulative.end (a ledger's 本年 column is often 1 月 to the base date)"
        )
    start, end = _date(window["start"], f"measures.{name}.cumulative.start"), _date(window["end"], f"measures.{name}.cumulative.end")
    if (start, end) != period:
        raise FoundryError(
            f"measures.{name} covers {start.isoformat()} to {end.isoformat()}, the calculation covers "
            f"{period[0].isoformat()} to {period[1].isoformat()}; a cumulative figure cannot be compared "
            "with a different window"
        )


def _in_window(raw: dict, spec: dict, period: tuple[dt.date, dt.date]) -> bool:
    column = spec.get("period_column")
    if not column:
        return True
    label = _text(raw.get(column))
    match = re.match(r"^(\d{4})\D?(\d{1,2})", label)
    if not match:
        return False
    month = (int(match.group(1)), int(match.group(2)))
    return (period[0].year, period[0].month) <= month <= (period[1].year, period[1].month)


def _period(value: Any) -> tuple[dt.date, dt.date]:
    if not isinstance(value, dict):
        raise FoundryError("period must be an object with start and end dates")
    start, end = _date(value.get("start"), "period.start"), _date(value.get("end"), "period.end")
    if end < start:
        raise FoundryError("period.end is before period.start")
    return start, end


def _months(period: tuple[dt.date, dt.date]):
    year, month = period[0].year, period[0].month
    while (year, month) <= (period[1].year, period[1].month):
        yield year, month
        month += 1
        if month == 13:
            year, month = year + 1, 1


def _overlapping(contracts: list[dict]) -> bool:
    spans = sorted((c["start"], c["end"]) for c in contracts if c.get("start") and c.get("end"))
    return any(later[0] <= earlier[1] for earlier, later in zip(spans, spans[1:]))


def _alias(spec: dict, rows_by_alias: dict, label: str) -> str:
    alias = spec.get("alias")
    if alias not in rows_by_alias:
        raise FoundryError(f"{label}.alias {alias} is not bound to this calculation")
    return alias


def _assumptions(rules: dict, measures: dict) -> list[str]:
    out = [
        "合同应计费 = 面积 × 单价 × 有效月数（无面积单价时用年化合同额 ÷ 12），有效月数按当月有效天数 ÷ 当月天数，起止日都计入"
        if rules["proration"] == "daily" else "合同应计费按整月计：当月有一天在合同期内即计一个月",
        {"charge": "空置照收：空置在账单减免里体现", "none": "空置不收：应计费扣除空置部分",
         "ratio": "空置按比例收费"}[rules["vacancy"]["mode"]],
        "应计未开与超开按容差 max(应计费 × 比例, 最低金额) 判断，差异待核，不代表漏收或多收",
    ]
    out.append("税率未确认：不比较账单与收入" if rules["tax_rate"] is None else f"税率 {_pct(rules['tax_rate'])}")
    return out


# Numbers.


def _object(value: Any, label: str) -> dict:
    if not isinstance(value, dict):
        raise FoundryError(f"{label} must be an object")
    return value


def _date(value: Any, label: str) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    text = _text(value)[:10]
    try:
        return dt.date.fromisoformat(text.replace("/", "-"))
    except ValueError as exc:
        raise FoundryError(f"{label} is not a date: {value}") from exc


def _amount(value: Any, label: str) -> Decimal | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError) as exc:
        raise FoundryError(f"{label} is not a number: {value}") from exc
    if not number.is_finite():
        raise FoundryError(f"{label} is not a finite number: {value}")
    return number


def _ratio(value: Any, label: str) -> Decimal:
    number = _amount(value, label)
    if number is None or number < 0 or number > 1:
        raise FoundryError(f"{label} must be a ratio between 0 and 1")
    return number


def _unit_factor(unit: Any, label: str) -> Decimal:
    unit = str(unit or "元")
    if unit not in UNIT_FACTORS:
        raise FoundryError(f"{label} must be 元 or 万元")
    return UNIT_FACTORS[unit]


def _dec(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _sum(values) -> Decimal:
    return sum((_dec(v) for v in values), Decimal(0))


def _plain(value: Decimal) -> str:
    return format(value.quantize(Decimal("1e-20")).normalize(), "f")


def _out(value: Decimal | None, unit: str) -> str | None:
    """Exact to 20 decimal places, trailing zeros dropped; a run stores DECIMAL(38)."""
    if value is None:
        return None
    return _plain(value / UNIT_FACTORS[unit])


def _rate(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Decimal("1e-28")).normalize(), "f")


def _num(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01")), "f")


def _pct(value: Decimal) -> str:
    return f"{format((value * 100).quantize(Decimal('0.01')), 'f')}%"


def _display(value: Decimal, unit: str) -> str:
    return f"{format((value / UNIT_FACTORS[unit]).quantize(Decimal('0.01')), ',f')} {unit}"


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _refs(refs: list[dict]) -> list[dict]:
    unique = list({(r.get("dataset_id"), r.get("row_index")): r for r in refs if isinstance(r, dict)}.values())
    if len(unique) > MAX_REFS_PER_ROW:
        raise FoundryError(
            f"one project row rests on {len(unique)} source rows, above {MAX_REFS_PER_ROW}; "
            "summarise the billing detail by project and period first"
        )
    return unique


def _note(severity: str, code: str, message: str) -> dict:
    return {"severity": severity, "code": code, "message": message}
