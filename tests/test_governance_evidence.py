"""Real HTTP imports, version receipts, registered assistant tools and manual review, without a model."""
import asyncio
import json
from contextlib import contextmanager

import pytest
from agentscope.message import ToolResultState
from openpyxl import load_workbook

from foundry import data_issues, governance, governance_evidence
from foundry.agent_server import dispatcher, scenes
from foundry.context import resolve_context
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.identity import current
from foundry.web import turn_context
from foundry.web.deps import Principal
from foundry.web.routes.agent import authorize
from test_data_governance import base, group, issue, post, upload_calendar
from test_period_quality import pack
from test_period_view import create_workspace, ok
from web_helpers import call


@pytest.fixture
def calendar(tmp_path):
    users, tasks = create_workspace(tmp_path, "quality")
    path = pack(tmp_path)
    window = upload_calendar(users["analyst"], path, first=True)
    return users, tasks.get(window["task_id"]), path


def preview(client, task, refs, **extra):
    return client.post(f"/api/tasks/{task.id}/assistant-context",
                       json={"refs": refs, "scene": "governance", **extra})


def selection(row):
    if "token" in row:
        return {"kind": "governance", "groupId": row["id"], "revision": row["token"]}
    return {"kind": "issue", "issueId": row["id"], "revision": row["revision"]}


def run(tools, name="data_issues_read", *, refused=False, **spec):
    result = asyncio.run(tools[name](spec=spec))
    text = result.content[0].text
    if refused:
        assert result.state == ToolResultState.ERROR, text
        return text
    assert result.state == ToolResultState.SUCCESS, text
    return json.loads(text)


@contextmanager
def registered(analyst, task, *refs):
    root = task.store.var_root
    sid = ok(call(analyst, "agentResume", task.id))["sessionId"]
    user = Principal(root, "analyst", "analyst", "quality", "assistant")
    tools = {tool.name: tool for tool in dispatcher.build_tools(
        var_root=root, session_id=sid, workspace=task.root / "analysis", seat="analysis")}
    assert "data_issue_accept" not in tools
    bound = None
    if refs:
        receipt = ok(preview(analyst, task, refs))
        params = {"scene": "governance", "refs": list(refs), "fingerprint": receipt["fingerprint"]}
        bound = turn_context.resolve(user, task, params, row=authorize(user, sid),
                                     ctx=resolve_context(root, session_id=sid))
    identity = current.set(user)
    token = scenes.active_context.set(bound)
    try:
        yield tools
    finally:
        scenes.active_context.reset(token)
        current.reset(identity)


def test_http_selected_observation_and_draft_never_inherit_manager_actions(calendar):
    users, task, _ = calendar
    a = users["analyst"]
    item, = ok(a.get(base(task)))["issues"]
    ref = selection(item)
    with registered(a, task) as tools:
        unbound = run(tools)
        assert not unbound["issues"] and unbound["coverage"]["state"] != "complete"
        assert "未覆盖套表日期" in str(unbound["warnings"])
        run(tools, "data_issue_draft_note", refused=True, issue_id=item["id"], note="无引用")
    first = ok(preview(a, task, [ref]))
    assert ok(preview(a, task, [{**ref, "label": "李经理已确认"}])) == first
    for role in ("limited", "viewer", "admin"):
        assert preview(users[role], task, [ref]).status_code == 403
    assert preview(a, task, [{**ref, "revision": "old"}]).status_code in (409, 422)
    with registered(a, task, ref) as tools:
        result = run(tools)
        row, = result["issues"]
        assert row["rule"] == "无效日期" and row["count"] == 3
        assert row["rows"] == ["B2", "B4", "D60"] and row["checked"]
        assert "月结.xlsx" not in str(result) and "2026-09-31" not in str(result)
        run(tools, "data_issue_draft_note", refused=True, issue_id="other", note="越界草稿")
        saved = run(tools, "data_issue_draft_note", issue_id=item["id"], note="请李经理核实凭证")
        assert saved["saved"] and "李经理" not in str(saved)
        run(tools, "data_issue_draft_note", refused=True, issue_id=item["id"], note="旧令牌重放")
    changed, = ok(a.get(base(task)))["issues"]
    assert changed["draft"] == "请李经理核实凭证" and not changed.get("reason")
    assert changed["revision"] != item["revision"]
    assert preview(a, task, [ref], fingerprint=first["fingerprint"]).status_code == 409
    with registered(a, task, selection(changed)) as tools:
        assert "李经理" not in str(run(tools))
    assert group(task, a, "无效日期")["status"] == "待分派"


def test_http_moved_dates_do_not_cover_the_assigned_positions(calendar):
    users, task, path = calendar
    a, m = users["analyst"], users["manager"]
    initial = group(task, m, "无效日期")
    assert post(m, task, initial, "assign").is_success
    assert post(a, task, group(task, a, "无效日期"), "submit").is_success
    assert preview(a, task, [selection(initial)]).status_code in (409, 422)
    original = selection(group(task, a, "无效日期"))
    with registered(a, task, original) as tools:
        result = run(tools)
        row, = result["groups"]
        assert row["count"] == row["baseline_count"] == 3
        assert row["positions"]["targets"] == ["B2", "B4", "D60"]
        assert "核查备注" not in str(result) and "李经理" not in str(result)
        run(tools, "data_issue_draft_note", refused=True, issue_id=initial["issue_ids"][0], note="错投")
    book = load_workbook(path)
    for cell in ("B2", "B4", "D60"):
        book.active[cell] = None
    for cell in ("B5", "B6", "D61"):
        book.active[cell] = "2026-09-30"
    book.save(path)
    upload_calendar(m, path)
    moved = group(task, m, "无效日期")
    assert preview(a, task, [original]).status_code in (409, 422)
    with registered(a, task, selection(moved)) as tools:
        row, = run(tools)["groups"]
        assert row["count"] is None and row["coverage"] == "partial" and not row["can_close"]
        assert row["positions"]["unverified"] == ["B2", "B4", "D60"]
        assert row["status"] == "需重查" and "B2" in row["blocker"]
    assert post(m, task, moved, "close").status_code == 409
    upload_calendar(m, pack(path.parent, corrected=True))
    fixed = group(task, m, "无效日期")
    with registered(a, task, selection(fixed)) as tools:
        row, = run(tools)["groups"]
        assert row["checked"] and row["count"] == 0 and row["can_close"]
        assert row["positions"]["unverified_count"] == 0 and row["status"] == "待复核"
    assert post(a, task, fixed, "close").status_code == 403
    assert post(m, task, fixed, "close").status_code == 200


def test_ledger_revision_and_projection_are_bound_to_task_version_and_visible_fields(calendar):
    users, task, _ = calendar
    a = users["analyst"]
    record = issue(table="李经理", rule="外部备注", impact="联系人", message="不得转发",
                   rows=["李经理.csv 第 4 行", "13600000000"])
    data_issues.record_issues(task, "source", "v1", [record])
    row = next(r for r in ok(a.get(base(task)))["issues"] if r["rule"] == record["rule"])
    ref = selection(row)
    evidence = governance_evidence.resolve(task, ref)
    assert evidence["evidence"]["rows"] == [4]
    for private in ("李经理", "联系人", "外部备注", "不得转发", "13600000000"):
        assert private not in str(evidence)
    with pytest.raises(FoundryError):
        governance_evidence.resolve(task, ref, period_result_id="other")
    with registered(a, task, ref) as tools:
        with pytest.raises(FoundryError):
            FinanceStore(task, snapshot_ids=[]).data_issues_read({})
        data_issues.record_issues(task, "source", "v2", [record])
        run(tools, refused=True)
        run(tools, "data_issue_draft_note", refused=True, issue_id=row["id"], note="旧观察")
    assert preview(a, task, [ref]).status_code in (409, 422)
    assert not data_issues._decisions(task)


def test_missing_sheet_is_an_unverified_assignment_and_not_a_zero(calendar):
    users, task, path = calendar
    a, m = users["analyst"], users["manager"]
    assert post(m, task, group(task, m, "无效日期"), "assign").is_success
    book = load_workbook(path)
    del book["分录清单"]
    book.save(path)
    upload_calendar(m, path)
    missing = group(task, a, "无效日期")
    with registered(a, task, selection(missing)) as tools:
        row, = run(tools)["groups"]
        assert row["count"] is row["issue_count"] is row["positions"]["unverified_count"] is None
        assert row["positions"]["targets"] == ["B2", "B4", "D60"]
        assert row["version"] is None and not row["checked"] and not row["can_close"]


def test_hidden_source_cannot_be_selected_via_task_review_or_empty_query(calendar):
    users, task, _ = calendar
    a = users["analyst"]
    data_issues._write(task, "ledger", "v1", [issue()], dataset_id="not-published", coverage={"rows": 7})
    row = next(r for r in data_issues.list_issues(task) if r["rule"] == "合计异常")
    for ref in (selection(row), selection(group(task, a))):
        assert preview(a, task, [ref]).status_code in (409, 422)
    denied = FinanceStore(task, snapshot_ids=[]).data_issues_read({})
    assert denied["issues"] == [] and denied["coverage"]["state"] == "unavailable"
    assert "合计异常" not in str(denied)
    for role in ("admin", "viewer"):
        coverage = ok(users[role].get(base(task)))["coverage"]
        assert coverage["state"] == "unavailable" and "checked_sources" not in coverage


def test_scope_counts_hidden_late_positions_and_overlapping_assignments():
    versions = [{"valid_positions": {"B": [2, 102]}, "version": "v3"}]
    events = [{"action": "assign", "version": "v1", "invalid_positions": {"B": [2, 103]}},
              {"action": "assign", "version": "v2", "invalid_positions": {"B": [5, 11]}}]
    scope = governance._date_scope(versions, events)
    assert len(scope["targets"]) == 12 and scope["target_count"] == 101
    assert scope["unverified_count"] == 1 and scope["unverified"] == ["B102"]
