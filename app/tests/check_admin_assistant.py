"""Exercise the production bundle with an isolated, loopback-only model and two granted roles."""
import os
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from cryptography.fernet import Fernet

from check_finance_navigation import built_asset
from check_web_bridge import expect, servers, sync_playwright
from check_web_models import click, endpoint


def check(browser, origin, url, secret, calls):
    context = browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN", reduced_motion="reduce")
    api = context.request
    session = api.get(origin + "/api/session", headers={"Authorization": "Bearer operator"}).json()
    headers = {"X-CSRF-Token": session["csrfToken"]}
    page = context.new_page()
    page.route("**/*", built_asset)
    errors = []
    page.on("pageerror", lambda error: errors.append(type(error).__name__))
    page.set_default_timeout(9000)

    def capture(name):
        area = page.locator("#assistant-panel")
        page.evaluate("document.fonts.ready")
        assert area.evaluate("(el) => el.scrollWidth <= el.clientWidth+1")
        if directory := os.environ.get("FOUNDRY_MODEL_SCREENSHOTS"):
            path = Path(directory)
            path.mkdir(parents=True, exist_ok=True)
            area.screenshot(path=path / (name + ".png"), animations="disabled")

    base = origin + "/api/admin/model-center"

    def save(action, **fields):
        previous = api.get(base).json()
        res = api.post(base, headers=headers, data={"revision": previous["revision"], "action": action, **fields})
        assert res.ok, res.status
        return res.json()

    try:
        page.goto(origin + "/w/office/admin")
        click(page, "助手")
        expect(page.get_by_role("heading", name="管理助手", exact=True)).to_be_visible()
        expect(page.get_by_text("尚未启用模型", exact=True)).to_be_visible()
        capture("empty")
        click(page, "成员与权限")
        expect(page.get_by_role("log")).to_contain_text("财务经理")
        assert not calls
        click(page, "关闭助手")
        data = save("saveProvider", provider=dict(label="测试服务商", type="openai_compatible", authMode="api_key",
                                                 baseUrl=url, apiKey=secret, enabled=True))
        pid = data["providers"][0]["id"]
        save("saveModel", providerId=pid, model=dict(modelId="analysis-demo", label="分析演示", enabled=True,
                                                   contextWindow=8192, supportsThinking=False))
        save("savePolicy", selected={"provider": pid, "model": "analysis-demo"}, policy={})
        click(page, "助手")
        expect(page.get_by_text("analysis-demo", exact=True)).to_be_visible()
        expect(page.get_by_text("已配置", exact=True)).to_be_visible()
        click(page, "测试连接")
        expect(page.get_by_text("连接正常", exact=True)).to_be_visible()
        assert not calls
        capture("ready")
        page.set_viewport_size({"width": 390, "height": 844})
        if not page.locator("#assistant-panel").count():
            click(page, "助手")
        expect(page.get_by_text("连接正常", exact=True)).to_be_visible()
        capture("compact")
        page.set_viewport_size({"width": 1440, "height": 900})
        if not page.locator("#assistant-panel").count():
            click(page, "助手")
        click(page, "数据治理检查")
        expect(page.get_by_role("log")).to_contain_text("治理")
        click(page, "新对话")
        question = page.get_by_role("textbox", name="向管理助手提问")
        question.fill("如何设置默认模型？")
        question.press("Enter")
        expect(page.get_by_role("log")).to_contain_text("analysis-demo")
        capture("reply")
        click(page, "模型补充说明")
        assert not calls
        click(page, "确认调用")
        expect(page.get_by_text("OK", exact=True)).to_be_visible()
        assert len(calls) == 1 and calls[0]["model"] == "analysis-demo"
        assert secret not in page.locator("body").inner_text()
        click(page, "切换为财务经理")
        page.wait_for_url(re.compile("/w/office/home"))
        click(page, "助手")
        expect(page.get_by_role("heading", name="财务助手", exact=True)).to_be_visible()
        expect(page.get_by_text("先选择分析资料", exact=True)).to_be_visible()
        assert api.get(origin + "/api/admin/assistant").status == 403
        assert api.get(origin + "/api/session").json()["user"]["role"] == "manager"
        assert not errors, errors
        print("Admin assistant, consent, diagnostics and role isolation passed")
    finally:
        context.close()


if __name__ == "__main__":
    roster = {"operator": dict(id="operator", role="admin", roles=["admin", "manager"], workspace="office")}
    calls = []
    secret = secrets.token_urlsafe(16)
    env = {"FOUNDRY_PROFILE_KEY": Fernet.generate_key().decode(), "FOUNDRY_ALLOWED_MODEL_HOSTS": "127.0.0.1"}
    with (TemporaryDirectory() as tmp, patch.dict(os.environ, env), endpoint(secret, calls) as url,
          servers(Path(tmp), roster) as origin, sync_playwright() as pw):
        chrome = pw.chromium.launch()
        try:
            check(chrome, origin, url, secret, calls)
        finally:
            chrome.close()
