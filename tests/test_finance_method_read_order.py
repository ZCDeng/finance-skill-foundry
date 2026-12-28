"""Method-first instructions and actual SDK reads retain their original ordering."""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from agentscope.message import ToolResultState
from foundry.agent_server.dispatcher import build_tools
from foundry.method_skills import read_method_resource
from foundry.finance_service import FinanceStore
from foundry.task import TaskStore

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("prefix", ["", "foundry/resources/"])
def test_active_variance_route_cannot_substitute_connectors_for_checks(prefix):
    from foundry.host_profile import ANALYSIS_INSTRUCTIONS as preset

    skill = (ROOT / prefix / "method/variance-analysis/SKILL.md").read_text()
    fence = (ROOT / prefix / "method/FOUNDRY.md").read_text()
    assert "FOUNDRY.md 或 CONNECTORS.md" not in preset
    assert "首次计算或缺数据诊断前" in preset
    assert 'resource: "model-checks.md"' in skill.split("## Usage")[0]
    assert "CONNECTORS.md does not replace" in fence
    assert "context" in skill.split("## Usage")[0]
    assert "非空 semantic_fingerprint 本身" in preset
    assert "普通无专业规则需求可以只用完整 bindings 登记" in preset
    assert "任何计算或缺数据诊断之前，先创建或选取" not in preset


def test_all_finance_execution_entrypoints_offer_the_same_preflight():
    from foundry.tool_contracts import tools_for_seat

    names = {"run_metric", "explain_variance", "finance_scenario_run",
             "analysis-run", "analysis-script", "analysis-script-start"}
    schemas = [t for t in tools_for_seat("analysis") if t["name"] in names]
    assert len(schemas) == 6
    for schema in schemas:
        description = schema["description"]
        assert "首次计算或缺数据诊断前" in description, schema["name"]
        assert "model-checks.md" in description, schema["name"]
        assert "原生 skill" in description, schema["name"]
        assert "成功返回" in description, schema["name"]


def _scorer():
    spec = importlib.util.spec_from_file_location(
        "method_order_frozen_scorer", ROOT / "tools/finance_professional_eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def _ordered_calls(store, session, mode, bindings, scope):
    tools = {t.name: t for t in build_tools(var_root=store.task.store.var_root, session_id=session,
                                           seat="analysis", workspace=store.task.root / "analysis")}
    events = []

    async def invoke(tool, *, error=False, **args):
        key = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
        entry = dict(name=tool, session_id=session, arguments=args, arguments_sha256=key,
                     call_id=f"tool-{len(events)}")
        events.append(dict(entry, phase="start", seq=len(events)))
        result = await tools[tool](**args)
        assert result.state == (ToolResultState.ERROR if error else ToolResultState.SUCCESS), result.content
        text = result.content[0].text
        value = text if tool == "skill" or error else json.loads(text)
        content = text.strip() if tool == "skill" else value["content"] if tool == "method-resource" else text
        if tool == "skill":
            assert content == (ROOT / "method" / args["name"] / "SKILL.md").read_text().split("---", 2)[2].strip()
        if tool == "method-resource":
            assert content == (ROOT / "method" / args["resource"]).read_text()
        events.append(dict(entry, phase="end", seq=len(events), is_error=error,
                           content_sha256=hashlib.sha256(content.encode()).hexdigest()))
        return value

    skill = "close" if mode == "wrong_skill" else "variance-analysis"
    await invoke("skill", name=skill)
    await invoke("method-resource", skill=skill, resource="FOUNDRY.md")
    if mode not in ("early_diagnostic", "concurrent_read"):
        await invoke("method-resource", skill=skill,
                     resource="CONNECTORS.md" if mode == "missing_checks" else "model-checks.md")
    context = await invoke("finance_context_save", spec={"bindings": bindings, "scopes": {"sales": scope}})
    dimensions = {"method": "volume_mix_price", "actual_scenario": "actual", "baseline_scenario": "budget"}
    spec = {"context_id": context["id"], "kind": "price_quantity", **dimensions}
    if mode == "early_diagnostic":
        await invoke("explain_variance", spec={**spec, "context_id": "f" * 32}, error=True)
        await invoke("method-resource", skill=skill, resource="model-checks.md")
    await invoke("analysis_requirements_save", spec={
        "context_id": context["id"], "question": "Explain the revenue variance and its three contributions",
        "items": [{"id": "bridge", "metric": "price_quantity", "requires_drilldown": False,
                   "dimensions": dimensions}],
    })
    if mode == "concurrent_read":
        # Let the real worker read the bytes, then hold its return across the
        # calculation. A read start alone cannot satisfy the method preflight.
        started, release = Event(), Event()

        def hold_read(skill_id, resource_name):
            result = read_method_resource(skill_id, resource_name)
            started.set()
            assert release.wait(10)
            return result

        with patch("foundry.method_skills.read_method_resource", hold_read):
            pending = asyncio.create_task(invoke("method-resource", skill=skill, resource="model-checks.md"))
            try:
                assert await asyncio.to_thread(started.wait, 5)
                await invoke("explain_variance", spec=spec)
            finally:
                release.set()
                await pending
    else:
        await invoke("explain_variance", spec=spec)
    calculations = [e for e in events if e["phase"] == "end" and e["name"] == "explain_variance"]
    return dict(mode=mode, session=session, events=events,
                successful_calculations=sum(not e["is_error"] for e in calculations),
                failed_calculations=sum(e["is_error"] for e in calculations))


def test_actual_sdk_method_reads_and_first_calculation_are_not_reordered(tmp_path):
    """The local scripted caller is engineering evidence, not model acceptance."""
    scope = {"ledger": "SDK", "organization": "Method Lab", "period": "2026-10",
             "currency": "CNY", "unit": "元"}
    rows = [{**scope, "product": product, "scenario": scenario,
             "quantity": quantity, "price": price, "quantity_unit": "件"}
            for product, scenario, quantity, price in [
                ("A", "budget", "20", "7"), ("B", "budget", "30", "11"),
                ("A", "actual", "32", "8"), ("B", "actual", "28", "10")]]
    source = tmp_path / "independent-sales.json"
    source.write_text(json.dumps(rows))
    modes = ["ordered", "missing_checks", "early_diagnostic", "wrong_skill", "concurrent_read"]
    sessions = {mode: f"sdk-method-{mode}" for mode in modes}
    evidence = {"cases": []}
    for mode, session in sessions.items():
        store = FinanceStore(TaskStore(tmp_path / "var").create(title=f"Method read ordering: {mode}"))
        dataset = store.analysis.add_dataset(source, name="Method ordering source")
        store.task.record_session(session, role="analysis")
        evidence["cases"].append(asyncio.run(_ordered_calls(store, session, mode, {"sales": dataset["id"]}, scope)))
    skill_body = (ROOT / "method/variance-analysis/SKILL.md").read_text().split("---", 2)[2].strip()
    resources = [{"tool": "skill", "arguments": {"name": "variance-analysis"},
                  "sha256": hashlib.sha256(skill_body.encode()).hexdigest()}]
    resources.extend({"tool": "method-resource",
                      "arguments": {"skill": "variance-analysis", "resource": name},
                      "sha256": hashlib.sha256((ROOT / "method" / name).read_bytes()).hexdigest()}
                     for name in ("FOUNDRY.md", "model-checks.md"))
    scorer = _scorer()
    verdicts = {}
    for row in evidence["cases"]:
        verdict = scorer.skill_first(row["events"], session=row["session"], resources=resources)
        verdicts[row["mode"]] = verdict
        assert verdict["status"] == ("passed" if row["mode"] == "ordered" else "failed"), row
        assert row["successful_calculations"] == 1
        if row["mode"] == "early_diagnostic":
            assert row["failed_calculations"] == 1
            assert verdict["calculation_count"] == 2
    # Observed reads in another actual SDK session cannot authorize this one.
    ordered = evidence["cases"][0]
    assert scorer.skill_first(ordered["events"], session="other-session", resources=resources)["status"] == "failed"
    # A stale expected body cannot substitute for the current successful read.
    stale = json.loads(json.dumps(resources))
    stale[-1]["sha256"] = "0" * 64
    assert scorer.skill_first(ordered["events"], session=ordered["session"], resources=stale)["status"] == "failed"
    (tmp_path / "sdk-public-observations.json").write_text(json.dumps({
        **evidence, "frozen_verdicts": verdicts, "required_resources": resources,
        "original_model_credit": 0, "engineering_only": True,
    }, indent=2, ensure_ascii=False) + "\n")
