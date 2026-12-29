"""The real period dispatcher must preserve the locked catalog and filing boundary."""
import asyncio
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from agentscope.message import ToolResultState

from foundry.agent_server import dispatcher
from foundry.cli import main
from foundry.errors import FoundryError
from foundry.host_profile import host_smoke
from foundry.model_result import project_tool_output
from foundry.resources import fixture_root
from foundry.task import TaskStore
from foundry.tool_contracts import tools_for_seat

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = fixture_root()


def period_tools(task, session, workspace, seat="period"):
    return {tool.name: tool for tool in dispatcher.build_tools(
        var_root=task.store.var_root, session_id=session, workspace=workspace, seat=seat,
    )}


def test_finance_seats_exclude_unrestricted_writers_document_reads_and_cross_seat_tools():
    rosters = {seat: {t["name"] for t in tools_for_seat(seat)}
               for seat in ("period", "f3", "analysis", "child", "author")}
    writers = {"bash", "read", "glob", "grep", "write", "edit", "str_replace_editor"}
    assert writers <= rosters["author"]
    assert rosters["f3"] == {"query-locked"}
    assert rosters["period"] == {
        "create", "import", "lock", "record-questions", "record-reference", "emit-brief", "workpaper",
        "launch-formulator", "stop-formulator", "query-locked", "re-import",
    }
    assert rosters["period"].isdisjoint(rosters["analysis"] | rosters["child"])
    for seat in ("period", "f3", "analysis", "child"):
        assert rosters[seat].isdisjoint(writers | {"read_document", "univer_execute"})
    with pytest.raises(ValueError, match="unknown"):
        tools_for_seat("unregistered")


def test_period_schema_describes_accepted_cli_arguments():
    source = (ROOT / "foundry/cli.py").read_text()
    marks = list(re.finditer(r'add_parser\("([\w-]+)"\)', source))
    for tool in tools_for_seat("period"):
        assert tool["description"].strip()
        name = tool["name"]
        index = next(i for i, m in enumerate(marks) if m[1] == name)
        section = source[marks[index].start():marks[index + 1].start()]
        params = tool["parameters"]
        assert params["type"] == "object" and set(params["required"]) <= params["properties"].keys()
        for param, schema in params["properties"].items():
            assert schema["type"] == "string" and schema["description"].strip(), (name, param)
            flag = "--" + re.sub(r"(?<!^)(?=[A-Z])", "-", param).lower()
            assert f'"{flag}"' in section
            assert (param in params["required"]) == (f'"{flag}", required=True' in section)


def test_registered_period_receipts_and_readonly_followup(tmp_path):
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURES, workspace)
    task = TaskStore(tmp_path / "var").create(title="月结")
    task.record_session("period", role="period", workspace_path=workspace)
    tools = period_tools(task, "period", workspace)

    async def checked(name, **args):
        result = await tools[name](**args)
        assert result.state == ToolResultState.SUCCESS and result.content[0].text.strip(), result.content
        return result

    async def run():
        query = tools["query-locked"]
        for args in ({"tables": "gl"}, {"text": "GL", "tables": "gl", "table": "gl"}):
            refusal = await query(**args)
            assert refusal.state == ToolResultState.ERROR and "arguments" in refusal.content[0].text
        assert not task.windows()
        assert (await tools["workpaper"]()).state == ToolResultState.ERROR
        window = json.loads((await checked("create")).content[0].text)["window_id"]
        assert re.fullmatch("[a-f0-9]{32}", window)
        assert (await tools["import"](named=str(tmp_path / "outside.json"))).state == ToolResultState.ERROR
        await checked("import", named="named.json")
        assert (await query(text="GL", tables="gl")).state == ToolResultState.ERROR
        await checked("lock")
        await checked("record-questions", questions="questions.json")
        first = await checked("emit-brief")
        again = await checked("emit-brief")
        assert first.content[0].text.startswith("# 本期结论稿")
        assert again.content[0].text == first.content[0].text
        assert [(r["kind"], r["appended"]) for r in first.metadata["filed"]] == [
            ("brief", True), ("workpaper", True),
        ]
        assert {r["session_id"] for r in first.metadata["filed"]} == {"period"}
        assert [r["appended"] for r in again.metadata["filed"]] == [False, False]
        assert "本期计算底稿" in (await checked("workpaper")).content[0].text
        task.record_session("follow", role="followup", window_id=window)
        follow = period_tools(task, "follow", workspace, "f3")
        assert set(follow) == {"query-locked"}
        assert "40" in (await follow["query-locked"](text="AR", tables="ar")).content[0].text
        assert (await follow["query-locked"](text="missing", tables="unknown")).state == ToolResultState.ERROR
        successor = json.loads((await checked("re-import", named="named.json")).content[0].text)
        assert successor["window_id"] != window

    asyncio.run(run())


def test_cli_without_a_task_returns_the_brief_with_an_empty_receipt(tmp_path, capsys):
    args = ["--var", str(tmp_path / "var")]
    for step in (["create"], ["import", "--named", str(FIXTURES / "named.json")], ["lock"],
                 ["record-questions", "--questions", str(FIXTURES / "questions.json")]):
        assert main([*args, *step]) == 0
    capsys.readouterr()
    views = []
    for _ in range(2):
        assert main([*args, "emit-brief", "--receipt"]) == 0
        view = project_tool_output("emit-brief", capsys.readouterr().out)
        assert view["metadata"]["filed"] == []
        assert view["model_text"].startswith("# 本期结论稿")
        views.append(view["model_text"])
    assert views[0] == views[1]


def test_host_smoke_fails_when_the_period_roster_cannot_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatcher, "build_tools", lambda **kwargs: [])
    with pytest.raises(FoundryError, match="missing period tool: create"):
        host_smoke(tmp_path, FIXTURES)


def test_host_smoke_writes_both_documents_and_releases_the_lease(tmp_path, monkeypatch):
    monkeypatch.setenv("FOUNDRY_SKIP_FORMULATOR_EXEC", "1")
    assert host_smoke(tmp_path, FIXTURES) == 0
    workpaper, = list((tmp_path / "smoke").rglob("workpaper.md"))
    assert workpaper.stat().st_size > 0 and (workpaper.parent / "brief.md").stat().st_size > 0
    assert not (workpaper.parent / "formulator.pid").exists()


def test_invalid_named_payload_is_refused_by_the_real_cli(tmp_path: Path) -> None:
    var_root = tmp_path / "var"
    create = subprocess.run(
        [sys.executable, "-m", "foundry.cli", "--var", str(var_root), "create"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert create.returncode == 0, create.stderr
    bad = subprocess.run(
        [sys.executable, "-m", "foundry.cli", "--var", str(var_root), "import", "--named", "[{}]"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    assert bad.returncode != 0
    assert bad.stderr.strip(), "an invalid named payload must explain itself on stderr"
    assert "Traceback" not in bad.stderr, bad.stderr
