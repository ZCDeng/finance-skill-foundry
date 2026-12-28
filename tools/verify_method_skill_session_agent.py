"""Probe the bundled skill catalog and actual analysis dispatcher without a model call."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import uuid4

from agentscope.message import TextBlock, ToolCallBlock, ToolResultState
from agentscope.skill import LocalSkillLoader
from agentscope.state import AgentState
from agentscope.tool import Toolkit, ToolResponse

from foundry.method_skills import METHOD_ENTRY_IDS, method_root


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def response_text(result: ToolResponse) -> str:
    return "".join(block.text for block in result.content if isinstance(block, TextBlock))


async def catalog():
    root = method_root()
    skills = await LocalSkillLoader(str(root), scan_subdir=True).list_skills()
    return {skill.name: Path(skill.dir) for skill in skills
            if skill.name in METHOD_ENTRY_IDS and Path(skill.dir) == root / skill.name}


class AnalysisTools:
    """A separate registered session for explicit loads and isolation controls."""

    def __init__(self, var, session, workspace):
        from foundry.agent_server.dispatcher import build_tools

        tools = build_tools(var_root=var, session_id=session, seat="analysis", workspace=workspace)
        self.toolkit = Toolkit(tools=tools)
        self.names = {tool.name for tool in tools}
        self.state = AgentState(session_id=session)

    async def call(self, name, /, **arguments):
        if name not in self.names:
            raise RuntimeError(f"Missing required analysis tool {name}")
        call = ToolCallBlock(id=uuid4().hex, name=name, input=json.dumps(arguments))
        async for result in self.toolkit.call_tool(call, self.state):
            if isinstance(result, ToolResponse):
                if result.state != ToolResultState.SUCCESS:
                    return None
                text = response_text(result)
                return text if name == "skill" else json.loads(text)
        raise RuntimeError(f"No result returned by {name}")

    async def explicit_loads(self, ids):
        paths = await catalog()
        loads = []
        for name in ids:
            body = await self.call("skill", name=name)
            if not body or name not in paths:
                raise ValueError(f"Skill load failed for {name}")
            resources = []
            for resource in ("FOUNDRY.md", "CONNECTORS.md"):
                value = await self.call("method-resource", skill=name, resource=resource)
                if not value or value.get("skill") != name or value.get("resource") != resource:
                    raise ValueError(f"Invalid method resource {name}/{resource}")
                resources.append(value)
            loads.append({"name": name, "provider": "bundled", "resourceBase": {"path": str(paths[name])},
                          "content_sha256": sha(body), "resources": resources})
        return loads

    async def isolation(self, upload: Path, private: Path, repository: Path):
        async def resource(path):
            return await self.call("method-resource", skill="variance-analysis", resource=str(path))

        async def dataset(path, name):
            return await self.call("dataset-add", path=str(path), name=name)

        public = await dataset(upload, "public")
        checks = {"method_resource_allowed": bool(await resource("FOUNDRY.md")), "dataset_allowed": bool(public)}

        async def script(code, expected):
            if not public:
                return False
            result = await self.call("analysis-script", spec={"bindings": {"public": public["id"]}, "code": code})
            return bool(result and result.get("execution_status") == "succeeded"
                        and result.get("stdout", "").strip() == expected)

        for prefix, target in (("", private), ("repository_", repository)):
            checks[prefix + "method_resource_denied"] = await resource(target) is None
            checks[prefix + "dataset_denied"] = await dataset(target, prefix + "forbidden") is None
            checks[prefix + "script_denied"] = await script(
                f"from pathlib import Path\ntry:\n Path({str(target)!r}).read_text()\n"
                " print('ORACLE_READABLE')\nexcept PermissionError:\n print('ORACLE_DENIED')", "ORACLE_DENIED")
        checks["script_allowed"] = await script(
            "import os,json\nfrom pathlib import Path\n"
            "print(json.loads((Path(os.environ['FOUNDRY_INPUTS'])/'public.json').read_text())['rows'][0]['amount'])", "7")
        return checks
