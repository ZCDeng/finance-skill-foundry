"""Run after npm --prefix app run build. Only synthetic data and isolated accounts."""
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook, load_workbook
from playwright.sync_api import expect

from check_finance_navigation import built_asset
from check_web_bridge import servers, sync_playwright
from foundry import data_issues
from foundry.period_result import PeriodResultStore


def ledger(folder, *, fixed=False):
    file = folder / "物业合同.xlsx"
    book = Workbook()
    sheet = book.active
    sheet.title = "合同台账"
    sheet.append(["合同编号", "合同起始日", "合同到期日", "项目", "年化合同额（万元）", "计费面积", "单价"])
    sheet.append(["A", "2026-01-01", "2027-01-01", "花园一期", 60 if fixed else 80, 10000, 5])
    sheet.append(["B", "2026-05-01", "2025-10-31", "二期", 12, 2000, 5])
    book.save(file)
    return file


def seed(root):
    store = PeriodResultStore(root / "workspaces" / "office" / "var")
    source = root / "月结.csv"
    for month in ("07", "08"):
        source.write_text(f"period,revenue\n2026-{month},200\n")
        window = store.import_result([source], period="2026-" + month, as_of="2026-" + month + "-31",
                                     currency="CNY", unit="元", close_status="external_closed",
                                     source_system="总账", imported_by="reviewer")
        task = store.tasks.get(window["task_id"])
        data_issues.import_workbook(task, ledger(root))
    return task


def click(node, name):
    node.get_by_role("button", name=name, exact=True).click()


def capture(page, name):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    if path := os.getenv("GOVERNANCE_SCREENSHOTS"):
        page.screenshot(path=Path(path) / (name + ".png"))


def exercise(root):
    task = seed(root)
    accounts = {r: dict(id=r, role=r, workspace="office") for r in ("manager", "analyst")}
    with servers(root, accounts=accounts) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch()
        errors = []

        def enter(role, width):
            ctx = browser.new_context(viewport={"width":width, "height":900}, locale="zh-CN",
                                      color_scheme="light" if role == "manager" else "dark")
            assert ctx.request.get(origin + "/api/session", headers={"Authorization":"Bearer " + role}).ok
            page = ctx.new_page()
            page.set_default_timeout(10000)
            page.route("**/*", built_asset)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(origin + "/w/office/data/issues?period=2026-08&version=1")
            page.get_by_role("heading", name="数据问题清单").wait_for()
            capture(page, role + "-issues")
            page.get_by_role("navigation", name="资料与问题").get_by_text("整改跟踪").click()
            panel = page.get_by_role("region", name="整改跟踪")
            row = panel.get_by_role("article").filter(has_text="年化合同额不符")
            row.wait_for()
            capture(page, role + "-tracking")
            return page, panel, row

        try:
            manager, board, row = enter("manager", 1440)
            row.locator(".dg-toggle").click()
            click(row, "分派")
            for key, value in (("负责部门","合同部"),("负责人","测试经理"),("整改期限","2026-08-18"),("整改要求","请核对面积与月单价")):
                row.get_by_label(key, exact=True).fill(value)
            click(row, "确认分派")
            expect(row).to_contain_text("整改中")
            analyst, panel, item = enter("analyst", 1050)
            item.locator(".dg-toggle").click()
            assert not item.get_by_role("button", name="改派").count()
            click(item, "提交复核")
            item.get_by_label("整改说明").fill("已退回原表核对")
            capture(analyst, "analyst-submit")
            click(item, "确认提交复核")
            expect(item).to_contain_text("待复核")
            click(board, "刷新")
            expect(row).to_contain_text("待复核")
            if row.locator(".dg-toggle").get_attribute("aria-expanded") != "true":
                row.locator(".dg-toggle").click()
            expect(row.get_by_role("button",name="核销",exact=True)).to_be_disabled()
            data_issues.import_workbook(task, ledger(root, fixed=True))
            click(board, "刷新")
            expect(row).to_contain_text("0 处")
            if row.locator(".dg-toggle").get_attribute("aria-expanded") != "true":
                row.locator(".dg-toggle").click()
            capture(manager, "manager-recheck")
            click(row, "核销")
            row.get_by_label("核销依据").fill("已核实月单价和面积，年化金额一致")
            click(row, "确认核销")
            expect(row).to_contain_text("已核销")
            board.get_by_text("来源覆盖与复核", exact=False).first.click()
            expect(board.get_by_role("table",name="模板来源覆盖")).to_contain_text("12 万元")
            click(board, "留存复核快照")
            click(board, "确认留存")
            expect(board).to_contain_text("本版已留存")
            board.get_by_text("来源覆盖与复核",exact=False).first.click()
            board.get_by_role("link",name="下载复核快照").wait_for()
            board.locator(".dg-review").scroll_into_view_if_needed()
            capture(manager, "manager-reviewed")
            with manager.expect_download() as result:
                board.get_by_role("link",name="下载复核快照").click()
            book = load_workbook(io.BytesIO(result.value.path().read_bytes()))
            assert "复核快照" in book.sheetnames and book["处理记录"].max_row == 4
            assert "manager" in [cell.value for cell in book["复核快照"]["B"]]
            data_issues.import_workbook(task, ledger(root))
            click(board, "刷新")
            expect(board).to_contain_text("上次复核后有变化")
            expect(row).to_contain_text("闭环后复发")
            click(row, "查看明细")
            expect(manager.get_by_label("问题处理")).to_contain_text("年化合同额不符")
            analyst.set_viewport_size({"width":390, "height":844})
            analyst.get_by_role("heading", name="请在电脑上打开").wait_for()
            assert not analyst.get_by_role("region", name="整改跟踪").count()
            assert not errors, errors
            print("PASS: assignment, analyst handoff, evidence, approval, receipt download, recurrence and detail")
        finally:
            browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory))
