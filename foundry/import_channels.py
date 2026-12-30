"""Scoped machine credentials, idempotent pushes and the mounted object inbox."""
from __future__ import annotations

import hashlib
import re
import secrets
import uuid

from foundry.data_issues import import_workbook, list_issues
from foundry.errors import FoundryError
from foundry.locking import exclusive
from foundry.notifications import change, notify, settings
from foundry.period_result import PeriodResultStore, read_json, valid_period
from foundry.task import now_iso

KINDS = ("period", "template", "property", "receipt", "receivable")


def issue(user, *, name, scope, owner, organizations=()):
    if scope not in ("push", "certified", "inbox") or not name.strip() or not owner.strip():
        raise FoundryError("请填写通道名称、负责人和作用域")
    if scope != "certified" and organizations:
        raise FoundryError("组织受限的令牌不可写入全工作空间的期间结果")
    secret = secrets.token_urlsafe(40) if scope != "inbox" else None
    row = dict(id=uuid.uuid4().hex, name=name.strip(), scope=scope, owner=owner.strip(),
               workspace=user.workspace_id, organizations=list(organizations),
               created_by=user.id, created_at=now_iso(), revoked=False)
    with change(user.var) as state:
        state["tokens"].append({**row, "digest": hashlib.sha256(secret.encode()).hexdigest() if secret else ""})
    return {**row, "token": secret}


def authorize(var, workspace, authorization, scope):
    if not authorization.startswith("Bearer ") or scope not in ("push", "certified"):
        return None
    digest = hashlib.sha256(authorization[7:].encode()).hexdigest()
    return next((row for row in settings(var)["tokens"] if not row["revoked"] and row["scope"] == scope
                 and row["workspace"] == workspace and secrets.compare_digest(row["digest"], digest)), None)


def _fingerprint(paths, period, kind):
    digest = hashlib.sha256(f"{period}/{kind}".encode())
    files = []
    for path in paths:
        with path.open("rb") as handle:
            files.append(hashlib.file_digest(handle, "sha256").digest())
    for fingerprint in sorted(files):
        digest.update(fingerprint)
    return digest.hexdigest()


def _import(var, token, paths, spec):
    period, kind = spec["period"], spec.get("kind", "period")
    store = PeriodResultStore(var)
    if kind == "period":
        window = store.import_result(paths, period=period, as_of=spec.get("as_of"), currency=spec.get("currency"),
                                     unit=spec.get("unit"), source_system=spec.get("source_system") or token["name"],
                                     close_status=spec.get("close_status"), direction=spec.get("direction"),
                                     column_roles=spec.get("column_roles"), imported_by="channel-" + token["id"],
                                     actor="assistant")
        return dict(id=window["id"], version=window["version"], task_id=window["task_id"],
                    issues=len(window["warnings"]))
    window = store.current(period)
    if not window:
        raise FoundryError("请先推送本期月结结果包")
    task = store.tasks.get(window["task_id"])
    if kind == "template":
        if len(paths) != 1:
            raise FoundryError("每次只推送一份标准模板")
        result = import_workbook(task, paths[0], actor="assistant")
        if not result:
            raise FoundryError("未识别出标准模板")
        return dict(id=result["version"], task_id=task.id, issues=len(result["issues"]))
    from foundry.billing_detail import BillingDetailStore
    record = BillingDetailStore(task, actor="assistant").add(kind, paths, name=paths[0].name)
    return dict(id=record["id"], task_id=task.id, issues=len(list_issues(task)))


def latest_imports(var):
    """The last attempt per channel, including retries that reused another channel's import."""
    data = settings(var)
    recent = dict(data.get("channel_activity", {}))
    for row in sorted(data["imports"].values(), key=lambda item: item["received_at"], reverse=True):
        recent.setdefault(row["channel_id"], row)
    safe = ("actor", "period", "kind", "received_at", "files", "status", "reason", "duplicate", "version", "issues")
    return [{**{k: t[k] for k in ("id", "scope", "name", "owner", "revoked")},
             "latest": {k:v for k,v in recent[t["id"]].items() if k in safe} if t["id"] in recent else None}
            for t in data["tokens"] if t["scope"] in ("push", "inbox")]


def push(var, token, paths, spec):
    if token["scope"] not in ("push", "inbox") or token["revoked"]:
        raise FoundryError("导入通道无效")
    kind = spec.get("kind", "period")
    period = valid_period(spec.get("period"))
    if kind not in KINDS or not paths:
        raise FoundryError("请选择月结套表、标准模板或收费明细")
    digest = _fingerprint(paths, period, kind)
    info = dict(channel_id=token["id"], actor="channel-" + token["id"], period=period, kind=kind,
                received_at=now_iso(), files=[p.name for p in paths])
    folder = var / "integrations"
    with exclusive(folder / (digest + ".lock"), timeout=300):
        previous = settings(var)["imports"].get(digest)
        if previous and previous["status"] == "ok":
            retry = {**previous, **info, "duplicate": True}
            with change(var) as state:
                state.setdefault("channel_activity", {})[token["id"]] = retry
            return retry
        try:
            result = _import(var, token, paths, spec)
        except FoundryError as exc:
            with change(var) as state:
                state["imports"][digest] = {**info, "status": "blocked", "reason": str(exc)[:400]}
                state.setdefault("channel_activity", {})[token["id"]] = state["imports"][digest]
            notify(var, "import_failed", token["id"] + digest, period=period, owner=token["owner"])
            raise
        response = {**info, **result, "status": "ok", "duplicate": False}
        with change(var) as state:
            state["imports"][digest] = response
            state.setdefault("channel_activity", {})[token["id"]] = response
    event = "period_imported" if kind == "period" else "template_imported"
    notify(var, event, result["id"], period=period, owner=token["owner"])
    if kind == "period":
        from foundry.alerts import evaluate
        evaluate(var, PeriodResultStore(var).get(result["id"]))
    return response


def scan(var, token):
    if token["scope"] != "inbox" or token["revoked"]:
        raise FoundryError("对象存储通道无效")
    inbox = var / "integrations/incoming" / token["id"]
    inbox.mkdir(parents=True, mode=0o700, exist_ok=True)
    if inbox.resolve() != inbox.absolute():
        raise FoundryError("导入目录不可为符号链接")
    results = []
    for manifest in sorted(inbox.glob("*/manifest.json")):
        if manifest.resolve() != manifest.absolute() or not manifest.is_file() or manifest.stat().st_size > 65536:
            raise FoundryError("通道清单不可用")
        spec = read_json(manifest)
        names = spec.get("files") if isinstance(spec, dict) else None
        if not isinstance(names, list) or not all(isinstance(n, str) and
                re.fullmatch(r"[^/\\]+\.(xlsx|csv)", n, flags=re.I) for n in names):
            raise FoundryError("清单文件名仅限本目录下的 Excel 或 CSV 文件")
        paths = [manifest.parent / name for name in names]
        if any(p.resolve() != p.absolute() or not p.is_file() for p in paths):
            raise FoundryError("清单引用的文件不存在或越出目录")
        try:
            results.append(push(var, token, paths, spec))
        except FoundryError as exc:
            results.append({"status": "blocked", "reason": str(exc)[:400]})
    return results
