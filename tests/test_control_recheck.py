"""Only a comparable confirmed map or a measured pass repairs an assigned case."""
import json

import pytest
from openpyxl import Workbook

import test_data_governance as api
from foundry import data_issues
from foundry.analysis import AnalysisStore
from test_data_governance import base, group, post
from test_finance_controls import _side

office = api.office


def _finance(task, client, command, **spec):
    response = client.post(f"/api/tasks/{task.id}/finance/{command}", json=spec)
    assert response.is_success, response.text
    return response.json()


def _assign(task, client, rule):
    row = group(task, client, rule)
    assert post(client, task, row, "assign").is_success
    assert post(client, task, group(task, client, rule), "submit").is_success
    return row["id"]


def _review(task, client, key, *, repaired=False):
    report = client.get(base(task) + "/governance").json()
    row = next(g for g in report["groups"] if g["id"] == key)
    response = post(client, task, row, "close")
    assert response.status_code == (200 if repaired else 409), (row["status"], row["blocker"])
    assert row["can_close"] is repaired
    if not repaired:
        assert row["blocker"]
    assert all("recheck" not in event for event in row["events"])


def _map(task, client, *rows, confirm=False):
    proposal = _finance(task, client, "master-map-propose",
                        standard_projects=[{"code": "A", "name": "总项目"}],
                        mappings=[{"source": "contract", **row} for row in rows])
    if confirm:
        return _finance(task, client, "master-map-confirm", version_id=proposal["version_id"],
                        content_hash=proposal["content_hash"], save_template=False)
    return proposal


@pytest.mark.parametrize("change", ["draft", "delete", "replace", "exclude", "absent", "narrow"])
def test_map_recheck_requires_original_keys_in_confirmed_scope(office, change):
    task, clients = office
    manager = clients["manager"]
    pending = {"key": "待匹配项目-私密"}
    known = {"key": "原有项目", "project_code": "A"}
    fixed = {**pending, "project_code": "A"}
    _map(task, manager, pending, known)
    key = _assign(task, manager, "项目未对应")
    changed = {
        "draft": [known, fixed],
        "delete": [known],
        "replace": [known, {**fixed, "key": "其他项目"}],
        "exclude": [known, {**pending, "treatment": "exclude", "reason": "另行处理"}],
        "absent": [known, {**fixed, "status": "absent_this_period"}],
        "narrow": [fixed],
    }
    _map(task, manager, *changed[change], confirm=change != "draft")
    _review(task, manager, key)
    _map(task, manager, fixed, known, {**known, "key": "新增项目"}, confirm=True)
    _review(task, manager, key, repaired=True)
    event = data_issues.remediation_cases(task)[key]["events"][0]
    assert pending["key"] not in json.dumps(event["recheck"], ensure_ascii=False)


def test_map_recheck_cannot_reuse_confirmed_source_omitted_from_latest_proposal(office):
    task, clients = office
    manager = clients["manager"]
    _map(task, manager, {"key": "甲"}, confirm=True)
    key = _assign(task, manager, "项目未对应")
    _map(task, manager, {"key": "甲", "project_code": "A"}, confirm=True)
    assert group(task, manager, "项目未对应")["can_close"]
    _map(task, manager, {"source": "billing", "key": "甲", "project_code": "A"})
    _review(task, manager, key)


def _book(task, path, values=(8, 3), name="月结"):
    book = Workbook()
    book.active.title = "台账1"
    for sheet, entries in ((book.active, values), (book.create_sheet("台账2"), (8, 2))):
        sheet.append(["金额"])
        for value in (*entries, 10):
            sheet.append([value])
    book.save(path)
    return AnalysisStore(task).add_dataset(path, name=name, metadata={"mode": "workbook"})


def _control(task, manager, data, *, sheet="台账1", tolerance="0", confirm=True, end=3):
    control = {"kind": "subtotal", "label": "月结分项", "tolerance": tolerance,
               "left": _side(data, sheet, f"A2:A{end}"), "right": _side(data, sheet, f"A{end+1}")}
    return _finance(task, manager, "finance-controls-save", control=control, confirm=confirm)["controls"][0]


def _run(task, manager, control, status):
    result = _finance(task, manager, "finance-controls-run", ids=[control["id"]])["results"][0]
    assert result["status"] == status


@pytest.mark.parametrize("replacement", ["book", "sheet", "tolerance", "waived", "draft", "narrow"])
def test_control_recheck_requires_pass_on_original_scope(office, tmp_path, replacement):
    task, clients = office
    manager = clients["manager"]
    path = tmp_path / "月结.xlsx"
    data = _book(task, path)
    original = _control(task, manager, data)
    _run(task, manager, original, "break")
    key = _assign(task, manager, "月结分项")
    if replacement == "waived":
        _finance(task, manager, "finance-control-disposition-save",
                 control_id=original["id"], decision="waived", reason="接受本次差异")
        _run(task, manager, original, "break")
    elif replacement == "tolerance":
        _run(task, manager, _control(task, manager, data, tolerance="1"), "pass")
    else:
        if replacement != "sheet":
            data = _book(task, path, (10, None) if replacement == "narrow" else (8, 2),
                         name="其他账簿" if replacement == "book" else "月结")
        other = _control(task, manager, data, sheet="台账2" if replacement == "sheet" else "台账1",
                         confirm=replacement != "draft")
        _run(task, manager, other, "pass")
        _finance(task, manager, "finance-controls-retire", id=original["id"], reason="更正后换版")
    _review(task, manager, key)


def test_reupload_rechecks_numeric_positions_even_with_equal_counts(office, tmp_path):
    task, clients = office
    manager = clients["manager"]
    path = tmp_path / "分项.xlsx"

    def run(values, status):
        data = _book(task, path, values)
        control = _control(task, manager, data, end=4)
        _run(task, manager, control, status)
        return control["id"]

    old = run((8, None, 3), "break")
    key = _assign(task, manager, "月结分项")
    moved = run((None, 8, 2), "pass")
    _finance(task, manager, "finance-controls-retire", id=old, reason="改用新版")
    _review(task, manager, key)
    run((8, None, 2), "pass")
    _finance(task, manager, "finance-controls-retire", id=moved, reason="恢复原分项")
    _review(task, manager, key, repaired=True)


def test_control_recheck_keeps_original_identity_among_live_namesakes(office, tmp_path):
    task, clients = office
    manager = clients["manager"]
    path = tmp_path / "并行.xlsx"
    original = _control(task, manager, _book(task, path))
    other = _control(task, manager, _book(task, path, (8, 4), name="同版式其他账簿"))
    _run(task, manager, original, "break")
    key = _assign(task, manager, "月结分项")
    _run(task, manager, other, "break")
    _finance(task, manager, "finance-controls-retire", id=original["id"], reason="换版")
    _review(task, manager, key)
    fixed = _control(task, manager, _book(task, path, (8, 2)))
    _run(task, manager, fixed, "pass")
    _review(task, manager, key, repaired=True)
    groups = manager.get(base(task) + "/governance").json()["groups"]
    assert next(g for g in groups if g["id"] == key)["status"] == "已核销"
    assert any(g["status"] == "待分派" and g["rule"] == "月结分项" for g in groups)


def test_legacy_assignment_recovers_formula_inputs_from_original_run(office, tmp_path, monkeypatch):
    task, clients = office
    manager = clients["manager"]
    path = tmp_path / "分项.xlsx"

    def run(values, status):
        data = _book(task, path, values)
        spec = {"kind": "formula", "label": "加减核对", "formula": "signed_sum",
                "inputs": {"base": _side(data, "台账1", "A2:A3"), "added": _side(data, "台账1", "A4")},
                "right": _side(data, "台账1", "A5")}
        control = _finance(task, manager, "finance-controls-save", control=spec, confirm=True)["controls"][0]
        _run(task, manager, control, status)
        return control["id"]

    old = run((8, None, 3), "break")
    key = _assign(task, manager, "加减核对")
    read = data_issues.remediation_cases

    def legacy(task):
        cases = read(task)
        cases[key]["events"][0].pop("recheck", None)
        return cases

    monkeypatch.setattr(data_issues, "remediation_cases", legacy)
    moved = run((None, 8, 2), "pass")
    _finance(task, manager, "finance-controls-retire", id=old, reason="改用新版")
    _review(task, manager, key)
    run((8, None, 2), "pass")
    _finance(task, manager, "finance-controls-retire", id=moved, reason="恢复原分项")
    _review(task, manager, key, repaired=True)
