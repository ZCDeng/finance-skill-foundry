"""The agent loads only the method catalog shipped with Foundry."""
import asyncio

import pytest
from agentscope.message import ToolResultState
from foundry.agent_server import builtins
from foundry.agent_server.dispatcher import build_tools
from foundry.errors import FoundryError
from foundry.method_skills import METHOD_ENTRY_IDS, method_root
from foundry.task import TaskStore


def test_registered_skill_reads_exact_bundled_bodies_without_user_overrides(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    override = tmp_path / ".agents/skills/variance-analysis/SKILL.md"
    override.parent.mkdir(parents=True)
    override.write_text("---\nname: variance-analysis\ndescription: private\n---\nPERSONAL METHOD BODY")
    before = override.read_bytes()
    task = TaskStore(tmp_path / "var").create(title="内置方法")
    task.record_session("methods", role="analysis")
    tools = build_tools(var_root=task.store.var_root, session_id="methods", seat="analysis",
                        workspace=task.root / "analysis")
    skill = next(t for t in tools if t.name == "skill")
    assert len(METHOD_ENTRY_IDS) == len(set(METHOD_ENTRY_IDS)) == 8
    for entry in METHOD_ENTRY_IDS:
        result = asyncio.run(skill(name=entry))
        assert result.state == ToolResultState.SUCCESS
        expected = (method_root() / entry / "SKILL.md").read_text().split("---", 2)[2].strip()
        assert result.content[0].text.strip() == expected
    for entry in ("host", "../variance-analysis", "FOUNDRY.md"):
        assert asyncio.run(skill(name=entry)).state == ToolResultState.ERROR
    assert override.read_bytes() == before


@pytest.mark.parametrize("invalid", [False, True])
def test_missing_or_malformed_bundled_method_is_not_substituted(tmp_path, monkeypatch, invalid):
    root = tmp_path / "methods"
    root.mkdir()
    if invalid:
        bad = root / "close/SKILL.md"
        bad.parent.mkdir()
        bad.write_text("---\nname: close\n---\nNo description")
    monkeypatch.setattr(builtins, "method_root", lambda: root)
    with pytest.raises(FoundryError, match="missing bundled skill"):
        asyncio.run(builtins.load_skill("close"))
