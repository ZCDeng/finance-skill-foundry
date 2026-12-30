"""Compare live financial capabilities with the pre-Web 40e357c baseline."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))


SNAPSHOT = ROOT / "tests/fixtures/tool_inventory_40e357c.json"
ALLOWED_REMOVALS = {"launch-formulator", "stop-formulator", "purge-formulator"}


def collect():
    from foundry import method_skills as methods
    from foundry.cli import build_parser

    contracts = ROOT / "foundry/resources/tool_contracts"

    def read(name):
        return json.loads((contracts / (name + ".json")).read_text(encoding="utf-8"))

    parser = build_parser()
    commands = next(action.choices for action in parser._actions if action.dest == "cmd")
    roster = read("seat_rosters")
    seats = {**roster["seats"], "manager_only_commands": roster["manager_only_commands"]}
    schemas = {}
    for name in ("analysis", "finance", "period", "f3"):
        catalog = read(name + "_tools")
        for group in ("tools", "builtins", "author_tools"):
            if group in catalog:
                schemas[f"{name}/{group}"] = sorted(catalog[group])
    entries = {}
    for tree in (ROOT / "method", ROOT / "foundry/resources/method"):
        prefix = str(tree.relative_to(ROOT))
        for key, names in (("skills", methods.METHOD_ENTRY_IDS), ("resources", methods.METHOD_RESOURCE_NAMES)):
            entries[f"{prefix}/{key}"] = sorted(
                name for name in names if (tree / name / "SKILL.md" if key == "skills" else tree / name).is_file()
            )
        for file, collection, field in (("support-matrix", "entries", "method_id"), ("packs", "packs", "id")):
            data = json.loads((tree / (file + ".json")).read_text(encoding="utf-8"))
            entries[f"{prefix}/{file}"] = sorted(item[field] for item in data[collection])
    return {
        "cli": {"commands": sorted(commands)},
        "rosters": {key: sorted(names) for key, names in seats.items()},
        "tools": schemas,
        "methods": entries,
        "shortcuts": {"ids": sorted(item["id"] for item in read("shortcuts")["shortcuts"])},
    }


def removals(current):
    baseline = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    return [
        f"{category}/{group}: {name}"
        for category, groups in baseline.items()
        for group, names in groups.items()
        for name in sorted(set(names) - set(current.get(category, {}).get(group, ())))
        if category not in ("cli", "rosters", "tools") or name not in ALLOWED_REMOVALS
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on unapproved removals")
    args = parser.parse_args()
    current = collect()
    if not args.check:
        print(json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    for category, groups in current.items():
        print(category, sum(map(len, groups.values())))
    missing = removals(current)
    for item in missing:
        print(f"missing {item}", file=sys.stderr)
    return int(bool(missing))


if __name__ == "__main__":
    raise SystemExit(main())
