"""Task/session scoped finance business commands."""

from __future__ import annotations

import json
from pathlib import Path

from foundry.analysis_cli import _json, _reject_reserved_dataset_kind, _uploaded_path
from foundry.analysis_data import json_value
from foundry.context import resolve_context
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.finance_files import FinanceFiles
from foundry.source_refresh import SourceRefreshService, SourceScope

OPERATIONS = {
    "prepayment-run": "prepayment_run",
    "prepayment-threshold-propose": "prepayment_threshold_propose",
    "collection-variance-run": "collection_variance_run",
    "property-stress-run": "property_stress_run",
    "roll-rate-run": "roll_rate_run",
    "collection-effort-run": "collection_effort_run",
    "prepayment-threshold-confirm": "prepayment_threshold_confirm",
    "data-issues-read": "data_issues_read",
    "data-issue-draft-note": "data_issue_draft_note",
    "data-issue-accept": "data_issue_accept",
    "finance-basis-propose": "finance_basis_propose",
    "finance-basis-confirm": "finance_basis_confirm",
    "owner-aging-run": "owner_aging_run",
    "provision-policy-propose": "provision_policy_propose",
    "provision-policy-confirm": "provision_policy_confirm",
    "finance-transaction-review-prepare": "finance_transaction_review_prepare",
    "finance-transaction-review-save": "finance_transaction_review_save",
    "finance-transaction-review-revoke": "finance_transaction_review_revoke",
    "analysis-requirements-save": "analysis_requirements_save",
    "analysis-requirements-list": "analysis_requirements_list",
    "finance-context-save": "save_context",
    "finance-profile-confirm": "finance_profile_confirm",
    "finance-profile-revoke": "finance_profile_revoke",
    "finance-profile-status": "finance_profile_status",
    "finance-rule-epoch-advance": "finance_rule_epoch_advance",
    "finance-rule-epoch-list": "finance_rule_epoch_list",
    "finance-map-save": "save_account_map",
    "finance-metric-save": "save_metric_definition",
    "run-metric": "run_metric",
    "explain-variance": "explain_variance",
    "drilldown-fact": "drilldown_fact",
    "open-source-locator": "open_source_locator",
    "prepare-explanation": "prepare_explanation",
    "validate-explanation": "validate_explanation",
    "save-explanation-draft": "save_explanation_draft",
    "finance-background-save": "finance_background_save",
    "finance-background-list": "finance_background_list",
    "finance-adjustment-save": "finance_adjustment_save",
    "finance-adjustment-list": "finance_adjustment_list",
    "finance-adjustment-confirm": "finance_adjustment_confirm",
    "report-template-list": "report_template_list",
    "report-template-publish": "report_template_publish",
    "report-template-apply": "report_template_apply",
    "chart-deliverable-save": "chart_deliverable_save",
    "chart-deliverable-open": "chart_deliverable_open",
    "chart-deliverable-list": "chart_deliverable_list",
    "dashboard-read": "dashboard_read",
    "dashboard-repair-read": "dashboard_repair_read",
    "dashboard-repair-propose": "dashboard_repair_propose",
    "dashboard-save": "dashboard_save",
    "dashboard-propose": "dashboard_propose",
    "dashboard-recompute": "dashboard_recompute",
    "answer-cards": "answer_cards",
    "month-brief-word": "month_brief_word",
    "analysis-circle-select": "analysis_circle_select",
    "structure-proposal-list": "structure_proposal_list",
    "structure-proposal-confirm": "structure_proposal_confirm",
    "structure-confirmation-list": "structure_confirmation_list",
    "structure-acknowledge": "structure_acknowledge",
    "structure-reject": "structure_reject",
    "structure-withdraw": "structure_withdraw",
    "structure-template-list": "structure_template_list",
    "structure-template-disable": "structure_template_disable",
    "finance-scenario-save": "save_scenario",
    "finance-scenario-run": "run_scenario",
    "contract-to-cash-run": "contract_to_cash_run",
    "finance-controls-propose": "finance_controls_propose",
    "finance-controls-sources": "finance_controls_sources",
    "finance-controls-preview": "finance_controls_preview",
    "finance-controls-save": "finance_controls_save",
    "finance-controls-confirm": "finance_controls_confirm",
    "finance-controls-retire": "finance_controls_retire",
    "finance-controls-run": "finance_controls_run",
    "finance-controls-list": "finance_controls_list",
    "finance-control-settings-save": "finance_control_settings_save",
    "finance-control-disposition-save": "finance_control_disposition_save",
    "finance-control-disposition-review": "finance_control_disposition_review",
    "finance-control-finding-save": "finance_control_finding_save",
    "finance-control-confirmation-sheet": "finance_control_confirmation_sheet",
    "report-review": "report_review",
}
FILE_OPERATIONS = {f"workbook-{name}": name for name in ("inspect", "bind", "read", "preview", "apply")}
FILE_OPERATIONS["workbook-range-preview"] = "range_preview"
FILE_OPERATIONS["workbook-sheet-preview"] = "sheet_preview"
FILE_OPERATIONS["workbook-health"] = "health"
FILE_OPERATIONS.update({
    "workbook-rollforward-preview": "rollforward_preview",
    "workbook-rollforward-apply": "rollforward_apply",
    "workbook-rollforward-templates": "rollforward_templates",
    "workbook-rollforward-template-save": "rollforward_template_save",
    # Desktop only: main adds the save dialog's destination; not on finance:call.
    "workbook-rollforward-export": "rollforward_export",
})
OPERATIONS["finance-completion-recover"] = "recover_completion_draft"
LIST_COMMANDS = {
    "list-finance-context",
    "finance-source-list",
    "finance-completion-recoveries",
    "finance-readiness",
    "finance-close-status",
    "month-brief",
}
COMPLETION_COMMANDS = {"finance-completion-begin", "finance-completion-status", "finance-completion-stop"}
MASTER_MAP_TASK_COMMANDS = {
    "master-map-state",
    "master-map-propose",
    "master-map-confirm",
    "master-map-import",
    "master-map-export",
}
MASTER_MAP_TEMPLATE_COMMANDS = {
    "master-map-template-list",
    "master-map-template-rename",
    "master-map-template-disable",
    "master-map-template-delete",
    "master-map-template-settings",
}
MASTER_MAP_OPTIONAL_SPEC = {"master-map-state", "master-map-template-list"}
COMMANDS = {
    *LIST_COMMANDS,
    *OPERATIONS,
    *FILE_OPERATIONS,
    *COMPLETION_COMMANDS,
    *MASTER_MAP_TASK_COMMANDS,
    *MASTER_MAP_TEMPLATE_COMMANDS,
    "finance-source-refresh",
    "source-locator-preview-file",
    "dashboard-carry",
    "dashboard-snapshot",
    "finance-delivery-verify",
    "finance-public-text-verify",
}
# A whole report document (or a board laid out as a page) can outgrow an argv; these also read --spec-file.
SPEC_FILE_COMMANDS = {
    "save-explanation-draft",
    "report-review",
    "dashboard-snapshot",
    "finance-delivery-verify",
    "finance-public-text-verify",
    "master-map-propose",
}


def add_parsers(sub):
    for command in sorted(LIST_COMMANDS):
        sub.add_parser(command)
    for command in sorted(COMMANDS - LIST_COMMANDS):
        parser = sub.add_parser(command)
        if command in SPEC_FILE_COMMANDS:
            from foundry.analysis_cli import _spec_arg

            _spec_arg(parser)
        elif command in MASTER_MAP_OPTIONAL_SPEC:
            parser.add_argument("--spec", default="{}")
        else:
            parser.add_argument("--spec", required=True)
        if command in MASTER_MAP_TEMPLATE_COMMANDS:
            parser.add_argument("--sample", action="store_true", help="use the practice template shelf")
        if command == "save-explanation-draft":
            # Runtime-injected CLI coordinates, never model spec fields.
            parser.add_argument("--completion-operation")
            parser.add_argument("--completion-call-id")


def _refresh_source(context, spec, actor=None):
    if context.session_id:
        session = next(row for row in context.task.sessions() if row["session_id"] == context.session_id)
        if session.get("parent_session_id"):
            raise FoundryError("child sessions cannot refresh source snapshots beyond their inherited context")
    scope = spec.get("scope")
    if not isinstance(scope, dict):
        raise FoundryError("source refresh requires an explicit scope object")
    try:
        source_scope = SourceScope(**scope)
    except TypeError as exc:
        raise FoundryError("source scope requires source/tenant/ledger/organization/period/currency/cutoff fields") from exc
    if not isinstance(spec.get("path"), str) or not spec["path"].strip():
        raise FoundryError("source refresh requires an uploaded file path")
    _reject_reserved_dataset_kind(spec.get("metadata"))
    # A session files the refresh it would have filed from the snapshots it may read (SourceRefreshService.allowed).
    result = SourceRefreshService(context.task, allowed=set(context.snapshot_ids) if context.session_id else None).refresh_file(
        _uploaded_path(context, spec["path"]), scope=source_scope,
        product=spec.get("product", "file"), version=spec.get("version", "export"),
        name=spec.get("name"), metadata=spec.get("metadata"),
        file_identity_policy=spec.get("file_identity_policy", "snapshot_only"),
    )
    result = {**result, "effective_dataset_id": result.get("dataset_id") or result.get("prior_snapshot_id")}
    if result.get("dataset_id"):
        service = FinanceStore(
            context.task,
            session_id=context.session_id,
            actor=actor,
        )
        proposal = service.structure_propose(result["dataset_id"])
        if proposal is not None:
            result = {
                **result,
                "structure_proposal": {
                    "id": proposal["id"],
                    "revision": proposal["revision"],
                    "structure_state": service.dataset_structure_state(
                        result["dataset_id"]
                    ),
                },
            }
    if context.session_id:
        # Keep prior snapshots available for reproducible historic runs.
        # New calculations explicitly select the newly published dataset.
        row = context.task.update_session_context(
            context.session_id, snapshot_ids=list(dict.fromkeys([*context.snapshot_ids, result["effective_dataset_id"]])),
        )
        result = {**result, "context_revision": row["context_revision"]}
    return result


def _dispatch_master_map_template(args):
    from foundry.master_map_templates import MasterMapShelf, public_template, shelf_for
    from foundry.structure_records import MANAGER, resolve_source
    from foundry.task import TaskStore

    if getattr(args, "session", None):
        raise FoundryError(f"{args.cmd} 只能在经理窗口里执行，不能带 --session 调用")
    if resolve_source(getattr(args, "actor", "") or None) != MANAGER:
        raise FoundryError("只有经理可以管理项目对照表模板")
    spec = _json(getattr(args, "spec", "{}") or "{}", "master map template spec")
    var_root = Path(args.var)
    if getattr(args, "sample", False):
        shelf = MasterMapShelf(var_root, sample=True)
    elif getattr(args, "task", None):
        task = TaskStore(var_root).get(args.task)
        shelf = shelf_for(task)
    elif isinstance(spec.get("sample"), bool):
        shelf = MasterMapShelf(var_root, sample=spec["sample"])
    else:
        shelf = MasterMapShelf(var_root, sample=False)

    if args.cmd == "master-map-template-list":
        return {
            "sample": shelf.sample,
            "templates": [public_template(shelf, header, include_settings=True) for header in shelf.list()],
        }
    template_id = str(spec.get("template_id") or "").strip()
    if not template_id:
        raise FoundryError(f"{args.cmd} 需要提供 template_id")
    if args.cmd == "master-map-template-rename":
        header = shelf.rename(template_id, spec.get("name"), spec.get("scope"))
        return public_template(shelf, header, include_settings=True)
    if args.cmd == "master-map-template-disable":
        disabled = spec.get("disabled", True)
        if not isinstance(disabled, bool):
            raise FoundryError("disabled 必须是布尔值")
        header = shelf.set_disabled(template_id, disabled=disabled)
        return public_template(shelf, header, include_settings=True)
    if args.cmd == "master-map-template-delete":
        return shelf.delete(template_id)
    if "settings" not in spec:
        raise FoundryError("master-map-template-settings 需要提供 settings 对象")
    header = shelf.save_settings(template_id, spec.get("settings"))
    return public_template(shelf, header, include_settings=True)


def _dispatch_master_map_task(args, context):
    from foundry.master_map import MasterMapStore
    from foundry.master_map_excel import export_master_map_excel, import_master_map_excel

    store = MasterMapStore(
        context.task,
        snapshot_ids=context.snapshot_ids if context.session_id else None,
        session_id=context.session_id,
        actor=getattr(args, "actor", "") or None,
    )
    if args.cmd == "master-map-state":
        return store.state(_json(getattr(args, "spec", "{}") or "{}", "master map state spec"))
    if args.cmd == "master-map-propose":
        return store.propose(_json_spec(args, "master map propose spec"))
    if context.session_id:
        raise FoundryError(f"{args.cmd} 只能在经理窗口里执行，不能带 --session 调用")
    spec = _json(args.spec, "master map spec")
    if args.cmd == "master-map-confirm":
        return store.confirm(spec)
    if args.cmd == "master-map-import":
        return import_master_map_excel(store, spec)
    return export_master_map_excel(store, spec)


def dispatch(args):
    if args.cmd not in COMMANDS:
        return False
    result = execute(args)
    if args.cmd == "source-locator-preview-file":
        print(result)
        return True
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return True


def execute(args):
    """Run a validated operation without touching process-global stdout."""
    if args.cmd not in COMMANDS:
        raise FoundryError("unsupported operation")
    if args.cmd in MASTER_MAP_TEMPLATE_COMMANDS:
        result = _dispatch_master_map_template(args)
        return json_value(result)
    context = resolve_context(Path(args.var), session_id=args.session or None, task_id=args.task or None)
    if context.task is None:
        raise FoundryError("finance analysis requires a task")
    if args.cmd in MASTER_MAP_TASK_COMMANDS:
        result = _dispatch_master_map_task(args, context)
        return json_value(result)
    service = FinanceStore(context.task, snapshot_ids=context.snapshot_ids if context.session_id else None,
                           session_id=context.session_id, context_revision=context.context_revision,
                           actor=getattr(args, "actor", "") or None)
    if args.cmd == "finance-public-text-verify":
        from foundry.finance_delivery_verification import verify_public_text
        result = verify_public_text(service, _json_spec(args, "public text verification spec"))
    elif args.cmd == "finance-delivery-verify":
        from foundry.finance_delivery_verification import verify_delivery
        result = verify_delivery(service, _json_spec(args, "delivery verification spec"))
    elif args.cmd == "finance-completion-recoveries":
        if context.session_id:
            raise FoundryError("completion recovery requires the task editor")
        from foundry.finance_completion_operations import list_completion_recoveries
        result = list_completion_recoveries(context.task)
    elif args.cmd in COMPLETION_COMMANDS:
        if not context.session_id:
            raise FoundryError("completion operations require a registered runtime session")
        from foundry.finance_completion_operations import CompletionOperationStore
        operations = CompletionOperationStore(context.task, context.session_id, context.snapshot_ids)
        spec = _json(args.spec, "completion runtime spec")
        if args.cmd == "finance-completion-begin":
            result = operations.begin(spec.get("request_key"), policy=spec.get("policy"))
        elif args.cmd == "finance-completion-status":
            result = operations.get(spec.get("operation_id"))
        else:
            result = operations.stop(spec.get("operation_id"), spec.get("reason"))
    elif args.cmd == "save-explanation-draft" and getattr(args, "completion_operation", None):
        if not context.session_id or not args.completion_call_id:
            raise FoundryError("runtime completion save requires session and call id")
        result = service.save_completion_draft(
            args.completion_operation, args.completion_call_id,
            _json_spec(args, "finance spec"),
        )
    elif args.cmd == "save-explanation-draft" and getattr(args, "completion_call_id", None):
        raise FoundryError("completion call id requires an operation")
    elif args.cmd == "list-finance-context":
        result = service.list_finance_context()
    elif args.cmd == "finance-readiness":
        result = service.finance_readiness({})
    elif args.cmd == "finance-close-status":
        result = service.finance_close_status({})
    elif args.cmd == "month-brief":
        result = service.month_brief({})
    elif args.cmd == "finance-source-list":
        # A session reads each batch with the prior it reads it with (SourceRefreshService.batches_in_view).
        batches = SourceRefreshService(context.task, allowed=set(context.snapshot_ids) if context.session_id else None
                                       ).batches_in_view()
        if context.session_id:
            batches = [row for row in batches if (row.get("dataset_id") or row.get("prior_snapshot_id")) in context.snapshot_ids]
        result = {"batches": batches}
    elif args.cmd == "finance-source-refresh":
        result = _refresh_source(
            context, _json(args.spec, "source refresh spec"), getattr(args, "actor", "") or None
        )
    elif args.cmd == "source-locator-preview-file":
        from foundry.finance_locators import stage_source_locator_preview
        return str(stage_source_locator_preview(service, _json(args.spec, "finance spec")))
    elif args.cmd == "dashboard-carry":
        # Reads another task's board, so it takes the store of tasks, not a session's files.
        if context.session_id:
            raise FoundryError("only the manager carries a dashboard over")
        from foundry.task import TaskStore

        result = service.dashboard_carry(_json(args.spec, "finance spec"), tasks=TaskStore(Path(args.var)))
    elif args.cmd == "dashboard-snapshot":
        # Desktop only: the page comes from main's own renderer and the file goes where the manager chose.
        if context.session_id:
            raise FoundryError("only the manager exports the dashboard")
        from foundry.dashboard_snapshot import save

        result = save(context.task, _json_spec(args, "dashboard snapshot"), actor=getattr(args, "actor", "") or None)
    elif args.cmd in FILE_OPERATIONS:
        files = FinanceFiles(context.task, snapshot_ids=context.snapshot_ids if context.session_id else None,
                             session_id=context.session_id, actor=getattr(args, "actor", "") or None)
        result = getattr(files, FILE_OPERATIONS[args.cmd])(_json(args.spec, "workbook spec"))
    else:
        result = getattr(service, OPERATIONS[args.cmd])(
            _json_spec(args, "finance spec") if args.cmd in SPEC_FILE_COMMANDS else _json(args.spec, "finance spec")
        )
    return json_value(result)


def _json_spec(args, label):
    from foundry.analysis_cli import _json_spec as read_json_spec

    return read_json_spec(args, label)
