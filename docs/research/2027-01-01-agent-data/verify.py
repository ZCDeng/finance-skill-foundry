"""Offline probe for the 8c2282a Web release. Run as a script, only from this source tree.

Uses test fixtures and real services with temporary storage, never the live site.
The two experimental variants load copies from the temporary directory.
"""

# ruff: noqa: E402 - isolate all credentials before importing application code.
import asyncio
import hashlib
import importlib.util
import json
import os
import sys
from collections import Counter
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __name__ not in {"__main__", "__mp_main__"}:
    raise RuntimeError("Run this isolated probe as a standalone script")
ROOT = Path(__file__).resolve().parents[3]
for key in list(os.environ):
    if key.startswith("FOUNDRY_"):
        os.environ.pop(key)
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from openpyxl import Workbook, load_workbook
from test_data_governance import group, post, upload_calendar
from test_period_quality import pack
from test_period_view import create_workspace, ok, statement
from web_helpers import call

from foundry import collection_budget, data_issues
from foundry.agent_server import dispatcher, tool_groups
from foundry.agent_server.compaction import _window_facts
from foundry.agent_server.models import build_model
from foundry.billing_detail import BillingDetailStore
from foundry.compute import billing
from foundry.context import resolve_context
from foundry.data_templates import build_template
from foundry.method_skills import (
    BUNDLED_IDS,
    BUNDLED_PACKS,
    METHOD_ENTRY_IDS,
    method_root,
)
from foundry.tool_contracts import finance_shortcuts, tools_for_seat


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


def dispatch_variant(tmp):
    source = Path(dispatcher.__file__).read_text()
    old = 'if command.startswith(("detail-", "collection-")):'
    new = (
        'if command in {"detail-list", "detail-propose", "collection-caliber", '
        '"collection-caliber-propose", "collection-run", "collection-run-read"}:'
    )
    assert source.count(old) == 1
    f = tmp / "selector.py"
    f.write_text(source.replace(old, new))
    spec = importlib.util.spec_from_file_location("foundry.agent_server.research_selector", f)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def attach_variant(tmp):
    source = Path(billing.__file__).read_text()
    old = 'db.execute(f"CREATE SCHEMA {kind}")'
    new = """db.execute(f"ATTACH ':memory:' AS {kind}")"""
    assert source.count(old) == 1
    path = tmp / "attach.py"
    path.write_text(source.replace(old, new))
    spec = importlib.util.spec_from_file_location("foundry.compute.research_attach", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.attach_shards


def setup(root):
    ws = create_workspace(root)
    users, _ = ws
    w, finance, _ = statement(ws, 100)
    task = finance.task
    rows(task, root)

    def approve(window):
        base = f"/api/period-results/{window['id']}/basis"
        proposal = ok(users["analyst"].post(base + "/propose", json={"auto": True}))
        assert users["analyst"].post(base + "/confirm", json={"id": proposal["id"]}).status_code == 403
        ok(users["manager"].post(base + "/confirm", json={"id": proposal["id"]}))

    def resume():
        return ok(call(users["analyst"], "agentResume", task.id))["sessionId"]

    return ws, w, task, approve, resume


async def invoke(tool, **args):
    chunk = await tool(**args)
    raw = chunk.content[0].text
    try:
        data = json.loads(raw)
    except ValueError:
        data = raw[:180]
    return chunk.state.value, data


def summary_of(x):
    if isinstance(x, str):
        return x[:130]
    if not isinstance(x, dict):
        return type(x).__name__
    value = x.get("result", x)
    if isinstance(value, dict) and "details" in value:
        return [
            {k: r.get(k) for k in ["stage", "project", "due", "paid", "volume", "rate", "difference"]}
            for r in value["details"]
        ]
    if isinstance(value, dict) and "spend" in value:
        return {k: value.get(k) for k in ("spend", "net")}
    return list(x)[:8]


async def check_issues(root):
    users, tasks = create_workspace(root, "quality")
    root.mkdir(exist_ok=True)
    a, m = users["analyst"], users["manager"]
    path = pack(root)
    w = upload_calendar(a, path, first=True)
    task = tasks.get(w["task_id"])
    sid = ok(call(a, "agentResume", task.id))["sessionId"]
    tools = {
        t.name: t
        for t in dispatcher.build_tools(
            var_root=task.store.var_root,
            session_id=sid,
            workspace=task.root / "analysis",
            seat="analysis",
        )
    }
    row = group(task, m, "无效日期")
    state, data = await invoke(tools["data_issues_read"], spec={})
    result = {
        "governance_count": row["count"],
        "agent_state": state,
        "agent_matching_issues": sum(1 for item in data["issues"] if item.get("rule") == "无效日期"),
        "agent_can_accept": "data_issue_accept" in tools,
    }
    assert post(m, task, row, "assign").is_success
    assert post(a, task, group(task, a, "无效日期"), "submit").is_success
    book = load_workbook(path)
    for k in ("B2", "B4", "D60"):
        book.active[k] = None
    for k in ("B5", "B6", "D61"):
        book.active[k] = "2026-09-30"
    book.save(path)
    upload_calendar(m, path)
    changed = group(task, m, "无效日期")
    result.update(
        moved_status=changed["status"],
        moved_can_close=changed["can_close"],
        moved_close_http=post(m, task, changed, "close").status_code,
    )
    upload_calendar(m, pack(root, corrected=True))
    fixed = group(task, m, "无效日期")
    result.update(
        fixed_can_close=fixed["can_close"], fixed_close_http=post(m, task, fixed, "close").status_code
    )
    return result


async def main(tmp):
    ws, w, task, approve, resume = setup(tmp)
    users, _ = ws
    sid = resume()
    root = task.store.var_root
    kw = dict(var_root=root, session_id=sid, workspace=task.root / "analysis", seat="analysis")

    def create(module):
        return {tool.name: tool for tool in module.build_tools(**kw)}

    tools = create(dispatcher)
    amended = create(dispatch_variant(tmp))
    declared = tools_for_seat("analysis")
    out = dict(
        declared=len(declared),
        runtime=len(tools),
        not_loaded=sorted({t["name"] for t in declared} - tools.keys()),
        stages=dict(Counter(t["stage"] for t in declared)),
        mutating=sum(t["mutates_state"] for t in declared),
        shortcuts=dict(Counter(s["skill"] for s in finance_shortcuts())),
    )
    out["versions"] = {name: version(name) for name in ("agentscope", "duckdb", "tiktoken")}
    out["baseline"] = "8c2282a74b9968e154c23aa9aa147aaf5566f1d0"
    out["version_metadata"] = {"legacy_window_is_null": _window_facts(root, sid)[0]["window_id"] is None}
    out["method_count"] = len(BUNDLED_IDS)
    out["router_count"] = len(BUNDLED_PACKS)
    schemas = json.loads((ROOT / "foundry/resources/tool_contracts/finance_tools.json").read_text())[
        "tools"
    ]
    out["finance_registered"] = len(set(schemas) & tools.keys())
    out["loaded_skills"] = []
    out["skill_hashes"] = {}
    out["resource_hashes"] = {}
    # The experiment explicitly invokes skills. This does not test model selection.
    for entry in METHOD_ENTRY_IDS:
        response = await tools["skill"](name=entry)
        assert (
            response.content[0].text.strip()
            == (method_root() / entry / "SKILL.md").read_text().split("---", 2)[2].strip()
        )
        out["loaded_skills"].append(entry)
        out["skill_hashes"][entry] = hashlib.sha256(
            response.content[0].text.strip().encode()
        ).hexdigest()
    for name in ("FOUNDRY.md", "model-checks.md"):
        status, text = await invoke(tools["method-resource"], skill="cash", resource=name)
        assert status == "success"
        out["resource_hashes"][name] = hashlib.sha256((method_root() / name).read_bytes()).hexdigest()
    model = build_model(
        dict(
            type="openai_compatible",
            modelId="offline",
            baseUrl="https://example.invalid/v1",
            contextWindow=65536,
            authMode="none",
        )
    )
    try:
        groups = tool_groups.ToolPages(
            list(tools.values()), {r["name"]: r["stage"] for r in declared}, model
        )
        initial = groups.initial()
        suggested = [
            "skill",
            "method-resource",
            "analysis-state",
            "list_finance_context",
            "finance_readiness",
            "data_issues_read",
            "detail_list",
            "collection_caliber",
            "collection_variance_run",
            "prepayment_run",
            "collection_effort_run",
            "ask_user_question",
        ]
        full = tool_groups.full_roster(list(tools.values()), model)
        out["schema_cost"] = {
            "full": tool_groups._cost(full, model),
            "initial": tool_groups._cost(initial, model),
            "initial_names": [t.name for t in initial],
            "pages": {k: len(v) for k, v in groups.pages.items()},
            "case": tool_groups._cost([tools[n] for n in suggested], model),
            "case_names": suggested,
        }
    finally:
        await model.client_kwargs["http_client"].aclose()

    collection = f"/api/tasks/{task.id}/collection/"
    gap = {"comparison": "budget", "as_of": "2026-08-31"}
    effort = {"budget": 2, "options": [dict(band="未满1年", stage="电话催收", cost=100, rate=".20")]}
    out["before"] = {"page": users["analyst"].post(collection + "gap", json=gap).status_code}
    for name in ("prepayment_run", "collection_variance_run", "collection_effort_run"):
        for mode, ts in [("baseline", tools), ("candidate", amended)]:
            state, data = await invoke(ts[name], spec=gap if name == "collection_variance_run" else {})
            out["before"][mode + "_" + name] = [state, summary_of(data)]
    approve(w)
    annual = ok(users["manager"].post(collection + "gap", json=gap))
    out["annual_only"] = annual["result"]["details"][0]["reason"]
    out["revision_before_budget"] = resolve_context(root, session_id=sid).context_revision
    add_monthly(task, tmp)
    advance = ok(users["analyst"].post(collection + "advance", json={}))
    out["cash"] = {
        key: advance["result"]["current"][key]
        for key in ("cash", "advance", "released", "net_paid", "due", "rate")
    }
    assert Decimal(out["cash"]["cash"]) == 630 and Decimal(out["cash"]["net_paid"]) == 675

    def release():
        response = users["analyst"].get(
            collection + "advance/drill", params=dict(run_id=advance["id"], index=0, part="released")
        )
        return {
            "status": response.status_code,
            "sources": [[r["file"], r["line"], r["cash"]] for r in response.json().get("rows", [])],
        }

    out["release_drill"] = {"baseline": release()}
    with patch.object(billing, "attach_shards", attach_variant(tmp)):
        out["release_drill"]["candidate"] = release()
    out["after"] = {}
    state, data = await invoke(amended["collection_effort_run"], spec=effort)
    out["after"]["candidate_injected_options"] = [state, summary_of(data)]
    state, data = await invoke(amended["collection_effort_run"], spec={})
    out["after"]["candidate_before_manager"] = [state, summary_of(data)]
    out["after"]["analyst_resources_http"] = (
        users["analyst"].post(collection + "resources", json=effort).status_code
    )
    for tool, request in [("gap", gap), ("resources", effort)]:
        x = users["manager"].post(collection + tool, json=request)
        out["after"]["page_" + tool] = [x.status_code, summary_of(x.json())]
        assert x.status_code == 200
        if tool == "gap":
            run = x.json()
            out["budget_rows"] = {row["project"]: row["budget_rows"] for row in run["result"]["details"]}
            out["drill"] = {}
            for i, row in enumerate(run["result"]["details"]):

                def read_lines():
                    check = users["manager"].get(
                        collection + "gap/drill", params={"index": i, "run_id": run["id"]}
                    )
                    if check.status_code != 200:
                        return {"status": check.status_code, "message": check.json().get("detail")}
                    return {
                        "status": check.status_code,
                        "lines": [
                            [a["file"], a["line"], a["project"], a["due"], a["paid"]]
                            for a in check.json()["rows"]
                        ],
                    }

                evidence = {"baseline": read_lines()}
                with patch.object(billing, "attach_shards", attach_variant(tmp)):
                    evidence["candidate"] = read_lines()
                out["drill"][row["project"]] = evidence
    for name in ("prepayment_run", "collection_variance_run", "collection_effort_run"):
        for mode, ts in [("baseline", tools), ("candidate", amended)]:
            state, data = await invoke(ts[name], spec=gap if name == "collection_variance_run" else {})
            out["after"][mode + "_" + name] = [state, summary_of(data)]
    assert out["after"]["candidate_collection_variance_run"][1] == out["after"]["page_gap"][1]
    assert out["after"]["candidate_collection_effort_run"][1] == out["after"]["page_resources"][1]
    assert all(v["candidate"]["status"] == 200 for v in out["drill"].values())
    for row in out["after"]["page_gap"][1]:
        lines = out["drill"][row["project"]]["candidate"]["lines"]
        assert sum(Decimal(line[3]) for line in lines) == Decimal(row["due"])
        assert sum(Decimal(line[4]) for line in lines) == Decimal(row["paid"])
        assert Decimal(row["volume"]) + Decimal(row["rate"]) == Decimal(row["difference"])
    out["session_budget_scope"] = {
        "revision_after_budget": resolve_context(root, session_id=sid).context_revision
    }
    out["session_budget_scope"]["new_budget_after_session_open"] = True
    w2, finance2, _ = statement(ws, 120)
    approve(w2)
    sid2 = resume()
    ctx = resolve_context(root, session_id=sid2)
    out["resume"] = {
        "same_task": task.id == finance2.task.id,
        "same_session": sid == sid2,
        "sees_v1": set(w["snapshot_ids"]) <= set(ctx.snapshot_ids),
        "sees_v2": set(w2["snapshot_ids"]) <= set(ctx.snapshot_ids),
    }
    state, data = await invoke(tools["prepayment_run"], spec={})
    out["resume"]["prepayment_after_v2"] = [state, summary_of(data)]
    new_sid = ok(call(users["analyst"], "harnessOpen", "analysis", task.id, {}))["sessionId"]
    new_ctx = resolve_context(root, session_id=new_sid)
    out["resume"]["new_thread_sees_v2"] = set(w2["snapshot_ids"]) <= set(new_ctx.snapshot_ids)
    out["resume"]["new_thread_sees_v1"] = set(w["snapshot_ids"]) <= set(new_ctx.snapshot_ids)
    status, refresh = await invoke(tools["analysis-refresh"])
    assert status == "success"
    snap = set(refresh["snapshot_ids"])
    out["resume"].update(
        refresh_sees_v1=set(w["snapshot_ids"]) <= snap, refresh_sees_v2=set(w2["snapshot_ids"]) <= snap
    )
    status, _ = await invoke(tools["prepayment_run"], spec={})
    out["resume"]["after_refresh"] = status
    out["governance"] = await check_issues(tmp / "quality")
    assert out["governance"]["moved_close_http"] == 409 and out["governance"]["fixed_close_http"] == 200
    assert out["before"]["page"] == 409 and out["after"]["analyst_resources_http"] == 403
    assert all(
        out["before"]["candidate_" + k][0] == "error"
        for k in ("collection_variance_run", "collection_effort_run")
    )
    assert all(
        out["after"]["candidate_" + k][0] == "success"
        for k in ("collection_variance_run", "collection_effort_run")
    )
    assert sum(Decimal(row["difference"]) for row in out["after"]["page_gap"][1]) == Decimal(-125)
    assert out["resume"]["same_task"] and out["resume"]["same_session"]
    assert out["resume"]["sees_v1"] and not out["resume"]["sees_v2"]
    assert out["resume"]["refresh_sees_v1"] and out["resume"]["refresh_sees_v2"]
    assert out["resume"]["after_refresh"] == "success"
    assert out["release_drill"]["candidate"]["sources"] == [["receipt.csv", 3, "45.00"]]
    assert out["after"]["candidate_injected_options"][0] == "error"
    assert out["after"]["candidate_before_manager"][0] == "error"
    assert out["governance"]["governance_count"] == 3
    assert out["governance"]["agent_matching_issues"] == 0
    assert not out["governance"]["agent_can_accept"]
    assert all(v["baseline"]["status"] == 422 for v in out["drill"].values())
    assert out["release_drill"]["baseline"]["status"] == 422
    assert out["after"]["baseline_collection_variance_run"][0] == "error"
    assert out["after"]["baseline_collection_effort_run"][0] == "error"
    assert out["after"]["baseline_prepayment_run"][0] == "success"
    return out


if __name__ == "__main__":
    with TemporaryDirectory(prefix="foundry-agent-check-") as tmp:
        result = asyncio.run(main(Path(tmp)))
        print(json.dumps(result, ensure_ascii=False, indent=2))
