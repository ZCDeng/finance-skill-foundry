"""Exercise the production bundle with the built-in property fixture. No external requests."""
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from cryptography.fernet import Fernet
from check_finance_navigation import built_asset, create_reference_task
from check_web_bridge import expect, servers, sync_playwright
from foundry.agent_server import providers


def check(origin, browser, role):
    ctx = browser.new_context(viewport={"width": 1440, "height": 960}, locale="zh-CN", reduced_motion="reduce")
    assert ctx.request.get(origin + "/api/session", headers={"Authorization": "Bearer " + role}).ok
    page = ctx.new_page()
    page.set_default_timeout(25000)
    events, failed, errors = [], [], []
    def route(r):
        path = urlsplit(r.request.url).path
        if not r.request.url.startswith(origin + "/") or path.endswith(("/agentSend", "/check", "/test", "/explain")):
            failed.append("unexpected request")
            return r.abort()
        return built_asset(r)
    def response(r):
        path = urlsplit(r.url).path
        if path == "/api/guidance/verify":
            data = r.request.post_data_json
            events.append((data["page"], data["kind"], bool(data.get("proof"))))
        if r.status == 422 and path.endswith("/aging") and "请先生成该统计日的账龄底表" in r.text():
            return
        if r.status >= 400:
            failed.append((path, r.status))
    page.route("**/*", route)
    page.on("response", response)
    page.on("pageerror", lambda err: errors.append(str(err)[:160]))
    bar = page.get_by_role("region", name="操作引导")
    def click(name):
        page.get_by_role("button", name=name, exact=True).click()
    def ready(label):
        expect(bar).to_contain_text(label, timeout=30000)
        expect(bar).to_contain_text("已定位", timeout=30000)
        assert page.locator(".wa-guided-focus:visible").count() == 1
    def shot(name):
        if path := os.environ.get("FOUNDRY_GUIDE_SCREENSHOTS"):
            folder = Path(path)
            folder.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=folder / (name + ".png"), animations="disabled")
    def search(text):
        click("带我核对")
        page.get_by_label("查找页面或业务记录").fill(text)
        click("查找")
    try:
        page.goto(origin + ("/w/example/admin" if role == "admin" else "/w/example/home?period=2026-08&version=0"))
        if role == "admin":
            click("助手")
            click("带我检查")
            ready("核对默认模型")
            shot("admin")
            click("下一步")
            ready("检查服务商")
            click("下一步")
            ready("检查调用策略")
            click("下一步")
            ready("查看本月用量")
            click("完成引导")
        elif role == "viewer":
            page.get_by_role("navigation", name="主菜单").wait_for()
            expect(page.get_by_role("button", name="带我核对")).to_have_count(0)
            assert not events
        else:
            page.get_by_text("关键数字", exact=True).first.wait_for(timeout=60000)
            click("指南")
            page.get_by_label("搜索指南", exact=True).fill("下月 副本")
            click("月结工具箱 › 滚动到下月")
            click("使用指南：滚动到下月")
            expect(page.locator(".wa-guide-topics > details[open]")).to_contain_text("I7")
            assert parse_qs(urlsplit(page.url).query) == {
                "period": ["2026-08"], "version": ["0"], "article": ["rollforward"],
            }
            shot("article")
            page.go_back()
            expect(page.get_by_role("button", name="使用指南：滚动到下月")).to_be_visible()
            page.goto(origin + "/w/example/home?period=2026-08&version=0")
            page.get_by_text("关键数字", exact=True).first.wait_for(timeout=60000)
            search("查看账单无对应房产")
            page.get_by_role("button", name="定位到这里").wait_for()
            shot("find")
            click("定位到这里")
            ready("账单无对应房产")
            expect(page.locator(".di-review")).to_contain_text("账单无对应房产")
            shot("located")
            click("返回起点")
            page.get_by_text("关键数字", exact=True).first.wait_for()
            search("带我学回款健康")
            click("开始引导")
            expect(bar).to_contain_text("等你操作")
            expect(bar.get_by_role("button", name="下一步")).to_have_count(0)
            page.locator("button[aria-expanded=false]").filter(has_text="账单无对应房产").first.click()
            ready("数据问题")
            click("下一步")
            ready("财务基数")
            click("下一步")
            ready("回款健康")
            click("下一步")
            expect(bar).to_contain_text("等你操作")
            click("与账面核对")
            prepare = page.get_by_role("button", name="生成示例账龄底表")
            prepare.or_(page.locator("[data-guide-reconciled]")).first.wait_for()
            if prepare.is_visible():
                expect(bar.get_by_role("button", name="下一步")).to_have_count(0)
                prepare.click()
            ready("应收账龄")
            click("下一步")
            ready("看板")
            click("完成引导")
            search("准备经营汇报")
            click("开始引导")
            for title in ["数据问题", "收缴偏差", "13 周现金", "预实差异"]:
                ready(title)
                click("下一步")
            ready("经营会汇报草稿")
            draft = page.locator("#meeting-draft")
            assert "87.92%" in draft.input_value() and "82.40%" in draft.input_value()
            shot("meeting")
            draft.fill("独立草稿")
            expect(draft).to_have_value("独立草稿")
            click("预填到文稿助手")
            expect(page.get_by_text("已预填到文稿助手，尚未发送。", exact=True)).to_be_visible(timeout=45000)
            assert "独立草稿" in page.locator("#assistant-panel textarea").first.input_value()
            click("关闭助手")
            click("退出引导")
        assert not failed and not errors
        assert all(events[i][:2] == events[i+1][:2] and not events[i][2] and events[i+1][2]
                   for i in range(0, len(events), 2))
        print(role, "verified", events[::2], flush=True)
    except Exception:
        print("phase", role, page.url, "events", events[-5:], "failed", failed, "errors", errors)
        print("screen", page.locator("body").inner_text()[-1050:])
        shot("error-" + role)
        raise
    finally:
        ctx.close()


if __name__ == "__main__":
    users = {r: dict(workspace="example", id=r, role=r) for r in ("admin", "manager", "viewer")}
    with TemporaryDirectory() as folder, patch.dict(os.environ, {"FOUNDRY_PROFILE_KEY": Fernet.generate_key().decode()}):
        store = Path(folder) / "workspaces/example/var"
        if seed := os.environ.get("FOUNDRY_GUIDE_SAMPLE"):
            shutil.copytree(Path(seed) / "workspaces/example/var", store)
        else:
            create_reference_task(store)
        providers.install(store, dict(providers=[dict(id="p", type="openai_compatible", label="示例服务",
            apiKey="synthetic", baseUrl="https://example.invalid/v1", authMode="api_key",
            models=[dict(modelId="demo-model", label="演示模型", contextWindow=8192)])],
            selected=dict(provider="p", model="demo-model")))
        with servers(Path(folder), users) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                for role in ("admin", "manager", "viewer"):
                    check(url, browser, role)
            finally:
                browser.close()
