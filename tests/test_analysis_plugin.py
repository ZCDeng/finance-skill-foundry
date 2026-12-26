"""The new preset publishes real analysis interfaces without widening legacy seats."""
from __future__ import annotations

import json
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "dsh-plugin"
NODE = shutil.which("node")
PROFILE = json.loads((PLUGIN / "package.json").read_text())["dsh"]["foundry"]["profiles"]["analysis"]


def _node(tmp_path: Path, body: str, env: dict[str, str] | None = None):
    if not NODE:
        pytest.skip("node is unavailable")
    driver = tmp_path / "driver.mjs"
    driver.write_text(
        f'import {{ apply, definitions, allowlist }} from "{(PLUGIN / "analysis.js").as_uri()}";\n'
        + body
    )
    result = subprocess.run([NODE, str(driver)], text=True, capture_output=True,
                            env={**os.environ, **(env or {})}, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_analysis_registers_its_own_complete_scope(tmp_path: Path):
    result = _node(tmp_path, """
const seen = [], restrictions = [], guards = [];
apply({on: () => {}, tools: {register: (d) => seen.push(d), restrict: (r) => restrictions.push(r),
  schemas: () => [{name: 'create'}, {name: 'univer_execute'}], guard: (g) => guards.push(g)}});
process.stdout.write(JSON.stringify({names: seen.map((d) => d.name), restrictions,
  guards: ['analysis-run', 'late-shell'].map(name => guards.map(guard => guard({name})).find(Boolean) ?? null),
  descriptions: Object.fromEntries(seen.map((d) => [d.name, d.description]))}));
""")
    assert result["names"] == PROFILE["tools"]
    assert result["restrictions"] == [{"deny": ["create", "univer_execute"]}]
    assert result["guards"] == [None, "analysis cannot execute late-shell"]
    assert {"create", "import", "lock", "query-locked", "bash", "read", "univer_execute"}.isdisjoint(
        PROFILE["tools"] + PROFILE["harnessTools"]
    )
    assert "SQL" in result["descriptions"]["analysis-save"]
    assert "不会自动变成公式" in result["descriptions"]["analysis-save"]
    assert "left_keys" in result["descriptions"]["analysis-save"]


def test_analysis_save_relationship_schema_names_actual_join_contract(tmp_path: Path):
    result = _node(tmp_path, """
const save = definitions().find((d) => d.name === 'analysis-save');
const relationship = save.parameters.properties.spec.properties.relationships.items;
process.stdout.write(JSON.stringify({
  required: relationship.required,
  additionalProperties: relationship.additionalProperties,
  properties: Object.keys(relationship.properties),
  cardinality: relationship.properties.cardinality.enum,
  hasEmptyItems: JSON.stringify(save.parameters).includes('"relationships":{"type":"array","items":{}'),
}));
""")
    assert result["required"] == ["left", "right", "left_keys", "right_keys", "cardinality"]
    assert result["additionalProperties"] is False
    assert {"source", "target", "on", "keys"}.isdisjoint(result["properties"])
    assert result["cardinality"] == ["one-to-one", "one-to-many", "many-to-one", "many-to-many"]
    assert result["hasEmptyItems"] is False


def test_analysis_save_structured_aggregate_schema_names_supported_contract(tmp_path: Path):
    result = _node(tmp_path, """
const save = definitions().find((d) => d.name === 'analysis-save');
const spec = save.parameters.properties.spec;
const plan = spec.properties.aggregate_plan;
const fields = JSON.stringify(save.parameters);
process.stdout.write(JSON.stringify({
  specRequired: spec.required,
  specAdditionalProperties: spec.additionalProperties,
  branches: spec.oneOf.map((branch) => ({required: branch.required, engine: branch.properties?.engine?.enum ?? null, not: branch.not ?? null})),
  description: save.description,
  planRequired: plan.required,
  planAdditionalProperties: plan.additionalProperties,
  planProperties: Object.keys(plan.properties),
  filterProperties: Object.keys(plan.properties.filters.items.properties),
  filterOps: plan.properties.filters.items.properties.op.enum,
  measureRequired: plan.properties.measures.items.required,
  measureAggregations: plan.properties.measures.items.properties.aggregation.enum,
  dedupePolicies: plan.properties.dedupe.properties.policy.enum,
  hasSourceRows: fields.includes('source_rows'),
  hasSourceSQL: fields.includes('sourceSQL'),
}));
""")
    assert result["specRequired"] == ["question", "bindings"]
    assert result["specAdditionalProperties"] is False
    assert {tuple(branch["required"]) for branch in result["branches"]} == {
        ("question", "sql", "bindings"),
        ("question", "engine", "bindings", "aggregate_plan"),
    }
    sql = next(branch for branch in result["branches"] if branch["engine"] == ["sql"])
    assert sql["not"] == {"required": ["aggregate_plan"]}
    structured = next(branch for branch in result["branches"] if branch["engine"] == ["structured_aggregate"])
    assert structured["not"] == {
        "anyOf": [
            {"required": ["sql"]},
            {"required": ["parameters"]},
            {"required": ["parameter_metadata"]},
            {"required": ["relationships"]},
        ]
    }
    assert "自由 SQL" in result["description"]
    assert "不会因为金额相同就获得完整 verified" in result["description"]
    assert result["planRequired"] == ["dataset_alias", "measures", "dedupe"]
    assert result["planAdditionalProperties"] is False
    assert {
        "dataset_alias", "filters", "exclusions", "group_by", "measures",
        "dedupe", "result_key_columns", "scope",
    } == set(result["planProperties"])
    assert {"field", "op", "value", "values", "reason"} == set(result["filterProperties"])
    assert {"eq", "ne", "in", "not_in", "between", "gt", "gte", "lt", "lte", "is_null", "not_null"} == set(result["filterOps"])
    assert result["measureRequired"] == ["name", "aggregation"]
    assert result["measureAggregations"] == ["sum", "count", "count_distinct", "min", "max"]
    assert result["dedupePolicies"] == ["none", "error_on_duplicate", "keep_first_identical_else_error"]
    assert result["hasSourceRows"] is False
    assert result["hasSourceSQL"] is False


def test_analysis_draft_claim_schema_names_basis_and_zero_based_rows(tmp_path: Path):
    result = _node(tmp_path, """
const draft = definitions().find((d) => d.name === 'analysis-draft');
const claim = draft.parameters.properties.spec.properties.claims.items;
process.stdout.write(JSON.stringify({
  required: claim.required,
  basis: claim.properties.basis.enum,
  rowMinimum: claim.properties.row.minimum,
  rowType: claim.properties.row.type,
  hasEmptyItems: JSON.stringify(draft.parameters).includes('"claims":{"type":"array","items":{"type":"object"}'),
}));
""")
    assert result["required"] == ["basis"]
    assert result["basis"] == [
        "source_fact",
        "calculation",
        "external_reference",
        "user_assumption",
        "professional_judgment",
    ]
    assert result["rowType"] == "integer"
    assert result["rowMinimum"] == 0
    assert result["hasEmptyItems"] is False


def test_draft_tools_expose_the_same_bound_numeric_presentation(tmp_path: Path):
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map(d => [d.name, d]));
const claims = ['analysis-draft', 'save_explanation_draft'].map(name =>
  tools[name].parameters.properties.spec.properties.claims.items.properties);
process.stdout.write(JSON.stringify(claims.map(claim => ({
  factId: claim.fact_id,
  presentation: claim.presentation,
  clientVerification: claim.verification_status,
}))));
""")
    assert result[0] == result[1]
    assert result[0]["factId"]["type"] == "string"
    policy = result[0]["presentation"]
    assert policy["additionalProperties"] is False
    assert policy["required"] == ["decimal_places", "scale", "rounding"]
    assert set(policy["properties"]) == set(policy["required"])
    assert policy["properties"]["decimal_places"] == {"type": "integer", "minimum": 0, "maximum": 6}
    assert policy["properties"]["scale"]["enum"] == ["identity", "percent"]
    assert policy["properties"]["rounding"]["enum"] == ["half_up"]
    assert "clientVerification" not in result[0]


def test_report_visual_tool_schema_accepts_bound_charts_and_refuses_free_data(tmp_path: Path):
    ajv = ROOT / "app" / "extra" / "dsh" / "node_modules" / "ajv" / "dist" / "ajv.js"
    if not ajv.is_file():
        pytest.skip("staged DSH schema validator is unavailable")
    result = _node(tmp_path, f"""
const {{default: Ajv}} = await import({ajv.as_uri()!r});
const tools = Object.fromEntries(definitions().map(d => [d.name, d]));
const bar = {{version: 1, kind: 'bar', title: '同期间收入对比', chart_id: 'a'.repeat(32), category: 'organization', value_columns: ['actual', 'budget'], unit: '万元'}};
const flow = {{version: 1, kind: 'flow', title: '口径处理', source_label: '作者分析', steps: [{{label: '核对', detail: '核对资料范围', connector: '通过后'}}, {{label: '计算', connector: ''}}]}};
function input(visual) {{
  return {{spec: {{title: '经营分析', body: '图表正文', document: {{
    schema_version: 1, template_version: 'annual-v1', metadata: {{currency: 'CNY'}},
    content: [{{type: 'paragraph', content: [{{type: 'text', text: '收入 {{{{fact:known-id}}}}'}}]}}, {{type: 'reportVisual', attrs: {{visual}}}}],
  }}}}}};
}}
const invalid = [
  {{...bar, series: {{columns: ['actual'], rows: [{{actual: '999'}}]}}}},
  {{...bar, rows: [{{actual: '999'}}]}},
  {{...bar, run_id: 'foreign-run'}}, {{...bar, snapshot_hash: 'forged'}},
  {{...bar, source_label: 'verified by manager'}}, {{...bar, chart_id: '../foreign-chart'}}, {{...bar, svg: '<svg/>'}},
  {{...bar, path: '/etc/passwd'}}, {{...bar, url: 'https://example.org/data.json'}},
  {{...bar, kind: 'waterfall'}}, {{...bar, value_columns: ['actual', 'actual']}},
  {{...bar, value_columns: ['a', 'b', 'c', 'd']}}, {{...bar, unit: ''}},
  {{...bar, title: '标题'.repeat(81)}}, {{...flow, steps: [{{label: '单步'}}]}},
  {{...flow, steps: Array.from({{length: 7}}, () => ({{label: '步骤'}}))}},
  {{...flow, chart_id: 'chart-1'}},
];
const results = ['analysis-draft', 'save_explanation_draft'].map(name => {{
  const validate = new Ajv({{strict: false}}).compile(tools[name].parameters);
  const valid = [bar, {{...bar, kind: 'line'}}, flow].map(value => validate(input(value)));
  const rejected = invalid.map(value => !validate(input(value)));
  const injected = input(bar);
  injected.spec.document.content[1].attrs.html = '<script>alert(1)</script>';
  const rejectsHtml = !validate(injected);
  const imageInput = input(flow);
  imageInput.spec.document.sources = [{{id: 'a'.repeat(32), name: '来源', sha256: 'b'.repeat(64), format: 'docx'}}];
  imageInput.spec.document.content.push({{type: 'bulletList', content: [{{type: 'listItem', content: [
    {{type: 'paragraph', content: [{{type: 'text', text: '范围'}}]}},
    {{type: 'orderedList', content: [{{type: 'listItem', content: [{{type: 'paragraph', content: [{{type: 'text', text: '子项'}}]}}]}}]}},
  ]}}]}});
  imageInput.spec.document.content.push({{type: 'image', attrs: {{source_id: 'a'.repeat(32), src: 'data:image/png;base64,aA==', alt: '已有图片'}}}});
  const acceptsExistingImage = validate(imageInput);
  imageInput.spec.document.content.at(-1).attrs.src = 'https://example.org/image.svg';
  const rejectsExternalImage = !validate(imageInput);
  return {{valid, rejected, rejectsHtml, acceptsExistingImage, rejectsExternalImage}};
}});
process.stdout.write(JSON.stringify(results));
""")
    assert result[0] == result[1]
    assert all(result[0]["valid"])
    assert all(result[0]["rejected"])
    assert result[0]["rejectsHtml"]
    assert result[0]["acceptsExistingImage"]
    assert result[0]["rejectsExternalImage"]


def test_draft_tools_forward_structured_document_without_rewriting_it(tmp_path: Path):
    result = _node(tmp_path, """
const calls = [];
const tools = Object.fromEntries(definitions(undefined, async (argv, exec) => {
  calls.push({argv, session: exec.agent.id}); return '{}';
}).map(d => [d.name, d]));
const spec = {title: '计算与解释', body: '正文', document: {
  schema_version: 1, template_version: 'annual-v1', content: [
    {type: 'paragraph', content: [{type: 'text', text: '收入 {{fact:known-id}}'}]},
    {type: 'reportVisual', attrs: {visual: {version: 1, kind: 'bar', title: '收入对比', chart_id: 'chart-owned', category: 'organization', value_columns: ['amount'], unit: '元'}}},
  ],
}};
for (const name of ['analysis-draft', 'save_explanation_draft']) {
  await tools[name].execute({spec}, {agent: {id: 'registered-session'}});
}
process.stdout.write(JSON.stringify({spec, calls}));
""")
    assert [call["argv"][0] for call in result["calls"]] == ["analysis-draft", "save-explanation-draft"]
    for call in result["calls"]:
        assert call["session"] == "registered-session"
        assert call["argv"][1] == "--spec"
        assert json.loads(call["argv"][2]) == result["spec"]


def test_analysis_evidence_recipe_schema_matches_validated_contract(tmp_path: Path):
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
const analysisSaveSpec = tools['analysis-save'].parameters.properties.spec.properties;
const scriptSpec = tools['analysis-script'].parameters.properties.spec.properties;
const scriptStartSpec = tools['analysis-script-start'].parameters.properties.spec.properties;
const draftRecipe = tools['analysis-draft'].parameters.properties.spec.properties.evidence_recipes.items;
const saveRecipe = tools.save_explanation_draft.parameters.properties.spec.properties.evidence_recipes.items;
const validateRecipe = tools.validate_explanation.parameters.properties.spec.properties.evidence_recipes.items;
const draftSpec = tools['analysis-draft'].parameters.properties.spec.properties;
const saveSpec = tools.save_explanation_draft.parameters.properties.spec.properties;
const validateSpec = tools.validate_explanation.parameters.properties.spec.properties;
const prepareSpec = tools.prepare_explanation.parameters.properties.spec.properties;
process.stdout.write(JSON.stringify({
  runMetadataRoles: [
    analysisSaveSpec.result_role.enum,
    scriptSpec.result_role.enum,
    scriptStartSpec.result_role.enum,
  ],
  runMetadataFields: [
    Object.hasOwn(analysisSaveSpec, 'requirements_id') && Object.hasOwn(analysisSaveSpec, 'scope'),
    Object.hasOwn(scriptSpec, 'requirements_id') && Object.hasOwn(scriptSpec, 'scope'),
    Object.hasOwn(scriptStartSpec, 'requirements_id') && Object.hasOwn(scriptStartSpec, 'scope'),
  ],
  draftAdditional: draftRecipe.additionalProperties,
  saveAdditional: saveRecipe.additionalProperties,
  validateAdditional: validateRecipe.additionalProperties,
  draftReviewStatus: draftSpec.review_status.enum,
  exposesIgnoredMetadata: [
    Object.hasOwn(draftSpec, 'result_role'),
    Object.hasOwn(draftSpec, 'scope'),
    Object.hasOwn(saveSpec, 'result_role'),
    Object.hasOwn(saveSpec, 'scope'),
    Object.hasOwn(validateSpec, 'result_role'),
    Object.hasOwn(validateSpec, 'scope'),
    Object.hasOwn(prepareSpec, 'result_role'),
    Object.hasOwn(prepareSpec, 'scope'),
  ].some(Boolean),
  required: draftRecipe.required,
  kinds: draftRecipe.properties.kind.enum,
  sourceRequired: draftRecipe.properties.left.required,
  sourceAdditional: draftRecipe.properties.left.additionalProperties,
  claimRequired: draftRecipe.properties.claim.required,
  claimAdditional: draftRecipe.properties.claim.additionalProperties,
  hasTopExpected: Object.hasOwn(draftRecipe.properties, 'expected'),
  hasClaimExpected: Object.hasOwn(draftRecipe.properties.claim.properties, 'expected'),
  factorFields: [draftRecipe, saveRecipe, validateRecipe].map(recipe => Object.hasOwn(recipe.properties, 'factor_recipe_id')),
  // Issue #28: the server keeps display-only anchors on every path, analysis-draft included.
  anchorSchemas: [draftRecipe, saveRecipe, validateRecipe].map(recipe => JSON.stringify(recipe.properties.anchors || null)),
  // Review round 3: a unit scale (元 → 万元) may sit next to factor_recipe_id; the server refuses any other scale.
  factorAndScaleExcluded: [draftRecipe, saveRecipe, validateRecipe].some(recipe =>
    recipe.oneOf[0].not.anyOf.some(rule => JSON.stringify(rule.required) === JSON.stringify(['scale', 'factor_recipe_id']))),
  ratioFactorExcluded: [draftRecipe, saveRecipe, validateRecipe].every(recipe =>
    recipe.oneOf[1].not.anyOf.some(rule => JSON.stringify(rule.required) === JSON.stringify(['factor_recipe_id']))),
  oneOfCount: draftRecipe.oneOf.length,
  consistencySourceOneOf: tools['analysis-draft'].parameters.properties.spec.properties.consistency_sources.items.oneOf,
  consistencySourceAdditional: tools['analysis-draft'].parameters.properties.spec.properties.consistency_sources.items.additionalProperties,
  consistencyValuesOneOf: tools['analysis-draft'].parameters.properties.spec.properties.consistency_rules.items.properties.values.items.oneOf,
  consistencyForbiddenInline: JSON.stringify(tools['analysis-draft'].parameters.properties.spec.properties.consistency_rules.items).includes('declared_value') || JSON.stringify(tools['analysis-draft'].parameters.properties.spec.properties.consistency_rules.items).includes('original_text'),
}));
""")
    expected_roles = ["business", "activity", "probe", "preanalysis", "calculation", "draft_support", "audit_check"]
    assert result["runMetadataRoles"] == [expected_roles, expected_roles, expected_roles]
    assert result["runMetadataFields"] == [True, True, True]
    assert result["draftAdditional"] is False
    assert result["saveAdditional"] is False
    assert result["validateAdditional"] is False
    assert result["draftReviewStatus"] == ["unreviewed"]
    assert result["exposesIgnoredMetadata"] is False
    assert result["required"] == ["kind", "claim"]
    assert result["kinds"] == ["direct", "sum", "diff", "ratio"]
    assert result["sourceRequired"] == ["dataset_id", "source_hash", "sheet", "range"]
    assert result["sourceAdditional"] is False
    assert result["claimRequired"] == ["run_id", "row", "column"]
    assert result["claimAdditional"] is False
    assert result["hasTopExpected"] is False
    assert result["hasClaimExpected"] is False
    assert result["factorFields"] == [True, True, True]
    assert result["anchorSchemas"][0] != 'null' and len(set(result["anchorSchemas"])) == 1
    assert result["factorAndScaleExcluded"] is False
    assert result["ratioFactorExcluded"] is True
    assert result["oneOfCount"] == 2
    assert result["consistencySourceAdditional"] is False
    assert result["consistencySourceOneOf"][0]["properties"]["kind"]["enum"] == ["number"]
    assert result["consistencySourceOneOf"][1]["properties"]["kind"]["enum"] == ["text"]
    assert result["consistencySourceOneOf"][2]["properties"]["kind"]["enum"] == ["text"]
    assert result["consistencyValuesOneOf"] == [{"required": ["source_id"]}, {"required": ["recipe_result_id"]}]
    assert result["consistencyForbiddenInline"] is False


def test_analysis_export_mode_and_workbook_range_preview_schema(tmp_path: Path):
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
const preview = tools.workbook_range_preview;
const exportTool = tools['analysis-export'];
process.stdout.write(JSON.stringify({
  previewDeclared: Boolean(preview),
  definitionsCount: definitions().length,
  previewRequired: preview.parameters.properties.spec.required,
  previewHasRange: Boolean(preview.parameters.properties.spec.properties.range),
  exportRequired: exportTool.parameters.required,
  exportMode: exportTool.parameters.properties.mode.enum,
}));
""")
    assert result["previewDeclared"] is True
    assert "workbook_range_preview" in PROFILE["tools"]
    assert "workbook_range_preview" in PROFILE["childTools"]
    assert len(PROFILE["tools"]) == result["definitionsCount"]
    assert result["previewRequired"] == ["dataset_id", "sheet"]
    assert result["previewHasRange"] is True
    assert result["exportRequired"] == ["draft", "format"]
    assert result["exportMode"] == ["management", "audit"]


def test_analysis_executes_real_argument_shapes_and_session_only_binding(tmp_path: Path):
    log = tmp_path / "argv.jsonl"
    shim = tmp_path / "foundry"
    shim.write_text("#!/usr/bin/env python3\nimport json,os,sys\n"
                    "with open(os.environ['ANALYSIS_ARGV_LOG'],'a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
                    "print(json.dumps({'result': {'amount': '9007199254740993.01'}}))\n")
    shim.chmod(0o755)
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
const exec = {agent: {id: 'analysis-session'}};
const inputs = {
 'analysis-state': {},
 'analysis-refresh': {},
 'dataset-add': {path: '/task/uploads/actual.csv', name: '实际', meta: {currency: 'CNY'}},
 'dataset-read': {dataset: 'snapshot-1'},
 'dataset-display-rename': {dataset: 'snapshot-1', name: 'meeting-notes'},
 'method-resource': {skill: 'variance-analysis', resource: 'FOUNDRY.md'},
 'analysis-save': {spec: {question: '差异', sql: 'SELECT amount FROM actual', bindings: {actual: 'snapshot-1'}, requirements_id: 'req-1', result_role: 'business', scope: {period: '2026-08'}}},
 'analysis-run': {analysis: 'analysis-1'},
 'analysis-script': {spec: {language: 'python', code: "print('done')", bindings: {actual: 'snapshot-1'}, requirements_id: 'req-1', result_role: 'activity', scope: {period: '2026-08'}}},
 'analysis-script-start': {spec: {code: "print('done')", bindings: {actual: 'snapshot-1'}, requirements_id: 'req-1', result_role: 'probe', scope: {period: '2026-08'}}},
 'analysis-jobs': {},
 'analysis-job-output': {job: 'job-1'},
 'analysis-draft': {spec: {title: '经营分析', body: '收入', run_ids: ['run-1']}},
 'analysis-export': {draft: 'draft-1', format: 'xlsx', mode: 'audit'},
 'analysis-method-save': {analysis: 'analysis-1', name: '经营分析'},
 'analysis-method-apply': {method: 'method-1', bindings: {actual: 'snapshot-2'}, parameters: ['1.23'], question: '下一期'},
 'list_finance_context': {},
 'finance_readiness': {},
 'chart_deliverable_save': {spec: {run_id: 'run-1'}},
 'dashboard_read': {},
 'dashboard_repair_read': {spec: {run_id: 'run-1'}},
 'dashboard_repair_propose': {spec: {run_id: 'run-1', spec: {sql: 'SELECT $period AS period FROM actual', parameters: {period: '2026-08'}, period_binding: {mode: 'current', parameters: ['period']}}}},
 'dashboard_propose': {spec: {card: {kind: 'scenario', title: '回款情景', run_id: 'run-1', select: {match: {entity: '集团', scenario: '本期'}}}}},
 'answer_cards': {spec: {cards: [{kind: 'figure', title: '当期收缴率', collection_run_id: 'run-1', figure: 'collection_rate_current'}], follow_ups: ['按业态拆开']}},
 'month_brief': {},
 'month_brief_word': {spec: {signature: 'a'.repeat(64), lines: {risk: '先看宝鸡：风险雷达 6 分（红）。'}}},
 'finance_context_save': {spec: {bindings: {actual: 'snapshot-1'}, scopes: {actual: {ledger: 'L1', currency: 'CNY', unit: '元'}}}},
 'finance_profile_status': {spec: {context_id: 'context-1'}},
 'finance_map_save': {spec: {rows: [{account_code: '001', management_account: 'revenue'}]}},
 'run_metric': {spec: {context_id: 'context-1', metric: {kind: 'management_pnl'}}},
 'explain_variance': {spec: {context_id: 'context-1'}},
 'drilldown_fact': {spec: {run_id: 'run-1', row: 0}},
 'open_source_locator': {spec: {run_id: 'run-1', row: 0, column: 'expense'}},
 'prepare_explanation': {spec: {run_ids: ['run-1'], materiality: {absolute: '10'}}},
 'validate_explanation': {spec: {body: '收入 {{fact:abc}}', run_ids: ['run-1'], fact_ids: ['abc']}},
 'save_explanation_draft': {spec: {body: '经理判断', claims: [{basis: 'professional_judgment', reason: '客户反馈'}]}},
 'finance_background_save': {spec: {text: '客户结构变化', basis: 'professional_judgment', scope: {ledger: 'L1', organization: 'O1'}, effective_from: '2026-09-01'}},
 'finance_background_list': {spec: {scope: {ledger: 'L1', organization: 'O1'}, as_of: '2026-09-30'}},
 'finance_adjustment_list': {spec: {context_id: 'context-1'}},
 'finance_controls_propose': {spec: {}},
 'finance_controls_save': {spec: {controls: [{label: '分项合计', left: {dataset_id: 'snapshot-1', source_hash: 'h', sheet: 'S', range: 'B2:B5'}, right: {dataset_id: 'snapshot-1', source_hash: 'h', sheet: 'S', range: 'B6'}}]}},
 'finance_controls_run': {spec: {}},
 'finance_controls_list': {spec: {}},
 'finance_control_finding_save': {spec: {control_id: 'control-1', finding_type: 'source_conflict', note: '台账与月结实收对不上'}},
 'detail_list': {},
 'detail_propose': {detail_id: 'detail-1', mapping: {bill_id: '账单号'}},
 'collection_caliber': {},
 'collection_caliber_propose': {spec: {params: {total_method: 'all_receipts'}, note: '集团对外报本年全部实收除以本年应收'}},
 'collection_run': {spec: {receivable: 'detail-1', receipt: 'detail-2', as_of: '2026-08-31'}},
 'collection_run_read': {run_id: 'run-1'},
 'master_map_state': {spec: {filter: 'all', offset: 0, limit: 50}},
 'master_map_propose': {spec: {sources: [{source: 'contract', dataset_id: 'snapshot-1', key_column: '项目名称'}]}},
 'contract_to_cash_run': {spec: {period: {start: '2026-01-01', end: '2026-08-31'}, contracts: {dataset_id: 'snapshot-1', columns: {project: '项目名称', start: '合同起始日', end: '合同到期日'}}}},
 'structure_proposal_list': {spec: {dataset_id: 'snapshot-1'}},
 'structure_proposal_confirm': {spec: {dataset_id: 'snapshot-1', revision: 1}},
 'structure_template_list': {spec: {}},
 'report_template_list': {spec: {}},
 'report_template_apply': {spec: {template_id: 'management-brief-v1'}},
 'finance_scenario_save': {spec: {context_id: 'context-1', kind: 'cash_13_weeks', inputs: {opening_cash: '50'}, label: '基准'}},
 'finance_scenario_run': {spec: {scenario_id: 'scenario-1'}},
 'finance_source_list': {},
 'finance_source_refresh': {spec: {path: '/task/uploads/new.csv', scope: {source_id: 'file', tenant_id: 'T1', ledger_id: 'L1', organization_id: 'O1', period: '2026-09', currency: 'CNY', cutoff_at: '2026-09-06'}}},
 'workbook_inspect': {spec: {dataset_id: 'snapshot-1'}},
 'workbook_bind': {spec: {dataset_id: 'snapshot-1', source: {kind: 'named_range', name: 'Result'}, fields: [{name: 'amount', policy: 'amount'}]}},
 'workbook_read': {spec: {binding_id: 'binding-1'}},
 'workbook_range_preview': {spec: {dataset_id: 'snapshot-1', sheet: 'Sheet1', range: 'A1:C5'}},
 'workbook_preview': {spec: {binding_id: 'binding-1', writes: [{cell: 'A1', field: 'amount', value: '10'}]}},
 'workbook_apply': {spec: {patch_id: 'patch-1', resolutions: {A1: 'keep'}}},
 'analysis_requirements_save': {spec: {context_id: 'context-1', question: '解释利润', items: [{id: 'profit', metric: 'profit'}]}},
 'analysis_requirements_list': {spec: {context_id: 'context-1'}},
};
const results = [];
for (const [name, input] of Object.entries(inputs)) results.push(await tools[name].execute(input, exec));
process.stdout.write(JSON.stringify(results));
""", {"FOUNDRY_VAR": str(tmp_path / "var"), "FOUNDRY_BIN": str(shim),
       "FOUNDRY_TASK": "wrong-ambient-task", "ANALYSIS_ARGV_LOG": str(log)})
    rows = [json.loads(line) for line in log.read_text().splitlines()]
    direct = [name for name in PROFILE["tools"] if name not in {"analysis-delegate", "analysis-job-cancel", "analysis-job-retry"}]
    assert len(rows) == len(direct)
    aliases = {"analysis-jobs": "analysis-job-list", "analysis-job-output": "analysis-job-show"}
    for row, tool in zip(rows, direct):
        assert row[:5] == ["--var", str(tmp_path / "var"), "--session", "analysis-session", aliases.get(tool, tool.replace("_", "-"))]
        assert "--task" not in row
    calls_by_command = {row[4]: row for row in rows}
    assert calls_by_command["method-resource"][4:] == ["method-resource", "--skill", "variance-analysis", "--resource", "FOUNDRY.md"]
    assert calls_by_command["dataset-display-rename"][5:] == ["--dataset", "snapshot-1", "--name", "meeting-notes"]
    saved_spec = json.loads(calls_by_command["analysis-save"][6])
    assert saved_spec["bindings"] == {"actual": "snapshot-1"}
    assert saved_spec["requirements_id"] == "req-1"
    assert saved_spec["result_role"] == "business"
    assert saved_spec["scope"] == {"period": "2026-08"}
    script_call = next(row for row in rows if row[4] == "analysis-script")
    script_spec = json.loads(script_call[6])
    assert script_spec["result_role"] == "activity"
    assert script_spec["scope"] == {"period": "2026-08"}
    script_start_call = next(row for row in rows if row[4] == "analysis-script-start")
    script_start_spec = json.loads(script_start_call[6])
    assert script_start_spec["result_role"] == "probe"
    export_call = next(row for row in rows if row[4] == "analysis-export")
    assert export_call[5:] == ["--draft", "draft-1", "--format", "xlsx", "--mode", "audit"]
    range_call = next(row for row in rows if row[4] == "workbook-range-preview")
    assert json.loads(range_call[6]) == {"dataset_id": "snapshot-1", "sheet": "Sheet1", "range": "A1:C5"}
    method_call = next(row for row in rows if row[4] == "analysis-method-apply")
    assert method_call[5:] == ["--method", "method-1", "--bindings", '{"actual":"snapshot-2"}',
                            "--parameters", '["1.23"]', "--question", "下一期"]
    for value in result:
        assert json.loads(value["stdout"])["result"]["amount"] == "9007199254740993.01"
        assert value["filed"] == []


def test_analysis_save_completion_runtime_uses_begin_bound_save_and_status(tmp_path: Path):
    result = _node(tmp_path, f"""
import {{ createCompletionRuntime }} from "{(PLUGIN / "completion-runtime.js").as_uri()}";
const log = [];
const deadline = new Date(Date.now() + 60_000).toISOString();
const invoke = async (args, exec) => {{
  log.push({{ args, session: exec?.agent?.id ?? null, callId: exec?.callId ?? null, hasSignal: Boolean(exec?.signal) }});
  if (args[0] === 'finance-completion-begin') return JSON.stringify({{ id: 'a'.repeat(32), deadline_at: deadline, status: 'running' }});
  if (args[0] === 'finance-completion-status') return JSON.stringify({{ id: 'a'.repeat(32), status: 'complete' }});
  if (args[0] === 'save-explanation-draft') return JSON.stringify({{ saved: true }});
  throw new Error('unexpected command ' + args[0]);
}};
const ctx = {{ on: () => () => {{}} }};
const runtime = {{ completion: createCompletionRuntime(ctx, invoke) }};
const tools = Object.fromEntries(definitions(runtime, invoke).map((d) => [d.name, d]));
const exec = {{
  name: 'save_explanation_draft',
  callId: 'tool-call-7',
  agent: {{
    id: 'analysis-session',
    session: {{ events: [{{ type: 'user/message', seq: 7, data: {{ id: 'msg-7', source: {{ kind: 'user' }}, content: [{{ type: 'text', text: '请完成说明' }}] }} }}] }},
  }},
}};
const output = await tools.save_explanation_draft.execute({{ spec: {{ body: '经理判断', claims: [] }} }}, exec);
process.stdout.write(JSON.stringify({{ output, log }}));
""")
    assert result["output"]["tool"] == "save_explanation_draft"
    assert json.loads(result["output"]["stdout"]) == {"saved": True}
    assert [row["args"][0] for row in result["log"]] == [
        "finance-completion-begin",
        "save-explanation-draft",
        "finance-completion-status",
    ]
    begin = json.loads(result["log"][0]["args"][2])
    assert begin["request_key"] == "analysis-session:message:msg-7:seq:7"
    save = result["log"][1]["args"]
    assert save == [
        "save-explanation-draft",
        "--completion-operation",
        "a" * 32,
        "--completion-call-id",
        "tool-call-7",
        "--spec",
        '{"body":"经理判断","claims":[]}',
    ]
    status = json.loads(result["log"][2]["args"][2])
    assert status == {"operation_id": "a" * 32}
    assert all(row["session"] == "analysis-session" for row in result["log"])
    assert result["log"][1]["hasSignal"] is True


def test_analysis_completion_wrapper_supersedes_on_non_save_tool(tmp_path: Path):
    result = _node(tmp_path, f"""
import {{ createCompletionRuntime }} from "{(PLUGIN / "completion-runtime.js").as_uri()}";
const log = [];
const deadline = new Date(Date.now() + 60_000).toISOString();
const invoke = async (args, exec) => {{
  log.push({{ args, name: exec?.name ?? null, callId: exec?.callId ?? null }});
  if (args[0] === 'finance-completion-begin') return JSON.stringify({{ id: 'b'.repeat(32), deadline_at: deadline, status: 'running' }});
  if (args[0] === 'finance-completion-status') return JSON.stringify({{ id: 'b'.repeat(32), status: 'repair_available' }});
  if (args[0] === 'finance-completion-stop') return JSON.stringify({{ stopped: true }});
  if (args[0] === 'save-explanation-draft') return JSON.stringify({{ saved: true }});
  if (args[0] === 'analysis-state') return JSON.stringify({{ state: true }});
  throw new Error('unexpected command ' + args[0]);
}};
const runtime = {{ completion: createCompletionRuntime({{ on: () => () => {{}} }}, invoke) }};
const tools = Object.fromEntries(definitions(runtime, invoke).map((d) => [d.name, d]));
const events = [{{ type: 'user/message', seq: 1, data: {{ id: 'msg-1', source: {{ kind: 'user' }}, content: [{{ type: 'text', text: '先保存' }}] }} }}];
const agent = {{ id: 'analysis-session', session: {{ events }} }};
await tools.save_explanation_draft.execute({{ spec: {{ body: '草稿', claims: [] }} }}, {{ name: 'save_explanation_draft', callId: 'save-1', agent }});
events.push({{ type: 'user/message', seq: 2, data: {{ id: 'msg-2', source: {{ kind: 'user' }}, content: [{{ type: 'text', text: '换个问题' }}] }} }});
const output = await tools['analysis-state'].execute({{}}, {{ name: 'analysis-state', callId: 'state-1', agent }});
process.stdout.write(JSON.stringify({{ output, log }}));
""")
    assert json.loads(result["output"]["stdout"]) == {"state": True}
    assert [row["args"][0] for row in result["log"]] == [
        "finance-completion-begin",
        "save-explanation-draft",
        "finance-completion-status",
        "finance-completion-stop",
        "analysis-state",
    ]
    stop = json.loads(result["log"][3]["args"][2])
    assert stop == {"operation_id": "b" * 32, "reason": "superseded"}


def test_analysis_save_structured_aggregate_argv_keeps_plan_inside_spec(tmp_path: Path):
    log = tmp_path / "argv.jsonl"
    shim = tmp_path / "foundry"
    shim.write_text("#!/usr/bin/env python3\nimport json,os,sys\n"
                    "with open(os.environ['ANALYSIS_ARGV_LOG'],'a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
                    "print(json.dumps({'id': 'analysis-structured'}))\n")
    shim.chmod(0o755)
    result = _node(tmp_path, """
const save = definitions().find((d) => d.name === 'analysis-save');
const spec = {
  question: '华东收入',
  engine: 'structured_aggregate',
  bindings: {actual: 'snapshot-1'},
  aggregate_plan: {
    dataset_alias: 'actual',
    filters: [{field: 'region', op: 'eq', value: '华东', reason: '管理区口径'}],
    exclusions: [{field: 'source_status', op: 'eq', value: 'duplicate_pull', reason: '剔除重复拉取'}],
    group_by: ['period', 'region'],
    measures: [{name: 'revenue', field: 'amount', aggregation: 'sum'}],
    dedupe: {policy: 'keep_first_identical_else_error', keys: ['doc_id', 'line_id']},
    result_key_columns: ['period', 'region'],
    scope: {currency: 'CNY'},
  },
};
const output = await save.execute({spec}, {agent: {id: 'analysis-session'}});
process.stdout.write(JSON.stringify(output));
""", {"FOUNDRY_VAR": str(tmp_path / "var"), "FOUNDRY_BIN": str(shim),
       "ANALYSIS_ARGV_LOG": str(log)})
    row = json.loads(log.read_text().splitlines()[0])
    assert row[:6] == ["--var", str(tmp_path / "var"), "--session", "analysis-session", "analysis-save", "--spec"]
    spec = json.loads(row[6])
    assert spec["engine"] == "structured_aggregate"
    assert spec["bindings"] == {"actual": "snapshot-1"}
    assert spec["aggregate_plan"]["dataset_alias"] == "actual"
    assert spec["aggregate_plan"]["dedupe"] == {"policy": "keep_first_identical_else_error", "keys": ["doc_id", "line_id"]}
    assert "sql" not in spec
    assert "parameters" not in spec
    assert "relationships" not in spec
    assert json.loads(result["stdout"]) == {"id": "analysis-structured"}


def test_analysis_refuses_unbound_calls_and_model_supplied_context(tmp_path: Path):
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
const outcomes = [];
for (const [name, input, exec] of [
 ['analysis-state', {}, {}],
 ['analysis-state', {task: 'spoofed'}, {agent: {id: 'session'}}],
 ['analysis-run', {}, {agent: {id: 'session'}}],
]) {
 try { await tools[name].execute(input, exec); outcomes.push({accepted: true}); }
 catch (error) { outcomes.push({message: error.message, refused: error.refused}); }
}
process.stdout.write(JSON.stringify(outcomes));
""", {"FOUNDRY_TASK": "must-not-be-a-fallback"})
    assert result[0]["refused"] is True
    assert "registered session" in result[0]["message"]
    assert "未声明参数 task" in result[1]["message"]
    assert "缺少必填参数 analysis" in result[2]["message"]


def test_analysis_refuses_string_arguments_without_expanding_characters(tmp_path: Path):
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
try {
  await tools['analysis-run'].execute(JSON.stringify({analysis: 'a'}), {agent: {id: 'session'}});
  process.stdout.write(JSON.stringify({accepted: true}));
} catch (error) {
  process.stdout.write(JSON.stringify({message: error.message, refused: error.refused}));
}
""", {"FOUNDRY_VAR": str(tmp_path / "var"), "FOUNDRY_BIN": "/bin/false"})
    assert result["refused"] is True
    assert "参数必须为对象" in result["message"]
    assert "未声明参数" not in result["message"]


def test_analysis_preset_installs_with_harness_and_wheel_resource():
    from foundry.harness import preset_ids

    assert "analysis" in preset_ids()
    rows = yaml.safe_load((PLUGIN / "presets" / "analysis" / "agent.cordis.yml").read_text())
    names = {row["name"] for row in rows}
    assert "finance-skill-foundry-dsh/analysis" in names
    assert {"@deepseek-ai/dsh-tool-skill", "@deepseek-ai/dsh-tool-web",
            "@deepseek-ai/dsh-tool-ask-user"} <= names
    assert not {"finance-skill-foundry-dsh/period-scope", "finance-skill-foundry-dsh/f3-scope"} & names
    persona = (PLUGIN / "presets" / "analysis" / "agent.cordis.yml").read_text(encoding="utf-8")
    # 倒推 and 敏感性 answer "what would it take" questions, and are never written up as fact.
    assert "kind=goal 或 sensitivity" in persona and "倒推和敏感性都是情景，不是实际数" in persona
    # 点选题: the runtime's question card, the recommendation first; picking an option is not confirming a 口径.
    assert "ask_user_question" in persona and "（推荐）" in persona and "点选不等于确认" in persona
    # 回款健康 stopped by pending_structure: ask first, never fall back to a script on its own; a script draft says so.
    assert "先确认表结构（推荐）" in persona and "spec.topic 写 collection_health" in persona
    assert "表结构仍由经理在资料页确认" in persona
    # 本月三句话: read as the rule wrote it, reworded with every figure kept.
    assert "month_brief" in persona and "带 ref 的数和能点开的字一字不改" in persona
    mirror = ROOT / "foundry" / "resources" / "dsh-plugin"
    for relative in ("analysis.js", "analysis-runtime.js", "finance-tools.js", "index.js", "package.json", "presets/analysis/agent.cordis.yml",
                     "presets/analysis/preset.yml"):
        assert (PLUGIN / relative).read_bytes() == (mirror / relative).read_bytes(), relative


def test_analysis_plugin_executes_real_financial_analysis_and_isolated_script(tmp_path: Path):
    """The model-facing wrapper crosses the real CLI/session/broker boundaries."""
    from decimal import Decimal
    from openpyxl import load_workbook
    from foundry.analysis import AnalysisStore
    from foundry.task import TaskStore

    executable = ROOT / ".venv" / "bin" / "foundry"
    if not executable.is_file():
        pytest.skip("the local Foundry CLI entry point is unavailable")
    var = tmp_path / "var"
    task = TaskStore(var).create(title="收入分析")
    task.record_session("plugin-e2e", role="analysis")
    upload = task.root / "analysis" / "uploads" / "actual.csv"
    upload.parent.mkdir(parents=True)
    upload.write_text("region,revenue\nNorth,70.01\nSouth,30.02\n")
    result = _node(tmp_path, """
const tools = Object.fromEntries(definitions().map((d) => [d.name, d]));
const exec = {agent: {id: 'plugin-e2e'}};
const call = async (name, input) => JSON.parse((await tools[name].execute(input, exec)).stdout);
const dataset = await call('dataset-add', {path: process.env.FOUNDRY_TEST_UPLOAD, name: '实际收入'});
const revision = await call('analysis-save', {spec: {
 question: '北区收入', sql: 'SELECT SUM(revenue) AS revenue FROM actual WHERE region = ?',
 parameters: ['North'], bindings: {actual: dataset.id}, metrics: [{name: 'revenue', currency: 'CNY'}]
}});
const run = await call('analysis-run', {analysis: revision.id});
const draft = await call('analysis-draft', {spec: {
 title: '北区收入分析', body: '北区收入 70.01，口径来自实际收入资料。', run_ids: [run.id],
 claims: [{basis: 'calculation', run_id: run.id, row: 0, column: 'revenue', value: '70.01'}]
}});
const md = await call('analysis-export', {draft: draft.id, format: 'md'});
const xlsx = await call('analysis-export', {draft: draft.id, format: 'xlsx'});
const script = await call('analysis-script', {spec: {bindings: {actual: dataset.id}, code:
 `import os, json\nfrom pathlib import Path\nfrom decimal import Decimal\ndata = json.loads((Path(os.environ['FOUNDRY_INPUTS']) / 'actual.json').read_text())\nvalue = sum(Decimal(row['revenue']) for row in data['rows'] if row['region'] == 'North')\nPath('summary.txt').write_text(str(value))\nprint(value)`
}});
const state = await call('analysis-state', {});
process.stdout.write(JSON.stringify({dataset, run, draft, md, xlsx, script, state}));
""", {"FOUNDRY_VAR": str(var), "FOUNDRY_BIN": str(executable),
       "FOUNDRY_TASK": "wrong-ambient-task", "FOUNDRY_TEST_UPLOAD": str(upload)})
    assert result["state"]["task_id"] == task.id
    assert result["state"]["context"]["session_id"] == "plugin-e2e"
    assert result["state"]["context"]["snapshot_ids"] == [result["dataset"]["id"]]
    assert Decimal(result["run"]["result"]["rows"][0]["revenue"]) == Decimal("70.01")
    assert result["run"]["session_id"] == "plugin-e2e"
    assert result["draft"]["publication_status"] == "draft"
    assert result["draft"]["review_status"] == "unreviewed"
    for exported in (result["md"], result["xlsx"]):
        assert hashlib.sha256(Path(exported["path"]).read_bytes()).hexdigest() == exported["sha256"]
    assert "70.01" in Path(result["md"]["path"]).read_text()
    assert load_workbook(result["xlsx"]["path"]).active["A1"].value == "北区收入分析"
    script = result["script"]
    if script["runner_status"] == "unavailable":
        pytest.skip("SQL/export paths passed; OS-isolated script runner is unavailable")
    assert script["execution_status"] == "succeeded", script
    assert script["stdout"].strip() == "70.01"
    output = AnalysisStore(task).output_path(script["id"], "summary.txt")
    assert Path(output["path"]).read_text() == "70.01"
    assert hashlib.sha256(Path(output["path"]).read_bytes()).hexdigest() == output["sha256"]
