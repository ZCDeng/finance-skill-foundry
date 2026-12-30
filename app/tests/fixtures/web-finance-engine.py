"""Replay a component command against a real, temporary finance task."""
import json
from pathlib import Path
import sys

from foundry.collection_metrics import evaluate_collection_health, resolve_entities, resolve_params
from foundry.finance_driver_templates import BOUNDARY_INPUTS
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore
from foundry.period_result import PeriodResultStore

root = Path(sys.argv[1])
tasks = TaskStore(root / "var")
command, spec = json.load(sys.stdin)
if command == "init":
    actual = root / "actual.csv"
    actual.write_text("management_account,amount,prior,rate\nrevenue,120,103,87.32%\ncost,72,61,\nexpense,15,20,\n")
    store = PeriodResultStore(root / "var")
    window = store.import_result([actual], period="2026-08", as_of="2026-08-31", currency="CNY", unit="元",
                                 close_status="external_closed", source_system="总账", imported_by="m")
    service = FinanceStore(tasks.get(window["task_id"]), actor="manager")
    sid = window["snapshot_ids"][0]
    scope = dict(organization="集团", currency="CNY", unit="元")
    context = service.save_context({"bindings": {"actual": sid}, "scopes": {"actual": {
        **scope, "period": "2026-08", "ledger": "L", "scenario": "actual"}}})
    run = service.run_metric({"context_id": context["id"], "metric": {"kind": "management_pnl"}})
    proposal = service.finance_basis_propose({"items": {
        key: {"run_id": run["id"], "row": 0, "column": col}
        for key, col in [("revenue", "revenue"), ("cost", "cost"), ("period_expense", "expense")]}})
    basis = service.finance_basis_confirm({"id": proposal["id"]})
    values = dict(opening_cash=160, opening_receivables=80, opening_ppe=300, opening_payables=60,
                  opening_debt=120, opening_equity=360, revenue=210, customer_receipts=190,
                  operating_expense=95, supplier_payments=90, depreciation=15, capex=35,
                  debt_drawdowns=10, debt_principal_repayments=25, dividends_paid=5, closing_restricted_cash=12)
    values.update(dict.fromkeys(BOUNDARY_INPUTS, 0))
    linked = root / "linked.json"
    linked.write_text(json.dumps([{**scope, "input_name": key, "amount": str(value),
                                   "period": "2026-07" if key.startswith("opening_") else "2026-08"}
                                  for key, value in values.items()]))
    linked_id = service.analysis.add_dataset(linked, name="三表输入")["id"]
    model = service.save_context({"bindings": {"inputs": linked_id}, "scopes": {"inputs": scope}})
    entities = resolve_entities({"entities": [dict(name="集团", sensitivity=True, values={
        "revenue": "1000", "cost": "813", "period_expense": "70", "collection_rate_current": "87.32%"})]}, {})
    health = evaluate_collection_health(entities, resolve_params({}))
    result = {**service.list_finance_context(), "contexts": [model, context], "health": health, "basis": basis}
else:
    service = FinanceStore(tasks.list()[0], actor="manager")
    result = {"open-source": service.open_source_locator, "run-metric": service.run_metric, "finance-scenario-save": service.save_scenario,
              "finance-scenario-run": service.run_scenario}[command](spec)
print(json.dumps(result, ensure_ascii=False))
