"""Immutable bill/invoice aging data. Building a base never consumes financial results."""
from __future__ import annotations

import uuid
import time
from decimal import Decimal
from datetime import date

import duckdb

from foundry import billing_detail as billing
from foundry.duckdb_offline import billing_connection
from foundry.errors import FoundryError
from foundry.finance_basis import BasisRequired, basis_state, current_window, window_path
from foundry.finance_scenarios import compute_receivables_aging
from foundry.fsutil import write_json_atomic
from foundry.period_result import read_json, valid_date
from foundry.task import now_iso

SCHEMES = {"calendar": ["未到期", "当年", "上年", "前年", "更早"],
           "months": ["未到期", "1–12个月", "13–24个月", "25–36个月", "36个月以上"]}
GROUPS = ("owner", "related", "institution")
INVOICE_BUCKETS = ["not_due", "0-30", "31-60", "61-90", "90+"]
FACTORS = {"元": Decimal(1), "万元": Decimal(10000), "千元": Decimal(1000), "亿元": Decimal(100000000),
           "yuan": Decimal(1), "ten_thousand_yuan": Decimal(10000)}


def yuan(value, unit):
    if unit not in FACTORS:
        raise FoundryError("账龄核对需要明确金额单位")
    return Decimal(str(value)) * FACTORS[unit]


def _age_sql(scheme):
    age = "date_diff('year', period, getvariable('as_of'))" if scheme == "calendar" else "months // 12"
    labels = SCHEMES[scheme]
    return (f"CASE WHEN months < 0 THEN '{labels[0]}' WHEN {age} = 0 THEN '{labels[1]}' "
            f"WHEN {age} = 1 THEN '{labels[2]}' WHEN {age} = 2 THEN '{labels[3]}' ELSE '{labels[4]}' END")


def _bill_rows(db, metas, params):
    billing._window(db, params)
    billing._prepare(db, metas, params)
    # Reuse the collection ledger: reversals offset the original bill, mixed
    # fee receipts are allocated once, unmatched prepayments never enter it.
    rv, pm = metas["receivable"], metas["property"]
    due = billing._column(rv, "due_date", "r")
    due = billing._date(due) if due else "NULL::DATE"
    state = billing._text(billing._column(pm, "state", "h"))
    project = billing._text(billing._column(pm, "project", "h"))
    db.execute("SET VARIABLE personal_types = ?", [params["personal_customer_types"]])
    db.execute(f"""
        CREATE TABLE aging.entries AS
        WITH states AS (
            SELECT {billing._text(billing._column(pm, "property_id", "h"))} AS property_id,
                   {state} AS space_status, {project} AS property_project
            FROM property.raw h
            QUALIFY row_number() OVER (PARTITION BY {billing._text(billing._column(pm, "property_id", "h"))}
                                      ORDER BY h._file, h._line) = 1
        ), due AS (
            SELECT {billing._text(billing._column(rv, "bill_id", "r"))} AS bill_id, min({due}) AS due_date
            FROM receivable.raw r GROUP BY 1
        ), unpaid AS (
            SELECT IF(related, 'related', 'owner') AS party, city, coalesce(project::VARCHAR, property_project::VARCHAR) AS project,
                   property_id, bill_id, owner AS counterparty, type::VARCHAR AS property_type,
                   space_status::VARCHAR AS space_status, fee_item::VARCHAR AS fee_item, period, due_date,
                   date_diff('month', period, getvariable('as_of')) AS months,
                   greatest(net-paid_before-paid_within, 0) AS balance,
                   IF(place='arrears', greatest(net-paid_before,0),0) AS opening
            FROM ledger LEFT JOIN states USING(property_id) LEFT JOIN due USING(bill_id)
            WHERE (related OR list_contains(getvariable('personal_types'), customer_type::VARCHAR))
              AND property_id IS NOT NULL AND NOT contains(coalesce(fee_item,''),'代收代缴')
        )
        SELECT *, {_age_sql(params["aging_scheme"])} AS bucket FROM unpaid
        WHERE balance > 0 OR opening > 0
    """)


def _invoice_rows(db, spec, as_of, window):
    invoices = spec.get("invoices") or []
    if not invoices:
        return INVOICE_BUCKETS
    if not isinstance(invoices, list) or not all(isinstance(x, dict) for x in invoices):
        raise FoundryError("发票必须是数组")
    scope = {"currency": window["currency"]}
    if any(x.get("currency", scope["currency"]) != scope["currency"] for x in invoices):
        raise FoundryError("发票与期间结果币种不一致")
    invoices = [{"currency": scope["currency"], "ledger": "AR", "unit": "元", **x} for x in invoices]
    activity = [{"currency": scope["currency"], "ledger": "AR", "unit": "元", **x} for x in spec.get("activity", [])]
    result = compute_receivables_aging(invoices, activity, as_of=as_of, scope=scope, buckets=spec.get("buckets"))
    cutoff = date.fromisoformat(as_of)
    rows = []
    for item in result["detail_rows"]:
        due = date.fromisoformat(item["due_date"])
        elapsed = (cutoff.year - due.year) * 12 + cutoff.month - due.month - int(cutoff.day < due.day)
        rows.append((item["organization"], item["customer"] or item["invoice_id"], item["invoice_id"],
                     due, elapsed, yuan(item["open_amount"], item["unit"]), item["bucket_label"]))
    if rows:
        db.executemany("""INSERT INTO aging.entries
            (party,city,project,property_id,bill_id,due_date,months,balance,bucket,opening)
            VALUES ('institution',?,'机构客户',?,?,?,?,?,?,0)""", rows)
    return ["not_due", *[b["name"] for b in spec["buckets"]]] if spec.get("buckets") else INVOICE_BUCKETS


def _summary(balance, households, old, opening):
    amount = balance or Decimal(0)
    return dict(balance=str(amount), households=households, average=str((amount / households).quantize(Decimal(".01")))
                if households else None, over_3y_ratio=str((old or 0) / amount) if amount else None,
                opening=str(opening or 0))


def _reconcile(db, basis):
    balance, older = db.execute("SELECT sum(balance),sum(balance) FILTER(WHERE months>=12) FROM entries").fetchone()
    result = {}
    for key, actual in (("ar_gross", balance), ("ar_over_1y", older)):
        ref = basis["items"].get(key)
        book = yuan(ref["value"], ref["unit"]) if ref else None
        amount = actual or Decimal(0)
        result[key] = dict(balance=str(amount), book_value=str(book) if ref else None,
                           coverage=str(amount / book) if book else None,
                           difference=str(amount - book) if ref else None)
    return {**result, **result["ar_gross"], "unit": "元"}


class OwnerAging:
    def __init__(self, task, *, window=None):
        self.task = task
        self.window = window or current_window(task, require_latest=False)
        if not self.window:
            raise FoundryError("请先选择期间结果")
        self.root = window_path(task, self.window) / "aging"

    def build(self, spec):
        if self.task.id != self.window["task_id"]:
            raise FoundryError("底表由月度分析的收费明细生成")
        active = current_window(self.task)
        if active and self.window["id"] != active["id"]:
            raise FoundryError("旧版本仅可查看已保存的账龄底表")
        as_of = valid_date(spec.get("as_of") or self.window["as_of"])
        store = billing.BillingDetailStore(self.task)
        standing = store.caliber()
        if not standing["confirmed"]:
            raise FoundryError("请先由财务经理确认收缴率口径")
        params = {**standing["effective"], "as_of": as_of}
        pass_through = {name for name, kind in params["fee_classes"].items() if kind == "代收代缴"}
        params["excluded_fee_items"] = sorted(set(params["excluded_fee_items"]) | pass_through | {"代收代缴"})
        ids = {row["kind"]: row["id"] for row in store.list() if row.get("confirmation")}
        ids.update({k: spec[k] for k in ("property", "receipt", "receivable") if k in spec})
        if not all(ids.get(k) for k in ("property", "receipt", "receivable")):
            raise FoundryError("需要已确认的房产主数据、实收和应收明细")
        metas = store.confirmed_details(ids)
        for kind, field in (("property", "owner"), ("receivable", "customer_type"), ("receivable", "fee_item")):
            if field not in metas[kind]["confirmation"]["mapping"]:
                raise FoundryError(f"账龄底表需要先确认 {field} 列")
        scheme = params["aging_scheme"]
        rid = uuid.uuid4().hex
        self.root.mkdir(parents=True, exist_ok=True)
        database = self.root / (rid + ".duckdb")
        try:
            with store.attach(metas) as db:
                db.execute("ATTACH '" + str(database).replace("'", "''") + "' AS aging")
                _bill_rows(db, metas, params)
                # The billing denominator also contains corporate properties that
                # cannot be added to the invoice book a second time.
                all_bills, included = db.execute("""
                    SELECT coalesce(sum(greatest(net-paid_before, 0)),0),
                           (SELECT coalesce(sum(opening),0) FROM aging.entries)
                    FROM ledger WHERE place='arrears'
                """).fetchone()
                opening = {"all_bills": str(all_bills), "owner_and_related": str(included),
                           "outside_owner_scope": str(all_bills-included)}
                from foundry.billing_quality import apply_aging_adjustments
                adjustments = apply_aging_adjustments(self.task, db, params, metas)
                buckets = _invoice_rows(db, spec, as_of, self.window)
                count = db.execute("SELECT count(*) FROM aging.entries WHERE balance>0").fetchone()[0]
        except (FoundryError, duckdb.Error, TypeError, ValueError, KeyError) as exc:
            database.unlink(missing_ok=True)
            if isinstance(exc, FoundryError):
                raise
            raise FoundryError("账龄计算失败，请核对明细、日期与发票字段") from exc
        record = dict(id=rid, window_id=self.window["id"], as_of=as_of, created_at=now_iso(), created_ns=time.time_ns(), count=count,
                      adjustments=adjustments, opening_reconciliation=opening, scheme=scheme, buckets=dict(owner=SCHEMES[scheme], related=SCHEMES[scheme], institution=buckets),
                      caliber_version=standing["confirmed"]["version"], detail_ids=ids, unit="元",
                      personal_customer_types=params["personal_customer_types"],
                      confirmations={k: m["confirmation"] for k, m in metas.items()})
        write_json_atomic(self.root / (rid + ".json"), record)
        return record

    def base(self, as_of=None):
        if as_of:
            valid_date(as_of)
        choices = [read_json(path) for path in self.root.glob("*.json")]
        found = [r for r in choices if r["window_id"] == self.window["id"] and (not as_of or r["as_of"] == as_of)]
        if not found:
            raise FoundryError("请先生成该统计日的账龄底表")
        return max(found, key=lambda row: (row["as_of"], row.get("created_ns", 0), row["id"]))

    def connection(self, meta):
        return billing_connection(str(self.root / (meta["id"] + ".duckdb")), self.task.root, read_only=True)

    def run(self, spec, *, role, organizations=()):
        group, level = spec.get("group", "owner"), spec.get("level", "city")
        dimensions = ["city", "project", "property_id", "bill_id"]
        levels = ("city", "project", "property", "bill")
        filters = ("city", "project", "property_id", "property_type", "space_status", "fee_item", "bucket")
        if group not in GROUPS or level not in levels:
            raise FoundryError("未知账龄对象或下钻层级")
        detail = role in ("manager", "analyst")
        if not detail and (level in ("property", "bill") or spec.get("property_id")):
            raise FoundryError("房产和账单明细仅经理和分析师可查看")
        # A monthly task can have many immutable snapshots. Never resolve an
        # older snapshot's accounting references against the task's live head.
        basis = basis_state(self.task, self.window)
        if basis["status"] != "confirmed" or basis.get("window_id") != self.window["id"]:
            raise BasisRequired(basis["status"], basis["pending"])
        meta = self.base(spec.get("as_of"))
        selected = dimensions[:levels.index(level) + 1]
        if level == "bill":
            selected += ["period", "due_date", "fee_item", "property_type", "space_status", "bucket"]
        where, args = ["party=?"], [group]
        if organizations:
            where.append("(list_contains(?,city) OR list_contains(?,project))")
            args.extend([list(organizations), list(organizations)])
        for key in filters:
            if spec.get(key):
                where.append(key + "=?")
                args.append(spec[key])
        totals = ("sum(balance),count(DISTINCT property_id) FILTER (WHERE balance>0),"
                  "sum(balance) FILTER(WHERE months>=36), sum(opening)")
        with self.connection(meta) as db:
            db.execute("CREATE TEMP TABLE filtered AS SELECT * FROM entries WHERE " + " AND ".join(where), args)
            summary = _summary(*db.execute("SELECT " + totals + " FROM filtered").fetchone())
            names = ",".join(selected)
            rows = db.execute(f"SELECT {names},{totals} FROM filtered "
                              + ("WHERE bill_id IS NOT NULL " if level == "bill" else "")
                              + "GROUP BY ALL HAVING sum(balance)>0 "
                              f"ORDER BY sum(balance) DESC, {names}").fetchall()
            buckets = db.execute("SELECT bucket,sum(balance) FROM filtered GROUP BY bucket").fetchall()
            top = db.execute("SELECT property_id,sum(balance) FROM filtered GROUP BY property_id "
                             "HAVING sum(balance)>0 ORDER BY sum(balance) DESC, property_id LIMIT 10").fetchall() if detail else []
            reconciliation = _reconcile(db, basis) if not organizations else {
                "ar_gross": {}, "ar_over_1y": {}, "scope": "仅含你可见的组织"}
        if not organizations:
            reconciliation["opening"] = meta.get("opening_reconciliation")
        return {"id": meta["id"], "adjustments": meta.get("adjustments") if not organizations else None,
                "summary": summary, "as_of": meta["as_of"], "unit": "元",
                "rows": [{**dict(zip(selected, row)), **_summary(*row[-4:])} for row in rows],
                "buckets": {k: str(v) for k, v in buckets}, "reconciliation": reconciliation,
                "top": [{"property_id": k, "balance": str(v)} for k, v in top],
                "theme": "operations", "finance_basis_id": basis["id"], "window_id": self.window["id"],
                "scheme": meta["scheme"], "caliber_version": meta["caliber_version"]}
