import asyncio
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from check_finance_navigation import built_asset
from check_web_bridge import APP, agent, expect, servers, sync_playwright

ANSWER = "华东区域的收入变化主要来自服务费。\n请核对新增项目的起费日期。"
resume = Event()


async def stream(self, channel, ctx, seat, path, saved, data, steering):
    channel.emit({"type": "start"})
    channel.emit({"type": "user", "text": data["text"]})
    channel.emit({"type": "tool", "index": 0, "name": "读取收入明细"})
    channel.emit({"type": "result", "index": 0, "state": "success"})
    channel.emit({"type": "tool", "index": 1, "name": "核对预算差异"})
    channel.emit({"type": "thinking"})
    await asyncio.to_thread(resume.wait, 15)
    channel.emit({"type": "result", "index": 1, "state": "success"})
    channel.emit({"type": "delivery", "proof": {
        "schema_version": 1, "status": "verified", "channel": "tool/result", "final_response": ANSWER,
        "final_response_sha256": hashlib.sha256(ANSWER.encode()).hexdigest(),
        "bindings": {"task_id": channel.task_id, "session_id": channel.sid, "request_key": "test", "call_id": "call",
                     "draft_id": "draft", "draft_content_hash": "a" * 64, "receipt_id": "receipt",
                     "requirements_id": "scope", "completion_status": "complete"},
    }})
    channel.emit({"type": "end", "pending": 0})


def snapshot(locator, name):
    if folder := os.environ.get("FOUNDRY_AGENT_SCREENSHOTS"):
        locator.screenshot(path=Path(folder) / (name + ".png"))


def check(browser, origin, scheme, width):
    resume.clear()
    context = browser.new_context(viewport={"width": width, "height": 850}, color_scheme=scheme,
                                  reduced_motion="reduce" if scheme == "dark" else "no-preference",
                                  permissions=["clipboard-write", "clipboard-read"], locale="zh-CN")
    page = context.new_page()
    page.route("**/*", built_asset)
    page.set_default_timeout(15000)
    errors = []
    sends = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda req: sends.append(req.url) if req.url.endswith("/bridge/agentSend") else None)
    try:
        page.goto(origin)
        page.get_by_role("navigation", name="主菜单").wait_for()
        notice = page.get_by_role("button", name="通知")
        notice.click()
        expect(page.get_by_role("dialog", name="通知")).to_contain_text("暂无待办通知")
        page.keyboard.press("Escape")
        expect(page.get_by_role("dialog", name="通知")).not_to_be_visible()
        page.keyboard.press("Control+k")
        palette = page.get_by_role("dialog", name="快速搜索")
        search = palette.get_by_role("searchbox")
        search.fill("专题列表")
        expect(palette.get_by_role("menuitem")).to_have_count(1)
        expect(palette.get_by_role("menuitem")).to_contain_text("专题列表")
        snapshot(palette, scheme + "-commands")
        search.press("ArrowDown")
        search.press("Enter")
        expect(palette).not_to_be_visible()
        page.wait_for_url("**/topics")
        page.get_by_label("专题名称").fill("华东区域营收波动复核")
        page.get_by_role("button", name="新建专题").click()
        page.wait_for_url("**/topics/*")
        trigger = page.get_by_role("button", name="助手", exact=True)
        trigger.click()
        panel = page.get_by_label("助手面板")
        field = panel.get_by_label("消息", exact=True)
        start = panel.get_by_role("button", name="资料体检")
        start.wait_for()
        page.mouse.move(20, 20)
        snapshot(panel, scheme + "-empty")
        start.click()
        expect(field).not_to_have_value("")
        expect(field).to_be_focused()
        assert not sends
        draft = field.input_value()
        page.keyboard.press("Control+k")
        expect(palette).to_be_visible()
        page.keyboard.press("Escape")
        expect(palette).not_to_be_visible()
        expect(field).to_have_value(draft)
        field.fill("帮我核对华东区域本月的收入变化。")
        field.press("Enter")
        panel.get_by_label("正在思考").wait_for()
        details = panel.get_by_role("button", name="2 项工具 · 进行中")
        details.press("Enter")
        expect(panel.get_by_text("核对预算差异", exact=True)).to_be_visible()
        stop = panel.get_by_role("button", name="停止", exact=True)
        add = panel.get_by_role("button", name="补充", exact=True)
        assert abs(stop.bounding_box()["y"] - add.bounding_box()["y"]) < 2
        snapshot(panel, scheme + "-running")
        resume.set()
        panel.get_by_role("button", name="复制最终答复").click()
        expect(panel.get_by_text("已复制", exact=True)).to_be_visible()
        assert page.evaluate("navigator.clipboard.readText()") == ANSWER
        assert len(sends) == 1
        expect(panel.get_by_role("button", name="2 项工具 · 已完成")).to_have_attribute("aria-expanded", "true")
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        snapshot(panel, scheme + "-reply")
        panel.get_by_role("button", name="关闭助手").click()
        expect(trigger).to_be_focused()
        assert not errors, errors
        print(scheme, width, "OK", flush=True)
    finally:
        resume.set()
        context.close()


if __name__ == "__main__":
    if not (APP / "dist-vite/index.html").is_file():
        raise SystemExit("请先运行 npm --prefix app run build")
    profiles = {"providers": [{"id": "demo", "label": "本地", "models": [{"modelId": "test", "label": "测试模型"}]}]}
    with (TemporaryDirectory() as tmp, patch.object(agent.providers, "public", return_value=profiles),
          patch.object(agent.providers, "resolve", return_value={}), patch.object(agent.Chat, "stream", stream),
          servers(Path(tmp)) as url, sync_playwright() as pw):
        browser = pw.chromium.launch()
        try:
            check(browser, url, "light", 1440)
            check(browser, url, "dark", 1200)
        finally:
            browser.close()
