"""Workspace-owned, immutable month-close snapshots and their task references."""
from __future__ import annotations

import json
import os
import re
import tempfile
import uuid
from datetime import date
from pathlib import Path
from typing import TypedDict

from foundry.analysis import AnalysisStore, _assert_id
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.structure_proposal import has_undecided_direction
from foundry.structure_records import MANAGER
from foundry.task import TaskStore, now_iso


class PeriodResultWindow(TypedDict):
    id: str
    period: str
    version: int
    previous_id: str | None
    as_of: str
    currency: str
    unit: str
    close_status: str
    source_system: str
    imported_by: str
    created_at: str
    task_id: str
    snapshot_ids: list[str]
    warnings: list[dict]


def valid_period(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value) or value.startswith("0000"):
        raise FoundryError("期间必须为 YYYY-MM")
    return value


def valid_date(value):
    try:
        if date.fromisoformat(str(value)).isoformat() == value:
            return value
    except ValueError:
        pass
    raise FoundryError("统计日必须为 YYYY-MM-DD")


def read_json(path, default=None):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FoundryError("期间记录损坏或不可读") from exc


def _declaration(sheet, roles, direction):
    if has_undecided_direction(sheet):
        if not direction:
            raise FoundryError("DIRECTION_UNDECIDED 借贷方向未定，请先确定方向")
        for pair in sheet["amount_pairs"]:
            if pair.get("primary") and pair["direction"]["kind"] == "undecided":
                pair["direction"] = {"kind": direction}
    if roles:
        from foundry.structure_snapshot import CANONICAL_NAMES
        columns = {col["letter"]: col for col in sheet["columns"]}
        if (not isinstance(roles, dict) or set(roles) - set(columns) or not all(isinstance(v, str) for v in roles.values())
                or len(roles) != len(set(roles.values()))):
            raise FoundryError("列角色必须按工作表、Excel 列字母填写")
        for letter, role in roles.items():
            if role in ("actual", "budget", "prior", "ytd", "current", "revenue", "cost", "expense"):
                columns[letter].update(role="unknown", stable_name=role, include=True)
            elif isinstance(role, str) and role in CANONICAL_NAMES:
                columns[letter].update(role=role, include=True)
            else:
                raise FoundryError("未知的列角色")
        if sheet["basis_kind"] == "closed_statement":
            sheet["statement_roles"] = roles
    return {**sheet, "decision": "table"}


def require_health(health, name):
    if health.get("status") != "checked" or health.get("truncated"):
        raise FoundryError("WORKBOOK_HEALTH_INCOMPLETE 工作簿检查未完成")
    for issue in health["issues"]:
        if issue["code"] in ("cached_error", "formula_without_cache"):
            raise FoundryError(f'{issue["code"]} {name} 有 {issue["count"]} 个单元格错误或缺少公式缓存值')


def _prepare(task, paths, metadata, actor, roles, direction):
    from foundry.structure_templates import TemplateRegistry, apply_matching_templates, same_statement_layout, sheet_pattern

    service = FinanceStore(task, actor=actor)
    from foundry.period_quality import date_notice, inspect_sheet

    warnings = []
    checks = []
    confirmed = []
    unused = set(roles)
    templates = None

    def prepare_sheets(store, sheets):
        # Read only workspace-approved shapes. Keep this import's declarations
        # in staging until every file has passed validation and the pack is live.
        nonlocal templates
        if templates is None:
            templates = [t for t in TemplateRegistry(task.store.archive_root).list()
                         if not t.get("disabled") and t.get("weight", 0) > 0]
        prepared, matches = [], []
        for sheet in sheets:
            adoptable = sheet.get("reason") == "presentation_sheet" and sheet.get("adoptable")
            if (sheet["sheet"] in roles or has_undecided_direction(sheet)
                    or (not adoptable and (sheet.get("blocked_reason") or sheet.get("decision") != "table"))):
                prepared.append(sheet)
                continue
            # Identical headers alone cannot turn a different report into a statement.
            pattern = sheet_pattern(sheet["sheet"])
            candidates = [t for t in templates if t["sheet_pattern"] == pattern
                          and t["declaration"].get("basis_kind") == sheet.get("basis_kind")]
            original = sheet
            if sheet.get("basis_kind") == "closed_statement":
                candidates = [t for t in candidates if same_statement_layout(sheet, t)]
                if len(candidates) == 1:
                    saved = candidates[0]["declaration"].get("statement_roles")
                    if saved:
                        sheet = _declaration({**sheet, "columns": [dict(c) for c in sheet["columns"]]}, saved, direction)
                elif len(candidates) > 1:
                    candidates = []
            filled, found = apply_matching_templates(store, [sheet], templates=candidates)
            prepared.append(filled[0] if found and found[0]["auto_apply"] else original)
            matches.extend(found)
        return prepared, matches

    for path in paths:
        path = Path(path)
        if path.suffix.lower() not in (".xlsx", ".csv"):
            raise FoundryError("期间结果只接受 .xlsx 或 .csv")
        from foundry.import_schema import check_sensitive_headers
        def inspect(sheet, filename=path.name):
            check = inspect_sheet(sheet)
            checks.append({**check, "file": filename})
            if check["count"]:
                warnings.append({"code": "invalid_calendar_date", "file": filename, "count": check["count"],
                                 "message": f"{filename} · {date_notice(check)}"})

        check_sensitive_headers(path, inspect_sheet=inspect)
        record = service.analysis.add_dataset(path, name=path.name, metadata=metadata, allow_duplicate=True, close_result=True)
        if path.suffix.lower() != ".xlsx":
            continue
        health = record["workbook_health"]
        warnings.extend({"file": path.name, "message": f'{path.name} · {issue["code"]} × {issue["count"]}', **issue} for issue in health["issues"])
        proposal = service.structure_propose(record["id"], prepare_sheets=prepare_sheets)
        sheets = []
        for sheet in proposal["sheets"]:
            if has_undecided_direction(sheet) and not direction:
                raise FoundryError("DIRECTION_UNDECIDED 借贷方向未定，请先确定方向")
            if (sheet["decision"] == "table" and not sheet.get("blocked_reason")) or sheet.get("adoptable"):
                unused.discard(sheet["sheet"])
                sheets.append(_declaration(sheet, roles.get(sheet["sheet"]), direction))
        if sheets:
            spec = {"dataset_id": record["id"], "revision": proposal["revision"], "sheets": sheets}
            result = service.structure_proposal_confirm(spec, period_import=True)
            # An unrelated matched sheet must not defer a manager's explicit correction.
            confirmed.extend(s for s in result["sheets"] if result["sheet_sources"][s["sheet"]] == MANAGER)
        else:
            warnings.append({"file": path.name, "code": "structure_review", "message": "请确认表结构", "count": 1})
    if unused:
        raise FoundryError("列角色指向未识别的工作表")
    if checks:
        write_json_atomic(task.root / "analysis" / "period_quality.json", checks)
    return warnings, confirmed


class PeriodResultStore:
    def __init__(self, var):
        self.var = Path(var)
        self.root = self.var / "period_results"
        self.root.mkdir(parents=True, exist_ok=True)
        self.tasks = TaskStore(self.var)

    def get(self, window_id) -> PeriodResultWindow:
        window = read_json(self.root / _assert_id(window_id) / "window.json")
        if not window or window["id"] != window_id:
            raise FoundryError("期间结果不存在")
        return window

    def _reference_rows(self):
        from foundry.sample_marker import read_marker
        for task in self.tasks.list():
            marker = read_marker(task) or {}
            if marker.get("kind") != "reference" or not marker.get("ready"):
                continue
            window = read_json(task.root / "sample_period/window.json")
            if not window or window.get("task_id") != task.id or not window.get("sample"):
                continue
            version = marker.get("version")
            yield (version if isinstance(version, int) else 0), {
                **window, "version": 0, "previous_id": None, "close_status": "external_closed",
                "source_system": "华宸物业示例", "imported_by": "示例预置",
                "created_at": task.meta()["created_at"], "warnings": []}

    def references(self):
        """One version-zero choice per period, even after a sample pack upgrade.

        Explicit window IDs still address older completed examples. Real imports
        never participate in this selection.
        """
        latest = {}
        for version, row in self._reference_rows():
            rank = (version, row["created_at"], row["id"])
            if row["period"] not in latest or rank > latest[row["period"]][0]:
                latest[row["period"]] = rank, row
        return sorted((row for _, row in latest.values()), key=lambda r: r["created_at"], reverse=True)

    def resolve(self, window_id):
        _assert_id(window_id)
        if (self.root / window_id / "window.json").is_file():
            return self.get(window_id)
        reference = next((w for _, w in self._reference_rows() if w["id"] == window_id), None)
        if not reference:
            raise FoundryError("期间结果不存在")
        return reference

    def windows(self):
        return sorted((self.get(path.parent.name) for path in self.root.glob("*/window.json")
                       if re.fullmatch("[a-f0-9]{32}", path.parent.name)),
                      key=lambda w: (w["period"], w["version"]), reverse=True)

    def current(self, period):
        return next((w for w in self.windows() if w["period"] == period), None)

    def import_result(self, paths, *, period, as_of, currency, unit, close_status, source_system,
                      imported_by, actor="manager", column_roles=None, direction=None):
        if not paths or not all(isinstance(s, str) and 0 < len(s.strip()) <= 200 for s in
                                (period, as_of, currency, unit, source_system, imported_by)):
            raise FoundryError("MISSING_SCOPE 请提供文件、期间、截至日、币种、单位、来源系统和导入人")
        valid_period(period)
        valid_date(as_of)
        if close_status not in ("external_closed", "post_close_adjusted", "preliminary_closed"):
            raise FoundryError("未知结账状态")
        if direction not in (None, "", "debit_positive", "credit_positive"):
            raise FoundryError("未知借贷方向")
        if column_roles is not None and not isinstance(column_roles, dict):
            raise FoundryError("列角色必须为对象")
        wid = uuid.uuid4().hex
        metadata = dict(period=period, as_of=as_of, currency=currency.strip(), unit=unit.strip(),
                        close_status=close_status, source_system=source_system.strip(), period_result_id=wid)
        # Parse and validate the entire pack away from the task namespace. A rejected
        # second file never publishes the first, creates a task, or changes a session.
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            staging = TaskStore(Path(temp)).create(title=period, period=period, make_current=False)
            staging.store.archive_root = self.var
            warnings, confirmed = _prepare(staging, paths, metadata, actor, column_roles or {}, direction)
            with exclusive(self.root / "import.lock", timeout=60):
                old = self.current(period)
                monthly = self.tasks.create(title=f"{period} 月度分析", period=period, kind="monthly", make_current=False)
                base = self.root / wid
                base.mkdir()
                (staging.root / "analysis").rename(base / "analysis")
                window = dict(**metadata, id=wid, previous_id=old["id"] if old else None,
                              version=old["version"] + 1 if old else 1, imported_by=imported_by,
                              created_at=now_iso(), task_id=monthly.id, warnings=warnings,
                              snapshot_ids=sorted(p.parent.name for p in (base / "analysis/datasets").glob("*/meta.json")))
                owners = monthly.root / "owners.json"
                if old and owners.exists():
                    # Keep the task's live assignments for import notifications
                    # and next-period defaults. Freeze the prior version's copy.
                    write_json_atomic(self.root / old["id"] / "owners.json", read_json(owners))
                self._attach(window, monthly)
                if not old and not owners.exists():
                    prior = max((w for w in self.windows() if w["period"] < period),
                                key=lambda w: (w["period"], w["version"]), default=None)
                    if prior:
                        previous = read_json(self.tasks.get(prior["task_id"]).root / "owners.json")
                        if previous:
                            write_json_atomic(owners, previous)
                if close_status in {"external_closed", "post_close_adjusted"}:
                    from foundry.board_schedule import seal
                    seal(monthly, wid, monthly=True)
                write_json_atomic(base / "window.json", window)
                if confirmed:
                    from foundry.structure_templates import remember_declaration
                    try:
                        remember_declaration(FinanceStore(monthly, actor=actor), confirmed)
                    except (FoundryError, OSError):
                        # The version is already visible. A shelf failure must not
                        # turn a successful import into a retry and a second version.
                        warnings.append({"code": "template_save_failed", "count": 1,
                                         "message": "本期已导入，部分表结构未能保存为工作空间模板。"})
                        write_json_atomic(base / "window.json", window)
                return window

    def attach(self, window_id, task_id):
        with exclusive(self.root / "import.lock"):
            task = self.tasks.get(task_id)
            from foundry.sample_marker import is_sample
            if is_sample(task) or task.lifecycle_status() != "active" or task.meta()["kind"] != "topic":
                raise FoundryError("月度分析只能引用本期的最新版本")
            return self._attach(self.get(window_id), task)

    def _attach(self, window, task):
        # Each task has its own small signed metadata. Immutable data and source
        # bytes are hard links, so purging a topic cannot destroy the originals.
        analysis = AnalysisStore(task)
        source = self.root / window["id"] / "analysis"
        created = []
        with exclusive(task.lock_path, timeout=60):
            meta = task.meta()
            if meta.get("kind") == "monthly" and window.get("previous_id"):
                from foundry.period_view import billing_inputs

                old = self.get(window["previous_id"])
                write_json_atomic(self.root / old["id"] / "billing.json", billing_inputs(task, old))
            try:
                for sid in window["snapshot_ids"]:
                    folder = analysis._inside(analysis.root / "datasets" / sid)
                    raw = source / "datasets" / sid
                    if folder.exists():
                        if analysis._read(folder / "meta.json")["metadata"].get("period_result_id") != window["id"]:
                            raise FoundryError("期间快照引用冲突")
                        continue
                    folder.mkdir(parents=True)
                    created.append(folder)
                    record = read_json(raw / "meta.json")
                    for name in (record["source_file"], "data.json"):
                        os.link(raw / name, folder / name)
                    _copy_record(analysis, record, folder / "meta.json", window)
                for path in sorted((source / "finance").glob("structure_*/*.json")):
                    target = analysis._inside(analysis.root / path.relative_to(source))
                    if not target.exists():
                        created.append(target)
                        _copy_record(analysis, read_json(path), target)
                meta.update(period=window["period"], period_result_id=window["id"])
                task.save_meta(meta)
            except Exception:
                import shutil
                for path in reversed(created):
                    if path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink(missing_ok=True)
                raise
        return meta


def _copy_record(analysis, record, path, window=None):
    from foundry.analysis import _hash
    digest = record.pop("_integrity_hash", None)
    if digest != _hash(record):
        raise FoundryError("期间快照校验失败")
    if window:
        record["period_result_id"] = window["id"]
        # Staging is file-backed. Restore add_dataset(allow_duplicate=True)
        # when publishing to PostgreSQL: a revised pack can keep unchanged files.
        if analysis.task.store.db:
            record["duplicate_allowed"] = True
        record["metadata"].update(period_result_id=window["id"], close_status=window["close_status"],
                                  period=window["period"], as_of=window["as_of"],
                                  currency=window["currency"], unit=window["unit"])
    record["task_id"] = analysis.task.id
    analysis._write_locked(path, record)
