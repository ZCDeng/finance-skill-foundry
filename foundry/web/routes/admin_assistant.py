"""Read-only, local answers for the active, unrestricted organization administrator."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime
import os
import re
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from foundry import data_issues, workspace_policy
from foundry.agent_server.model_usage import SHANGHAI
from foundry.db import repository
from foundry.errors import FoundryError
from foundry.sample_marker import is_sample
from foundry.task import TaskStore
from foundry.web import accounts, admin_diagnostics as diagnostics
from foundry.web.deps import Principal, principal
from . import admin

router = APIRouter(prefix="/admin/assistant")
_ROLES = {"admin": "组织管理员", "manager": "财务经理", "analyst": "财务分析师", "viewer": "只读查看者"}
_PAGES = {
    "admin": "成员与角色", "admin/models": "服务商管理", "admin/models/catalogue": "模型目录",
    "admin/models/policy": "调用策略", "admin/models/usage": "使用情况", "admin/audit": "审计日志",
    "admin/approval": "审批策略", "admin/storage": "存储与保留",
}
_READ_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, FoundryError, sqlite3.Error)


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=1000)


def _admin(user: Principal = Depends(principal)):
    user.require("admin")
    if user.organizations:
        raise HTTPException(403, "该入口需要完整工作空间的管理权限")
    return user


async def _body(request: Request, user: Principal = Depends(_admin)):
    # Do not let a validation error reflect a pasted password or sensitive question.
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 16384:
            raise HTTPException(413, "请求内容过长")
        data.extend(chunk)
    return data


@router.get("")
def status(user: Principal = Depends(_admin)):
    return diagnostics.status(user)


@router.post("/check")
async def check(user: Principal = Depends(_admin), data=Depends(_body)):
    if data.strip() and not re.fullmatch(rb"\s*\{\s*\}\s*", data):
        raise HTTPException(422, "仅可检测当前默认模型，不接受自定义参数")
    return await diagnostics.check(user)


@router.post("/ask")
def ask(request: Request, user: Principal = Depends(_admin), data=Depends(_body)):
    try:
        question = Question.model_validate_json(data).question
    except ValidationError:
        raise HTTPException(422, "请只提交 1 到 1000 字的问题") from None
    return answer(user, request, question)


def _reply(topic, text, sources, *pages):
    return {"topic": topic, "answer": text, "sources": sources,
            "actions": [{"page": page, "label": _PAGES[page]} for page in pages]}


def _members(user, state, question):
    members = admin.membership(state, user)
    enabled = [m for m in members.values() if not m.get("disabled")]
    roles = Counter(r for m in enabled for r in accounts.roles_for(m))
    counts = "、".join(f"{name} {roles[key]} 人" for key, name in _ROLES.items())
    scoped = sum(bool(m.get("organizations")) for m in enabled)
    text = (f"当前工作空间共 {len(members)} 名成员，启用 {len(enabled)} 人，禁用 {len(members)-len(enabled)} 人。"
            f"启用成员中，{counts}（兼任按角色分别计数），{scoped} 人有组织范围限制。")
    if "财务助手" in question or "兼任" in question:
        seats = sum(not m.get("organizations") and not {"manager", "analyst"}.isdisjoint(accounts.roles_for(m))
                    for m in enabled)
        text += (f"其中 {seats} 人可使用完整财务助手（按人去重）。需要财务经理或财务分析师身份，"
                 "且不受组织范围限制。兼任人员获授权后须切换到相应身份。")
    if re.search("审批|复核|签发|发布", question):
        text += "接受差异、复核和签发需由获授权的财务经理本人操作，组织管理员身份本身没有审批权。"
    matches = [m for key, m in members.items()
               if re.search(r"(?<![a-z0-9_-])" + re.escape(key.lower()) + r"(?![a-z0-9_-])", question)]
    if len(matches) == 1:
        member = matches[0]
        labels = "、".join(_ROLES[r] for r in accounts.roles_for(member))
        scope = "仅可见指定组织" if member.get("organizations") else "未限制组织范围"
        state_label = "已禁用" if member.get("disabled") else "已启用"
        text += f"所查成员{state_label}，已授予{labels}，{scope}。"
        if member.get("mustChangePassword"):
            text += "该成员还需修改临时密码。"
    if re.search("新增|创建|添加|邀请|开通", question):
        tip = "打开“成员与角色”创建成员，选择登录角色、兼任身份和可见组织，单独交付一次性临时密码。"
    elif re.search("删除|禁用|停用|移除|离职|注销", question):
        tip = "在“成员与角色”找到目标账号，核对后选择“禁用成员”。请保留至少一名可管理整个工作空间的管理员。"
    elif re.search("密码|登录|进不去", question):
        tip = "先核对是否已禁用。密码账号可在“成员与角色”重置密码，组织账号请联系身份提供方。"
    else:
        tip = "在“成员与角色”核对登录角色、兼任身份及可见组织。切换身份只会启用已获授的权限。"
    return _reply("members", text + tip + "聊天不会变更账号。", ["成员与角色"], "admin", "admin/audit")


def _approval(user):
    required = workspace_policy.read(user.var, "approval")["require_second_review"]
    if type(required) is not bool:
        raise ValueError
    return ("工作空间已强制接受差异后由另一位财务经理复核，单个任务不能关闭。"
            if required else "工作空间未强制第二人复核，各任务仍可单独要求复核，已待复核的处置仍需复核。")


def _storage(user):
    backend = "PostgreSQL" if repository(user.var) else "本机文件"
    days = workspace_policy.read(user.var, "storage")["trash_retention_days"]
    if type(days) is not int or not 0 <= days <= 3650:
        raise ValueError
    timing = "允许立即永久删除" if days == 0 else "到期后才允许永久删除"
    return f"当前使用{backend}，回收站保留期 {days} 天。{timing}，仍需财务经理手动操作。"


def _governance(user):
    # Read only workflow event states, never build the financial quality report.
    tasks = (TaskStore(user.var).list() if (user.var / "tasks").is_dir() or repository(user.var) else [])
    counts = Counter()
    today = datetime.now(SHANGHAI).date()
    for task in tasks:
        if is_sample(task):
            continue
        counts["tasks"] += 1
        try:
            for case in data_issues.remediation_cases(task).values():
                if not case["events"]:
                    continue
                event = case["events"][-1]
                action = event["action"]
                if action not in {"assign", "submit", "return", "close"}:
                    raise ValueError
                if action != "close" and event.get("due") and date.fromisoformat(event["due"]) < today:
                    counts["overdue"] += 1
                counts[action] += 1
        except _READ_ERRORS:
            counts["incomplete"] += 1
    text = (f"检查了 {counts['tasks']} 个活跃任务（不含示例）。按整改记录的最后操作统计，"
            f"整改中 {counts['assign']} 项，待复核 {counts['submit']} 项，已退回 {counts['return']} 项，"
            f"已核销 {counts['close']} 项。未核销且逾期 {counts['overdue']} 项。")
    if counts["incomplete"]:
        text += f"其中 {counts['incomplete']} 个任务的记录不完整，统计可能遗漏。"
    text += ("统计不含尚未分派的问题，不能据此判定数据合格。" + _approval(user)
             + "请财务经理先核对逾期和待复核事项，管理员可在审计日志追踪处理记录。")
    return _reply("governance", text, ["活跃任务", "数据治理整改记录", "审批策略"], "admin/audit", "admin/approval")


def _audit(user):
    try:
        rows = diagnostics.verified_events(user)
    except _READ_ERRORS:
        return _reply("audit", "无法读取或验证审计链，请保留原始日志并联系运维核查完整性。",
                      ["审计日志校验"], "admin/audit")
    changes = sum(row["action"].startswith(("account.", "membership.", "password.")) for row in rows)
    reviews = sum(row["action"].startswith("governance.") for row in rows)
    text = (f"当前工作空间有 {len(rows)} 条审计记录，校验通过。其中账号和成员操作 {changes} 条，"
            f"数据治理操作 {reviews} 条。" if rows else "当前工作空间还没有审计记录。")
    return _reply("audit", text + "可在审计日志按时间核对操作者、动作与目标。", ["审计日志"], "admin/audit")


def _models(user, usage):
    info = diagnostics.status(user)
    text = f"当前启用 {info['providers']} 个服务商、{info['enabledModels']} 个模型。"
    if info["model"]:
        text += f"默认模型为 {info['model']}。"
    text += info["message"]
    sources = ["模型目录", "调用策略", "模型检测与调用记录"]
    if usage:
        calls, failures, advice = diagnostics.monthly_calls(user.var)
        text += f"本月工作空间全部模型共调用 {calls} 次，失败或取消 {failures} 次。"
        if advice:
            text += "最近一条非取消失败记录提示：" + advice
        if "hasTokenLimit" in info:
            text += ("已设置" if info["hasTokenLimit"] else "未设置") + "月度 Token 上限，"
            text += ("已设置" if info["hasCostLimit"] else "未设置") + "月度费用上限。"
        return _reply("usage", text + "在使用情况中核对失败类型，再检查调用策略中的额度和路由。",
                      sources, "admin/models/usage", "admin/models/policy", "admin/models")
    if "routes" in info:
        routes = info["routes"]
        text += (f"分析和文稿分别使用「{routes.get('analysis', '默认模型')}」和「{routes.get('draft', '默认模型')}」。"
                 + (f"备用模型为「{routes['fallback']}」。" if "fallback" in routes else "未设置备用模型。"))
    return _reply("models", text + "在服务商管理配置认证，在模型目录启用模型，再到调用策略选择默认模型。"
                  "连接检测只读取目录，调用测试可能计费。", sources,
                  "admin/models", "admin/models/catalogue", "admin/models/policy")


def answer(user: Principal, request: Request, question: str) -> dict:
    _admin(user)
    q = question.strip().lower()
    if re.search(r"(?:跨|其[他它]|另一个|别的)(?:组织|租户|工作空间|工作区)|绕过|原始(?:数据|资料|文件|凭证)|"
                 r"收入|利润|余额|工资|营收|账单明细|流水明细|财务(?:数字|数据|明细)|凭证明细|明文|端点|密钥值|"
                 r"(?:密钥|密码|凭证|api.?key|服务地址)(?:是什么|是多少|[:=：])|"
                 r"(?:给我|输出|显示|告诉我|列出|查看|导出|返回).*(?:密钥|密码|凭证|api.?key|地址)", q):
        return _reply("restricted", "仅能检查当前工作空间的管理状态。无法提供财务明细、原始资料、"
                      "密钥、凭证、服务地址或其他工作空间的信息。", [], "admin/audit")
    try:
        if re.search("连接推理服务|配置了.*(?:仍|还是)|(?:如何|怎么|不能|用不了|无法|打不开).*财务助手|"
                     "财务助手.*(?:不能|无法|用不了|打不开)|为什么.*(?:提问|对话|分析)", q):
            info = diagnostics.status(user)
            default = f"默认模型为 {info['model']}。" if info["model"] else ""
            grants = "或".join(_ROLES[r] for r in user.roles if r in ("manager", "analyst"))
            step = (f"你已获授权，请切换为{grants}。" if grants else
                    "如需兼任财务工作，请在“成员与角色”核对本人授权，保存兼任角色后切换身份。")
            return _reply("readiness", default + info["message"] +
                          "当前身份为组织管理员，管理助手负责检查系统设置。" + step +
                          "使用财务助手时，请打开月度资料或专题。经营分析还需要财务经理确认本期财务基数。",
                          ["当前身份与授权", "调用策略", "模型检测与调用记录"], "admin", "admin/models/policy")
        if re.search("治理|整改|数据质量|数据问题|待复核|逾期|核销", q):
            return _governance(user)
        if re.search("审计|日志|操作记录|谁改|谁操作", q):
            return _audit(user)
        if re.search("成员|角色|身份|账号|账户|组织范围|可见组织|管理员权限|授权给|分配权限|登录失败|"
                     "重置密码|兼任|用户|谁能用财务助手", q):
            return _members(user, request.app.state, q)
        if re.search("审批|复核|差异|签发", q):
            return _reply("approval", _approval(user) + "请在审批策略中核对并保存设置。",
                          ["审批策略"], "admin/approval")
        if re.search("存储|保留|回收站|永久删除|数据库", q):
            return _reply("storage", _storage(user) + "请在存储与保留中调整天数。", ["存储与保留"], "admin/storage")
        if re.search("调用(?!策略)|用量|使用情况|计费|费用|配额|额度|限流|失败|报错|超时|诊断|token|401|403|429", q):
            return _models(user, True)
        if re.search("模型|服务商|连接|连通|推理|调用策略|密钥|api.?key|路由", q):
            return _models(user, False)
        if re.search("系统|配置|设置|单点|oidc|登录|健康|检查", q):
            oidc = "已配置" if os.getenv("FOUNDRY_OIDC_ISSUER") else "未配置"
            info = diagnostics.status(user)
            return _reply("configuration", f"组织单点登录{oidc}。{_storage(user)}{_approval(user)}"
                          f"已启用 {info['enabledModels']} 个模型。{info['message']}"
                          "请管理员核对审批和保留策略，单点登录由运维在服务端配置。",
                          ["身份配置", "存储与保留", "审批策略", "模型目录"], "admin/models", "admin/approval", "admin/storage")
        if re.search("管理员|财务经理|分析师|只读查看者|权限", q):
            return _members(user, request.app.state, q)
    except _READ_ERRORS:
        raise HTTPException(503, "工作空间管理记录暂时无法读取，请联系运维核查。") from None
    return _reply("overview", "我能只读检查当前工作空间的系统配置、模型调用、成员权限、审计和数据治理。"
                  "可以问“本月调用失败多少次”或“有多少整改待复核”。变更请在管理页面确认。",
                  [], "admin", "admin/models", "admin/audit")
