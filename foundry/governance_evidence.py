"""Server-resolved, versioned quality evidence. Never pass through a ledger row or a review note."""
from __future__ import annotations

import re

from foundry import data_issues as issues, governance
from foundry.analysis_visibility import thread
from foundry.context import web_period, web_snapshots
from foundry.errors import FoundryError
from foundry.identity import current
from foundry.import_checks import DEPENDENCIES, KEYS, number
from foundry.import_schema import KIND_LABELS, OPTIONS, TEMPLATE_OF, TEMPLATES

_INVALID = "所选问题或检查范围不可用，请刷新后重新选择。"
_CHANGED = "资料、检查结果或处理记录已更新，请刷新后重新选择。"
_LIMITED = "仅检查会话可见资料。未覆盖套表日期、收费、项目对照、勾稽及执行核对等动态检查，请从问题清单选择原记录。"
_SELECTED = "仅核对所选问题或整改组，未检查其他问题，不能据此判断全表无异常。"
_RULES = {
    *DEPENDENCIES, *(field + "未归类" for field in OPTIONS),
    "无效日期", "缺少必填列", "缺少建议列", "金额单位混用", "未使用列", "示例行", "行未计入", "同名项目",
    "重复合同编号", "实际执行无法核对", "实际执行与月结不符", "项目未对应", "本年收缴率不符",
    "本年收缴率无法核对", "作废单", "红字冲销", "账单字段异常", "收款字段异常", "收款无对应账单",
    "账单含多种费项", "账单无对应房产", "房产编号重复", "账单被改动", "账期缺失", "仅有未结账单",
    "总账核对差异", "到期日缺失", "重复收款单号", "收款超过账单", "超期预收", "未归类费项",
}


def _role(task):
    user = current.get()
    if user is None:
        # The worker also revalidates an already authorized selection outside the HTTP request.
        return "analyst"
    if user.var != task.store.var_root or user.organizations or user.role not in ("manager", "analyst"):
        raise FoundryError(_INVALID)
    return user.role


def _version(value):
    if value is None or re.fullmatch(r"[0-9a-f]{32}|v[0-9]{1,8}", str(value)):
        return value
    return issues._id(value)


def _locations(rows, calendar):
    sample = []
    for row in rows:
        if len(sample) >= 12:
            break
        if calendar and re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}", str(row)):
            sample.append(row)
        elif isinstance(row, int) and 0 < row <= 1048576:
            sample.append(row)
        elif match := re.search(r" 第 ([1-9][0-9]{0,6}) 行$", str(row)):
            sample.append(int(match[1]))
    return sample


def _summary(row):
    # A workbook can supply sheet names and a user can name a control. Only emit code-owned labels.
    rule = row["rule"] if row["rule"] in _RULES else "数据核对"
    table = row["table"]
    if rule == "无效日期":
        table, impact = "月结套表", "期间归属、账龄和跨月表结构复用"
    elif table in TEMPLATE_OF:
        impact = TEMPLATES[TEMPLATE_OF[table]][1]
    elif table in (*KIND_LABELS.values(), "收费明细"):
        impact = "收缴率与账龄"
    elif table == "月结勾稽":
        rule, impact = "勾稽不符", "月结"
    else:
        table, impact = "任务检查", "请在问题清单核实影响范围"
    info = {"id": row["id"], "rule": rule, "table": table, "impact": impact, "level": row["level"],
            "version": _version(row["version"]), "count": row["count"]}
    if row.get("unit") in ("元", "万元", "个百分点") and (amount := number(row.get("amount"))) is not None:
        info.update(amount=str(amount), unit=row["unit"])
    if table in KEYS:
        info["key_fields"] = list(KEYS[table])
    return info


def _issue(row):
    result = _summary(row)
    result.update(issueId=row["id"], change=row["change"], accepted=bool(row.get("reason")),
                  has_draft=bool(row.get("draft")), previous_count=row["previous_count"],
                  previous_version=_version(row.get("previous_version")))
    if row["change"] in ("需重查", "已消失"):
        result.update(count=None if row["change"] == "需重查" else 0, amount=None)
    else:
        result["rows"] = _locations(row["rows"], row["rule"] == "无效日期")
    return result


def _group(task, history, ref):
    cases = issues.remediation_cases(task)
    # Two successive imports can remove every offending row from the live comparison.
    # A missing calendar sheet can still report the assignment's original positions as unverified.
    definitions = {key: case["definition"] for key, case in cases.items()
                   if case["definition"]["source"] in history
                   or case["definition"]["source"].startswith("套表日期:")}
    governance._index(task, definitions, history=history)
    key = ref.get("groupId")
    if not isinstance(key, str) or key not in definitions:
        raise FoundryError(_INVALID)
    definition = definitions[key]
    events = cases.get(key, {}).get("events", [])
    row = governance._review(task, key, definition, history, events, issues._decisions(task),
                             task.meta(), governance._today())
    if ref.get("revision") != row["token"]:
        raise issues.ReviewConflict(_CHANGED)
    result = _summary(row)
    result.update(groupId=key, revision=row["token"], status=row["status"], baseline_count=row["baseline_count"],
                  accepted=row["accepted"], can_close=row["can_close"], blocker=row["blocker"])
    if row.get("positions"):
        result["positions"] = row["positions"]
    assignment = next((e for e in reversed(events) if e["action"] == "assign"), None)
    if assignment and row["baseline_count"] is not None:
        result["baseline_version"] = _version(assignment["version"])
    versions = history.get(definition["source"])
    members = versions[-1]["groups"].get(key, []) if versions else []
    result["issue_count"] = len(members) if row["count"] is not None else None
    result["issue_ids"] = [r["id"] for r in members[:12]]
    if members and not result.get("positions"):
        result["rows"] = _locations((line for item in members for line in item["rows"]), False)
    return result


def _resolve(task, ref, period_result_id, allowed=None):
    role = _role(task)
    kind = ref.get("kind")
    target = ref.get("groupId" if kind == "governance" else "issueId")
    if kind not in ("issue", "governance") or not isinstance(target, str) or task.lifecycle_status() != "active":
        raise FoundryError(_INVALID)
    window = web_period(task)
    if period_result_id is not None and period_result_id != (window or {}).get("id"):
        raise issues.ReviewConflict(_CHANGED)
    _, datasets = web_snapshots(task, window)
    visible = {d["id"] for d in datasets}
    if scope := thread.get():
        session = next((s for s in task.sessions() if s["session_id"] == scope.get("sessionId")), None)
        if scope.get("taskId") != task.id or not session or not visible <= set(session.get("snapshot_ids", [])):
            raise FoundryError(_INVALID)
    if allowed is not None and not visible <= allowed:
        raise FoundryError(_INVALID)
    history = issues._history(task, role, visible, selection=(kind, target))
    if kind == "governance":
        evidence = _group(task, history, ref)
        subject = "整改组"
    else:
        rows = issues._list_issues(task, history, role=role, allowed=visible, selected_review=True)
        matches = [r for r in rows if r["id"] == ref.get("issueId")]
        if len(matches) != 1:
            raise FoundryError(_INVALID)
        row = matches[0]
        if ref.get("revision") is not None and ref["revision"] != row["revision"]:
            raise issues.ReviewConflict(_CHANGED)
        evidence = _issue(row)
        evidence["revision"] = row["revision"]
        if row["source"].startswith("套表日期:"):
            case = issues.remediation_cases(task).get(governance._group(row["source"], row), {})
            evidence["positions"] = governance._date_scope(history[row["source"]], case.get("events", []))
        if row["change"] == "需重查":
            # list_issues replaces the untrusted source message with the server's evidence gap.
            evidence["blocker"] = row["message"]
        subject = "问题"
    checked = evidence["count"] is not None
    gaps = [gap for versions in history.values() if (gap := issues.evidence_gap(versions[-1], evidence["rule"]))]
    evidence.update(coverage="complete" if checked and not gaps else "partial", checked=checked,
                    human_review_required=True)
    warnings = [_SELECTED, *gaps]
    if not checked:
        warnings.append(evidence.get("blocker") or "检查依据不足，请补齐后重新核实。")
    count = str(evidence["count"]) + " 处" if checked else "需重查"
    label = f'{subject} · {evidence["rule"]} · {count} · {target[:6]}'
    return {"label": label, "evidence": evidence, "warnings": list(dict.fromkeys(warnings))}


def resolve(task, ref: dict, *, period_result_id: str | None = None) -> dict:
    """Resolve a single user selection for preview and the dispatcher's live recheck."""
    return _resolve(task, ref, period_result_id)


def _scope(service):
    from foundry.agent_server.scenes import active_context

    context = active_context.get() or {}
    allowed = service.allowed
    if service.session_id and allowed is None:
        allowed = set()
    if "snapshotIds" in context:
        ids = set(context["snapshotIds"])
        allowed = ids if allowed is None else allowed & ids
    return context, allowed


def _bound(service, context, allowed):
    for ref in context.get("references", []):
        kind = ref.get("kind")
        if kind not in ("issue", "governance"):
            continue
        previous = ref["evidence"]
        field = "issueId" if kind == "issue" else "groupId"
        intent = {"kind": kind, field: previous[field], "revision": previous["revision"]}
        result = _resolve(service.task, intent, context.get("periodResultId"), allowed)
        if result["evidence"] != previous:
            raise issues.ReviewConflict(_CHANGED)
        yield result


def read(service, spec):
    role = _role(service.task)
    context, allowed = _scope(service)
    selected = list(_bound(service, context, allowed))
    if selected:
        rows, groups, warnings = [], [], []
        for item in selected:
            e = item["evidence"]
            warnings.extend(item["warnings"])
            if any(spec.get(key) and spec[key] != e.get(key) for key in ("table", "level", "department")):
                continue
            (groups if "groupId" in e else rows).append(e)
        if not rows and not groups:
            warnings.append("筛选条件与所选检查不匹配，无法判断是否存在异常。")
        return {"issues": rows, "groups": groups, "coverage": {"scope": "selected", "state": "partial"},
                "warnings": list(dict.fromkeys(warnings))}
    rows, history = issues.query(service.task, role=role, allowed=allowed,
                                 **{k: spec.get(k) for k in ("table", "level", "department")})
    result = [_issue(row) for row in rows]
    coverage = describe_coverage(history, rows, allowed=allowed, role=role, filtered=any(spec.values()))
    return {"issues": result, "groups": [], "coverage": coverage, "warnings": coverage["warnings"]}


def draft(service, spec):
    """Only the selected current issue may receive a draft. No group transition is implied."""
    _role(service.task)
    context, allowed = _scope(service)
    issue_id = spec.get("issue_id")
    checks = {}
    if service.session_id or context:
        rows = [item["evidence"] for item in _bound(service, context, allowed)
                if item["evidence"].get("issueId") == issue_id]
        if len(rows) != 1 or rows[0]["change"] not in ("新出现", "仍存在"):
            raise FoundryError("请从问题清单选择一条当前问题，再起草说明。")
        checks = {"expected_revision": rows[0]["revision"], "selected_review": True}
    row = issues.decide(service.task, issue_id, "draft", spec.get("note"),
                        actor=service.actor, allowed=allowed, **checks)
    return {"issueId": issue_id, "version": _version(row["version"]), "revision": row.get("revision"),
            "saved": True, "status": "仅保存说明草稿，请回到问题清单核对。"}


def describe_coverage(history, rows, *, allowed, role, filtered):
    if role not in ("manager", "analyst"):
        return {"state": "unavailable", "scope": "restricted", "warnings": ["仅展示当前角色可见记录，不代表检查通过。"]}
    warnings = []
    if allowed is not None:
        warnings.append(_LIMITED)
    if filtered:
        warnings.append("只展示匹配筛选条件的记录。")
    if not history:
        warnings.append("当前范围没有可用检查记录，不能判断是否存在异常。")
    if any(r["change"] == "需重查" for r in rows) or any(
        issues.evidence_gap(versions[-1], "") for versions in history.values()
    ):
        warnings.append("部分检查缺少可比依据，需补齐资料并复核。")
    if allowed is not None:
        state = "partial" if allowed else "unavailable"
    elif not history:
        state = "not_applicable"
    else:
        state = "partial" if warnings else "complete"
    return {"state": state, "scope": "session" if allowed is not None else "recorded",
            "checked_sources": len(history), "warnings": warnings}
