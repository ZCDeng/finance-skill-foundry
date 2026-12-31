"""The assistant must reach the approved finance service, never infer routing from a name prefix."""

from types import SimpleNamespace

import pytest

from foundry.agent_server import dispatcher
from foundry.finance_service import FinanceStore
from foundry.tool_contracts import tools_for_seat


@pytest.mark.parametrize("name", ["collection_variance_run", "collection_effort_run"])
def test_collection_scenarios_use_the_finance_service(monkeypatch, name):
    contract = next(t for t in tools_for_seat("analysis") if t["name"] == name)
    ctx = SimpleNamespace(task=object(), context_revision=3, snapshot_ids=("a",), session_id="parent")
    monkeypatch.setattr(
        FinanceStore, "__init__", lambda self, task, **kwargs: setattr(self, "scope", kwargs)
    )
    monkeypatch.setattr(FinanceStore, name, lambda self, spec: (self.scope, spec))
    scope, spec = dispatcher._finance(ctx, contract["command"], {"spec": {"as_of": "2026-08-31"}})
    assert scope == dict(context_revision=3, snapshot_ids=("a",), session_id="parent", actor="assistant")
    assert spec == {"as_of": "2026-08-31"}


def test_every_shortcut_has_a_verified_method_and_route():
    import asyncio
    from foundry.agent_server import scenes
    from foundry.errors import FoundryError
    from foundry.tool_contracts import finance_shortcuts

    async def check():
        for shortcut in finance_shortcuts():
            bound = {
                "shortcutId": shortcut["id"],
                "labels": ["项目汇总"],
                "_intent": {"apiKey": "not-public"},
                "fingerprint": "private-token",
                "snapshotIds": ["not-in-this-prompt"],
            }
            method = await scenes.prepare(bound)
            assert method["methods"][0]["name"] == shortcut["skill"]
            assert len(method["resources"]["FOUNDRY.md"]) == 64
            prompt = scenes.prompt(bound, method)
            assert "项目汇总" in prompt and "not-public" not in prompt
            assert "private-token" not in prompt and "not-in-this-prompt" not in prompt

    asyncio.run(check())
    with pytest.raises(FoundryError):
        scenes.normalize("manager")
    with pytest.raises(FoundryError):
        scenes.normalize("custom", "unknown")


def test_scene_pages_bound_cost_without_removing_authorized_tools(tmp_path):
    from foundry.agent_server import scenes, tool_groups
    from foundry.agent_server.models import build_model
    from foundry.task import TaskStore

    task = TaskStore(tmp_path / "var").create(title="八月")
    task.record_session("session", role="analysis")
    tools = dispatcher.build_tools(
        var_root=task.store.var_root,
        session_id="session",
        seat="analysis",
        workspace=task.root / "analysis",
    )
    model = build_model(
        dict(
            type="openai_compatible",
            modelId="local",
            contextWindow=65536,
            authMode="none",
            baseUrl="https://example.invalid/v1",
        )
    )
    pages = tool_groups.ToolPages(
        tools, {t["name"]: t["stage"] for t in tools_for_seat("analysis")}, model
    )
    eligible = {t.name for t in tools}
    assert eligible == {t.name for stage in pages.pages.values() for page in stage for t in page}
    for key in scenes.registry()[0]["scenes"]:
        preferred = scenes.selected_tools({"scene": key})
        initial = pages.initial(preferred, model)
        names = {t.name for t in initial}
        assert names - {"switch_tool_group"} <= eligible
        assert {"switch_tool_group", "method-resource", "skill", "ask_user_question"} <= names
        if key == "collection":
            assert {"collection_variance_run", "prepayment_run", "collection_effort_run"} <= names
        assert tool_groups._cost(initial, model) < tool_groups.LIMIT


def test_unambiguous_free_question_can_narrow_tools_but_never_overrides_a_chosen_scene():
    from foundry.agent_server import scenes

    original = {"scene": "custom", "snapshotIds": ["a"], "_intent": {"fingerprint": "fixed"}}
    derived = scenes.suggest(original, "这月为什么少收了？")
    assert "collection_variance_run" in scenes.selected_tools(derived)
    assert "_suggested" not in original and derived["_intent"] == original["_intent"]
    assert scenes.suggest(original, "收缴率和账龄如何？") is original
    for chosen in [
        {"_intent": {"scene": "custom"}},
        {"references": [{"kind": "draft"}]},
        {"scene": "report"},
    ]:
        selection = {**original, **chosen}
        assert scenes.suggest(selection, "核对收缴率") is selection
