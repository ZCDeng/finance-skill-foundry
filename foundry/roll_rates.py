"""Rebuild open receivables at month ends and compare the same bills a year later."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from datetime import date

from foundry.billing_quality import ZERO, coverage, facts, rows
from foundry.errors import FoundryError
from foundry.finance_basis import current_window
from foundry.owner_aging import OwnerAging
from foundry.prepayment_health import ratio

BANDS = ("未满1年", "1–2年", "2–3年", "3年以上")


def _history(db):
    # Only expand months with a positive outstanding balance, not every receipt × every month.
    db.execute("""CREATE TEMP TABLE history AS
      WITH events AS (
        SELECT bill_id,period AS event_month,net+IF(waiver_date IS NOT NULL,coalesce(waiver,0),0) AS delta
          FROM bills WHERE selected AND exclusion IS NULL
        UNION ALL
        SELECT bill_id,date_trunc('month',waiver_date)::DATE,-waiver FROM bills
          WHERE selected AND waiver_date IS NOT NULL AND waiver IS NOT NULL AND exclusion IS NULL
        UNION ALL
        SELECT bill_id,date_trunc('month',date)::DATE,-sum(amount-refund)
          FROM payments WHERE NOT deposit AND place!='unmatched' GROUP BY 1,2
      ), periods AS (SELECT bill_id,event_month,sum(delta) AS movement FROM events GROUP BY 1,2),
      balances AS (SELECT bill_id,event_month,sum(movement) OVER w AS balance,
          coalesce(lead(event_month) OVER w, getvariable('as_of_month')+INTERVAL 1 MONTH) AS until_month
          FROM periods WINDOW w AS (PARTITION BY bill_id ORDER BY event_month)),
      active AS (SELECT bill_id,party,coalesce(due_date,last_day(period)) AS due_date,
          greatest(event_month,period,getvariable('as_of_month')-INTERVAL 59 MONTH) AS begin_at,
          least(until_month-INTERVAL 1 MONTH,getvariable('as_of_month')) AS end_at,balance
          FROM balances JOIN bills USING(bill_id)
          WHERE balance>0 AND selected AND exclusion IS NULL)
      SELECT bill_id,party,balance,month::DATE AS month, last_day(month)-due_date AS days
      FROM (SELECT *,unnest(generate_series(begin_at,end_at,INTERVAL 1 MONTH)) AS month FROM active)""")
    db.execute("""CREATE TEMP TABLE transitions AS
      SELECT x.month,x.party,least(3,greatest(0,x.days//365)) AS band,
             sum(x.balance) AS amount,sum(least(x.balance,coalesce(y.balance,0))) AS remained,
             sum(CASE WHEN x.days<=365 AND y.days>365 THEN least(x.balance,y.balance) ELSE 0 END) AS long_debt
      FROM history x LEFT JOIN history y ON x.bill_id=y.bill_id AND y.month=x.month+INTERVAL 12 MONTH
      WHERE x.month<=getvariable('as_of_month')-INTERVAL 12 MONTH GROUP BY ALL""")


def summarize(data):
    grouped = defaultdict(list)
    for row in data:
        grouped[row["party"], row["band"]].append(row)
    result = []
    for (party, band), group in sorted(grouped.items()):
        amount = sum(row["amount"] for row in group)
        remained = sum(row["remained"] for row in group)
        periods = len({row["month"] for row in group})
        result.append(
            dict(
                party=party,
                band=BANDS[band],
                periods=periods,
                amount=amount,
                remained=remained,
                rate=ratio(remained, amount),
                proposal=None,
            )
        )
    for item in result:
        if item["periods"] < 12:
            continue
        downstream = [
            r
            for r in result
            if r["party"] == item["party"] and BANDS.index(r["band"]) >= BANDS.index(item["band"])
        ]
        if any(r["periods"] < 12 for r in downstream):
            continue
        value = Decimal(1)
        for row in downstream:
            value *= row["rate"]
        item["proposal"] = value
    return result


def _backtest(data, months):
    if len(months) < 60:
        return []
    test_month = months[-13]["month"]
    train = [r for r in data if str(r["month"])[:7] < months[-24]["month"]]
    rates = {(r["party"], r["band"]): r["rate"] for r in summarize(train)}
    checks = []
    for row in data:
        if str(row["month"])[:7] != test_month:
            continue
        rate = rates.get((row["party"], BANDS[row["band"]]))
        if rate is None:
            continue
        expected = row["amount"] * (1 - rate)
        actual = row["amount"] - row["remained"]
        checks.append(
            dict(
                party=row["party"],
                band=BANDS[row["band"]],
                expected=expected,
                actual=actual,
                difference=expected - actual,
            )
        )
    return checks


def run(task, spec):
    win = current_window(task, require_latest=False)
    if win and spec.get("window_version", win["version"]) != win["version"]:
        raise FoundryError("请在当前期间版本运行迁徙率")
    with facts(task, spec) as (db, metas, params, _):
        if not metas["receipt"]["confirmation"]["mapping"].get("date"):
            raise FoundryError("缺少收款日期，不能还原月末欠费")
        history, missing, unpaid = coverage(db)
        missing_years = {m[:4] for m in missing}
        ignored = sorted(missing_years | set(unpaid))
        _history(db)
        months = rows(
            db,
            """SELECT strftime(month,'%Y-%m') AS month,sum(balance) AS balance,
             sum(IF(party='related',balance,0)) AS developer FROM history GROUP BY 1 ORDER BY 1""",
        )
        # The sparse history table contains only outstanding bills. A covered
        # month with no balance is still an observation for the five-year test.
        # Missing source months must not be filled with an invented zero.
        latest = date.fromisoformat(params["as_of"])
        index = latest.year * 12 + latest.month - 1
        year, offset = divmod(index - 59, 12)
        first = f"{year:04}-{offset + 1:02}"
        observed = {row["month"] for row in history if row["month"] >= first}
        balances = {row["month"]: row for row in months}
        for month in observed:
            balances.setdefault(month, dict(month=month, balance=ZERO, developer=ZERO))
        months = [balances[month] for month in sorted(balances)]
        data = [
            r
            for r in rows(db, "SELECT * FROM transitions ORDER BY month,party,band")
            if str(r["month"].year) not in ignored and str(r["month"].year + 1) not in ignored
        ]
        yearly = []
        for year in sorted({r["month"].year for r in data}):
            for entry in summarize([r for r in data if r["month"].year == year]):
                yearly.append({"year": year, **entry})
        annual = [
            r for r in data if (latest.year - r["month"].year) * 12 + latest.month - r["month"].month == 12
        ]
        start = sum((r["amount"] for r in annual), ZERO)
        remaining = sum((r["remained"] for r in annual), ZERO)
        recent = [
            r for r in data if (latest.year - r["month"].year) * 12 + latest.month - r["month"].month < 24
        ]
        long_debt = rows(
            db,
            """SELECT year(rolled) AS year,party,sum(balance) AS amount FROM
            (SELECT *,month AS rolled FROM history WHERE days>365
             QUALIFY row_number() OVER(PARTITION BY bill_id ORDER BY month)=1)
            WHERE days<=396 GROUP BY 1,2 ORDER BY 1,2""",
        )
        comparison = []
        if win:
            aging = OwnerAging(task, window=win)
            from foundry.period_result import read_json

            for path in aging.root.glob("*.json"):
                meta = read_json(path)
                if meta["as_of"][:7] not in {m["month"] for m in months}:
                    continue
                with aging.connection(meta) as existing:
                    saved = (
                        existing.execute(
                            "SELECT sum(balance) FROM entries WHERE party IN ('owner','related') AND bill_id IS NOT NULL"
                        ).fetchone()[0]
                        or ZERO
                    )
                restored = (
                    db.execute(
                        "SELECT sum(balance) FROM history WHERE party IN ('owner','related') AND strftime(month,'%Y-%m')=?",
                        [meta["as_of"][:7]],
                    ).fetchone()[0]
                    or ZERO
                )
                comparison.append(
                    dict(
                        as_of=meta["as_of"],
                        aging_id=meta["id"],
                        saved=saved,
                        restored=restored,
                        difference=restored - saved,
                    )
                )
        estimate = not {"void_date", "waiver_date", "due_date"} <= set(
            metas["receivable"]["confirmation"]["mapping"]
        )
        return dict(
            window_id=win["id"] if win else None,
            window_version=win["version"] if win else None,
            months=months,
            all=summarize(data),
            recent=summarize(recent),
            yearly=yearly,
            estimate=estimate,
            ignored_years=ignored,
            missing=missing,
            comparison=comparison,
            cohort=dict(start=start, remaining=remaining, rate=ratio(remaining, start)),
            developer_share=ratio(
                sum(r["amount"] for r in data if r["party"] == "related"), sum(r["amount"] for r in data)
            ),
            long_debt=[r for r in long_debt if str(r["year"]) not in ignored],
            backtest=_backtest(data, months) if len(observed) == 60 else [],
            coverage_months=len(history),
        )


def submit_proposal(task, record, *, period, actor):
    """Send eligible observations, never invented rates for gaps, to the policy reviewer."""
    from foundry import provision_matrix
    from foundry.fsutil import write_json_atomic
    from foundry.locking import exclusive
    from foundry.task import now_iso
    import uuid

    if not record or period not in ("recent", "all"):
        raise FoundryError("请先计算迁徙率，再选择样本期间")
    results = record["result"]
    window = current_window(task, require_latest=False)
    if results.get("window_id") and results["window_id"] != (window or {}).get("id"):
        raise FoundryError("迁徙率来自其他期间版本，请在当前版本重新计算")
    eligible = [r for r in results[period] if r["proposal"] is not None and r["periods"] >= 12]
    if not eligible:
        raise FoundryError("各档有效样本不足 12 期，暂不提案")
    rates = {}
    for row in eligible:
        rates.setdefault(row["party"], {})[row["band"]] = str(row["proposal"])
    folder = provision_matrix._path(task)
    folder.parent.mkdir(parents=True, exist_ok=True)
    with exclusive(folder.with_suffix(".lock")):
        history = provision_matrix.policies(task)
        previous = next(
            (p for p in history if p.get("migration_id") == record["id"] and p.get("window") == period), None
        )
        if previous:
            return previous
        proposal = dict(
            id=uuid.uuid4().hex,
            version=len(history) + 1,
            status="proposed",
            proposed_by=actor,
            proposed_at=now_iso(),
            effective_period=record["as_of"][:7],
            migration_id=record["id"],
            source_window_id=results.get("window_id"),
            source_task_id=task.id,
            source_as_of=record["as_of"],
            detail_ids=record.get("detail_ids", {}),
            data_version=record.get("data_version"),
            window=period,
            rates=rates,
            observations=eligible,
            developer_share=results["developer_share"],
            backtest=results["backtest"],
            estimate=record["estimate"],
            requires_policy_mapping=True,
        )
        write_json_atomic(folder, [*history, proposal])
    return proposal
