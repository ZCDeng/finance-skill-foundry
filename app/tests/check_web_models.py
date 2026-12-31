"""Exercise the bundled model centre with isolated workspaces and a loopback inference endpoint."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from cryptography.fernet import Fernet

from check_finance_navigation import built_asset
from check_web_bridge import expect, servers, sync_playwright


@contextmanager
def endpoint(secret, calls):
    class Stub(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/v1/models":
                return self.send_error(404)
            if not self.authorized():
                return
            self.reply({"data": [{"id": "analysis-demo"}, {"id": "draft-demo"}]})

        def authorized(self):
            if self.headers.get("authorization") != "Bearer " + secret:
                self.send_error(401)
                return False
            return True

        def do_POST(self):
            if self.path != "/v1/chat/completions":
                return self.send_error(404)
            if not self.authorized():
                return
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            calls.append(body)
            model = body["model"]
            usage = {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100}
            result = {"id": "isolated-check", "model": model, "created": 1760000000}
            if not body["stream"]:
                choice = {"message": {"role": "assistant", "content": "OK"}, "index": 0, "finish_reason": "stop"}
                return self.reply({**result, "object": "chat.completion", "choices": [choice], "usage": usage})
            result["object"] = "chat.completion.chunk"
            data = [{**result, "choices": [{"index": 0, "delta": {"role": "assistant", "content": "模型调用已验证"},
                                           "finish_reason": None}]},
                    {**result, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
                    {**result, "choices": [], "usage": usage}]
            self.reply("".join("data: " + json.dumps(item) + "\n\n" for item in data) + "data: [DONE]\n\n",
                       "text/event-stream")

        def reply(self, value, mime="application/json"):
            data = (value if isinstance(value, str) else json.dumps(value)).encode()
            self.send_response(200)
            self.send_header("content-type", mime)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Stub) as http:
        t = Thread(target=http.serve_forever, daemon=True)
        t.start()
        try:
            yield "http://127.0.0.1:" + str(http.server_port) + "/v1"
        finally:
            http.shutdown()
            t.join()


def click(page, name):
    page.get_by_role("button", name=name, exact=isinstance(name, str)).click()


def capture(page, name):
    assert page.evaluate("""[document.documentElement,...document.querySelectorAll('.wa-page,.mc-center')]
        .every(el => el.scrollWidth <= el.clientWidth + 1)"""), name
    if directory := os.environ.get("FOUNDRY_MODEL_SCREENSHOTS"):
        folder = Path(directory)
        folder.mkdir(exist_ok=True, parents=True)
        page.evaluate("document.fonts.ready")
        page.screenshot(path=folder / (name + ".png"), animations="disabled",
                        mask=[page.locator('input[type="password"]')])


def check(origin, browser, url, secret, calls):
    errors = []

    def login(role, path, *, dark=False):
        context = browser.new_context(viewport={"width": 1440, "height": 900},
                                      color_scheme="dark" if dark else "light", locale="zh-CN",
                                      reduced_motion="reduce")
        auth = context.request.get(origin + "/api/session", headers={"Authorization": "Bearer " + role})
        assert auth.ok and auth.json()["user"]["role"] == role
        page = context.new_page()
        page.set_default_timeout(16000)
        page.route("**/*", built_asset)
        page.on("pageerror", lambda err: errors.append(type(err).__name__))
        page.on("response", lambda r: errors.append((r.status, r.url)) if r.status >= 400 else None)
        page.goto(origin + path)
        return page

    base = "/w/office/admin/models"
    admin = login("admin", base)
    try:
        add = admin.get_by_role("button", name="新增服务商")
        add.wait_for()
        capture(admin, "providers-empty")
        add.click()
        admin.get_by_label("服务类型").select_option("openai_compatible")
        admin.get_by_label("服务商名称").fill("企业推理网关")
        admin.get_by_label("接口地址").fill(url)
        capture(admin, "provider-editor")
        admin.locator('input[name="apiKey"]').fill(secret)
        click(admin, "保存服务商")
        click(admin, "测试连接")
        admin.get_by_text(re.compile("连接成功")).wait_for()
        capture(admin, "provider-ready")
        click(admin, re.compile("模型目录 · 0"))
        admin.wait_for_url("**/admin/models/catalogue")
        click(admin, "发现模型")
        click(admin, "添加 analysis-demo")
        for i, title in enumerate(("财务分析示例", "文稿示例")):
            if i:
                click(admin, "手动添加")
                admin.get_by_label("模型 ID", exact=True).fill("draft-demo")
            admin.get_by_label("显示名称").fill(title)
            admin.locator('input[name="contextWindow"]').fill("65536")
            admin.locator('input[name="inputPrice"]').fill("2")
            admin.locator('input[name="outputPrice"]').fill("6")
            admin.get_by_label("能力标签").fill("文本，工具调用")
            if not i:
                admin.locator('select[name="effort"]').select_option("medium")
                capture(admin, "model-editor")
            click(admin, "保存模型")
            admin.get_by_role("heading", name=title).wait_for()
        capture(admin, "models")
        click(admin.get_by_role("article", name="财务分析示例"), "调用测试")
        assert not calls
        click(admin, "确认调用")
        admin.get_by_text(re.compile("调用成功")).wait_for()
        assert len(calls) == 1 and calls[0]["reasoning_effort"] == "medium" and len(calls[0]["messages"]) == 1
        click(admin, "调用策略")
        for key, index in (("selected", 2), ("analysis", 1), ("draft", 2)):
            admin.locator(f'select[name="{key}"]').select_option(index=index)
        admin.locator('input[name="monthlyTokenLimit"]').fill("10000")
        admin.locator('input[name="monthlyCostLimit"]').fill("20")
        click(admin, "保存策略")
        admin.get_by_text("调用策略已保存").wait_for()
        admin.reload()
        expect(admin.locator('select[name="analysis"]')).to_have_value(re.compile("analysis-demo"))
        capture(admin, "policy")
        assert secret not in admin.evaluate("JSON.stringify([localStorage,sessionStorage])")
        assert secret not in admin.request.get(origin + "/api/admin/model-center").text()
        print("PASS provider, discovery, manual addition, bounded test and persisted policy", flush=True)

        analyst = login("analyst", "/w/office/topics", dark=True)
        analyst.get_by_label("专题名称").fill("隔离预算复核")
        click(analyst, "新建专题")
        analyst.wait_for_url("**/topics/*")
        click(analyst, "助手")
        picker = analyst.get_by_label("对话模型", exact=True)
        expect(picker.locator("option:checked")).to_contain_text("财务分析示例", timeout=16000)
        field = analyst.get_by_label("消息", exact=True)
        field.fill("核实工作空间模型策略")
        field.press("Enter")
        analyst.get_by_text("模型调用已验证").first.wait_for(timeout=30000)
        assert len(calls) == 2 and calls[1]["stream"] and calls[1]["model"] == "analysis-demo"
        click(analyst, "模型设置")
        analyst.wait_for_url("**/me/models*")
        analyst.get_by_text("文稿示例", exact=True).wait_for()
        assert not analyst.get_by_role("button", name="管理模型服务").count()
        analyst.get_by_role("button", name="检测连接").first.click()
        analyst.get_by_text(re.compile("连接成功")).wait_for()
        assert len(calls) == 2
        capture(analyst, "analyst")
        analyst.context.close()
        click(admin, "使用情况")
        table = admin.get_by_role("table", name="近期调用")
        expect(table).to_contain_text("财务分析", timeout=10000)
        expect(table).to_contain_text("调用测试")
        capture(admin, "usage")
        totals = admin.request.get(origin + "/api/admin/model-center/usage").json()["totals"]
        assert totals["calls"] == 2 and not totals["failures"] and totals["inputTokens"] == 160, totals
        assert totals["outputTokens"] == 40 and abs(totals["cost"] - .00056) < 1e-10, totals
        admin.emulate_media(color_scheme="dark")
        admin.set_viewport_size({"width": 1100, "height": 700})
        capture(admin, "usage-compact")
        click(admin, "模型目录")
        admin.get_by_role("heading", name="财务分析示例").wait_for()
        capture(admin, "models-compact")
        click(admin, "服务商管理")
        admin.get_by_role("button", name="测试连接").wait_for()
        capture(admin, "providers-compact")
        print("PASS SDK, streaming assistant and metered usage", flush=True)
        for role in ("manager", "analyst", "viewer"):
            page = login(role, base)
            page.get_by_text("没有访问权限").wait_for()
            page.goto(origin + "/me")
            page.get_by_role("heading", name="通用").wait_for()
            if role == "viewer":
                assert not page.get_by_text("模型与推理服务").count()
            else:
                page.get_by_text("财务分析示例", exact=True).wait_for()
            page.context.close()
        assert not errors, errors
        print("PASS manager, analyst, viewer permissions")
    except Exception:
        print("diagnostics", errors, admin.url, admin.locator('[role="alert"]').all_text_contents())
        raise
    finally:
        admin.context.close()


if __name__ == "__main__":
    roster = {name: dict(id=name, role=name, workspace="office") for name in ("admin", "manager", "analyst", "viewer")}
    calls = []
    secret = secrets.token_urlsafe(16)
    env = {"FOUNDRY_PROFILE_KEY": Fernet.generate_key().decode(), "FOUNDRY_ALLOWED_MODEL_HOSTS": "127.0.0.1"}
    with (TemporaryDirectory() as tmp, patch.dict(os.environ, env), endpoint(secret, calls) as url,
          servers(Path(tmp), roster) as origin, sync_playwright() as pw):
        chrome = pw.chromium.launch()
        try:
            check(origin, chrome, url, secret, calls)
        finally:
            chrome.close()
