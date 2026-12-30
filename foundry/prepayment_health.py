"""Cash bridges by the bill period, never by a cashier's label."""

from __future__ import annotations

from decimal import Decimal
from foundry.billing_quality import MISSING, ZERO, facts, rows
from foundry.finance_basis import numeric
from foundry.errors import FoundryError


def ratio(n, d):
    return n / d if d and n is not None else None


def thresholds(spec):
    if not isinstance(spec, dict) or not spec:
        raise FoundryError("请填写业态和预警阈值")
    clean = {}
    for group, settings in spec.items():
        if not isinstance(settings, dict):
            raise FoundryError("请填写 PDR 与 PCM 的黄线、红线")
        value = {
            name: numeric(settings.get(name)) for name in ("pdr_yellow", "pdr_red", "pcm_yellow", "pcm_red")
        }
        if not (
            0 <= value["pdr_yellow"] <= value["pdr_red"] <= 1 and 0 <= value["pcm_yellow"] <= value["pcm_red"]
        ):
            raise FoundryError("黄线不能高于红线，PDR 必须为 0 至 1 的小数")
        clean[group] = {k: str(v) for k, v in value.items()}
    return clean


def signals(series, limits):
    prev = previous_month = None
    first = 0
    for i, row in enumerate(series):
        row["signal"] = None
        row["warning"] = False
        if not limits:
            continue

        def hits(level):
            return any(
                row.get(field) is not None and row[field] >= numeric(limits[field + "_" + level])
                for field in ("pdr", "pcm")
            )

        row["signal"] = "红" if hits("red") else "黄" if hits("yellow") else "正常"
        if row.get("month"):
            year, month = map(int, row["month"].split("-"))
            serial = year * 12 + month
            if previous_month is not None and serial != previous_month + 1:
                prev = False
                first = i
            previous_month = serial
        earlier = [v["rate"] for v in series[max(first, i - 12) : i] if v["rate"] is not None]
        bad = bool(
            len(earlier) == 12
            and hits("red")
            and row["rate"] is not None
            and sum(earlier) / 12 - row["rate"] >= Decimal(".03")
        )
        row["warning"] = bool(bad and prev)
        prev = bad


LEVELS = {"合计": None, "业态": "kind", "项目": "project", "城市公司": "city"}
BRIDGE = {
    "cash": "month=getvariable('as_of_month')",
    "advance": "month=getvariable('as_of_month') AND period>month",
    "arrears": "month=getvariable('as_of_month') AND period<month",
    "unmatched": "month=getvariable('as_of_month') AND period IS NULL",
    "released": "period=getvariable('as_of_month') AND month<period",
    "net_paid": "period=getvariable('as_of_month') AND month<=period",
}


def _movements(db, *, materialize=False):
    relation = "TABLE" if materialize else "VIEW"
    db.execute(f"""CREATE TEMP {relation} movements AS SELECT p.*, b.type AS kind, b.city, b.selected,
        date_trunc('month', date)::DATE AS month, p.amount-p.refund AS cash
        FROM payments p LEFT JOIN bills b USING(bill_id) WHERE NOT deposit AND (b.bill_id IS NULL OR
            (b.selected AND NOT (getvariable('omit_related') AND b.related)))""")


def source_rows(db, group, part):
    if part not in BRIDGE or group.get("level") not in LEVELS:
        raise FoundryError("请选择预收桥分段和范围")
    _movements(db)
    field = LEVELS[group["level"]]
    scope = f"AND coalesce({field}::VARCHAR,'未提供')=?" if field else ""
    return (
        f"""SELECT file,line,receipt_id,date,bill_id,period,city,project,kind,nature,method,amount,refund,cash
            FROM movements WHERE {BRIDGE[part]} {scope}""",
        [group["segment"]] if field else [],
    )


def run(task, spec, confirmed):
    with facts(task, spec) as (db, metas, params, _):
        _movements(db, materialize=True)
        month = params["as_of"][:7]
        method = "method" in metas["receipt"]["confirmation"]["mapping"]
        groups = {}
        for label, field in LEVELS.items():
            category = "'合计'" if field is None else "coalesce(" + field + "::VARCHAR,'未提供')"
            q = f"""WITH by_cash AS (SELECT month, {category} AS segment,
                sum(cash) AS cash, sum(IF(period>month,cash,0)) AS advance,
                sum(IF(period<month,cash,0)) AS arrears, sum(IF(period IS NULL,cash,0)) AS unmatched,
                sum(IF(contains(nature::VARCHAR,'预收'),cash,0)) AS labelled,
                sum(IF(regexp_matches(method::VARCHAR,'微信|支付宝|线上|网银|小程序|APP'),cash,0)) AS online
                FROM movements GROUP BY ALL), by_bill AS (SELECT period AS month, {category} AS segment,
                sum(IF(month<period,cash,0)) AS released FROM movements WHERE selected GROUP BY ALL),
                due AS (SELECT period AS month,{category.replace("kind", "type")} AS segment,sum(net) AS due
                FROM bills WHERE selected AND NOT (getvariable('omit_related') AND related) GROUP BY ALL)
                SELECT month,segment,coalesce(cash,0) AS cash,coalesce(advance,0) AS advance,
                coalesce(arrears,0) AS arrears,coalesce(unmatched,0) AS unmatched,coalesce(released,0) AS released,
                coalesce(labelled,0) AS labelled,coalesce(online,0) AS online,due
                FROM by_cash FULL JOIN by_bill USING(month,segment) FULL JOIN due USING(month,segment)
                WHERE month<=getvariable('as_of_month') ORDER BY segment,month"""
            by_segment = {}
            balance = {}
            for r in rows(db, q):
                segment = str(r.pop("segment"))
                r["month"] = str(r["month"])[:7]
                series = by_segment.setdefault(segment, [])
                balance[segment] = balance.get(segment, ZERO) + r["advance"] - r["released"]
                r["balance"] = balance[segment]
                r["net_paid"] = r["cash"] - r["advance"] - r["arrears"] - r["unmatched"] + r["released"]
                series.append(r)
                trailing = series[-12:]
                due = [x["due"] for x in trailing if x["due"] is not None]
                r.update(
                    pdr=ratio(r["advance"], r["cash"]),
                    label_pdr=ratio(r["labelled"], r["cash"]),
                    pcm=ratio(r["balance"] * len(due), sum(due)),
                    rate=ratio(r["net_paid"], r["due"]),
                    rolling_pdr=ratio(
                        sum(x["advance"] for x in trailing),
                        sum(x["cash"] for x in trailing),
                    ),
                    online_rate=ratio(r["online"], r["cash"]) if method else None,
                )
                for n in (3, 12):
                    block = [x for x in series[-n:] if x["due"] is not None]
                    r[f"rate_{n}"] = ratio(sum(x["net_paid"] for x in block), sum(x["due"] for x in block))
            for segment, series in by_segment.items():
                limits = confirmed.get(segment) if label == "业态" else None
                if label == "业态" and not limits:
                    limits = confirmed.get(
                        {
                            "别墅": "住宅",
                            "洋房": "住宅",
                            "写字楼": "商办",
                            "商业": "商办",
                        }.get(segment)
                    )
                signals(series, limits)
                groups[label, segment] = series
        full = groups.get(("合计", "合计"), [])
        if not full or full[-1]["month"] != month:
            raise FoundryError("统计月没有已归类的账单")
        prior = str(int(month[:4]) - 1) + month[4:]
        # Keep the original inline tool response as page 1. The run id plus
        # index and part resolve every subsequent page on the same ledger.
        drill, pages = {}, {}
        for key, predicate in BRIDGE.items():
            page = rows(
                db,
                f"""SELECT file,line,bill_id,cash,count(*) OVER() AS total
                FROM movements WHERE {predicate} ORDER BY file,line LIMIT ?""",
                [50],
            )
            pages[key] = dict(index=0, part=key, total=page[0]["total"] if page else 0, page_size=50)
            for item in page:
                item.pop("total")
            drill[key] = page
        return dict(
            drill=drill,
            drill_pages=pages,
            current=full[-1],
            previous_year=next((x for x in full if x["month"] == prior), None),
            trend=full[-24:],
            groups=[
                {"level": label, "segment": segment, **series[-1]}
                for (label, segment), series in groups.items()
                if label != "合计" and series[-1]["month"] == month
            ],
            _facts_version=params["_facts_version"],
            thresholds=confirmed,
            deposit_status="按清单或款项性质剔除"
            if "nature" in metas["receipt"]["confirmation"]["mapping"]
            or db.execute("select count(*) from payments where deposit").fetchone()[0]
            else MISSING,
        )
