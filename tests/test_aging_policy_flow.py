"""Exercise the HTTP roles and the underlying period datasets, with no production data."""
from datetime import date, timedelta
from decimal import Decimal as D
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from foundry import dashboard_snapshot
from foundry.billing_detail import BillingDetailStore
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.owner_aging import OwnerAging
from foundry.period_result import PeriodResultStore
from foundry.web.app import create_app

META = dict(period="2026-08", as_of="2026-08-31", currency="CNY", unit="元", close_status="external_closed",
            source_system="总账", imported_by="manager")


def post(c, path, spec=None, status=200):
    reply = c.post(path, json=spec or {})
    assert reply.status_code == status, reply.text
    return reply.json()


def approve(service, window):
    analysis = service.analysis.save_analysis(dict(question="本期财务基数", bindings={"f": window["snapshot_ids"][0]},
                                                   sql="select * from f"))
    run = service.analysis.run_analysis(analysis["id"])
    proposal = service.finance_basis_propose({"items": {
        key: {"run_id": run["id"], "row": 0, "column": key}
        for key in ("revenue", "ar_gross", "ar_over_1y", "provision", "cost", "period_expense", "gross_profit")}})
    return service.finance_basis_confirm({"id": proposal["id"]})


@pytest.fixture
def company(tmp_path):
    workspace_id = uuid4().hex
    accounts = {role: {"workspace": workspace_id, "id": role, "role": role}
                for role in ("viewer", "analyst", "manager", "admin")}
    app = create_app(tmp_path, accounts=accounts)
    clients = {}
    for role in accounts:
        c = clients[role] = TestClient(app)
        login = c.get("/api/session", headers={"Authorization": "Bearer " + role})
        c.headers["X-CSRF-Token"] = login.json()["csrfToken"]
    store = PeriodResultStore(tmp_path / "workspaces" / workspace_id / "var")
    source = tmp_path / "basis.csv"
    source.write_text("revenue,ar_gross,ar_over_1y,provision,cost,period_expense,gross_profit\n10000,1500,100,6,5000,500,5000\n")
    window = store.import_result([source], **META)
    service = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
    billing = BillingDetailStore(service.task, actor="manager")
    months = [f"{i//12}-{i%12+1:02}" for i in range(2021*12+8, 2026*12+8)]
    for kind, lines in [
        ("property", ["房产编号,项目,城市公司,产权归属,空间状态,房产类型",
                      "P,甲,东,业主,自住,住宅", "R,甲,东,地产,空置,车位"]),
        ("receivable", ["应收单号,房产编号,项目,客户性质,收费项目,账期,应收净额,到期日,计费面积",
                        *[f"A{i},P,甲,自然人,物业费,{m},10,{m}-01,100" for i, m in enumerate(months)],
                        "D,R,甲,个人,物业费,2026-08,1000,2026-08-15,200",
                        "C,P,甲,自然人,物业费,2026-09,100,2026-09-01,100"]),
        ("receipt", ["收款单号,应收单号,收款日期,收款金额,款项性质",
                     *[f"R{i},A{i},{m}-01,10,当期" for i, m in enumerate(months) if i % 12 == 1 or i == 55],
                     "RR,D,2026-08-13,600,当期", "CC,C,2026-08-06,50,预收"]),
    ]:
        path = tmp_path / (kind + ".csv")
        path.write_text("\n".join(lines))
        billing.confirm(billing.add(kind, [path], name=kind)["id"])
    caliber = f"/api/tasks/{service.task.id}/billing/collection-caliber-confirm"
    params = dict(aging_scheme="months", personal_customer_types=["个人", "自然人"], fee_classes={"物业费": "物业费本体"})
    post(clients["analyst"], caliber, {"expected_version": None, "params": params}, 403)
    post(clients["manager"], caliber, {"expected_version": None, "params": params})
    prefix = "/api/period-results/" + window["id"]
    meta = post(clients["analyst"], prefix + "/aging/build")
    assert meta["scheme"] == "months" and meta["personal_customer_types"] == ["个人", "自然人"]
    assert clients["manager"].get(prefix + "/aging").status_code == 409
    approve(service, window)
    return clients, service, store, window, prefix, meta


def matrix(meta, rate="0.10"):
    return {key: {bucket: rate for bucket in buckets} for key, buckets in meta["buckets"].items()}


def test_historical_aging_keeps_its_own_basis_and_detail_permissions(company, tmp_path):
    users, service, store, w, prefix, meta = company
    manager, viewer = users["manager"], users["viewer"]
    before = manager.get(prefix + "/aging").json()
    assert D(before["summary"]["balance"]) == 590
    assert before["reconciliation"]["book_value"] == "1500"
    old = OwnerAging(service.task)
    source = tmp_path / "basis.csv"
    source.write_text(source.read_text().replace("1500", "10000"))
    new = store.import_result([source], **{**META, "close_status": "post_close_adjusted"})
    new_path = "/api/period-results/" + new["id"]
    assert manager.get(new_path + "/aging").status_code == 409
    assert manager.get(prefix + "/aging").json() == before
    with pytest.raises(FoundryError, match="旧版本"):
        old.build({})
    post(manager, prefix + "/aging/build", status=409)
    post(manager, f"/api/tasks/{service.task.id}/billing/collection-caliber-confirm",
         {"expected_version": 1, "params": {"aging_scheme": "calendar"}})
    approve(service, new)
    post(manager, new_path + "/aging/build")
    current = manager.get(new_path + "/aging").json()
    assert current["scheme"] == "calendar" and D(current["summary"]["balance"]) == 0
    assert current["reconciliation"]["book_value"] == "10000"
    assert manager.get(prefix + "/aging").json() == before
    assert viewer.get(prefix + "/aging?level=bill").status_code == 403
    assert viewer.get(prefix + "/aging?property_id=P").status_code == 403
    assert viewer.get(prefix + "/aging").json()["top"] == []
    assert users["analyst"].get(prefix + "/aging?level=bill").json()["rows"][0]["bill_id"]


def test_historical_proposal_to_confirmed_journal(company, tmp_path):
    users, service, store, window, prefix, meta = company
    manager, analyst = users["manager"], users["analyst"]
    migration = f"/api/tasks/{service.task.id}/collection/migration"
    record = post(analyst, migration)
    proposal = post(analyst, migration, {"action": "propose", "period": "all", "id": record["id"]})
    assert proposal["rates"]["owner"]["未满1年"] is not None
    confirm, propose = (prefix + "/provision-policy/" + action for action in ("confirm", "propose"))
    post(manager, confirm, {"id": proposal["id"]}, 422)
    spec = {"effective_period": "2026-08", "source_policy_id": proposal["id"], "aging_id": meta["id"],
            "mapping": {"owner": {"1–12个月": "未满1年"}}, "rates": matrix(meta)}
    post(analyst, propose, spec, 403)
    post(manager, propose, spec, 422)
    spec["adjustment_reason"] = "按账期重新归档，机构客户采用单独的台账比例"
    post(manager, propose, {**spec, "rates": {**spec["rates"], "owner": {"当年": ".1"}}}, 422)
    post(manager, propose, {**spec, "mapping": {"owner": {"1–12个月": "虚构档"}}}, 422)
    mapped = post(manager, propose, spec)
    assert mapped["source_rates"] == proposal["rates"] and mapped["migration_id"] == record["id"]
    assert mapped["mapping"][0]["original_rate"] == proposal["rates"]["owner"]["未满1年"]
    post(analyst, confirm, {"id": mapped["id"]}, 403)
    policy = post(manager, confirm, {"id": mapped["id"]})
    assert policy["confirmed_by"] == "manager" and policy["adjustment_reason"] == spec["adjustment_reason"]
    estimate = post(analyst, prefix + "/provision")
    assert D(estimate["total"]) == 99 and D(estimate["difference"]) == 93
    draft = post(analyst, prefix + "/provision/" + estimate["id"] + "/journal")
    path = prefix + "/provision-journals"
    assert manager.get(path).json()["drafts"] == [draft]
    assert users["viewer"].get(path).status_code == 403
    assert users["admin"].get(path).status_code == 403
    review = path + "/" + draft["id"]
    change = dict(revision=1, debit="信用减值损失", credit="坏账准备", amount="91", note="剔除已单独复核款项")
    post(analyst, review + "/edit", {**change, "posted": True}, 422)
    post(analyst, review + "/edit", {**change, "amount": "-1"}, 422)
    edited = post(analyst, review + "/edit", change)
    assert edited["amount"] == "91" and edited["revision"] == 2 and not edited["posted"]
    post(analyst, review + "/confirm", {"revision": 2}, 403)
    post(manager, review + "/confirm", {"revision": 1}, 422)
    post(manager, review + "/confirm", {"revision": 2, "posted": True}, 422)
    post(manager, review + "/post", {"revision": 2}, 422)
    confirmed = post(manager, review + "/confirm", {"revision": 2})
    assert confirmed["status"] == "confirmed" and not confirmed["posted"] and confirmed["confirmed_by"] == "manager"
    assert D(confirmed["source_difference"]) == 93 and confirmed["source_run_id"] == estimate["id"]
    post(manager, review + "/edit", {**change, "revision": 3}, 422)
    new = store.import_result([tmp_path / "basis.csv"], **{**META, "close_status": "post_close_adjusted"})
    assert manager.get(path).json()["drafts"] == [confirmed]
    assert manager.get("/api/period-results/" + new["id"] + "/provision-journals").json()["drafts"] == []
    post(manager, review + "/edit", {**change, "revision": 3}, 409)


def cash_forecast(service, tmp_path):
    scope = {"ledger": "A", "organization": "东", "currency": "CNY", "unit": "元"}
    bindings = {}
    for alias, amount in (("receipts", "1000"), ("payments", "900")):
        path = tmp_path / f"{alias}.json"
        path.write_text(json.dumps([{**scope, "id": alias + str(i), "amount": amount,
                                     "date": str(date(2026, 9, 1) + timedelta(weeks=i))} for i in range(13)]))
        bindings[alias] = service.analysis.add_dataset(path, name=alias)["id"]
    context = service.save_context({"bindings": bindings, "scopes": {alias: scope for alias in bindings}})
    scenario = service.save_scenario({"context_id": context["id"], "kind": "cash_13_weeks", "inputs": {
        "scope": scope, "opening_cash": "300", "start_date": "2026-09-01", "actual_cutoff": "2026-08-31"}})
    run = service.run_scenario({"scenario_id": scenario["id"]})
    assert run["execution_status"] == "succeeded", run.get("error")
    return run


def test_six_stresses_use_same_saved_runs_and_never_post(company, tmp_path):
    users, service, store, window, prefix, meta = company
    manager, analyst = users["manager"], users["analyst"]
    path = f"/api/tasks/{service.task.id}/collection/stress"
    scenarios = [
        dict(scenario="开发商集中违约", rate="1", months=12, counterparty="地产"),
        dict(scenario="降费", rate=".1", start="2026-09", project="甲"),
        dict(scenario="空置上升", rate=".3", area=100),
        dict(scenario="老旧小区改造", rate=".3", months=2),
        dict(scenario="业委会换届", rate=".3", days=30),
        dict(scenario="改为先服务后收费", start="2026-09", project="甲"),
    ]
    post(analyst, path, scenarios[0], 403)
    assert "收缴率" in post(manager, path, scenarios[0], 422)["detail"]
    store = BillingDetailStore(service.task, actor="manager")
    ids = dict(meta["detail_ids"], as_of=meta["as_of"], group_by=["project"])
    collection = store.collection_run(ids)
    partial = post(manager, path, scenarios[0])["result"]
    assert partial["result"]["cash_13w"] is None and partial["result"]["provision"] is None
    assert len(partial["missing"]) == 2
    policy = post(analyst, prefix + "/provision-policy/propose", {"effective_period": "2026-08", "rates": matrix(meta)})
    post(manager, prefix + "/provision-policy/confirm", {"id": policy["id"]})
    cash = cash_forecast(service, tmp_path)
    basis_before = manager.get(prefix + "/basis").json()
    run_ids = {r["id"] for r in service.analysis._list("runs")}
    for i, spec in enumerate(scenarios):
        record = post(manager, path, spec)
        result = record["result"]
        assert result["scenario"] and result["evidence_label"] == "情景，不是实际数"
        assert result["window_id"] == window["id"] and result["aging_id"] == meta["id"]
        assert result["policy_id"] == policy["id"] and result["collection_run_id"] == collection["id"]
        assert result["cash_run_id"] == cash["id"] and len(result["weekly"]) == 13
        assert not result["missing"]
        assert D(result["baseline"]["cash_13w"]) == 1600 and D(result["baseline"]["provision"]) == 99
        assert D(result["result"]["cash_13w"]) == D(result["weekly"][-1]["ending_cash"]) < 1600
        if i == 0:
            assert D(result["result"]["provision"]) == 459 and D(result["cash_change"]) == -100
            assert D(result["result"]["cash_13w"]) == 1500
            assert D(result["result"]["headroom"]) < D(result["baseline"]["headroom"])
        if i == 1:
            assert D(result["result"]["revenue"]) == 8788
        if i == 5:
            assert D(result["result"]["advance"]) == 0
    stress_card = dict(kind="scenario", state="accepted", run_id=record["id"], title="压力情景")
    with pytest.raises(FoundryError, match="never accepted"):
        service.dashboard_save({"cards": [stress_card]})
    with pytest.raises(FoundryError):
        service.dashboard_save({"cards": [{**stress_card, "kind": "figure"}]})
    forged = dict(stress_card, id=record["id"], accepted={"run_id": record["id"]})
    with pytest.raises(FoundryError, match="no card"):
        dashboard_snapshot.check({"board_id": "board", "figures": [{"card_id": record["id"]}],
                                  "charts": [], "beyond": []}, {"id": "board", "cards": [forged]},
                                 service._named_run, whole=False)
    assert manager.get(prefix + "/basis").json() == basis_before
    assert {r["id"] for r in service.analysis._list("runs")} == run_ids
    assert manager.get(prefix + "/provision-journals").json()["drafts"] == []
    assert service.analysis.get_run(cash["id"])["result"] == cash["result"]
    trial = store.collection_run({**ids, "exclude_related": True})
    post(manager, path, {**scenarios[0], "collection_run_id": trial["id"]}, 422)
    post(manager, path, {**scenarios[0], "as_of": "2026-07-31"}, 422)
    post(manager, path, {**scenarios[0], "cash_run_id": next(r for r in run_ids if r != cash["id"])}, 422)
    post(manager, path, {**scenarios[0], "aging_id": "wrong"}, 422)
    post(manager, path, {**scenarios[0], "window_version": 2}, 422)
    zero = post(manager, path, {**scenarios[0], "rate": 0})["result"]
    assert zero["baseline"] == zero["result"]
    store.caliber_confirm(params={"aging_scheme": "calendar"})
    assert "版本" in post(manager, path, scenarios[0], 422)["detail"]


def test_assistant_aging_evidence_is_bound_to_the_selected_version_and_source(company):
    from foundry.aging_evidence import resolve

    users, service, _, window, prefix, meta = company
    ref = dict(kind="aging", agingId=meta["id"], group="owner", level="project", filters={"city": "东"})
    evidence = resolve(service.task, {**ref, "row": 0}, period_result_id=window["id"])
    assert evidence["evidence"]["scope"] == ["东", "甲"]
    assert D(evidence["evidence"]["summary"]["balance"]) == 590
    assert not any(key in json.dumps(evidence) for key in ("top", "property_id", "bill_id", "source_file"))
    for changes in [{"filters": {"property_id": "P"}}, {"level": "bill"}, {"row": 8}, {"row": False}]:
        with pytest.raises(FoundryError):
            resolve(service.task, {**ref, **changes}, period_result_id=window["id"])
    post(users["analyst"], prefix + "/aging/build")
    with pytest.raises(FoundryError, match="更新"):
        resolve(service.task, ref, period_result_id=window["id"])
