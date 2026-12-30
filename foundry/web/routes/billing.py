from fastapi import APIRouter, Depends, HTTPException

from foundry import billing_detail
from foundry.web.deps import Principal, principal
from foundry.web.conflicts import conflict
from .analysis import args_for, encode
from .files import resolve_file
from .tasks import active

router = APIRouter()
READS = {"detail-list", "collection-caliber", "collection-run-list", "collection-state",
         "collection-run-read", "collection-drill", "collection-rollup-list"}
PROPOSALS = {"detail-propose", "collection-caliber-propose"}
WRITES = PROPOSALS | {"detail-confirm", "collection-caliber-confirm", "collection-run", "collection-rollup"}


@router.post("/tasks/{task_id}/billing/{command}")
def call(task_id: str, command: str, spec: dict | None = None, user: Principal = Depends(principal)):
    if command == "collection-group":
        task = active(user, task_id)
        return billing_detail.BillingDetailStore(task, actor=user.actor).collection_group((spec or {}).get("run_ids"))
    if command not in READS | WRITES:
        raise HTTPException(404, "未知收费操作")
    task = active(user, task_id, write=command in WRITES)
    if command in WRITES - PROPOSALS - {"collection-run"}:
        user.require("manager")
    data = spec or {}
    if not isinstance(data, dict):
        raise HTTPException(422, "需要对象参数")
    if "period_result_id" in data:
        from foundry.period_result import PeriodResultStore

        data = dict(data)
        window_id = data.pop("period_result_id")
        window = PeriodResultStore(user.var).resolve(window_id)
        if window["task_id"] != task_id:
            raise HTTPException(404, "收费记录不属于本期版本")
        store = billing_detail.BillingDetailStore(task, actor=user.actor)
        if not window.get("sample"):
            if command in WRITES and task.meta().get("period_result_id") != window_id:
                raise HTTPException(409, "期间版本已变化，请重新读取")
            if command in {"collection-run-read", "collection-drill"}:
                if store.read_run(data.get("run")).get("period_result_id") != window_id:
                    raise HTTPException(404, "收缴运行不属于本期版本")
            if command in {"detail-confirm", "detail-propose", "collection-run"}:
                for key in ("detail",) if command != "collection-run" else ("receivable", "receipt", "property"):
                    if data.get(key) and store.get(data[key]).get("period_result_id") not in (None, window_id):
                        raise HTTPException(409, "收费明细不属于本期版本")
    if command == "collection-caliber-confirm":
        from foundry.locking import exclusive
        store = billing_detail.BillingDetailStore(task, actor=user.actor)
        with task.store.db.lock("caliber/" + task_id) if task.store.db else exclusive(task.root / ".caliber-edit.lock"):
            if "expected_version" not in data:
                raise HTTPException(428, "请先读取当前口径版本")
            state = store.caliber()
            current = (state["confirmed"] or {}).get("version")
            if current != data["expected_version"]:
                proposal = next((v["params"] for v in state["versions"] if v["version"] == data.get("version")), {})
                submitted = data.get("params") if isinstance(data.get("params"), dict) else proposal
                conflict(current, data["expected_version"], state["effective"],
                         {**state["defaults"], **submitted}, billing_detail.CALIBER_KEYS)
            result = store.caliber_confirm(data.get("version"), data.get("params"))
            return result
    result = billing_detail.execute(args_for(
        user, task_id, command, spec=encode(data), detail=data.get("detail"), run=data.get("run"),
        mapping=encode(data["mapping"]) if "mapping" in data else None, version=data.get("version"),
        params=encode(data["params"]) if "params" in data else None, check=bool(data.get("check"))))
    if command == "collection-rollup":
        from foundry.web.audit import record
        record(user, command, task_id, {"id": result.get("id")})
    return result


def add(user, task_id, kind, paths):
    task = active(user, task_id, write=True)
    if kind not in ("property", "receipt", "receivable") or not isinstance(paths, list) or not paths:
        raise HTTPException(422, "请选择收费明细类型和文件")
    sources = [resolve_file(user, handle) for handle in paths]
    if any(source.suffix.lower() != ".csv" for source in sources):
        raise HTTPException(422, "请提供 CSV 文件")
    return billing_detail.BillingDetailStore(task, actor=user.actor).add(kind, sources, name=sources[0].stem)
