"""Read-only comparisons of two explicitly selected, confirmed monthly results."""

from __future__ import annotations

from decimal import localcontext

from foundry.errors import FoundryError
from foundry.finance_basis import FIELDS, basis_state, current_window, numeric
from foundry.period_result import PeriodResultStore


def _approved(task, window):
    state = basis_state(task, window)
    if (
        state["status"] != "confirmed"
        or state.get("task_id") != task.id
        or state.get("window_id") != window["id"]
        or not set(state.get("snapshot_ids", ())) <= set(window["snapshot_ids"])
    ):
        raise FoundryError("请选取两个已确认财务基数的同月版本")
    return state


def resolve(task, ref, *, period_result_id=None):
    current = current_window(task)
    if (
        not current
        or current["id"] != period_result_id
        or current["task_id"] != task.id
        or current.get("sample")
        or task.lifecycle_status() != "active"
    ):
        raise FoundryError("只能从当前月度版本发起对照")
    previous = PeriodResultStore(task.store.var_root).resolve(ref["beforePeriodId"])
    if (
        previous.get("sample")
        or previous["task_id"] != task.id
        or previous["period"] != current["period"]
        or previous["version"] >= current["version"]
    ):
        raise FoundryError("只能选择同一任务同一月份的历史版本")
    before, after = _approved(task, previous), _approved(task, current)
    comparison = []
    warnings = ["只读对照两版已确认的基数。旧版不加入本轮可计算资料，差额不能证明业务原因。"]
    comparable = all(current.get(k) == previous.get(k) for k in ("currency", "as_of", "direction"))
    if not comparable:
        warnings.append("币种、统计日或借贷方向不一致，暂不计算差额。")
    for field, label in FIELDS.items():
        a, b = (state["items"].get(field) for state in (before, after))
        if not a and not b:
            continue
        amount = None
        if comparable and a and b and a["unit"] == b["unit"]:
            with localcontext() as ctx:
                ctx.prec = 256
                amount = str(numeric(b["value"]) - numeric(a["value"]))
        comparison.append(
            {
                "field": label,
                "before": a["value"] if a else None,
                "after": b["value"] if b else None,
                "beforeUnit": a["unit"] if a else None,
                "afterUnit": b["unit"] if b else None,
                "delta": amount,
            }
        )
    if not comparison:
        raise FoundryError("两版尚无可核对的基数")
    if any(r["delta"] is None for r in comparison):
        warnings.append("缺少可比值或单位不一致的项目显示为空，不作零处理。")
    if after.get("proposal"):
        warnings.append("当前版本有未确认提案，仍使用生效基数。")

    def identity(window, state):
        return {
            "version": window["version"],
            "periodResultId": window["id"],
            "basisId": state["id"],
            "currency": window["currency"],
            "asOf": window["as_of"],
        }

    return {
        "label": f"{current['period']} · 已确认基数 v{previous['version']} → v{current['version']}",
        "evidence": {
            "before": identity(previous, before),
            "after": identity(current, after),
            "period": current["period"],
            "items": comparison,
        },
        "warnings": warnings,
    }
