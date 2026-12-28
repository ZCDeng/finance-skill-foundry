"""Expose only one bounded tool page at a time to a small-window model."""

from __future__ import annotations

import json

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import FunctionTool, RegisteredTool, ToolChunk, Toolkit
import tiktoken

STAGES = ("intake", "compute", "delivery")
LIMIT = 12_000


def schema_cost(schemas):
    text = json.dumps(schemas, ensure_ascii=False)
    return len(tiktoken.get_encoding("o200k_base").encode_ordinary(text))


def roster_mode(seat, context_window):
    if seat != "analysis":
        return "narrow"
    if context_window < 32768:
        raise ValueError("经营分析至少需要 32K 上下文，可改用月结或追问。")
    return "full" if context_window >= 65536 else "grouped"


class ToolPages:
    def __init__(self, tools, stages):
        self.toolkit = None
        self.current = []
        self.switch = FunctionTool(
            self.switch_tool_group, name="switch_tool_group", is_concurrency_safe=False,
            is_read_only=True,
            description="切换分析工具。intake 读取资料，compute 计算，delivery 校验与保存。可指定工具名定位分页。",
            input_schema={"type": "object", "required": ["stage"], "properties": {
                "stage": {"type": "string", "enum": list(STAGES)},
                "page": {"type": "integer", "minimum": 1},
                "tool": {"type": "string"},
            }},
        )
        self.pages = {stage: [[]] for stage in STAGES}
        # Count the schema the SDK actually transmits, including its wrapper.
        def cost(tool):
            return schema_cost([RegisteredTool(tool).get_tool_schema()]) + 2

        reserve = cost(self.switch)
        totals = dict.fromkeys(STAGES, reserve)
        for tool in tools:
            stage = stages.get(tool.name, "intake")
            size = cost(tool)
            if size + reserve >= LIMIT:
                raise ValueError(f"单个工具超过分组预算 {tool.name}")
            if totals[stage] + size >= LIMIT:
                self.pages[stage].append([])
                totals[stage] = reserve
            self.pages[stage][-1].append(tool)
            totals[stage] += size

    def initial(self):
        self.current = self.pages["intake"][0]
        return [self.switch, *self.current]

    async def switch_tool_group(self, stage: str, page: int = 1, tool: str = ""):
        if tool:
            match = next(((name, index) for name, pages in self.pages.items()
                          for index, tools in enumerate(pages, 1)
                          if any(t.name == tool for t in tools)), None)
            if match:
                stage, page = match
        pages = self.pages.get(stage, [])
        if not 1 <= page <= len(pages) or self.toolkit is None:
            return ToolChunk(content=[TextBlock(text="无效工具组或页码")], state=ToolResultState.ERROR)
        target = pages[page - 1]
        await self.toolkit.remove_tool([t.name for t in self.current])
        await self.toolkit.add_tool(target)
        self.current = target
        report = {"stage": stage, "page": page,
                  "pages": {name: len(items) for name, items in self.pages.items()},
                  "tools": [t.name for t in target]}
        return ToolChunk(content=[TextBlock(text=json.dumps(report))], state=ToolResultState.SUCCESS)
