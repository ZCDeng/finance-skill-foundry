from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
from pathlib import Path

from foundry.errors import FoundryError
from foundry.resources import resource_dir

BUNDLED_IDS = (
    "financial-statements",
    "reconciliation",
    "variance-analysis",
    "journal-entry",
)
BUNDLED_PACKS = ("setup", "close", "bva", "cash")

METHOD_RESOURCE_NAMES = (
    "FOUNDRY.md", "CONNECTORS.md", "report-visuals.md", "NOTICE", "LICENSE",
    "accounting-basis.md", "close-checklist.md", "model-checks.md", "forecast-models.md",
)
METHOD_ENTRY_IDS = BUNDLED_IDS + BUNDLED_PACKS


_evaluation_methods: ContextVar[Path | None] = ContextVar("evaluation_methods", default=None)


@contextmanager
def evaluation_methods(executable: Path, selected: Path):
    """The isolated observer may select only its own or the frozen CLI's method tree."""
    path = selected.resolve(strict=True)
    bundled = executable.resolve().parent / "_internal" / "foundry" / "resources" / "method"
    if path != resource_dir("method").resolve() and path != bundled:
        raise ValueError("unexpected method tree")
    token = _evaluation_methods.set(path)
    try:
        yield
    finally:
        _evaluation_methods.reset(token)


def method_root() -> Path:
    return _evaluation_methods.get() or resource_dir("method")


def bundled_skill_dirs() -> dict[str, Path]:
    root = method_root()
    return {skill_id: root / skill_id for skill_id in BUNDLED_IDS}


def bundled_skill_files() -> dict[str, Path]:
    return {skill_id: path / "SKILL.md" for skill_id, path in bundled_skill_dirs().items()}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _resource_manifest() -> dict[str, object]:
    root = method_root()
    resources: list[dict[str, object]] = []
    for name in METHOD_RESOURCE_NAMES:
        path = root / name
        item: dict[str, object] = {"resource": name, "path": str(path), "exists": path.is_file()}
        if path.is_file():
            item.update(sha256=_sha256(path), bytes=path.stat().st_size)
        resources.append(item)
    matrix = root / "support-matrix.json"
    support: dict[str, object] = {"path": str(matrix), "exists": matrix.is_file()}
    if matrix.is_file():
        support.update(sha256=_sha256(matrix), content=json.loads(matrix.read_text(encoding="utf-8")))
    return {"resources": resources, "support_matrix": support}


def bundled_skill_manifest() -> dict[str, object]:
    root = method_root()
    skills: list[dict[str, object]] = []
    missing: list[str] = []
    for skill_id, path in bundled_skill_files().items():
        item: dict[str, object] = {
            "id": skill_id,
            "dir": str(path.parent),
            "file": str(path),
            "exists": path.is_file(),
        }
        if path.is_file():
            item["sha256"] = _sha256(path)
            item["bytes"] = path.stat().st_size
        else:
            missing.append(skill_id)
        skills.append(item)
    return {
        "root": str(root),
        "ids": list(BUNDLED_IDS),
        "exists": root.is_dir() and not missing,
        "source": "repo" if root == Path(__file__).resolve().parents[1] / "method" else "package",
        "skills": skills,
        "missing": missing,
        **_resource_manifest(),
    }


def bundled_pack_dirs() -> dict[str, Path]:
    root = method_root()
    return {pack_id: root / pack_id for pack_id in BUNDLED_PACKS}


def bundled_pack_files() -> dict[str, Path]:
    return {pack_id: path / "SKILL.md" for pack_id, path in bundled_pack_dirs().items()}


def bundled_pack_manifest() -> dict[str, object]:
    root = method_root()
    packs: list[dict[str, object]] = []
    missing: list[str] = []
    for pack_id, path in bundled_pack_files().items():
        item: dict[str, object] = {
            "id": pack_id,
            "dir": str(path.parent),
            "file": str(path),
            "exists": path.is_file(),
        }
        if path.is_file():
            item["sha256"] = _sha256(path)
            item["bytes"] = path.stat().st_size
        else:
            missing.append(pack_id)
        packs.append(item)
    registry = root / "packs.json"
    return {
        "root": str(root),
        "ids": list(BUNDLED_PACKS),
        "exists": root.is_dir() and not missing and registry.is_file(),
        "source": "repo" if root == Path(__file__).resolve().parents[1] / "method" else "package",
        "packs": packs,
        "missing": missing,
        "registry": str(registry) if registry.is_file() else None,
        **_resource_manifest(),
    }


def read_method_resource(skill_id: str, resource_name: str) -> dict[str, object]:
    if skill_id not in METHOD_ENTRY_IDS:
        raise FoundryError(f"unknown method skill: {skill_id}")
    if resource_name not in METHOD_RESOURCE_NAMES:
        raise FoundryError(f"method resource is not allowed: {resource_name}")
    root = method_root()
    path = root / resource_name
    resolved = path.resolve()
    root_resolved = root.resolve()
    if root_resolved not in resolved.parents and resolved != root_resolved:
        raise FoundryError(f"method resource escaped root: {resource_name}")
    if not path.is_file():
        raise FoundryError(f"method resource missing: {skill_id}/{resource_name}")
    return {
        "skill": skill_id,
        "resource": resource_name,
        "path": str(path),
        "sha256": _sha256(path),
        "content": path.read_text(encoding="utf-8"),
    }
