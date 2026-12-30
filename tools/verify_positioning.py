"""Measure the six positioning tasks on isolated practice books. No model without --live."""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "tests/fixtures/positioning/external-report.json"
OFFLINE_LIMIT = 300
FULL_LIMIT = 1800


def measure(operation, *, seconds=OFFLINE_LIMIT):
    start = time.monotonic()
    try:
        if seconds <= 0:
            raise TimeoutError("time budget exhausted")
        result = {"status": "measured", **operation()}
    except FileNotFoundError as exc:
        result = {"status": "missing_input", "reason": str(exc)}
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        result = {"status": "timeout", "reason": str(exc)}
    except Exception as exc:
        result = {"status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:350]}
    elapsed = time.monotonic() - start
    if elapsed > seconds:
        result = {"status": "timeout", "reason": f"Exceeded {seconds:.3f}s budget"}
    return {**result, "elapsed_s": round(elapsed, 3)}


def august(var, *, month_only=False):
    from foundry.sample_reference import MONTH_CLOSE, Reference
    from foundry.sample_task import create_sample_task
    from foundry.task import TaskStore

    ref = Reference(TaskStore(var).get(create_sample_task(var)["id"]))
    if month_only:
        ref.datasets = {MONTH_CLOSE: ref.datasets[MONTH_CLOSE]}
    ref.confirm_structures()
    return ref


def variance(ref):
    from foundry.sample_reference import DETAIL

    store = ref.manager
    tables = ref.tables[DETAIL]
    context = store.save_context({
        "bindings": {"actual": tables["实际长表"], "budget": tables["预算长表"]},
        "scopes": {alias: {"period": "2026-08", "currency": "CNY", "unit": "万元", "scenario": alias}
                   for alias in ("actual", "budget")},
    })
    requirement = store.analysis_requirements_save({
        "question": "华东区域本期实际对预算利润差异，列出收入、成本及费用的贡献并下钻利润行。",
        "context_id": context["id"],
        "scope": {"ledger": "华宸物业经营总账", "organization": "华东区域", "period": "2026-08",
                  "currency": "CNY", "unit": "万元"},
        "items": [{"id": "east_profit", "metric": "profit", "requires_drilldown": True,
                   "dimensions": {"method": "profit_bridge", "scenario_compare": "actual_vs_budget"}}],
    })
    filters = {"organization": "华东区域", "period": "2026-08"}
    run = store.explain_variance({"context_id": context["id"], "actual_filters": filters, "baseline_filters": filters})
    if run["execution_status"] != "succeeded":
        raise ValueError(run.get("error"))
    return run, requirement["id"]


def first_draft(ref, run, requirement_id):
    store = ref.manager
    started = time.monotonic()
    prepared = store.prepare_explanation({"run_ids": [run["id"]]})
    facts = {f["semantics"]["metric"]: f for f in prepared["facts"] if f["column"] == "contribution"}
    lines = {"profit": "华东区域本月利润较预算变动", "revenue": "收入对利润的贡献",
             "cost": "成本对利润的贡献", "expense": "费用对利润的贡献"}
    body, ids = [], []
    for metric, label in lines.items():
        fact = facts[metric]
        check = store.drilldown_fact({"run_id": run["id"], "row": fact["row"], "column": fact["column"]})
        if check["provenance_status"] != "verified" or check["has_more"] or not check["rows"]:
            raise ValueError(f"unverified drilldown for {metric}")
        ids.append(fact["id"])
        body.append(label + " {{fact:%s}}。" % fact["id"])
    body.append("以上为算术拆分，业务原因尚待核实。")
    draft = store.save_explanation_draft({"title": "华东区域预实差异", "body": "\n".join(body),
                                          "run_ids": [run["id"]], "requirements_id": requirement_id, "fact_ids": ids})
    saved = time.monotonic()
    persisted = ref.analysis.get_draft(draft["id"])
    check = persisted["explanation_check"]
    if check["status"] != "pass" or check["coverage"]["missing_required_fact_ids"]:
        raise ValueError([item["code"] for item in check["issues"]])
    receipt = draft["completion"]
    if (persisted["quality"]["status"] != "pass" or receipt["status"] != "complete"
            or not receipt["original_requirements_completed"] or persisted["requirements_id"] != requirement_id):
        raise ValueError(f"unverified receipt: {receipt['status']}, {receipt.get('actions')}")
    cited = {c["fact_id"] for c in persisted["claims"] if c.get("verification_status") == "matches_run"}
    if not set(ids) <= cited:
        raise ValueError("saved claims did not verify all contributions")
    return {"saved": saved, "receipt": receipt["status"], "quality": persisted["quality"]["status"], "prepare_save_s": round(saved - started, 3), "facts": len(ids), "n": 1}


def september(var):
    from foundry.sample_reference import Reference
    from foundry.sample_task import create_next_month_sample
    from foundry.task import TaskStore

    started = time.monotonic()
    ref = Reference(TaskStore(var).get(create_next_month_sample(var)["id"]))
    imported = time.monotonic() - started
    proposal, = ref.manager.structure_proposal_list({})["proposals"]
    matches = proposal["template_matches"]
    applied = [m["sheet"] for m in matches if m["auto_apply"] and m["sheet"] in ref.datasets]
    headline = ref.manager.finance_close_status({})["headline"]
    result = {"n": 1, "import_s": round(imported, 3), "matched": len(matches), "applied": len(applied),
              "remaining": [m["sheet"] for m in matches if m["sheet"] not in applied], "headline": headline}
    if hasattr(ref.manager, "finance_basis_propose"):
        # The legacy practice task above measures reuse only. Time a real Web import
        # separately so neither an existing practice copy nor its sample sign-off counts.
        from foundry.period_result import PeriodResultStore
        from foundry.sample_task import pack_dir, pack_manifest
        from foundry.finance_service import FinanceStore

        periods = PeriodResultStore(var / "web-periods")
        files = [pack_dir() / name for name in pack_manifest()["next_month"]]
        started = time.monotonic()
        window = periods.import_result(files, period="2026-09", as_of="2026-09-30", currency="CNY", unit="万元",
                                       close_status="external_closed", source_system="示例套表", imported_by="评测",
                                       direction="debit_positive")
        service = FinanceStore(periods.tasks.get(window["task_id"]), actor="manager")
        tables = {r["name"]:r["id"] for r in service.analysis.published_datasets()}
        context = service.save_context({"name":"9 月套表比较", "bindings":{"kpi":tables["01·核心指标看板"]},
                  "scopes":{"kpi":{"period":"2026-09","currency":"CNY","unit":"万元"}}})
        labels = {"revenue":"营业收入（万元）","operating_profit":"营业利润（万元）",
                  "ar_end":"应收账款账面余额（万元）","net_profit":"归属于母公司净利润（万元）"}
        values = {k: {"alias":"kpi","match":{"col_A_指标":label},"column":"col_C_本年累计"}
                  for k,label in labels.items()}
        rev = service._save_revision(context, "statement_read",
            {"inputs":{"entities":[{"name":"华宸物业","values":values}]},"question":"9 月财务基数比较"})
        calculation = service.run_revision(rev)
        if calculation["execution_status"] != "succeeded":
            raise ValueError(calculation.get("error"))
        basis = service.finance_basis_propose({"auto":True}, by="示例提案人")
        if (basis["status"] == "proposed" and basis["period"] == "2026-09"
                and set(basis["items"]) == set(labels) and basis["window_id"] == window["id"]
                and basis["snapshot_ids"] and set(basis["snapshot_ids"]) <= set(window["snapshot_ids"]) and applied):
            return {**result, "ready_s": round(time.monotonic() - started, 3), "basis_fields":sorted(labels)}
    return {**result, "status": "unavailable", "reason": "导入结果未提供财务基数可确认的凭据"}


def trace_cards(ref, run, health_var):
    from foundry.dashboard_snapshot import accepted, ranked
    from foundry.dashboards import matching_rows
    from foundry.sample_reference import BOARD_NOTE, COMPANY

    cards = []
    for key in ("revenue", "cost", "expense", "profit"):
        cards.append({"kind": "figure", "title": key, "run_id": run["id"], "state": "accepted",
                      "note": BOARD_NOTE, "select": {"match": {"metric": key}, "column": "contribution"}})
    figures = ref.manager.dashboard_save({"parent_id": None, "cards": cards})
    # The reference registers its own question. Keep it in a separate task so it cannot supersede the draft.
    other = august(health_var, month_only=True)
    health = other.collection_health()
    board = other.dashboard(health)
    cards = list(board["cards"])
    for key in ("collection_rate_current", "collection_rate_total", "gross_margin", "expense_ratio"):
        match = {"entity": COMPANY, "metric_key": key, "scenario": "本期"}
        cards.append({"kind": "figure", "title": key, "run_id": health["id"], "state": "accepted",
                      "note": BOARD_NOTE, "select": {"match": match, "column": "value"}})
    board = other.manager.dashboard_save({"parent_id": board["id"], "cards": cards})
    runs = {run["id"]: (ref.manager, run), health["id"]: (other.manager, health)}
    estimates, traced, missing = 0, [], []
    taken = list(filter(accepted, figures["cards"] + board["cards"]))
    if len(taken) != 13:
        raise ValueError("expected 13 accepted figures and ranks")
    for card in taken:
        manager, source = runs[card["run_id"]]
        if card["kind"] == "rank":
            ranked_rows = ranked(card, source)
            if not all(row["estimate"] for row, _ in ranked_rows):
                raise ValueError("rank contains unexpected non-estimates")
            estimates += len(ranked_rows)
            continue
        select = card["select"]
        (index, row), = matching_rows(source["result"]["rows"], select["match"])
        if row.get("estimate"):
            estimates += 1
            continue
        cell = {"run_id": source["id"], "row": index, "column": select["column"]}
        location = manager.open_source_locator(cell)
        if (location["status"] == "ok" and location["preview"]["available"]
                and location["locator"].get("kind") == "xlsx"
                and re.fullmatch(r".+![A-Z]+[1-9]\d*", location["locator"].get("excel_range", ""))):
            traced.append(location["locator"]["excel_range"])
        else:
            missing.append(card["title"])
    count = len(traced) + len(missing)
    if count != 8 or estimates != 14:
        raise ValueError("incomplete accepted-card population")
    outcome = {"n": count, "traced": len(traced), "locations": traced, "missing": missing,
               "estimates": estimates, "judgments": 0, "published_reports": 0}
    if not hasattr(ref.manager, "finance_basis_propose"):
        return {**outcome, "status":"partial", "reason":"示例无已发布报告，仅测预置认可卡片"}
    from foundry.report_collaboration import WorkingCopy, publication
    drafts = ref.analysis._list("drafts")
    if len(drafts) != 1:
        raise ValueError("expected exactly one evaluated variance draft")
    draft = drafts[0]
    copy = WorkingCopy(ref.analysis, draft["id"], "评测专用模拟经理")
    copy.review(draft["content_hash"], True)
    copy.publish(draft["content_hash"])
    signed = publication(ref.analysis, draft)
    # Include the eight supporting actual/budget amounts added to the evidence
    # appendix, not just the four contribution placeholders in the narrative.
    if (not signed or signed["content_hash"] != draft["content_hash"]
            or set(signed["fact_ids"]) != set(draft["fact_ids"]) or len(set(signed["fact_ids"])) != 12):
        raise ValueError("published facts must match the verified draft and appendix")
    claims = {c["fact_id"]: c for c in signed["claims"] if c.get("verification_status") == "matches_run"}
    cells = []
    for fid in signed["fact_ids"]:
        response = ref.manager.open_source_locator({"fact_id": fid})
        column = claims[fid]["column"]
        if column in ("actual", "baseline"):
            expected = "实际长表" if column == "actual" else "预算长表"
            if response.get("locator", {}).get("sheet") != expected:
                continue
        cell = response.get("locator", {}).get("excel_range", "")
        if (response["status"] == "ok" and response["preview"]["available"]
                and response["locator"]["kind"] == "xlsx" and re.fullmatch(r".+![A-Z]+[1-9]\d*",cell)):
            cells.append(cell)
    return {**outcome, "published_reports":1, "published_facts":len(signed["fact_ids"]),
            "published_traced":len(cells), "published_locations":cells, "simulated_signer":True}


def external_report(ref, pack):
    from foundry.sample_reference import MONTH_CLOSE
    from openpyxl import load_workbook

    fixture = json.loads(REPORT.read_text(encoding="utf-8"))
    paragraphs = fixture["paragraphs"]
    workbook = load_workbook(pack / MONTH_CLOSE, read_only=True, data_only=True)
    try:
        sheet = workbook[fixture["sheet"]]
        for paragraph in paragraphs:
            if sheet[paragraph["cell"]].value != paragraph["expected"]:
                raise ValueError("external report oracle no longer matches the demo workbook")
    finally:
        workbook.close()
    # Only the report itself goes to the product. Cell addresses and correct answers stay here.
    doc = {
        "schema_version": 1, "template_version": "annual-v1",
        "metadata": {"company": "华宸物业", "period": fixture["period"], "unit": fixture["unit"], "currency": "CNY"},
        "content": [{"type": "paragraph", "content": [{"type": "text", "text": p["text"]}]} for p in paragraphs],
    }
    result = ref.manager.report_review({"document": doc})
    return score_report(fixture, result["items"])


def score_report(fixture, items):
    if not items:
        raise ValueError("report review did not extract any numbers")
    checked, errors, detected, pending, false_positives = [], [], [], [], []
    for paragraph in fixture["paragraphs"]:
        value, = re.findall(r"\d+", paragraph["text"])
        cell, expected = paragraph["cell"], paragraph["expected"]
        matches = [item for item in items if item["excerpt"] == paragraph["text"] and Decimal(item["value"]) == int(value)]
        if len(matches) > 1:
            raise ValueError("ambiguous report item")
        item = matches[0] if matches else {}
        status = item.get("status", "not_extracted")
        checked.append({"cell": cell, "status": status})
        if int(value) == expected:
            if status not in {"match", "match_rounded"}:
                false_positives.append(cell)
            continue
        errors.append(cell)
        if status == "needs_review":
            pending.append(cell)
        if (status == "mismatch" and Decimal(item["compared_value"]) == expected
                and any(c.get("sheet") == fixture["sheet"] and c.get("range") == cell and Decimal(c["value"]) == expected
                        for c in item["candidates"])):
            detected.append(cell)
    if len(set(errors)) != 5 or len(checked) != 6:
        raise ValueError("fixture requires five distinct errors and a control")
    return {"n": 5, "detected": len(detected), "confirmed_cells": detected, "pending": pending,
            "control_alerts": false_positives, "items": checked}


ADVANCE = "advance_labelled_current"
ARREARS = "arrears_labelled_current"
PARKING = "bills_without_property"


def billing_oracle(store, expected):
    """Check the finding samples against the exported rows, independently of product SQL."""
    details = {entry["kind"]: entry for entry in store.list()}
    if {f["name"]: f["sha256"] for row in details.values() for f in row["files"]} != expected["sha256"]:
        raise ValueError("billing export differs from the fixed example")

    def records(kind):
        detail = details[kind]
        for f in detail["files"]:
            path = store.root / detail["id"] / f["source_file"]
            with path.open(encoding=f["encoding"], newline="") as stream:
                for line, row in enumerate(csv.DictReader(stream), 2):
                    yield f"{f['name']} 第 {line} 行", row

    master = {row["房产编号"] for _, row in records("property")}
    truth = {code: set() for code in (ADVANCE, ARREARS, PARKING)}
    parking = {}
    for location, row in records("receivable"):
        if row["收费项目"] == "车位管理费" and row["房产编号"] not in master and row["单据状态"] == "正常":
            parking[location] = row["房产编号"]
            truth[PARKING].add(location)
    for location, row in records("receipt"):
        if row["款项性质"] == "当期" and row["收款日期"].startswith("2026-"):
            if row["对应账期"].startswith("2027-"):
                truth[ADVANCE].add(location)
            elif row["对应账期"].startswith("2025-"):
                truth[ARREARS].add(location)
    if len(set(parking.values())) != 4 or not all(truth.values()):
        raise ValueError("missing planted billing problems")
    return truth, parking


def score_billing(result, truth, parking):
    findings = {item["code"]: item for item in result["labels"] + result["quality"]}
    checks = {}
    for code, expected in truth.items():
        item = findings.get(code, {})
        samples = set(item.get("lines", []))
        located = bool(samples) and samples <= expected and item.get("rows") == len(expected)
        if code == PARKING:
            located = located and {parking[line] for line in samples} == set(parking.values())
        checks[code] = {"located": located, "expected": len(expected), "rows": item.get("rows"), "lines": sorted(samples)}
    return {"n": 3, "detected": sum(row["located"] for row in checks.values()), "checks": checks}


def billing(ref, pack):
    from foundry.billing_detail import BillingDetailStore
    from foundry.sample_reference import billing as run_billing

    result = run_billing(ref.task)["result"]
    expected = json.loads((pack / "expected.json").read_text(encoding="utf-8"))["billing"]
    truth, parking = billing_oracle(BillingDetailStore(ref.task, actor="manager"), expected)
    return score_billing(result, truth, parking)


def quality(repo, live_dir, config_path, deadline):
    from tools import verify_finance_evals as evaluation

    suites = {}
    for name, filename, count in (("main", "cases.json", 30), ("holdout", "holdout_cases.json", 8)):
        fixture = evaluation._load_fixture(repo / "tests/fixtures/finance_evals" / filename)
        cases = [case for case in fixture["cases"] if case.get("runnable")]
        if len(cases) != count:
            raise ValueError(f"{name} requires exactly {count} runnable cases")
        suites[name] = cases
    if live_dir is None or not (config_path or os.getenv("FOUNDRY_EVAL_MODEL_CONFIG")):
        reason = "未开启 --live" if config_path or os.getenv("FOUNDRY_EVAL_MODEL_CONFIG") else "未指定真实模型配置"
        return {"status": "unavailable", "reason": reason, "validated": {k: len(v) for k, v in suites.items()}}
    config = evaluation.read_model_config(config_path)
    foundry = evaluation.DEFAULT_FOUNDRY
    result = {"model": evaluation.model_selection(config), "fingerprint": evaluation.model_fingerprint(config),
              "scoring_contract": evaluation.SCORING_CONTRACT_R3}
    for name, cases in suites.items():
        output = live_dir / name
        output.mkdir(parents=True, exist_ok=False)
        var = output / "var"
        seeded = evaluation._seed_cases(foundry, var, output, cases)
        methods = evaluation._call(foundry, var, "method-skills", "--json")
        if not methods.get("exists") or methods.get("missing"):
            raise ValueError("bundled method skills unavailable")
        remaining = int(deadline - time.monotonic())
        if remaining < 1:
            raise TimeoutError("model evaluation exceeded the full budget")
        args = argparse.Namespace(foundry=foundry, output=output, timeout_seconds=420, batch_timeout_seconds=remaining)
        observation = evaluation.run_observer(args, seeded, config, methods)
        evaluation._verify_method_loads(observation, methods)
        scores = evaluation.score_observation(foundry, var, seeded, observation,
                                              state_snapshots=evaluation.read_snapshots(output, observation))
        (output / "verification.json").write_text(json.dumps(scores, ensure_ascii=False), encoding="utf-8")
        if (scores["seen"] != len(cases) or scores["completed"] == 0
                or {case["id"] for case in observation["cases"]} != {case["id"] for case in cases}):
            raise ValueError(f"{name} incomplete observation, see {output}")
        result[name] = {k: scores[k] for k in ("status", "attempted", "passed", "completed", "hard_error_count")}
    result["targets_met"] = (result["main"]["passed"] >= 27 and result["holdout"]["passed"] >= 7
                             and not any(result[part]["hard_error_count"] for part in suites))
    return result


def quality_streak(rounds):
    """W19 uses both suites in each consecutive round, never their pooled score."""
    if len(rounds) < 3:
        return {"status": "incomplete", "rounds": len(rounds)}
    latest = rounds[-3:]
    if any(r.get("status") != "measured" for r in latest):
        return {"status": "incomplete", "rounds": 3}
    for key in ("fingerprint", "scoring_contract"):
        if not latest[0].get(key) or any(r.get(key) != latest[0][key] for r in latest):
            return {"status": "incomparable", "reason": key, "rounds": 3}
    for name, total in (("main", 30), ("holdout", 8)):
        if any(r.get(name, {}).get("attempted") != total for r in latest):
            return {"status": "incomplete", "reason": name, "rounds": 3}
    return {"status": "passed" if all(r["targets_met"] for r in latest) else "failed",
            "rounds": 3, "fingerprint": latest[0]["fingerprint"], "scoring_contract": latest[0]["scoring_contract"],
            "main": [r["main"]["passed"] for r in latest], "holdout": [r["holdout"]["passed"] for r in latest]}


def run(repo, var, live_dir=None, config_path=None):
    from tools.benchmark_finance_baseline import sha256
    from foundry.sample_task import pack_dir, pack_manifest

    started = time.monotonic()
    pack = repo / "foundry/resources/demo_pack"
    inputs = {}

    def record_inputs():
        if not (pack / "pack.json").is_file():
            raise FileNotFoundError(pack / "pack.json")
        if pack_dir().resolve() != pack.resolve():
            raise ValueError("unexpected source of demo data")
        manifest = pack_manifest()
        for name in [*manifest["practice"], *manifest["next_month"], "expected.json"]:
            inputs[name] = sha256(pack / name)
        for name in ("cases.json", "holdout_cases.json"):
            inputs[name] = sha256(repo / "tests/fixtures/finance_evals" / name)
        return {}
    input_status = measure(record_inputs)
    results = {}
    state = {}

    def draft():
        start = time.monotonic()
        if not (pack / "pack.json").is_file():
            raise FileNotFoundError(pack / "pack.json")
        ref = state["ref"] = august(var)
        calculation, requirement_id = variance(ref)
        state["run"] = calculation
        result = first_draft(ref, calculation, requirement_id)
        return {"import_save_s": round(result.pop("saved") - start, 3), **result}

    def after_import(fn, *, needs_run=False):
        if "ref" not in state:
            return {"status": "blocked", "reason": "August import failed"}
        if needs_run and "run" not in state:
            return {"status": "blocked", "reason": "Variance run failed"}
        return fn(state["ref"])

    for name, operation in [
        ("first_draft", draft),
        ("september", lambda: after_import(lambda _: september(var))),
        ("trace", lambda: after_import(lambda ref: trace_cards(ref, state["run"], var / "health"), needs_run=True)),
        ("external_report", lambda: after_import(lambda ref: external_report(ref, pack))),
        ("billing", lambda: after_import(lambda ref: billing(ref, pack))),
    ]:
        results[name] = measure(operation, seconds=started + OFFLINE_LIMIT - time.monotonic())
    offline = time.monotonic() - started
    deadline = started + (FULL_LIMIT if live_dir else OFFLINE_LIMIT)
    results["quality"] = measure(lambda: quality(repo, live_dir, config_path, deadline),
                                 seconds=deadline - time.monotonic())
    total = time.monotonic() - started
    return {"metrics": results, "inputs": input_status, "input_sha256": inputs, "offline_s": round(offline if live_dir else total, 3),
            "total_s": round(total, 3)}


def summary(record):
    lines = [f"\n### {record['time']} · `{record['commit']}`", "",
             f"{record['environment']}。离线 {record['offline_s']} 秒，全程 {record['total_s']} 秒。", ""]
    for name, row in record["metrics"].items():
        if row["status"] in {"failed", "timeout", "missing_input", "blocked"}:
            value = row["reason"]
        elif name == "first_draft":
            value = f"1 份，导入到保存 {row['import_save_s']} 秒，准备到保存 {row['prepare_save_s']} 秒"
        elif name == "trace":
            value = (f"卡片 {row['traced']}/{row['n']}，估算 {row['estimates']} 个，"
                     f"经理判断 {row['judgments']} 个，已发布报告 {row['published_reports']} 份")
            if row.get("published_facts"):
                value += f"，已签发事实 {row['published_traced']}/{row['published_facts']}（模拟经理）"
        elif name == "september":
            value = (f"1 个结果包，导入 {row['import_s']} 秒，模板套用 {row['applied']}/{row['matched']}，"
                     + (f"可确认 {row['ready_s']} 秒" if "ready_s" in row else row["reason"]))
        elif name == "external_report":
            value = f"明确判错 {row['detected']}/{row['n']}，待复核 {len(row['pending'])} 处，正确对照告警 {len(row['control_alerts'])} 处"
        elif name == "billing":
            value = f"定位 {row['detected']}/{row['n']} 类"
        elif name == "quality" and "main" in row:
            value = (f"主集 {row['main']['passed']}/30，留出集 {row['holdout']['passed']}/8，"
                     f"模型配置指纹 `{row['fingerprint']}`")
        else:
            value = row["reason"]
        lines.append(f"- {name} · {row['status']} · {value}")
    return "\n".join(lines) + "\n"


def source_root(revision, temp):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    commit = git("rev-parse", "--verify", "--end-of-options", (revision or "HEAD") + "^{commit}")
    if not revision:
        changed = git("status", "--porcelain", "--", "foundry", "method", "tools", "tests/fixtures")
        return ROOT, commit + ("+dirty" if changed else "")
    # Archive just the program and its bundled inputs. Only the harness and its external oracle are current.
    archive = temp / "source.tar"
    subprocess.run(["git", "archive", "-o", archive, commit, "foundry", "method", "tools", "tests/fixtures/finance_evals"],
                   cwd=ROOT, check=True)
    with tarfile.open(archive) as tar:
        tar.extractall(temp / "source", filter="data")
    return temp / "source", commit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", help="measure the exact git tree, offline")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--output", type=Path, help="new directory for JSON results and optional private live evidence")
    parser.add_argument("--append", action="store_true", help="append measurements to docs/plans/positioning-baseline.md")
    parser.add_argument("--live", action="store_true", help="invoke the explicitly configured real model")
    parser.add_argument("--model-config", type=Path)
    args = parser.parse_args()
    if args.repeat < 1 or (args.live and (not args.output or args.revision)):
        parser.error("require --repeat >= 1. Live evaluation needs --output and the current checkout")
    if args.output:
        args.output = args.output.resolve()
        args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
    success = True
    rounds = []
    with tempfile.TemporaryDirectory(prefix="foundry-positioning-") as folder:
        temp = Path(folder)
        repo, commit = source_root(args.revision, temp)
        sys.path.insert(0, str(repo))
        from tools.benchmark_finance_baseline import sha256
        import foundry

        if Path(foundry.__file__).resolve().parent != (repo / "foundry").resolve():
            raise RuntimeError("unexpected foundry import path")
        harness_hash = sha256(Path(__file__))
        for number in range(1, args.repeat + 1):
            info = {"commit": commit, "time": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "environment": f"{platform.platform()} · Python {platform.python_version()}",
                    "harness_sha256": harness_hash, "report_sha256": sha256(REPORT) if REPORT.is_file() else None}
            live_dir = args.output / f"live-{number}" if args.live else None
            record = {**info, **run(repo, temp / f"var-{number}", live_dir, args.model_config)}
            rounds.append(record["metrics"]["quality"])
            text = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
            if args.output:
                (args.output / f"run-{number}.json").write_text(text, encoding="utf-8")
            if args.append:
                with (ROOT / "docs/plans/positioning-baseline.md").open("a", encoding="utf-8") as stream:
                    stream.write(summary(record))
            print(text, flush=True)
            success &= record["inputs"]["status"] == "measured" and all(row["status"] == "measured" for row in record["metrics"].values())
    if args.live:
        streak = quality_streak(rounds)
        (args.output / "quality-streak.json").write_text(json.dumps(streak, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
        if args.repeat >= 3:
            success &= streak["status"] == "passed"
    return 0 if success else 1


if __name__ == "__main__":
    raise SystemExit(main())
