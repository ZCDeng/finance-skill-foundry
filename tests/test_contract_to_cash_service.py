"""Service, evidence, billing-rollup and demo-pack integration tests for contract_to_cash."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from foundry.analysis import AnalysisStore
from foundry.billing_detail import BillingDetailStore
from foundry.billing_rollup import generate_rollup
from foundry.billing_sample import write as write_sample_details
from foundry.dashboard_recompute import NotRerun, recipe_of
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.structure_records import ASSISTANT, MANAGER
from foundry.task import TaskStore

PERIOD = {"start": "2026-01-01", "end": "2026-08-31"}
WINDOW = {"cumulative": PERIOD}
DEMO_BOOK = Path(__file__).resolve().parents[1] / "foundry" / "resources" / "demo_pack" / "华宸物业_2026年度_全面预算与合同台账.xlsx"


def _add_json(task, tmp_path: Path, name: str, rows: list[dict], *, metadata=None) -> dict:
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return AnalysisStore(task).add_dataset(path, name=name, metadata=metadata or {})


def _single_table_spec(dataset_id: str, **extra) -> dict:
    return {
        "period": PERIOD,
        "as_of": "2026-08-31",
        "contracts": {
            "dataset_id": dataset_id,
            "columns": {
                "contract_id": "合同编号", "project": "项目", "city": "城市公司",
                "area": "面积", "price": "单价", "fee_mode": "计费方式",
                "start": "起始日", "end": "到期日", "vacancy_rate": "空置率",
            },
        },
        "measures": {
            "billed": {"alias": "contracts", "amount_column": "账单", "tax_included": True, **WINDOW},
            "collected": {"alias": "contracts", "amount_column": "实收", "basis": "bill", **WINDOW},
            "income": {"alias": "contracts", "amount_column": "收入", "tax_included": False, **WINDOW},
        },
        **extra,
    }


def test_single_table_run_drilldown_and_child_scenario_rule_override(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="合同到收款")
    ds = _add_json(task, tmp_path, "contracts", [
        {"合同编号": "HT-1", "项目": "海口·云海苑", "城市公司": "海口", "面积": 1000, "单价": 2,
         "计费方式": "包干制", "起始日": "2026-01-01", "到期日": "2027-12-31",
         "账单": 10600, "实收": 9000, "收入": 9800},
    ])
    store = FinanceStore(task, actor=MANAGER)
    out = store.contract_to_cash_run(_single_table_spec(ds["id"], tax_rate="0.06",
                                                        confirmed_rules=["proration", "vacancy", "tax_rate", "fee_ratio", "tolerance"]))
    assert out["execution_status"] == "succeeded"
    assert out["project_count"] == 1
    assert out["unmatched_amount"] == "0"
    assert out["rule_sources"]["tax_rate"] == "manager"

    run = store.analysis.get_run(out["run_id"])
    assert run["result"]["scenario_kind"] == "contract_to_cash"
    drill = store.drilldown_fact({"run_id": out["run_id"], "row": 0})
    assert drill["provenance_status"] == "verified"
    assert drill["total"] == 1

    # Child scenario overrides only tax_rate via top-level shallow merge.
    child = store.save_scenario({"parent_id": out["scenario_id"], "label": "3% 简易计税", "changes": {"tax_rate": "0.03"}})
    child_run = store.run_scenario({"scenario_id": child["id"]})
    assert child_run["execution_status"] == "succeeded"
    row = next(r for r in child_run["result"]["rows"] if r["row_type"] == "project")
    assert Decimal(row["c2c_income_gap_amount"]).quantize(Decimal("0.01")) == Decimal("-491.26")

    # Dashboard recompute explicitly refuses contract_to_cash with a dedicated reason.
    with pytest.raises(NotRerun, match="合同到收款"):
        recipe_of(store, run, elsewhere=False)


def test_evidence_gate_distinguishes_confirmed_estimated_partial_and_recipe_only_income(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="依据闸门")
    ds = _add_json(task, tmp_path, "contracts", [
        {"合同编号": "HT-1", "项目": "A", "城市公司": "海口", "面积": 1000, "单价": 2,
         "计费方式": "包干制", "起始日": "2026-01-01", "到期日": "2027-12-31",
         "账单": 15000, "实收": 12000, "收入": 14000},
        {"合同编号": "HT-2", "项目": "B", "城市公司": "海口", "面积": 1000, "单价": 2,
         "计费方式": "包干制", "起始日": "2026-01-01", "到期日": "2027-12-31",
         "账单": None, "实收": None, "收入": None},
    ])
    mgr = FinanceStore(task, actor=MANAGER)
    # 1) Manager-confirmed rules -> c2c_under_billed_amount on project row is answered;
    #    partial stage_total is missing_data; c2c_recognized_income_amount cannot answer without recipe.
    mgr_out = mgr.contract_to_cash_run(_single_table_spec(
        ds["id"], tax_rate="0.06", tolerance={"ratio": "0", "minimum": "0"},
        confirmed_rules=["proration", "vacancy", "tax_rate", "fee_ratio", "tolerance"],
    ))
    req = mgr.analysis_requirements_save({
        "context_id": mgr_out["context_id"],
        "question": "核对合同应计未开与确认收入",
        "items": [
            {"id": "under_a", "metric": "c2c_under_billed_amount", "label": "A应计未开"},
            {"id": "income_a", "metric": "c2c_recognized_income_amount", "label": "A确认收入"},
            {"id": "rev", "metric": "revenue", "label": "正式损益收入"},
        ],
    })
    # No bindings_without_engine_rows blocker for contract_to_cash metrics even though ledger has no `amount` column!
    under_item = next(i for i in req["support"]["items"] if i.get("requirement_item_id") == "under_a")
    assert "engine_output" in under_item["accepted_evidence"]
    assert not any("bindings_without_engine_rows" in (b.get("blockers") or []) for b in under_item.get("blocked_evidence") or [])

    prep = mgr.prepare_explanation({"run_ids": [mgr_out["run_id"]], "materiality": {"absolute": "1"}})
    facts = prep["facts"]
    f_under = next(f for f in facts if f["row"] == 0 and f["column"] == "c2c_under_billed_amount")
    f_income = next(f for f in facts if f["row"] == 0 and f["column"] == "c2c_recognized_income_amount")
    stage_idx = next(i for i, r in enumerate(mgr.analysis.get_run(mgr_out["run_id"])["result"]["rows"])
                     if r["row_type"] == "stage_total" and r["c2c_stage"] == "accrued_to_billed")
    f_partial = next(f for f in facts if f["row"] == stage_idx and f["column"] == "c2c_under_billed_amount")

    from foundry.finance_requirements import _location_evidence_status, _prepared_evidence

    idx = _prepared_evidence(mgr.analysis, {mgr_out["run_id"]: mgr.analysis.get_run(mgr_out["run_id"])})
    members = idx["members"]
    # Project A under-billed -> answered!
    st_under, meta_under = _location_evidence_status(
        {"metric": "c2c_under_billed_amount"}, {"run_id": mgr_out["run_id"], "row": 0, "column": "c2c_under_billed_amount"},
        members[(mgr_out["run_id"], 0, "c2c_under_billed_amount")],
    )
    assert st_under == "answered" and meta_under["evidence_basis"] == "engine_output"

    # Partial stage total -> missing_data (comparison_partial)!
    st_part, meta_part = _location_evidence_status(
        {"metric": "c2c_under_billed_amount"}, {"run_id": mgr_out["run_id"], "row": stage_idx, "column": "c2c_under_billed_amount"},
        members[(mgr_out["run_id"], stage_idx, "c2c_under_billed_amount")],
    )
    assert st_part == "missing_data" and meta_part["not_counted_reason"] == "comparison_partial"

    # c2c_recognized_income_amount without a recipe -> NOT answered!
    st_inc, _ = _location_evidence_status(
        {"metric": "c2c_recognized_income_amount"}, {"run_id": mgr_out["run_id"], "row": 0, "column": "c2c_recognized_income_amount"},
        members[(mgr_out["run_id"], 0, "c2c_recognized_income_amount")],
    )
    assert st_inc != "answered"

    # Formal P&L revenue cannot be answered by c2c_recognized_income_amount either!
    st_rev, _ = _location_evidence_status(
        {"metric": "revenue"}, {"run_id": mgr_out["run_id"], "row": 0, "column": "c2c_recognized_income_amount"},
        members[(mgr_out["run_id"], 0, "c2c_recognized_income_amount")],
    )
    assert st_rev != "answered"

    # 2) Assistant run (even if trying to pass confirmed_rules) -> c2c_under_billed_amount is estimated!
    asst = FinanceStore(task, actor=ASSISTANT, session_id="sess-1", snapshot_ids=[ds["id"]])
    asst_out = asst.contract_to_cash_run(_single_table_spec(
        ds["id"], tax_rate="0.06", tolerance={"ratio": "0", "minimum": "0"},
        confirmed_rules=["proration", "vacancy", "tax_rate", "fee_ratio", "tolerance"],
    ))
    assert asst_out["rule_sources"]["tax_rate"] == "assistant"
    prep2 = mgr.prepare_explanation({"run_ids": [asst_out["run_id"]], "materiality": {"absolute": "1"}})
    idx2 = _prepared_evidence(mgr.analysis, {asst_out["run_id"]: mgr.analysis.get_run(asst_out["run_id"])})
    st_est, meta_est = _location_evidence_status(
        {"metric": "c2c_under_billed_amount"}, {"run_id": asst_out["run_id"], "row": 0, "column": "c2c_under_billed_amount"},
        idx2["members"][(asst_out["run_id"], 0, "c2c_under_billed_amount")],
    )
    assert st_est == "estimated" and meta_est["evidence_basis"] == "estimate"
    assert f_under and f_income and f_partial


def test_forged_billing_rollup_and_missing_rollup_are_refused(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="防伪造汇总")
    contracts = _add_json(task, tmp_path, "contracts", [
        {"合同编号": "HT-1", "项目": "A", "面积": 1000, "单价": 2, "起始日": "2026-01-01", "到期日": "2027-12-31"},
    ])
    forged = _add_json(task, tmp_path, "fake_rollup", [
        {"project": "A", "period": "2026-01", "billed_net": "2000", "billed_gross": "2000", "relief": "0", "collected_as_of": "2000"},
    ], metadata={"kind": "billing_rollup"})
    store = FinanceStore(task, actor=MANAGER)

    # Asking for billing_rollup before manager generates one fails clearly.
    with pytest.raises(FoundryError, match="生成收费汇总"):
        store.contract_to_cash_run({
            "period": PERIOD,
            "contracts": {"dataset_id": contracts["id"], "columns": {"project": "项目", "start": "起始日", "end": "到期日", "area": "面积", "price": "单价"}},
            "measures": {"billed": {"source_kind": "billing_rollup"}},
        })

    # Passing a dataset that claims metadata.kind="billing_rollup" without registration is refused.
    with pytest.raises(FoundryError, match="登记"):
        store.contract_to_cash_run({
            "period": PERIOD,
            "contracts": {"dataset_id": contracts["id"], "columns": {"project": "项目", "start": "起始日", "end": "到期日", "area": "面积", "price": "单价"}},
            "measures": {"billed": {"source_kind": "billing_rollup", "dataset_id": forged["id"]}},
        })


def test_confirmed_workbook_derived_headers_and_demo_pack_600_contracts(tmp_path):
    """Real demo workbook confirmed through structure_propose/confirm ties to exact 600-contract totals."""
    assert DEMO_BOOK.is_file()
    task = TaskStore(tmp_path / "var").create(title="华宸合同台账")
    wb_ds = AnalysisStore(task).add_dataset(DEMO_BOOK, name="预算与合同台账", metadata={"mode": "workbook"})
    store = FinanceStore(task, actor=MANAGER)
    store.structure_propose(wb_ds["id"], source=MANAGER)
    proposal = store.structure_proposal_list({"dataset_id": wb_ds["id"]})["proposals"][0]
    contract_sheet = [s for s in proposal["sheets"] if "11·物业服务合同台账" in s["sheet"]]
    assert contract_sheet
    confirmed = store.structure_proposal_confirm({"dataset_id": wb_ds["id"], "sheets": contract_sheet})
    table_id = confirmed["snapshot_ids"]["11·物业服务合同台账"]
    table = store.analysis.read_dataset(table_id)
    # Confirm that the structure declaration renamed the original headers to col_B_项目名称 / organization / price.
    sample_cols = set(table["rows"][0])
    assert "col_B_项目名称" in sample_cols and "organization" in sample_cols and "price" in sample_cols

    out = store.contract_to_cash_run({
        "period": PERIOD,
        "as_of": "2026-08-31",
        "output_unit": "万元",
        "contracts": {
            "dataset_id": table_id,
            "columns": {
                "contract_id": "合同编号", "project": "项目名称", "city": "城市公司",
                "area": "在管建筑面积（㎡）", "price": "物业费单价（元/㎡/月）",
                "annual_amount": "年化饱和收入（万元）", "annual_amount_unit": "万元",
                "fee_mode": "计费方式", "start": "合同起始日", "end": "合同到期日",
                "vacancy_rate": "空置率", "price_clause": "调价条款",
            },
        },
        "measures": {
            "billed": {"alias": "contracts", "amount_column": "本年账单含税（万元）", "unit": "万元", **WINDOW},
            "collected": {"alias": "contracts", "amount_column": "本年实收（万元）", "unit": "万元", **WINDOW},
            "income": {"alias": "contracts", "amount_column": "本年确认收入（万元）", "unit": "万元", "tax_included": False, **WINDOW},
        },
    })
    assert out["execution_status"] == "succeeded", out.get("error")
    run = store.analysis.get_run(out["run_id"])
    proj = [r for r in run["result"]["rows"] if r["row_type"] in ("project", "chain_gap")]
    assert sum(Decimal(r["c2c_billed_net_amount"]) for r in proj) == Decimal("282670.7525")
    assert sum(Decimal(r["c2c_collected_amount"]) for r in proj) == Decimal("245726.6057")
    assert sum(Decimal(r["c2c_recognized_income_amount"]) for r in proj) == Decimal("269724.0003")
    assert out["chain_gap_count"] == 114
    assert len(run["result"]["detail_rows"]) == 600
    assert len(run["result"]["excluded_detail_rows"]) == 0


def test_billing_rollup_widens_top_level_session(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="汇总扩会话")
    task.record_session("root-sess", role="analysis")
    sample_dir = tmp_path / "billing"
    sample_dir.mkdir(parents=True, exist_ok=True)
    paths = write_sample_details(sample_dir)
    bstore = BillingDetailStore(task, actor=MANAGER)
    rec = bstore.add("receivable", [sample_dir / item["name"] for item in paths["receivable"]], name="应收")
    rct = bstore.add("receipt", [sample_dir / item["name"] for item in paths["receipt"]], name="实收")
    bstore.confirm(rec["id"])
    bstore.confirm(rct["id"])
    res = generate_rollup(bstore, {
        "receivable": rec["id"], "receipt": rct["id"], "as_of": "2026-08-31",
        "contract_fee_items": ["住宅物业服务费", "商办物业服务费"],
    })
    session = next(s for s in task.sessions() if s["session_id"] == "root-sess")
    assert res["dataset"]["id"] in session["snapshot_ids"]


def test_end_to_end_master_map_billing_rollup_and_contract_to_cash(tmp_path):
    """Full multi-table loop: contracts + registered billing rollup + confirmed master map + drilldown."""
    from foundry.master_map import MasterMapStore

    task = TaskStore(tmp_path / "var").create(title="多表闭环")
    # Contract ledger uses 「海口·云海苑」 while billing sample uses 「云海苑」 (and has other projects).
    contracts = _add_json(task, tmp_path, "contracts", [
        {"合同编号": "HT-YH", "项目": "海口·云海苑", "城市公司": "海口城市公司",
         "面积": 10000, "单价": "2.50", "计费方式": "包干制",
         "起始日": "2026-01-01", "到期日": "2027-12-31"},
    ])
    sample_dir = tmp_path / "billing"
    sample_dir.mkdir(parents=True, exist_ok=True)
    paths = write_sample_details(sample_dir)
    bstore = BillingDetailStore(task, actor=MANAGER)
    rec = bstore.add("receivable", [sample_dir / item["name"] for item in paths["receivable"]], name="应收")
    rct = bstore.add("receipt", [sample_dir / item["name"] for item in paths["receipt"]], name="实收")
    bstore.confirm(rec["id"])
    bstore.confirm(rct["id"])
    rollup = generate_rollup(bstore, {
        "receivable": rec["id"], "receipt": rct["id"], "as_of": "2026-08-31",
        "contract_fee_items": ["住宅物业服务费", "商办物业服务费"],
    })
    rollup_ds_id = rollup["dataset"]["id"]

    # Running multi-table without a confirmed map must fail clearly.
    store = FinanceStore(task, actor=MANAGER)
    spec = {
        "period": PERIOD,
        "as_of": "2026-08-31",
        "contracts": {
            "dataset_id": contracts["id"],
            "columns": {"contract_id": "合同编号", "project": "项目", "city": "城市公司",
                        "area": "面积", "price": "单价", "fee_mode": "计费方式",
                        "start": "起始日", "end": "到期日"},
        },
        "measures": {
            "billed": {"source_kind": "billing_rollup", "dataset_id": rollup_ds_id},
            "collected": {"source_kind": "billing_rollup", "dataset_id": rollup_ds_id},
        },
        "confirmed_rules": ["proration", "vacancy", "tolerance"],
    }
    with pytest.raises(FoundryError, match="项目对照表"):
        store.contract_to_cash_run(spec)

    # Forged dataset claiming metadata.kind="master_map" is refused too.
    forged_map = _add_json(task, tmp_path, "forged_map", [{"source": "contract", "key": "海口·云海苑"}],
                           metadata={"kind": "master_map"})
    with pytest.raises(FoundryError, match="项目对照表"):
        store.contract_to_cash_run({**spec, "map_dataset_id": forged_map["id"]})

    # Now propose and manager-confirm the real project map (auto-normalizes 海口·云海苑 <-> 云海苑!).
    mstore = MasterMapStore(task, actor=MANAGER)
    prop = mstore.propose({
        "sources": [
            {"source": "contract", "dataset_id": contracts["id"], "key_column": "项目", "city_column": "城市公司"},
            {"source": "billing", "dataset_id": rollup_ds_id, "key_column": "project", "amount_column": "billed_net"},
        ],
    })
    confirmed = mstore.confirm({
        "version_id": prop["id"],
        "content_hash": prop["content_hash"],
        "template_name": "华宸物业·海口",
        "template_scope": "海口城市公司",
    })
    assert confirmed["snapshot_dataset_id"]
    tpl_id = ((confirmed.get("template") or {}).get("template") or {}).get("id")
    assert tpl_id

    out = store.contract_to_cash_run({**spec, "save_settings_to_template_id": tpl_id})
    assert out["execution_status"] == "succeeded", out.get("error")
    assert out["map_dataset_id"] == confirmed["snapshot_dataset_id"]
    assert out["rollup_ids"] == [rollup["rollup"]["id"]]
    # Unmatched projects from the other 5 Haikou estates show up in unmatched_amount instead of vanishing!
    assert Decimal(out["unmatched_amount"]) > 0

    run = store.analysis.get_run(out["run_id"])
    yh = next(r for r in run["result"]["rows"] if r["row_type"] in ("project", "chain_gap") and "云海苑" in (r["project"] or ""))
    assert yh["c2c_accrued_amount"] == "200000"
    assert Decimal(yh["c2c_billed_net_amount"]) > 0
    assert Decimal(yh["c2c_collected_amount"]) > 0

    # Drilldown reaches contract row, rollup rows AND the confirmed map CSV row!
    row_idx = run["result"]["rows"].index(yh)
    drill = store.drilldown_fact({"run_id": out["run_id"], "row": row_idx})
    assert drill["provenance_status"] == "verified"
    seen_ds = {item["source"]["dataset_id"] for item in drill["rows"]}
    assert {contracts["id"], rollup_ds_id, confirmed["snapshot_dataset_id"]} <= seen_ds

    # Template now carries the saved calculation settings for next month!
    from foundry.master_map_templates import shelf_for, template_settings

    saved = template_settings(shelf_for(task), tpl_id)
    assert saved["contracts"]["columns"]["project"] == "项目"
    assert saved["output_unit"] == "元"

