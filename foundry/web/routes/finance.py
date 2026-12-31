"""Only commands exposed to the financial UI. Server paths are never accepted as specs."""
from fastapi import APIRouter, Depends, HTTPException

from foundry import finance_cli
from foundry.finance_service import FinanceStore
from foundry.locking import exclusive
from foundry.web.deps import Principal, principal
from foundry.web.conflicts import conflict, structure_fields
from .analysis import args_for, encode
from .tasks import active

router = APIRouter()
COMMANDS = frozenset({
    "analysis-circle-select",
    "analysis-requirements-list",
    "analysis-requirements-save",
    "chart-deliverable-list",
    "chart-deliverable-open",
    "chart-deliverable-save",
    "contract-to-cash-run",
    "dashboard-carry",
    "dashboard-read",
    "dashboard-recompute",
    "dashboard-save",
    "drilldown-fact",
    "explain-variance",
    "finance-adjustment-confirm",
    "finance-adjustment-list",
    "finance-adjustment-save",
    "finance-background-list",
    "finance-background-save",
    "finance-close-status",
    "finance-completion-recover",
    "finance-completion-recoveries",
    "finance-context-save",
    "finance-control-confirmation-sheet",
    "finance-control-disposition-review",
    "finance-control-disposition-save",
    "finance-control-finding-save",
    "finance-control-settings-save",
    "finance-controls-confirm",
    "finance-controls-list",
    "finance-controls-preview",
    "finance-controls-propose",
    "finance-controls-retire",
    "finance-controls-run",
    "finance-controls-save",
    "finance-controls-sources",
    "finance-map-save",
    "finance-metric-save",
    "finance-profile-confirm",
    "finance-profile-revoke",
    "finance-profile-status",
    "finance-readiness",
    "finance-scenario-run",
    "finance-scenario-save",
    "finance-source-list",
    "list-finance-context",
    "master-map-confirm",
    "master-map-propose",
    "master-map-state",
    "master-map-template-delete",
    "master-map-template-disable",
    "master-map-template-list",
    "master-map-template-rename",
    "master-map-template-settings",
    "month-brief",
    "prepare-explanation",
    "report-review",
    "report-template-apply",
    "report-template-list",
    "run-metric",
    "save-explanation-draft",
    "structure-acknowledge",
    "structure-confirmation-list",
    "structure-proposal-confirm",
    "structure-proposal-list",
    "structure-reject",
    "structure-template-disable",
    "structure-template-list",
    "structure-withdraw",
    "validate-explanation",
    "workbook-apply",
    "workbook-bind",
    "workbook-health",
    "workbook-inspect",
    "workbook-preview",
    "workbook-range-preview",
    "workbook-read",
    "workbook-rollforward-apply",
    "workbook-rollforward-preview",
    "workbook-rollforward-template-save",
    "workbook-rollforward-templates",
})
READS = finance_cli.LIST_COMMANDS | {
    name for name in COMMANDS if name.endswith(("-list", "-read", "-status", "-sources", "-state"))
} | {"workbook-health", "workbook-inspect", "workbook-range-preview", "workbook-rollforward-templates",
     "drilldown-fact", "finance-controls-preview", "chart-deliverable-open"}
# Rollforward plans and explanation checks can write internal records (e.g. the
# fact index). Keep write checks and audit, without broadcasting a period change.
NO_TASK_REFRESH = READS | {"workbook-rollforward-preview", "prepare-explanation", "validate-explanation"}
MANAGER = {
    "finance-control-disposition-review", "finance-control-settings-save", "finance-adjustment-confirm",
    "finance-profile-revoke", "finance-controls-retire", "workbook-apply", "workbook-rollforward-apply",
    "master-map-template-delete", "master-map-template-disable", "master-map-template-settings",
    "master-map-template-rename", "structure-template-disable", "structure-withdraw",
    "structure-acknowledge", "structure-reject", "finance-control-disposition-save", "dashboard-recompute",
} | {name for name in COMMANDS if name.endswith("-confirm")}


def execute(user, task_id, command, spec):
    return finance_cli.execute(args_for(user, task_id, command, spec=encode(spec), sample=False))


@router.post("/tasks/{task_id}/finance/{command}")
def call(task_id: str, command: str, spec: dict | None = None, user: Principal = Depends(principal)):
    if command not in COMMANDS:
        raise HTTPException(404, "未知财务操作")
    if user.role in {"viewer", "admin"} and command == "dashboard-read":
        from .collaboration import published
        return published(user, task_id, board_only=True)
    active(user, task_id, write=command not in READS)
    if spec is not None and not isinstance(spec, dict):
        raise HTTPException(422, "需要对象参数")
    if command in finance_cli.LIST_COMMANDS and spec:
        raise HTTPException(422, "此操作不接受参数")
    data = dict(spec or {})
    if (command in MANAGER or data.get("confirm") or data.get("publish")
            or (command == "finance-background-save" and data.get("basis") == "professional_judgment")):
        user.require("manager")
    if any(key in data for key in ("destination", "spec_file", "actor", "workspace_path")):
        raise HTTPException(422, "仅接受业务参数")
    if command == "finance-control-settings-save" and data.get("require_second_review") is False:
        from foundry.workspace_policy import read
        if read(user.var, "approval")["require_second_review"]:
            raise HTTPException(409, "工作空间审批策略要求第二人复核")
    if command == "finance-control-disposition-save":
        data["decided_by_name"] = user.id
    if command == "finance-control-disposition-review":
        data["reviewer"] = user.id
    if command == "dashboard-save":
        for card in data.get("cards", []):
            if isinstance(card, dict):
                card["accepted_by"] = user.id
    task = active(user, task_id)
    if command in {"finance-control-settings-save", "finance-context-save", "structure-proposal-confirm"}:
        scope = "control_settings" if command == "finance-control-settings-save" else "contexts"
        lock = "edit/" + task_id + "/" + command
        with task.store.db.lock(lock) if task.store.db else exclusive(task.root / ("." + command + ".lock")):
            service = FinanceStore(task, actor=user.actor)
            if command == "structure-proposal-confirm":
                if "revision" not in data:
                    raise HTTPException(428, "确认前请先读取表结构版本")
                from foundry.structure_records import active_confirmation, latest_proposal
                dataset = data.get("dataset_id")
                proposal = latest_proposal(service._structure_proposals(dataset))
                existing = active_confirmation(service._structure_confirmations(dataset))
                latest = proposal and proposal["revision"]
                expected = data["revision"]
                if type(expected) is not int or not isinstance(data.get("sheets", []), list):
                    raise HTTPException(422, "表结构版本或工作表无效")
                if existing or latest != expected:
                    previous = next((p for p in service._structure_proposals(dataset)
                                     if p["revision"] == expected), None)
                    conflict(existing["id"] if existing else latest, expected,
                             structure_fields(existing or proposal), structure_fields(data if "sheets" in data else previous),
                             ["sheets"])
            else:
                if "expected_version" not in data:
                    raise HTTPException(428, "请先读取当前版本")
                rows = service._list(scope)
                latest = rows[-1]["id"] if rows else None
                expected = data.pop("expected_version")
            if latest != expected:
                fields = (["require_second_review"] if scope == "control_settings" else
                          ["name", "bindings", "scopes", "policies", "account_map_id", "reporting_profile"])
                submitted = {"policies": {}, "scopes": {}, "name": "财务分析口径", **data}
                conflict(latest, expected, rows[-1] if rows else {}, submitted, fields)
            result = execute(user, task_id, command, data)
    elif command == "dashboard-read":
        # Only a sealed window can schedule automatic work. Reading never starts a job.
        result = FinanceStore(task, actor=user.actor).dashboard_read(data, plan_recompute=False)
    elif command == "dashboard-save":
        from .collaboration import apply_board_edit
        result = apply_board_edit(task, user, data)
    else:
        result = execute(user, task_id, command, data)
    if command == "dashboard-read":
        result["recompute"] = {"ready": 0, "trigger": "sealed_window"}
    if command == "finance-controls-list":
        settings = FinanceStore(task, actor=user.actor)._list("control_settings")
        from foundry.workspace_policy import read
        result["settings"].update(version=settings[-1]["id"] if settings else None,
                                  workspace_required=read(user.var, "approval")["require_second_review"],
                                  member_id=user.id, can_confirm=user.role == "manager" and user.actor == "manager")
    if command not in READS:
        from foundry.web.audit import record
        record(user, command, task_id, {"record_id": result.get("id") if isinstance(result, dict) else None})
    if command in {"dashboard-save", "dashboard-recompute"}:
        from foundry.notifications import publish_event
        publish_event(user, active(user, task_id), "recomputed" if command == "dashboard-recompute"
                      else "dashboard_accepted", result.get("dashboard") or result)
    return result
