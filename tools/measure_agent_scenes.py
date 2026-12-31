"""Estimate first-request tool schema size with the actual offline Web roster.

Run at the repository root. No model requests or customer data are used.
"""
from __future__ import annotations

import asyncio
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from foundry.agent_server import scenes, tool_groups  # noqa: E402
from foundry.agent_server.dispatcher import build_tools  # noqa: E402
from foundry.agent_server.models import build_model  # noqa: E402
from foundry.task import TaskStore  # noqa: E402
from foundry.tool_contracts import tools_for_seat  # noqa: E402


async def measure(folder):
    task = TaskStore(folder / "var").create(title="工具描述计量")
    task.record_session("offline", role="analysis")
    tools = build_tools(var_root=task.store.var_root, session_id="offline",
                        workspace=task.root / "analysis", seat="analysis")
    registered = tools_for_seat("analysis")
    model = build_model(dict(type="openai_compatible", modelId="offline", contextWindow=65536,
                             authMode="none", baseUrl="https://example.invalid/v1"))
    try:
        stages = {t["name"]: t["stage"] for t in registered}
        groups = tool_groups.ToolPages(tools, stages, model)
        result = {
            "unit": "o200k_base, serialized tool schemas only, not billed usage",
            "registered": len(registered), "stages": dict(Counter(stages.values())),
            "runtime": len(tools), "grouped_first": tool_groups._cost(groups.initial(), model),
            "full_first": tool_groups._cost(tool_groups.full_roster(tools, model), model), "scenes": {},
        }
        for key in scenes.registry()[0]["scenes"]:
            bound = {"scene": key}
            route = await scenes.prepare(bound)
            selected = groups.initial(scenes.selected_tools(bound), model)
            result["scenes"][key] = {
                "label": route["label"], "skills": [m["name"] for m in route["methods"]],
                "tool_count": len(selected), "tool_tokens": tool_groups._cost(selected, model),
                "tools": [t.name for t in selected],
            }
        return result
    finally:
        await model.client_kwargs["http_client"].aclose()


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        print(json.dumps(asyncio.run(measure(Path(temp))), indent=2, ensure_ascii=False))
