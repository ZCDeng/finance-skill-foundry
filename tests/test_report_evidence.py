"""Revision identity and financial freshness at the report/assistant boundary."""
import json

import pytest

from foundry.analysis import AnalysisStore
from foundry.analysis_visibility import thread
from foundry.errors import FoundryError, WindowBusy
from foundry.identity import current
from foundry.report_collaboration import WorkingCopy, publication, publications
from foundry.report_evidence import resolve
from foundry.task import TaskStore
from foundry.web.deps import Principal
from test_period_view import create_workspace, ok, statement


@pytest.fixture
def store(tmp_path):
    return AnalysisStore(TaskStore(tmp_path / "var").create(title="经营报告"))


def ref(draft):
    return {"kind": "draft", "draftId": draft["id"], "revision": draft["seq"]}


def approved(store, draft):
    copy = WorkingCopy(store, draft["id"], "manager")
    copy.review(draft["content_hash"], True)
    return copy


def test_resolve_pins_exact_revision_and_only_returns_trusted_metadata(store):
    first = store.save_draft({"title": "不要发送标题", "body": "不要发送正文"})
    selected = store.save_draft({"parent_id": first["id"], "body": "不要发送修订内容"})
    newer = store.save_draft({"parent_id": selected["id"], "body": "不要发送新版"})
    result = resolve(store.task, {**ref(selected), "label": "不要发送伪造标签"})
    assert result == resolve(store.task, {"kind": "draft", "draftId": selected["id"]})
    assert result["evidence"]["draftId"] == selected["id"]
    assert result["evidence"]["contentHash"] == selected["content_hash"]
    assert result["evidence"]["revision"] == selected["seq"]
    assert any("新版" in warning for warning in result["warnings"])
    encoded = json.dumps(result, ensure_ascii=False)
    assert "不要发送" not in encoded and newer["id"] not in encoded
    for bad in ({"draftId": "f" * 32}, {"revision": newer["seq"]}, {"revision": True}, {"revision": "2"}):
        with pytest.raises(FoundryError):
            resolve(store.task, {**ref(selected), **bad})


def test_private_draft_is_not_a_shared_reference(store):
    store.task.record_session("mine", role="analysis")
    store.task.record_session("team", role="analysis")
    token = current.set(Principal(store.task.store.var_root, "owner"))
    private = thread.set({"taskId": store.task.id, "owner": "owner", "sessionId": "mine", "shared": False})
    try:
        draft = store.save_draft({"body": "个人分析"})
        assert resolve(store.task, ref(draft))["evidence"]["draftId"] == draft["id"]
        thread.set({"taskId": store.task.id, "owner": "owner", "sessionId": "team", "shared": True})
        with pytest.raises(FoundryError):
            resolve(store.task, ref(draft))
    finally:
        thread.reset(private)
        current.reset(token)


@pytest.mark.parametrize("change", ["replacement", "damaged"])
def test_publish_rechecks_evidence_without_affecting_text_or_signed_archive(store, tmp_path, change):
    source = tmp_path / "actual.csv"
    source.write_text("amount\n100\n")
    dataset = store.add_dataset(source, name="实际")
    version = store.save_analysis({"question": "收入", "sql": "select amount from actual",
                                   "bindings": {"actual": dataset["id"]}})
    run = store.run_analysis(version["id"])
    spec = {"body": "收入说明", "run_ids": [run["id"]]}
    old = store.save_draft(spec)
    signed = approved(store, old).publish(old["content_hash"])
    draft = store.save_draft(spec)
    copy = approved(store, draft)
    note = store.save_draft({"body": "交接通知"})
    if change == "replacement":
        source.write_text("amount\n120\n")
        store.add_dataset(source, name="实际")
    else:
        (store.root / "datasets" / dataset["id"] / "data.json").write_text("{}")
    with pytest.raises(WindowBusy, match="来源|资料"):
        copy.publish(draft["content_hash"])
    assert publication(store, draft) is None
    assert publication(store, old) == signed
    assert approved(store, note).publish(note["content_hash"])["draft_id"] == note["id"]
    with pytest.raises(FoundryError):
        resolve(store.task, ref(draft))


def test_monthly_switch_blocks_old_financial_signature_but_keeps_archive_readable(tmp_path):
    workspace = create_workspace(tmp_path)
    users, _ = workspace
    first, finance, run = statement(workspace, 100)
    store = finance.analysis
    base = f"/api/tasks/{store.task.id}/reports/"
    draft = store.save_draft({"body": "待签发", "run_ids": [run["id"]]})
    approved(store, draft)
    signed = store.save_draft({"body": "已签发", "run_ids": [run["id"]]})
    approved(store, signed).publish(signed["content_hash"])
    second, _, _ = statement(workspace, 120)
    url = base + draft["id"]
    data = {"content_hash": draft["content_hash"]}
    assert users["manager"].post(url + "/publish", json=data).status_code == 409
    assert users["analyst"].post(url + "/publish", json=data).status_code == 403
    impact = ok(users["manager"].get(base + signed["id"] + "/status"))
    assert "期间版本" in impact["evidence_warning"] and impact["published_by"] == "manager"
    assert users["limited"].get(url + "/status").status_code == 403
    assert publication(store, draft) is None
    assert ok(users["viewer"].get(base + signed["id"] + "/published"))["publication"]["id"] == signed["id"]
    for period in (None, first["id"], second["id"]):
        with pytest.raises(FoundryError):
            resolve(store.task, ref(draft), period_result_id=period)


def test_basis_replacement_only_blocks_dependent_operations_runs(tmp_path):
    workspace = create_workspace(tmp_path)
    users, _ = workspace
    window, finance, original = statement(workspace, 100)
    url = f"/api/period-results/{window['id']}/basis"
    manager = users["manager"]
    proposal = ok(manager.post(url + "/propose", json={"auto": True}))
    ok(manager.post(url + "/confirm", json={"id": proposal["id"]}))
    scenario = finance.save_scenario({"kind": "collection_health", "context_id": original["finance_context_id"],
        "inputs": {"entities": [{"name": "集团", "values": {
            "revenue": {"basis": "revenue"}, "cost": {"basis": "cost"}}}]}})
    operations = finance.run_scenario({"scenario_id": scenario["id"]})
    store = finance.analysis
    draft = store.save_draft({"body": "经营分析", "run_ids": [operations["id"]]})
    copy = approved(store, draft)
    revised = store.save_analysis({"theme": "finance", "question": "收入调整", "bindings": original["bindings"],
        "sql": "select cast(actual as decimal(12,2))*0.8 as revenue from pnl "
               "where management_account='revenue' and scenario='actual'"})
    store.run_analysis(revised["id"])
    proposal = ok(manager.post(url + "/propose", json={"auto": True}))
    evidence = resolve(store.task, ref(draft), period_result_id=window["id"])["evidence"]
    assert evidence["runIds"] == [operations["id"]]
    ok(manager.post(url + "/confirm", json={"id": proposal["id"]}))
    with pytest.raises(WindowBusy, match="基数"):
        copy.publish(draft["content_hash"])
    finance_only = store.save_draft({"body": "财务口径", "run_ids": [original["id"]]})
    assert approved(store, finance_only).publish(finance_only["content_hash"])["draft_id"] == finance_only["id"]


def test_topic_attached_to_a_period_and_exact_revision_preview(tmp_path):
    from foundry.period_result import PeriodResultStore

    workspace = create_workspace(tmp_path)
    users, tasks = workspace
    window, _, _ = statement(workspace, 100)
    topic = tasks.create(title="费用专题", make_current=False)
    PeriodResultStore(tasks.var_root).attach(window["id"], topic.id)
    store = AnalysisStore(topic)
    draft = store.save_draft({"title": "禁止输出", "body": "评审备注"})
    successor = store.save_draft({"parent_id": draft["id"], "body": "新版备注"})
    url = f"/api/tasks/{topic.id}/assistant-context"
    body = {"scene": "report", "periodResultId": window["id"], "refs": [{**ref(draft), "label": "禁止输出"}]}
    assert users["viewer"].post(url, json=body).status_code == 403
    assert users["limited"].post(url, json=body).status_code == 403
    preview = ok(users["analyst"].post(url, json=body))
    assert any("新版" in warning for warning in preview["warnings"])
    assert "禁止输出" not in json.dumps(preview, ensure_ascii=False)
    assert preview == ok(users["analyst"].post(url, json={**body, "refs": [ref(draft)]}))
    assert preview["fingerprint"] != ok(users["analyst"].post(url, json={**body, "refs": [ref(successor)]}))["fingerprint"]
    assert users["analyst"].post(url, json={**body, "refs": [{**ref(successor), "revision": draft["seq"]}]}).status_code == 422


def test_imported_report_source_integrity_checked_again(store, tmp_path):
    from pathlib import Path
    from foundry.report_documents import report_document_from_markdown_body

    report = tmp_path / "report.md"
    report.write_text("费用分析")
    saved = store.add_report_source(report)
    document = {**report_document_from_markdown_body("费用分析"), "sources": [saved["source"]]}
    draft = store.save_draft({"document": document})
    copy = approved(store, draft)
    Path(saved["path"]).write_text("其他内容")
    with pytest.raises(WindowBusy, match="来源"):
        copy.publish(draft["content_hash"])


def test_invalid_fact_cannot_become_publication_evidence(store):
    draft = store.save_draft({"body": "待核事实", "fact_ids": ["a" * 64]})
    with pytest.raises(WindowBusy, match="来源"):
        approved(store, draft).publish(draft["content_hash"])


def test_another_private_revision_cannot_block_or_leak_into_shared_publication(store):
    public = store.save_draft({"body": "团队通知"})
    token = current.set(Principal(store.task.store.var_root, "owner"))
    session = thread.set({"taskId": store.task.id, "owner": "owner", "sessionId": "mine", "shared": False})
    try:
        private = store.save_draft({"body": "私人备忘"})
        approved(store, private).publish(private["content_hash"])
        thread.set({"taskId": store.task.id, "owner": "manager", "sessionId": "team", "shared": True})
        current.set(Principal(store.task.store.var_root, "manager"))
        approved(store, public).publish(public["content_hash"])
        assert [row["id"] for row in publications(store.task)] == [public["id"]]
    finally:
        thread.reset(session)
        current.reset(token)


def test_fact_ids_bind_to_verified_runs_and_requirements_changes_leave_notes_alone(tmp_path):
    from foundry.finance_explanations import _facts_for_run
    from foundry.finance_requirements import save_requirements

    workspace = create_workspace(tmp_path)
    window, finance, run = statement(workspace, 100)
    store = finance.analysis
    requirements = save_requirements(store, {"question": "核对利润", "scope": {"ledger": "L1"},
                                            "items": [{"id": "profit", "metric": "profit"}]})
    fact = _facts_for_run(run, {})[0]
    draft = store.save_draft({"body": "核对利润", "run_ids": [run["id"]], "fact_ids": [fact["id"]]})
    evidence = resolve(store.task, ref(draft), period_result_id=window["id"])["evidence"]
    assert evidence["factIds"] == [fact["id"]]
    assert evidence["requirementsId"] == requirements["id"]
    assert evidence["runIds"] == [run["id"]]
    note = store.save_draft({"body": "会议日程"})
    assert note["requirements_id"] == requirements["id"]
    copy = approved(store, draft)
    save_requirements(store, {"question": "核对范围", "scope": {"ledger": "L1"}, "items": [],
                              "parent_id": requirements["id"], "change_reason": "变更核对要求"})
    with pytest.raises(WindowBusy, match="分析要求"):
        copy.publish(draft["content_hash"])
    assert approved(store, note).publish(note["content_hash"])["draft_id"] == note["id"]


def test_resolver_respects_principal_and_session_snapshot_ceiling(store, tmp_path):
    source = tmp_path / "memo.txt"
    source.write_text("说明材料")
    dataset = store.add_dataset(source, name="来源")
    draft = store.save_draft({"body": "说明", "claims": [{"basis": "source_fact", "dataset_id": dataset["id"]}]})
    for role, organizations in (("viewer", ()), ("admin", ()), ("analyst", ("甲",))):
        token = current.set(Principal(store.task.store.var_root, "member", role, organizations=organizations))
        try:
            with pytest.raises(FoundryError):
                resolve(store.task, ref(draft))
        finally:
            current.reset(token)
    store.task.record_session("limited", role="analysis", web_snapshot_ids=[])
    scope = thread.set({"taskId": store.task.id, "owner": "member", "sessionId": "limited", "shared": True})
    try:
        with pytest.raises(FoundryError):
            resolve(store.task, ref(draft))
        store.task.update_session_context("limited", snapshot_ids=[dataset["id"]])
        assert resolve(store.task, ref(draft))["evidence"]["draftId"] == draft["id"]
    finally:
        thread.reset(scope)
