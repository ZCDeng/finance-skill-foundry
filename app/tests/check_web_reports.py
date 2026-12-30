"""Exercise three real browser sessions against an isolated W17 store.

Run with .venv/bin/python app/tests/check_web_reports.py after installing app and web dependencies.
"""
from pathlib import Path
from tempfile import TemporaryDirectory

from check_web_bridge import servers, sync_playwright

from foundry.analysis import AnalysisStore
from foundry.render.pdf import extract_pages
from foundry.report_documents import report_document_from_markdown_body
from foundry.task import TaskStore


def exercise(root: Path):
    accounts = {name: {"workspace": "east", "role": role, "id": name}
                for name, role in (("wang", "analyst"), ("wu", "analyst"), ("li", "manager"))}
    task = TaskStore(root / "workspaces/east/var").create(title="华宸物业·八月分析")
    store = AnalysisStore(task)
    store.save_draft({"title": "经营分析", "document": report_document_from_markdown_body(
        "## 利润\n\n利润观察。\n\n## 现金\n\n现金观察。")})

    with servers(root, accounts=accounts) as origin, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            def login(member):
                context = browser.new_context(viewport={"width": 1500, "height": 1050}, locale="zh-CN")
                session = context.request.get(origin + "/api/session", headers={"Authorization": "Bearer " + member})
                assert session.ok
                page = context.new_page()
                page.goto(f"{origin}/w/east/topics/{task.id}/drafts", timeout=90000)
                page.get_by_role("button", name="章节协作与签发").click(timeout=90000)
                return page, session.json()["csrfToken"]

            profit, _ = login("wang")
            cash, _ = login("wu")
            for page, name in ((profit, "利润"), (cash, "现金")):
                page.get_by_role("button", name=f"编辑「{name}」").click()
                page.get_by_label("编辑当前章节").locator("p").first.click()
                page.keyboard.press("End")
                page.keyboard.insert_text(name + "完成核对。")
                page.get_by_text("章节已保存到工作稿。", exact=True).wait_for()
            for page in (cash, profit):
                page.get_by_role("button", name="保存并退出章节").click()
            with profit.expect_response(lambda r: r.url.endswith("/revisions")) as response:
                profit.get_by_role("button", name="生成修订版").click()
            assert response.value.ok
            revision = response.value.json()
            assert "利润完成核对" in revision["body"] and "现金完成核对" in revision["body"]

            manager, csrf = login("li")
            manager.get_by_role("button", name="复核通过").click()
            manager.get_by_role("button", name="签发当前修订").click()
            manager.get_by_text("已由 li 签发", exact=False).wait_for()
            manager.get_by_text("已签发 · li", exact=False).wait_for()
            response = manager.request.post(f"{origin}/api/tasks/{task.id}/reports/export",
                                            headers={"X-CSRF-Token": csrf},
                                            data={"id": revision["id"], "format": "pdf"})
            assert response.ok
            pdf = manager.request.get(origin + response.json()["download_url"])
            assert pdf.ok
            text = "".join(extract_pages(pdf.body()))
            assert "分析草稿·待复核" not in text and "利润完成核对" in text and "现金完成核对" in text
            print("PASS: concurrent chapters, manager review and signed PDF")
        finally:
            browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as scratch:
        exercise(Path(scratch))
