"""The six read-only business analyses and their separately authorized manager decisions."""

from __future__ import annotations

import json
import re
import uuid
from datetime import date

import duckdb

from foundry import billing_quality, collection_budget, collection_effort, collection_variance
from foundry import prepayment_health, property_stress, roll_rates
from foundry.billing_detail import BillingDetailStore, check_detail_period, detail_version
from foundry.errors import FoundryError
from foundry.compute.billing_limits import billing_job
from foundry.finance_basis import confirmed_basis, current_window, require_operations
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.task import now_iso

TOOLS = ("quality", "advance", "gap", "stress", "migration", "resources")
OPERATIONS = frozenset(("advance", "gap", "stress", "resources"))


def _path(task, tool):
    if tool not in (*TOOLS, "thresholds"):
        raise FoundryError("未知收缴工具")
    root = BillingDetailStore(task).root / "toolkit"
    if root.is_symlink():
        raise FoundryError("不能使用符号链接保存收缴结果")
    root.mkdir(parents=True, exist_ok=True)
    return root / (tool + ".json")


def _read(task, tool, default=None):
    path = _path(task, tool)
    if path.is_symlink():
        raise FoundryError("不能读取符号链接")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _saved_run(task, tool, run_id):
    if not isinstance(run_id, str) or not re.fullmatch("[0-9a-f]{32}", run_id):
        raise FoundryError("收缴运行编号无效")
    path = _path(task, tool).with_name(f"{tool}-{run_id}.json")
    if path.is_symlink() or not path.is_file():
        raise FoundryError("该次收缴结果不存在")
    run = json.loads(path.read_text())
    if run.get("id") != run_id or run.get("tool") != tool or run.get("task_id", task.id) != task.id:
        raise FoundryError("该次收缴结果与所选工具不符")
    return run


def state(task, tool, *, window_id=None, run_id=None):
    if tool not in TOOLS:
        raise FoundryError("未知收缴工具")
    from foundry.finance_basis import basis_state
    from foundry.period_result import PeriodResultStore

    last = _saved_run(task, tool, run_id) if run_id else _read(task, tool)
    historical = False
    if window_id:
        window = PeriodResultStore(task.store.var_root).resolve(window_id)
        if task.id != window["task_id"] and task.meta().get("period_result_id") != window_id:
            raise FoundryError("该专题没有引用所选期间")
        historical = not window.get("sample") and task.meta().get("period_result_id") != window_id
        if last and (last.get("period_result_id") or last["result"].get("window_id")) != window_id:
            if run_id:
                raise FoundryError("所选版本与该次收缴结果不符")
            index = _path(task, tool).with_name(f"{tool}-window-{window_id}.json")
            last = _saved_run(task, tool, json.loads(index.read_text())["id"]) if index.is_file() else None
            if last and last.get("period_result_id") != window_id:
                raise FoundryError("该次运行未绑定到所选版本")
    if last and tool in OPERATIONS:
        basis = basis_state(task, window) if window_id else confirmed_basis(task, required=False)
        last["basis_outdated"] = last.get("finance_basis_id") != (basis or {}).get("id")
    standing = BillingDetailStore(task).caliber()
    return dict(
        last=last,
        caliber=standing["effective"],
        caliber_version=(standing["confirmed"] or {}).get("version"),
        thresholds=[] if historical else _read(task, "thresholds", []),
        budget={} if historical else collection_budget.summary(task),
        scenarios=property_stress.SCENARIOS,
        forecasts=property_stress.forecasts(task) if tool == "stress" and not historical else [],
        stages=collection_effort.STAGES,
        bands=roll_rates.BANDS,
    )


def _thresholds(task, spec, actor, user_id):
    with exclusive(task.lock_path, timeout=10):
        history = _read(task, "thresholds", [])
        if spec["action"] == "propose":
            values = prepayment_health.thresholds(spec.get("values"))
            history.append(
                dict(
                    version=len(history) + 1,
                    values=values,
                    status="proposed",
                    by=user_id or actor,
                    at=now_iso(),
                )
            )
        else:
            if actor != "manager":
                raise FoundryError("只有经理可以确认预收阈值")
            if (
                not history
                or history[-1]["status"] != "proposed"
                or history[-1]["version"] != spec.get("version")
            ):
                raise FoundryError("请检查最新的阈值提案版本")
            history[-1].update(status="confirmed", confirmed_by=user_id or actor, confirmed_at=now_iso())
        write_json_atomic(_path(task, "thresholds"), history)
        return history[-1]


def _active_thresholds(task):
    return next((r for r in reversed(_read(task, "thresholds", [])) if r["status"] == "confirmed"), {})


def input_stamp(task, tool, spec):
    """Same dependencies at execution, when referencing a run and on a manager replay."""
    from foundry.data_issues import template_version

    stamp = require_operations(task) if tool in OPERATIONS else {}
    if not stamp.get("period_result_id") and (window := current_window(task)):
        stamp["period_result_id"] = window["id"]
    store, metas, params, previous, key = billing_quality.inputs(task, spec)
    check_detail_period(task, metas)
    stamp.update(
        task_id=task.id,
        as_of=params["as_of"],
        detail_ids={k: v["id"] for k, v in metas.items()},
        detail_version=detail_version(metas),
        data_version=key,
        caliber_version=(store.caliber()["confirmed"] or {}).get("version"),
    )
    if tool == "quality" and previous:
        stamp["comparison_version"] = detail_version({"receivable": previous})
    if tool == "advance":
        stamp["threshold_version"] = _active_thresholds(task).get("version")
    if tool == "gap" and spec.get("comparison") == "budget":
        _, stamp["budget_version"] = collection_budget.confirmed_input(task, params["as_of"])
    if tool == "resources" and not spec.get("options"):
        stamp["cost_version"] = template_version(task, "催收成本与回收率")
    return stamp, metas, params


def check_stamp(record, stamp):
    for key, value in stamp.items():
        if key not in record or record[key] != value:
            source = {
                "period_result_id": "期间版本", "finance_basis_id": "财务基数",
                "budget_version": "收缴预算", "cost_version": "催收成本表",
                "caliber_version": "收缴口径", "threshold_version": "预收阈值",
            }.get(key, "收费明细或口径")
            raise FoundryError(f"{source}已变化或缺少版本记录，请重新测算")


@billing_job()
def execute(task, tool, spec, *, actor, user_id="", window_id=None):
    if tool not in TOOLS or not isinstance(spec, dict):
        raise FoundryError("收缴工具或输入不正确")
    if window_id is not None and (current_window(task) or {}).get("id") != window_id:
        raise FoundryError("期间版本已变化，请重新读取")
    action = spec.get("action", "run")
    if tool == "advance" and action in ("propose", "confirm"):
        return _thresholds(task, spec, actor, user_id)
    if tool == "migration" and action == "propose":
        last = _read(task, tool)
        if not last or last["id"] != spec.get("id"):
            raise FoundryError("迁徙率结果已更新，请重新读取")
        return roll_rates.submit_proposal(task, last, period=spec.get("period"), actor=user_id or actor)
    if tool == "quality" and action == "classify":
        if actor != "manager":
            raise FoundryError("只有经理可以确认费项分类和允许差额")
        store = BillingDetailStore(task, actor=actor)
        return store.caliber_confirm(
            params={
                **store.caliber()["effective"],
                "fee_classes": spec.get("fee_classes"),
                "ledger_tolerance": spec.get("ledger_tolerance", "0"),
            }
        )
    if action != "run":
        raise FoundryError("不支持的工具操作")
    existing = None
    if tool in ("stress", "resources") and actor != "manager":
        allowed = {"action", "approved_id"} if tool == "stress" else {"action", "as_of"}
        if set(spec) - allowed:
            raise FoundryError("情景参数、催收预算、成本与回收率须由经理填写")
        existing = _read(task, tool, {})
        if (existing.get("actor") != "manager"
                or (tool == "stress" and existing.get("id") != spec.get("approved_id"))
                or spec.get("as_of", existing.get("as_of")) != existing.get("as_of")):
            raise FoundryError("只能复核经理已保存的同一统计日情景")
        spec = existing["inputs"]
    stamp, metas, params = input_stamp(task, tool, spec)
    if existing:
        check_stamp(existing, stamp)
    try:
        if tool == "advance":
            active = _active_thresholds(task)
            result = prepayment_health.run(task, spec, active.get("values", {}))
            result["threshold_version"] = active.get("version")
        else:
            runner = {
                "quality": billing_quality.quality,
                "gap": collection_variance.run,
                "stress": property_stress.run,
                "migration": roll_rates.run,
                "resources": collection_effort.run,
            }[tool]
            result = runner(task, spec)
    except duckdb.Error as exc:
        raise FoundryError("收缴计算失败，请检查账期、金额或调整记录") from exc
    if result.pop("_facts_version", stamp["data_version"]) != stamp["data_version"]:
        raise FoundryError("计算期间收费数据或口径已变化，请重新运行")
    if tool == "gap" and (result.get("budget_source") or {}).get("version") != stamp.get("budget_version"):
        raise FoundryError("计算期间收缴预算已变化，请重新运行")
    if existing and tool == "stress" and any(
        existing["result"].get(k) != result.get(k)
        for k in ("aging_id", "policy_id", "collection_run_id", "cash_run_id")
    ):
        raise FoundryError("压力测算来源已变化，请经理重新保存情景")
    source = {}
    if tool in ("advance", "gap", "quality"):
        source = dict(
            drill_available=True,
            year_start_month=result.get("year_start_month", params["year_start_month"]),
            exclude_related=params["exclude_related"],
            excluded_fee_items=params["excluded_fee_items"],
            receivable_mapping=metas["receivable"]["confirmation"]["mapping"],
        )
    version = result.get("id") or uuid.uuid4().hex
    record = dict(
        id=version,
        tool=tool,
        created_at=now_iso(),
        actor=actor,
        user_id=user_id,
        inputs=spec,
        files={k: [f["name"] for f in v["files"]] for k, v in metas.items()},
        **({"approved_id": existing["id"]} if existing else {}),
        estimate="bill_id" not in metas["receipt"]["confirmation"]["mapping"] or result.get("estimate", False),
        result=result,
        **source,
        **stamp,
    )
    record = json.loads(json.dumps(record, default=str, ensure_ascii=False, allow_nan=False))
    with exclusive(task.lock_path, timeout=10):
        check_stamp(record, input_stamp(task, tool, spec)[0])
        if existing and _read(task, tool, {}).get("id") != existing["id"]:
            raise FoundryError("经理已更新情景，请重新读取")
        path = _path(task, tool)
        write_json_atomic(path.with_name(f"{tool}-{version}.json"), record)
        if tool not in ("stress", "resources") or actor == "manager":
            write_json_atomic(path, record)
            if wid := record.get("period_result_id"):
                write_json_atomic(path.with_name(f"{tool}-window-{wid}.json"), {"id": version})
    if tool == "advance":
        from foundry.notifications import advance_warnings
        advance_warnings(task, record)
    return record


@billing_job()
def drill(task, tool, run_id, index, *, part="", page=1, page_size=50):
    """Page a server-owned result scope against the original immutable ledger."""
    if tool not in ("quality", "advance", "gap"):
        raise FoundryError("请选择有效的收缴结果")
    if page < 1 or not 1 <= page_size <= 200 or index < 0:
        raise FoundryError("请选择有效的分页和明细范围")
    folder = _path(task, tool).parent
    record = _saved_run(task, tool, run_id)
    version = record["data_version"]
    ledger = folder / f"{version}.duckdb"
    if (
        not record.get("drill_available")
        or not re.fullmatch("[0-9a-f]{32}", version)
        or ledger.is_symlink()
        or not ledger.is_file()
    ):
        raise FoundryError("此版本没有完整的来源明细，请重新测算")
    result = record["result"]
    if tool == "quality" and part == "changes" and index == 0:
        from foundry.billing_recheck import change_page
        return change_page(task, record, page, page_size)
    if ((tool == "quality" and part not in ("", "count", "amount"))
            or (tool == "gap" and part not in ("", "due", "paid", "volume", "rate", "difference"))):
        raise FoundryError("该分项不在所选收缴结果内")
    scopes = {
        "quality": result.get("exclusions", []),
        "advance": [{"level": "合计"}, *result.get("groups", [])],
        "gap": result.get("details", []),
    }[tool]
    if index >= len(scopes):
        raise FoundryError("该项不在所选收缴结果内")
    scope = scopes[index]
    store = BillingDetailStore(task)
    kind = "receipt" if tool == "advance" else "receivable"
    meta = store.get(record["detail_ids"][kind])
    if kind == "receivable":
        meta["confirmation"]["mapping"] = record["receivable_mapping"]
    try:
        with store.attach({kind: meta}) as db:
            db.execute("ATTACH '" + str(ledger).replace("'", "''") + "' AS toolkit (READ_ONLY)")
            db.execute("USE toolkit")
            db.execute("SET VARIABLE omit_related = ?", [record.get("exclude_related", False)])
            db.execute("SET VARIABLE as_of_month = ?", [date.fromisoformat(record["as_of"]).replace(day=1)])
            if tool == "quality":
                sql, args = "SELECT * FROM exclusions WHERE exclusion=?", [scope["exclusion"]]
            elif tool == "advance":
                sql, args = prepayment_health.source_rows(db, scope, part)
            else:
                sql, args = collection_variance.source_rows(db, record, scope, meta)
            offset = (page - 1) * page_size
            # Fetch original cells only after paging, keyed by both file and line.
            columns = ",".join(f"r.c{i + 1}" for i in range(len(meta["columns"])))
            selected = billing_quality.rows(
                db,
                f"""WITH page AS (
                    SELECT *,count(*) OVER() AS total FROM ({sql}) ORDER BY file,line LIMIT ? OFFSET ?)
                SELECT p.*, [{columns}] AS original FROM page p JOIN {kind}.raw r
                ON p.file=r._file AND p.line=r._line ORDER BY p.file,p.line""",
                [*args, page_size, offset],
            )
            total = (
                selected[0]["total"]
                if selected
                else db.execute(f"SELECT count(*) FROM ({sql})", args).fetchone()[0]
            )
            for row in selected:
                row.pop("total")
                row["file_index"] = row["file"]
                row["file"] = record["files"][kind][row["file"]]
            return json.loads(
                json.dumps(
                    dict(
                        rows=selected,
                        total=total,
                        page=page,
                        page_size=page_size,
                        columns=meta["columns"],
                        run_id=run_id,
                    ),
                    default=str,
                )
            )
    except duckdb.Error as exc:
        raise FoundryError("读取收缴来源失败，请核对该版本的原始明细") from exc
