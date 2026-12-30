"""Run a manager, analyst and viewer through a synthetic monthly publication and export."""

from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import load_workbook
from playwright.sync_api import expect
from check_web_bridge import servers, sync_playwright

from foundry.finance_service import FinanceStore
from foundry import import_channels
from foundry.web.deps import Principal
from foundry.period_result import PeriodResultStore


def check_chart_permissions(origin, window, manager, analyst, viewer):
    """Pin exactly the chart previewed, without granting access to its source rows."""
    base = f"{origin}/api/tasks/{window['task_id']}/charts/"
    for page in (analyst, manager):
        page.goto(origin + "/w/east/p/2026-08/fin/custom?version=1")
        chart = page.locator("details").filter(has=page.get_by_text("自助作图", exact=True)).last
        chart.locator("summary").click()
        for field, target in (("entity", "分组字段"), ("value", "数值字段")):
            chart.get_by_role("button", name=field, exact=True).drag_to(chart.get_by_label(target))
            expect(chart.get_by_label(target)).to_have_value(field)
        with page.expect_response(base + "preview") as response:
            chart.get_by_role("button", name="预览图表").click()
        preview = response.value
        assert preview.ok and [int(row["amount"]) for row in preview.json()["rows"]] == [340, 230]
        expect(chart.locator("svg.fnd-rank-bars")).to_be_visible()
        pin = chart.get_by_role("button", name="钉到看板", exact=True)
        if page is analyst:
            expect(pin).to_be_disabled()
            for reader in (analyst, viewer):
                token = reader.request.get(origin + "/api/session").json()["csrfToken"]
                denied = reader.request.post(base + "pin", headers={"X-CSRF-Token": token},
                                             data=preview.request.post_data_json)
                assert denied.status == 403
        else:
            with page.expect_response(base + "pin") as saved:
                pin.click()
            assert saved.value.ok
            record = saved.value.json()
            view = f"{origin}/api/period-results/{window['id']}/view"
            board = manager.request.get(view).json()["dashboard"]
            assert board["id"] == record["dashboard_id"]
            assert board["cards"][-1]["run_id"] == record["run_id"]
            assert board["cards"][-1]["state"] == "pinned"
            public = viewer.request.get(view).json()
            assert record["run_id"] not in str(public)
    print("PASS: drag-to-chart, analyst preview, manager-only pin, unpublished run hidden")


def exercise(root: Path):
    accounts = {role: dict(id=role, role=role, workspace="east") for role in ("manager", "viewer", "analyst")}
    var = root / "workspaces/east/var"
    var.mkdir(parents=True)
    store = PeriodResultStore(var)
    csv = root / "revenue.csv"
    csv.write_text("entity,value,confidential\nShanghai,230,6180193\nBeijing,340,1790083\n")
    admin = Principal(var, "admin", "admin", "east")
    channel = import_channels.issue(admin, name="华东月报接口",scope="push",owner="manager")
    spec = dict(period="2026-08",as_of="2026-08-31",currency="CNY",unit="元",
                close_status="external_closed",source_system="合成套表")
    import_channels.push(var,channel,[csv],spec)
    assert import_channels.push(var,channel,[csv],spec)["duplicate"]
    window = store.current("2026-08")
    topic = store.tasks.create(title="华东收入", period="2026-08", make_current=False)
    store.attach(window["id"], topic.id)
    service = FinanceStore(topic, actor="manager")
    revision = service.analysis.save_analysis(dict(bindings={"f":window["snapshot_ids"][0]},
        sql="select * from f order by value",question="区域收入明细"))
    run = service.analysis.run_analysis(revision["id"])
    assert run["execution_status"] == "succeeded"
    with servers(root, accounts=accounts) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch()
        errors = []
        try:
            def login(role):
                ctx = browser.new_context(viewport={"width":1440,"height":940},locale="zh-CN")
                response = ctx.request.get(origin+"/api/session",headers={"Authorization":"Bearer "+role})
                assert response.ok
                page=ctx.new_page()
                page.set_default_timeout(45000)
                page.on("pageerror",lambda error:errors.append(str(error)))
                return page

            manager, analyst, viewer = [login(role) for role in ("manager","analyst","viewer")]
            manager.goto(origin+"/w/east/data")
            activity = manager.get_by_role("region", name="导入通道")
            expect(activity).to_contain_text("华东月报接口",timeout=30000)
            expect(activity).to_contain_text("重复件，沿用原版")
            expect(activity).to_contain_text("revenue.csv")
            topic_url = f"{origin}/w/east/topics/{topic.id}?period=2026-08&version=1"
            analyst.goto(topic_url)
            expect(analyst.get_by_role("button", name="需要财务经理发布")).to_be_disabled()
            manager.goto(topic_url)
            manager.get_by_text("运行 · 区域收入明细",exact=True).wait_for()
            expect(manager.get_by_role("button",name="认可并发布到期间",exact=True)).to_be_disabled()
            manager.get_by_label("数值列",exact=True).select_option("value")
            manager.get_by_role("button",name="认可并发布到期间",exact=True).click()
            expect(manager.get_by_text("已纳入期间看板",exact=False)).to_be_visible(timeout=30000)
            report = origin+"/w/east/p/2026-08/reports?version=1"
            viewer.goto(report)
            expect(viewer.locator(".dashboard-card__value").first).to_contain_text("230",timeout=30000)
            assert "6180193" not in viewer.locator("body").inner_text()
            manager.goto(report)
            manager.get_by_role("button", name="导出一页纸").click()
            with manager.expect_download(timeout=60000) as event:
                manager.get_by_role("menuitem", name="Excel",exact=False).click()
            raw = event.value.path().read_bytes()
            book = load_workbook(BytesIO(raw))
            cells = [str(cell.value) for sheet in book for row in sheet for cell in row]
            assert "230" in cells and "6180193" not in cells
            def send(page,path,data):
                session=page.request.get(origin+"/api/session").json()
                response=page.request.post(origin+path,headers={"X-CSRF-Token":session["csrfToken"]},data=data)
                assert response.ok, response.status

            send(viewer,"/api/integrations/subscriptions",{"events":["report_published"]})
            monthly=store.tasks.get(window["task_id"])
            draft=FinanceStore(monthly,actor="manager").analysis.save_draft({"title":"八月签发测试","body":"本次仅使用合成套表。"})
            path=f"/api/tasks/{monthly.id}/reports/{draft['id']}"
            send(manager,path+"/review",{"content_hash":draft["content_hash"],"accepted":True})
            send(manager,path+"/publish",{"content_hash":draft["content_hash"]})
            viewer.goto(origin+"/me/subscriptions")
            notice=viewer.get_by_role("link",name="报告已发布",exact=False)
            expect(notice).to_contain_text("八月签发测试",timeout=30000)
            viewer.set_viewport_size({"width":390,"height":844})
            notice.click()
            expect(viewer.get_by_text("本次仅使用合成套表。",exact=False).first).to_be_visible(timeout=30000)
            assert "report="+draft["id"] in viewer.url
            check_chart_permissions(origin, window, manager, analyst, viewer)
            assert not errors, errors
            print("PASS: channel status, signed report deep link on narrow viewport")
            print("PASS: analyst read-only publication, signed topic metric, viewer board, Excel 230 with no private fields")
        finally:
            if errors:
                print(errors[:3])
            browser.close()


if __name__=="__main__":
    with TemporaryDirectory() as scratch:
        exercise(Path(scratch))
