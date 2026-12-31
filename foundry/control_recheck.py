"""Evidence for project maps and month-close controls, independent of the two-row history."""
from __future__ import annotations

from collections import defaultdict, deque
from decimal import Decimal
from functools import cache

from openpyxl.utils import get_column_letter, range_boundaries

from foundry.errors import FoundryError


def assigned_sources(task):
    """Keep a case's slot across retirement, reupload and closure, including a later recurrence."""
    from foundry.data_issues import remediation_cases

    grouped = defaultdict(deque)
    for case in remediation_cases(task).values():
        source = case["definition"]["source"]
        if not source.startswith("勾稽控制:"):
            continue
        for event in reversed(case["events"]):
            if event["action"] == "assign":
                scope = event.get("recheck", {}).get("scope")
                if scope:
                    grouped[scope].append(source)
                break
    return grouped


def _map_gap(task, assignment, latest):
    from foundry.master_map import MasterMapStore

    store = MasterMapStore(task)
    index = store._read_index()
    # The newest proposal may omit this source entirely, leaving a previous green row.
    if latest["version"] != index["latest_version_id"] or latest["version"] != index["current_confirmed_id"]:
        return "请在最新项目对照表中保留原来源并确认对应关系，草稿不能用于核销。"
    old = store.get_version(assignment["version"])
    new = store.get_version(latest["version"])
    if assignment.get("recheck", {}).get("map", old["content_hash"]) != old["content_hash"]:
        return "分派时的项目对照表与原记录不符。"
    if new["version"] <= old["version"] or not store._snapshot_matches(new):
        return "请重新确认项目对照表，核实分派后的快照。"

    source = latest["source"].split(":", 1)[1]
    needed = {r["key"] for r in old["content"]["mappings"]
              if r["source"] == source and r["treatment"] != "exclude"
              and (r["treatment"] != "map" or r["status"] != "absent_this_period")}
    mapped = {r["key"] for r in new["content"]["mappings"]
              if r["source"] == source and r["treatment"] == "map" and r["status"] != "absent_this_period"}
    if not needed or needed - mapped:
        return "分派时的来源项目尚未全部对应，删除、替换或不纳入都不能证明已修正。"
    return ""


def _result(run, control_id):
    return next((r for r in run["results"] if r["control_id"] == control_id and r["state"] == "confirmed"), None)


def _lost_cells(analysis, old, new):
    from foundry.analysis_data import archived_numeric_parser, read_exact_numerics
    from foundry.finance_controls import snapshot_bytes

    @cache
    def numbers(dataset_id, sheet):
        # _numerics rejects superseded workbooks. Here the assigned snapshot is
        # deliberately historical, read with the same integrity and parser checks.
        dataset = analysis.read_dataset(dataset_id)
        data = snapshot_bytes(analysis, dataset)
        return read_exact_numerics(data, sheet, archived_numeric_parser(dataset, data)).keys()

    def sides(result):
        if "left" not in result:  # An unreadable control may have no prior cell observations.
            return {}
        left = result["left"]
        return {**left.get("inputs", {"left": left}), "_right": result["right"]}

    current = sides(new)
    for key, before in sides(old).items():
        after = current[key]
        if before["cells"] > after["cells"]:
            return True
        if not after["blank_cells"] or before["dataset_id"] == after["dataset_id"]:
            continue
        # A fully numeric new range is conclusive. Parse only ambiguous sparse ranges.
        start, top, end, bottom = range_boundaries(before["range"])
        prior = numbers(before["dataset_id"], before["sheet"])
        now = numbers(after["dataset_id"], after["sheet"])
        for col in range(start, end + 1):
            letter = get_column_letter(col)
            for row in range(top, bottom + 1):
                coordinate = f"{letter}{row}"
                if coordinate in prior and coordinate not in now:
                    return True
    return False


def _control_gap(task, rule, assignment, latest):
    from foundry.data_issues import _control_identity
    from foundry.finance_controls import PASS
    from foundry.finance_service import FinanceStore

    service = FinanceStore(task)
    before = service._read("control_runs", assignment["version"])
    after = service._read("control_runs", latest["version"])
    basis = assignment.get("recheck", {})
    current = latest["recheck"]
    if not basis:
        # Older assignments have a run ID only. Never guess among namesakes in a batch.
        candidates = [r for r in before["results"] if r["state"] == "confirmed" and r["label"] == rule]
        if len(candidates) != 1:
            return "无法唯一确定分派时的勾稽控制，请核实原检查。"
        control_id = candidates[0]["control_id"]
        control = service._read("controls", control_id)["control"]
        names = {d["id"]: d["name"].strip() for d in service.analysis.published_datasets()}
        basis = {"control": control_id, "scope": _control_identity(control, workbooks=names)}

    old = _result(before, basis.get("control"))
    new = _result(after, current["control"])
    if not old or basis.get("scope") != current["scope"]:
        return "本次勾稽的账簿、工作表或取数范围与分派时不符。"
    if after["seq"] <= before["seq"] or not new or latest["blocked"] or new["status"] != PASS:
        return "请在分派后重新运行原勾稽控制并核对通过。"
    if abs(Decimal(new["difference"])) > Decimal(old["tolerance"]):
        return "本次差异仍超过分派时的容差，请按原口径核对。"
    if _lost_cells(service.analysis, old, new):
        return "原勾稽范围内的数值单元格缺失或移位，请补齐原位置并重算。"
    return ""


def repair_gap(task, rule, assignment, latest) -> str:
    try:
        if latest["source"].startswith("项目对照表:"):
            return _map_gap(task, assignment, latest)
        return _control_gap(task, rule, assignment, latest)
    except FoundryError:
        return "缺少分派时或本次的核对依据，请核实原记录。"
