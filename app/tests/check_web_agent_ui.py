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
    answer = ANSWER if data["text"] != "展开逐项说明" else "\n".join(
        f"第 {index} 项　核对合同、收入确认月份与对应台账记录。" for index in range(1, 51))
    channel.emit({"type": "start"})
    channel.emit({"type": "user", "text": data["text"]})
    channel.emit({"type": "tool", "index": 0, "name": "finance_source_list"})
    channel.emit({"type": "result", "index": 0, "state": "success"})
    channel.emit({"type": "tool", "index": 1, "name": "核对预算差异"})
    channel.emit({"type": "thinking"})
    await asyncio.to_thread(resume.wait, 15)
    channel.emit({"type": "result", "index": 1, "state": "success", "cards": [
        {"kind": "bridge", "title": "利润差异", "unit": "万元", "steps": [
            {"label": "预算", "kind": "total", "value": 45, "text": "45"},
            {"label": "收入", "kind": "delta", "value": 7, "text": "7"},
            {"label": "实际", "kind": "total", "value": 52, "text": "52"},
        ]}
    ] if data["text"] != "展开逐项说明" else []})
    channel.emit({"type": "delivery", "proof": {
        "schema_version": 1, "status": "verified", "channel": "tool/result", "final_response": answer,
        "final_response_sha256": hashlib.sha256(answer.encode()).hexdigest(),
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
        if scheme == "light":
            page.get_by_role("button", name="助手", exact=True).click()
            blank = page.get_by_label("助手面板")
            expect(blank.get_by_text("先选择分析资料")).to_be_visible()
            snapshot(blank, scheme + "-start")
            blank.get_by_role("button", name="关闭助手").click()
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
        assert panel.locator(".fa-chat-empty").evaluate("el => el.scrollHeight <= el.clientHeight + 1")
        snapshot(panel, scheme + "-empty")
        panel.get_by_role("button", name="利润为什么没达预算").focus()
        expect(panel.locator(".fa-stack-layer[data-active=true]")).to_have_count(1)
        start.click()
        expect(field).not_to_have_value("")
        expect(field).to_be_focused()
        assert not sends
        draft = field.input_value()
        panel.get_by_role("button", name="展开专注视图").click()
        expect(field).to_have_value(draft)
        expect(page.locator(".wa-page")).to_be_hidden()
        nav = panel.get_by_role("navigation", name="当前任务的对话")
        nav.wait_for()
        panel.get_by_role("button", name="新建对话").click()
        panel.get_by_label("对话名称", exact=True).fill("经营预算复核")
        panel.get_by_role("button", name="创建私密对话").click()
        expect(field).to_have_value("")
        expect(nav.get_by_text("经营预算复核")).to_be_visible()
        field.fill("预算草稿")
        panel.get_by_role("button", name="关闭助手").click()
        trigger.click()
        expect(field).to_have_value("预算草稿")
        panel.get_by_role("button", name="展开专注视图").click()
        search_threads = nav.get_by_role("searchbox")
        search_threads.fill("不存在的对话")
        expect(nav.get_by_text("没有匹配的对话")).to_be_visible()
        search_threads.fill("我的对话")
        nav.get_by_role("button").click()
        expect(field).to_have_value(draft)
        search_threads.fill("")
        page.mouse.move(20, 20)
        assert panel.locator(".fa-chat-empty").evaluate("el => el.scrollHeight <= el.clientHeight + 1")
        snapshot(panel, scheme + "-focus")
        field.press("Escape")
        expect(page.locator(".wa-page")).to_be_visible()
        expect(field).to_have_value(draft)
        field.fill("保留的草稿")
        start.click()
        expect(field).to_have_value("保留的草稿\n" + draft)
        assert not sends
        field.fill(draft)
        page.keyboard.press("Control+k")
        expect(palette).to_be_visible()
        page.keyboard.press("Escape")
        expect(palette).not_to_be_visible()
        expect(field).to_have_value(draft)
        field.fill("")
        panel.get_by_role("button", name="快捷指令", exact=True).click()
        commands = page.get_by_role("dialog", name="快捷指令")
        query = commands.get_by_role("searchbox")
        query.fill("资料体检")
        query.press("Enter")
        expect(commands).to_be_hidden()
        expect(field).to_have_value(draft)
        expect(field).to_be_focused()
        assert not sends
        field.fill("帮我核对华东区域本月的收入变化。")
        field.press("Enter")
        panel.get_by_label("正在思考").wait_for()
        details = panel.get_by_role("button", name="2 项工具 · 进行中")
        details.press("Enter")
        expect(panel.get_by_text("核对预算差异", exact=True)).to_be_visible()
        stop = panel.get_by_role("button", name="停止", exact=True)
        add = panel.get_by_role("button", name="补充", exact=True)
        assert abs(stop.bounding_box()["y"] - add.bounding_box()["y"]) < 2
        panel.evaluate("""node => Promise.all(node.getAnimations({subtree:true})
            .filter(a=>a.effect.getTiming().iterations !== Infinity).map(a=>a.finished.catch(()=>{})))""")
        expect(panel.get_by_text("1/2", exact=True)).to_be_visible()
        expect(panel.get_by_text("查看财务资料", exact=True)).to_be_visible()
        snapshot(panel, scheme + "-running")
        resume.set()
        panel.get_by_role("button", name="复制最终答复").click()
        expect(panel.get_by_text("已复制", exact=True)).to_be_visible()
        assert page.evaluate("navigator.clipboard.readText()") == ANSWER
        assert len(sends) == 1
        expect(panel.get_by_role("button", name="2 项工具 · 已完成")).to_have_attribute("aria-expanded", "true")
        assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
        expect(panel.get_by_role("region", name="利润差异")).to_be_visible()
        panel.get_by_role("button", name="展开专注视图").click()
        expect(panel.get_by_role("button", name="2 项工具 · 已完成")).to_have_attribute("aria-expanded", "true")
        page.mouse.move(20, 20)
        snapshot(panel, scheme + "-analysis")
        panel.get_by_text("查看图表数值 · 3 项").click()
        values = panel.locator(".fa-result-values dl")
        expect(values).to_be_visible()
        assert values.locator("dd").all_text_contents() == ["45", "7", "52"]
        panel.get_by_text("查看图表数值 · 3 项").click()
        panel.get_by_role("button", name="收起专注视图").click()
        panel.get_by_role("button", name="原文已核验").click()
        expect(panel.get_by_text("答复与本次对话", exact=False)).to_be_visible()
        snapshot(panel, scheme + "-reply")
        field.fill("展开逐项说明")
        field.press("Enter")
        answers = panel.get_by_label("已保存的最终答复")
        expect(answers).to_have_count(2)
        log = panel.get_by_role("log")
        log.evaluate("node=>node.scrollTop=0")
        latest = panel.get_by_role("button",name="回到最新消息")
        latest.click()
        expect(latest).to_be_hidden()
        assert log.evaluate("node=>node.scrollHeight-node.clientHeight-node.scrollTop<2")
        assert len(sends) == 2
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
