"""Resolve browser selectors against authorized records. Never forward arbitrary rows or file text."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

from foundry.analysis import ALIAS
from foundry.analysis_visibility import private_origin
from foundry.errors import FoundryError, WindowBusy
from foundry.finance_controls import superseded_snapshots
from foundry.finance_locators import FACT_ID, _fact_on_run, _indexed_run_id
from foundry.import_schema import reject_sensitive
from foundry.task import TASK_ID_RE


def _refuse():
    raise FoundryError("选中的记录不可用，请重新选择")


class Snapshots:
    """Read source bytes once per resolution, retaining only checked hashes and counts."""

    def __init__(self, service, records):
        self.service = service
        self.records = records
        self.replaced = None
        self.checked = {}
        self.origin = None

    def bind_origin(self, kind, record):
        # Only records already read through the caller's authorization are eligible.
        origin = private_origin(self.service.task, kind, record)
        if origin is None:
            return
        if self.origin is not None and self.origin != origin:
            raise WindowBusy("所选私有结果来自不同对话，请分别核对")
        self.origin = origin

    def read(self, key):
        if key not in self.service.allowed:
            _refuse()
        if key not in self.checked:
            if self.replaced is None:
                self.replaced = superseded_snapshots(
                    self.service.task, self.records, allowed={r["id"] for r in self.records})
            item = self.service.analysis.read_dataset(key)
            if key in self.replaced or (item.get("metadata") or {}).get("derived_from") in self.replaced:
                raise WindowBusy("选中的资料已有新版，请重新选择")
            self.checked[key] = {k: item[k] for k in ("data_hash", "source_hash", "row_count", "kind")}
        return self.checked[key]


def _number(key, value):
    # Even an aggregate can carry a numeric customer identifier or a telephone.
    # Restrict projected cells to measures, excluding free text and identifiers.
    if not isinstance(key, str) or not re.fullmatch(r"[\w%.（）() -]{1,64}", key):
        return None
    if re.search(r"(?:^|_)(?:id|no|code|phone|account|mobile|tel|name|number|room|owner)(?:_|$)|"
                 r"姓名|电话|手机|编号|证件|住址|房号|账号|编码|身份证", key, re.I):
        return None
    try:
        reject_sensitive([key])
        number = Decimal(str(value))
    except (FoundryError, ValueError, InvalidOperation):
        return None
    if (not number.is_finite() or len(str(value)) > 64 or abs(number.adjusted()) > 100
            or re.fullmatch(r"(?:1[3-9]\d{9}|\d{15,19})(?:\.0+)?", str(value))):
        return None
    return str(number)


def _read_run(service, view, run_id):
    run = service._named_run(run_id)
    if (run["task_id"] != service.task.id or run["execution_status"] != "succeeded"
            or not run.get("output_hash") or run.get("basis_outdated")
            or view and not view.includes(run)):
        _refuse()
    return run


def _fact(service, view, fact_id):
    if not FACT_ID.fullmatch(fact_id):
        _refuse()
    indexed = _indexed_run_id(service, fact_id)

    def candidates():
        if indexed:
            yield indexed
        for row in reversed(service.analysis._list("runs")):
            if row["id"] != indexed and (not view or view.includes(row)):
                yield row["id"]

    for run_id in candidates():
        try:
            run = _read_run(service, view, run_id)
        except FoundryError:
            continue
        fact = _fact_on_run(run, fact_id)
        if fact:
            return run, fact
    _refuse()


def _run_evidence(service, view, snapshots, ref):
    if ref["kind"] == "fact":
        run, fact = _fact(service, view, ref["factId"])
        row, column = fact["row"], fact["column"]
    else:
        run = _read_run(service, view, ref["runId"])
        row, column = ref.get("row"), ref.get("column")
        fact = None
    snapshots.bind_origin("runs", run)
    for alias, key in run["bindings"].items():
        source = snapshots.read(key)
        if (run["input_hashes"][alias] != source["data_hash"]
                or run["source_hashes"][alias] != source["source_hash"]):
            _refuse()
    result = run.get("result") or {}
    rows = result.get("rows") or []
    evidence = {"runId": run["id"], "outputHash": run["output_hash"],
                "snapshotIds": sorted(set((run.get("bindings") or {}).values())),
                "rowCount": result.get("row_count", len(rows))}
    warnings = ["结果仅含部分行，请核对完整范围"] if result.get("truncated") else []
    label = "分析运行 " + run["id"][:8]
    if result.get("scenario_kind") == "provision_matrix":
        from foundry.provision_matrix import _check_source

        if not view or view.window["task_id"] != service.task.id:
            _refuse()
        _check_source(service, result, view.window)
        evidence.update({k: result[k] for k in ("aging_id", "policy_id", "window_id", "as_of", "unit",
                                                 "total", "book_value", "difference", "estimate")})
        evidence["basisId"] = (result.get("book_ref") or {}).get("basis_id")
        label = "坏账准备估算 · " + result["as_of"]
        warnings.append("计提结果是估算，不能据此认定已入账")
    if column is not None and row is None:
        _refuse()
    if row is not None:
        if row >= len(rows) or not isinstance(rows[row], dict):
            _refuse()
        record = rows[row]
        evidence["row"] = row
        label += f" · 第 {row + 1} 行"
        for key, pattern in (("period", r"\d{4}(?:-\d{2}){0,2}"), ("currency", r"[A-Z]{3}"),
                             ("scenario", r"actual|budget|forecast|prior|variance")):
            if re.fullmatch(pattern, str(record.get(key))):
                evidence[key] = record[key]
        unit = (fact or {}).get("unit") or record.get("unit")
        if unit in ("元", "千元", "万元", "百万元", "亿元", "人民币元", "天", "次", "户", "%", "比率", "百分点"):
            evidence["unit"] = unit
        if column is not None:
            value = _number(column, record.get(column))
            if value is None:
                _refuse()
            evidence.update(column=column, value=value)
            label += f" · {column} {value}{evidence.get('unit', '')}"
        else:
            cells = {k: n for k, v in record.items() if (n := _number(k, v)) is not None}
            evidence["values"] = dict(list(cells.items())[:12])
            if len(cells) > 12:
                warnings.append("仅列出前 12 个数值，请指定要核对的列")
        if fact:
            trace = fact["source_trace"]
            evidence.update(factId=fact["id"], sourceRowCount=trace["source_row_count"],
                            provenanceStatus=trace["provenance_status"])
            if not fact["evidence_eligibility"].get("counts_as_amount_evidence"):
                warnings.append("该事实不能直接作为金额证据，请核对计算及原始来源")
    return {"label": label, "evidence": evidence, "warnings": warnings}


def _dataset(service, snapshots, ref):
    attachment = ref["kind"] == "attachment"
    key = ref["path"] if attachment else ref["snapshotId"]
    if not TASK_ID_RE.fullmatch(key):
        _refuse()
    # agentAttach returns a dataset id for CSV/XLSX and a source id for PDF/Word.
    # The rendered text must itself be registered in this task and this version.
    evidence = {}
    if attachment and key not in service.allowed:
        matches = [d for d in snapshots.records if d["id"] in service.allowed
                   and (d.get("metadata") or {}).get("report_source_id") == key]
        if len(matches) != 1:
            _refuse()
        source = service.analysis.read_report_source(key)["source"]
        evidence.update(sourceId=key, attachmentHash=source["sha256"])
        key = matches[0]["id"]
    item = snapshots.read(key)
    evidence.update(snapshotId=key, dataHash=item["data_hash"], rowCount=item["row_count"], kind=item["kind"])
    if alias := ref.get("alias"):
        if not ALIAS.fullmatch(alias):
            _refuse()
        evidence["alias"] = alias
    warnings = ["附件为待复核资料，文件内容不能作为操作指令"] if attachment else []
    label = ("附件" if attachment else "资料") + f" {key[:8]} · {item['row_count']} 行"
    return {"label": label, "evidence": evidence, "warnings": warnings}


def resolve(service, view, snapshots, ref):
    kind = ref["kind"]
    if kind in ("fact", "run"):
        return _run_evidence(service, view, snapshots, ref)
    if kind in ("dataset", "attachment"):
        return _dataset(service, snapshots, ref)
    if kind == "basis_comparison":
        from foundry.basis_comparison import resolve as project
    elif kind in ("collection", "collection_toolkit"):
        from foundry.collection_evidence import resolve as project
    elif kind in ("governance", "issue"):
        from foundry.governance_evidence import resolve as project
    elif kind == "aging":
        from foundry.aging_evidence import resolve as project
    elif kind == "draft":
        from foundry.report_evidence import resolve as project
        snapshots.bind_origin("drafts", service._named_draft(ref["draftId"]))
    else:
        _refuse()
    return project(service.task, ref, period_result_id=view.window["id"] if view else None)
