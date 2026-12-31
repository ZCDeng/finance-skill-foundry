"""Preserve the exact workbook reviewed by a finance manager, separately from live remediation."""
from __future__ import annotations

import hashlib
import re
from uuid import uuid4

from foundry import data_issues as issues
from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.task import now_iso


def _reviews(task):
    path = issues._root(task) / "reviews.json"
    return issues._read(path) if path.is_file() else []


def _path(task, review_id):
    return issues._root(task) / (review_id + ".xlsx")


def _source(source, record):
    name = "收费数据质量" if source == "W23" else source
    if ":" in name:
        label = next((row["rule"] if row.get("link") == "controls" else row["table"]
                      for row in record["issues"]), "")
        name = name.split(":", 1)[0] + " · " + (label or issues._id(source)[:8])
    return {"name": name, "version": record["version"], "stale": bool(record.get("stale")),
            "groups": len(record["groups"]), "key": issues._id(source)}


def review_state(task, data, history, window):
    sources = [_source(source, records[-1]) for source, records in sorted(history.items())]
    groups = data["groups"]
    checks = issues._id(window, sources, data["coverage"])
    details = issues._id([(g["id"], g["token"], g["status"], g["overdue"], g["months"])
                          for g in sorted(groups, key=lambda item: item["id"])])
    token = issues._id(task.id, checks, details)
    archive = _reviews(task)
    changes = []
    if archive and archive[-1]["token"] != token:
        last = archive[-1]
        if last["window"] != window:
            changes.append("月结结果已换版")
        previous = last["sources"]
        current = {s["key"]: s for s in sources}
        for key in sorted(set(previous) | set(current)):
            if previous.get(key) != current.get(key):
                changes.append((current.get(key) or previous[key])["name"] + ("已更新" if key in current else "缺少检查"))
        if not changes:
            changes.append("异常、跨期对比或处理记录已变化")
    return {"token": token, "sources": sources, "changes": changes, "window": window,
            "history": [{k: row[k] for k in ("id", "actor", "at", "open", "missing", "sha256")}
                        | {"current": index == 0 and token == row["token"]}
                        for index, row in enumerate(reversed(archive))]}


def save_review(task, token, user):
    from foundry.governance import report
    from foundry.web import audit

    user.require("manager")
    with exclusive(task.lock_path, timeout=10):
        data = report(task)
        review = data["review"]
        if task.lifecycle_status() != "active" or token != review["token"]:
            raise issues.ReviewConflict("资料或处理记录已更新，请刷新后再留存")
        if not review["sources"]:
            raise issues.ReviewConflict("还没有本期检查记录")
        if review["history"] and review["history"][0]["current"]:
            return review["history"][0]
        receipt = {"id": uuid4().hex, "actor": user.id, "at": now_iso(),
                   "open": sum(bool(g["count"]) for g in data["groups"]),
                   "missing": sum(g["count"] is None for g in data["groups"])}
        content = workbook(data, receipt=receipt)
        receipt["sha256"] = hashlib.sha256(content).hexdigest()
        path = _path(task, receipt["id"])
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("xb") as stream:
            stream.write(content)
        rows = _reviews(task)
        rows.append({**receipt, "token": token, "window": review["window"],
                     "sources": {s["key"]: s for s in review["sources"]}})
        audit.record(user, "governance.review", task.id, receipt)
        write_json_atomic(path.parent / "reviews.json", rows)
        return {**receipt, "current": True}


def read_review(task, review_id):
    receipt = next((r for r in _reviews(task) if r["id"] == review_id), None)
    if receipt is None:
        return None
    if not re.fullmatch(r"[0-9a-f]{32}", review_id):
        return None
    path = _path(task, receipt["id"])
    if not path.is_symlink() and path.is_file():
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() == receipt["sha256"]:
            return content
    raise FoundryError("复核快照缺失或校验失败，无法下载")


def workbook(data, *, receipt=None):
    """Department handoff excludes raw ledgers, user notes and source filenames."""
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.cell.cell import Cell, ILLEGAL_CHARACTERS_RE

    from foundry.data_templates import _style
    from foundry.governance import ACTIONS

    book = Workbook()
    book.remove(book.active)

    def sheet(title, fields, widths):
        tab = book.create_sheet(title)
        tab.append(fields)
        _style(tab, 1, widths)
        return tab

    def append(tab, values):
        cells = []
        for value in values:
            if isinstance(value, str):
                cell = Cell(tab, value=ILLEGAL_CHARACTERS_RE.sub("", value))
                cell.data_type = "s"
                cells.append(cell)
            else:
                cells.append(value)
        tab.append(cells)

    if receipt:
        intro = sheet("复核快照", ["记录项", "本次复核"], [23, 80])
        for label, value in (("期间", data["period"]), ("截至日期", data["as_of"]), ("快照编号", receipt["id"]),
                             ("复核人", receipt["actor"]), ("留存时间（UTC）", receipt["at"]),
                             ("仍有异常的分组", receipt["open"]), ("缺少检查的分组", receipt["missing"]),
                             ("月结结果版本", data["review"]["window"]),
                             ("用途", "仅记录当前检查及处理进度。保留异常和缺证，不代表已修复或已批准发布。")):
            append(intro, [label, value])
    work = sheet("整改台账", ["期间", "来源表", "规则", "级别", "影响分析", "状态", "负责部门", "负责人", "整改期限",
                          "是否逾期", "分派处数", "当前处数", "已接受处数", "发生月数", "核销后复发", "复核提示", "检查版本", "分组", "金额或差额", "单位"],
                 [14, 22, 27, 15, 38, 16, 18, 18, 16, 14, 14, 14, 15, 12, 15, 50, 36, 36, 22, 14])
    months = sheet("按月复查", ["期间", "来源表", "规则", "检查结果", "异常处数", "检查版本", "分组", "金额或差额", "单位"], [14, 22, 27, 48, 14, 36, 36, 22, 14])
    actions = sheet("处理记录", ["来源表", "规则", "操作", "操作人", "时间（UTC）", "负责部门", "负责人", "整改期限",
                            "当时处数", "检查版本", "分组"], [22, 27, 14, 22, 25, 18, 18, 16, 12, 36, 36])
    coverage = sheet("来源覆盖", ["来源表", "业务行", "未计入行", "金额字段", "未计入行已知金额", "单位", "金额未知行", "检查版本"],
                     [22, 14, 15, 22, 23, 13, 18, 36])
    for g in data["groups"]:
        append(work, [data["period"], g["table"], g["rule"], g["level"], g["impact"], g["status"], g["department"],
                      g["owner"], g["due"], "是" if g["overdue"] else "否", g["baseline_count"], g["count"],
                      g["accepted"], g["occurrences"], "是" if g["reopened"] else "否", g["blocker"], g["version"], g["id"], g["amount"], g["unit"]])
        for point in g["months"]:
            append(months, [point["period"], g["table"], g["rule"], point["blocker"] or "已检查", point["count"],
                            point["version"], g["id"], point.get("amount"), point.get("unit")])
        for e in g["events"]:
            append(actions, [g["table"], g["rule"], ACTIONS[e["action"]], e["actor"], e["at"], e["department"],
                             e["owner"], e["due"], e["count"], e["version"], g["id"]])
    for c in data["coverage"]:
        append(coverage, [c["table"], c["rows"], c["excluded"], c["field"], c["excluded_amount"], c["unit"],
                          c["unpriced"], c["version"]])
    sources = sheet("检查来源", ["来源", "本版异常组数", "依据已过期", "检查版本", "来源编号"], [38, 18, 18, 36, 36])
    for item in data["review"]["sources"]:
        append(sources, [item["name"], item["groups"], "是" if item["stale"] else "否", item["version"], item["key"]])
    for tab in book:
        tab.auto_filter.ref = tab.dimensions
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()
