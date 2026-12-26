"""Comprehensive tests for 项目对照表 (master_map), templates, Excel round-trip, CLI, readiness and c2c."""

from __future__ import annotations

import json
import zipfile
from decimal import Decimal
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from foundry.analysis import AnalysisStore
from foundry.billing_detail import BillingDetailStore
from foundry.billing_rollup import generate_rollup
from foundry.cli import main
from foundry.contract_to_cash import calculate_contract_to_cash
from foundry.errors import FoundryError
from foundry.finance_service import FinanceStore
from foundry.master_map import (
    KIND,
    MAX_KEY_LEN,
    MAX_MAPPINGS,
    SNAPSHOT_COLUMNS,
    MasterMapStore,
    compute_content_hash,
    confirmed_snapshot,
    latest_confirmed_snapshot,
    load_mapping_for_c2c,
    master_map_staleness,
    normalize_project_name,
)
from foundry.master_map_excel import (
    COVER_SHEET,
    MAPPING_HEADERS,
    MAPPINGS_SHEET,
    PROJECT_HEADERS,
    PROJECTS_SHEET,
    export_master_map_excel,
    import_master_map_excel,
    parse_master_map_excel,
)
from foundry.master_map_templates import MasterMapShelf, learns, shelf_for, template_settings
from foundry.sample_marker import MARKER_NAME
from foundry.task import TaskStore


def _write_csv(path: Path, lines: list[str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _add_csv(task, tmp_path: Path, filename: str, lines: list[str], *, name: str | None = None) -> dict:
    path = _write_csv(tmp_path / filename, lines)
    return AnalysisStore(task).add_dataset(path, name=name or filename)


def _cli(var_root: Path, capsys, *argv: str) -> tuple[int, str, str]:
    code = main(["--var", str(var_root), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


# --- 1. Normalization & Matching --------------------------------------------------------------


def test_normalize_project_name_handles_width_prefixes_parens_and_suffixes():
    assert normalize_project_name("海口·椰林湾物业服务中心") == "椰林湾"
    assert normalize_project_name("北京-阳光花园（一期）") == "阳光花园"
    assert normalize_project_name("　观澜府 物业管理处 ") == "观澜府"
    assert normalize_project_name("ＡＢＣ　项目部") == "abc"
    assert normalize_project_name("华宸·海口市·观澜府(住宅)服务中心") == "观澜府"
    # Never empties a stem that consists solely of a suffix word.
    assert normalize_project_name("服务中心") == "服务中心"


def test_propose_from_sources_runs_matching_order_and_detects_conflicts(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="8 月经营分析", period="2026-08")
    contracts = _add_csv(task, tmp_path, "contracts.csv", [
        "项目,城市公司,业态,年化合同额",
        "椰林湾,海口,住宅,120000",
        "观澜府,海口,商办,240000",
        "翡翠海湾,三亚,住宅,180000",
        "阳光花园,海口,住宅,100000",
        "阳光花园,三亚,住宅,150000",
    ])
    billing = _add_csv(task, tmp_path, "billing.csv", [
        "项目名称,金额",
        "椰林湾,80000",                       # exact
        "海口·观澜府物业服务中心,160000",       # normalized
        "翡翠海湾北苑,90000",                  # candidate (fuzzy match to 翡翠海湾)
        "完全无关陌生项目XYZ,12000",           # unmatched
    ])

    store = MasterMapStore(task, actor="manager")
    proposal = store.propose({
        "sources": [
            {
                "source": "contract",
                "dataset_id": contracts["id"],
                "key_column": "项目",
                "city_column": "城市公司",
                "format_column": "业态",
                "amount_column": "年化合同额",
                "source_level": "项目",
                "system_name": "明源",
            },
            {
                "source": "billing",
                "dataset_id": billing["id"],
                "key_column": "项目名称",
                "amount_column": "金额",
                "source_level": "管理处",
                "system_name": "思源",
            },
        ]
    })

    assert proposal["status"] == "proposed"
    # Duplicate name across two cities (阳光花园) is NOT silently merged into standard_projects.
    project_names = [p["name"] for p in proposal["standard_projects"]]
    assert project_names == ["椰林湾", "观澜府", "翡翠海湾"]
    assert [p["code"] for p in proposal["standard_projects"]] == ["P0001", "P0002", "P0003"]

    by_pair = {(m["source"], m["key"]): m for m in proposal["mappings"]}
    assert by_pair[("contract", "阳光花园")]["treatment"] == "conflict"
    assert by_pair[("contract", "阳光花园")]["status"] == "conflict"
    assert by_pair[("contract", "阳光花园")]["project_code"] == ""

    assert by_pair[("billing", "椰林湾")]["status"] == "exact"
    assert by_pair[("billing", "椰林湾")]["project_code"] == "P0001"

    assert by_pair[("billing", "海口·观澜府物业服务中心")]["status"] == "normalized"
    assert by_pair[("billing", "海口·观澜府物业服务中心")]["project_code"] == "P0002"

    cand = by_pair[("billing", "翡翠海湾北苑")]
    assert cand["status"] == "candidate"
    assert cand["treatment"] == "unmatched"
    assert cand["project_code"] == ""  # candidates never auto-fill project_code
    assert cand["candidates"] and cand["candidates"][0]["project_code"] == "P0003"

    unmatched = by_pair[("billing", "完全无关陌生项目XYZ")]
    assert unmatched["status"] == "unmatched"
    assert unmatched["treatment"] == "unmatched"
    assert unmatched["candidates"] == []


def test_duplicate_standard_project_names_trigger_conflict_not_merge(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="重名项目")
    billing = _add_csv(task, tmp_path, "billing.csv", [
        "项目,金额",
        "阳光花园,5000",
        "海口·阳光花园物业管理处,3000",
    ])
    store = MasterMapStore(task, actor="manager")
    proposal = store.propose({
        "standard_projects": [
            {"code": "P0001", "name": "阳光花园", "city": "海口", "format": "住宅", "note": ""},
            {"code": "P0002", "name": "阳光花园", "city": "三亚", "format": "住宅", "note": ""},
        ],
        "sources": [{"source": "billing", "dataset_id": billing["id"], "key_column": "项目", "amount_column": "金额"}],
    })
    by_key = {m["key"]: m for m in proposal["mappings"]}
    for key in ("阳光花园", "海口·阳光花园物业管理处"):
        assert by_key[key]["treatment"] == "conflict"
        assert by_key[key]["status"] == "conflict"
        assert by_key[key]["project_code"] == ""
        assert {c["project_code"] for c in by_key[key]["candidates"]} == {"P0001", "P0002"}


# --- 2. Confirmation rules: needs_allocation, exclude reason, unknown code, session widening --


def test_needs_allocation_and_validation_rules_on_confirm(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="校验")
    task.record_session("top-session", role="analysis")
    task.record_session("child-session", role="analysis", parent_session_id="top-session")
    store = MasterMapStore(task, actor="manager")

    projects = [
        {"code": "001", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""},
        {"code": "002", "name": "观澜府", "city": "海口", "format": "商办", "note": ""},
    ]

    # Exclude without reason must be refused on confirm.
    bad_exclude = store.propose({
        "standard_projects": projects,
        "mappings": [{"source": "billing", "key": "杂项", "treatment": "exclude", "reason": ""}],
    })
    with pytest.raises(FoundryError, match="不纳入.*原因"):
        store.confirm({"version_id": bad_exclude["version_id"], "content_hash": bad_exclude["content_hash"]})

    # Map pointing to non-existent project_code must be refused on confirm.
    bad_code = store.propose({
        "standard_projects": projects,
        "mappings": [{"source": "billing", "key": "未知", "project_code": "P999", "treatment": "map"}],
    })
    with pytest.raises(FoundryError, match="不存在"):
        store.confirm({"version_id": bad_code["version_id"], "content_hash": bad_code["content_hash"]})

    # One-to-many split (same (source, key) -> two different project_codes) becomes needs_allocation
    # and is blocked from entering snapshot map rows; valid map & exclude rows confirm cleanly.
    mixed = store.propose({
        "standard_projects": projects,
        "mappings": [
            {"source": "contract", "key": "001", "project_code": "001", "treatment": "map"},
            {"source": "billing", "key": "公摊合并项目", "project_code": "001", "treatment": "map", "amount": "5000"},
            {"source": "billing", "key": "公摊合并项目", "project_code": "002", "treatment": "map", "amount": "3000"},
            {"source": "billing", "key": "代收水电", "treatment": "exclude", "reason": "代收代缴非物业费"},
            {"source": "billing", "key": "待定项目", "treatment": "unmatched", "amount": "1200"},
        ],
    })
    by_pair = {(m["source"], m["key"]): m for m in mixed["mappings"]}
    assert by_pair[("billing", "公摊合并项目")]["treatment"] == "needs_allocation"
    assert by_pair[("billing", "公摊合并项目")]["project_code"] == ""

    confirmed = store.confirm({
        "version_id": mixed["version_id"],
        "content_hash": mixed["content_hash"],
    })
    assert confirmed["status"] == "confirmed"
    assert confirmed["confirmed_by"] == "manager"
    ds_id = confirmed["snapshot_dataset_id"]

    # Snapshot CSV carries only map/exclude rows, exact VARCHAR (leading zero kept), version_id & content_hash.
    ds = AnalysisStore(task).read_dataset(ds_id)
    assert tuple(col["name"] for col in ds["schema"]) == SNAPSHOT_COLUMNS
    assert len(ds["rows"]) == 2
    row_by_key = {(r["source"], r["source_key"]): r for r in ds["rows"]}
    assert row_by_key[("contract", "001")]["project_code"] == "001"
    assert row_by_key[("contract", "001")]["version_id"] == confirmed["version_id"]
    assert row_by_key[("contract", "001")]["content_hash"] == confirmed["content_hash"]
    assert row_by_key[("billing", "代收水电")]["action"] == "exclude"
    assert ("billing", "公摊合并项目") not in row_by_key
    assert ("billing", "待定项目") not in row_by_key

    # Unmatched & needs_allocation are recorded in unmatched_items.
    unmatched_keys = {item["key"] for item in confirmed["unmatched_items"]}
    assert unmatched_keys == {"公摊合并项目", "待定项目"}

    # Top-level session widened automatically; child session NOT widened.
    sessions = {row["session_id"]: row for row in task.sessions()}
    assert ds_id in sessions["top-session"]["snapshot_ids"]
    assert ds_id not in sessions["child-session"]["snapshot_ids"]


# --- 3. Templates: apply, learn, absent, rename, disable, delete, settings, cross-template ----


def test_template_full_lifecycle_and_cross_template_isolation(tmp_path, capsys):
    var_root = tmp_path / "var"
    tasks = TaskStore(var_root)
    aug = tasks.create(title="8 月", period="2026-08")
    sep = tasks.create(title="9 月", period="2026-09")
    other_company = tasks.create(title="B 公司 9 月", period="2026-09")

    # Month 1 (Aug): settle mappings and create template A with settings.
    aug_store = MasterMapStore(aug, actor="manager")
    p1 = aug_store.propose({
        "standard_projects": [
            {"code": "P0001", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""},
            {"code": "P0002", "name": "观澜府", "city": "海口", "format": "商办", "note": ""},
        ],
        "mappings": [
            {"source": "contract", "key": "椰林湾", "project_code": "P0001", "treatment": "map"},
            {"source": "billing", "key": "SY-001", "display_name": "椰林湾苑区", "project_code": "P0001", "treatment": "map"},
            {"source": "billing", "key": "SY-002", "display_name": "观澜府一期", "project_code": "P0002", "treatment": "map"},
            {"source": "billing", "key": "SY-999", "treatment": "exclude", "reason": "测试虚拟户"},
        ],
    })
    c1 = aug_store.confirm({
        "version_id": p1["version_id"],
        "content_hash": p1["content_hash"],
        "template_name": "华宸物业·海口",
        "template_scope": "海口区域",
        "settings": {"tax_rate": "0.06", "contract_fee_items": ["住宅物业服务费"]},
    })
    tpl_a = c1["template"]["template"]["id"]
    assert c1["template"]["version"]["version"] == 1
    assert template_settings(shelf_for(aug), tpl_a) == {"tax_rate": "0.06", "contract_fee_items": ["住宅物业服务费"]}

    # Month 2 (Sep): explicitly apply template A.
    # SY-001 matches from_template (learned_from_task == aug.id);
    # SY-002 is absent this period -> absent_this_period;
    # SY-003 is a brand new key -> unmatched.
    sep_billing = _add_csv(sep, tmp_path, "sep_billing.csv", [
        "项目编码,金额",
        "SY-001,10000",
        "SY-999,500",
        "SY-003,25000",
    ])
    sep_store = MasterMapStore(sep, actor="manager")
    p2 = sep_store.propose({
        "template_id": tpl_a,
        "sources": [{"source": "billing", "dataset_id": sep_billing["id"], "key_column": "项目编码", "amount_column": "金额"}],
    })
    by_key = {(m["source"], m["key"]): m for m in p2["mappings"]}
    assert by_key[("billing", "SY-001")]["status"] == "from_template"
    assert by_key[("billing", "SY-001")]["project_code"] == "P0001"
    assert by_key[("billing", "SY-001")]["learned_from_task"] == aug.id
    assert by_key[("billing", "SY-999")]["treatment"] == "exclude"
    assert by_key[("billing", "SY-999")]["status"] == "from_template"
    assert by_key[("billing", "SY-002")]["status"] == "absent_this_period"
    assert by_key[("billing", "SY-003")]["status"] == "unmatched"

    # Cross-template isolation: B company task does NOT pick template A -> SY-001 is NEVER matched from template A.
    b_billing = _add_csv(other_company, tmp_path, "b_billing.csv", [
        "项目编码,金额",
        "SY-001,9999",
    ])
    b_store = MasterMapStore(other_company, actor="manager")
    b_prop = b_store.propose({
        "standard_projects": [{"code": "B01", "name": "B公司项目", "city": "深圳", "format": "商业", "note": ""}],
        "sources": [{"source": "billing", "dataset_id": b_billing["id"], "key_column": "项目编码", "amount_column": "金额"}],
    })
    assert b_prop["mappings"][0]["status"] == "unmatched"
    assert b_prop["mappings"][0]["project_code"] == ""

    # CLI template management WITHOUT --task (only --var): list, rename, settings, disable, re-enable, delete.
    code, out, _ = _cli(var_root, capsys, "--actor", "manager", "master-map-template-list")
    assert code == 0
    listed = json.loads(out)
    assert len(listed["templates"]) == 1 and listed["templates"][0]["id"] == tpl_a
    assert listed["templates"][0]["settings"]["tax_rate"] == "0.06"

    # Rename
    code, out, _ = _cli(
        var_root, capsys, "--actor", "manager", "master-map-template-rename",
        "--spec", json.dumps({"template_id": tpl_a, "name": "华宸·海南区域", "scope": "海口+三亚"}),
    )
    assert code == 0
    assert json.loads(out)["name"] == "华宸·海南区域"

    # Update settings
    code, out, _ = _cli(
        var_root, capsys, "--actor", "manager", "master-map-template-settings",
        "--spec", json.dumps({"template_id": tpl_a, "settings": {"tax_rate": "0.03", "proration": "daily"}}),
    )
    assert code == 0
    assert json.loads(out)["settings"] == {"tax_rate": "0.03", "proration": "daily"}
    assert template_settings(MasterMapShelf(var_root), tpl_a) == {"tax_rate": "0.03", "proration": "daily"}

    # Disable stops applying & confirming into template
    code, out, _ = _cli(
        var_root, capsys, "--actor", "manager", "master-map-template-disable",
        "--spec", json.dumps({"template_id": tpl_a, "disabled": True}),
    )
    assert code == 0 and json.loads(out)["disabled"] is True
    with pytest.raises(FoundryError, match="停用"):
        sep_store.propose({"template_id": tpl_a, "sources": [{"source": "billing", "dataset_id": sep_billing["id"], "key_column": "项目编码"}]})

    # Re-enable
    code, out, _ = _cli(
        var_root, capsys, "--actor", "manager", "master-map-template-disable",
        "--spec", json.dumps({"template_id": tpl_a, "disabled": False}),
    )
    assert code == 0 and json.loads(out)["disabled"] is False

    # Delete removes template from shelf, while aug's confirmed snapshot stays valid.
    code, out, _ = _cli(
        var_root, capsys, "--actor", "manager", "master-map-template-delete",
        "--spec", json.dumps({"template_id": tpl_a}),
    )
    assert code == 0 and json.loads(out)["deleted"] is True
    assert MasterMapShelf(var_root).list() == []
    assert confirmed_snapshot(aug, c1["snapshot_dataset_id"]) is not None


# --- 4. Permissions, CLI --session blocking, child sessions & out-of-scope privacy ------------


def test_permissions_cli_session_guards_and_out_of_scope_privacy(tmp_path, capsys):
    var_root = tmp_path / "var"
    task = TaskStore(var_root).create(title="权限测试")
    ds_public = _add_csv(task, tmp_path, "public.csv", ["项目,金额", "公开项目A,100"])
    ds_secret = _add_csv(task, tmp_path, "secret.csv", ["项目,金额", "绝密项目X,99999", "绝密项目Y,88888"])

    # Create a top-level session with ONLY ds_public, and a child session under it.
    task.record_session("sess-top", role="analysis")
    # Restrict top session snapshot_ids to ONLY ds_public by creating before ds_secret or explicitly updating:
    task2 = TaskStore(var_root).create(title="范围隔离")
    pub2 = _add_csv(task2, tmp_path, "pub2.csv", ["项目,金额", "公开项目A,100"])
    task2.record_session("assistant-sess", role="analysis")
    task2.record_session("child-sess", role="analysis", parent_session_id="assistant-sess")
    # Added AFTER session opened -> outside assistant-sess and child-sess!
    sec2 = _add_csv(task2, tmp_path, "sec2.csv", ["项目,金额", "绝密项目X,99999", "绝密项目Y,88888"])

    # Child session cannot propose (CLI & Python).
    with pytest.raises(FoundryError, match="子会话"):
        MasterMapStore(task2, snapshot_ids=[pub2["id"]], session_id="child-sess", actor="assistant").propose({
            "standard_projects": [{"code": "P1", "name": "公开项目A", "city": "", "format": "", "note": ""}],
            "mappings": [],
        })
    code, _, err = _cli(
        var_root, capsys, "--session", "child-sess", "master-map-propose",
        "--spec", json.dumps({"standard_projects": [{"code": "P1", "name": "公开项目A"}], "mappings": []}),
    )
    assert code != 0 and "子会话" in err

    # Assistant propose referencing an out-of-scope dataset returns ONLY count and never leaks keys.
    code, out, _ = _cli(
        var_root, capsys, "--session", "assistant-sess", "master-map-propose",
        "--spec", json.dumps({
            "sources": [
                {"source": "contract", "dataset_id": pub2["id"], "key_column": "项目", "amount_column": "金额"},
                {"source": "billing", "dataset_id": sec2["id"], "key_column": "项目", "amount_column": "金额"},
            ]
        }),
    )
    assert code == 0
    assert "绝密项目X" not in out and "绝密项目Y" not in out
    prop = json.loads(out)
    billing_src = next(row for row in prop["by_source"] if row["source"] == "billing")
    assert billing_src == {"source": "billing", "label": "收费", "out_of_scope": True, "key_count": 2}

    # Even if manager later proposes with sec2 in scope, assistant reading state STILL sees only count and no secret keys.
    mgr_prop = MasterMapStore(task2, actor="manager").propose({
        "sources": [
            {"source": "contract", "dataset_id": pub2["id"], "key_column": "项目", "amount_column": "金额"},
            {"source": "billing", "dataset_id": sec2["id"], "key_column": "项目", "amount_column": "金额"},
        ]
    })
    code, out, _ = _cli(var_root, capsys, "--session", "assistant-sess", "master-map-state")
    assert code == 0
    assert "绝密项目X" not in out and "绝密项目Y" not in out
    st = json.loads(out)
    billing_st = next(row for row in st["by_source"] if row["source"] == "billing")
    assert billing_st["out_of_scope"] is True and billing_st["key_count"] == 2
    assert all(item["source"] != "billing" for item in st["items"])

    # Assistant cannot confirm in Python.
    with pytest.raises(FoundryError, match="经理"):
        MasterMapStore(task2, actor="assistant").confirm({
            "version_id": mgr_prop["version_id"],
            "content_hash": mgr_prop["content_hash"],
        })

    # Manager-only commands MUST refuse --session even when --actor manager is passed!
    confirm_spec = json.dumps({"version_id": mgr_prop["version_id"], "content_hash": mgr_prop["content_hash"]})
    export_spec = json.dumps({"destination": str(tmp_path / "out.xlsx")})
    import_spec = json.dumps({"path": str(tmp_path / "in.xlsx")})
    tpl_id_spec = json.dumps({"template_id": "a" * 32, "name": "x", "settings": {}})
    for cmd, extra in [
        ("master-map-confirm", ["--spec", confirm_spec]),
        ("master-map-import", ["--spec", import_spec]),
        ("master-map-export", ["--spec", export_spec]),
        ("master-map-template-list", []),
        ("master-map-template-rename", ["--spec", tpl_id_spec]),
        ("master-map-template-disable", ["--spec", tpl_id_spec]),
        ("master-map-template-delete", ["--spec", tpl_id_spec]),
        ("master-map-template-settings", ["--spec", tpl_id_spec]),
    ]:
        code, _, err = _cli(var_root, capsys, "--session", "assistant-sess", "--actor", "manager", cmd, *extra)
        assert code != 0, f"{cmd} must reject --session"
        assert "session" in err.lower() or "会话" in err

    # Also refused without --actor manager (default actor is assistant).
    code, _, err = _cli(var_root, capsys, "--task", task2.id, "master-map-confirm", "--spec", confirm_spec)
    assert code != 0 and "经理" in err

    # Assistant template view in master-map-state never leaks keys from another task's template.
    other = TaskStore(var_root).create(title="另一客户任务")
    os_store = MasterMapStore(other, actor="manager")
    op = os_store.propose({
        "standard_projects": [{"code": "C1", "name": "客户机密项目名称", "city": "", "format": "", "note": ""}],
        "mappings": [{"source": "billing", "key": "客户机密KEY999", "project_code": "C1", "treatment": "map"}],
    })
    os_store.confirm({"version_id": op["version_id"], "content_hash": op["content_hash"], "template_name": "客户模板"})
    code, out, _ = _cli(var_root, capsys, "--session", "assistant-sess", "master-map-state")
    assert code == 0
    assert "客户机密KEY999" not in out and "客户机密项目名称" not in out
    parsed_state = json.loads(out)
    assert len(parsed_state["templates"]) == 1
    assert parsed_state["templates"][0]["name"] == "客户模板"
    assert "settings" not in parsed_state["templates"][0]


# --- 5. Sample shelf isolation (including legacy June sample) & Reference task ----------------


def test_sample_shelf_isolation_and_reference_task_never_applies_or_learns(tmp_path, capsys):
    var_root = tmp_path / "var"
    tasks = TaskStore(var_root)
    real_task = tasks.create(title="真实任务")
    legacy_june_sample = tasks.create(title="6月练习任务")
    # Legacy June practice marker has "dataset" and NO "pack" (uses_sample_shelf would be False, is_sample is True!).
    (legacy_june_sample.meta_path.parent / MARKER_NAME).write_text(
        json.dumps({"dataset": "june-2026"}, ensure_ascii=False), encoding="utf-8"
    )
    ref_task = tasks.create(title="参考示例任务")
    (ref_task.meta_path.parent / MARKER_NAME).write_text(
        json.dumps({"pack": "huachen-2026-08", "kind": "reference"}, ensure_ascii=False), encoding="utf-8"
    )

    assert shelf_for(real_task).sample is False
    assert shelf_for(legacy_june_sample).sample is True
    assert learns(real_task) is True
    assert learns(legacy_june_sample) is True
    assert learns(ref_task) is False

    # Legacy June practice task confirms a template -> goes to sample shelf, NOT real shelf!
    s_store = MasterMapStore(legacy_june_sample, actor="manager")
    sp = s_store.propose({
        "standard_projects": [{"code": "S1", "name": "示例项目", "city": "", "format": "", "note": ""}],
        "mappings": [{"source": "billing", "key": "SAMPLE-KEY", "project_code": "S1", "treatment": "map"}],
    })
    sc = s_store.confirm({
        "version_id": sp["version_id"],
        "content_hash": sp["content_hash"],
        "template_name": "练习模板",
    })
    sample_tpl_id = sc["template"]["template"]["id"]
    assert len(MasterMapShelf(var_root, sample=True).list()) == 1
    assert MasterMapShelf(var_root, sample=False).list() == []

    # CLI --sample lists sample shelf; without --sample lists real shelf.
    code, out, _ = _cli(var_root, capsys, "--actor", "manager", "master-map-template-list", "--sample")
    assert code == 0 and len(json.loads(out)["templates"]) == 1
    code, out, _ = _cli(var_root, capsys, "--actor", "manager", "master-map-template-list")
    assert code == 0 and json.loads(out)["templates"] == []

    # Reference task neither applies sample_tpl_id nor learns a new template on confirm!
    ref_billing = _add_csv(ref_task, tmp_path, "ref_billing.csv", ["项目,金额", "SAMPLE-KEY,500"])
    ref_store = MasterMapStore(ref_task, actor="manager")
    rp = ref_store.propose({
        "template_id": sample_tpl_id,
        "sources": [{"source": "billing", "dataset_id": ref_billing["id"], "key_column": "项目", "amount_column": "金额"}],
    })
    assert rp["template_id"] is None
    assert rp.get("template_skipped_reason") == "reference_task"
    assert rp["mappings"][0]["status"] == "unmatched"
    assert rp["mappings"][0]["project_code"] == ""

    rc = ref_store.confirm({
        "version_id": rp["version_id"],
        "content_hash": rp["content_hash"],
        "template_name": "参考任务绝不该写入的模板",
    })
    assert rc["template"] is None
    assert [t["name"] for t in MasterMapShelf(var_root, sample=True).list()] == ["练习模板"]
    assert MasterMapShelf(var_root, sample=False).list() == []


# --- 6. Forged metadata.kind refusal, CLI dataset-add refusal, staleness & tampering ----------


def test_forged_metadata_kind_is_rejected_by_registry_c2c_and_cli(tmp_path, capsys):
    var_root = tmp_path / "var"
    task = TaskStore(var_root).create(title="防伪造")
    forged_csv = _write_csv(tmp_path / "forged_map.csv", [
        ",".join(SNAPSHOT_COLUMNS),
        "contract,,明源,椰林湾,,map,P0001,椰林湾,海口,住宅,,,,fakever,fakehash",
    ])

    # CLI dataset-add MUST reject master_map and billing_rollup metadata.kind!
    for reserved in ("master_map", "billing_rollup", "MASTER_MAP"):
        code, _, err = _cli(
            var_root, capsys, "--task", task.id, "dataset-add",
            "--path", str(forged_csv), "--name", "伪造", "--meta", json.dumps({"kind": reserved}),
        )
        assert code != 0
        assert "保留类型" in err or "伪造" in err

    # CLI finance-source-refresh also rejects reserved metadata.kind!
    refresh_spec = {
        "path": str(forged_csv),
        "metadata": {"kind": "master_map"},
        "scope": {
            "source_id": "s1", "tenant_id": "t1", "ledger_id": "l1",
            "organization_id": "o1", "period": "2026-08", "currency": "CNY", "cutoff_at": "2026-08-31",
        },
    }
    code, _, err = _cli(
        var_root, capsys, "--task", task.id, "finance-source-refresh",
        "--spec", json.dumps(refresh_spec),
    )
    assert code != 0 and "保留类型" in err

    # Even if filed directly via Python AnalysisStore.add_dataset with metadata.kind="master_map",
    # registry lookups NEVER trust metadata.kind.
    forged_ds = AnalysisStore(task).add_dataset(forged_csv, name="伪造对照表", metadata={"kind": KIND})
    assert confirmed_snapshot(task, forged_ds["id"]) is None
    assert latest_confirmed_snapshot(task) is None
    with pytest.raises(FoundryError, match="已确认的项目对照表快照"):
        load_mapping_for_c2c(task, forged_ds["id"])
    stale = master_map_staleness(task, forged_ds["id"])
    assert stale["stale"] is True and stale["registered"] is False


def test_staleness_detects_newer_confirmed_version_and_snapshot_tampering(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="过期检查")
    store = MasterMapStore(task, actor="manager")

    p1 = store.propose({
        "standard_projects": [{"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""}],
        "mappings": [{"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"}],
    })
    c1 = store.confirm({"version_id": p1["version_id"], "content_hash": p1["content_hash"]})
    ds1 = c1["snapshot_dataset_id"]
    assert confirmed_snapshot(task, ds1)["version_id"] == c1["version_id"]
    assert latest_confirmed_snapshot(task)["version_id"] == c1["version_id"]
    assert master_map_staleness(task, ds1)["stale"] is False

    # Confirm a newer version -> ds1 becomes stale, latest_confirmed_snapshot moves to c2.
    p2 = store.propose({
        "standard_projects": [
            {"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""},
            {"code": "P2", "name": "观澜府", "city": "海口", "format": "商办", "note": ""},
        ],
        "mappings": [
            {"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"},
            {"source": "contract", "key": "观澜府", "project_code": "P2", "treatment": "map"},
        ],
    })
    c2 = store.confirm({"version_id": p2["version_id"], "content_hash": p2["content_hash"]})
    ds2 = c2["snapshot_dataset_id"]
    assert ds2 != ds1
    assert latest_confirmed_snapshot(task)["version_id"] == c2["version_id"]

    stale1 = master_map_staleness(task, ds1)
    assert stale1["stale"] is True and stale1["registered"] is True
    assert any(r["code"] == "newer_confirmed_version" for r in stale1["reasons"])
    assert master_map_staleness(task, ds2)["stale"] is False

    # Tampering with ds2's source.csv invalidates confirmed_snapshot, latest_confirmed_snapshot, and marks stale.
    csv_path = task.root / "analysis" / "datasets" / ds2 / "source.csv"
    csv_path.write_bytes(csv_path.read_bytes() + b"\n")
    assert confirmed_snapshot(task, ds2) is None
    assert latest_confirmed_snapshot(task) is None
    with pytest.raises(FoundryError, match="已确认的项目对照表快照"):
        load_mapping_for_c2c(task, ds2)
    stale2 = master_map_staleness(task, ds2)
    assert stale2["stale"] is True and stale2["registered"] is True


# --- 7. Concurrency, stale version_id, wrong hash, and idempotency ----------------------------


def test_confirm_rejects_stale_version_or_bad_hash_and_is_idempotent(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="并发与幂等")
    store = MasterMapStore(task, actor="manager")

    spec1 = {
        "standard_projects": [{"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""}],
        "mappings": [{"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"}],
    }
    p1 = store.propose(spec1)
    p2 = store.propose({
        "standard_projects": [{"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": "更新"}],
        "mappings": [{"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"}],
    })

    # Stale proposal p1 is rejected because p2 superseded it.
    with pytest.raises(FoundryError, match="取代"):
        store.confirm({"version_id": p1["version_id"], "content_hash": p1["content_hash"]})

    # Wrong content_hash is rejected.
    with pytest.raises(FoundryError, match="哈希"):
        store.confirm({"version_id": p2["version_id"], "content_hash": "0" * 64})

    # Confirm p2 with template -> succeeds.
    c1 = store.confirm({
        "version_id": p2["version_id"],
        "content_hash": p2["content_hash"],
        "template_name": "幂等模板",
    })
    assert c1["reused"] is False
    version_file = task.root / "analysis" / "master_maps" / "versions" / f"{c1['version_id']}.json"
    original_bytes = version_file.read_bytes()

    # Exact retry of confirming p2 (same version_id + content_hash) is idempotent!
    retry = store.confirm({
        "version_id": p2["version_id"],
        "content_hash": p2["content_hash"],
        "template_name": "幂等模板",
    })
    assert retry["reused"] is True
    assert retry["version_id"] == c1["version_id"]
    assert retry["snapshot_dataset_id"] == c1["snapshot_dataset_id"]
    assert len(AnalysisStore(task).published_datasets()) == 1
    assert len(MasterMapShelf(task.store.var_root).versions(c1["template"]["template"]["id"])) == 1
    # Confirmed version file is strictly immutable.
    assert version_file.read_bytes() == original_bytes

    # New proposal with IDENTICAL content reuses the confirmed snapshot dataset (no duplicate dataset).
    p3 = store.propose({
        "standard_projects": [{"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": "更新"}],
        "mappings": [{"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"}],
    })
    assert p3["content_hash"] == p2["content_hash"]
    c2 = store.confirm({"version_id": p3["version_id"], "content_hash": p3["content_hash"]})
    assert c2["reused_snapshot"] is True
    assert c2["snapshot_dataset_id"] == c1["snapshot_dataset_id"]
    assert len(AnalysisStore(task).published_datasets()) == 1


# --- 8. finance_readiness & overview exclude master_map and billing_rollup snapshots ----------


def test_readiness_and_overview_exclude_master_map_and_billing_rollup(tmp_path, capsys):
    var_root = tmp_path / "var"
    task = TaskStore(var_root).create(title="排除内部快照", period="2026-08")

    # 1) Create a confirmed master_map snapshot.
    mm = MasterMapStore(task, actor="manager")
    prop = mm.propose({
        "standard_projects": [{"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""}],
        "mappings": [{"source": "contract", "key": "椰林湾", "project_code": "P1", "treatment": "map"}],
    })
    conf = mm.confirm({"version_id": prop["version_id"], "content_hash": prop["content_hash"]})

    # 2) Create a registered billing_rollup snapshot.
    billing = BillingDetailStore(task, actor="manager")
    rec_csv = _write_csv(tmp_path / "rec.csv", [
        "应收单号,房产编号,项目,收费项目,账期,应收净额",
        "B1,H1,椰林湾,住宅物业服务费,2026-08,100",
    ])
    pay_csv = _write_csv(tmp_path / "pay.csv", [
        "收款单号,收款日期,应收单号,收款金额",
        "R1,2026-08-20,B1,100",
    ])
    rec_id = billing.add("receivable", [rec_csv], name="应收")["id"]
    pay_id = billing.add("receipt", [pay_csv], name="实收")["id"]
    billing.confirm(rec_id)
    billing.confirm(pay_id)
    rollup = generate_rollup(billing, {
        "receivable": rec_id,
        "receipt": pay_id,
        "as_of": "2026-08-31",
        "contract_fee_items": ["住宅物业服务费"],
    })

    # Task has 2 published datasets (master_map + billing_rollup), but ZERO user finance tables.
    assert len(AnalysisStore(task).published_datasets()) == 2
    report = FinanceStore(task, actor="manager").finance_readiness({})
    assert report["datasets"] == []
    assert report["can_run"] == []
    assert conf["snapshot_dataset_id"] not in report["structure_states"]
    assert rollup["dataset"]["id"] not in report["structure_states"]
    assert any(b["reason"] == "no_dataset" for b in report["blocked"])

    # Overview's work.datasets excludes internal snapshots as well.
    code, out, _ = _cli(var_root, capsys, "overview")
    assert code == 0
    ov = json.loads(out)
    assert ov["tasks"][0]["work"]["datasets"] == 0

    # Adding a real P&L dataset lets readiness probe ONLY the real dataset.
    _add_csv(task, tmp_path, "pnl.csv", [
        "period,currency,unit,management_account,amount",
        "2026-08,CNY,万元,revenue,100",
        "2026-08,CNY,万元,cost,60",
        "2026-08,CNY,万元,expense,20",
    ], name="损益表")
    report2 = FinanceStore(task, actor="manager").finance_readiness({})
    assert len(report2["datasets"]) == 1
    assert report2["datasets"][0]["name"] == "损益表"
    assert "management_pnl" in report2["can_run"]


# --- 9. state pagination, filtering, search & sorting by unmatched amount desc ----------------


def test_state_filtering_searching_sorting_and_pagination(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="分页筛选")
    store = MasterMapStore(task, actor="manager")
    store.propose({
        "standard_projects": [
            {"code": "P1", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""},
            {"code": "P2", "name": "观澜府", "city": "海口", "format": "商办", "note": ""},
        ],
        "mappings": [
            {"source": "billing", "key": "未匹配小额", "treatment": "unmatched", "status": "unmatched", "amount": "1000"},
            {"source": "billing", "key": "未匹配大额", "treatment": "unmatched", "status": "unmatched", "amount": "50000"},
            {"source": "billing", "key": "候选项目", "treatment": "unmatched", "status": "candidate", "amount": "20000",
             "candidates": [{"project_code": "P1", "project_name": "椰林湾", "score": 0.7}]},
            {"source": "billing", "key": "冲突项目", "treatment": "conflict", "status": "conflict", "amount": "30000"},
            {"source": "income", "key": "已对应项目", "project_code": "P1", "treatment": "map", "status": "exact", "amount": "99999"},
            {"source": "billing", "key": "不纳入项", "treatment": "exclude", "reason": "非合同范围", "amount": "500"},
            {"source": "billing", "key": "上月有本月无", "project_code": "P2", "treatment": "map", "status": "absent_this_period"},
        ],
    })

    # Default sort: pending items first ordered by unmatched amount DESC, then mapped/excluded.
    all_state = store.state({})
    assert all_state["status"] == "proposed"
    assert [item["key"] for item in all_state["items"][:4]] == ["未匹配大额", "冲突项目", "候选项目", "未匹配小额"]
    assert all_state["counts"]["unmatched_amount"] == "101000.00"

    # Filters
    assert [i["key"] for i in store.state({"filter": "pending"})["items"]] == ["未匹配大额", "冲突项目", "候选项目", "未匹配小额"]
    assert [i["key"] for i in store.state({"filter": "candidate"})["items"]] == ["候选项目"]
    assert [i["key"] for i in store.state({"filter": "unmatched"})["items"]] == ["未匹配大额", "未匹配小额"]
    assert [i["key"] for i in store.state({"filter": "conflict"})["items"]] == ["冲突项目"]
    assert [i["key"] for i in store.state({"filter": "excluded"})["items"]] == ["不纳入项"]
    assert [i["key"] for i in store.state({"filter": "absent"})["items"]] == ["上月有本月无"]
    assert {i["key"] for i in store.state({"filter": "mapped"})["items"]} == {"已对应项目", "上月有本月无"}

    # Source filter & search
    assert [i["key"] for i in store.state({"source": "income"})["items"]] == ["已对应项目"]
    assert [i["key"] for i in store.state({"search": "非合同"})["items"]] == ["不纳入项"]
    assert [i["key"] for i in store.state({"search": "椰林湾"})["items"]] == ["已对应项目"]

    # Pagination
    page1 = store.state({"filter": "pending", "offset": 0, "limit": 2})
    page2 = store.state({"filter": "pending", "offset": 2, "limit": 2})
    assert page1["total"] == 4 and page1["has_more"] is True
    assert [i["key"] for i in page1["items"]] == ["未匹配大额", "冲突项目"]
    assert page2["total"] == 4 and page2["has_more"] is False
    assert [i["key"] for i in page2["items"]] == ["候选项目", "未匹配小额"]

    with pytest.raises(FoundryError, match="limit"):
        store.state({"limit": 501})


# --- 10. Excel round-trip, formula-injection defense, and malformed file rejection ------------


def test_excel_export_import_roundtrip_and_formula_injection_defense(tmp_path, capsys):
    var_root = tmp_path / "var"
    task = TaskStore(var_root).create(title="Excel往返")
    store = MasterMapStore(task, actor="manager")

    prop = store.propose({
        "standard_projects": [
            {"code": "P0001", "name": "=SUM(A1)", "city": "海口", "format": "住宅", "note": "+1+1"},
            {"code": "P0002", "name": "观澜府", "city": "三亚", "format": "商办", "note": ""},
        ],
        "mappings": [
            {
                "source": "contract",
                "source_level": "project",
                "system_name": "明源",
                "key": "=SUM(A1)",
                "display_name": "+1+1",
                "project_code": "P0001",
                "treatment": "map",
                "reason": "-2+3",
                "effective_from": "2026-01-01",
                "effective_to": "2026-12-31",
            },
            {
                "source": "billing",
                "source_level": "office",
                "system_name": "思源",
                "key": "@cmd|calc",
                "display_name": "杂项管理处",
                "project_code": "",
                "treatment": "exclude",
                "reason": "非合同范围",
            },
        ],
    })

    dest = tmp_path / "exported_map.xlsx"
    # Export via CLI
    code, out, _ = _cli(
        var_root, capsys, "--task", task.id, "--actor", "manager", "master-map-export",
        "--spec", json.dumps({"destination": str(dest)}),
    )
    assert code == 0
    exp = json.loads(out)
    assert exp["project_count"] == 2 and exp["mapping_count"] == 2
    assert dest.is_file()

    # Verify exported workbook sheets, dropdowns, and formula-injection defense (stored as text, NO <f> tag).
    book = load_workbook(dest, data_only=False)
    try:
        assert book.sheetnames == [COVER_SHEET, PROJECTS_SHEET, MAPPINGS_SHEET]
        proj_ws = book[PROJECTS_SHEET]
        map_ws = book[MAPPINGS_SHEET]
        assert proj_ws["B2"].value == "=SUM(A1)"
        assert proj_ws["B2"].data_type == "s"
        assert proj_ws["B2"].number_format == "@"
        assert proj_ws["E2"].value == "+1+1"
        assert proj_ws["E2"].data_type == "s"
        assert proj_ws["E2"].number_format == "@"
        assert map_ws["D2"].value == "=SUM(A1)"
        assert map_ws["D2"].data_type == "s"
        assert map_ws["D3"].value == "@cmd|calc"
        assert map_ws["D3"].data_type == "s"
        assert len(map_ws.data_validations.dataValidation) >= 4
    finally:
        book.close()

    with zipfile.ZipFile(dest) as zf:
        for member in zf.namelist():
            if member.startswith("xl/worksheets/sheet"):
                xml_text = zf.read(member).decode("utf-8")
                assert "<f>" not in xml_text and "<f " not in xml_text

    # Re-exporting to the same destination atomically replaces it without leaving temp files.
    code, out, _ = _cli(
        var_root, capsys, "--task", task.id, "--actor", "manager", "master-map-export",
        "--spec", json.dumps({"destination": str(dest)}),
    )
    assert code == 0
    assert not list(tmp_path.glob(".exported_map-*.xlsx"))

    # Re-import via CLI produces a PROPOSED (not confirmed!) version with identical content_hash!
    code, out, _ = _cli(
        var_root, capsys, "--task", task.id, "--actor", "manager", "master-map-import",
        "--spec", json.dumps({"path": str(dest)}),
    )
    assert code == 0
    reimported = json.loads(out)
    assert reimported["status"] == "proposed"
    assert reimported["origin"] == "excel_import"
    assert reimported["content_hash"] == prop["content_hash"]
    assert latest_confirmed_snapshot(task) is None


def test_excel_import_and_export_reject_invalid_inputs(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="Excel拒绝用例")
    store = MasterMapStore(task, actor="manager")

    def save_wb(name: str, proj_rows: list[list], map_rows: list[list], *,
                proj_headers=PROJECT_HEADERS, map_headers=MAPPING_HEADERS,
                merge_map: str | None = None, formula_cell: tuple[str, str] | None = None) -> Path:
        wb = Workbook()
        wb.active.title = COVER_SHEET
        ps = wb.create_sheet(PROJECTS_SHEET)
        ps.append(list(proj_headers))
        for r in proj_rows:
            ps.append(r)
        ms = wb.create_sheet(MAPPINGS_SHEET)
        ms.append(list(map_headers))
        for r in map_rows:
            ms.append(r)
        if merge_map:
            ms.merge_cells(merge_map)
        if formula_cell:
            ms[formula_cell[0]] = formula_cell[1]
        out = tmp_path / name
        wb.save(out)
        wb.close()
        return out

    # 1. Missing required worksheet
    wb_bad = Workbook()
    wb_bad.active.title = "随便一页"
    bad_sheet_path = tmp_path / "missing_sheet.xlsx"
    wb_bad.save(bad_sheet_path)
    wb_bad.close()
    with pytest.raises(FoundryError, match="约定工作表"):
        parse_master_map_excel(bad_sheet_path)

    # 2. Illegal headers
    bad_hdr = save_wb("bad_hdr.xlsx", [], [], map_headers=("来源", "非法列名"))
    with pytest.raises(FoundryError, match="表头"):
        parse_master_map_excel(bad_hdr)

    # 3. Empty key
    empty_key = save_wb("empty_key.xlsx", [["P1", "椰林湾", "", "", ""]], [["合同", "项目", "明源", "", "", "P1", "对应", "", "", ""]])
    with pytest.raises(FoundryError, match="来源 key"):
        parse_master_map_excel(empty_key)

    # 4. Merged cell causing empty key
    merged = save_wb(
        "merged.xlsx",
        [["P1", "椰林湾", "", "", ""]],
        [
            ["合同", "项目", "明源", "椰林湾", "", "P1", "对应", "", "", ""],
            ["合同", "项目", "明源", None, "", "P1", "对应", "", "", ""],
        ],
        merge_map="D2:D3",
    )
    with pytest.raises(FoundryError, match="合并单元格"):
        parse_master_map_excel(merged)

    # 5. Uncached formula cell
    formula_path = save_wb(
        "formula.xlsx",
        [["P1", "椰林湾", "", "", ""]],
        [["合同", "项目", "明源", "椰林湾", "", "P1", "对应", "", "", ""]],
        formula_cell=("D2", "=A2&B2"),
    )
    with pytest.raises(FoundryError, match="无缓存值的公式"):
        parse_master_map_excel(formula_path)

    # 6. Control characters in Excel cell (\n and \x7f are valid XML / Cc category)
    for idx_ctrl, bad_val in enumerate(("坏\nkey", "坏\x7fkey")):
        ctrl_path = save_wb(
            f"ctrl_{idx_ctrl}.xlsx",
            [["P1", "椰林湾", "", "", ""]],
            [["合同", "项目", "明源", bad_val, "", "P1", "对应", "", "", ""]],
        )
        with pytest.raises(FoundryError, match="control characters"):
            parse_master_map_excel(ctrl_path)
    # And raw control char in API propose is also rejected.
    with pytest.raises(FoundryError, match="control characters"):
        store.propose({
            "standard_projects": [{"code": "P1", "name": "椰林湾"}],
            "mappings": [{"source": "billing", "key": "坏\x07key", "project_code": "P1", "treatment": "map"}],
        })

    # 7. Key longer than MAX_KEY_LEN (200)
    long_key = save_wb(
        "long_key.xlsx",
        [["P1", "椰林湾", "", "", ""]],
        [["合同", "项目", "明源", "长" * (MAX_KEY_LEN + 1), "", "P1", "对应", "", "", ""]],
    )
    with pytest.raises(FoundryError, match="200"):
        parse_master_map_excel(long_key)

    # 8. Row limit (> MAX_MAPPINGS = 20,000)
    wb_big = Workbook(write_only=True)
    ps = wb_big.create_sheet(PROJECTS_SHEET)
    ps.append(list(PROJECT_HEADERS))
    ps.append(["P1", "椰林湾", "", "", ""])
    ms = wb_big.create_sheet(MAPPINGS_SHEET)
    ms.append(list(MAPPING_HEADERS))
    for i in range(MAX_MAPPINGS + 1):
        ms.append(["billing", "project", "", f"K{i}", "", "P1", "对应", "", "", ""])
    big_path = tmp_path / "too_many.xlsx"
    wb_big.save(big_path)
    wb_big.close()
    with pytest.raises(FoundryError, match="超过上限"):
        parse_master_map_excel(big_path)

    # 9. Export refuses relative path or non-.xlsx extension
    with pytest.raises(FoundryError, match="绝对路径"):
        export_master_map_excel(store, {"destination": "relative.xlsx"})
    with pytest.raises(FoundryError, match=".xlsx"):
        export_master_map_excel(store, {"destination": str(tmp_path / "out.csv")})


# --- 11. End-to-end integration with calculate_contract_to_cash & row_index alignment ---------


def test_load_mapping_for_c2c_feeds_contract_to_cash_with_exact_1based_row_refs(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="合同到收款联动")
    store = MasterMapStore(task, actor="manager")

    prop = store.propose({
        "standard_projects": [
            {"code": "P0001", "name": "椰林湾", "city": "海口", "format": "住宅", "note": ""},
            {"code": "P0002", "name": "观澜府", "city": "三亚", "format": "商办", "note": ""},
        ],
        "mappings": [
            {"source": "contract", "key": "椰林湾", "project_code": "P0001", "treatment": "map"},
            {"source": "contract", "key": "观澜府", "project_code": "P0002", "treatment": "map"},
            {"source": "billing", "key": "海口·椰林湾物业服务中心", "project_code": "P0001", "treatment": "map"},
            {"source": "billing", "key": "三亚·观澜府管理处", "project_code": "P0002", "treatment": "map"},
            {"source": "billing", "key": "车位杂项", "treatment": "exclude", "reason": "非合同范围"},
        ],
    })
    conf = store.confirm({"version_id": prop["version_id"], "content_hash": prop["content_hash"]})
    ds_id = conf["snapshot_dataset_id"]

    mapping = load_mapping_for_c2c(task, ds_id)
    assert mapping["version"]["version_id"] == conf["version_id"]
    assert mapping["projects"]["P0001"] == {"name": "椰林湾", "city": "海口", "format": "住宅"}
    assert mapping["keys"][("billing", "车位杂项")]["action"] == "exclude"
    assert mapping["keys"][("billing", "车位杂项")]["project_id"] is None

    # Verify 1-based row_index and source_row == row_index + 1 align directly with AnalysisStore.read_dataset!
    snap_ds = AnalysisStore(task).read_dataset(ds_id)
    for (src, key), entry in mapping["keys"].items():
        [ref] = entry["refs"]
        assert ref["dataset_id"] == ds_id
        idx = ref["row_index"]
        assert 1 <= idx <= len(snap_ds["rows"])
        assert ref["source_row"] == idx + 1
        actual_row = snap_ds["rows"][idx - 1]
        assert actual_row["source"] == src
        assert actual_row["source_key"] == key

    # Feed directly into calculate_contract_to_cash!
    period = {"start": "2026-01-01", "end": "2026-08-31"}
    contracts_rows = [
        {"合同编号": "HT-1", "项目": "椰林湾", "城市公司": "海口", "面积": 1000, "单价": 2,
         "起始日": "2026-01-01", "到期日": "2027-12-31", "计费方式": "包干制",
         "source": {"dataset_id": "c-ds", "row_index": 1, "source_row": 2}},
        {"合同编号": "HT-2", "项目": "观澜府", "城市公司": "三亚", "面积": 500, "单价": 2,
         "起始日": "2026-01-01", "到期日": "2027-12-31", "计费方式": "包干制",
         "source": {"dataset_id": "c-ds", "row_index": 2, "source_row": 3}},
    ]
    billing_rows = [
        {"项目名称": "海口·椰林湾物业服务中心", "金额": 16000,
         "source": {"dataset_id": "b-ds", "row_index": 1, "source_row": 2}},
        {"项目名称": "三亚·观澜府管理处", "金额": 7000,
         "source": {"dataset_id": "b-ds", "row_index": 2, "source_row": 3}},
        {"项目名称": "车位杂项", "金额": 500,
         "source": {"dataset_id": "b-ds", "row_index": 3, "source_row": 4}},
        {"项目名称": "未对应杂项", "金额": 300,
         "source": {"dataset_id": "b-ds", "row_index": 4, "source_row": 5}},
    ]
    result = calculate_contract_to_cash(
        {
            "period": period,
            "as_of": "2026-08-31",
            "contracts": {
                "alias": "contracts",
                "columns": {
                    "contract_id": "合同编号", "project": "项目", "city": "城市公司",
                    "area": "面积", "price": "单价", "start": "起始日", "end": "到期日", "fee_mode": "计费方式",
                },
            },
            "measures": {
                "billed": {
                    "alias": "billing",
                    "key_column": "项目名称",
                    "amount_column": "金额",
                    "cumulative": period,
                }
            },
            "tolerance": {"ratio": "0", "minimum": "0"},
        },
        {"contracts": contracts_rows, "billing": billing_rows},
        mapping=mapping,
    )

    # Check calculated results & excluded/unmatched handling
    rows_by_id = {r["project_id"]: r for r in result["rows"] if r["row_type"] == "project"}
    assert rows_by_id["P0001"]["c2c_accrued_amount"] == "16000"
    assert rows_by_id["P0001"]["c2c_billed_net_amount"] == "16000"
    assert rows_by_id["P0001"]["c2c_billing_gap_net_amount"] == "0"
    assert rows_by_id["P0002"]["c2c_accrued_amount"] == "8000"
    assert rows_by_id["P0002"]["c2c_billed_net_amount"] == "7000"
    assert rows_by_id["P0002"]["c2c_under_billed_amount"] == "1000"
    # Excluded row (车位杂项) is NOT counted in unmatched_amount; only 未对应杂项 (300) is unmatched!
    assert result["unmatched_amount"] == "300"

    # Verify source_rows on P0001 includes the exact 1-based master-map snapshot CSV rows!
    map_refs_p1 = [ref for ref in rows_by_id["P0001"]["source_rows"] if ref.get("dataset_id") == ds_id]
    assert len(map_refs_p1) == 2
    referenced_pairs = {
        (snap_ds["rows"][ref["row_index"] - 1]["source"], snap_ds["rows"][ref["row_index"] - 1]["source_key"])
        for ref in map_refs_p1
    }
    assert referenced_pairs == {("contract", "椰林湾"), ("billing", "海口·椰林湾物业服务中心")}


def test_propose_supports_detail_id_and_project_code_column(tmp_path):
    task = TaskStore(tmp_path / "var").create(title="明细与项目编号列")
    contracts = _add_csv(task, tmp_path, "contracts.csv", [
        "项目编号,项目名称,城市公司",
        "XM-01,椰林湾,海口",
        "XM-02,观澜府,三亚",
    ])
    billing = BillingDetailStore(task, actor="manager")
    rec_csv = _write_csv(tmp_path / "rec.csv", [
        "应收单号,房产编号,项目,收费项目,账期,应收净额",
        "B1,H1,海口·椰林湾物业服务中心,住宅物业服务费,2026-08,1200",
        "B2,H2,未知新盘,住宅物业服务费,2026-08,3500",
    ])
    rec_id = billing.add("receivable", [rec_csv], name="应收明细")["id"]
    billing.confirm(rec_id)

    store = MasterMapStore(task, actor="manager")
    prop = store.propose({
        "sources": [
            {
                "source": "contract",
                "dataset_id": contracts["id"],
                "key_column": "项目编号",
                "name_column": "项目名称",
                "project_code_column": "项目编号",
                "city_column": "城市公司",
            },
            {
                "source": "billing",
                "detail_id": rec_id,
            },
        ]
    })
    assert [p["code"] for p in prop["standard_projects"]] == ["XM-01", "XM-02"]
    by_pair = {(m["source"], m["key"]): m for m in prop["mappings"]}
    assert by_pair[("billing", "海口·椰林湾物业服务中心")]["project_code"] == "XM-01"
    assert by_pair[("billing", "海口·椰林湾物业服务中心")]["status"] == "normalized"
    assert by_pair[("billing", "未知新盘")]["status"] == "unmatched"
    assert by_pair[("billing", "未知新盘")]["amount"] == "3500.00"
