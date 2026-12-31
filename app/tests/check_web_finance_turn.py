"""Real UI/HTTP/SDK round trip for a selected bill scope. Only a loopback inference stub."""

from pathlib import Path
import json
import os
import re
import secrets
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet
from check_web_models import built_asset, endpoint, expect, servers, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from foundry.agent_server import providers  # noqa: E402
from test_collection_evidence import GAP, _approve, add_monthly, rows  # noqa: E402
from test_data_governance import upload_calendar  # noqa: E402
from test_period_quality import pack  # noqa: E402
from test_period_view import create_workspace, ok, statement  # noqa: E402


def seed(root):
    users, tasks = workspace = create_workspace(root, "office")
    window, service, _ = statement(workspace, 100)
    rows(service.task, root)
    _approve(users, window)
    add_monthly(service.task, root)
    route = f"/api/tasks/{service.task.id}/collection/gap"
    result = ok(users["manager"].post(route, json=GAP))
    assert len(result["result"]["details"]) == 2
    members, _ = create_workspace(root, "review")
    upload_calendar(members["analyst"], pack(root), first=True)
    return window, workspace, result


def shot(page, name):
    if directory := os.environ.get("FOUNDRY_TURN_SCREENSHOTS"):
        folder = Path(directory)
        folder.mkdir(exist_ok=True, parents=True)
        page.mouse.move(5, 5)
        page.evaluate("document.fonts.ready")
        page.screenshot(path=folder / f"{name}.png", animations="disabled")


def check(origin, browser, seeded, calls):
    window, workspace, result = seeded
    errors = []
    sent = []

    def login(ws, page_path, width=1440):
        ctx = browser.new_context(
            viewport={"width": width, "height": 860},
            locale="zh-CN",
            reduced_motion="reduce",
            color_scheme="light" if ws == "office" else "dark",
        )
        assert ctx.request.get(origin + "/api/session", headers={"Authorization": "Bearer " + ws}).ok
        p = ctx.new_page()
        p.route("**/*", built_asset)
        p.set_default_timeout(16000)
        p.on("pageerror", lambda err: errors.append(type(err).__name__))
        p.on(
            "request",
            lambda req: sent.append(req.post_data_json) if req.url.endswith("/agentSend") else None,
        )
        p.goto(origin + "/w/" + ws + "/" + page_path)
        return p

    page = login("office", "p/2026-08/ops/gap?version=1")
    try:
        panel = page.get_by_label("助手面板")
        row = page.get_by_role("row").filter(has_text="乙").filter(has_text="45").last
        row.get_by_role("button", name="解释偏差", exact=True).click()
        attached = panel.get_by_role("group", name="本轮资料")
        expect(attached).to_contain_text("乙", timeout=16000)
        field = panel.get_by_label("消息", exact=True)
        expect(field).not_to_have_value("")
        assert not calls and not sent
        shot(page, "gap")
        field.press("Enter")
        panel.get_by_text("模型调用已验证").first.wait_for(timeout=30000)
        assert len(sent) == len(calls) == 1
        request = sent[0]["args"][1]["context"]
        assert request["periodResultId"] == window["id"] and request["fingerprint"]
        ref = request["refs"][0]
        assert ref["runId"] == result["id"] and ref["part"] == "difference"
        assert result["result"]["details"][ref["index"]]["project"] == "乙"
        system = json.dumps(calls[0]["messages"][0], ensure_ascii=False)
        assert "乙" in system and "-45" in system and "收缴归因" in system
        assert (
            "receipt.csv" not in system
            and "receivable.csv" not in system
            and request["fingerprint"] not in system
        )
        names = {tool["function"]["name"] for tool in calls[0]["tools"]}
        assert {"collection_variance_run", "prepayment_run", "switch_tool_group", "skill"} <= names
        assert "finance_basis_confirm" not in names
        print("PASS selected gap, authoritative system evidence, tools", len(names), flush=True)
        panel.get_by_role("button", name="关闭助手").click()
        row.get_by_role("button", name="解释偏差", exact=True).click()
        expect(attached).to_contain_text("乙")
        field.fill("这条差异的口径是否有变化？")
        second, _, _ = statement(workspace, 120)
        assert second["task_id"] == window["task_id"]
        # Replay an accepted envelope against a changed source with the real browser session.
        session = page.request.get(origin + "/api/session").json()
        args = sent[0]["args"]
        rejected = page.request.post(
            origin + "/api/bridge/agentSend",
            headers={"X-CSRF-Token": session["csrfToken"]},
            data={"args": [args[0], dict(args[1], requestId="after-reimport")]},
        )
        assert rejected.status == 409 and len(calls) == 1
        print("PASS stale turn rejected before inference", flush=True)
        _approve(workspace[0], second)
        page.goto(origin + "/w/office/p/2026-08/fin/basis?version=2")
        page.get_by_role("combobox", name="对照版本").select_option(window["id"])
        comparison = page.get_by_role("table", name="基数差额")
        expect(comparison).to_contain_text("20 元", timeout=15000)
        shot(page, "comparison")
        page.get_by_role("button", name="核对版本差额").click()
        expect(panel.get_by_role("group", name="本轮资料")).to_contain_text("v1 → v2")
        assert len(calls) == len(sent) == 1
        print("PASS explicit comparison, no automatic send", flush=True)
        page.goto(origin + "/w/office/p/2026-08/fin/custom?version=2")
        page.get_by_text("新建自定义分析", exact=True).click()
        page.get_by_label("分析问题", exact=True).fill("核对实际金额")
        page.get_by_label("分析代码", exact=True).fill("select actual from data1")
        page.get_by_text(re.compile(r"^data1 ·")).first.click()
        page.get_by_role("button", name="请助手起草").click()
        expect(panel.get_by_label("消息", exact=True)).to_have_value(re.compile("核对实际金额"))
        expect(panel.get_by_label("消息", exact=True)).to_have_value(re.compile("select actual from data1"))
        expect(panel.get_by_role("button", name=re.compile("移除引用"))).to_have_count(1)
        shot(page, "custom")
        assert len(calls) == len(sent) == 1
        print("PASS editable code, question and explicit dataset selection", flush=True)
        page.context.close()
        page = login("review", "data/issues?period=2026-08&version=1", 1180)
        page.get_by_text("整改跟踪", exact=True).first.click()
        page.get_by_role("button", name=re.compile("无效日期")).first.click()
        page.get_by_role("button", name="核对整改组", exact=True).click()
        panel = page.get_by_label("助手面板")
        expect(panel.get_by_role("group", name="本轮资料")).to_contain_text("无效日期", timeout=16000)
        expect(panel.get_by_text(re.compile("暂无可用模型"))).to_be_visible()
        assert len(calls) == 1 and len(sent) == 1
        shot(page, "governance")
        print("PASS governance read without model and no implicit send", flush=True)
        assert not errors, errors
    except Exception:
        print("UI state", page.locator("body").inner_text()[-520:], errors, flush=True)
        shot(page, "failure")
        raise
    finally:
        page.context.close()


if __name__ == "__main__":
    key = secrets.token_urlsafe(24)
    calls = []
    roster = {ws: dict(id="analyst", workspace=ws, role="analyst") for ws in ["office", "review"]}
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("FOUNDRY_") or k == "FOUNDRY_TURN_SCREENSHOTS"
    }
    env.update(
        FOUNDRY_PROFILE_KEY=Fernet.generate_key().decode(), FOUNDRY_ALLOWED_MODEL_HOSTS="127.0.0.1"
    )
    with (
        TemporaryDirectory() as tmp,
        patch.dict(os.environ, env, clear=True),
        endpoint(key, calls) as url,
    ):
        root = Path(tmp)
        fixture = seed(root)
        providers.install(
            root / "workspaces/office/var",
            {
                "selected": {"provider": "loop", "model": "test"},
                "providers": [
                    {
                        "type": "openai_compatible",
                        "id": "loop",
                        "label": "隔离测试",
                        "authMode": "api_key",
                        "baseUrl": url,
                        "apiKey": key,
                        "models": [{"modelId": "test", "label": "财务测试", "contextWindow": 65536}],
                    }
                ],
            },
        )
        with servers(root, roster) as origin, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                check(origin, browser, fixture, calls)
            finally:
                browser.close()
