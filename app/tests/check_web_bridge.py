"""Run from the repo root with python app/tests/check_web_bridge.py and the web extra.

Exercise the browser and real HTTP routes against an isolated store. Only the
model profile and inference are simulated. No provider or real user data is used.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch
import urllib.request
import zipfile
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
import uvicorn

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP.parent))

from foundry.web.app import create_app  # noqa: E402 - use this checkout
from foundry.web.routes import agent  # noqa: E402 - use this checkout


@contextmanager
def servers(root, accounts=None):
    app = create_app(root, local=True, accounts=accounts or {})
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
    server = uvicorn.Server(config)
    with config.bind_socket() as sock, socket.socket() as free:
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
        free.close()
        target = f"http://127.0.0.1:{sock.getsockname()[1]}"
        origin = f"http://127.0.0.1:{port}"
        vite = subprocess.Popen(
            [APP / "node_modules/.bin/vite", "--host", "127.0.0.1", "--port", str(port), "--strictPort"],
            cwd=APP, env={**os.environ, "FAF_API_TARGET": target},
        )
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    with urllib.request.urlopen(origin + "/api/health", timeout=2) as health:
                        assert health.status == 200
                    break
                except OSError:
                    if vite.poll() is not None or time.monotonic() > deadline:
                        raise
                    time.sleep(0.1)
            yield origin
        finally:
            vite.terminate()
            vite.wait(timeout=15)
            server.should_exit = True
            thread.join(timeout=15)


async def stream(self, channel, ctx, seat, path, saved, data, steering):
    channel.emit({"type": "start"})
    channel.emit({"type": "user", "text": data["text"]})
    channel.emit({"type": "text", "text": "本次会话的测试回复"})
    channel.emit({"type": "end", "pending": 0})


def exercise(origin, browser):
    page = browser.new_page(viewport={"width": 390, "height": 780})
    page.set_default_timeout(60000)
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.on("response", lambda res: failures.append((res.status, res.url)) if res.status >= 400 else None)
    page.goto(origin + "/tests/fixtures/web-bridge.html", timeout=120000)
    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    select = page.get_by_label("切换对话")
    try:
        expect(select).to_be_visible(timeout=90000)
        original = select.input_value()
        with page.expect_file_chooser() as picked:
            button("上传资料").click()
        picked.value.set_files({"name": "收入.csv", "mimeType": "text/csv",
                                "buffer": "地区,收入\n华东,100\n".encode()})
        expect(page.locator("output")).to_have_text("收入.csv", timeout=30000)
        with tempfile.TemporaryDirectory() as upload_dir:
            large = Path(upload_dir) / "明细.csv"
            large.write_text("region,revenue\n" + ("x" * 1024 + ",100\n") * 10240)
            with page.expect_file_chooser() as picked:
                button("上传资料").click()
            with page.expect_response(lambda r: "/api/blobs/transfer?" in r.url and r.request.method == "PUT") as put:
                picked.value.set_files(large)
            assert put.value.status == 200
            expect(page.locator("output")).to_have_text("明细.csv", timeout=60000)
        with page.expect_download() as started:
            button("下载模板").click()
        download = started.value
        assert "/api/blobs/transfer?" in download.url
        with zipfile.ZipFile(download.path()) as archive:
            assert archive.testzip() is None and archive.namelist()
        button("新建对话").click()
        expect(page.get_by_label("与团队共享")).not_to_be_checked()
        page.get_by_label("对话名称").fill("月结复核")
        page.get_by_text("与团队共享", exact=True).click()
        expect(page.get_by_role("checkbox", name="与团队共享")).to_be_checked()
        button("创建共享对话").click()
        expect(select).not_to_have_value(original, timeout=30000)
        selected = select.input_value()
        expect(select.locator("option:checked")).to_contain_text("团队共享")
        page.get_by_label("消息", exact=True).fill("本月收入")
        with page.expect_request("**/bridge/agentSend") as sent:
            button("发送").click()
        target, payload = sent.value.post_data_json["args"]
        assert target == selected and payload["requestId"] and payload["model_profile_id"] == "example"
        expect(page.get_by_text("本次会话的测试回复")).to_be_visible(timeout=30000)
        if os.environ.get("FAF_TEST_SCREENSHOT"):
            page.screenshot(path=os.environ["FAF_TEST_SCREENSHOT"])
        assert page.locator(".fa-chat-threads").evaluate("(el) => el.scrollWidth <= el.clientWidth")
        select.select_option(original)
        expect(page.get_by_text("本次会话的测试回复")).to_have_count(0)
        button("汇报模式").click()
        page.wait_for_function("!!document.fullscreenElement")
        button("退出汇报").click()
        page.wait_for_function("!document.fullscreenElement")
        assert not failures, failures
    except Exception:
        print(failures, page.locator("body").inner_text()[:500])
        raise
    finally:
        page.close()


def exercise_login(origin, browser, credential):
    page = browser.new_page(viewport={"width": 1280, "height": 840})
    page.set_default_timeout(60000)
    try:
        page.goto(origin, timeout=120000)
        login = page.get_by_role("button", name="登录", exact=True)
        field = page.get_by_label("成员凭证")
        expect(field).to_be_visible(timeout=60000)
        expect(page.get_by_role("link", name="使用组织账号登录")).to_have_attribute("href", "/api/auth/login")
        if os.environ.get("FAF_LOGIN_SCREENSHOT"):
            page.screenshot(path=os.environ["FAF_LOGIN_SCREENSHOT"])
        field.fill("wrong")
        login.click()
        expect(page.get_by_role("alert")).to_have_text("成员凭证无效，请重试。", timeout=30000)
        expect(field).to_have_value("")
        field.fill(credential)
        login.click()
        expect(page.get_by_role("heading", name="还没有月结结果")).to_be_visible(timeout=60000)
        assert credential not in page.url
        assert not page.evaluate("(key) => JSON.stringify([localStorage, sessionStorage]).includes(key)", credential)
        page.reload()
        expect(page.get_by_role("heading", name="还没有月结结果")).to_be_visible(timeout=60000)
    except Exception:
        print(page.locator("body").inner_text()[:500])
        raise
    finally:
        page.close()


def seed_scoped(directory):
    from foundry.finance_service import FinanceStore
    from foundry.period_result import PeriodResultStore
    from foundry.certified import figures
    root = directory / "workspaces" / "restricted" / "var"
    root.mkdir(parents=True)
    store = PeriodResultStore(root)
    path = root / "pnl.csv"
    for value in ("17", "23"):
        path.write_text("revenue,organization\n" + value + ",上海\n99,北京\n")
        window = store.import_result([path], period="2026-08", as_of="2026-08-31", currency="CNY", unit="元",
                                     close_status="external_closed", source_system="测试", imported_by="manager")
        service = FinanceStore(store.tasks.get(window["task_id"]), actor="manager")
        revision = service.analysis.save_analysis(dict(bindings={"f": window["snapshot_ids"][0]}, question="收入",
                                                      sql="select * from f"))
        run = service.analysis.run_analysis(revision["id"])
        parent = service.dashboard_read({})["dashboard"]
        service.dashboard_save({"parent_id": parent["id"] if parent else None, "cards": [
            dict(kind="figure", title="收入", run_id=run["id"], state="accepted", accepted_by="经理",
                 select={"match": {"organization": org}, "column": "revenue"}) for org in ("上海", "北京")
        ]})
    rows = figures(root, "2026-08", 2)
    assert len(rows) == 2
    return next(row["source_id"] for row in rows if row["organization"] == "北京")


def exercise_scoped(origin, browser, denied_source):
    page = browser.new_page(viewport={"width": 1080, "height": 720})
    requested = set()
    page.on("request", lambda r: requested.add(urlsplit(r.url).path) if "/api/" in r.url else None)
    try:
        page.goto(origin)
        page.get_by_label("成员凭证").fill("scoped-test-only")
        page.get_by_role("button", name="登录", exact=True).click()
        table = page.get_by_role("table")
        expect(table).to_contain_text("上海", timeout=30000)
        expect(table).to_contain_text("23")
        expect(table).not_to_contain_text("北京")
        expect(table).to_contain_text("已认可看板")
        page.get_by_role("button", name="已认可看板", exact=True).click()
        expect(page.locator(".scoped-board")).to_contain_text("23")
        expect(page.locator(".scoped-board")).not_to_contain_text("北京")
        page.get_by_role("button", name="可信数字", exact=True).click()
        assistant = page.get_by_role("region", name="查数助手")
        lookup = assistant.get_by_label("查询可信数字")
        lookup.fill("北京的收入是多少？")
        lookup.press("Enter")
        expect(assistant.get_by_role("status")).to_contain_text("没有匹配")
        lookup.fill("上海的收入是多少？")
        lookup.press("Enter")
        expect(assistant.get_by_role("status")).to_contain_text("23 元")
        if os.environ.get("FAF_SCOPED_SCREENSHOT"):
            page.screenshot(path=os.environ["FAF_SCOPED_SCREENSHOT"])
        with page.expect_download() as started:
            page.get_by_role("button", name="导出 CSV").click()
        csv = started.value.path().read_text(encoding="utf-8-sig")
        assert "上海" in csv and "北京" not in csv and "run_id" not in csv
        with page.expect_response("**/figures?*source_id=*") as figure:
            table.get_by_role("button", name="收入").click()
        assert figure.value.status == 200 and "source" not in figure.value.json()["figures"][0]
        expect(page.get_by_text("出处编号", exact=False)).to_be_visible()
        page.get_by_role("button", name="返回全部数字").click()
        page.get_by_label("版本").select_option("1")
        expect(table).to_contain_text("17", timeout=10000)
        expect(lookup).to_have_value("")
        lookup.fill("收入")
        lookup.press("Enter")
        expect(assistant.get_by_role("status")).to_contain_text("17 元")
        assistant.get_by_role("button", name="核对出处").click()
        expect(page.get_by_text("出处编号", exact=False)).to_be_visible()
        page.goto(origin + "/?period=2026-08&version=2&certified_source=" + denied_source)
        expect(page.get_by_role("alert")).to_contain_text("无权查看", timeout=10000)
        assert requested == {"/api/session", "/api/scoped/periods", "/api/integrations/figures",
                             "/api/scoped/analysis", "/api/scoped/ask", "/api/scoped/export"}, requested
    except Exception:
        print(requested, page.locator("body").inner_text()[:500])
        raise
    finally:
        page.close()


if __name__ == "__main__":
    profiles = {"providers": [{"id": "example", "label": "示例", "models": [
        {"modelId": "test", "label": "测试模型"}]}]}
    with (tempfile.TemporaryDirectory() as tmp, patch.object(agent.providers, "public", return_value=profiles),
          patch.object(agent.providers, "resolve", return_value={}), patch.object(agent.Chat, "stream", stream),
          servers(Path(tmp)) as url, sync_playwright() as pw):
        browser = pw.chromium.launch(executable_path=os.environ.get("FOUNDRY_CHROMIUM_EXECUTABLE_PATH"))
        try:
            exercise(url, browser)
            account = {"web-test-only": {"workspace": "example", "role": "manager", "id": "member"}}
            account["scoped-test-only"] = {"workspace": "restricted", "role": "analyst",
                                           "id": "limited", "organizations": ["上海"]}
            denied = seed_scoped(Path(tmp) / "login")
            with servers(Path(tmp) / "login", account) as gated:
                exercise_login(gated, browser, "web-test-only")
                exercise_scoped(gated, browser, denied)
        finally:
            browser.close()
    print("PASS: browser upload, ZIP download, thread switching, SSE reply, fullscreen, credential login, scoped export and source isolation")
