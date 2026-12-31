"""August collection gap through real Web and assistant tools."""

import asyncio
from decimal import Decimal as D
import json

from openpyxl import Workbook
import pytest

from foundry import collection_budget, data_issues
from foundry.agent_server import dispatcher
from foundry.billing_detail import BillingDetailStore
from foundry.collection_evidence import resolve
from foundry.data_templates import build_template
from foundry.errors import FoundryError
from foundry.identity import current
from foundry.web.deps import Principal
import test_aging_policy_flow as aging
from test_period_view import create_workspace, ok, statement
from web_helpers import call

company = aging.company
GAP = {"comparison": "budget", "as_of": "2026-08-31"}
EFFORT = {"budget": 2, "options": [dict(band="未满1年", stage="电话催收", cost=100, rate=".20")]}


def rows(task, tmp):
    store = BillingDetailStore(task, actor="manager")
    for kind, lines in {
        "property": ["房产编号,项目,城市公司,房产类型", "P1,甲,广州,住宅", "P2,乙,深圳,商办"],
        "receivable": [
            "应收单号,房产编号,项目,收费项目,账期,应收净额,单据状态",
            "A,P1,甲,物业费,2026-08,600,正常",
            "B,P2,乙,物业费,2026-08,300,正常",
        ],
        "receipt": [
            "收款单号,应收单号,收款日期,收款金额,款项性质",
            "1,A,2026-08-01,480,当期",
            "2,B,2026-07-01,45,预收",
            "3,B,2026-08-12,150,当期",
        ],
    }.items():
        f = tmp / (kind + ".csv")
        f.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        store.confirm(store.add(kind, [f], name=kind)["id"])
    store.caliber_confirm(params={"fee_classes": {"物业费": "物业费本体"}})
    book = Workbook()
    book.active.append(["区域", "预算应收", "预算已收"])
    book.active.append(["华南", 1000, 800])
    sheet = book.create_sheet("区域对应")
    sheet.append(["城市公司", "区域"])
    sheet.append(["广州", "华南"])
    sheet.append(["深圳", "华南"])
    f = tmp / "区域预算.xlsx"
    book.save(f)
    data_issues.import_workbook(task, f)
    collection_budget.confirm(task, "confirm", "manager")


def add_monthly(task, tmp):
    book = build_template("T4")
    sheet = book["收缴预算"]
    sheet.cell(4, 18, "阶段")
    for city, project, kind, due, paid in [
        ("广州", "甲", "住宅", 700, 560),
        ("深圳", "乙", "商办", 300, 240),
    ]:
        for key, value in [("预算应收", due), ("预算已收", paid)]:
            sheet.append([city, project, kind, key, *([0] * 7), value, *([0] * 4), value, "当期"])
    path = tmp / "月度预算.xlsx"
    book.save(path)
    data_issues.import_workbook(task, path)
    collection_budget.confirm(task, "confirm", "manager")


def _approve(users, window):
    basis = f"/api/period-results/{window['id']}/basis"
    proposal = ok(users["analyst"].post(basis + "/propose", json={"auto": True}))
    return ok(users["manager"].post(basis + "/confirm", json={"id": proposal["id"]}))


def _invoke_tools(user, task):
    session = ok(call(user, "agentResume", task.id))["sessionId"]
    tools = {t.name: t for t in dispatcher.build_tools(var_root=task.store.var_root, session_id=session,
                                                       workspace=task.root / "analysis", seat="analysis")}

    def invoke(name, spec=None, expected="success", **kwargs):
        if spec is not None:
            kwargs["spec"] = spec
        response = asyncio.run(tools[name](**kwargs))
        raw = response.content[0].text
        assert response.state.value == expected, raw[:180]
        return json.loads(raw) if expected == "success" else raw

    return invoke


def _ref(record, **kwargs):
    return {"kind": "collection_toolkit", "tool": record["tool"], "runId": record["id"], **kwargs}


def test_registered_collection_tools_and_web_reconcile_without_model(tmp_path):
    workspace = create_workspace(tmp_path)
    users, _ = workspace
    w, finance, _ = statement(workspace, 100)
    task = finance.task
    rows(task, tmp_path)
    assert all(m["shards"] for m in BillingDetailStore(task).list())
    a, manager = users["analyst"], users["manager"]
    invoke = _invoke_tools(a, task)
    url = f"/api/tasks/{task.id}/collection/"
    assert a.post(url + "gap", json=GAP).status_code == 409
    for name in ("prepayment_run", "collection_variance_run", "collection_effort_run"):
        invoke(name, GAP if name == "collection_variance_run" else {}, "error")
    basis = _approve(users, w)
    annual = ok(a.post(url + "gap", json=GAP))
    assert "全年" in annual["result"]["details"][0]["reason"]
    add_monthly(task, tmp_path)
    with pytest.raises(FoundryError, match="预算"):
        resolve(task, _ref(annual))
    advance = ok(a.post(url + "advance", json={}))
    current_month = advance["result"]["current"]
    assert invoke("prepayment_run", {})["result"]["current"] == current_month
    assert (D(current_month["cash"]), D(current_month["net_paid"])) == (630, 675)
    ref = _ref(advance, index=0, part="released", label="伪造来源")
    resolved = resolve(task, ref, period_result_id=w["id"])
    evidence = resolved["evidence"]
    assert resolved == resolve(task, ref)
    assert evidence["finance_basis_id"] == basis["id"]
    assert "伪造来源" not in resolved["label"] and "预收释放" in resolved["label"]
    assert D(evidence["row"]["released"]) == 45
    assert evidence["source"]["total"] == 1
    point = evidence["source"]["sample"][0]
    assert (point["file_index"], point["line"], D(point["cash"])) == (0, 3, 45)
    assert all(s not in str(evidence) for s in ("bill_id", "receipt_id", "property_id", "original", ".csv"))
    query = {"run_id": advance["id"], "index": 0, "part": "released"}
    release = ok(a.get(url + "advance/drill", params=query))
    assert release["rows"][0]["original"] == ["2", "B", "2026-07-01", "45", "预收"]
    for role in ("viewer", "limited", "admin"):
        assert users[role].get(url + "advance/drill", params=query).status_code == 403
    for invalid in (dict(index=True), dict(index=-1), dict(index=999), dict(part="bad"),
                    dict(runId="../x"), dict(tool="gap"), dict(tool="thresholds")):
        with pytest.raises(FoundryError):
            resolve(task, {**ref, **invalid})

    gap = ok(manager.post(url + "gap", json=GAP))
    details = gap["result"]["details"]
    assert invoke("collection_variance_run", GAP)["result"]["details"] == details
    assert {r["project"]: D(r["difference"]) for r in details} == {"甲": -80, "乙": -45}
    for i, item in enumerate(details):
        selected = _ref(gap, index=i, part="difference")
        resolved = resolve(task, selected)
        evidence = resolved["evidence"]
        assert item["project"] in resolved["label"] and item["stage"] in resolved["label"]
        if item["project"] == "乙":
            assert "已收195 预算240" in resolved["label"] and "量差0 率差-45元" in resolved["label"]
        assert D(evidence["totals"][0]["difference"]) == -125
        assert evidence["budget_source"]["rows"] == item["budget_rows"]
        row_no = item["budget_rows"][0]
        assert evidence["budget_source"]["cells"]["预算应收"] == [f"{c}{row_no}" for c in "EFGHIJKL"]
        assert evidence["row"]["difference"] == item["difference"]
        actual = ok(a.get(url + "gap/drill", params={"run_id": gap["id"], "index": i}))
        assert actual["rows"][0]["line"] == evidence["source"]["sample"][0]["line"]
        assert sum(D(r["paid"]) for r in actual["rows"]) == D(item["paid"])

    assert a.post(url + "resources", json=EFFORT).status_code == 403
    invoke("collection_effort_run", EFFORT, "error")
    invoke("collection_effort_run", {}, "error")
    saved = ok(manager.post(url + "resources", json=EFFORT))
    invoke("collection_effort_run", EFFORT, "error")
    review = invoke("collection_effort_run", {})
    assert review["result"] == saved["result"] and review["approved_id"] == saved["id"]
    allocation = resolve(task, _ref(review, index=0, part="allocation"))["evidence"]
    assert allocation["scenario"] and D(allocation["net"]) == 38
    assert D(allocation["row"]["principal"]) == 200 and D(allocation["assumptions"][0]["cost"]) == 100
    ok(manager.post(url + "resources", json={**EFFORT, "budget": 1}))
    with pytest.raises(FoundryError, match="经理"):
        resolve(task, _ref(review))
    second, _, _ = statement(workspace, 120)
    _approve(users, second)
    assert a.post(url + "advance", params={"window_id": w["id"]}, json={}).status_code >= 400
    with pytest.raises(FoundryError):
        resolve(task, ref, period_result_id=second["id"])
    invoke("prepayment_run", {}, "error")
    renewed = _invoke_tools(a, task)
    assert renewed("detail_list") == []
    renewed("collection_variance_run", GAP, "error")


def test_stress_weekly_cash_and_migration_only_use_saved_inputs(company, tmp_path):
    users, finance, _, window, _, base = company
    task = finance.task
    url = f"/api/tasks/{task.id}/collection/"
    a, manager = users["analyst"], users["manager"]
    invoke = _invoke_tools(a, task)
    store = BillingDetailStore(task, actor="manager")
    run = store.collection_run({**base["detail_ids"], "as_of": base["as_of"], "group_by": ["project"]})
    billing_ref = {"kind": "collection", "runId": run["id"], "label": "非原始标签"}
    assert invoke("collection_run_read", run_id=run["id"])["id"] == run["id"]
    billing = resolve(task, billing_ref, period_result_id=window["id"])
    assert billing["evidence"]["figures"]["collected"] == run["result"]["figures"]["collected"]
    assert "非原始标签" not in billing["label"]
    invoke("property_stress_run", {"approved_id": "a" * 32}, "error")
    shock = {"scenario": "老旧小区改造", "rate": "0", "months": 3}
    partial = ok(manager.post(url + "stress", json=shock))
    partial_ref = _ref(partial, part="first_shortfall")
    assert "不能确定缺口" in str(resolve(task, partial_ref)["warnings"])
    forecast = aging.cash_forecast(finance, tmp_path)
    saved = ok(manager.post(url + "stress", json=shock))
    invoke("property_stress_run", {"approved_id": saved["id"], **shock}, "error")
    replay = invoke("property_stress_run", {"approved_id": saved["id"]})
    assert replay["result"] == saved["result"]
    ref = _ref(saved, part="first_shortfall")
    evidence = resolve(task, ref, period_result_id=window["id"])["evidence"]
    assert evidence["cash_run_id"] == forecast["id"] and len(evidence["weekly"]) == 13
    index, first = next((i, r) for i, r in enumerate(evidence["weekly"]) if D(r["ending_cash"]) < 0)
    assert evidence["first_shortfall"] == first["week_end"]
    week = resolve(task, _ref(saved, part="weekly", index=index))
    assert week["evidence"]["row"] == first
    with pytest.raises(FoundryError):
        resolve(task, partial_ref)
    migration = ok(a.post(url + "migration", json={}))
    assert invoke("roll_rate_run", {})["result"]["cohort"] == migration["result"]["cohort"]
    for period in ("all", "recent"):
        evidence = resolve(task, _ref(migration, part=period, index=0))["evidence"]
        assert evidence["row"] == migration["result"][period][0]
    with pytest.raises(FoundryError):
        resolve(task, _ref(migration, part="all", index=100))
    store.caliber_confirm(params=store.caliber()["effective"])
    invoke("collection_run_read", run_id=run["id"], expected="error")
    for selection in (billing_ref, ref, _ref(migration)):
        with pytest.raises(FoundryError):
            resolve(task, selection)


def test_evidence_rechecks_identity_basis_caliber_and_reimport(tmp_path):
    workspace = create_workspace(tmp_path)
    users, _ = workspace
    w, finance, _ = statement(workspace, 100)
    task = finance.task
    rows(task, tmp_path)
    _approve(users, w)
    base = f"/api/tasks/{task.id}"
    a, manager = users["analyst"], users["manager"]
    run = ok(a.post(base + "/collection/advance", json={}))
    ref = _ref(run, index=0, part="released")
    context = {"scene": "collection", "periodResultId": w["id"], "refs": [ref]}
    preview = base + "/assistant-context"
    receipt = ok(a.post(preview, json=context))
    assert "预收释放" in str(receipt["labels"])
    for role in ("viewer", "admin", "limited"):
        assert users[role].post(preview, json=context).status_code == 403
    for role, var, organizations in [
        ("viewer", task.store.var_root, ()), ("admin", task.store.var_root, ()),
        ("analyst", task.store.var_root, ("甲",)), ("manager", tmp_path, ()),
    ]:
        token = current.set(Principal(var, "test", role, organizations=organizations))
        try:
            with pytest.raises(FoundryError):
                resolve(task, ref)
        finally:
            current.reset(token)
    store = BillingDetailStore(task, actor="manager")
    ids = {m["kind"]: m["id"] for m in store.list()}
    run = store.collection_run({**ids, "as_of": w["as_of"]})
    billing_ref = {"kind": "collection", "runId": run["id"]}
    basis = f"/api/period-results/{w['id']}/basis"
    proposal = ok(a.post(basis + "/propose", json={"auto": True}))
    for selected in (ref, billing_ref):
        assert "新提案" in str(resolve(task, selected)["warnings"])
    ok(manager.post(basis + "/confirm", json={"id": proposal["id"]}))
    assert a.post(preview, json={**context, "fingerprint": receipt["fingerprint"]}).status_code == 409
    for selected in (ref, billing_ref):
        with pytest.raises(FoundryError, match="财务基数"):
            resolve(task, selected)

    run = ok(a.post(base + "/collection/advance", json={}))
    ref = _ref(run, index=0, part="released")
    confirmed = store.get(ids["receipt"])
    reimport = store.confirm(store.add("receipt", [tmp_path / "receipt.csv"], name="重导")["id"])
    assert confirmed["shards"] == reimport["shards"]
    with pytest.raises(FoundryError):
        resolve(task, ref)
    # Old rows remain available through the historical projection, never re-bound to a new import.
    page = ok(a.get(base + "/collection/advance/drill",
                    params={"run_id": run["id"], "index": 0, "part": "released"}))
    assert page["rows"][0]["line"] == 3 and D(page["rows"][0]["cash"]) == 45
