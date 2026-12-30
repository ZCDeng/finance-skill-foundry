"""Effective-dated aging policies and estimate-only impairment calculations."""
from __future__ import annotations

from decimal import Decimal, localcontext
import re
import uuid

from foundry.analysis import _assert_id
from foundry.errors import FoundryError
from foundry.finance_basis import confirmed_basis, current_window, numeric, window_path
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.owner_aging import GROUPS, OwnerAging, yuan
from foundry.period_result import read_json, valid_period
from foundry.task import now_iso


def _path(task):
    from foundry.sample_marker import read_marker
    root = task.root / "sample_period" if read_marker(task) else task.store.var_root / "period_results"
    return root / "provision_policies.json"


def policies(task):
    return read_json(_path(task), [])


def effective_policy(task, period):
    eligible = [p for p in policies(task) if p["status"] == "confirmed" and not p.get("requires_policy_mapping")
                and p["effective_period"] <= period]
    return max(eligible, key=lambda p: (p["effective_period"], p["version"]), default=None)


def check_buckets(rates, base):
    if set(rates) != set(GROUPS) or any(set(rates[g]) != set(base["buckets"][g]) for g in GROUPS):
        raise FoundryError("PROVISION_BUCKET_MISMATCH 计提政策与账龄底表的分档不一致，请逐档补齐")


def _manager(service, action):
    service._manager_only(action)
    if service.session_id:
        raise FoundryError(f"only the manager can {action}")


def _text(value, label, maximum=500):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise FoundryError(f"{label}不能为空，限 {maximum} 字")
    return value.strip()


def _map_source(service, spec, history, base, rates):
    _manager(service, "map a historical policy")
    source = next((p for p in history if p["id"] == spec["source_policy_id"]), None)
    if not source or not source.get("requires_policy_mapping") or source["status"] != "proposed":
        raise FoundryError("请选择有效的历史迁徙率提案")
    if ((source.get("source_window_id") and source["source_window_id"] != base["window_id"])
            or (source.get("source_task_id") and source["source_task_id"] != service.task.id)
            or (source.get("detail_ids") and source["detail_ids"] != base["detail_ids"])):
        raise FoundryError("迁徙率提案与底表版本不同，请重新计算")
    reason = _text(spec.get("adjustment_reason"), "分档补齐与比例调整理由")
    mapping = spec.get("mapping")
    if not isinstance(mapping, dict) or not set(mapping) <= set(GROUPS):
        raise FoundryError("请指定原提案与底表的分档对应关系")
    changes = []
    for group, table in mapping.items():
        if not isinstance(table, dict) or not set(table) <= set(rates[group]):
            raise FoundryError("分档对应关系不属于当前账龄底表")
        original = source["rates"].get(group, {})
        for bucket, band in table.items():
            if not isinstance(band, str) or band not in original:
                raise FoundryError("原提案中没有对应组合的历史分档")
            changes.append(dict(group=group, bucket=bucket, source_band=band,
                                original_rate=original[band], rate=rates[group][bucket]))
    if not changes:
        raise FoundryError("请至少带入一个历史分档")
    return dict(source_policy_id=source["id"], source_version=source["version"],
                migration_id=source["migration_id"], source_rates=source["rates"],
                mapping=changes, adjustment_reason=reason)


def propose_policy(service, spec, *, by=None):
    period = valid_period(spec.get("effective_period"))
    rates = spec.get("rates")
    if not isinstance(rates, dict) or set(rates) != set(GROUPS):
        raise FoundryError("请分别提供小业主、关联方和机构客户的全部计提比例")
    clean = {}
    for group, table in rates.items():
        if not isinstance(table, dict) or not table or len(table) > 100:
            raise FoundryError("需要完整的账龄分档和计提比例")
        clean[group] = {}
        for bucket, raw in table.items():
            rate = numeric(raw)
            if not isinstance(bucket, str) or not bucket.strip() or not 0 <= rate <= 1:
                raise FoundryError("计提比例必须为 0 至 1 的小数")
            clean[group][bucket] = str(rate)
    base = OwnerAging(service.task).base()
    check_buckets(clean, base)
    if spec.get("aging_id", base["id"]) != base["id"]:
        raise FoundryError("底表已更新，请重新核对分档")
    path = _path(service.task)
    with exclusive(path.with_suffix(".lock")):
        history = policies(service.task)
        source = _map_source(service, spec, history, base, clean) if "source_policy_id" in spec else {}
        proposal = dict(id=uuid.uuid4().hex, version=len(history) + 1, effective_period=period,
                        aging_id=base["id"], window_id=base["window_id"], **source,
                        status="proposed", proposed_by=by or service.actor, proposed_at=now_iso(), rates=clean)
        write_json_atomic(path, [*history, proposal])
    return proposal


def confirm_policy(service, spec, *, by=None):
    _manager(service, "confirm a provision policy")
    path = _path(service.task)
    with exclusive(path.with_suffix(".lock")):
        history = policies(service.task)
        proposal = next((p for p in history if p["id"] == spec.get("id")), None)
        if not proposal or proposal["status"] != "proposed" or any(
                not p.get("requires_policy_mapping") and p["effective_period"] == proposal["effective_period"]
                and p["version"] > proposal["version"]
                for p in history):
            raise FoundryError("计提政策提案不存在、已确认或已被替换")
        if proposal.get("requires_policy_mapping"):
            raise FoundryError("历史提案仅含样本充足的分档，请核对分组、补齐完整计提政策后再确认")
        base = OwnerAging(service.task).base()
        check_buckets(proposal["rates"], base)
        if proposal.get("aging_id", base["id"]) != base["id"]:
            raise FoundryError("底表已更新，请重新核对后提议政策")
        proposal.update(status="confirmed", confirmed_by=by or service.actor, confirmed_at=now_iso())
        write_json_atomic(path, history)
    return proposal


def _book(service, window, spec, context):
    basis = confirmed_basis(service.task, required=False)
    if basis:
        item = basis["items"].get("provision")
        if not item:
            return None, None
        service._authorize({"basis_" + str(i): sid for i, sid in enumerate(basis["snapshot_ids"])})
        return yuan(item["value"], item["unit"]), {"basis_id": basis["id"], **item}
    ref = spec.get("book_ref")
    if not ref:
        return None, None
    if not isinstance(ref, dict) or set(ref) != {"dataset_id", "sheet", "cell"}:
        raise FoundryError("账面数必须指向月结工作簿、工作表和单元格")
    sid = _assert_id(ref["dataset_id"])
    if sid not in window["snapshot_ids"] or context and sid not in context["bindings"].values():
        raise FoundryError("账面数来源不在当前期间和口径中")
    service._authorize({"statement": sid})
    dataset = service.analysis.read_dataset(sid)
    if dataset["source_file"] != "source.xlsx" or not re.fullmatch("[A-Z]{1,3}[1-9][0-9]{0,6}", str(ref["cell"])):
        raise FoundryError("账面数引用需要 Excel 单元格")
    from foundry.analysis_data import read_exact_numerics
    raw = (service.analysis.root / "datasets" / sid / dataset["source_file"]).read_bytes()
    value = read_exact_numerics(raw, ref["sheet"]).get(ref["cell"])
    if value is None:
        raise FoundryError("账面坏账准备单元格没有可用数值")
    return yuan(value, window["unit"]), ref


def estimate(service, spec, *, context=None):
    aging = OwnerAging(service.task)
    window = current_window(service.task)
    base = aging.base(spec.get("as_of"))
    policy = effective_policy(service.task, window["period"])
    if policy:
        check_buckets(policy["rates"], base)
    book, ref = _book(service, window, spec, context)
    with aging.connection(base) as db:
        balances = db.execute("SELECT party,city,bucket,sum(balance) FROM entries WHERE balance>0 "
                              "GROUP BY ALL ORDER BY party,city,bucket").fetchall()
    rows, groups, cities = [], {}, {}
    total = Decimal(0)
    with localcontext() as ctx:
        ctx.prec = 80
        for group, city, bucket, balance in balances:
            rate = policy["rates"][group][bucket] if policy else None
            amount = balance * Decimal(rate) if policy else None
            rows.append(dict(group=group, city=city, bucket=bucket, balance=str(balance), rate=rate,
                             provision=str(amount) if policy else None, coverage=rate,
                             estimate=True, evidence_label="估算"))
            for table, key in ((groups, group), (cities, city or "未分配")):
                summary = table.setdefault(key, {"balance": "0", "provision": None})
                summary["balance"] = str(Decimal(summary["balance"]) + balance)
                if policy:
                    summary["provision"] = str(Decimal(summary["provision"] or 0) + amount)
            if policy:
                total += amount
        difference = total - book if policy and book is not None else None
    return dict(scenario_kind="provision_matrix", theme="finance", estimate=True, evidence_label="估算",
                columns=["group", "city", "bucket", "balance", "rate", "provision", "coverage"],
                rows=rows, groups=groups, cities=cities, diagnostics=[
                    {"severity": "warning", "code": "aging_adjustment", "message": base["adjustments"]["warning"]}
                ] if (base.get("adjustments") or {}).get("warning") else [], unit="元", as_of=base["as_of"],
                aging_id=base["id"], window_id=window["id"], policy_id=policy["id"] if policy else None,
                total=str(total) if policy else None, book_value=str(book) if book is not None else None,
                book_ref=ref, difference=str(difference) if difference is not None else None,
                reason="计提政策尚未确认" if not policy else "缺少账面坏账准备引用" if book is None else None)


def run(service, spec):
    window = current_window(service.task)
    context_id = spec.get("context_id")
    if context_id:
        context = service._read("contexts", context_id)
        if not set(context["bindings"].values()) <= set(window["snapshot_ids"]):
            raise FoundryError("财务口径不属于本期间结果")
    else:
        ref = spec.get("book_ref")
        sid = ref.get("dataset_id") if isinstance(ref, dict) else window["snapshot_ids"][0]
        if sid not in window["snapshot_ids"]:
            raise FoundryError("请选择本窗口的账面数来源")
        context = service.save_context({"name": "账龄组合坏账测算", "bindings": {"statement": sid},
                                        "scopes": {"statement": {"period": window["period"], "unit": window["unit"],
                                                                 "currency": window["currency"]}}})
    scenario = service.save_scenario({"context_id": context["id"], "kind": "provision_matrix",
                                      "label": "账龄组合坏账测算", "inputs": spec})
    record = service.run_scenario({"scenario_id": scenario["id"]})
    if record["execution_status"] != "succeeded":
        raise FoundryError(record.get("error") or "计提测算失败")
    return {"id": record["id"], "context_id": context["id"], **record["result"]}


def follow_up(service, run_id, kind, *, by=None):
    record = service._named_run(run_id)
    result = record["result"]
    window = current_window(service.task)
    if (record["execution_status"] != "succeeded" or result.get("scenario_kind") != "provision_matrix"
            or result.get("window_id") != window["id"] or result.get("difference") is None):
        raise FoundryError("请选择本期包含账面差额的坏账准备测算")
    _check_source(service, result, window)
    difference = Decimal(result["difference"])
    if not difference:
        raise FoundryError("估算与账面相同，无需调整")
    if kind == "adjustment":
        value = difference / yuan(1, window["unit"])
        adjustment = service.finance_adjustment_save(dict(
            context_id=record["finance_context_id"], provision_run_id=run_id, label="坏账准备测算差额", amount=str(value),
            profit_impact=str(-value), effective_period=window["period"], accounts=["信用减值损失", "坏账准备"],
            note=f"待经理确认，来源为账龄组合估算 {run_id}"))
        return {**adjustment, "status": "pending", "posted": False}
    if kind != "journal":
        raise FoundryError("未知操作")
    debit, credit = ("信用减值损失", "坏账准备") if difference > 0 else ("坏账准备", "信用减值损失")
    draft = dict(id=uuid.uuid4().hex, source_run_id=run_id, effective_period=window["period"],
                 debit=debit, credit=credit, amount=str(abs(difference)), unit="元",
                 created_at=now_iso(), status="pending", posted=False, requires_manager=True,
                 window_id=window["id"], aging_id=result["aging_id"], policy_id=result["policy_id"],
                 source_difference=result["difference"], created_by=by or service.actor, revision=1, note="")
    write_json_atomic(window_path(service.task, window) / "journal_drafts" / (draft["id"] + ".json"), draft)
    return draft


def _check_source(service, result, window):
    policy = effective_policy(service.task, window["period"])
    basis = confirmed_basis(service.task, required=False)
    if (result.get("window_id") != window["id"] or not policy or result.get("policy_id") != policy["id"]
            or (result.get("book_ref") or {}).get("basis_id") != (basis or {}).get("id")
            or result["aging_id"] != OwnerAging(service.task).base(result["as_of"])["id"]):
        raise FoundryError("测算来源已更新，请重新测算后起草分录或调整")


def journal_drafts(service, window):
    folder = window_path(service.task, window) / "journal_drafts"
    drafts = []
    for path in folder.glob("*.json"):
        draft = read_json(path)
        if draft.get("window_id", window["id"]) == window["id"] and draft["effective_period"] == window["period"]:
            drafts.append({"revision": 1, "note": "", **draft})
    return sorted(drafts, key=lambda d: (d["created_at"], d["id"]), reverse=True)


def review_journal(service, draft_id, action, spec, *, by=None):
    if action == "confirm":
        _manager(service, "confirm a provision journal")
    elif action != "edit":
        raise FoundryError("分录只支持编辑和确认，不提供过账")
    window = current_window(service.task)
    folder = window_path(service.task, window) / "journal_drafts"
    path = folder / (_assert_id(draft_id) + ".json")
    with exclusive(folder / ".review.lock"):
        draft = read_json(path)
        if not draft or draft.get("window_id", window["id"]) != window["id"] or draft["effective_period"] != window["period"]:
            raise FoundryError("找不到本期间的分录草稿")
        if draft["status"] != "pending" or draft.get("posted") is not False:
            raise FoundryError("只能复核待确认的草稿")
        revision = draft.get("revision", 1)
        if type(spec.get("revision")) is not int or spec["revision"] != revision:
            raise FoundryError("分录已更新，请重新读取后复核")
        record = service._named_run(draft["source_run_id"])
        if record["execution_status"] != "succeeded" or record["result"].get("scenario_kind") != "provision_matrix":
            raise FoundryError("分录缺少有效的坏账测算来源")
        _check_source(service, record["result"], window)
        author = by or service.actor
        if action == "edit":
            if set(spec) - {"revision", "amount", "debit", "credit", "note"}:
                raise FoundryError("只允许编辑金额、借贷科目和摘要")
            amount = numeric(spec.get("amount"))
            debit = _text(spec.get("debit"), "借方科目", 100)
            credit = _text(spec.get("credit"), "贷方科目", 100)
            if amount <= 0 or debit == credit:
                raise FoundryError("分录金额应大于零，借贷科目不能相同")
            note = spec.get("note", "")
            if not isinstance(note, str) or len(note) > 500:
                raise FoundryError("分录摘要限 500 字")
            draft.update(amount=str(amount), debit=debit, credit=credit, note=note.strip(),
                         edited_by=author, edited_at=now_iso())
        else:
            if set(spec) != {"revision"}:
                raise FoundryError("只能确认已经保存的分录版本")
            draft.update(status="confirmed", confirmed_at=now_iso(), confirmed_by=author)
        draft.update(posted=False, revision=revision + 1, window_id=window["id"])
        write_json_atomic(path, draft)
    return draft
