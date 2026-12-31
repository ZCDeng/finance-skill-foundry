"""Expose only one bounded tool page at a time to a small-window model."""

from __future__ import annotations

import json
from copy import copy

from agentscope.message import TextBlock, ToolResultState
from agentscope.tool import FunctionTool, RegisteredTool, ToolChunk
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


def wire_schemas(model, schemas):
    # AgentScope providers can inline $refs or translate the OpenAI schema
    # wrapper. Use the same formatter as the request, including for Gemini.
    if not schemas or model is None:
        return schemas
    return model._format_tools(schemas, None)[0]


def _without_help(schema):
    """Drop annotations only. A property named 'description' is still a field."""
    if not isinstance(schema, dict):
        return schema
    result = {}
    for key, value in schema.items():
        if key in {"description", "examples", "$comment"}:
            continue
        if key in {"properties", "patternProperties", "dependentSchemas", "$defs", "definitions"}:
            value = {name: _without_help(child) for name, child in value.items()}
        elif key in {"items", "additionalProperties", "contains", "not", "if", "then", "else"}:
            value = _without_help(value)
        elif key in {"anyOf", "oneOf", "allOf", "prefixItems"}:
            value = [_without_help(child) for child in value]
        result[key] = value
    return result


def _compact(tool, *, short=False):
    # The dispatcher retains its original validator and its full schema.
    view = copy(tool)
    view.input_schema = _without_help(tool.input_schema)
    if short and tool.name == "save_explanation_draft":
        view.description = (
            "保存可编辑说明并校验。先 prepare_explanation，核对指定合计的下钻及实算零值引用，"
            "使用相同 run_ids 和当前 requirements_id，优先采用 save_template_spec。"
            "仅在 repair_allowed 为真时按 completion.actions 修订并带 parent_id。"
            "只有核验通过的保存凭证才能作为交付结果。"
        )
    return view


def _cost(tools, model):
    schemas = [RegisteredTool(t).get_tool_schema() for t in tools]
    return schema_cost(wire_schemas(model, schemas))


def full_roster(tools, model):
    # Leave at least a quarter of the window for the seat instructions,
    # conversation, results and generation. Keep all tool names and arguments.
    limit = model.context_size * 0.75
    if _cost(tools, model) < limit:
        return tools
    compact = [_compact(tool) for tool in tools]
    if _cost(compact, model) >= limit:
        raise ValueError("当前模型的完整工具集超出上下文预算")
    return compact


class ToolPages:
    def __init__(self, tools, stages, model=None):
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
        reserve = _cost([self.switch], model) + 2
        totals = dict.fromkeys(STAGES, reserve)
        for tool in tools:
            stage = stages.get(tool.name, "intake")
            size = _cost([tool], model) + 2
            if reserve + size >= LIMIT:
                tool = _compact(tool, short=True)
                size = _cost([tool], model) + 2
            if reserve + size >= LIMIT:
                raise ValueError(f"单个工具超过分组预算 {tool.name}")
            if totals[stage] + size >= LIMIT:
                self.pages[stage].append([])
                totals[stage] = reserve
            self.pages[stage][-1].append(tool)
            totals[stage] += size

        for pages in self.pages.values():
            for page in pages:
                if _cost([self.switch, *page], model) >= LIMIT:
                    raise ValueError("当前模型的工具页超出上下文预算")

    def initial(self, preferred=(), model=None):
        self.current = self.pages["intake"][0]
        if preferred:
            # Start with the task's methods and tools. Keep every eligible tool
            # reachable through the original stage pages, never add a new grant.
            available = {t.name: t for pages in self.pages.values() for page in pages for t in page}
            chosen = []
            for key in preferred:
                if key in available and _cost([self.switch, *chosen, available[key]], model) < LIMIT:
                    chosen.append(available[key])
            if chosen:
                self.current = chosen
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
