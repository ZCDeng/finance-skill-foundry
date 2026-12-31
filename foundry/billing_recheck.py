"""Check assigned W23 business records in the immutable, server-side billing facts."""

from __future__ import annotations

import json
import re

import duckdb

from foundry import data_issues as issues
from foundry.billing_detail import BillingDetailStore
from foundry.billing_quality import CHECKS, changes_sql, rows
from foundry.compute.billing_limits import billing_job
from foundry.duckdb_offline import billing_connection
from foundry.errors import FoundryError, WindowBusy
from foundry.finance_basis import numeric

MISSING = "缺少分派时或本次检查的收费依据，请核实原始明细并重查。"
BILLS = "分派时的账单未全部纳入本次检查，请核对应收单号和有效账期。"
PAYMENTS = "分派时的收款未全部纳入本次检查，请核对收款单号、对应账单和收款日期。"


def _facts(store, version):
    folder = store.root / "toolkit"
    if not re.fullmatch("[0-9a-f]{32}", version or "") or folder.is_symlink():
        raise FoundryError(MISSING)
    path = folder / (version + ".duckdb")
    if path.is_symlink() or not path.is_file():
        raise FoundryError(MISSING)
    return path


def _assigned_changes(task, store, db, original):
    previous = store.get(original.get("previous_id"))
    if issues._id(previous["confirmation"]["mapping"]) != original.get("previous_mapping"):
        raise FoundryError(MISSING)
    return changes_sql(task, db, previous)


def change_page(task, run, page, page_size):
    """Use the two immutable inputs of the selected quality run, not today's latest tables."""
    total = run["result"].get("changes_count", 0)
    offset = (page - 1) * page_size
    if offset >= total:
        raise FoundryError("该页超出账单改动范围")
    store = BillingDetailStore(task)
    path = issues._root(task) / (issues._id("W23", run["id"]) + ".json")
    try:
        proof = issues._read(path)["coverage"]
        if proof.get("facts") != run["data_version"]:
            raise FoundryError(MISSING)
        with billing_connection(str(_facts(store, proof["facts"])), task.root, read_only=True) as db:
            sql = _assigned_changes(task, store, db, proof)
            selected = rows(db, f"SELECT * FROM ({sql}) ORDER BY bill_id LIMIT ? OFFSET ?", [page_size, offset])
    except (OSError, ValueError, KeyError, TypeError, duckdb.Error) as exc:
        raise FoundryError(MISSING) from exc
    return {"rows": json.loads(json.dumps(selected, default=str)), "total": total, "page": page, "page_size": page_size}


def _changed(task, store, db, original):
    # A second copy of the changed export will be clean against its immediate
    # predecessor. Compare assigned bills with the original reference instead.
    targets = _assigned_changes(task, store, db, original)
    gap, = db.execute(f"""SELECT EXISTS (
        SELECT bill_id, old_period, old_due, old_net FROM ({targets})
        EXCEPT SELECT bill_id, period, due_date, net FROM rechecked.bills
    )""").fetchone()
    return "原账单的账期、到期日或应收净额仍与分派时的比较依据不符，请核实原账单。" if gap else ""


def _payments(db, rule, condition, same_receipts):
    if rule == "重复收款单号":
        # Renumbering is the correction. Match the underlying transactions with
        # multiplicity, so one payment cannot stand in for two identical ones.
        key = "bill_id, date, amount"
        eligible = "receipt_id IS NOT NULL"
        condition = eligible
    elif same_receipts:
        # Only identical files in identical order with the same mapping make
        # coordinates reliable, including unmatched receipts without numbers.
        key = "file, line"
        eligible = "place <> 'unmatched'"
    else:
        # Receipt numbers survive corrections to amounts and bill references.
        # Without a number, require the original transaction on the same bill.
        key = """receipt_id, CASE WHEN receipt_id IS NULL THEN bill_id END,
            CASE WHEN receipt_id IS NULL THEN date END, CASE WHEN receipt_id IS NULL THEN amount END"""
        eligible = "place <> 'unmatched'"
        # A previously matched receipt with the same number cannot also
        # account for a missing transaction in the assigned set.
        condition = f"{condition} OR receipt_id IN (SELECT receipt_id FROM payments WHERE {condition})"
    gap, = db.execute(f"""SELECT EXISTS (
        SELECT {key} FROM payments WHERE {condition}
        EXCEPT ALL SELECT {key} FROM rechecked.payments WHERE {eligible}
    )""").fetchone()
    return PAYMENTS if gap else ""


def _scope(task, store, db, rule, original, current):
    if rule == "账单被改动":
        return _changed(task, store, db, original)
    if rule in ("账期缺失", "仅有未结账单"):
        # A later first month can hide a gap; deleting a whole unpaid year
        # removes it from the normal per-year aggregation.
        gap, = db.execute("""SELECT EXISTS (
            SELECT bill_id, period FROM bills WHERE period <= date_trunc('month', ?::DATE)
            EXCEPT SELECT bill_id, period FROM rechecked.bills
        )""", [original["as_of"]]).fetchone()
        return BILLS if gap else ""
    table, condition, _ = CHECKS[rule]
    targets = f"SELECT bill_id FROM {table} WHERE {condition}"
    if table == "bills" or rule == "超期预收":
        if db.execute(f"SELECT EXISTS ({targets} EXCEPT SELECT bill_id FROM rechecked.bills)").fetchone()[0]:
            return BILLS
    if rule == "收款超过账单":
        condition = f"bill_id IN ({targets})"
    if table == "payments" or rule == "收款超过账单":
        basis = original.get("receipt_basis")
        return _payments(db, rule, condition, bool(basis and basis == current.get("receipt_basis")))
    return ""


def repair_gap(task, rule, start, latest):
    """Called only after a new run reports zero issues for the assigned rule."""
    original = start.get("coverage", {})
    current = latest.get("coverage", {})
    if original.get("as_of") != current.get("as_of"):
        return "统计截止日与分派时不一致，请按原统计日重新检查。"
    # Manually recorded checks predate billing facts. Keep their coverage
    # contract, but never accept a manual observation in place of a real run.
    if not original.get("facts") and not current.get("facts"):
        return issues.evidence_gap(latest, rule)
    if not original.get("facts") or not current.get("facts") or not original.get("as_of"):
        return MISSING
    try:
        if rule == "总账核对差异":
            if not current.get("ledger") or abs(numeric(current["ledger_difference"])) > numeric(
                original.get("ledger_tolerance", "0")
            ):
                return "请提供总账数据并按分派时的允许差额核对。"
            return ""
        store = BillingDetailStore(task)
        before = _facts(store, original["facts"])
        after = _facts(store, current["facts"])
        with billing_job(timeout=0), billing_connection(str(before), task.root, read_only=True) as db:
            db.execute("ATTACH '" + str(after).replace("'", "''") + "' AS rechecked (READ_ONLY)")
            return _scope(task, store, db, rule, original, current)
    except WindowBusy:
        return "正在处理其他收费任务，请稍后重新复核。"
    except (FoundryError, duckdb.Error, OSError, KeyError, TypeError, ValueError):
        return MISSING
