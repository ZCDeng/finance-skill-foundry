"""Build AgentScope tools from the public roster, with per-call session authority."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from agentscope.message import TextBlock, ToolResultState
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool, ToolBase, ToolChunk
from jsonschema import Draft202012Validator

from foundry import analysis_cli, context as contexts
from foundry.analysis import AnalysisStore, _inherited_fields
from foundry.analysis_data import json_value
from foundry.analysis_jobs import JobStore
from foundry.context import CallContext
from foundry.errors import FoundryError
from foundry.window import WindowStore

from . import builtins, scenes
from .subagents import Delegate, Subagents

_CHILD = {"child", "childTools"}
_RUNTIME = {"analysis-delegate", "analysis-job-cancel", "analysis-job-retry"}
_SAVE = "save_explanation_draft"
_CAPTURE = {_SAVE, "finance_scenario_run", "prepare_explanation"}


def _authorize(var_root: Path, session_id: str, seat: str) -> CallContext:
    if not session_id or not session_id.strip():
        raise FoundryError("a registered session is required")
    ctx = contexts.resolve_context(var_root, session_id=session_id)
    if (ctx.task is None or ctx.session_id != session_id or ctx.context_revision is None
            or not isinstance(ctx.snapshot_ids, tuple)):
        raise FoundryError("incomplete session context")
    row = next(row for row in ctx.task.sessions() if row["session_id"] == session_id)
    expected = "analysis" if seat in _CHILD else "followup" if seat == "f3" else seat
    # Period follow-ups may also inherit a previous window registration.
    child = expected == "analysis" and bool(row.get("parent_session_id"))
    if row["role"] != expected or child != (seat in _CHILD):
        raise FoundryError("seat does not match the registered session")
    bound = scenes.active_context.get()
    if bound and expected == "analysis":
        scenes.validate_turn(var_root, session_id)
        ceiling = set(bound["snapshotIds"])
        ctx = replace(ctx, snapshot_ids=tuple(s for s in ctx.snapshot_ids if s in ceiling))
    return ctx


def _state(ctx: CallContext, service: AnalysisStore):
    """Use the CLI's session visibility rules, including indirect draft evidence."""
    from foundry.source_refresh import snapshots_in_view

    allowed = set(ctx.snapshot_ids)
    cache, drafts, versions = {}, {}, {}
    result = service.state(allowed, cache=cache)
    result["datasets"] = snapshots_in_view(
        service, [d for d in result["datasets"] if d["id"] in allowed], allowed, cache=cache,
    )
    for field in ("analyses", "runs", "evidence_checks"):
        result[field] = [item for item in result[field] if set((item.get("bindings") or {}).values()) <= allowed]
    runs = {r["id"] for r in result["runs"]}
    result["evidence_checks"] = [
        c for c in result["evidence_checks"] if (c.get("location") or {}).get("run_id") in runs
    ]
    visible = [d for d in result["drafts"] if set(d["run_ids"]) <= runs
               and analysis_cli._draft_visible(ctx, service, d, drafts)]
    view = dict(readable_ids={d["id"] for d in visible}, versions=versions, cache=cache)
    result["completions"] = [
        r for r in service.completions_in_view(result["completions"], allowed, **view) if r is not None
    ]
    result["drafts"] = [service.draft_in_view(d, allowed, **view) for d in visible]
    result["context"] = dict(session_id=ctx.session_id, context_revision=ctx.context_revision,
                             snapshot_ids=list(ctx.snapshot_ids), workspace_id=ctx.workspace_id)
    return result


def _draft(ctx: CallContext, service: AnalysisStore, spec: dict):
    from foundry.report_visuals import materialize_document

    if spec.get("review_status", "unreviewed") != "unreviewed":
        raise FoundryError("only the manager may record a professional review")
    parent = analysis_cli._parent_draft(ctx, service, spec.get("parent_id"))
    analysis_cli._bound_evidence(ctx, service, spec)
    analysis_cli._bound_requirements(ctx, service, spec)
    inherited = _inherited_fields(spec, parent) & {"body"}
    document = spec.get("document")
    if document is None and "body" not in spec:
        document = parent.get("document")
    if document is not None:
        document, extra, _ = materialize_document(
            service, document, authorize=lambda bindings: analysis_cli._bound(ctx, bindings),
        )
        runs = spec.get("run_ids", parent.get("run_ids", []))
        spec = {**spec, "document": document, "run_ids": list(dict.fromkeys([*runs, *extra]))}
    for run in spec.get("run_ids", []):
        analysis_cli._bound(ctx, service.get_run(run)["bindings"])
    for claim in spec.get("claims", []):
        if claim.get("dataset_id"):
            analysis_cli._bound(ctx, {"source": claim["dataset_id"]})
        if claim.get("run_id"):
            analysis_cli._bound(ctx, service.get_run(claim["run_id"])["bindings"])
    allowed, cache = set(ctx.snapshot_ids), {}
    draft = service.save_draft(spec, _allowed=allowed, _inherited=inherited, _cache=cache)
    return service.draft_in_view(draft, allowed, cache=cache)


def _analysis(ctx: CallContext, name: str, args: dict):
    from foundry.source_refresh import snapshots_in_view

    service = AnalysisStore(ctx.task)
    allowed = set(ctx.snapshot_ids)
    identity = dict(session_id=ctx.session_id, context_revision=ctx.context_revision)
    spec = args.get("spec", {})
    if name == "analysis-state":
        return _state(ctx, service)
    if name == "analysis-refresh":
        if scenes.active_context.get():
            return dict(task_id=ctx.task_id, session_id=ctx.session_id,
                        context_revision=ctx.context_revision, snapshot_ids=list(ctx.snapshot_ids),
                        notice="本轮引用范围已固定。要使用新资料，请在下一轮重新选择。")
        ids = [r["id"] for r in service.published_datasets()]
        row = ctx.task.update_session_context(ctx.session_id, snapshot_ids=ids)
        return dict(task_id=ctx.task_id, session_id=ctx.session_id, context_revision=row["context_revision"],
                    snapshot_ids=row["snapshot_ids"])
    if name == "dataset-add":
        metadata = args.get("meta", {})
        analysis_cli._reject_reserved_dataset_kind(metadata)
        result = service.add_dataset(analysis_cli._uploaded_path(ctx, args["path"]),
                                     name=args["name"], metadata=metadata, allowed=allowed)
        if not result.get("duplicate_of") and scenes.active_context.get():
            result["notice"] = "新资料已归档，请在下一轮重新选择后使用。"
        elif not result.get("duplicate_of"):
            row = ctx.task.update_session_context(ctx.session_id, snapshot_ids=[*ctx.snapshot_ids, result["id"]])
            result["context_revision"] = row["context_revision"]
            result["structure_proposal"] = analysis_cli._propose_structure(ctx, result, "assistant")
        return result
    if name in ("dataset-read", "dataset-display-rename"):
        dataset = args["dataset"]
        analysis_cli._bound(ctx, {"data": dataset})
        if name == "dataset-display-rename":
            service.rename_dataset_display(dataset, args["name"])
        return snapshots_in_view(service, [service.read_dataset(dataset)], allowed)[0]
    if name in ("analysis-save", "analysis-script"):
        analysis_cli._bound(ctx, spec.get("bindings", {}))
        analysis_cli._bound_requirements(ctx, service, spec)
        if name == "analysis-script":
            return service.run_script(spec, allowed=allowed, **identity)
        if spec.get("parent_id"):
            analysis_cli._named_analysis(ctx, service, spec["parent_id"])
        return service.save_analysis(spec, **identity)
    if name in ("analysis-run", "analysis-method-save"):
        saved = analysis_cli._named_analysis(ctx, service, args["analysis"])
        if name == "analysis-method-save":
            return service.save_method(args["analysis"], args["name"])
        analysis_cli._bound_requirements(ctx, service, service.analysis_in_view(saved, allowed))
        return service.run_analysis(args["analysis"], allowed=allowed, **identity)
    if name == "analysis-method-apply":
        analysis_cli._bound(ctx, args["bindings"])
        return service.apply_method(args["method"], args["bindings"], question=args.get("question"),
                                    parameters=args.get("parameters", []), **identity)
    if name == "analysis-draft":
        return _draft(ctx, service, spec)
    if name == "analysis-export":
        analysis_cli._named_draft(ctx, service, args["draft"])
        return service.export_draft(args["draft"], args["format"], mode=args.get("mode", "management"),
                                    allowed=allowed)
    if name == "analysis-script-start":
        return JobStore(ctx.task).create(ctx, "script", spec)
    if name == "analysis-jobs":
        return JobStore(ctx.task).list(session_id=ctx.session_id)
    if name == "analysis-job-output":
        return JobStore(ctx.task).refresh(args["job"], session_id=ctx.session_id)
    if name == "method-resource":
        from foundry.method_skills import read_method_resource
        return read_method_resource(args["skill"], args["resource"])
    raise FoundryError(f"unsupported analysis tool {name}")


def _finance(ctx: CallContext, command: str, args: dict):
    from foundry.finance_cli import FILE_OPERATIONS, OPERATIONS, _refresh_source
    from foundry.finance_files import FinanceFiles
    from foundry.finance_service import FinanceStore

    scope = dict(snapshot_ids=ctx.snapshot_ids, session_id=ctx.session_id, actor="assistant")
    spec = args.get("spec", {})
    if command in FILE_OPERATIONS:
        return getattr(FinanceFiles(ctx.task, **scope), FILE_OPERATIONS[command])(spec)
    if command in ("master-map-state", "master-map-propose"):
        from foundry.master_map import MasterMapStore
        store = MasterMapStore(ctx.task, **scope)
        return store.state(spec) if command == "master-map-state" else store.propose(spec)
    if command == "finance-source-refresh":
        return _refresh_source(ctx, spec, actor="assistant")
    if command == "finance-source-list":
        from foundry.source_refresh import SourceRefreshService
        batches = SourceRefreshService(ctx.task, allowed=set(ctx.snapshot_ids)).batches_in_view()
        return {"batches": [r for r in batches
                            if (r.get("dataset_id") or r.get("prior_snapshot_id")) in ctx.snapshot_ids]}
    # Collection variance and staffing use FinanceStore, not the detail importer.
    billing_commands = {
        "detail-list": lambda store: store.list(),
        "detail-propose": lambda store: store.propose(args["detail_id"], args["mapping"]),
        "collection-caliber": lambda store: store.caliber(),
        "collection-caliber-propose": lambda store: store.caliber_propose(spec.get("params"), spec.get("note", "")),
        "collection-run": lambda store: store.collection_run(spec),
        "collection-run-read": lambda store: store.read_run(args["run_id"]),
    }
    if command in billing_commands:
        from foundry.billing_detail import BillingDetailStore
        billing = BillingDetailStore(ctx.task, actor="assistant", session_id=ctx.session_id)
        return billing_commands[command](billing)
    service = FinanceStore(ctx.task, context_revision=ctx.context_revision, **scope)
    if command == "list-finance-context":
        return service.list_finance_context()
    if command == "finance-readiness":
        return service.finance_readiness({})
    if command == "month-brief":
        return service.month_brief({})
    if command == "save-explanation-draft":
        from foundry.agent_server.agent import current_tool_call
        from foundry.finance_completion_operations import CompletionOperationStore

        reserved = {"intent", "revision", "call_id", "completion_operation", "completion_revision", "completion_call_id"}
        if reserved.intersection(spec) or any(key.startswith(("_", "$")) for key in spec):
            raise FoundryError("completion authority belongs to the runtime")
        service._reject_completion_authority(spec)
        try:
            request_key, call_id = current_tool_call()
        except LookupError:
            raise FoundryError("completion requires an active assistant tool call") from None
        operations = CompletionOperationStore(ctx.task, ctx.session_id, ctx.snapshot_ids)
        operation_id = operations.begin(request_key)["id"]
        return service.save_completion_draft(operation_id, call_id, spec)
    return getattr(service, OPERATIONS[command])(spec)


def _period_inputs(ctx, args):
    from foundry.cli import DEFAULT_KEYS, _named_arg

    def source(value):
        return analysis_cli._uploaded_path(ctx, value) if value else None

    named = args.get("named", "")
    if named and not named.lstrip().startswith(("[", "{")):
        named = str(source(named))
    tables, defaults = _named_arg(named)
    if tables is not None:
        tables = [{**item, "path": str(source(item["path"]))} for item in tables]
    return dict(named=tables, drop_dir=source(args.get("dropDir")),
                **{k: source(args.get(k) or defaults.get(k)) for k in DEFAULT_KEYS})


def _period(ctx: CallContext, name: str, args: dict):
    from foundry.brief import emit_brief
    from foundry.query import query_locked
    from foundry.questions import record_questions
    from foundry.references import record_reference

    def register(window):
        with window:
            window.bind_task(ctx.task_id)
            ctx.task.bind_window(window.id, reason="initial" if name == "create" else "reimport")
            ctx.task.update_session_context(ctx.session_id, window_id=window.id)
            return {"window_id": window.id, "text": window.id}

    def payload(value):
        if not value.lstrip().startswith(("[", "{")):
            value = analysis_cli._uploaded_path(ctx, value).read_text(encoding="utf-8")
        return json.loads(value)

    if name == "create":
        return register(WindowStore(ctx.task.store.var_root).create())
    window = ctx.window
    if window is None:
        raise FoundryError("session has no bound window")
    if name == "import":
        return window.import_tables(**_period_inputs(ctx, args))
    if name == "re-import":
        return register(window.reimport(**_period_inputs(ctx, args)))
    if name == "lock":
        return window.lock()
    if name == "record-questions":
        record_questions(window, payload(args["questions"]))
        return {"window_id": window.id}
    filed, text = [], ""
    if name == "record-reference":
        refs = payload(args["references"])
        record_reference(window, [refs] if isinstance(refs, dict) else refs,
                         session_id=ctx.session_id, filed=filed)
    elif name == "emit-brief":
        text = emit_brief(window, session_id=ctx.session_id, filed=filed)
    elif name in ("query-locked", "workpaper"):
        target = args.get("briefWindow") or args.get("window") or window.id
        if target != window.id and target not in {r["window_id"] for r in ctx.task.windows()}:
            raise FoundryError("window is outside this task")
        # Own the actual addressed connection, including on query refusal.
        with window.store.get(target) as addressed:
            if addressed.task_id != ctx.task_id:
                raise FoundryError("window is outside this task")
            if name == "workpaper":
                text = addressed.workpaper_path.read_text(encoding="utf-8")
            else:
                text = query_locked(
                    addressed, args["text"], required_table_ids=args["tables"].split(","),
                    split_by=args.get("splitBy"), question_id=args.get("questionId"),
                    brief_sha=args.get("briefSha"), session_id=ctx.session_id, filed=filed,
                )
    else:
        raise FoundryError(f"unsupported period tool {name}")
    return {"text": text, "filed": [item.as_receipt() for item in filed]}


def _chunk(text: str, metadata=None, *, failed=False):
    return ToolChunk(content=[TextBlock(text=text)], metadata=metadata or {},
                     state=ToolResultState.ERROR if failed else ToolResultState.SUCCESS)


def _project(name: str, result: Any):
    from foundry.model_result import project_tool_output

    raw = json.dumps(json_value(result), ensure_ascii=False, allow_nan=False)
    projection = project_tool_output(name, raw)
    metadata = dict(projection.get("metadata") or {})
    if name in _CAPTURE:
        # Only the independent verifier may set final_delivery. Do not derive
        # its evidence from the model's budgeted text or reparsed numbers.
        metadata["raw_json"] = raw
    if "truncation" in projection:
        metadata["truncation"] = projection["truncation"]
    return _chunk(projection["model_text"], metadata)


def build_tools(*, var_root: Path, session_id: str, seat: str, workspace: Path,
                delegate: Delegate | None = None, search: Callable | None = None,
                on_exit_plan: Callable | None = None) -> list[ToolBase]:
    """Register only this seat. The runner receives ChildRequest, search receives list[str]."""
    from foundry.tool_contracts import tools_for_seat

    contracts = tools_for_seat(seat)
    names = {c["name"] for c in contracts}
    if seat in _CHILD and (len(contracts) != 45 or len(names) != 45 or names & (_RUNTIME | builtins.AUTHOR_TOOLS | {
        "analysis-script-start", "dataset-add", "analysis-refresh", "analysis-draft",
        "analysis-export", "ask_user_question", _SAVE,
    })):
        raise FoundryError("invalid child roster")
    write_lock = asyncio.Lock()

    def authorize():
        return _authorize(var_root, session_id, seat)

    def child_tools(child_id):
        return build_tools(var_root=var_root, session_id=child_id, seat="child",
                           workspace=workspace, search=search)

    children = Subagents(delegate, child_tools)

    def local(contract, args):
        ctx = authorize()
        name = contract["name"]
        try:
            if name in builtins.AUTHOR_TOOLS:
                if seat != "author":
                    raise FoundryError("author seat required")
                result = builtins.author(ctx, workspace, name, args)
                return _chunk(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
            if name in builtins.COLLABORATION:
                if seat in _CHILD and name in ("create_goal", "update_goal"):
                    raise FoundryError("goal changes require a human request in the parent session")
                result = builtins.collaboration(ctx, name, args)
                return _chunk(json.dumps(result, ensure_ascii=False), result)
            if seat in ("period", "f3"):
                result = _period(ctx, name, args)
            elif "-" in name:
                result = _analysis(ctx, name, args)
            else:
                result = _finance(ctx, contract["command"], args)
            return _project(name, result)
        finally:
            if ctx.window is not None:
                ctx.window.close()

    def wrap(contract):
        name, schema = contract["name"], contract["parameters"]
        if name == "ask_user_question":
            return builtins.AskUserQuestion(contract, authorize)
        changes = contract.get("mutates_state", True) or name == _SAVE
        validator = Draft202012Validator(schema)

        async def execute(args, state):
            if args.keys() - schema.get("properties", {}).keys():
                raise FoundryError("unexpected tool arguments")
            error = next(validator.iter_errors(args), None)
            if error:
                raise FoundryError(f"invalid {name} arguments at {error.json_path}: {error.message[:400]}")
            if name in _RUNTIME or name in ("web_search", "skill"):
                ctx = await asyncio.to_thread(authorize)
                if name == "skill":
                    return _chunk(await builtins.load_skill(args["name"]))
                if name == "web_search":
                    queries = args["queries"]
                    if search is None or not 1 <= len(queries) <= 4 or not all(q.strip() for q in queries):
                        raise FoundryError("search requires a configured source and 1 to 4 queries")
                    value = await builtins.invoke(search, queries)
                    return _chunk(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
                result = await children.call(ctx, name, args, state)
                return await asyncio.to_thread(_project, name, result)
            if not changes:
                return await asyncio.to_thread(local, contract, args)
            # Cancelling to_thread does not stop its worker. Hold the mutex
            # until the domain write and its DuckDB cleanup have finished.
            worker = asyncio.create_task(asyncio.to_thread(local, contract, args))
            try:
                chunk = await asyncio.shield(worker)
            except asyncio.CancelledError:
                await asyncio.gather(worker, return_exceptions=True)
                raise
            if name == "exit_plan_mode" and on_exit_plan is not None:
                await builtins.invoke(on_exit_plan, args["plan"])
            return chunk

        async def run(**kwargs):
            state = kwargs.pop("_agent_state", None) if name in _RUNTIME else None
            try:
                if changes:
                    async with write_lock:
                        return await execute(kwargs, state)
                return await execute(kwargs, state)
            except (FoundryError, OSError, ValueError, TypeError, KeyError) as exc:
                return _chunk(str(exc), failed=True)

        return FunctionTool(
            run, name=name, description=contract["description"], input_schema=schema,
            is_state_injected=name in _RUNTIME, is_concurrency_safe=not changes,
            is_read_only=not changes, permission=PermissionDecision(PermissionBehavior.ALLOW, "Seat allowlist"),
        )

    return [wrap(c) for c in contracts if c["name"] != "web_search" or search is not None]
