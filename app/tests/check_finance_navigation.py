"""Run after npm --prefix app run build. Measure warm menu switches on the bundled reference."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from check_web_bridge import APP, servers, sync_playwright
from foundry.sample_task import create_reference_task


def built_asset(route):
    path = urlsplit(route.request.url).path
    if path.startswith(("/api/", "/excel/")):
        return route.continue_()
    root = (APP / "dist-vite").resolve()
    file = root / (path.lstrip("/") if path.startswith("/assets/") else "index.html")
    assert file.resolve().is_relative_to(root) and file.is_file()
    route.fulfill(path=file)


# Wait for an enabled control in the page, not the already-visible navigation.
# Both calculation pages must have the actual source field ready for selection.
SWITCH = r"""async button => {
  const start = performance.now(), original = location.pathname;
  button.click();
  while (performance.now() - start < 5000) {
    await new Promise(requestAnimationFrame);
    const main = document.querySelector('main.wa-main');
    if (location.pathname === original || button.getAttribute('aria-current') !== 'page') continue;
    if (!main?.innerText.trim() || /^正在(读取|加载|连接|打开)/.test(main.innerText.trim())) continue;
    if (main.querySelector('[role=alert]')) throw new Error('page error at ' + location.pathname);
    const field = /\/(fin\/statements|ops\/health)$/.test(location.pathname)
      ? 'select[name="source0"]:enabled'
      : 'button:enabled, input:enabled, select:enabled, a[href], summary';
    if (![...main.querySelectorAll(field)].some(el => el.getClientRects().length)) continue;
    await new Promise(requestAnimationFrame);
    return Math.round(performance.now() - start);
  }
  throw new Error('no interactive control at ' + location.pathname);
}"""


def measure(page, title):
    page.get_by_role("navigation", name="主菜单").get_by_role("button", name=title, exact=True).click()
    menu = page.get_by_role("navigation", name="二级菜单")
    menu.wait_for()
    groups = menu.get_by_role("button").all_text_contents()
    assert ("报表与比率" if title == "财务分析" else "回款与应收") in groups
    samples = {name: [] for name in groups}
    for _ in range(3):
        for name in groups[1:] + groups[:1]:
            button = menu.get_by_role("button", name=name, exact=True)
            samples[name].append(button.evaluate(SWITCH))
    return samples


def exercise(root):
    create_reference_task(root / "workspaces/east/var")
    accounts = {"trial": dict(id="manager", role="manager", workspace="east")}
    with servers(root, accounts=accounts) as origin, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": 1440, "height": 960})
            assert ctx.request.get(origin + "/api/session", headers={"Authorization": "Bearer trial"}).ok
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda exc: errors.append(str(exc)[:120]))
            page.route("**/*", built_asset)
            page.goto(origin + "/w/east/home?period=2026-08&version=0")
            page.get_by_text("关键数字", exact=True).first.wait_for(timeout=60000)
            page.evaluate("document.fonts.ready")
            results = {title: measure(page, title) for title in ("财务分析", "经营分析")}
            print(json.dumps(results, ensure_ascii=False))
            assert not errors, errors
            assert max(max(times) for groups in results.values() for times in groups.values()) <= 300
        finally:
            browser.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        exercise(Path(directory))
