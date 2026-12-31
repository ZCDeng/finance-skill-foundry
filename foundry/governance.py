"""Review remediation against observed source checks, never against a user's assertion."""
from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from foundry import data_issues as issues
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.import_checks import KEYS, number, template_coverage
from foundry.import_schema import KIND_LABELS
from foundry.locking import exclusive
from foundry.period_quality import date_repair_gap
from foundry.task import now_iso

ACTIONS = {"assign": "分派", "submit": "提交复核", "return": "退回", "close": "核销"}


def _group(source, item):
    return issues._id(source, item["table"], item["rule"])


def _index(task, definitions, *, recent=False, history=None):
    """Index once by source and rule. A missing source has no successful observation."""
    if history is None:
        history = issues._history(task, "manager", None)
    for source, versions in history.items():
        if recent:
            versions[:] = versions[-1:]
        for record in versions:
            grouped = defaultdict(list)
            for item in record["issues"]:
                key = _group(source, item)
                grouped[key].append(item)
                definitions[key] = {"source": source, "table": item["table"], "rule": item["rule"],
                                    "level": item["level"], "impact": item["impact"]}
            record["groups"] = grouped
        latest = versions[-1]
        if latest.get("dataset_id") and "coverage" not in latest:
            details = issues._detail(task, source, latest["version"])
            latest["coverage"] = template_coverage(details)
    return history


def _amount(items):
    """Only add disjoint source positions within the same monetary rule and unit."""
    if not items:
        return {}
    unit = items[0]["unit"]
    if len(items) > 1 and unit not in ("元", "万元"):
        return {}
    total = Decimal(0)
    seen = set()
    for item in items:
        positions = {str(p) for p in item["rows"]}
        value = number(item["amount"])
        if value is None or unit != item["unit"] or (len(items) > 1 and (not positions or seen & positions)):
            return {}
        seen.update(positions)
        total += value
    return {"amount": str(total), "unit": unit}


def _observation(record, period, key, definition):
    rows = record["groups"].get(key, []) if record else []
    missing = issues.evidence_gap(record, definition["rule"]) if not rows or record.get("stale") else ""
    count = None if missing else sum(item["count"] for item in rows)
    level = min((i["level"] for i in rows), key=issues.LEVELS.index, default=definition["level"])
    return {"period": period, "version": record["version"] if record else None, "count": count,
            "level": level, "checked": not missing, "blocker": missing,
            **(_amount(rows) if not missing else {})}


def _latest(history, source):
    return history[source][-1] if source in history else None


def _continuity(task, versions, rule, assignment):
    """A different clean contract cannot serve as evidence for the contract assigned."""
    latest = versions[-1]
    start = next((r for r in versions if r["version"] == assignment["version"]), None)
    table = latest["source"]
    if table.startswith("套表日期:"):
        baseline = assignment.get("dated_cells") or (start or {}).get("dated_cells")
        if not baseline:
            return "缺少分派时的日期检查基准，无法核实日期是否完整。"
        if (latest.get("dated_cells") or 0) < baseline:
            return "可核对的日期单元格减少，请核实缺失的日期。"
        targets = assignment.get("invalid_positions") or (start or {}).get("invalid_positions")
        return date_repair_gap(targets, latest.get("valid_positions"))
    if table == "W23":
        from foundry.billing_recheck import repair_gap

        if not start:
            return "分派时的收费质量检查缺失，请重新核实原始明细。"
        return repair_gap(task, rule, start, latest)
    if table in KIND_LABELS.values() or table in ("收缴核对", "本年收缴率核对"):
        from foundry.collection_recheck import repair_gap

        return repair_gap(task, rule, assignment, latest)
    if table.startswith(("项目对照表:", "勾稽控制:")):
        from foundry.control_recheck import repair_gap

        return repair_gap(task, rule, assignment, latest)
    if table == "实际执行核对":
        assigned = assignment.get("recheck") or (start or {}).get("recheck", {})
        needed = assigned.get(rule, {})
        passed = latest.get("passed", {})
        if not needed or any(passed.get(k, 0) < count for k, count in needed.items()):
            return "原期间、组织、项目和科目的执行数据尚未逐组与月结核对相符。"
        return ""
    if table in KEYS:
        from foundry.template_recheck import repair_gap

        if not start or not start.get("dataset_id") or not latest.get("dataset_id"):
            return "缺少分派时或当前版本的业务记录，无法复核。"
        return repair_gap(task, rule, start, latest)
    return ""


def assignment_gap(task, versions, rule, events):
    """A handoff cannot discard earlier unresolved evidence for the same case."""
    seen = set()
    for event in reversed(events):
        if event["action"] == "close":
            break
        if event["action"] != "assign":
            continue
        signature = issues._id(event["version"], event.get("recheck"), event.get("invalid_positions"))
        if signature not in seen:
            seen.add(signature)
            if gap := _continuity(task, versions, rule, event):
                return gap
    return ""


def _date_scope(versions, events):
    """Count the union of assigned intervals without expanding every cell into the prompt."""
    latest = versions[-1] if versions else {}
    valid = latest.get("valid_positions")
    targets = []
    for event in reversed(events):
        if event["action"] == "close":
            break
        if event["action"] == "assign":
            original = next((r for r in versions if r["version"] == event["version"]), {})
            targets.append(event.get("invalid_positions") or original.get("invalid_positions"))
    if not targets:
        targets = [r["invalid_positions"] for r in versions[-2:] if r.get("invalid_positions")][-1:]
    if not targets or not all(targets):
        return None
    intervals = defaultdict(list)
    for target in targets:
        for column, bounds in target.items():
            intervals[column].extend(zip(bounds[::2], bounds[1::2]))
    sample, missing = [], []
    total = unresolved = 0
    for column, spans in sorted(intervals.items()):
        good = (valid or {}).get(column, [])
        end = 0
        for start, stop in sorted(spans):
            start = max(start, end)
            if start >= stop:
                continue
            end = stop
            total += stop - start
            sample.extend(f"{column}{i}" for i in range(start, min(stop, start + 12 - len(sample))))
            j = bisect_right(good, start)
            while start < stop:
                boundary = min(stop, good[j]) if j < len(good) else stop
                if j % 2 == 0:
                    unresolved += boundary - start
                    missing.extend(f"{column}{i}" for i in range(start, min(boundary, start + 12 - len(missing))))
                start = boundary
                j += 1
    return {"target_count": total, "targets": sample,
            "unverified_count": unresolved if valid is not None else None, "unverified": missing}


def _review(task, key, definition, history, events, decisions, meta, today):
    period = meta.get("period")
    source = definition["source"]
    versions = history.get(source, [])
    latest = versions[-1] if versions else None
    checks = [_observation(r, period, key, definition) for r in versions]
    now = checks[-1] if checks else _observation(None, period, key, definition)
    rows = latest["groups"].get(key, []) if latest else []
    choices = {r["id"]: issues.current_decision(decisions.get(r["id"], {}), now["version"]) for r in rows}
    accepted = sum(r["count"] for r in rows if choices[r["id"]].get("reason")) if now["checked"] else 0
    count = now["count"]
    last = events[-1] if events else {}
    assignment = next((e for e in reversed(events) if e["action"] == "assign"), {})
    last_close = next((e for e in reversed(events) if e["action"] == "close"), None)
    reopened = bool(last_close and count)
    if last.get("action") == "close":
        # A failed recheck followed by a clean upload still needs a fresh review.
        end = next((n for n, c in enumerate(checks) if c["version"] == last["version"]), -1)
        reopened = reopened or any(c["count"] for c in checks[end + 1:])
        if reopened:
            assignment = {}
    active = bool(assignment) and last.get("action") != "close"
    calendar = source.startswith("套表日期:")
    if count == 0:
        missing = assignment_gap(task, versions, definition["rule"], events) if active else ""
        if not active and calendar and len(versions) > 1 and versions[-2].get("invalid_positions"):
            missing = date_repair_gap(versions[-2]["invalid_positions"], latest.get("valid_positions"))
        if missing:
            now.update(blocker=missing, count=None, checked=False)
            count = None
    if count is None:
        status = "需重查"
    elif count and accepted == count:
        status = "本版已接受"
    elif active:
        status = {"submit": "待复核", "return": "已退回", "assign": "整改中"}[last["action"]]
    elif count:
        status = "待分派"
    else:
        status = "已核销" if last_close and not reopened else "已消失"
    reason = now["blocker"]
    if not reason and count:
        reason = "本版仍有异常，接受例外不等于已修正。请更正源数据并重查。"
    if not reason and assignment and now["version"] == assignment["version"]:
        reason = "需要分派后的另一版检查结果。"
    if not reason and status != "待复核":
        reason = "尚未提交复核。" if active else ""
    departments = {x["department"] for x in choices.values() if x.get("department")}
    department = next(iter(departments)) if len(departments) == 1 else ""
    due = assignment.get("due", "")
    evidence = latest.get("recheck") if latest else None
    token = issues._id(task.id, key, meta.get("period_result_id"), now, rows, choices, events, evidence)
    return {"id": key, **{k: v for k, v in definition.items() if k != "source"},
            "version": now["version"], "count": count, "status": status, "token": token,
            "amount": now.get("amount"), "unit": now.get("unit"),
            "department": assignment.get("department", department), "owner": assignment.get("owner", ""),
            "due": due, "overdue": bool(active and status != "本版已接受" and due and due < today),
            "reopened": reopened, "accepted": accepted, "baseline_count": assignment.get("count"),
            "can_close": status == "待复核" and not reason, "blocker": reason,
            **({"positions": _date_scope(versions, events)} if calendar else {}),
            "issue_ids": list(choices), "checks": checks[-6:],
            "events": [{k: v for k, v in e.items() if k not in ("invalid_positions", "recheck")} for e in events]}


def _today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def report(task):
    meta = task.meta()
    period = meta.get("period")
    previous = issues.comparison_tasks(task)
    definitions = {}
    months = {p: _index(previous[p], definitions, recent=True) for p in sorted(previous)[-5:]}
    cases = issues.remediation_cases(task)
    definitions.update({k: c["definition"] for k, c in cases.items()})
    history = _index(task, definitions)
    decisions = issues._decisions(task)
    today = _today()
    groups = []
    for key, definition in definitions.items():
        events = cases.get(key, {}).get("events", [])
        row = _review(task, key, definition, history, events, decisions, meta, today)
        points = [_observation(_latest(h, definition["source"]), p, key, definition)
                  for p, h in months.items()]
        if period:
            points.append(row["checks"][-1] if row["checks"] else _observation(None, period, key, definition))
        row["months"] = points
        row["occurrences"] = sum(bool(o["count"]) for o in points)
        row["recurring"] = bool(row["count"]) and row["occurrences"] >= 2
        groups.append(row)
    groups.sort(key=lambda g: (not g["overdue"], g["status"] != "待复核", not g["reopened"],
                               not g["recurring"], issues.LEVELS.index(g["level"]), g["table"], g["rule"]))
    coverage = [{"table": name, "version": records[-1]["version"], **records[-1]["coverage"]}
                for name, records in history.items() if "excluded" in records[-1].get("coverage", {})]
    data = {"as_of": today, "period": period, "periods": [*months, *([period] if period else [])],
            "groups": groups, "coverage": coverage}
    from foundry.governance_review import review_state

    data["review"] = review_state(task, data, history, meta.get("period_result_id"))
    return data


def _text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(ord(c) < 32 and c not in "\n\r\t" for c in value)):
        raise FoundryError(f"请填写不超过 {limit} 字的有效内容")
    return value.strip()


def transition(task, group_id, spec, user):
    action = spec["action"]
    if action not in ACTIONS:
        raise FoundryError("不支持的整改操作")
    note = _text(spec["note"], 1000)
    if action != "submit":
        user.require("manager")
    with exclusive(task.lock_path, timeout=10):
        if task.lifecycle_status() != "active":
            raise issues.ReviewConflict("任务已归档或移入回收站")
        cases = issues.remediation_cases(task)
        definitions = {k: c["definition"] for k, c in cases.items()}
        history = _index(task, definitions)
        if group_id not in definitions:
            raise issues.ReviewConflict("该组检查已更新，请刷新后复核")
        case = cases.setdefault(group_id, {"definition": definitions[group_id], "events": []})
        events = case["events"]
        current = _review(task, group_id, definitions[group_id], history, events,
                          issues._decisions(task), task.meta(), _today())
        if current["token"] != spec["token"]:
            raise issues.ReviewConflict("资料或整改进度已更新，请刷新后复核")
        if action == "assign":
            if not current["count"] or current["accepted"] == current["count"]:
                raise issues.ReviewConflict("只能分派当前仍需处理的问题")
            try:
                due = date.fromisoformat(spec["due"]).isoformat()
                if due != spec["due"]:
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                raise FoundryError("请填写有效的整改截止日期") from None
            current.update(due=due, department=_text(spec.get("department"), 80), owner=_text(spec.get("owner"), 80))
        elif action == "submit":
            if current["status"] not in ("整改中", "已退回"):
                raise issues.ReviewConflict(current["blocker"] or "请先分派整改")
        elif current["status"] != "待复核" or (action == "close" and not current["can_close"]):
            raise issues.ReviewConflict(current["blocker"] or "请先提交复核")
        event = {k: current[k] for k in ("owner", "department", "due", "version", "count")}
        event.update(action=action, note=note, actor=user.id, at=now_iso())
        source = definitions[group_id]["source"]
        if action == "assign" and "recheck" in history[source][-1]:
            proof = history[source][-1]["recheck"]
            if source == "实际执行核对":
                rule = definitions[group_id]["rule"]
                proof = {rule: proof.get(rule, {})}
            event["recheck"] = proof
        if action == "assign" and source.startswith("套表日期:"):
            # The live calendar comparison only retains the two most recent imports.
            latest = history[source][-1]
            event["dated_cells"] = latest.get("dated_cells")
            event["invalid_positions"] = latest.get("invalid_positions")
        events.append(event)
        write_json_atomic(issues._root(task) / "remediation.json", cases)
        return event
