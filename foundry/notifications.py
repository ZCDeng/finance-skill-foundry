"""Workspace inbox, opt-in delivery and event hooks. No default external destination."""
from __future__ import annotations

from contextlib import contextmanager
from email.message import EmailMessage
import hashlib
import http.client
import json
import logging
import os
import re
import smtplib
import ssl
from urllib.parse import quote, urlencode, urlsplit

from foundry.errors import FoundryError
from foundry.fsutil import write_json_atomic
from foundry.locking import exclusive
from foundry.period_result import read_json
from foundry.task import now_iso

EVENTS = {"advance_warning": "预收复合预警", "period_imported": "期间结果已导入", "basis_confirmed": "财务基数已确认",
          "report_published": "报告已发布", "dashboard_accepted": "看板已认可",
          "alert": "指标越过预警线", "import_failed": "导入失败", "template_imported": "业务模板已导入"}
ROBOT = {"wecom": ("qyapi.weixin.qq.com", "/cgi-bin/webhook/send"),
         "dingtalk": ("oapi.dingtalk.com", "/robot/send"),
         "feishu": ("open.feishu.cn", "/open-apis/bot/v2/hook/")}


def settings(var):
    return read_json(var / "integrations/state.json", {
        "tokens": [], "subscriptions": {}, "channels": {}, "alerts": [], "deliveries": [],
        "imports": {}, "events": [], "approvals": {}})


@contextmanager
def change(var):
    folder = var / "integrations"
    folder.mkdir(mode=0o700, exist_ok=True, parents=True)
    with exclusive(folder / "settings.lock"):
        state = settings(var)
        yield state
        write_json_atomic(folder / "state.json", state)
        (folder / "state.json").chmod(0o600)


def validate_channel(kind, address):
    if kind == "email":
        if not re.fullmatch(r"[^\s@<>;,]+@[^\s@<>;,]+\.[^\s@<>;,]+", address):
            raise FoundryError("请填写单个有效邮箱地址")
        return
    url = urlsplit(address)
    host, path = ROBOT.get(kind, ("", ""))
    if (kind not in ROBOT or url.scheme != "https" or url.netloc != host or url.fragment
            or (not url.path.startswith(path) if kind == "feishu" else url.path != path)
            or any(c.isspace() for c in address)):
        raise FoundryError("仅支持企业微信、钉钉和飞书官方 HTTPS 机器人地址")


def _send(channel, message):
    kind, address = channel["kind"], channel["address"]
    validate_channel(kind, address)
    root = os.environ.get("FOUNDRY_PUBLIC_URL", "").rstrip("/")
    if not root.startswith("https://"):
        raise FoundryError("外部通知需要配置 HTTPS 应用地址")
    text = message["text"] + " " + root + message["link"]
    if kind == "email":
        mail = EmailMessage()
        mail["From"], mail["To"], mail["Subject"] = os.environ["FOUNDRY_SMTP_FROM"], address, "财务分析通知"
        mail.set_content(text)
        with smtplib.SMTP_SSL(os.environ["FOUNDRY_SMTP_HOST"], timeout=8,
                              context=ssl.create_default_context()) as smtp:
            if os.environ.get("FOUNDRY_SMTP_USER"):
                smtp.login(os.environ["FOUNDRY_SMTP_USER"], os.environ["FOUNDRY_SMTP_PASSWORD"])
            smtp.send_message(mail)
        return
    url = urlsplit(address)
    payload = {"msgtype": "text", "text": {"content": text}}
    if kind == "feishu":
        payload = {"msg_type": "text", "content": {"text": text}}
    conn = http.client.HTTPSConnection(url.hostname, timeout=8)
    try:
        conn.request("POST", url.path + ("?" + url.query if url.query else ""),
                     json.dumps(payload, ensure_ascii=False).encode(), {"Content-Type": "application/json"})
        response = conn.getresponse()
        obj = json.loads(response.read(16384))
        if response.status != 200 or obj.get("errcode", obj.get("code")) != 0:
            raise FoundryError("推送服务未确认接收")
    finally:
        conn.close()


def visible(message, user):
    orgs = set(getattr(user, "organizations", ()))
    if message["recipient"] != user.id or (orgs and message.get("organization") not in orgs):
        return False
    if message.get("staff_only") and user.role not in ("manager", "analyst"):
        return False
    return user.role != "viewer" or message["kind"] in ("report_published", "dashboard_accepted", "alert")


def notify(var, kind, event_id, *, period, owner=None, figure=None, link=None, summary="", staff_only=False):
    queue = []
    with change(var) as state:
        key = hashlib.sha256(f"{kind}/{event_id}".encode()).hexdigest()
        if key in state["events"]:
            return
        state["events"].append(key)
        org = (figure or {}).get("organization")
        recipients = set(state["subscriptions"])
        if owner:
            recipients.add(owner)
        members = read_json(var / "members.json", {})
        for uid in sorted(recipients):
            sub = {**state["subscriptions"].get(uid, {}), **members.get(uid, {})}
            if sub.get("disabled"):
                continue
            if uid != owner and kind not in sub.get("events", []):
                continue
            if sub.get("organizations") and org not in sub["organizations"]:
                continue
            if sub.get("role") == "viewer" and kind not in ("report_published", "dashboard_accepted", "alert"):
                continue
            if staff_only and sub.get("role") not in ("manager", "analyst"):
                continue
            text = f"{period} {EVENTS[kind]}"
            if summary:
                text += " · " + " ".join(summary.split())[:260]
            if figure:
                text += f" {org or ''} {figure['metric']} {figure['value']} {figure['unit']}"
            item = dict(id=key, recipient=uid, kind=kind, text=text, organization=org, created_at=now_iso(), staff_only=staff_only,
                        link=link or (figure or {}).get("link") or "/?period=" + period, status="inbox")
            channel = state["channels"].get(uid)
            if (channel and channel.get("approved_by") and os.environ.get("FOUNDRY_DELIVERY_ENABLED") == "1"
                    and sub.get("external") and kind in sub.get("events", [])):
                item["status"] = "queued"
                queue.append((channel, item))
            state["deliveries"].append(item)
    for channel, item in queue:
        try:
            _send(channel, item)
            status = "sent"
        except (OSError, ValueError, KeyError, FoundryError, http.client.HTTPException, smtplib.SMTPException):
            status = "failed"
        with change(var) as state:
            for row in state["deliveries"]:
                if row["id"] == item["id"] and row["recipient"] == item["recipient"]:
                    row["status"] = status


def publish_event(user, task, event, record):
    """A failed delivery never replays an already committed accounting operation."""
    from foundry.alerts import evaluate
    from foundry.finance_basis import current_window
    try:
        window = current_window(task, require_latest=False)
        if not window:
            return
        if event == "dashboard_accepted":
            from foundry.dashboard_snapshot import accepted
            from foundry.analysis import AnalysisStore
            cards = [c for c in record.get("cards", []) if accepted(c)]
            if not cards:
                return
            if record.get("parent_id"):
                reader = AnalysisStore(task)
                old = reader._read(reader.root / "finance/dashboards" / (record["parent_id"] + ".json"))
                approved = {(c["id"], c["run_id"]) for c in old.get("cards", []) if accepted(c)}
                if all((c["id"], c["run_id"]) in approved for c in cards):
                    return
        if event in EVENTS:
            owner = (read_json(task.root / "owners.json", {}).get("import")
                     if event == "period_imported" else None)
            page = {"dashboard_accepted":"reports", "report_published":"reports/drafts"}.get(event,"home")
            query = {"version":window["version"]}
            summary = ""
            topic = task.meta().get("kind") == "topic" and not window.get("sample")
            if event=="report_published":
                query["report"] = record["id"]
                if topic:
                    query["topic"] = task.id
                count = len(set(record.get("fact_ids") or []))
                summary = f'{record["title"]} · {record["published_by"]} 签发 · {count} 项引用'
            elif event=="dashboard_accepted":
                summary = f"{len(cards)} 张已认可卡片"
            link = f'/w/{quote(user.workspace_id, safe="")}/p/{window["period"]}/{page}?{urlencode(query)}'
            notify(user.var, event, record["id"], period=window["period"], owner=owner,
                   link=link, summary=summary, staff_only=topic)
        if event in ("period_imported", "dashboard_accepted", "recomputed"):
            evaluate(user.var, window)
    except (FoundryError, OSError, KeyError, TypeError, ValueError):
        logging.getLogger(__name__).warning("通知事件未完成，类型 %s", event)


def advance_warnings(task, record):
    """Only confirmed, two-period signals reach subscribers. Never forward raw ledger rows."""
    from decimal import Decimal
    from foundry.finance_basis import current_window
    from foundry.sample_marker import is_sample

    result = record["result"]
    threshold = result.get("threshold_version")
    if not threshold or is_sample(task):
        return
    try:
        window = current_window(task) or {}
        month = record["as_of"][:7]
        period = window.get("period") or month
        for row in result.get("groups", []):
            if row.get("level") != "业态" or not row.get("warning") or row.get("month") != month:
                continue
            segment = row["segment"]
            query = {"period":period,"version":window.get("version",""),"advance":record["id"]}
            if task.meta().get("kind") == "topic":
                query["topic"] = task.id
            description = f"{segment} · {month} 连续两期越过复合预警线"
            if row.get("pdr") is not None:
                description += f' · 新增预收占比 {Decimal(str(row["pdr"])):.2%}'
            # Repeating a run over the same inputs must not page the team twice.
            identity = [task.id,window.get("id"),record["data_version"],threshold,month,segment]
            notify(task.store.var_root, "advance_warning", json.dumps(identity),
                   period=period, summary=description, link="/?"+urlencode(query), staff_only=True)
    except (FoundryError, OSError, KeyError, TypeError, ValueError, ArithmeticError):
        logging.getLogger(__name__).warning("预收预警未完成，已保存的计算无需重跑")
