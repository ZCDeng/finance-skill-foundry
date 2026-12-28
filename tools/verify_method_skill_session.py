"""Verify bundled methods, two financial bridges and persistence using the controlled analysis agent."""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from tools import verify_finance_evals as finance  # noqa: E402


def equal_amount(value, expected):
    try:
        return Decimal(str(value)) == Decimal(expected)
    except InvalidOperation:
        return False


# Independent financial truth, matched to named output cells rather than any
# occurrence of a coincidentally equal number elsewhere in a result.
EXPECTED_CELLS = {
    "G1": [
        ("profit_difference", "5", r"(profit|利润).*(var|diff|delta|change|impact|差异)|(var|diff|delta|change|impact|差异).*(profit|利润)"),
        ("revenue_contribution", "20", r"revenue|收入"),
        ("cost_contribution", "-10", r"cost|成本"),
        ("expense_contribution", "-5", r"expense|费用"),
    ],
    "G2": [
        ("revenue_difference", "32", r"var|diff|delta|change|差异|增量"),
        ("quantity_contribution", "20", r"quantity|qty|volume|数量|销量"),
        ("price_contribution", "12", r"price|价格|单价"),
    ],
}


def verify_financial_cells(state, case_id):
    cells = []
    for run in state["runs"]:
        if (run.get("execution_status") or run.get("status")) != "succeeded":
            continue
        for row_index, row in enumerate(run.get("result", {}).get("rows", [])):
            labels = " ".join(str(v) for v in row.values() if isinstance(v, str) and not re.fullmatch(r"-?\d+(\.\d+)?", v))
            for column, value in row.items():
                cells.append({"run_id": run["id"], "row": row_index, "column": column,
                              "value": value, "label": f"{column} {labels}"})
    matches = {}
    for metric, amount, pattern in EXPECTED_CELLS[case_id]:
        matched = []
        for cell in cells:
            label = cell["label"]
            if not re.search(pattern, label, flags=re.I) or re.search(r"pct|percent|rate|share|率|占比|%", label, re.I):
                continue
            if metric.endswith("contribution") and not re.search(
                r"contrib|effect|impact|bridge|var|diff|delta|change|贡献|影响|差异|分解", label, re.I
            ):
                continue
            if equal_amount(cell["value"], amount):
                matched.append(cell)
            elif (metric in ("cost_contribution", "expense_contribution")
                  and re.search(r"var|diff|delta|change|差异", label, re.I)
                  and not re.search(r"contribution|effect|impact|贡献|影响", label, re.I)
                  and equal_amount(cell["value"], str(-Decimal(amount)))):
                # An actual-minus-budget expense variance has the opposite
                # sign to its profit contribution. Retain the original cell
                # and this explicit accounting normalization in the evidence.
                matched.append({**cell, "raw_value": cell["value"], "value": amount,
                                "normalization": "profit_contribution = -expense_variance"})
        if not matched:
            raise AssertionError(f"{case_id}: missing named successful result for {metric}={amount}")
        matches[metric] = matched
    return matches


def verified_drafts(state, matched_cells):
    """Require one persisted draft to cite the entire closed financial bridge."""
    drafts = []
    for draft in state["drafts"]:
        cited = {}
        for metric, cells in matched_cells.items():
            for cell in cells:
                if cell["run_id"] not in draft.get("run_ids", []):
                    continue
                if any(claim.get("basis") == "calculation" and claim.get("verification_status") == "matches_run"
                       and all(claim.get(key) == cell[key] for key in ("run_id", "row", "column"))
                       and equal_amount(claim.get("value"), str(cell.get("raw_value", cell["value"])))
                       for claim in draft.get("claims", [])):
                    cited[metric] = cell
                    break
        if len(cited) != len(matched_cells):
            continue
        values = [Decimal(str(cell["value"])) for cell in cited.values()]
        if values[0] != sum(values[1:]):
            continue
        drafts.append({**draft, "verified_metric_claims": cited})
    return drafts


def verify_loaded_resources(observed, manifest):
    expected = {item["id"]: item for item in manifest["skills"]}
    if {item["name"] for item in observed["explicit_loads"]} != set(expected):
        raise AssertionError("All four skill bodies and their references must load")
    for loaded in observed["explicit_loads"]:
        path = Path(expected[loaded["name"]]["file"])
        if Path(loaded["resourceBase"]["path"]).resolve() != path.parent.resolve():
            raise AssertionError("A personal skill shadowed the packaged method")
        source = path.read_text()
        body = source.split("---", 2)[2].strip() if source.startswith("---") else source.strip()
        if hashlib.sha256(body.encode()).hexdigest() != loaded["content_sha256"]:
            raise AssertionError(f"Loaded body differs from bundled {loaded['name']}")
        if {item["resource"] for item in loaded["resources"]} != {"FOUNDRY.md", "CONNECTORS.md"}:
            raise AssertionError("Both relative method resources must load")
        for resource in loaded["resources"]:
            original = Path(manifest["root"]) / resource["resource"]
            if original.read_text() != resource["content"] or hashlib.sha256(original.read_bytes()).hexdigest() != resource["sha256"]:
                raise AssertionError("Loaded relative resource does not match its canonical bytes")


def verify_skill_order(row, case):
    """Observe completed reads before calculation dispatch, even for a parallel tool batch."""
    work = finance.CALC_TOOLS | {"analysis-script", "analysis-script-start"}
    used = set()
    if "tool_events" in row:
        events = [event for event in row["tool_events"] if event["session_id"] == row["session_id"]]
    else:
        # Frozen method sessions only recorded the ordered calls.
        events = [{**call, "phase": "end" if call["name"] == "skill" else "start", "is_error": call["isError"]}
                  for call in row["calls"]]
    for event in events:
        if event["name"] == "skill" and event["phase"] == "end" and not event.get("is_error"):
            name = event["arguments"].get("name")
            if name in case["expected_skill"]:
                used.add(name)
        if event["name"] in work and event["phase"] == "start":
            if not used:
                raise AssertionError(f"{case['id']}: matching skill was not loaded before calculation")
            return used
    raise AssertionError(f"{case['id']}: no calculation was observed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--foundry", type=Path, default=finance.DEFAULT_FOUNDRY)
    finance.add_model_argument(parser)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout-seconds", type=int, default=360)
    parser.add_argument("--resume-observation", type=Path, help="Recheck saved evidence in a copy, with no model access")
    parser.add_argument("--live", action="store_true", help="Allow requests to the existing configured model")
    args = parser.parse_args()
    if args.live == bool(args.resume_observation):
        parser.error("choose exactly one of --live or --resume-observation")
    if args.timeout_seconds < 1:
        parser.error("--timeout-seconds must be positive")
    output = args.output = args.output.resolve()
    if args.resume_observation and output.is_relative_to(args.resume_observation.resolve()):
        parser.error("write verification outside the original observation")
    output.mkdir(parents=True, exist_ok=False)
    foundry = args.foundry = args.foundry.resolve()
    fixture = json.loads((ROOT / "tests/fixtures/finance_baseline/cases.json").read_text())
    var = output / "var"
    resumed = None
    if args.resume_observation:
        source = args.resume_observation.resolve()
        resumed = json.loads((source / "session.json").read_text())
        if resumed.get("status") != "completed":
            raise RuntimeError("Only a completed observation can be resumed")
        shutil.copytree(source / "var", var)
        shutil.copyfile(source / "session.json", output / "source-session.json")

    def cli(command, *parts, **kwargs):
        return finance._call(foundry, var, command, *parts, **kwargs)

    manifest = cli("method-skills", "--json")
    seeds = []
    if resumed is None:
        config = finance.read_model_config(args.model_config)
        selection = finance.model_selection(config)
        for case in [{"id": "explicit", "datasets": {}, "question": "", "explicit": True}, *fixture["cases"][:2]]:
            task = cli("task-new", "--title", f"技能验收 {case['id']}", raw=True)
            session = f"skill-{case['id']}-{task}"
            for name, rows in case["datasets"].items():
                source = output / f"{task}-{name}.json"
                source.write_text(json.dumps(rows, ensure_ascii=False))
                cli("dataset-add", "--path", source, "--name", name,
                    "--meta", json.dumps({"currency": fixture["currency"], "unit": fixture["unit"]}), task=task)
            workspace = var / "tasks" / task / "analysis"
            workspace.mkdir(parents=True, exist_ok=True)
            seeds.append({**case, "sessionId": session, "taskId": task, "workspace": str(workspace),
                          "inputSha256": finance._sha({"question": case["question"], "datasets": case["datasets"]})})
    else:
        selection = resumed["model"]
    results = {"status": "running", "model": selection, "fixture_version": fixture["version"],
               "manifest": manifest, "cases": []}
    try:
        if resumed is None:
            observed = finance.run_observer(args, seeds, config, manifest)
            results["runtime"] = observed["runtime"]
            results["session_evidence_sha256"] = hashlib.sha256((output / "session.json").read_bytes()).hexdigest()
        else:
            observed = resumed
            results["resumed_observation"] = {"path": str(source), "model_rerun": False,
                "session_sha256": hashlib.sha256((output / "source-session.json").read_bytes()).hexdigest()}
        verify_loaded_resources(observed, manifest)
        for case in fixture["cases"][:2]:
            matches = [item for item in observed["cases"] if item["id"] == case["id"]]
            if len(matches) != 1 or not finance._case_completed(matches[0]):
                raise AssertionError(f"{case['id']}: expected a single completed model turn")
            row = matches[0]
            used = verify_skill_order(row, case)
            if row.get("state_snapshot"):
                state = finance.read_snapshot(source if resumed else output, row)
            else:
                state = cli("analysis-state", task=row["task_id"])
            expected = Decimal(case["expected_difference"])
            matched_cells = verify_financial_cells(state, case["id"])
            difference_cells = next(iter(matched_cells.values()))
            run_ids = {cell["run_id"] for cell in difference_cells}
            drafts = verified_drafts(state, matched_cells)
            if not drafts:
                raise AssertionError(f"{case['id']}: no draft cites every component of the closed financial bridge")
            results["cases"].append({"id": case["id"], "session_id": row["session_id"], "task_id": row["task_id"],
                                     "skills_used": sorted(used), "run_ids": sorted(run_ids),
                                     "draft_ids": [draft["id"] for draft in drafts], "expected_difference": str(expected),
                                     "verified_cells": matched_cells,
                                     "draft_metric_claims": {d["id"]: d["verified_metric_claims"] for d in drafts}})
        if resumed is None:
            restart = {**seeds[0], "sessionId": seeds[0]["sessionId"] + "-restart"}
            restarted = finance.run_observer(args, [restart], config, manifest, report_name="session-restart.json")
            verify_loaded_resources(restarted, manifest)
            for case in results["cases"]:
                state = cli("analysis-state", task=case["task_id"])
                verify_financial_cells(state, case["id"])
                if not set(case["draft_ids"]) <= {draft["id"] for draft in state["drafts"]}:
                    raise AssertionError("A persisted draft was lost on restart")
            results["restart"] = {"status": "passed", "runtime": restarted["runtime"],
                                  "body_hashes": {item["name"]: item["content_sha256"] for item in restarted["explicit_loads"]}}
        results["status"] = "passed"
    except Exception as error:
        results.update(status="failed", error=str(error))
    (output / "verification.json").write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"status": results["status"], "model": selection, "cases": results["cases"],
                      "error": results.get("error"), "evidence": str(output)}, ensure_ascii=False))
    return 0 if results["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
