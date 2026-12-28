"""Versioned Foundry tool schemas shared with the DSH adapters.

The byte count is UTF-8 JSON.stringify({name, description, parameters}), excluding
dispatch metadata. A roster grants no filesystem or manager permissions. In
particular the author dispatcher must enforce the returned task_workspace fence.
"""

from __future__ import annotations

import json
from copy import deepcopy
from functools import cache
from importlib.resources import files
from typing import Any


def _resource(name: str) -> dict:
    path = files("foundry").joinpath("resources", "tool_contracts", name + ".json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["schema_version"] != 1:
        raise ValueError(f"unsupported Foundry contract version: {path}")
    return data


@cache
def _catalog() -> dict[str, list[dict[str, Any]]]:
    rosters = _resource("seat_rosters")
    analysis = _resource("analysis_tools")
    period = _resource("period_tools")["tools"]
    schemas = {}
    for group in (period, analysis["tools"], _resource("finance_tools")["tools"],
                  analysis["builtins"], analysis["author_tools"]):
        if schemas.keys() & group.keys():
            raise ValueError("duplicate Foundry tool")
        schemas.update(group)
    seats, metadata = rosters["seats"], rosters["tools"]
    if _resource("f3_tools")["tools"] != {
        name: {"$ref": f"period_tools.json#/tools/{name}"} for name in seats["f3"] if name in period
    } or not set(seats["f3"]) <= set(period):
        raise ValueError("invalid f3 tool reference")
    if not set(seats["childTools"]) <= set(seats["analysis"]):
        raise ValueError("child tools must be a subset of analysis")
    if schemas.keys() != metadata.keys() or schemas.keys() != set().union(*seats.values()):
        raise ValueError("incomplete Foundry tool catalog")
    denied = set(rosters["manager_only_commands"])
    for name, spec in schemas.items():
        info = metadata[name]
        if denied.intersection((name.replace("_", "-"), info["command"].replace("_", "-"))):
            raise ValueError(f"manager command in assistant roster: {name}")
        public = {"name": name, **spec}
        size = len(json.dumps(public, separators=(",", ":"), ensure_ascii=False).encode())
        if (size != info["serialized_bytes"] or info["stage"] not in ("intake", "compute", "delivery")
                or not isinstance(info["mutates_state"], bool)
                or (info["kind"] != "read" and not info["mutates_state"])):
            raise ValueError(f"invalid Foundry tool metadata: {name}")
        schemas[name] = {**public, **info}

    catalog = {}
    for seat, names in seats.items():
        if not names or len(set(names)) != len(names):
            raise ValueError(f"invalid Foundry roster: {seat}")
        fence = rosters["fences"].get(seat)
        if seat == "author" and fence != "task_workspace":
            raise ValueError("author tools require the task workspace")
        catalog[seat] = [dict(schemas[name], **({"fence": fence} if fence else {})) for name in names]
    return catalog


def tools_for_seat(seat: str) -> list[dict[str, Any]]:
    """Return independent ordered schema and dispatch records. Unknown seats fail closed."""
    if seat == "child":
        seat = "childTools"
    if seat not in _catalog():
        raise ValueError(f"unknown Foundry seat: {seat}")
    return deepcopy(_catalog()[seat])


def finance_shortcuts() -> list[dict[str, Any]]:
    """Return the slash menu in display order."""
    return _resource("shortcuts")["shortcuts"]


def _decode_table(packet: dict) -> Any:
    """Independent decoder for verifying the v2 wire protocol on actual outputs."""
    def decode(value):
        if isinstance(value, list):
            return [decode(v) for v in value]
        if not isinstance(value, dict):
            return value
        if set(value) == {"$v"}:
            return decode(packet["values"][value["$v"]])
        if set(value) == {"$r"}:
            index, fields = value["$r"]
            return dict(zip(packet["columns"][index], map(decode, fields), strict=True))
        return {k: decode(v) for k, v in value.items()}

    return decode(packet["result"])


def _sample_outputs(var):
    """Exercise all assistant finance reads and a fresh save via the production CLI."""
    from contextlib import redirect_stderr, redirect_stdout
    from io import StringIO

    from foundry.billing_detail import BillingDetailStore
    from foundry.cli import main
    from foundry.finance_files import FinanceFiles
    from foundry.sample_reference import COMPANY, MONTH_CLOSE, Reference
    from foundry.sample_task import create_reference_task
    from foundry.task import TaskStore

    task = TaskStore(var).get(create_reference_task(var)["id"])
    ref = Reference(task)
    draft = ref.analysis.state()["drafts"][0]
    context = ref.manager.list_finance_context()["contexts"][0]["id"]
    workbook = ref.dataset(MONTH_CLOSE)["id"]
    sheet = "01·核心指标看板"
    binding = FinanceFiles(task).bind({
        "dataset_id": workbook, "source": {"kind": "range", "sheet": sheet, "range": "A4:C19"},
        "fields": [{"name": "指标", "policy": "text"}, {"name": "本月", "policy": "amount"},
                   {"name": "本年累计", "policy": "amount"}],
    })
    cell = draft["evidence_recipes"][0]["claim"]
    spec = {
        "finance_profile_status": {"context_id": context},
        "finance_adjustment_list": {"context_id": context},
        "workbook_inspect": {"dataset_id": workbook},
        "workbook_read": {"binding_id": binding["id"]},
        "workbook_range_preview": {"dataset_id": workbook, "sheet": sheet, "range": "A4:C19"},
        "structure_proposal_list": {"dataset_id": workbook},
        "open_source_locator": cell,
        "drilldown_fact": cell,
        "prepare_explanation": {"run_ids": draft["run_ids"]},
        "validate_explanation": {"draft_id": draft["id"]},
        "answer_cards": {"cards": [{"kind": "figure", "title": "综合毛利率", "run_id": cell["run_id"],
                                    "select": {"match": {"entity": COMPANY, "metric_key": "gross_margin",
                                                         "scenario": "本期"}, "column": "value"}}]},
        "save_explanation_draft": {
            **{k: draft[k] for k in ("title", "body", "run_ids", "evidence_recipes", "requirements_id")},
            "parent_id": draft["id"],
        },
    }
    finance = _resource("finance_tools")["tools"]
    for tool in tools_for_seat("analysis"):
        name = tool["name"]
        if name not in finance or (tool["kind"] != "read" and name not in spec and name != "dashboard_repair_read"):
            continue
        args = ["--var", str(var), "--task", task.id, "--actor", "assistant", tool["command"]]
        if name == "collection_run_read":
            args += ["--run", BillingDetailStore(task).runs()[0]["id"]]
        elif "spec" in tool["parameters"]["properties"] or name == "dashboard_read":
            args += ["--spec", json.dumps(spec.get(name, {}), ensure_ascii=False)]
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(args)
        if code:
            # August has no manager-authorized failed carry. This refusal is
            # part of the live query contract and must not be counted as a read.
            if name == "dashboard_repair_read" and code == 3 and "先由经理发起看板带入" in errors.getvalue():
                yield name, errors.getvalue()
                continue
            raise ValueError(f"{name} failed on the reference task: {errors.getvalue()}")
        yield name, output.getvalue()


def verify_sample_outputs() -> dict:
    """Build the August example in isolation. Never write to a user's task."""
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from foundry.model_result import MODEL_INLINE_BYTES, parse_exact_json, project_tool_output, tabular_result

    checked, packed, spills, refused = [], [], [], []
    with TemporaryDirectory(prefix="foundry-contracts-") as work:
        for name, raw in _sample_outputs(Path(work) / "var"):
            view = project_tool_output(name, raw)
            if name == "dashboard_repair_read" and "先由经理发起看板带入" in raw:
                if view["model_text"] != raw:
                    raise ValueError("manager refusal lost")
                refused.append(name)
                continue
            original = parse_exact_json(raw)
            if view["raw_json"] != raw or len(view["model_text"].encode()) > MODEL_INLINE_BYTES:
                raise ValueError(f"invalid model or audit output: {name}")
            if name == "save_explanation_draft" and not original.get("id"):
                raise ValueError("no draft was saved")
            packet = parse_exact_json(tabular_result(raw, name))
            if packet.get("_model_projection", {}).get("lossless"):
                if _decode_table(packet) != original:
                    raise ValueError(f"non-lossless dictionary: {name}")
                packed.append(name)
            elif packet.get("model_view_complete") is False:
                spills.append(name)
            else:
                raise ValueError(f"missing table or truncation summary: {name}")
            checked.append(name)
    if "save_explanation_draft" not in checked or not packed:
        raise ValueError("incomplete sample verification")
    return {"sample": "华宸物业 2026-08", "tools": checked, "lossless_tables": len(packed), "over_budget": spills,
            "expected_refusals": refused}


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-sample-outputs", action="store_true", required=True)
    parser.parse_args()
    print(json.dumps(verify_sample_outputs(), ensure_ascii=False))
