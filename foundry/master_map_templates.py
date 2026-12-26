"""项目对照表模板: a confirmed project map kept beside ``tasks/``, so next month's task starts from it.

Most property companies have no master data a mapping could be read from: which billing-system name
is which contract project is something the manager settles by hand, once. The template is where that
settlement outlives the task it was made in. Each one carries the name and scope the manager gave it
(「华宸物业·海口」), because a task has no company field: a task picks one template explicitly and is
matched only against it, so company A's project names never reach company B's task.

Layout, one folder per template under ``<var>/master-maps/``::

    <template_id>/template.json        name, scope, disabled, settings (rewritten in place)
    <template_id>/versions/000001.json one per confirmation, never rewritten

Folder safety, the lock and the integrity hash follow ``structure_templates.TemplateRegistry``. The
integrity hash catches a damaged file, not a deliberate edit: anyone who can write the var root can
recompute it. Practice tasks keep a separate shelf (``sample_marker.is_sample``), so a mapping made on
the 华宸 example never pre-fills a customer's task.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
import uuid
from pathlib import Path
from typing import Any

from foundry.errors import FoundryError

SHELF_DIRNAME = "master-maps"
SHELF_LOCK = "master-maps.lock"
SAMPLE_SHELF_DIRNAME = "master-maps-sample"
SAMPLE_SHELF_LOCK = "master-maps-sample.lock"
DOMAIN = "foundry.finance.master_map_templates.v1"
VERSION_DOMAIN = "foundry.finance.master_map_template_versions.v1"
TEMPLATE_ID = re.compile(r"^[0-9a-f]{32}$")
VERSION_NAME = re.compile(r"^\d{6}$")
MAX_NAME = 100
MAX_SCOPE = 200
# Settings are the calculation choices a template carries to next month (contract columns, fee items,
# billing rules); a free object, bounded so a template stays a small file.
MAX_SETTINGS_BYTES = 256 * 1024


def _digest(value: Any) -> str:
    from foundry.analysis import _hash

    return _hash(value)


def _now() -> str:
    from foundry.task import now_iso

    return now_iso()


def clean_label(value: Any, label: str, maximum: int, *, required: bool) -> str:
    text = unicodedata.normalize("NFC", str(value if value is not None else "")).strip()
    if required and not text:
        raise FoundryError(f"{label} is required")
    if len(text) > maximum:
        raise FoundryError(f"{label} is at most {maximum} characters")
    if any(unicodedata.category(char) == "Cc" for char in text):
        raise FoundryError(f"{label} cannot contain control characters")
    return text


class MasterMapShelf:
    """The project-map templates of one var root (or its practice shelf)."""

    def __init__(self, var_root, *, sample: bool = False) -> None:
        self.var_root = Path(var_root)
        self.sample = bool(sample)
        self.root = self.var_root / (SAMPLE_SHELF_DIRNAME if sample else SHELF_DIRNAME)
        self.lock_path = self.var_root / (SAMPLE_SHELF_LOCK if sample else SHELF_LOCK)

    # --- paths -----------------------------------------------------------------------------------

    def _inside(self, path: Path) -> Path:
        """Refuse anything that leaves the shelf or walks a symlink (TemplateRegistry._inside)."""
        root = self.root.resolve()
        if not path.resolve().is_relative_to(root):
            raise FoundryError("project map template path escapes the shelf")
        current = path
        while True:
            if current.is_symlink():
                raise FoundryError("project map template paths cannot use symbolic links")
            if current.resolve() == root:
                break
            if current == current.parent:
                raise FoundryError("project map template path has no shelf ancestor")
            current = current.parent
        return path

    def _folder(self, template_id: str) -> Path:
        if not isinstance(template_id, str) or not TEMPLATE_ID.fullmatch(template_id):
            raise FoundryError(f"invalid project map template id: {template_id}")
        return self._inside(self.root / template_id)

    def _header_path(self, template_id: str) -> Path:
        return self._inside(self._folder(template_id) / "template.json")

    def _versions_dir(self, template_id: str) -> Path:
        return self._inside(self._folder(template_id) / "versions")

    def _load(self, path: Path) -> dict[str, Any]:
        try:
            record = json.loads(path.read_text(encoding="utf8"))
        except (OSError, ValueError) as exc:
            raise FoundryError(f"project map template is unavailable: {path.parent.name}") from exc
        check = dict(record) if isinstance(record, dict) else {}
        digest = check.pop("_integrity_hash", None)
        if not digest or digest != _digest(check):
            raise FoundryError("project map template integrity check failed")
        return record

    def _commit(self, path: Path, record: dict[str, Any]) -> dict[str, Any]:
        """Write one record; the caller holds the shelf lock."""
        from foundry.analysis_data import json_value
        from foundry.fsutil import write_json_atomic

        self._inside(path)
        payload = {key: value for key, value in json_value(record).items() if key != "_integrity_hash"}
        payload["_integrity_hash"] = _digest(payload)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._inside(path)
        write_json_atomic(path, payload)
        return payload

    def _locked(self):
        from foundry.locking import exclusive

        self.root.mkdir(parents=True, exist_ok=True)
        self._inside(self.root)
        return exclusive(self.lock_path, timeout=10)

    # --- reading ---------------------------------------------------------------------------------

    def list(self) -> list[dict[str, Any]]:
        if not self.root.is_dir():
            return []
        self._inside(self.root)
        headers = []
        for folder in self.root.iterdir():
            if not TEMPLATE_ID.fullmatch(folder.name):
                continue
            path = self._inside(folder / "template.json")
            if path.is_file():
                headers.append(self._load(path))
        return sorted(headers, key=lambda row: (str(row.get("created_at") or ""), row["id"]))

    def read(self, template_id: str) -> dict[str, Any]:
        path = self._header_path(template_id)
        if not path.is_file():
            raise FoundryError(f"project map template not found: {template_id}")
        return self._load(path)

    def versions(self, template_id: str) -> list[dict[str, Any]]:
        folder = self._versions_dir(template_id)
        if not folder.is_dir():
            return []
        records = [
            self._load(self._inside(path))
            for path in folder.glob("*.json")
            if VERSION_NAME.fullmatch(path.stem)
        ]
        return sorted(records, key=lambda row: int(row.get("version", 0)))

    def latest(self, template_id: str) -> dict[str, Any] | None:
        versions = self.versions(template_id)
        return versions[-1] if versions else None

    # --- writing ---------------------------------------------------------------------------------

    def _assert_unique_name(self, name: str, *, except_id: str | None = None) -> None:
        # Two templates under one name is exactly the mix-up the name exists to prevent.
        folded = name.casefold()
        for row in self.list():
            if row["id"] != except_id and str(row.get("name") or "").casefold() == folded:
                raise FoundryError(f"a project map template is already named {name}")

    def create(self, name: Any, scope: Any = "", *, source_task_id: str | None = None,
               created_for_version: str | None = None) -> dict[str, Any]:
        """A new, empty template. ``created_for_version`` makes a retried confirmation find the header
        its first attempt made instead of refusing a second one under the same name."""
        name = clean_label(name, "template name", MAX_NAME, required=True)
        scope = clean_label(scope, "template scope", MAX_SCOPE, required=False)
        with self._locked():
            if created_for_version:
                for row in self.list():
                    if row.get("created_for_version") == created_for_version:
                        return row
            self._assert_unique_name(name)
            now = _now()
            record = {
                "id": uuid.uuid4().hex,
                "schema_version": 1,
                "domain": DOMAIN,
                "name": name,
                "scope": scope,
                "disabled": False,
                "settings": {},
                "created_at": now,
                "updated_at": now,
                "created_from_task": source_task_id,
                "created_for_version": created_for_version,
            }
            folder = self._inside(self.root / record["id"])
            folder.mkdir(parents=True, exist_ok=False)
            return self._commit(self._header_path(record["id"]), record)

    def _update(self, template_id: str, **changes: Any) -> dict[str, Any]:
        with self._locked():
            current = self.read(template_id)
            if "name" in changes:
                self._assert_unique_name(changes["name"], except_id=template_id)
            return self._commit(self._header_path(template_id), {**current, **changes, "updated_at": _now()})

    def rename(self, template_id: str, name: Any, scope: Any = None) -> dict[str, Any]:
        changes: dict[str, Any] = {"name": clean_label(name, "template name", MAX_NAME, required=True)}
        if scope is not None:
            changes["scope"] = clean_label(scope, "template scope", MAX_SCOPE, required=False)
        return self._update(template_id, **changes)

    def set_disabled(self, template_id: str, disabled: bool = True) -> dict[str, Any]:
        return self._update(template_id, disabled=bool(disabled))

    def save_settings(self, template_id: str, settings: Any) -> dict[str, Any]:
        from foundry.analysis import _bytes

        if not isinstance(settings, dict):
            raise FoundryError("template settings must be an object")
        if len(_bytes(settings)) > MAX_SETTINGS_BYTES:
            raise FoundryError("template settings are at most 256 KiB")
        return self._update(template_id, settings=settings)

    def delete(self, template_id: str) -> dict[str, Any]:
        """Remove the template and every version of it. Used to clear a template that names a client;
        tasks keep their own confirmed versions, so nothing a run read goes with it."""
        with self._locked():
            folder = self._folder(template_id)
            if not folder.is_dir():
                raise FoundryError(f"project map template not found: {template_id}")
            shutil.rmtree(folder)
        return {"id": template_id, "deleted": True}

    def add_version(self, template_id: str, *, content: dict[str, Any], content_hash: str,
                    source_task_id: str, source_version_id: str) -> dict[str, Any]:
        """File one confirmation as the template's next version. A retry of the same confirmation
        (same ``source_version_id``) returns the version it already filed."""
        with self._locked():
            header = self.read(template_id)
            existing = self.versions(template_id)
            for row in existing:
                if row.get("source_version_id") == source_version_id:
                    return row
            if header.get("disabled"):
                raise FoundryError("this project map template is disabled; enable it or choose another")
            previous = existing[-1] if existing else None
            number = int(previous["version"]) + 1 if previous else 1
            record = {
                "schema_version": 1,
                "domain": VERSION_DOMAIN,
                "template_id": template_id,
                "version": number,
                "created_at": _now(),
                "source_task_id": source_task_id,
                "source_version_id": source_version_id,
                "content_hash": content_hash,
                "content": {**content, "mappings": _learned_from(content.get("mappings") or [], previous, source_task_id)},
            }
            path = self._inside(self._versions_dir(template_id) / f"{number:06d}.json")
            if path.exists():
                raise FoundryError("project map template version already exists")
            return self._commit(path, record)


def _learned_from(mappings: list[dict], previous: dict | None, task_id: str) -> list[dict]:
    """Each mapping says which task first settled it, so a pre-filled row can name where it came from."""
    before = {
        (row.get("source"), row.get("key")): row
        for row in ((previous or {}).get("content") or {}).get("mappings") or []
    }
    kept = []
    for row in mappings:
        prior = before.get((row.get("source"), row.get("key")))
        same = prior is not None and all(
            prior.get(field) == row.get(field) for field in ("project_code", "treatment")
        )
        kept.append({**row, "learned_from_task": prior.get("learned_from_task") if same else task_id})
    return kept


def public_template(shelf: MasterMapShelf, header: dict[str, Any], *, include_settings: bool = False) -> dict[str, Any]:
    latest = shelf.latest(header["id"])
    content = (latest or {}).get("content") or {}
    payload = {
        "id": header["id"],
        "name": header.get("name") or "",
        "scope": header.get("scope") or "",
        "disabled": bool(header.get("disabled")),
        "created_at": header.get("created_at"),
        "updated_at": header.get("updated_at"),
        "has_settings": bool(header.get("settings")),
        "version_count": int(latest["version"]) if latest else 0,
        "latest": None if latest is None else {
            "version": latest["version"],
            "created_at": latest.get("created_at"),
            "source_task_id": latest.get("source_task_id"),
            "content_hash": latest.get("content_hash"),
            "project_count": len(content.get("standard_projects") or []),
            "mapping_count": len(content.get("mappings") or []),
        },
    }
    if include_settings:
        payload["settings"] = dict(header.get("settings") or {})
    return payload


def shelf_for(task) -> MasterMapShelf:
    """A practice task reads and writes the practice shelf. ``is_sample``, not ``uses_sample_shelf``:
    the exception the latter keeps for the old 6 月 practice task is about structure templates it had
    already written, and no project-map template predates this shelf."""
    from foundry.sample_marker import is_sample

    return MasterMapShelf(task.store.var_root, sample=is_sample(task))


def learns(task) -> bool:
    """The reference task neither learns nor applies a template: its map is the example's own."""
    from foundry.sample_marker import is_reference

    return not is_reference(task)


def template_settings(shelf: MasterMapShelf, template_id: str) -> dict[str, Any]:
    """The calculation settings a template carries (contract to cash reads them for next month)."""
    return dict(shelf.read(template_id).get("settings") or {})
