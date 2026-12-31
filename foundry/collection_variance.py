"""Exact two-factor decomposition. Round the monetary allocation once per project."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from foundry.billing_quality import ZERO, facts, rows
from foundry import collection_budget
from foundry.errors import FoundryError
from foundry.finance_basis import numeric


def split(due, paid, baseline_due=None, baseline_paid=None, target=None):
    due, paid = numeric(due), numeric(paid)
    base = numeric(baseline_due) if baseline_due is not None else None
    if base == 0:
        return {
            "volume": None,
            "rate": None,
            "difference": None,
            "reason": "对照应收为零，无法计算率差",
        }
    if baseline_paid is not None and base is not None:
        before = numeric(baseline_paid)
        rate = before / base
    elif target is not None:
        rate = numeric(target)
        if not 0 <= rate <= 1:
            raise FoundryError("收缴率目标应为 0 到 1 的小数")
        before = (base * rate).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) if base is not None else None
    else:
        return {
            "volume": None,
            "rate": None,
            "difference": None,
            "reason": "缺少对照已收或收缴率目标",
        }
    delta = (paid - due * rate).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    if before is None:
        return dict(volume=None, rate=delta, difference=None, reason="缺预算应收，只算率差")
    return dict(
        volume=paid - before - delta,
        rate=delta,
        difference=paid - before,
        baseline_rate=rate,
    )


def _bills(db, end, start_month=1):
    start = date(end.year - (end.month < start_month), start_month, 1)
    db.execute("SET VARIABLE end_at = ?", [end])
    db.execute("SET VARIABLE begin_at = ?", [start])
    db.execute("""CREATE OR REPLACE TEMP VIEW actual_bills AS
        WITH paid AS (
            SELECT bill_id, sum(amount-refund) AS cash,
                coalesce(sum(amount-refund) FILTER(WHERE date<getvariable('begin_at')),0) AS opening
            FROM payments WHERE NOT deposit AND date<=getvariable('end_at') GROUP BY bill_id)
        SELECT b.*, IF(period<getvariable('begin_at'),'历史欠费','当期') AS stage,
            greatest(net-IF(period<getvariable('begin_at'),coalesce(opening,0),0),0) AS due,
            least(net,coalesce(cash,0))-IF(period<getvariable('begin_at'),least(net,coalesce(opening,0)),0) AS paid
        FROM bills b LEFT JOIN paid USING(bill_id)
        WHERE selected AND NOT (getvariable('omit_related') AND related) AND period<=getvariable('end_at') AND exclusion IS NULL""")


def _groups(db, end, start_month, *, budget=False):
    _bills(db, end, start_month)
    dims = "city,type AS segment," if budget else ""
    groups = rows(
        db,
        f"""SELECT project,{dims} stage, sum(due) AS due, sum(paid) AS paid,
               sum(waiver) AS waiver, sum(area) FILTER(WHERE price IS NOT NULL) AS area,
               sum(area*price) AS gross,
               sum(net) FILTER (WHERE contains(space_status,'空置')) AS vacancy,
               min(struct_pack(file:=file,line:=line,bill_id:=bill_id,net:=net,project:=project)) AS locator
        FROM actual_bills GROUP BY ALL ORDER BY ALL""",
    )
    return groups if budget else {(r["project"], r["stage"]): r for r in groups}


def source_rows(db, record, detail, meta):
    from foundry import billing_detail as bd

    _bills(db, date.fromisoformat(record["as_of"]), record["year_start_month"])
    # Apply the exact saved group, including city and type for a regional or
    # project budget. Never join the latest workbook to an older calculation.
    where = "b.stage=? AND b.project IS NOT DISTINCT FROM ?"
    args = [detail["stage"], detail["project"]]
    if "members" in detail:
        members = detail["members"]
        if not members:
            raise FoundryError("该预算没有对应的实际账单")
        db.execute("CREATE TEMP TABLE members(city VARCHAR, project VARCHAR, kind VARCHAR)")
        db.executemany("INSERT INTO members VALUES (?,?,?)", members)
        where = """b.stage=? AND EXISTS (SELECT 1 FROM members m
                    WHERE (b.city,b.project,b.type) = (m.city,m.project,m.kind))"""
        args = [detail["stage"]]

    # A bill can include multiple red-letter lines. Show each contributing
    # source line and book due/paid only on the first one, across page breaks.
    def col(field):
        return bd._text(bd._column(meta, field, "r"))

    _, _, net = bd._bill_amounts(meta)
    db.execute("SET VARIABLE excluded_fees = ?", [record["excluded_fee_items"]])
    return (
        f"""WITH src AS (
            SELECT r._file AS file, r._line AS line, {col("bill_id")} AS bill_id,
                {bd._parsed(meta, "r", "period", bd._month)} AS period,
                {col("fee_item")} AS fee_item, {col("status")} AS status, {net} AS net
            FROM receivable.raw r)
        SELECT s.*, b.project,b.city,b.type AS kind,b.property_id,
            IF(row_number() OVER bill=1,b.due,NULL) AS due,
            IF(row_number() OVER bill=1,b.paid,NULL) AS paid
        FROM src s JOIN actual_bills b USING(bill_id)
        WHERE {where} AND s.period IS NOT NULL AND s.net IS NOT NULL
            AND NOT coalesce(contains(s.status::VARCHAR,'作废'),false)
            AND NOT coalesce(list_contains(getvariable('excluded_fees')::VARCHAR[], s.fee_item),false)
        WINDOW bill AS (PARTITION BY s.bill_id ORDER BY s.file,s.line)""",
        args,
    )


def _components(row, before, result):
    if result["volume"] is None:
        return {}
    rate = result["baseline_rate"]
    impacts = {}
    if None not in (row.get("waiver"), before.get("waiver")):
        impacts["减免"] = (before["waiver"] - row["waiver"]) * rate
    if before.get("area") and row.get("area"):
        price = before["gross"] / before["area"]
        impacts["面积"] = (row["area"] - before["area"]) * price * rate
        impacts["单价"] = (row["gross"] - row["area"] * price) * rate
    if row.get("vacancy") is not None and before.get("vacancy") is not None and not impacts.get("面积"):
        impacts["空置"] = (row["vacancy"] - before["vacancy"]) * rate
    impacts = {k: v.quantize(Decimal(".01")) for k, v in impacts.items()}
    impacts["其他"] = result["volume"] - sum(impacts.values())
    return impacts


def _budget_rows(actual, targets, end):
    # Match at the stated grain only. In particular a region is never a
    # project name and a current-year target never doubles as a recovery goal.
    from collections import defaultdict

    by_scope = defaultdict(list)
    for target in targets:
        key = tuple(target.get(k) for k in ("区域", "城市公司", "项目", "业态"))
        by_scope[key].append(target)
    planned_stages = {t["阶段"] for t in targets}
    indexes = {}
    used = set()
    result = []
    for (region, city, project, segment), plans in by_scope.items():
        grain = "项目" if project else "城市公司" if city else "区域"
        stations = plans[0].get("cities", [])
        fields = tuple(
            k
            for k, v in (
                ("city", city or region),
                ("project", project),
                ("segment", segment),
            )
            if v
        )
        if fields not in indexes:
            index = defaultdict(list)
            for pos, item in enumerate(actual):
                index[tuple(item[f] for f in fields)].append(pos)
            indexes[fields] = index
        budgets = {t["阶段"]: t for t in plans}
        matches = defaultdict(list)
        for name in stations if region and not city else [city]:
            lookup = {"city": name, "project": project, "segment": segment}
            for pos in indexes[fields].get(tuple(lookup[f] for f in fields), []):
                # A regional current-year target may coexist with historical
                # recovery targets for individual projects.
                if actual[pos]["stage"] in planned_stages and actual[pos]["stage"] not in budgets:
                    continue
                if pos in used:
                    raise FoundryError("同一批账单对应多种预算粒度，请核对区域、城市公司、项目和业态")
                used.add(pos)
                matches[actual[pos]["stage"]].append(actual[pos])
        for stage in ("当期", "历史欠费"):
            group, t = matches.get(stage, []), budgets.get(stage)
            if not group and not t:
                continue
            row = dict(
                level=grain,
                project=project or city or region,
                city=city,
                segment=segment,
                stage=stage,
                members=[[r["city"], r["project"], r["segment"]] for r in group],
            )
            if group:
                row.update(
                    due=sum(r["due"] for r in group),
                    paid=sum(r["paid"] for r in group),
                    locator=min((r["locator"] for r in group), key=lambda loc: (loc["file"], loc["line"])),
                )
            if t:
                row.update(
                    baseline_due=t.get("预算应收"),
                    baseline_paid=t.get("预算已收"),
                    target=t.get("收缴率目标"),
                    budget_rows=t["rows"],
                    budget_cells=t["cells"],
                    annual=t["annual"],
                )
            if not t:
                row["reason"] = f"未提供{stage}预算"
            elif t["annual"] and end < date(end.year, 12, 31):
                row["reason"] = "仅有全年预算，不向月份分摊，请在年末对照"
            elif not group:
                row["reason"] = f"未匹配{grain}实际账单，请核对组织、业态与阶段"
            else:
                calc = split(
                    row["due"],
                    row["paid"],
                    row["baseline_due"],
                    row["baseline_paid"],
                    row["target"],
                )
                row.update(calc, components=_components(row, {}, calc))
            result.append(row)
    for pos, r in enumerate(actual):
        if pos not in used:
            result.append(
                {
                    **r,
                    "level": "项目",
                    "members": [[r["city"], r["project"], r["segment"]]],
                    "reason": "未匹配收缴预算，请核对组织和业态",
                }
            )
    return result


def run(task, spec):
    comparison = spec.get("comparison", "year")
    if comparison not in ("year", "previous", "budget"):
        raise FoundryError("对照为上年同期、上期或预算")
    with facts(task, spec) as (db, metas, params, _):
        end = date.fromisoformat(params["as_of"])
        details = []
        start_month = params["year_start_month"]
        budget = None
        if comparison == "budget":
            # T4 has January–December columns. Compare on that same calendar.
            start_month = 1
            targets, budget = collection_budget.comparison(task, params["as_of"])
            if not targets:
                raise FoundryError("没有可比较的收缴预算")
            details = _budget_rows(_groups(db, end, start_month, budget=True), targets, end)
        else:
            prior = (
                end.replace(day=1) - timedelta(days=1)
                if comparison == "previous"
                else end.replace(year=end.year - 1, day=1)
            )
            if comparison == "year":
                from foundry.billing_quality import month_end

                prior = month_end(str(prior))
            actual = _groups(db, end, start_month)
            base = _groups(db, prior, start_month)
            for k in sorted(actual.keys() | base.keys(), key=str):
                row = actual.get(k, {"project": k[0], "stage": k[1], "due": ZERO, "paid": ZERO})
                before = base.get(k, {})
                result = split(row["due"], row["paid"], before.get("due"), before.get("paid"))
                details.append(
                    {
                        **row,
                        **result,
                        "level": "项目",
                        "baseline_due": before.get("due"),
                        "baseline_paid": before.get("paid"),
                        "components": _components(row, before, result),
                    }
                )
        # Preserve a source locator per actual group for existing tool clients.
        # The drill index refers to the result row, not the locator position.
        locators = []
        for index, row in enumerate(details):
            if locator := row.pop("locator", None):
                row.update(file=locator["file"], line=locator["line"])
                locators.append({**locator, "stage": row["stage"], "index": index})
        totals = []
        for stage in ("当期", "历史欠费"):
            part = [r for r in details if r["stage"] == stage]
            totals.append(
                {
                    "stage": stage,
                    **{
                        k: sum(r[k] for r in part if r.get(k) is not None)
                        if any(r.get(k) is not None for r in part)
                        else None
                        for k in ("volume", "rate", "difference")
                    },
                    "uncompared": sum(r.get("rate") is None for r in part),
                    "rate_only": sum(r.get("rate") is not None and r.get("difference") is None for r in part),
                }
            )
        return {
            "totals": totals,
            "details": details,
            "comparison": comparison,
            "budget_source": budget,
            "drill": {"actual": locators},
            "year_start_month": start_month,
            "_facts_version": params["_facts_version"],
        }
