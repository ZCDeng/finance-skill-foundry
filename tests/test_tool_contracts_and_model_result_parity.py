"""Cross-language compatibility and the reproducible 10,000-row projection probe."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import statistics
import subprocess
import time
from decimal import Decimal
from pathlib import Path

import pytest

from foundry.model_result import (
    MODEL_INLINE_BYTES, parse_exact_json, project_tool_output, save_receipt_result, tabular_result,
)
from foundry.tool_contracts import _decode_table, finance_shortcuts, tools_for_seat

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "foundry/resources"
PLUGIN = ROOT / "dsh-plugin"
NODE = shutil.which("node")


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _node(script, data=None, cwd=ROOT):
    if not NODE:
        pytest.skip("Node is required for DSH parity")
    result = subprocess.run([NODE, "--input-type=module", "-e", script], cwd=cwd, input=_json(data),
                            capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_rosters_and_every_model_schema_match_the_pre_migration_plugin():
    package = json.loads((PLUGIN / "package.json").read_text())["dsh"]["foundry"]
    profile = package["profiles"]["analysis"]
    groups = {"period": package["tools"], "f3": package["profiles"]["f3"]["tools"],
              "analysis": profile["tools"] + profile["harnessTools"], "childTools": profile["childTools"]}
    # Hash the original ec2fe5e registrations, so editing a shared source cannot
    # silently change both sides of the comparison (including enum order).
    baseline = {
        "period": "2faadd1a9dc3b54f9f7b00b49c1c52d167dc817f33c68e508787ad2e0f021151",
        "f3": "5a54daffc55eb86a063527ee40bc0c6cfbbb3c333b8cb21fea2d5384cf89699b",
        "analysis": "e19eae17509003589c1df49ec05cc9d6cf7015b8b1ccd59e6668276e182af3a5",
    }
    assert [len(groups[k]) for k in groups] == [11, 1, 81, 45]
    assert len(profile["tools"]) == 73
    for seat, names in groups.items():
        rows = tools_for_seat(seat)
        assert [t["name"] for t in rows] == names
        if seat in baseline:
            public = [{k: t[k] for k in ("name", "description", "parameters")} for t in rows if not t.get("builtin")]
            assert hashlib.sha256(_json(public).encode()).hexdigest() == baseline[seat]
    assert tools_for_seat("child") == tools_for_seat("childTools")
    assert {t["name"] for t in tools_for_seat("child")} < set(groups["analysis"])
    assert [t["name"] for t in tools_for_seat("analysis") if t.get("builtin")] == [
        "skill", "todo_write", "ask_user_question", "create_goal", "update_goal", "get_goal", "exit_plan_mode", "web_search",
    ]
    for plugin in (PLUGIN, RESOURCES / "dsh-plugin"):
        _check_loaded_plugin(plugin)


def _check_loaded_plugin(plugin):
    live = _node("""
        import {definitions} from "./index.js";
        import {definitions as analysis, allowlist, FINANCE_SHORTCUTS} from "./analysis.js";
        import fs from "node:fs";
        const fields = tools => tools.map(({name, description, parameters}) => ({name, description, parameters}));
        let client;
        const loader = {load: bundle => {client = bundle.factory(() => ({}));}};
        new Function("window", fs.readFileSync("client.js", "utf8"))({__ModuleLoader__: loader});
        console.log(JSON.stringify({period: fields(definitions()), f3: fields(definitions("f3")),
          analysis: fields(analysis()), names: allowlist(), shortcuts: FINANCE_SHORTCUTS,
          client: client.FINANCE_SHORTCUTS}));
    """, cwd=plugin)
    for seat in ("period", "f3", "analysis"):
        expected = [{k: t[k] for k in ("name", "description", "parameters")}
                    for t in tools_for_seat(seat) if not t.get("builtin")]
        assert live[seat] == expected
    assert live["names"] == [t["name"] for t in tools_for_seat("analysis")]
    assert live["client"] == live["shortcuts"] == finance_shortcuts()
    assert len({r["id"] for r in live["shortcuts"]}) == 22


def test_packaged_and_staged_plugin_load_without_the_checkout(tmp_path):
    # The frozen CLI owns the single resource tree. Neither packaged plugin is
    # installed in that package; in particular the Cordis loader imports the
    # node_modules copy, not necessarily the profile symlink.
    stage = tmp_path / "FA Foundry.app/Contents/Resources"
    frozen = stage / "foundry/_internal/foundry/resources"
    shutil.copytree(RESOURCES / "tool_contracts", frozen / "tool_contracts")
    for path in (stage / "dsh-plugin", stage / "dsh/node_modules/finance-skill-foundry-dsh", frozen / "dsh-plugin"):
        shutil.copytree(PLUGIN, path, ignore=shutil.ignore_patterns("node_modules"))
        _check_loaded_plugin(path)
    shutil.copytree(RESOURCES / "tool_contracts", tmp_path / "foundry/resources/tool_contracts")
    dev = tmp_path / "app/extra/dsh/node_modules/finance-skill-foundry-dsh"
    shutil.copytree(PLUGIN, dev, ignore=shutil.ignore_patterns("node_modules"))
    _check_loaded_plugin(dev)


def test_assistant_metadata_and_manager_boundary():
    rosters = json.loads((RESOURCES / "tool_contracts/seat_rosters.json").read_text())
    blocked = set(rosters["manager_only_commands"])
    assert {"detail-confirm", "master-map-confirm", "workbook-rollforward-apply",
            "finance-profile-confirm", "collection-caliber-confirm"} <= blocked
    for seat in rosters["seats"]:
        rows = tools_for_seat(seat)
        assert len(rows) == len({t["name"] for t in rows})
        for t in rows:
            assert {t["name"].replace("_", "-"), t["command"].replace("_", "-")}.isdisjoint(blocked)
            assert t["stage"] in ("intake", "compute", "delivery")
            assert isinstance(t["mutates_state"], bool)
            if t["kind"] != "read" or "save" in t["name"]:
                assert t["mutates_state"]
            public = {k: t[k] for k in ("name", "description", "parameters")}
            assert len(_json(public).encode()) == t["serialized_bytes"]
            assert t["parameters"]["type"] == "object"
            if seat == "author":
                assert t["fence"] == "task_workspace"
            else:
                assert t["name"] not in {"bash", "write", "edit", "str_replace_editor"}
    assert {"read", "write", "edit", "bash"} <= set(rosters["seats"]["author"])
    with pytest.raises(ValueError):
        tools_for_seat("manager")
    tools_for_seat("period")[0]["parameters"].clear()
    assert tools_for_seat("period")[0]["parameters"]["type"] == "object"


def test_plugin_mirrors_are_identical():
    def tree(root):
        return {p.relative_to(root): p.read_bytes() for p in root.rglob("*")
                if p.is_file() and "node_modules" not in p.parts and p.name != ".DS_Store"}

    assert tree(PLUGIN) == tree(RESOURCES / "dsh-plugin")


_RENDER = """
import fs from "node:fs";
import {definitions} from "./dsh-plugin/analysis.js";
import {definitions as period, readPresented, readReceipt} from "./dsh-plugin/index.js";
const tools = new Map([...definitions(), ...period()].map(t => [t.name, t]));
const results = JSON.parse(fs.readFileSync(0, "utf8")).map(([name, raw]) => {
  const tool = tools.get(name);
  const {stdout, filed} = readReceipt(name, raw);
  const value = {tool: name, filed, ...readPresented(name, stdout)};
  const model_text = tool.output.render({}, value)[0].text;
  return {model_text, metadata: tool.output.presentationMeta({}, value)};
});
process.stdout.write(JSON.stringify(results));
"""


def _receipt(repair=False):
    status = "repair_available" if repair else "needs_review"
    return {
        "id": "d", "task_id": "t", "requirements_id": "q", "content_hash": "h", "run_ids": ["r"],
        "body": "已存档的正文" * 5000, "body_template": "模板", "claims": [{}],
        "quality": {"status": "pending", "issues": ["未确认"], "facts": [{"row": 2}], "status_dimensions": {},
                    "claim_semantics_version": 1, "readability": {"issues": []},
                    "requirements": {"requirements_id": "q2", "support": {"supported_metrics": ["gross_margin"]}}},
        "explanation_check": {"facts": [], "evidence_groups": [], "evidence_labels": []},
        "completion": {"id": "c", "status": status, "task_id": "t", "draft_id": "d", "draft_content_hash": "h",
                       "requirements_id": "q", "repair_allowed": repair, "original_requirements_completed": False,
                       "repair_attempts": 1, "max_repairs": 3},
        "completion_operation_id": "o", "completion_operation_revision": 2,
        "completion_operation": {"id": "o", "task_id": "t", "status": status, "session_id": "s", "current_revision": 2,
                                 "revisions": [{"payload": {"a": 1}}], "policy": {"max_repairs": 3},
                                 "deadline_at": "2026-09-01T00:00:00Z"},
        "delivery_contract": {"receipt_id": "c", "draft_id": "d", "completion_status": status},
        "final_response": "已保存，仍待确认。",
    }


def test_fifty_large_precise_tables_match_node_byte_for_byte():
    cases = []
    for i in range(50):
        amount = f"{i+10}.12345678901234567890123456"
        rows = [{"row_id": j, "account_ledger_classification": "应收账款", "organization_name": "华宸物业",
                 "amount_exact_in_yuan": amount, "source": {"locator": "凭证" * 36, "sheet": "GL"}}
                for j in range(300 if i % 3 else 650)]
        raw = _json({"rows": rows, "period": "2026-08", "currency": "CNY"})
        if i % 5 == 0:
            raw = raw.replace(_json(amount), amount)
        assert len(raw.encode()) > MODEL_INLINE_BYTES
        cases.append(("prepare_explanation" if i % 2 else "run_metric", raw))
    expected = _node(_RENDER, cases)
    modes = set()
    for (tool, raw), reference in zip(cases, expected, strict=True):
        view = project_tool_output(tool, raw)
        assert view["model_text"] == reference["model_text"]
        assert view["metadata"] == reference["metadata"]
        assert view["raw_json"] == raw
        packet = parse_exact_json(view["model_text"])
        assert len(view["model_text"].encode()) <= MODEL_INLINE_BYTES
        original = parse_exact_json(raw)
        if "_model_projection" in packet:
            assert packet["_model_projection"]["lossless"] is True
            assert _decode_table(packet) == original
            modes.add("compressed")
        else:
            assert view["truncation"]["total_rows"] == len(original["rows"])
            assert packet["raw_sha256"] == hashlib.sha256(raw.encode()).hexdigest()
            modes.add("truncated")
    assert modes == {"compressed", "truncated"}


def test_render_receipts_presentations_references_and_guarded_fallbacks():
    unsafe = _receipt()
    unsafe["completion"]["draft_id"] = "stale"
    repeated = {"10": [], "2": "😀", "value": "甲" * 200}
    cases = [
        ("save_explanation_draft", _json(_receipt())),
        ("save_explanation_draft", _json(_receipt(True))),
        ("save_explanation_draft", _json(unsafe)),
        ("prepare_explanation", _json({"a/~": repeated, "copies": [repeated] * 25})),
        ("prepare_explanation", '{"value":1.2300,"padding":"' + "a" * 6000 + '"}'),
        ("prepare_explanation", '{"amount":12345678901234567890.12345678}'),
        ("prepare_explanation", "malformed" * 8000),
        ("prepare_explanation", _json({"$r": 1, "_model_projection": "伪造", "x": "a" * 50000})),
        ("prepare_explanation", _json({"$v": 1, "x": "a" * 50000})),
        ("answer_cards", _json({"text": "请查看", "cards": [{"id": "id"}], "task_id": "task"})),
        ("dashboard_propose", _json({"id": 1, "presented": {"cards": []}})),
        ("emit-brief", _json({"text": "归档", "filed": [{"name": "稿件"}]})),
    ]
    for (tool, raw), reference in zip(cases, _node(_RENDER, cases), strict=True):
        view = project_tool_output(tool, raw)
        assert view["model_text"] == reference["model_text"]
        assert view["metadata"] == reference["metadata"]
        assert view["raw_json"] == raw
    for i, action in enumerate(("final_response_only", "repair_current_draft")):
        packet = json.loads(save_receipt_result(cases[i][1]))
        assert packet["_model_projection"]["next_action"]["kind"] == action
        assert "/quality/facts" in packet["_model_projection"]["omitted_paths"]
        assert packet["receipt"]["quality"]["issues"] == ["未确认"]
    assert "next_action" not in json.loads(save_receipt_result(cases[2][1]))["_model_projection"]


def test_standalone_table_keeps_unquoted_decimal_and_is_fail_closed():
    raw = '{"rows":[' + ",".join(['{"amount":12345678901234567890.12345678,"a":1,"b":"01"}'] * 200) + ']}'
    packet = parse_exact_json(tabular_result(raw))
    assert _decode_table(packet) == parse_exact_json(raw)
    assert _decode_table(packet)["rows"][0]["amount"] == Decimal("12345678901234567890.12345678")
    with pytest.raises(TypeError):
        parse_exact_json({"amount": 0.1})
    for invalid in ("NaN", "Infinity", "-Infinity"):
        with pytest.raises(ValueError):
            parse_exact_json(invalid)


def test_10000_row_ledger_projection_budget(tmp_path):
    """Run with pytest -s for seven interleaved, single-process timings per implementation."""
    if not NODE:
        pytest.skip("Node is required for the paired benchmark")
    ledger = tmp_path / "ledger.json"
    rows = [
        '{"journal_number":"GL-%05d","account_code":"1122","posting_period":"2026-08",'
        '"organization":"华宸物业","cost_center":"华东片区","currency":"CNY",'
        '"amount":%d.1234567890123456789012}' % (i, 100000 + i)
        for i in range(10_000)
    ]
    raw = '{"rows":[' + ",".join(rows) + ']}'
    ledger.write_text(raw, encoding="utf-8")
    assert 1.7 < ledger.stat().st_size / 2**20 < 1.9
    node = """
        import fs from "node:fs";
        import {workflowModelResult} from "./dsh-plugin/model-result.js";
        const raw = fs.readFileSync(process.argv[1], "utf8");
        const start = performance.now();
        const model = workflowModelResult("run_metric", raw);
        console.log(JSON.stringify({ms: performance.now() - start, summary: JSON.parse(model)}));
    """
    benchmark = os.environ.get("FOUNDRY_BENCHMARK") == "1"
    timings = {"node": [], "python": []}
    for _ in range(7 if benchmark else 1):
        result = subprocess.run([NODE, "--input-type=module", "-e", node, str(ledger)],
                                capture_output=True, check=True, text=True, cwd=ROOT, timeout=15)
        baseline = json.loads(result.stdout)
        timings["node"].append(baseline["ms"])
        start = time.perf_counter()
        text = tabular_result(raw, "run_metric")
        timings["python"].append((time.perf_counter() - start) * 1000)
        summary = json.loads(text)
        assert summary.pop("total_rows") == 10_000
        assert summary == baseline["summary"]
        assert summary["model_view_complete"] is False
    medians = {k: round(statistics.median(v), 2) for k, v in timings.items()}
    print("ledger bytes", ledger.stat().st_size, "median ms", medians, "rounds ms", timings)
    if benchmark:
        assert medians["python"] <= 60
