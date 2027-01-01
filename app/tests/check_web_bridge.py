"""Run from the repo root with python app/tests/check_web_bridge.py and the web extra.

Exercise the browser and real HTTP routes against an isolated store. Only the
model profile and inference are simulated. No provider or real user data is used.
"""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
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
        expect(page.get_by_label("用户名或邮箱")).to_be_visible()
        expect(page.get_by_label("密码", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="使用组织账号登录")).to_have_count(0)
        login = page.get_by_role("button", name="凭证登录", exact=True)
        field = page.get_by_label("成员凭证", exact=True)
        expect(field).to_have_count(0)
        if os.environ.get("FAF_LOGIN_SCREENSHOT"):
            page.screenshot(path=os.environ["FAF_LOGIN_SCREENSHOT"])
        page.get_by_role("button", name="使用成员凭证登录").click()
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
    finally:
        page.close()


def exercise_password(origin, browser):
    admin = browser.new_page(viewport={"width": 1280, "height": 900})
    member = browser.new_page(viewport={"width": 390, "height": 844})
    other = browser.new_page()
    for page in (admin, member, other):
        page.set_default_timeout(20000)

    def click(page, name):
        page.get_by_role("button", name=name, exact=True).click()

    def login(page, name, password):
        page.goto(origin)
        page.get_by_label("用户名或邮箱").fill(name)
        page.get_by_label("密码", exact=True).fill(password)
        click(page, "登录")

    try:
        assert admin.request.get(origin + "/api/session", headers={"Authorization": "Bearer admin-test-only"}).ok
        admin.goto(origin + "/w/restricted/admin")
        click(admin, "创建成员")
        form = admin.get_by_role("form", name="创建成员")
        form.get_by_label("用户名").fill("east")
        form.get_by_label("邮箱").fill("east@example.test")
        form.get_by_label("可见组织").fill("上海")
        click(form, "创建并生成临时密码")
        dialog = admin.get_by_role("alertdialog")
        temporary = dialog.locator("code").inner_text()
        assert temporary
        click(dialog, "关闭")
        expect(dialog).to_have_count(0)
        row = admin.get_by_role("region", name="east", exact=True)
        expect(row).to_contain_text("待修改密码")
        if os.environ.get("FAF_MEMBERS_SCREENSHOT"):
            admin.screenshot(path=os.environ["FAF_MEMBERS_SCREENSHOT"])
        paths = set()
        member.on("request", lambda r: paths.add(urlsplit(r.url).path) if "/api/" in r.url else None)
        login(member, "east@example.test", temporary)
        expect(member.get_by_label("临时密码")).to_be_visible()
        member.reload()
        expect(member.get_by_label("临时密码")).to_be_visible()
        assert paths == {"/api/session", "/api/auth/options", "/api/auth/password"}, paths
        if os.environ.get("FAF_CHANGE_SCREENSHOT"):
            member.screenshot(path=os.environ["FAF_CHANGE_SCREENSHOT"])
        password = secrets.token_urlsafe(24)
        member.get_by_label("临时密码").fill(temporary)
        member.get_by_label("新密码", exact=True).fill(password)
        member.get_by_label("确认新密码").fill(password)
        click(member, "保存并登录")
        expect(member.get_by_role("heading", name="可信数字", exact=True)).to_be_visible()
        login(other, "east", password)
        expect(other.get_by_role("heading", name="可信数字", exact=True)).to_be_visible()
        click(member, "个人设置")
        expect(member.get_by_text("当前设备", exact=True)).to_be_visible()
        if os.environ.get("FAF_DEVICES_SCREENSHOT"):
            member.screenshot(path=os.environ["FAF_DEVICES_SCREENSHOT"])
        click(member, "退出此设备")
        expect(member.get_by_text("该设备已退出登录。")).to_be_visible()
        assert other.request.get(origin + "/api/session").status == 401
        login(other, "east", password)
        expect(other.get_by_role("heading", name="可信数字", exact=True)).to_be_visible()
        click(member.get_by_role("region", name="账号与安全"), "刷新")
        click(member, "退出其他设备")
        expect(member.get_by_text("其他设备已全部退出登录。")).to_be_visible()
        assert other.request.get(origin + "/api/session").status == 401
        click(member, "修改密码")
        changed = secrets.token_urlsafe(24)
        member.get_by_label("当前密码").fill(password)
        member.get_by_label("新密码", exact=True).fill(changed)
        member.get_by_label("确认新密码").fill(changed)
        click(member, "保存新密码")
        expect(member.get_by_text("密码已修改。")).to_be_visible()
        assert not any(p.startswith(("/api/bridge/", "/api/admin", "/api/period-results")) for p in paths)
        for page in (member, admin, other):
            assert not page.evaluate("""keys => keys.some(key =>
                JSON.stringify([localStorage,sessionStorage,location.href]).includes(key))""",
                                     [temporary, password, changed])
        click(row, "禁用")
        click(admin, "确认禁用")
        expect(row.get_by_role("button", name="启用")).to_be_visible()
        assert member.request.get(origin + "/api/session").status == 401
        click(row, "启用")
        expect(row.get_by_role("button", name="禁用")).to_be_visible()
        row.get_by_label("可见组织").fill("")
        row.get_by_label("工作空间角色").select_option("analyst")
        click(row, "保存权限")
        expect(row.get_by_role("status")).to_contain_text("已保存权限")
        click(row, "重置密码")
        click(admin, "确认重置")
        replacement = dialog.locator("code").inner_text()
        assert replacement and replacement != temporary
        click(dialog, "关闭")
        login(other, "east", replacement)
        other.get_by_label("临时密码").fill(replacement)
        final_password = secrets.token_urlsafe(24)
        other.get_by_label("新密码", exact=True).fill(final_password)
        other.get_by_label("确认新密码").fill(final_password)
        click(other, "保存并登录")
        click(other, "个人设置")
        expect(other.get_by_role("button", name="修改密码")).to_be_visible()
        expect(other.get_by_text("当前设备", exact=True)).to_be_visible()
        if os.environ.get("FAF_SETTINGS_SCREENSHOT"):
            other.screenshot(path=os.environ["FAF_SETTINGS_SCREENSHOT"])
    finally:
        for page in (admin, member, other):
            page.close()


def exercise_appearance(origin, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800}, color_scheme="light")
    page.add_init_script("""
        new MutationObserver((_, seen) => {
            if (!document.body) return;
            window.firstTheme = document.documentElement.dataset.theme ?? null;
            seen.disconnect();
        }).observe(document, { childList: true, subtree: true });
    """)
    def choose(name):
        with page.expect_response(lambda r: urlsplit(r.url).path == "/api/bridge/appearanceSet") as saved:
            page.get_by_role("radio", name=name, exact=True).click()
        assert saved.value.ok

    def background():
        return page.evaluate("getComputedStyle(document.body).backgroundColor")

    def reopen():
        # No stop at settings, where the appearance switch itself reads the saved value.
        page.goto(origin + "/guide")
        expect(page.get_by_role("searchbox", name="搜索指南")).to_be_visible(timeout=30000)

    try:
        page.goto(origin + "/me")
        light = background()
        choose("深色")
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        reopen()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        assert background() != light
        assert page.evaluate("firstTheme") == "dark", "the saved theme must be set before anything is painted"
        # Another browser has no local copy, so the account setting has to restore it.
        page.evaluate("localStorage.clear()")
        reopen()
        expect(page.locator("html")).to_have_attribute("data-theme", "dark")
        page.goto(origin + "/me")
        choose("跟随系统外观")
        reopen()
        expect(page.locator("html")).not_to_have_attribute("data-theme", "dark")
        assert background() == light
        assert page.evaluate("firstTheme") is None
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
        page.get_by_role("button", name="使用成员凭证登录").click()
        page.get_by_label("成员凭证", exact=True).fill("scoped-test-only")
        page.get_by_role("button", name="凭证登录", exact=True).click()
        table = page.get_by_role("table")
        expect(table).to_contain_text("上海", timeout=30000)
        expect(table).to_contain_text("23")
        expect(table).not_to_contain_text("北京")
        expect(table).to_contain_text("已认可看板")
        page.get_by_text("限定组织使用指南", exact=True).click()
        expect(page.get_by_text("先核对顶部可见组织", exact=False)).to_be_visible()
        page.get_by_text("限定组织使用指南", exact=True).click()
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
        page.get_by_role("button", name="个人设置").click()
        expect(page.get_by_text("当前设备", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="修改密码")).to_have_count(0)
        assert requested == {"/api/session", "/api/auth/options", "/api/account/devices",
                             "/api/scoped/periods", "/api/integrations/figures",
                             "/api/scoped/analysis", "/api/scoped/ask", "/api/scoped/export"}, requested
    except Exception:
        print(requested, page.locator("body").inner_text()[:500])
        raise
    finally:
        page.close()


if __name__ == "__main__":
    profiles = {"providers": [{"id": "example", "label": "示例", "hasKey": False, "models": [
        {"modelId": "test", "label": "测试模型"}]}]}
    with (tempfile.TemporaryDirectory() as tmp, patch.object(agent.providers, "public", return_value=profiles),
          patch.object(agent.providers, "resolve", return_value={}), patch.object(agent.Chat, "stream", stream),
          servers(Path(tmp)) as url, sync_playwright() as pw):
        browser = pw.chromium.launch(executable_path=os.environ.get("FOUNDRY_CHROMIUM_EXECUTABLE_PATH"))
        try:
            exercise(url, browser)
            exercise_appearance(url, browser)
            account = {"web-test-only": {"workspace": "example", "role": "manager", "id": "member"}}
            account["scoped-test-only"] = {"workspace": "restricted", "role": "analyst",
                                           "id": "limited", "organizations": ["上海"]}
            account["admin-test-only"] = {"workspace": "restricted", "role": "admin", "id": "root"}
            denied = seed_scoped(Path(tmp) / "login")
            with servers(Path(tmp) / "login", account) as gated:
                exercise_login(gated, browser, "web-test-only")
                exercise_scoped(gated, browser, denied)
                exercise_password(gated, browser)
        finally:
            browser.close()
    print("PASS: browser upload, ZIP download, thread switching, SSE reply, fullscreen, saved appearance, credential and password login, member and device controls, scoped export and source isolation")
