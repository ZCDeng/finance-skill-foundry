"""Inspect the system message handed to the offline provider for each seat."""
import pytest

from foundry.task import TaskStore
from test_finance_public_stream_runtime import Session, TextBlock


@pytest.mark.parametrize("seat, persona", [("analysis", "财务经理的分析助手"), ("period", "本期结账分析的助手"),
                                           ("f3", "只有一个工具 query-locked")])
def test_finance_seats_see_their_own_policy_and_session_only(tmp_path, monkeypatch, seat, persona):
    monkeypatch.setenv("HOME", str(tmp_path))
    rogue = tmp_path / ".agents/skills/close/SKILL.md"
    rogue.parent.mkdir(parents=True)
    rogue.write_text("---\nname: close\ndescription: private\n---\nPERSONAL_CLOSE_SHADOW")
    task = TaskStore(tmp_path / "var").create(title="方法核对")
    session = Session(task, seat=seat).reply([TextBlock(text="已收到")], text="看看资料")
    system = session.model.requests[0][0].get_text_content()
    assert persona in system and "offline-test" in system and "{{model}}" not in system
    assert task.id in system and "WindowFacts" in system
    for secret in ("implementation checkout", "HMR", "dev:web", "PERSONAL_CLOSE_SHADOW", "agent-reach"):
        assert secret not in str(session.model.requests)
    if seat == "analysis":
        assert "variance-analysis" in system and "model-checks.md" in system
    else:
        assert "query-locked" in system and "save_explanation_draft" not in system
