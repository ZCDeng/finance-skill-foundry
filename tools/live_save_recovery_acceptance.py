#!/usr/bin/env python3
"""Live app-bound acceptance for completion save recovery.

Creates a synthetic FA Foundry task and drives the frozen AgentScope service
with a deterministic local LLM adapter. The model first calls
save_explanation_draft with an invalid calculation claim, then corrects the claim
in the same user request. Evidence is written as JSON for external review.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "build" / "save-recovery-live.json"
SESSION_ID = "save-recovery-live-runtime"


def default_foundry_bin() -> Path:
    return ROOT / ".venv" / "bin" / "foundry"


def resolve_foundry_bin(raw: str | None) -> Path:
    path = Path(raw).expanduser() if raw else default_foundry_bin()
    if not path.is_file():
        raise SystemExit(f"Foundry executable not found: {path}")
    if not os.access(path, os.X_OK):
        raise SystemExit(f"Foundry path is not executable: {path}")
    return path.resolve()


def sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def runtime_provenance(foundry_bin: Path) -> dict[str, Any]:
    return {"service": "agent-serve", "path": str(foundry_bin), "sha256": sha256_file(foundry_bin)}


sys.path.insert(0, str(ROOT))

from foundry.analysis import AnalysisStore  # noqa: E402
from foundry.finance_service import FinanceStore  # noqa: E402
from foundry.task import TaskStore  # noqa: E402


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")




def foundry_json(foundry_bin: Path, var: Path, task_id: str, command: str, timeout: float = 20) -> dict[str, Any]:
    proc = subprocess.run(
        [str(foundry_bin), "--var", str(var), "--task", task_id, command],
        check=False,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"{command} failed via {foundry_bin} with exit {proc.returncode}: "
            f"{(proc.stderr or proc.stdout).strip()[-4000:]}"
        )
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{command} returned non-JSON output via {foundry_bin}: {proc.stdout[-4000:]}") from exc


def read_analysis_collection(task, kind: str) -> list[dict[str, Any]]:
    root = task.root / "analysis" / kind
    rows: list[dict[str, Any]] = []
    if root.exists():
        for path in root.glob("*.json"):
            rows.append(json.loads(path.read_text(encoding="utf-8")))
    return sorted(rows, key=lambda row: (row.get("seq", 0), row.get("created_at", ""), row.get("id", "")))


def setup_finance_task(var: Path, workspace_root: Path) -> dict[str, Any]:
    task = TaskStore(var).create(title="save recovery live synthetic QA")
    task.record_session(SESSION_ID, role="analysis")
    store = AnalysisStore(task)
    bindings: dict[str, str] = {}
    for scenario, amounts in (("actual", [120, 70, 20]), ("budget", [100, 60, 15])):
        path = workspace_root / f"{scenario}.json"
        path.write_text(json.dumps([
            {"account_code": code, "management_account": account, "amount": amount}
            for code, account, amount in zip(("001", "002", "003"), ("revenue", "cost", "expense"), amounts)
        ], ensure_ascii=False), encoding="utf-8")
        bindings[scenario] = store.add_dataset(path, name=scenario)["id"]
    task.update_session_context(SESSION_ID, snapshot_ids=list(bindings.values()))
    service = FinanceStore(task)
    context = service.save_context({
        "bindings": bindings,
        "scopes": {
            alias: {
                "ledger": "L1",
                "organization": "O1",
                "period": "2026-09",
                "currency": "CNY",
                "unit": "万元",
                "scenario": alias,
            }
            for alias in bindings
        },
    })
    requirement = service.analysis_requirements_save({
        "question": "解释本期利润",
        "context_id": context["id"],
        "items": [{"id": "profit", "metric": "profit", "label": "利润"}],
    })
    run = service.run_metric({"context_id": context["id"]})
    row = 0
    column = "profit"
    good = str(run["result"]["rows"][row][column])
    bad = "999"
    return {"task": task, "context": context, "requirement": requirement, "run": run, "row": row, "column": column, "good": good, "bad": bad}


def run_agent(home: Path, var: Path, task, setup: dict[str, Any], log: Path, foundry_bin: Path) -> dict[str, Any]:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from urllib.request import Request, urlopen

    calls = []
    run_id = setup["run"]["id"]

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            tools = [t["function"]["name"] for t in body.get("tools", [])]
            index = len(calls)
            calls.append({"index": index, "hasSaveTool": "save_explanation_draft" in tools,
                          "toolCount": len(tools), "messageCount": len(body["messages"])})
            delta = {"role": "assistant", "content": "结束"}
            if index < 2 and calls[-1]["hasSaveTool"]:
                value = setup["bad" if index == 0 else "good"]
                spec = {"title": "利润说明", "body": f"利润为 {value} 万元。",
                        "requirements_id": setup["requirement"]["id"], "run_ids": [run_id],
                        "claims": [{"basis": "calculation", "run_id": run_id, "value": value,
                                    "row": setup["row"], "column": setup["column"]}]}
                call_id = ("invalid-claim-call", "corrected-claim-call")[index]
                delta = {"role": "assistant", "tool_calls": [{
                    "index": 0, "id": call_id, "type": "function",
                    "function": {"name": "save_explanation_draft", "arguments": json.dumps({"spec": spec})},
                }]}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for value, reason in [(delta, None), ({}, "tool_calls" if "tool_calls" in delta else "stop")]:
                message = {"model": "fixture", "id": "fixture", "object": "chat.completion.chunk",
                           "created": 1, "choices": [{"index": 0, "delta": value, "finish_reason": reason}]}
                self.wfile.write(("data: " + json.dumps(message) + "\n\n").encode())
            self.wfile.write(b"data: [DONE]\n\n")

    home.mkdir()
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as fixture, log.open("w") as stderr:
        thread = Thread(target=fixture.serve_forever, daemon=True)
        thread.start()
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"}
        process = subprocess.Popen([foundry_bin, "agent-serve", "--var", var], stdout=subprocess.PIPE,
                                   stderr=stderr, env=env, text=True)
        try:
            handshake = json.loads(process.stdout.readline())
            url = f"http://127.0.0.1:{handshake['port']}/api/sessions/{SESSION_ID}/turn"
            config = {"modelId": "fixture", "baseUrl": f"http://127.0.0.1:{fixture.server_port}/v1",
                      "type": "openai_compatible", "authMode": "none", "contextWindow": 131072}
            request = Request(url, data=json.dumps({"text": "核实并保存利润说明。", "model": config}).encode(),
                              headers={"Authorization": "Bearer " + handshake["token"], "Content-Type": "application/json"})
            with urlopen(request, timeout=90) as response:
                events = [json.loads(line[6:]) for line in response if line.startswith(b"data: ")]
        finally:
            process.terminate()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            fixture.shutdown()
            thread.join()
    return {"streams": calls, "events": events}


def collect_evidence(var: Path, task, report: dict[str, Any], setup: dict[str, Any], log: Path, foundry_bin: Path) -> dict[str, Any]:
    op_paths = sorted((task.root / "analysis" / "completion_operations").glob("*.json"))
    operations = [json.loads(path.read_text(encoding="utf-8")) for path in op_paths]
    drafts = read_analysis_collection(task, "drafts")
    completions = read_analysis_collection(task, "completions")
    recoveries_result = foundry_json(foundry_bin, var, task.id, "finance-completion-recoveries")
    recoveries = recoveries_result.get("recoveries")
    if not isinstance(recoveries, list):
        raise RuntimeError("finance-completion-recoveries returned invalid recoveries payload")
    operation = operations[0] if operations else {}
    revisions = operation.get("revisions", [])
    events = report["events"]
    names = {event["index"]: event["name"] for event in events if event["type"] == "tool"}
    results = [event for event in events if event["type"] == "result"
               and names.get(event["index"]) == "save_explanation_draft"]
    no_orphan = {
        "one_operation": len(operations) == 1,
        "two_revisions": len(revisions) == 2,
        "first_rejected_no_draft": bool(revisions) and revisions[0].get("status") == "rejected_validation" and not revisions[0].get("draft_id") and not revisions[0].get("completion_id"),
        "second_settled": len(revisions) > 1 and revisions[1].get("status") == "settled",
        "one_draft": len(drafts) == 1,
        "one_completion": len(completions) == 1,
        "draft_linked_to_second_revision": len(revisions) > 1 and len(drafts) == 1 and revisions[1].get("draft_id") == drafts[0].get("id"),
        "completion_linked_to_second_revision": len(revisions) > 1 and len(completions) == 1 and revisions[1].get("completion_id") == completions[0].get("id"),
        "no_recoveries_after_success": recoveries == [],
    }
    # A matching calculation claim is recoverable, but this synthetic JSON
    # source has no closed workbook evidence. It must not become a final answer.
    no_orphan["corrected_claim_matches_run"] = bool(drafts and drafts[0]["claims"][0]["verification_status"] == "matches_run")
    no_orphan["unclosed_requirement_stays_open"] = bool(completions and completions[0]["status"] == "repair_available")
    no_orphan["no_false_delivery"] = not any(e["type"] in {"error", "delivery"} for e in events)
    accepted = (all(no_orphan.values()) and [r["state"] for r in results] == ["error", "success"]
                and len(report["streams"]) == 3 and events[-1]["type"] == "end")
    return {
        "accepted": accepted,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "scope": "synthetic QA; no user workbook task was opened or modified",
        "fixture_setup": {
            "created_with": "source Python modules",
            "source_root": str(ROOT),
            "note": "Synthetic task/data setup uses source modules; runtime tool execution and recovery projection use foundry_bin.",
        },
        "projection_runtime": {
            "recoveries_command": "finance-completion-recoveries",
            "recoveries_via_foundry_bin": str(foundry_bin),
        },
        "foundry_bin": str(foundry_bin),
        "runtime_provenance": runtime_provenance(foundry_bin),
        "var": str(var),
        "task_id": task.id,
        "task_root": str(task.root),
        "session_id": SESSION_ID,
        "run": {"id": setup["run"]["id"], "row": setup["row"], "column": setup["column"], "expected_good_value": setup["good"], "bad_value": setup["bad"]},
        "operation_id": operation.get("id"),
        "operation_status": operation.get("status"),
        "operation_stop_reason": operation.get("stop_reason"),
        "request_key": operation.get("request_key"),
        "revisions": [
            {
                "revision": row.get("revision"),
                "call_id": row.get("call_id"),
                "status": row.get("status"),
                "draft_id": row.get("draft_id"),
                "completion_id": row.get("completion_id"),
                "error": row.get("error"),
            }
            for row in revisions
        ],
        "rejected_receipt": revisions[0].get("error") if revisions else None,
        "retry": {
            "same_operation": len(revisions) > 1 and revisions[0].get("revision") == 1 and revisions[1].get("revision") == 2 and len(operations) == 1,
            "first_call_id": revisions[0].get("call_id") if revisions else None,
            "second_call_id": revisions[1].get("call_id") if len(revisions) > 1 else None,
        },
        "newdraft": {
            "id": drafts[0].get("id") if drafts else None,
            "completion_status": completions[0].get("status") if completions else None,
            "verification_status": (((drafts[0].get("claims") or [{}])[0]).get("verification_status") if drafts else None),
        },
        "no_orphan": no_orphan,
        "recoveries_after_success": recoveries,
        "tool_results": results,
        "streams": report.get("streams", []),
        "cancels": report.get("cancels", []),
        "log": str(log),
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--foundry-bin",
        help=f"Foundry executable for the AgentScope service to call; defaults to {default_foundry_bin()}",
    )
    parser.add_argument(
        "--output",
        default=str(PUBLIC),
        help=f"Evidence JSON path; defaults to {PUBLIC}",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    foundry_bin = resolve_foundry_bin(args.foundry_bin)
    output = Path(args.output).expanduser()
    output.parent.mkdir(parents=True, exist_ok=True)
    root = output.parent / f"save-recovery-live-run-{time.time_ns()}"
    root.mkdir(parents=True, exist_ok=False)
    var = root / "var"
    home = root / "agent-home"
    data = root / "data"
    data.mkdir()
    setup = setup_finance_task(var, data)
    task = setup["task"]
    log = root / "agent-save-recovery-live.log"
    try:
        report = run_agent(home, var, task, setup, log, foundry_bin)
        evidence = collect_evidence(var, task, report, setup, log, foundry_bin)
    except Exception as exc:
        evidence = {
            "accepted": False,
            "error": str(exc),
            "foundry_bin": str(foundry_bin),
            "runtime_provenance": runtime_provenance(foundry_bin),
            "var": str(var),
            "task_id": getattr(task, "id", None) if "task" in locals() else None,
            "log_tail": log.read_text(encoding="utf-8", errors="replace")[-12000:] if log.exists() else None,
        }
    write_json(output, evidence)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    return 0 if evidence.get("accepted") else 1


if __name__ == "__main__":
    raise SystemExit(main())
