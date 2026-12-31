"""Allocate a divisible collection budget without counting the same debt twice."""

from decimal import Decimal, ROUND_DOWN

from foundry.billing_quality import ZERO, facts, rows
from foundry.errors import FoundryError
from foundry.finance_basis import numeric
from foundry.roll_rates import BANDS

STAGES = ("电话催收", "上门", "律师函", "诉讼", "强制执行")
SCENARIO = "情景，不是实际数"


def allocate(budget, balances, options):
    """Cost is per 10,000 yuan of principal. Buy only positive incremental net recoveries."""
    budget = numeric(budget)
    if budget < 0 or not isinstance(options, list) or not options:
        raise FoundryError("请填写非负预算、单位成本和预计回收率")
    # Within one aging band an upgrade consumes only the additional cost. Remove dominated
    # choices and take the upper concave envelope before merging marginal yields across bands.
    choices = {band: [(ZERO, ZERO, "未投入")] for band in balances}
    seen = set()
    for entry in options:
        if not isinstance(entry, dict) or entry.get("band") not in BANDS or entry.get("stage") not in STAGES:
            raise FoundryError("请核对账龄档和催收阶段")
        band, stage = entry["band"], entry["stage"]
        cost = numeric(entry.get("cost"))
        rate = numeric(entry.get("rate"))
        if cost <= 0 or not 0 <= rate <= 1 or (band, stage) in seen:
            raise FoundryError("成本必须大于零，回收率在 0 到 1 之间，同一档阶段不能重复")
        seen.add((band, stage))
        if band in choices:
            choices[band].append((cost, rate * 10000 - cost, stage))
    steps = []
    for band, points in choices.items():
        hull = []
        for p in sorted(points, key=lambda x: (x[0], -x[1], x[2])):
            if hull and (p[0] == hull[-1][0] or p[1] <= hull[-1][1]):
                continue
            while len(hull) > 1:
                a, b = hull[-2:]
                if (b[1] - a[1]) * (p[0] - b[0]) > (p[1] - b[1]) * (b[0] - a[0]):
                    break
                hull.pop()
            hull.append(p)
        for a, b in zip(hull, hull[1:]):
            steps.append(((b[1] - a[1]) / (b[0] - a[0]), band, a, b))
    remaining = budget
    assigned = {}
    for slope, band, a, b in sorted(steps, key=lambda r: (-r[0], r[1], r[2][0])):
        units = numeric(balances[band]) / 10000
        change = min(remaining / (b[0] - a[0]), units)
        if change <= 0:
            continue
        remaining -= change * (b[0] - a[0])
        if a[0]:
            assigned[band, a] -= change
        assigned[band, b] = change
    allocation = []
    for (band, (cost, net, stage)), units in assigned.items():
        if units > 0:
            allocation.append(
                dict(
                    band=band,
                    stage=stage,
                    principal=units * 10000,
                    spend=(cost * units).quantize(Decimal(".01"), rounding=ROUND_DOWN),
                    net=net * units,
                    per_10000=net * 10000 / cost,
                )
            )
    allocation.sort(key=lambda x: (-x["per_10000"], x["band"], x["stage"]))
    return {
        "allocation": allocation,
        "budget": budget,
        "spend": sum((r["spend"] for r in allocation), ZERO),
        "net": sum((r["net"] for r in allocation), ZERO),
        "evidence_label": SCENARIO,
        "scenario": True,
    }


def run(task, spec):
    from foundry.data_issues import template_rows

    with facts(task, spec) as (db, _, params, _):
        values = rows(
            db,
            """SELECT least(3,greatest(0,(getvariable('as_of')-coalesce(due_date,last_day(period)))//365)) AS band,
              sum(greatest(net-paid_before-paid_within,0)) AS balance FROM bills WHERE selected
              AND period<=getvariable('as_of_month') AND exclusion IS NULL GROUP BY 1""",
        )
        options = spec.get("options")
        if not options:
            options = [
                {"band": r["账龄档"], "stage": r["催收阶段"], "cost": r["单位成本"], "rate": r["预计回收率"]}
                for r in template_rows(task, "催收成本与回收率")
            ]
        result = allocate(spec.get("budget"), {BANDS[r["band"]]: r["balance"] for r in values}, options)
        # Keep the validated inputs actually used, including template-based options.
        result["assumptions"] = [
            dict(band=r["band"], stage=r["stage"], cost=numeric(r["cost"]), rate=numeric(r["rate"]))
            for r in options
        ]
        result["_facts_version"] = params["_facts_version"]
        return result
