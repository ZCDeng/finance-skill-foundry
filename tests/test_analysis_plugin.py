"""Analysis tools register, validate and execute inside the selected session."""
import asyncio
import hashlib
import json
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from agentscope.message import ToolResultState
from jsonschema import Draft202012Validator
from openpyxl import load_workbook

from foundry.agent_server import dispatcher
from foundry.analysis import AnalysisStore
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat
from test_analysis_runtime import invoke, registered_tools

TOOLS = {tool["name"]: tool for tool in tools_for_seat("analysis")}


def spec(tool):
    return TOOLS[tool]["parameters"]["properties"]["spec"]


def fields(tool):
    return spec(tool)["properties"]


def test_analysis_registers_its_own_complete_scope(tmp_path):
    task = TaskStore(tmp_path).create(title="分析")
    task.record_session("parent", role="analysis")
    registered = registered_tools(task, search=lambda queries: [])
    assert list(registered) == list(TOOLS)
    assert {"create", "import", "lock", "query-locked", "bash", "read", "univer_execute", "late-shell"}.isdisjoint(registered)
    assert "web_search" not in registered_tools(task)
    for name, tool in registered.items():
        assert tool.input_schema == TOOLS[name]["parameters"]
        assert tool.description == TOOLS[name]["description"]
    description = registered["analysis-save"].description
    assert all(word in description for word in ("SQL", "不会自动变成公式", "left_keys"))


def test_analysis_save_relationship_schema_names_actual_join_contract():
    relationship = fields("analysis-save")["relationships"]["items"]
    assert relationship["required"] == ["left", "right", "left_keys", "right_keys", "cardinality"]
    assert relationship["additionalProperties"] is False
    assert {"source", "target", "on", "keys"}.isdisjoint(relationship["properties"])
    assert relationship["properties"]["cardinality"]["enum"] == [
        "one-to-one", "one-to-many", "many-to-one", "many-to-many",
    ]


def test_structured_aggregate_schema_names_supported_contract():
    save = spec("analysis-save")
    assert save["required"] == ["question", "bindings"]
    assert save["additionalProperties"] is False
    branches = {b["properties"]["engine"]["enum"][0]: b for b in save["oneOf"]}
    assert set(branches) == {"sql", "structured_aggregate"}
    assert branches["sql"]["required"] == ["question", "sql", "bindings"]
    assert branches["sql"]["not"] == {"required": ["aggregate_plan"]}
    structured = branches["structured_aggregate"]
    assert structured["required"] == ["question", "engine", "bindings", "aggregate_plan"]
    assert structured["not"] == {"anyOf": [
        {"required": [name]} for name in ("sql", "parameters", "parameter_metadata", "relationships")
    ]}
    description = TOOLS["analysis-save"]["description"]
    assert "自由 SQL" in description and "不会因为金额相同就获得完整 verified" in description
    plan = save["properties"]["aggregate_plan"]
    assert plan["required"] == ["dataset_alias", "measures", "dedupe"]
    assert plan["additionalProperties"] is False
    props = plan["properties"]
    assert set(props) == {"dataset_alias", "filters", "exclusions", "group_by", "measures",
                          "dedupe", "result_key_columns", "scope"}
    filters = props["filters"]["items"]["properties"]
    assert set(filters) == {"field", "op", "value", "values", "reason"}
    assert set(filters["op"]["enum"]) == {
        "eq", "ne", "in", "not_in", "between", "gt", "gte", "lt", "lte", "is_null", "not_null",
    }
    measure = props["measures"]["items"]
    assert measure["required"] == ["name", "aggregation"]
    assert measure["properties"]["aggregation"]["enum"] == ["sum", "count", "count_distinct", "min", "max"]
    assert props["dedupe"]["properties"]["policy"]["enum"] == ["none", "error_on_duplicate", "keep_first_identical_else_error"]
    assert all(term not in json.dumps(save) for term in ("source_rows", "sourceSQL"))


def test_draft_claims_preserve_basis_zero_based_rows_and_bound_presentation():
    claim = fields("analysis-draft")["claims"]["items"]
    assert claim["required"] == ["basis"]
    props = claim["properties"]
    assert props["basis"]["enum"] == [
        "source_fact", "calculation", "external_reference", "user_assumption", "professional_judgment",
    ]
    assert props["row"]["type"] == "integer" and props["row"]["minimum"] == 0
    for tool in ("analysis-draft", "save_explanation_draft"):
        other = fields(tool)["claims"]["items"]["properties"]
        assert other["fact_id"] == props["fact_id"] and other["fact_id"]["type"] == "string"
        assert other["presentation"] == props["presentation"]
        assert "verification_status" not in other
    policy = props["presentation"]
    assert policy["additionalProperties"] is False
    assert policy["required"] == ["decimal_places", "scale", "rounding"]
    assert set(policy["properties"]) == set(policy["required"])
    assert policy["properties"]["decimal_places"] == {"type": "integer", "minimum": 0, "maximum": 6}
    assert policy["properties"]["scale"]["enum"] == ["identity", "percent"]
    assert policy["properties"]["rounding"]["enum"] == ["half_up"]


def draft(visual):
    return {"spec": {"title": "经营分析", "body": "图表正文", "document": {
        "schema_version": 1, "template_version": "annual-v1", "metadata": {"currency": "CNY"},
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": "收入 {{fact:known-id}}"}]},
                    {"type": "reportVisual", "attrs": {"visual": visual}}],
    }}}


BAR = dict(version=1, kind="bar", title="同期间收入对比", chart_id="a" * 32,
           category="organization", value_columns=["actual", "budget"], unit="万元")


@pytest.mark.parametrize("tool", ["analysis-draft", "save_explanation_draft"])
def test_report_visual_schema_accepts_bound_charts_and_refuses_free_data(tool):
    validator = Draft202012Validator(TOOLS[tool]["parameters"])
    flow = dict(version=1, kind="flow", title="口径处理", source_label="作者分析",
                steps=[dict(label="核对", detail="核对资料范围", connector="通过后"), dict(label="计算", connector="")])
    for visual in (BAR, {**BAR, "kind": "line"}, flow):
        validator.validate(draft(visual))
    for override in (
        {"series": {"columns": ["actual"], "rows": [{"actual": "999"}]}}, {"rows": [{"actual": "999"}]},
        {"run_id": "foreign-run"}, {"snapshot_hash": "forged"}, {"source_label": "verified by manager"},
        {"chart_id": "../foreign-chart"}, {"svg": "<svg/>"}, {"path": "/etc/passwd"},
        {"url": "https://example.org/data.json"}, {"kind": "waterfall"}, {"value_columns": ["actual"] * 2},
        {"value_columns": ["a", "b", "c", "d"]}, {"unit": ""}, {"title": "标题" * 81},
    ):
        assert not validator.is_valid(draft({**BAR, **override})), override
    for override in ({"steps": [{"label": "步骤"}]}, {"steps": [{"label": "步骤"}] * 7}, {"chart_id": "chart-1"}):
        assert not validator.is_valid(draft({**flow, **override}))
    injected = draft(BAR)
    injected["spec"]["document"]["content"][1]["attrs"]["html"] = "<script>alert(1)</script>"
    assert not validator.is_valid(injected)
    image = draft(flow)
    doc = image["spec"]["document"]
    doc["sources"] = [dict(id="a" * 32, name="来源", sha256="b" * 64, format="docx")]
    paragraph = {"type": "paragraph", "content": [{"type": "text", "text": "范围"}]}
    sublist = {"type": "orderedList", "content": [{"type": "listItem", "content": [paragraph]}]}
    doc["content"].append({"type": "bulletList", "content": [{"type": "listItem", "content": [paragraph, sublist]}]})
    doc["content"].append({"type": "image", "attrs": dict(source_id="a" * 32, src="data:image/png;base64,aA==", alt="已有图片")})
    validator.validate(image)
    doc["content"][-1]["attrs"]["src"] = "https://example.org/image.svg"
    assert not validator.is_valid(image)


def test_evidence_recipe_schema_matches_validated_contract():
    roles = ["business", "activity", "probe", "preanalysis", "calculation", "draft_support", "audit_check"]
    for name in ("analysis-save", "analysis-script", "analysis-script-start"):
        props = fields(name)
        assert props["result_role"]["enum"] == roles and {"requirements_id", "scope"} <= props.keys()
    assert fields("analysis-draft")["review_status"]["enum"] == ["unreviewed"]
    for name in ("analysis-draft", "save_explanation_draft", "validate_explanation", "prepare_explanation"):
        assert {"result_role", "scope"}.isdisjoint(fields(name))
    for name in ("analysis-draft", "save_explanation_draft", "validate_explanation"):
        recipe = fields(name)["evidence_recipes"]["items"]
        assert recipe["additionalProperties"] is False
        assert recipe["required"] == ["kind", "claim"]
        props = recipe["properties"]
        assert props["kind"]["enum"] == ["direct", "sum", "diff", "ratio"]
        assert props["left"]["required"] == ["dataset_id", "source_hash", "sheet", "range"]
        assert props["claim"]["required"] == ["run_id", "row", "column"]
        assert props["left"]["additionalProperties"] is props["claim"]["additionalProperties"] is False
        assert "expected" not in props and "expected" not in props["claim"]["properties"]
        assert "factor_recipe_id" in props
        assert props["anchors"] == fields("analysis-draft")["evidence_recipes"]["items"]["properties"]["anchors"]
        direct, ratio = recipe["oneOf"]
        assert ["scale", "factor_recipe_id"] not in [r.get("required") for r in direct["not"]["anyOf"]]
        assert ["factor_recipe_id"] in [r.get("required") for r in ratio["not"]["anyOf"]]
    source = fields("analysis-draft")["consistency_sources"]["items"]
    assert source["additionalProperties"] is False
    assert [b["properties"]["kind"]["enum"] for b in source["oneOf"]] == [["number"], ["text"], ["text"]]
    rules = fields("analysis-draft")["consistency_rules"]["items"]
    assert rules["properties"]["values"]["items"]["oneOf"] == [{"required": ["source_id"]}, {"required": ["recipe_result_id"]}]
    assert all(k not in json.dumps(rules) for k in ("declared_value", "original_text"))


def test_analysis_export_mode_and_workbook_range_preview_schema():
    assert "workbook_range_preview" in {t["name"] for t in tools_for_seat("child")}
    assert spec("workbook_range_preview")["required"] == ["dataset_id", "sheet"]
    assert "range" in fields("workbook_range_preview")
    export = TOOLS["analysis-export"]["parameters"]
    assert export["required"] == ["draft", "format"]
    assert export["properties"]["mode"]["enum"] == ["management", "audit"]


# One pre-migration input for every direct (non-job-control) analysis tool.
INPUTS = {
    "analysis-state": {},
    "analysis-refresh": {},
    "dataset-add": {"path": "/task/uploads/actual.csv", "name": "实际", "meta": {"currency": "CNY"}},
    "dataset-read": {"dataset": "snapshot-1"},
    "dataset-display-rename": {"dataset": "snapshot-1", "name": "meeting-notes"},
    "method-resource": {"skill": "variance-analysis", "resource": "FOUNDRY.md"},
    "analysis-save": {"spec": {"question": "差异", "sql": "SELECT amount FROM actual", "bindings": {"actual": "snapshot-1"}, "requirements_id": "req-1", "result_role": "business", "scope": {"period": "2026-08"}}},
    "analysis-run": {"analysis": "analysis-1"},
    "analysis-script": {"spec": {"language": "python", "code": "print('done')", "bindings": {"actual": "snapshot-1"}, "requirements_id": "req-1", "result_role": "activity", "scope": {"period": "2026-08"}}},
    "analysis-script-start": {"spec": {"code": "print('done')", "bindings": {"actual": "snapshot-1"}, "requirements_id": "req-1", "result_role": "probe", "scope": {"period": "2026-08"}}},
    "analysis-jobs": {},
    "analysis-job-output": {"job": "job-1"},
    "analysis-draft": {"spec": {"title": "经营分析", "body": "收入", "run_ids": ["run-1"]}},
    "analysis-export": {"draft": "draft-1", "format": "xlsx", "mode": "audit"},
    "analysis-method-save": {"analysis": "analysis-1", "name": "经营分析"},
    "analysis-method-apply": {"method": "method-1", "bindings": {"actual": "snapshot-2"}, "parameters": ["1.23"], "question": "下一期"},
    "list_finance_context": {},
    "finance_readiness": {},
    "chart_deliverable_save": {"spec": {"run_id": "run-1"}},
    "dashboard_read": {},
    "dashboard_repair_read": {"spec": {"run_id": "run-1"}},
    "dashboard_repair_propose": {"spec": {"run_id": "run-1", "spec": {"sql": "SELECT $period AS period FROM actual", "parameters": {"period": "2026-08"}, "period_binding": {"mode": "current", "parameters": ["period"]}}}},
    "dashboard_propose": {"spec": {"card": {"kind": "scenario", "title": "回款情景", "run_id": "run-1", "select": {"match": {"entity": "集团", "scenario": "本期"}}}}},
    "answer_cards": {"spec": {"cards": [{"kind": "figure", "title": "当期收缴率", "collection_run_id": "run-1", "figure": "collection_rate_current"}], "follow_ups": ["按业态拆开"]}},
    "month_brief": {},
    "month_brief_word": {"spec": {"signature": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "lines": {"risk": "先看宝鸡：风险雷达 6 分（红）。"}}},
    "finance_context_save": {"spec": {"bindings": {"actual": "snapshot-1"}, "scopes": {"actual": {"ledger": "L1", "currency": "CNY", "unit": "元"}}}},
    "finance_profile_status": {"spec": {"context_id": "context-1"}},
    "finance_map_save": {"spec": {"rows": [{"account_code": "001", "management_account": "revenue"}]}},
    "run_metric": {"spec": {"context_id": "context-1", "metric": {"kind": "management_pnl"}}},
    "explain_variance": {"spec": {"context_id": "context-1"}},
    "drilldown_fact": {"spec": {"run_id": "run-1", "row": 0}},
    "open_source_locator": {"spec": {"run_id": "run-1", "row": 0, "column": "expense"}},
    "prepare_explanation": {"spec": {"run_ids": ["run-1"], "materiality": {"absolute": "10"}}},
    "validate_explanation": {"spec": {"body": "收入 {{fact:abc}}", "run_ids": ["run-1"], "fact_ids": ["abc"]}},
    "save_explanation_draft": {"spec": {"body": "经理判断", "claims": [{"basis": "professional_judgment", "reason": "客户反馈"}]}},
    "finance_background_save": {"spec": {"text": "客户结构变化", "basis": "professional_judgment", "scope": {"ledger": "L1", "organization": "O1"}, "effective_from": "2026-09-01"}},
    "finance_background_list": {"spec": {"scope": {"ledger": "L1", "organization": "O1"}, "as_of": "2026-09-30"}},
    "finance_adjustment_list": {"spec": {"context_id": "context-1"}},
    "finance_controls_propose": {"spec": {}},
    "finance_controls_save": {"spec": {"controls": [{"label": "分项合计", "left": {"dataset_id": "snapshot-1", "source_hash": "h", "sheet": "S", "range": "B2:B5"}, "right": {"dataset_id": "snapshot-1", "source_hash": "h", "sheet": "S", "range": "B6"}}]}},
    "finance_controls_run": {"spec": {}},
    "finance_controls_list": {"spec": {}},
    "finance_control_finding_save": {"spec": {"control_id": "control-1", "finding_type": "source_conflict", "note": "台账与月结实收对不上"}},
    "detail_list": {},
    "detail_propose": {"detail_id": "detail-1", "mapping": {"bill_id": "账单号"}},
    "collection_caliber": {},
    "collection_caliber_propose": {"spec": {"params": {"total_method": "all_receipts"}, "note": "集团对外报本年全部实收除以本年应收"}},
    "collection_run": {"spec": {"receivable": "detail-1", "receipt": "detail-2", "as_of": "2026-08-31"}},
    "collection_run_read": {"run_id": "run-1"},
    "master_map_state": {"spec": {"filter": "all", "offset": 0, "limit": 50}},
    "master_map_propose": {"spec": {"sources": [{"source": "contract", "dataset_id": "snapshot-1", "key_column": "项目名称"}]}},
    "contract_to_cash_run": {"spec": {"period": {"start": "2026-01-01", "end": "2026-08-31"}, "contracts": {"dataset_id": "snapshot-1", "columns": {"project": "项目名称", "start": "合同起始日", "end": "合同到期日"}}}},
    "structure_proposal_list": {"spec": {"dataset_id": "snapshot-1"}},
    "structure_proposal_confirm": {"spec": {"dataset_id": "snapshot-1", "revision": 1}},
    "structure_template_list": {"spec": {}},
    "report_template_list": {"spec": {}},
    "report_template_apply": {"spec": {"template_id": "management-brief-v1"}},
    "finance_scenario_save": {"spec": {"context_id": "context-1", "kind": "cash_13_weeks", "inputs": {"opening_cash": "50"}, "label": "基准"}},
    "finance_scenario_run": {"spec": {"scenario_id": "scenario-1"}},
    "finance_source_list": {},
    "finance_source_refresh": {"spec": {"path": "/task/uploads/new.csv", "scope": {"source_id": "file", "tenant_id": "T1", "ledger_id": "L1", "organization_id": "O1", "period": "2026-09", "currency": "CNY", "cutoff_at": "2026-09-06"}}},
    "workbook_inspect": {"spec": {"dataset_id": "snapshot-1"}},
    "workbook_bind": {"spec": {"dataset_id": "snapshot-1", "source": {"kind": "named_range", "name": "Result"}, "fields": [{"name": "amount", "policy": "amount"}]}},
    "workbook_read": {"spec": {"binding_id": "binding-1"}},
    "workbook_range_preview": {"spec": {"dataset_id": "snapshot-1", "sheet": "Sheet1", "range": "A1:C5"}},
    "workbook_preview": {"spec": {"binding_id": "binding-1", "writes": [{"cell": "A1", "field": "amount", "value": "10"}]}},
    "workbook_apply": {"spec": {"patch_id": "patch-1", "resolutions": {"A1": "keep"}}},
    "finance_basis_propose": {"spec": {"auto": True}},
    "owner_aging_run": {"spec": {"as_of": "2026-08-31"}},
    "provision_policy_propose": {"spec": {"effective_period": "2026-08"}},
    "data_issues_read": {"spec": {"table": "合同台账"}},
    "data_issue_draft_note": {"spec": {"issue_id": "issue-1", "note": "请核对"}},
    "prepayment_run": {"spec": {}},
    "prepayment_threshold_propose": {"spec": {"values": {"住宅": {}}}},
    "collection_variance_run": {"spec": {}},
    "property_stress_run": {"spec": {"approved_id": "test"}},
    "roll_rate_run": {"spec": {}},
    "collection_effort_run": {"spec": {}},
    "analysis_requirements_save": {"spec": {"context_id": "context-1", "question": "解释利润", "items": [{"id": "profit", "metric": "profit"}]}},
    "analysis_requirements_list": {"spec": {"context_id": "context-1"}},
}


def test_dispatch_preserves_all_input_shapes_and_registered_session(tmp_path, monkeypatch):
    task = TaskStore(tmp_path / "var").create(title="差异")
    task.record_session("parent", role="analysis")
    monkeypatch.setenv("FOUNDRY_TASK", "wrong-ambient-task")
    tools = registered_tools(task)
    seen = []

    def record(ctx, command, arguments):
        seen.append((ctx.task_id, ctx.session_id, command, arguments))
        return {"amount": "9007199254740993.01"}

    # Intercept at the domain boundary, after the real schema, authorization and routing.
    monkeypatch.setattr(dispatcher, "_analysis", record)
    monkeypatch.setattr(dispatcher, "_finance", record)
    assert list(INPUTS) == [name for name, t in TOOLS.items() if not t.get("builtin") and name not in {
        "analysis-delegate", "analysis-job-cancel", "analysis-job-retry",
    }]
    aggregate = {
        "question": "华东收入", "engine": "structured_aggregate", "bindings": {"actual": "snapshot-1"},
        "aggregate_plan": {
            "dataset_alias": "actual",
            "filters": [{"field": "region", "op": "eq", "value": "华东", "reason": "管理区口径"}],
            "exclusions": [{"field": "source_status", "op": "eq", "value": "duplicate_pull", "reason": "剔除重复拉取"}],
            "group_by": ["period", "region"], "measures": [{"name": "revenue", "field": "amount", "aggregation": "sum"}],
            "dedupe": {"policy": "keep_first_identical_else_error", "keys": ["doc_id", "line_id"]},
            "result_key_columns": ["period", "region"], "scope": {"currency": "CNY"},
        },
    }
    examples = [*INPUTS.items(), ("analysis-save", {"spec": aggregate}),
                ("analysis-draft", draft(BAR)), ("save_explanation_draft", draft(BAR))]

    async def run():
        for name, arguments in examples:
            chunk = await tools[name](**deepcopy(arguments))
            assert chunk.state == ToolResultState.SUCCESS, (name, chunk.content)
            assert json.loads(chunk.content[0].text)["amount"] == "9007199254740993.01"
            assert chunk.metadata["filed"] == []
            assert seen[-1] == (task.id, "parent", name.replace("_", "-"), arguments)
            aliases = {"analysis-jobs": "analysis-job-list", "analysis-job-output": "analysis-job-show"}
            assert TOOLS[name]["command"] == aliases.get(name, name.replace("_", "-"))

    asyncio.run(run())
    assert len(seen) == len(examples)


def test_unbound_context_and_undeclared_arguments_never_reach_the_service(tmp_path, monkeypatch):
    task = TaskStore(tmp_path).create(title="口径")
    task.record_session("parent", role="analysis")
    tools = registered_tools(task)
    monkeypatch.setenv("FOUNDRY_TASK", task.id)
    monkeypatch.setattr(dispatcher, "_analysis", lambda *args: pytest.fail("unexpected service call"))
    for tool, args in (
        (registered_tools(task, session="")["analysis-state"], {}),
        (tools["analysis-state"], {"task": task.id}),
        (tools["analysis-run"], {}),
        (tools["analysis-save"], {"spec": json.dumps(INPUTS["analysis-save"]["spec"])}),
    ):
        chunk = asyncio.run(tool(**args))
        assert chunk.state == ToolResultState.ERROR and chunk.content[0].text


def test_real_financial_analysis_and_isolated_script(tmp_path, monkeypatch):
    task = TaskStore(tmp_path / "var").create(title="收入分析")
    task.record_session("parent", role="analysis")
    monkeypatch.setenv("FOUNDRY_TASK", "wrong-ambient-task")
    upload = task.root / "analysis/uploads/actual.csv"
    upload.parent.mkdir(parents=True)
    upload.write_text("region,revenue\nNorth,70.01\nSouth,30.02\n")
    tools = registered_tools(task)

    async def run():
        dataset = await invoke(tools, "dataset-add", path=str(upload), name="实际收入")
        binding = {"actual": dataset["id"]}
        revision = await invoke(tools, "analysis-save", spec={
            "question": "北区收入", "sql": "SELECT SUM(revenue) AS revenue FROM actual WHERE region = ?",
            "parameters": ["North"], "bindings": binding, "metrics": [{"name": "revenue", "currency": "CNY"}],
        })
        result = await invoke(tools, "analysis-run", analysis=revision["id"])
        assert Decimal(result["result"]["rows"][0]["revenue"]) == Decimal("70.01")
        assert result["session_id"] == "parent"
        draft = await invoke(tools, "analysis-draft", spec={
            "title": "北区收入分析", "body": "北区收入 70.01，口径来自实际收入资料。", "run_ids": [result["id"]],
            "claims": [{"basis": "calculation", "run_id": result["id"], "row": 0, "column": "revenue", "value": "70.01"}],
        })
        assert draft["publication_status"] == "draft" and draft["review_status"] == "unreviewed"
        for fmt in ("md", "xlsx"):
            exported = await invoke(tools, "analysis-export", draft=draft["id"], format=fmt)
            path = Path(exported["path"])
            assert hashlib.sha256(path.read_bytes()).hexdigest() == exported["sha256"]
            if fmt == "md":
                assert "70.01" in path.read_text()
            else:
                assert load_workbook(path).active["A1"].value == "北区收入分析"
        state = await invoke(tools, "analysis-state")
        assert state["task_id"] == task.id and state["context"]["session_id"] == "parent"
        assert state["context"]["snapshot_ids"] == [dataset["id"]]
        code = """import os, json
from pathlib import Path
from decimal import Decimal
data = json.loads((Path(os.environ['FOUNDRY_INPUTS']) / 'actual.json').read_text())
value = sum(Decimal(row['revenue']) for row in data['rows'] if row['region'] == 'North')
Path('summary.txt').write_text(str(value))
print(value)
"""
        script = await invoke(tools, "analysis-script", spec={"bindings": binding, "code": code})
        if script["runner_status"] == "unavailable":
            pytest.skip("SQL/export paths passed; OS-isolated script runner is unavailable")
        assert script["execution_status"] == "succeeded", script
        assert script["stdout"].strip() == "70.01"
        output = AnalysisStore(task).output_path(script["id"], "summary.txt")
        assert Path(output["path"]).read_text() == "70.01"
        assert hashlib.sha256(Path(output["path"]).read_bytes()).hexdigest() == output["sha256"]

    asyncio.run(run())
