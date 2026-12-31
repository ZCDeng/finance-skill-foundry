"""The toolkit's shared bill and payment facts. No write-back to a billing source."""

from __future__ import annotations

import calendar
import os
import uuid
from contextlib import contextmanager
from datetime import date
from decimal import Decimal

from foundry import billing_detail as bd
from foundry import data_issues as issues
from foundry.duckdb_offline import billing_connection
from foundry.errors import FoundryError
from foundry.finance_basis import numeric
from foundry.locking import exclusive

EXCLUSIONS = ("争议", "核销", "转出", "免收期")
MISSING = "未提供，未剔除"
ZERO = Decimal(0)
CHANGE_PREVIEW = 100


def rows(db, sql, args=()):
    cursor = db.execute(sql, args)
    keys = [c[0] for c in cursor.description]
    return [dict(zip(keys, r)) for r in cursor.fetchall()]


def month_end(period):
    try:
        day = date.fromisoformat(period[:7] + "-01")
        return day.replace(day=calendar.monthrange(day.year, day.month)[1])
    except (TypeError, ValueError) as exc:
        raise FoundryError("请选择统计期间") from exc


def adjustments(task, db, as_of):
    db.execute("""CREATE TEMP TABLE adjustments(kind VARCHAR, bill_id VARCHAR, receipt_id VARCHAR,
        property_id VARCHAR, fee_item VARCHAR, period DATE, amount DECIMAL(20,2), adjusted DATE, reason VARCHAR, line INT)""")
    values = []
    for r in issues.template_rows(task, "调整明细"):
        if r["日期"] > str(as_of) or (r.get("是否已解决") == "是" and r["调整类型"] == "争议"):
            continue
        values.append(
            (
                r["调整类型"],
                r.get("应收单号"),
                r.get("收款单号"),
                r.get("房产编号"),
                r.get("收费项目"),
                str(r["账期"])[:7] + "-01" if r.get("账期") else None,
                numeric(r["金额"]) * (10000 if r["_unit"] == "万元" else 1),
                r["日期"],
                r.get("依据或批准文号") or r.get("说明"),
                r["_row"],
            )
        )
    if values:
        db.executemany("INSERT INTO adjustments VALUES (?,?,?,?,?,?,?,?,?,?)", values)


def _links(db, rv, table):
    # Prefer the document number. Use a composite only when it resolves to one bill.
    db.execute("""CREATE TEMP TABLE exclusion_reasons(
        bill_id VARCHAR, reason VARCHAR, amount DECIMAL(38,2), adjustment_lines BIGINT[])""")
    if db.execute("SELECT 1 FROM adjustments LIMIT 1").fetchone():
        db.execute(f"""INSERT INTO exclusion_reasons
            WITH keys AS (SELECT property_id, fee_item, period, min(bill_id) AS matched FROM {table}
                GROUP BY ALL HAVING count(DISTINCT bill_id)=1)
            SELECT coalesce(a.bill_id, k.matched), a.kind, sum(a.amount), list(a.line ORDER BY a.line)
            FROM adjustments a LEFT JOIN keys k USING(property_id,fee_item,period)
            WHERE a.kind IN ('争议','核销','转出','免收期') AND coalesce(a.bill_id,k.matched) IS NOT NULL
            GROUP BY 1,2""")
    status = bd._column(rv, "status", "r")
    if status:
        bill = bd._column(rv, "bill_id", "r")
        db.execute(f"""INSERT INTO exclusion_reasons
            SELECT trim({bill}), min(regexp_extract({status}, '核销|转出|争议|免收期')), NULL, NULL
            FROM receivable.raw r WHERE regexp_matches({status}, '核销|转出|争议|免收期')
            AND NOT EXISTS (SELECT 1 FROM exclusion_reasons e WHERE e.bill_id = trim({bill})) GROUP BY 1""")
    # Remove each bill only once even if T2 contains several reasons for it.
    db.execute("""CREATE TEMP TABLE excluded_bills AS
        SELECT bill_id, string_agg(reason, '、' ORDER BY reason) AS reason, sum(amount) AS amount,
            min(adjustment_lines[1]) AS adjustment_line FROM exclusion_reasons GROUP BY 1""")


def apply_aging_adjustments(task, db, params, metas):
    """Apply T2 to the newly built base only. Leave source bill identifiers empty on opening summaries."""
    adjustments(task, db, params["as_of"])
    _links(db, metas["receivable"], "aging.entries")
    excluded = rows(
        db,
        """SELECT reason, count(*) AS count, sum(coalesce(e.amount,b.balance)) AS amount
            FROM aging.entries b JOIN excluded_bills e USING(bill_id) GROUP BY reason""",
    )
    db.execute("DELETE FROM aging.entries WHERE bill_id IN (SELECT bill_id FROM excluded_bills)")
    legacy = issues.template_rows(task, "旧欠费余额")
    unassigned = ZERO
    included = ZERO
    from foundry.owner_aging import SCHEMES

    for row in legacy:
        if row["截至日"] > params["as_of"]:
            continue
        amount = numeric(row["未收余额"]) * (10000 if row["_unit"] == "万元" else 1)
        owner = row.get("产权归属")
        if not owner:
            unassigned += amount
            continue
        party = "related" if owner in params["related_owners"] else "owner"
        db.execute(
            """INSERT INTO aging.entries(party,city,project,fee_item,period,months,balance,opening,bucket)
                      VALUES (?,?,?,?,?,48,?,?,?)""",
            [
                party,
                row.get("城市公司"),
                row["项目"],
                row.get("收费项目"),
                f"{int(row['账期年份'])}-01-01",
                amount,
                amount,
                SCHEMES[params["aging_scheme"]][-1],
            ],
        )
        included += amount
    return {
        "excluded": [{**r, "amount": str(r["amount"])} for r in excluded],
        "legacy": str(included),
        "unassigned": str(unassigned),
        "warning": "旧欠费未分组，计提可能偏低"
        if unassigned
        else ""
        if legacy
        else "未提供旧欠费余额，计提可能偏低",
        "adjustment_version": issues.template_version(task, "调整明细"),
        "legacy_version": issues.template_version(task, "旧欠费余额"),
    }


def inputs(task, spec):
    store = bd.BillingDetailStore(task)
    confirmed = [m for m in store.list() if m.get("confirmation")]
    ids = {m["kind"]: m["id"] for m in confirmed}
    if not {"receivable", "receipt"} <= set(ids):
        raise FoundryError("请先在业务明细中导入应收和实收明细，并由经理确认列名")
    metas = store.confirmed_details(ids)
    previous = [m for m in confirmed if m["kind"] == "receivable"][:-1]
    standing = store.caliber()
    try:
        at = date.fromisoformat(spec["as_of"]) if spec.get("as_of") else month_end(task.meta().get("period"))
    except (TypeError, ValueError) as exc:
        raise FoundryError("统计日格式应为 YYYY-MM-DD") from exc
    params = {**standing["effective"], "as_of": at.isoformat()}
    key = issues._id(
        "v3",
        [(k, m["id"], m["confirmation"]) for k, m in metas.items()],
        params,
        issues.template_version(task, "调整明细"),
    )
    return store, metas, params, previous[-1] if previous else None, key


def _prepare(task, db, metas, params, dest):
    db.execute("ATTACH '" + str(dest).replace("'", "''") + "' AS toolkit")
    bd._window(db, params)
    adjustments(task, db, params["as_of"])
    db.execute("SET VARIABLE related_types = ?", [params["personal_customer_types"]])
    db.execute(
        "SET VARIABLE property_fees = ?",
        [[k for k, v in params["fee_classes"].items() if v == "物业费本体"]],
    )
    db.execute("SET VARIABLE classified = ?", [list(params["fee_classes"])])
    # With a direct bill number and no fee exclusions, receipts need neither
    # composite-key matching nor pro-rata allocation. Keep the complete ledger
    # path for those cases and for large histories with a tighter memory budget.
    direct = bd._column(metas["receipt"], "bill_id", "p") and not params["excluded_fee_items"]
    if direct and sum(m["row_count"] for m in metas.values()) <= 1_000_000:
        db.execute("SET threads=4")
        _direct_facts(db, metas, params)
    else:
        _ledger_facts(db, metas, params)
    db.execute("""CREATE TABLE toolkit.exclusions AS
        SELECT e.reason AS exclusion, b.bill_id, b.property_id, b.project, b.period, b.fee_item,
               b.net, coalesce(e.amount,b.net) AS amount, e.adjustment_lines, b.file, b.line
        FROM toolkit.bills b JOIN exclusion_reasons e USING (bill_id)""")
    db.execute("DETACH toolkit")


def _direct_facts(db, metas, params):
    """Aggregate source coordinates with the bill, then read each receipt only once."""
    rv, rc, pm = metas["receivable"], metas["receipt"], metas.get("property")
    _, waiver, net = bd._bill_amounts(rv)

    def col(key):
        return bd._column(rv, key, "r")

    def text(meta, key, alias):
        column = bd._column(meta, key, alias)
        return bd._text(column) if column else "NULL::VARCHAR"

    def date_field(key):
        return bd._date(col(key)) if col(key) else "NULL::DATE"

    def number_field(key):
        return f"try_cast({col(key)} AS DECIMAL(24,6))" if col(key) else "NULL::DECIMAL(24,6)"

    # File/line, due dates and contract details refer to the original group of
    # rows. Only valid non-void lines contribute to the net, including credits.
    db.execute(f"""CREATE TEMP TABLE checked_bills AS
        WITH raw_lines AS (SELECT {text(rv, "bill_id", "r")} AS bill_id, {text(rv, "property_id", "r")} AS property_id,
        {text(rv, "fee_item", "r")} AS fee_item, {bd._parsed(rv, "r", "period", bd._month)} AS period, {net} AS net,
        {date_field("due_date")} AS due_date,r._file AS file,r._line AS line,
        {text(rv, "project", "r")} AS project,{text(rv, "customer_type", "r")} AS customer_type,
        {number_field("area")} AS area,{number_field("price")} AS price,{waiver} AS waiver,
        {date_field("waiver_date")} AS waiver_date,{date_field("void_date")} AS void_date,
        coalesce(contains({text(rv, "status", "r")},'作废'),false) AS void FROM receivable.raw r),
        lines AS (SELECT *, NOT void AND period IS NOT NULL AND net IS NOT NULL AS valid FROM raw_lines)
        SELECT bill_id,any_value(property_id) FILTER(WHERE valid) AS property_id,
               any_value(fee_item) FILTER(WHERE valid) AS fee_item,
               any_value(project) FILTER(WHERE valid) AS project,
               any_value(customer_type) FILTER(WHERE valid) AS customer_type,
               min(period) FILTER(WHERE valid) AS period,sum(net) FILTER(WHERE valid) AS net,
               min(area) AS area,min(price) AS price,sum(waiver) FILTER(WHERE valid) AS waiver,
               min(waiver_date) AS waiver_date,min(void_date) AS void_date,
               min(due_date) AS due_date, min(struct_pack(f := file,l := line)) AS location
        FROM lines WHERE bill_id IS NOT NULL GROUP BY bill_id HAVING bool_or(valid)""")

    db.execute(f"""CREATE TABLE toolkit.payments AS
        WITH valid AS (SELECT {text(rc, "bill_id", "p")} AS bill_id, {text(rc, "receipt_id", "p")} AS receipt_id,
         {bd._parsed(rc, "p", "date", bd._date)} AS date,{bd._parsed(rc, "p", "amount", bd._amount)} AS amount,
         {text(rc, "method", "p")} AS method,{text(rc, "nature", "p")} AS nature,p._file AS file,p._line AS line FROM receipt.raw p),
        adjusted AS (SELECT receipt_id, bool_or(kind='押金') AS deposit,
           sum(amount) FILTER(WHERE kind='退款') AS refund FROM adjustments GROUP BY 1)
        SELECT v.*,b.period,b.project,
          CASE WHEN b.bill_id IS NULL THEN 'unmatched' WHEN b.period<getvariable('year_start') THEN 'arrears'
               WHEN b.period>getvariable('as_of_month') THEN 'advance' ELSE 'current' END AS place,
          coalesce(a.deposit,false) OR regexp_matches(coalesce(v.nature::VARCHAR,''),'押金|保证金') AS deposit,coalesce(a.refund,0) AS refund
        FROM valid v LEFT JOIN checked_bills b USING(bill_id) LEFT JOIN adjusted a USING(receipt_id)
        WHERE v.date<=getvariable('as_of') AND v.amount IS NOT NULL""")
    _links(db, rv, "checked_bills")
    db.execute("SET VARIABLE owners = ?", [params["related_owners"]])

    props = """SELECT NULL::VARCHAR AS property_id, NULL::VARCHAR AS space_status,
        NULL::VARCHAR AS type, NULL::VARCHAR AS owner, NULL::VARCHAR AS city WHERE false"""
    if pm:
        props = f"""SELECT {text(pm, "property_id", "h")} AS property_id, {text(pm, "state", "h")} AS space_status,
                 {text(pm, "type", "h")} AS type, {text(pm, "owner", "h")} AS owner,
                 {text(pm, "city", "h")} AS city FROM property.raw h
                 QUALIFY row_number() OVER(PARTITION BY {text(pm, "property_id", "h")} ORDER BY h._file,h._line)=1"""
    db.execute(f"""CREATE TABLE toolkit.bills AS
        SELECT b.* EXCLUDE(location),b.location.f AS file,b.location.l AS line,h.owner,h.type,h.space_status,h.city,
        coalesce(list_contains(getvariable('owners')::VARCHAR[],h.owner),false) AS related,
        CASE WHEN related THEN 'related' WHEN list_contains(getvariable('related_types')::VARCHAR[],b.customer_type)
             THEN 'owner' ELSE 'institution' END AS party,
        coalesce(list_contains(getvariable('property_fees')::VARCHAR[],b.fee_item),false) AS selected,
        coalesce(list_contains(getvariable('classified')::VARCHAR[],b.fee_item),false) AS classified,
        coalesce(p.paid_before,0) AS paid_before,coalesce(p.paid_within,0) AS paid_within,
        e.reason AS exclusion,e.amount AS excluded_amount,e.adjustment_line
        FROM checked_bills b LEFT JOIN (
            SELECT bill_id,sum(amount) FILTER (WHERE date<getvariable('year_start')) AS paid_before,
            sum(amount) FILTER (WHERE date>=getvariable('year_start')) AS paid_within
            FROM toolkit.payments WHERE place <> 'unmatched' GROUP BY bill_id) p USING(bill_id)
        LEFT JOIN excluded_bills e USING(bill_id) LEFT JOIN ({props}) h USING(property_id)""")


def _ledger_facts(db, metas, params):
    bd._prepare(db, metas, params)
    _links(db, metas["receivable"], "ledger")
    rv = metas["receivable"]
    rc = metas["receipt"]
    pm = metas.get("property")

    def val(field, expr="text", meta=rv, alias="r"):
        column = bd._column(meta, field, alias) if meta else None
        if not column:
            return {
                "text": "NULL::VARCHAR",
                "date": "NULL::DATE",
                "number": "NULL::DECIMAL(24,6)",
            }[expr]
        if expr == "number":
            return f"try_cast({column} AS DECIMAL(24,6))"
        if expr == "date":
            return bd._date(column)
        return bd._text(column)

    property_join = ""
    if pm:
        property_join = f"""LEFT JOIN (SELECT {val("property_id", meta=pm, alias="p")} AS property_id,
         first({val("state", meta=pm, alias="p")}) AS space_status FROM property.raw p GROUP BY 1) h USING(property_id)"""
    db.execute(f"""CREATE TABLE toolkit.bills AS
        WITH details AS (SELECT {val("bill_id")} AS bill_id, min({val("due_date", "date")}) AS due_date,
        min({val("area", "number")}) AS area, min({val("price", "number")}) AS price,
        min({val("waiver_date", "date")}) AS waiver_date, min({val("void_date", "date")}) AS void_date,
        first(r._file ORDER BY r._file,r._line) AS file, first(r._line ORDER BY r._file,r._line) AS line
        FROM receivable.raw r GROUP BY 1)
        SELECT b.*, d.* EXCLUDE(bill_id), {"h.space_status" if pm else "NULL::VARCHAR"} AS space_status,
            CASE WHEN b.related THEN 'related' WHEN list_contains(getvariable('related_types')::VARCHAR[],b.customer_type::VARCHAR)
                 THEN 'owner' ELSE 'institution' END AS party,
            coalesce(list_contains(getvariable('property_fees')::VARCHAR[], b.fee_item::VARCHAR),false) AS selected,
            coalesce(list_contains(getvariable('classified')::VARCHAR[], b.fee_item::VARCHAR),false) AS classified,
            e.reason AS exclusion, e.amount AS excluded_amount, e.adjustment_line
        FROM ledger b JOIN details d USING(bill_id) LEFT JOIN excluded_bills e USING(bill_id) {property_join}""")
    receipt_id = val("receipt_id", meta=rc, alias="p")
    db.execute(f"""CREATE TABLE toolkit.payments AS
        WITH adjusted AS (SELECT receipt_id, bool_or(kind='押金') AS deposit,
           sum(amount) FILTER (WHERE kind='退款') AS refund FROM adjustments GROUP BY 1)
        SELECT x.*, {receipt_id} AS receipt_id, coalesce(a.deposit,false)
               OR regexp_matches(coalesce(x.nature::VARCHAR,''),'押金|保证金') AS deposit,
               coalesce(a.refund,0) AS refund
        FROM placed x JOIN receipt.raw p ON p._file=x.file AND p._line=x.line
        LEFT JOIN adjusted a ON a.receipt_id={receipt_id}""")


@contextmanager
def facts(task, spec, *, quality=False):
    store, metas, params, previous, key = inputs(task, spec)
    if not quality and "物业费本体" not in params["fee_classes"].values():
        raise FoundryError("请先在收费数据质量页由经理确认物业费本体的收费项目")
    folder = store.root / "toolkit"
    folder.mkdir(exist_ok=True)
    dest = folder / (key + ".duckdb")
    if not dest.exists():
        with exclusive(folder / (key + ".lock"), timeout=60):
            if not dest.exists():
                staging = folder / (uuid.uuid4().hex + ".partial")
                try:
                    with store.attach(metas) as db:
                        _prepare(task, db, metas, params, staging)
                    os.replace(staging, dest)
                finally:
                    staging.unlink(missing_ok=True)
                    staging.with_suffix(".partial.wal").unlink(missing_ok=True)
    with billing_connection(str(dest), task.root, read_only=True) as db:
        bd._window(db, params)
        db.execute("SET VARIABLE omit_related = ?", [params["exclude_related"]])
        yield db, metas, {**params, "_facts_version": key}, previous


def coverage(db):
    history = rows(
        db,
        """SELECT strftime(period,'%Y-%m') AS month, sum(net) AS due, sum(paid_before+paid_within) AS paid,
        count(*) AS bills, count(*) FILTER(WHERE paid_before+paid_within>=net) AS settled
        FROM bills WHERE period<=getvariable('as_of_month') GROUP BY 1 ORDER BY 1""",
    )
    if not history:
        return [], [], []
    months = {r["month"] for r in history}
    missing = [
        k
        for (k,) in db.execute(
            """SELECT strftime(day,'%Y-%m') FROM generate_series(?::DATE,
       getvariable('as_of_month'),INTERVAL 1 MONTH) AS t(day)""",
            [history[0]["month"] + "-01"],
        ).fetchall()
        if k not in months
    ]
    unpaid = [
        year
        for year in sorted({m[:4] for m in months})
        if not any(r["settled"] for r in history if r["month"].startswith(year))
    ]
    return history, missing, unpaid


def changes_sql(task, db, previous):
    """Compare bills with one specified prior export, including its original mapping."""
    path = bd.BillingDetailStore(task).database_path(previous["id"])
    db.execute("ATTACH '" + str(path).replace("'", "''") + "' AS prior (READ_ONLY)")

    def col(field):
        return bd._column(previous, field, "p")

    net = bd._amount(col("amount_net")) if col("amount_net") else bd._amount(col("amount_gross"))
    if not col("amount_net") and col("waiver"):
        net += " - coalesce(" + bd._amount(col("waiver")) + ", 0)"
    return f"""WITH old AS (SELECT {bd._text(col("bill_id"))} AS bill_id,
        min({bd._month(col("period"))}) AS old_period, min({bd._date(col("due_date")) if col("due_date") else "NULL::DATE"}) AS old_due,
        sum({net}) AS old_net FROM prior.raw p GROUP BY 1)
        SELECT bill_id, old_period, period, old_due, due_date, old_net, net, file, line
        FROM old JOIN bills USING(bill_id) WHERE old_period IS DISTINCT FROM period OR old_due IS DISTINCT FROM due_date
        OR old_net IS DISTINCT FROM net"""


# Use identical predicates to locate the assigned population at review time.
CHECKS = {
    "到期日缺失": ("bills", "due_date IS NULL", "net"),
    "重复收款单号": (
        "payments", "receipt_id IN (SELECT receipt_id FROM payments GROUP BY 1 HAVING count(*)>1)", "amount",
    ),
    "收款无对应账单": ("payments", "place='unmatched'", "amount"),
    "收款超过账单": ("bills", "paid_before+paid_within>net", "paid_before+paid_within-net"),
    "超期预收": ("payments", "period>date_trunc('month',date)+INTERVAL 12 MONTH", "amount"),
    "未归类费项": ("bills", "NOT classified", "net"),
}


def _changes(task, db, previous, metas, checks, records):
    if not previous:
        return [], 0
    db.execute("CREATE TEMP TABLE changed_bills AS " + changes_sql(task, db, previous))
    count, total = db.execute("""SELECT count(*), CASE WHEN count(old_net)=count(*)
        THEN sum(net-old_net) END FROM changed_bills""").fetchone()
    preview = rows(db, f"SELECT * FROM changed_bills ORDER BY bill_id LIMIT {CHANGE_PREVIEW}")
    issue = dict(rule="账单被改动", level="影响结果", impact="账龄", table="应收明细")
    if count > CHANGE_PREVIEW:
        # Keep mass corrections bounded like the other W23 findings. The review
        # always checks the full set against the assigned export, never this sample.
        locations = bd._lines(db, metas, "receivable", "SELECT file,line FROM changed_bills")
        summary = dict(count=count, amount=total, rows=locations)
        checks.append(dict(rule="账单被改动（明细可翻页）", **summary))
        records.append(dict(**issue, key="批量改动", **summary))
    else:
        for r in preview:
            delta = r["net"] - r["old_net"] if r["old_net"] is not None else None
            records.append(dict(**issue, key=r["bill_id"], amount=delta, rows=[r["line"]]))
    return preview, count


def quality(task, spec):
    with facts(task, spec, quality=True) as (db, metas, params, previous):
        history, missing, unpaid = coverage(db)
        checks = []
        records = []

        for label, (table, condition, amount) in CHECKS.items():
            sql = f"SELECT count(*), sum({amount}) FROM {table} WHERE {condition}"
            count, total = db.execute(sql).fetchone()
            locators = []
            if count:
                kind = "receipt" if table == "payments" else "receivable"
                locators = bd._lines(db, metas, kind, f"SELECT file,line FROM {table} WHERE {condition}")
            checks.append(
                {
                    "rule": label,
                    "count": count,
                    "amount": total or ZERO,
                    "rows": locators,
                }
            )
            if count:
                records.append(
                    {
                        **checks[-1],
                        "level": "影响结果",
                        "impact": "收缴率、预收和迁徙率",
                        "table": "收费明细",
                        "key": label,
                    }
                )

        changed, changes_count = _changes(task, db, previous, metas, checks, records)
        for label, values in (("账期缺失", missing), ("仅有未结账单", unpaid)):
            for val in values:
                records.append(
                    {
                        "rule": label,
                        "level": "影响结果",
                        "table": "应收明细",
                        "key": val,
                        "impact": "迁徙率",
                        "rows": [],
                        "message": val,
                    }
                )
        summary = rows(
            db,
            """SELECT exclusion, count(*) AS count, sum(amount) AS amount
            FROM exclusions GROUP BY 1 ORDER BY 1""",
        )
        fees = [
            r[0]
            for r in db.execute(
                "SELECT DISTINCT fee_item FROM bills WHERE fee_item IS NOT NULL ORDER BY 1"
            ).fetchall()
        ]
        complete = db.execute("SELECT avg((due_date IS NOT NULL)::INT) FROM bills").fetchone()[0]
        reconciliation = reconcile(spec["ledger"], params["ledger_tolerance"]) if spec.get("ledger") else None
        if reconciliation and not reconciliation["ok"]:
            records.append(
                {
                    "rule": "总账核对差异",
                    "level": "影响结果",
                    "table": "总账",
                    "key": "ledger",
                    "impact": "应收账龄",
                    "amount": reconciliation["difference"],
                    "rows": [],
                }
            )
        version = uuid.uuid4().hex
        receipt = metas["receipt"]
        proof = {
            "ledger": reconciliation is not None, "previous": previous is not None,
            "facts": params["_facts_version"], "as_of": params["as_of"],
            "receipt_basis": issues._id([f["sha256"] for f in receipt["files"]], receipt["confirmation"]["mapping"]),
        }
        if changed:
            proof.update(previous_id=previous["id"], previous_mapping=issues._id(previous["confirmation"]["mapping"]))
        if reconciliation:
            proof.update(ledger_tolerance=params["ledger_tolerance"], ledger_difference=str(reconciliation["difference"]))
        issues.record_issues(task, "W23", version, records, coverage=proof)
        return dict(
            id=version,
            _facts_version=params["_facts_version"],
            checks=checks,
            history=history,
            missing=missing,
            unpaid_years=unpaid,
            changes=changed,
            changes_count=changes_count,
            fees=fees,
            exclusions=summary,
            reconciliation=reconciliation,
            due_coverage=complete,
            adjustment_status="已核对" if summary or issues.template_version(task, "调整明细") else MISSING,
            estimate="bill_id" not in metas["receipt"]["confirmation"]["mapping"],
            receipt_id_available="receipt_id" in metas["receipt"]["confirmation"]["mapping"],
        )


def reconcile(values, tolerance):
    required = (
        "opening",
        "accrued",
        "paid",
        "waivers",
        "written_off",
        "transferred",
        "other",
        "closing",
    )
    if not isinstance(values, dict) or any(k not in values for k in required):
        raise FoundryError("请提供完整的期初、本期应计、收款、减免、核销、转出、其他调整与期末余额")
    opening, accrued, paid, waivers, written, transferred, other, closing = (
        numeric(values[k]) for k in required
    )
    expected = opening + accrued - paid - waivers - written - transferred + other
    return dict(
        expected=expected,
        closing=closing,
        difference=expected - closing,
        ok=abs(expected - closing) <= numeric(tolerance),
    )
