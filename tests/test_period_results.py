from __future__ import annotations

import csv
from decimal import Decimal
import os

import openpyxl
import pytest

from foundry.analysis import AnalysisStore
from foundry.billing_detail import BillingDetailStore
from foundry.errors import FoundryError
from foundry.finance_basis import BasisRequired, basis_state, theme_for
from foundry.finance_service import FinanceStore, SCENARIO_KINDS
from foundry.owner_aging import OwnerAging
from foundry.period_result import PeriodResultStore
from foundry import provision_matrix

META = dict(period="2026-08", as_of="2026-08-31", currency="CNY", unit="元", close_status="external_closed",
            source_system="总账", imported_by="admin1")


def source(tmp_path):
    path = tmp_path / "inputs.csv"
    path.write_text("revenue,ar_gross,ar_over_1y,provision\n1000,250,100,6\n")
    return path


@pytest.fixture
def case(tmp_path):
    store = PeriodResultStore(tmp_path / "var")
    window = store.import_result([source(tmp_path)], **META)
    return store, window, FinanceStore(store.tasks.get(window["task_id"]), actor="manager")


def prepare(case):
    _, window, service = case
    revision = service.analysis.save_analysis(dict(question="营业收入", bindings={"f": window["snapshot_ids"][0]},
                                                    sql="select * from f"))
    run = service.analysis.run_analysis(revision["id"])
    assert run["theme"] == "finance" and run["execution_status"] == "succeeded"
    return service.finance_basis_propose({"items": {
        key: {"run_id": run["id"], "row": 0, "column": key}
        for key in ("revenue", "ar_gross", "ar_over_1y", "provision")}})


def test_new_version_retains_one_month_and_shared_snapshots(case, tmp_path):
    store, first, service = case
    topic = store.tasks.create(title="专题", make_current=False)
    assert topic.meta()["kind"] == "topic"
    store.attach(first["id"], topic.id)
    sid = first["snapshot_ids"][0]
    assert os.path.samefile(topic.root / "analysis/datasets" / sid / "data.json",
                            service.task.root / "analysis/datasets" / sid / "data.json")
    assert AnalysisStore(topic).read_dataset(sid)["rows"][0]["revenue"] == "1000"
    p = prepare(case)
    service.finance_basis_confirm({"id": p["id"]})
    second = store.import_result([source(tmp_path)], **{**META, "close_status": "post_close_adjusted"})
    assert second["version"] == 2 and second["previous_id"] == first["id"]
    assert second["task_id"] == first["task_id"] and second["snapshot_ids"] != first["snapshot_ids"]
    assert len([t for t in store.tasks.list("all") if t.meta()["kind"] == "monthly"]) == 1
    assert basis_state(service.task)["status"] == "reconfirm"
    assert basis_state(service.task, first)["status"] == "confirmed"
    with pytest.raises(BasisRequired):
        AnalysisStore(topic).save_analysis({"theme": "operations"})
    with pytest.raises(BasisRequired):
        service.analysis.save_analysis({"theme": "operations"})
    assert service.analysis.read_dataset(sid)["metadata"]["period_result_id"] == first["id"]


def test_revised_pack_can_keep_one_file_unchanged(tmp_path):
    store = PeriodResultStore(tmp_path / "var")
    unchanged = source(tmp_path)
    changed = tmp_path / "net.csv"
    changed.write_text("net\n25\n")
    first = store.import_result([unchanged, changed], **META)
    changed.write_text("net\n30\n")
    second = store.import_result([unchanged, changed], **META)
    assert second["version"] == 2 and second["task_id"] == first["task_id"]
    analysis = AnalysisStore(store.tasks.get(first["task_id"]))
    for window, amount in ((first, "25"), (second, "30")):
        datasets = [analysis.read_dataset(sid) for sid in window["snapshot_ids"]]
        assert len(datasets) == 2
        assert all(item["metadata"]["period_result_id"] == window["id"] for item in datasets)
        assert [item["rows"][0]["net"] for item in datasets if "net" in item["rows"][0]] == [amount]


@pytest.mark.parametrize("invalid", ["period", "currency", "unit", "as_of"])
def test_invalid_metadata_does_not_register_window(tmp_path, invalid):
    store = PeriodResultStore(tmp_path / "var")
    with pytest.raises(FoundryError, match="MISSING_SCOPE"):
        store.import_result([source(tmp_path)], **{**META, invalid: ""})
    assert store.windows() == [] and store.tasks.list() == []


@pytest.mark.parametrize("value,code", [("=1+2", "formula_without_cache"), ("#REF!", "cached_error")])
def test_health_rejects_whole_batch_without_partial_task(tmp_path, value, code):
    path = tmp_path / "bad.xlsx"
    book = openpyxl.Workbook()
    book.active.append(["项目", "金额"])
    book.active.append(["收入", value])
    book.save(path)
    store = PeriodResultStore(tmp_path / "var")
    with pytest.raises(FoundryError, match=code):
        store.import_result([source(tmp_path), path], **META)
    assert store.windows() == [] and store.tasks.list() == []


def test_gate_all_scenarios_and_no_unbound_topic(case):
    store, window, service = case
    assert theme_for("transaction_review") == "toolbox"
    assert theme_for("provision_matrix") == "finance"
    context = service.save_context(dict(name="月结", bindings={"f": window["snapshot_ids"][0]}))
    for kind in sorted(SCENARIO_KINDS - {"transaction_review", "provision_matrix"}):
        scenario = service.save_scenario(dict(context_id=context["id"], kind=kind, inputs={}))
        assert scenario["theme"] == "operations"
        with pytest.raises(BasisRequired):
            service.run_scenario(dict(scenario_id=scenario["id"]))
    with pytest.raises(BasisRequired):
        BillingDetailStore(service.task).collection_run({})
    with pytest.raises(BasisRequired):
        AnalysisStore(store.tasks.create(title="未选期间")).save_analysis({"theme": "operations"})


def test_manager_only_finance_sources_and_reconfirmation(case):
    _, w, service = case
    actor = FinanceStore(service.task, actor="assistant")
    proposal = prepare(case)
    with pytest.raises(FoundryError, match="manager"):
        actor.finance_basis_confirm({"id": proposal["id"]})
    with pytest.raises(FoundryError, match="经理"):
        service.analysis.save_analysis({"theme": "operations"})
    service.finance_basis_confirm({"id": proposal["id"]})
    ctx = service.save_context(dict(name="月结", bindings={"f": w["snapshot_ids"][0]}))
    for bad in (1000, {"alias": "f", "source_row": 1, "column": "revenue"}, {"basis": "provision"}):
        scenario = service.save_scenario(dict(kind="collection_health", context_id=ctx["id"],
            inputs={"entities": [{"name": "集团", "values": {"revenue": bad}}]}))
        with pytest.raises(FoundryError, match="只能引用"):
            service.run_scenario({"scenario_id": scenario["id"]})
    rev = service.analysis.save_analysis(dict(question="经营", theme="operations", bindings=ctx["bindings"], sql="select * from f"))
    run = service.analysis.run_analysis(rev["id"])
    assert run["finance_basis_id"] == proposal["id"]
    with pytest.raises(FoundryError, match="实际数"):
        actor.finance_basis_propose({"items": {"revenue": {"run_id": run["id"], "row": 0, "column": "revenue"}}})
    proposal = prepare(case)
    service.finance_basis_confirm({"id": proposal["id"]})
    assert service.analysis.get_run(run["id"])["basis_outdated"]


def billing(case, tmp_path, scheme="calendar"):
    b = BillingDetailStore(case[2].task, actor="manager")
    tables = {
        "property": [["房产编号", "项目", "城市公司", "产权归属", "空间状态", "房产类型"],
                     ["P1", "社区", "上海", "业主", "自住", "住宅"], ["P2", "社区", "上海", "地产", "空置", "车位"]],
        "receivable": [["应收单号", "房产编号", "客户性质", "账期", "收费项目", "应收净额", "单据状态", "到期日"],
                       ["A", "P1", "个人", "2025-07", "物业费", "120", "正常", "2025-08-05"],
                       ["A", "P1", "个人", "2025-07", "物业费", "-10", "冲红", ""],
                       ["B", "P2", "个人", "2026-01", "物业费", "50", "正常", ""],
                       ["C", "P1", "个人", "2026-01", "代收代缴", "37", "正常", ""],
                       ["D", "P1", "个人", "2026-01", "物业费", "75", "作废", ""]],
        "receipt": [["收款单号", "应收单号", "收款日期", "收款金额", "款项性质"],
                    ["R1", "A", "2025-10-01", "10", "实收"], ["R2", "A", "2026-02-01", "20", "实收"],
                    ["R3", "", "2026-02-01", "70", "预收"], ["R4", "A", "2026-09-01", "80", "实收"]],
    }
    for kind, rows in tables.items():
        path = tmp_path / (kind + ".csv")
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(rows)
        saved = b.add(kind, [path], name=kind)
        b.confirm(saved["id"])
    b.caliber_confirm(params={"aging_scheme": scheme})
    return b


def test_aging_base_and_provision_policy(case, tmp_path):
    _, _, manager = case
    b = billing(case, tmp_path)
    aging = OwnerAging(manager.task)
    meta = aging.build({"invoices": [{"invoice_id": "I", "organization": "上海", "customer": "商户",
                                     "due_date": "2026-08-01", "amount": "30"}]})
    assert meta["count"] == 3
    with pytest.raises(BasisRequired):
        aging.run({}, role="manager")
    empty = provision_matrix.estimate(manager, {})
    assert empty["total"] is None and empty["reason"] and all(r["provision"] is None for r in empty["rows"])
    assistant = FinanceStore(manager.task, actor="assistant")
    rates = {key: {bucket: "0.10" for bucket in buckets} for key, buckets in meta["buckets"].items()}
    policy = assistant.provision_policy_propose(dict(effective_period="2026-08", rates=rates))
    with pytest.raises(FoundryError, match="manager"):
        assistant.provision_policy_confirm({"id": policy["id"]})
    manager.provision_policy_confirm({"id": policy["id"]})
    manager.finance_basis_confirm({"id": prepare(case)["id"]})
    for level in ("city", "project", "property", "bill"):
        result = aging.run({"level": level}, role="manager")
        assert Decimal(result["summary"]["balance"]) == 80
        assert Decimal(result["summary"]["opening"]) == 100
        assert sum(Decimal(row["balance"]) for row in result["rows"]) == 80
        assert Decimal(result["reconciliation"]["difference"]) == -90
    assert result["rows"][0]["bucket"] == "上年" and str(result["rows"][0]["due_date"]) == "2025-08-05"
    for role in ("admin", "viewer", "assistant"):
        assert not aging.run({"level": "project"}, role=role)["top"]
        with pytest.raises(FoundryError):
            aging.run({"level": "property"}, role=role)
    result = provision_matrix.run(manager, {})
    assert result["evidence_label"] == "估算" and Decimal(result["total"]) == 16
    assert Decimal(result["difference"]) == 10 and len(result["groups"]) == 3
    assert not provision_matrix.follow_up(manager, result["id"], "adjustment")["include_in_management_pnl"]
    assert not provision_matrix.follow_up(manager, result["id"], "journal")["posted"]
    b.caliber_confirm(params={"aging_scheme": "months"})
    later = aging.build({})
    assert later["id"] != meta["id"]
    assert "13–24个月" in aging.run({}, role="manager")["buckets"]
    with pytest.raises(FoundryError, match="PROVISION_BUCKET_MISMATCH"):
        provision_matrix.estimate(manager, {})


def test_undecided_direction_and_wide_statement_columns(tmp_path):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).parent / "fixtures/structure/build_huachen_like.py"
    spec = importlib.util.spec_from_file_location("close_ledger_fixture", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    ledger = tmp_path / "ledger.xlsx"
    ledger.write_bytes(fixture.no_category_ledger())
    store = PeriodResultStore(tmp_path / "var")
    with pytest.raises(FoundryError, match="DIRECTION_UNDECIDED"):
        store.import_result([ledger], **META)
    assert not store.windows()
    book = openpyxl.Workbook()
    book.active.title = "利润表"
    book.active.append(["科目名称", "实际金额", "预算金额"])
    book.active.append(["营业收入", 100, 90])
    book.active.append(["营业成本", 60, 52])
    book.active.append(["期间费用", 11, 10])
    path = tmp_path / "pnl.xlsx"
    book.save(path)
    window = store.import_result([path], column_roles={"利润表": {"A": "account_name", "B": "actual", "C": "budget"}}, **META)
    finance = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
    table = next(d for d in finance.analysis.published_datasets() if d["name"] == "利润表")
    ctx = finance.save_context({"name": "利润", "bindings": {"pnl": table["id"]}})
    run = finance.run_metric({"context_id": ctx["id"], "metric": {"kind": "management_pnl"}})
    assert run["execution_status"] == "succeeded", run.get("error")
    assert {r["scenario"]: Decimal(r["profit"]) for r in run["result"]["rows"]} == {"actual": 29, "budget": 28}
    assert {r["source_rows"][0]["source_locator"]["excel_range"] for r in run["result"]["rows"]} == {
        "利润表!B2", "利润表!C2"}


@pytest.fixture
def formal_pack(tmp_path):
    from foundry.structure_templates import TemplateRegistry

    store = PeriodResultStore(tmp_path / "var")
    shelf = TemplateRegistry(store.var)
    roles = {"利润表": {"A": "account_name", "B": "actual", "C": "budget"}}

    def workbook(month, actual=100, header="实际金额", *, mixed=False):
        book = openpyxl.Workbook()
        book.active.title = "利润表"
        for row in (["科目名称", header, "预算金额"], ["营业收入", actual, 90], ["营业成本", 60, 52],
                    ["期间费用", 11, 10]):
            book.active.append(row)
        if mixed:
            other = book.create_sheet("费用明细")
            for row in (("科目名称", "金额"), ("管理费用", 30), ("销售费用", 50)):
                other.append(row)
        path = tmp_path / f"{month}.xlsx"
        book.save(path)
        return path

    def load(month, path, **kwargs):
        period = f"2026-{month:02d}"
        spec = {**META, "period": period, "as_of": period + "-28", "imported_by": f"member-{month}", **kwargs}
        window = store.import_result([path], **spec)
        finance = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
        proposal, = finance.structure_proposal_list({})["proposals"]
        table = next(d for d in finance.analysis.published_datasets() if d["name"] == "利润表")
        return finance, proposal, table

    return store, shelf, roles, workbook, load


def test_late_explicit_assistant_acknowledgement_cannot_replace_manager_mapping(formal_pack):
    _, shelf, roles, workbook, load = formal_pack
    older, _, _ = load(7, workbook(7), actor="assistant", column_roles=roles)
    pending, = older.structure_confirmation_list({})["confirmations"]
    assert not pending["sheets"][0].get("template_id") and not shelf.list()
    corrected = {"利润表": {"A": "account_name", "B": "budget", "C": "actual"}}
    load(8, workbook(8), column_roles=corrected)
    approved, = shelf.list()
    older.structure_acknowledge({"id": pending["id"]})
    later, _, table = load(9, workbook(9, 180), actor="assistant")
    assert later.analysis.read_dataset(table["id"])["rows"][0]["actual"] == "90"
    assert shelf.list() == [approved]


def test_explicit_mapping_survives_an_unrelated_automatic_match(formal_pack):
    _, shelf, roles, workbook, load = formal_pack
    load(7, workbook(7, mixed=True), column_roles=roles)
    corrected = {"利润表": {"A": "account_name", "B": "budget", "C": "actual"}}
    manager, proposal, table = load(8, workbook(8, mixed=True), column_roles=corrected)
    assert [m["sheet"] for m in proposal["template_matches"] if m["auto_apply"]] == ["费用明细"]
    assert manager.analysis.read_dataset(table["id"])["rows"][0]["actual"] == "90"
    pending, = manager.structure_confirmation_list({})["confirmations"]
    assert pending["state"] == "pending_acknowledgement"
    later, _, table = load(9, workbook(9, 180), actor="assistant")
    assert later.analysis.read_dataset(table["id"])["rows"][0]["actual"] == "90"
    assert pending["sheet_sources"] == {"利润表": "manager", "费用明细": "template"}
    before = {t["sheet"]: t["weight"] for t in shelf.list()}
    manager.structure_acknowledge({"id": pending["id"]})
    assert {t["sheet"]: t["weight"] for t in shelf.list()} == {**before, "费用明细": before["费用明细"] + 1}


def test_mixed_assistant_import_waits_for_acknowledgement_and_cannot_revert_a_correction(formal_pack):
    _, shelf, roles, workbook, load = formal_pack
    load(7, workbook(7, mixed=True), column_roles=roles)
    before = shelf.list()
    alternate = {"利润表": {"A": "account_name", "B": "budget", "C": "actual"}}
    manager, _, _ = load(8, workbook(8, mixed=True), actor="assistant", column_roles=alternate)
    pending, = manager.structure_confirmation_list({})["confirmations"]
    assert pending["sheet_sources"] == {"利润表": "assistant", "费用明细": "template"}
    assert shelf.list() == before
    load(9, workbook(9), column_roles=roles)
    manager.structure_acknowledge({"id": pending["id"]})
    later, _, table = load(10, workbook(10, 180), actor="assistant")
    assert later.analysis.read_dataset(table["id"])["rows"][0]["actual"] == "180"


def test_acknowledgement_can_create_the_first_mapping(formal_pack):
    _, shelf, roles, workbook, load = formal_pack
    manager, _, _ = load(7, workbook(7), actor="assistant", column_roles=roles)
    pending, = manager.structure_confirmation_list({})["confirmations"]
    assert not shelf.list()
    manager.structure_acknowledge({"id": pending["id"]})
    saved, = shelf.list()
    assert saved["declaration"]["statement_roles"] == roles["利润表"]


def test_formal_import_shares_only_committed_manager_mappings(tmp_path, formal_pack):
    store, shelf, roles, workbook, load = formal_pack
    aug = workbook(8)
    bad = tmp_path / "unreadable.txt"
    bad.write_text("bad")
    with pytest.raises(FoundryError):
        store.import_result([aug, bad], column_roles=roles, **META)
    assert not shelf.list() and not store.windows()
    load(7, aug, actor="assistant", column_roles=roles)
    assert not shelf.list()
    load(8, aug, column_roles=roles)
    template, = shelf.list()
    assert template["declaration"]["statement_roles"] == roles["利润表"]
    finance, proposal, table = load(9, workbook(9, 180), actor="assistant")
    match, = proposal["template_matches"]
    assert match["template_id"] == template["id"] and match["auto_apply"]
    applied, = finance.structure_confirmation_list({})["confirmations"]
    assert applied["source"] == "template" and applied["state"] == "pending_acknowledgement"
    assert shelf.list() == [template]
    context = finance.save_context({"name": "九月", "bindings": {"pnl": table["id"]}})
    run = finance.run_metric({"context_id": context["id"], "metric": {"kind": "management_pnl"}})
    rows = run["result"]["rows"]
    assert {r["scenario"]: Decimal(r["profit"]) for r in rows} == {"actual": 109, "budget": 28}
    assert {r["source_rows"][0]["source_locator"]["excel_range"] for r in rows} == {"利润表!B2", "利润表!C2"}
    _, changed, _ = load(10, workbook(10, header="其他金额"), actor="assistant")
    assert not any(m["auto_apply"] for m in changed["template_matches"])
    replacement = {"利润表": {"A": "account_name", "B": "budget", "C": "actual"}}
    current, _, selected = load(11, workbook(11, 220), column_roles=replacement)
    assert current.analysis.read_dataset(selected["id"])["rows"][0]["actual"] == "90"
    # A late acknowledgement must not replace a more recent explicit correction.
    finance.structure_acknowledge({"id": applied["id"]})
    later, _, reused = load(12, workbook(12, 240), actor="assistant")
    assert later.analysis.read_dataset(reused["id"])["rows"][0]["actual"] == "90"
    from foundry.structure_templates import disable_template
    disable_template(later, template["id"])
    _, disabled, _ = load(6, workbook(6), actor="assistant")
    assert disabled["template_matches"] == []


def test_two_members_reuse_the_formal_pack_without_losing_unmatched_sheets(tmp_path):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from foundry.sample_task import pack_dir
    from foundry.web.app import create_app

    workspace = uuid4().hex
    store = PeriodResultStore(tmp_path / "workspaces" / workspace / "var")
    app = create_app(tmp_path, accounts={role: dict(id=role, role=role, workspace=workspace)
                                        for role in ("manager", "analyst")})
    for role, month, day in (("manager", "08", "31"), ("analyst", "09", "30")):
        path = next(pack_dir().glob(f"*年{month}月_月结*.xlsx"))
        with TestClient(app) as client:
            auth = client.get("/api/session", headers={"Authorization": "Bearer " + role}).raise_for_status().json()
            response = client.post("/api/period-results/import", headers={"X-CSRF-Token": auth["csrfToken"]},
                files={"files": (path.name, path.read_bytes())}, data={
                    "period": f"2026-{month}", "as_of": f"2026-{month}-{day}", "direction": "debit_positive",
                    "currency": "CNY", "unit": "万元", "close_status": "external_closed", "source_system": "合成"})
        window = response.raise_for_status().json()
        assert window["imported_by"] == role
        service = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
        confirmation, = service.structure_confirmation_list({})["confirmations"]
        assert len(confirmation["snapshot_ids"]) == 12
        assert len(window["snapshot_ids"]) == 13
    proposal, = service.structure_proposal_list({})["proposals"]
    applied = {m["sheet"] for m in proposal["template_matches"] if m["auto_apply"]}
    assert len(applied) == 10 and {"01·核心指标看板", "05·合并资产负债表"} <= applied
    assert confirmation["source"] == "template" and confirmation["triggered_by_actor"] == "assistant"
    table = service.analysis.read_dataset(confirmation["snapshot_ids"]["11·城市公司明细表"])
    assert "24356.5232" in {str(v) for row in table["rows"] for v in row.values()}


def test_template_save_failure_keeps_one_published_window_and_reports_the_warning(tmp_path, monkeypatch):
    from foundry.structure_templates import TemplateRegistry

    store = PeriodResultStore(tmp_path / "var")
    original = TemplateRegistry.create

    def unavailable(shelf, **fields):
        if shelf.var_root == store.var:
            raise OSError("unavailable")
        return original(shelf, **fields)

    monkeypatch.setattr(TemplateRegistry, "create", unavailable)
    book = openpyxl.Workbook()
    for data in (("科目名称", "金额"), ("营业收入", 100), ("营业成本", 60), ("期间费用", 11)):
        book.active.append(data)
    path = tmp_path / "ledger.xlsx"
    book.save(path)
    window = store.import_result([path], **META)
    assert store.windows() == [window] and window["version"] == 1
    assert any(w["code"] == "template_save_failed" for w in window["warnings"])
    assert len(window["snapshot_ids"]) == 2


def test_preliminary_ceiling_only_caps_stronger_conclusions(monkeypatch):
    from foundry import evidence_labels
    monkeypatch.setattr(evidence_labels, "label_evidence", lambda **kw: [])
    args = dict(claims=[], fact_ids=[], runs={}, recipe_results=[], consistency_results=[], older=[],
                row_estimates={}, datasets={"a": {"close_status": "preliminary_closed"}}, source_read_failures=[])
    for original in ("decision_grade", "research_grade", "unsupported", "assumption_led"):
        monkeypatch.setattr(evidence_labels, "evidence_posture", lambda *_: {"level": original})
        actual = evidence_labels._evidence_fields({}, **args)["evidence_posture"]["level"]
        assert actual == ("preliminary" if original in ("decision_grade", "research_grade") else original)


def test_automatic_does_not_take_the_last_organization_as_the_company(case):
    _, window, service = case
    revision = service.analysis.save_analysis({
        "question": "两个城市分别的营业收入",
        "bindings": {"f": window["snapshot_ids"][0]},
        "sql": "select revenue from f union all select revenue from f",
    })
    result = service.analysis.run_analysis(revision["id"])
    assert result["execution_status"] == "succeeded"
    with pytest.raises(FoundryError, match="多个候选行"):
        service.finance_basis_propose({"auto": True})
