"""Offline Chromium worker. Only structured report models cross the Unix socket.

Playwright's sync objects are thread-affine. Serialize jobs on one thread, reuse
the browser, and discard the entire browser context after each request.
"""
from __future__ import annotations

import base64
import json
import os
import socket
import socketserver
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path

from foundry.errors import FoundryError

ROOT = Path(__file__).resolve().parents[2]
LIMIT = 64 * 1024 * 1024
_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="foundry-print")
_driver = _browser = None


def font_path(name: str) -> Path:
    root = Path(os.environ.get("FOUNDRY_FONTS_DIR", ROOT / "app/src/assets/fonts"))
    return root / name


@cache
def _layout() -> str:
    bundle = Path(__file__).with_name("templates.js")
    if bundle.exists():
        return bundle.read_text("utf8")
    builder = ROOT / "app/node_modules/.bin/rolldown"
    if not builder.is_file():
        raise FoundryError("渲染模板未构建，请安装 app 依赖或启动渲染容器。")
    with tempfile.TemporaryDirectory() as scratch:
        bundle = Path(scratch) / "templates.js"
        subprocess.run([builder, Path(__file__).with_name("templates.ts"), "-f", "iife",
                        "-n", "Layout", "-o", bundle], check=True,
                       cwd=ROOT, timeout=60, stdout=subprocess.DEVNULL)
        return bundle.read_text("utf8")


@cache
def _fonts():
    # Avoid passing an 11 MiB font through the DevTools JSON protocol twice.
    urls = {}

    def face(name):
        token = "data:font/woff2;base64," + base64.b64encode(os.urandom(24)).decode()
        urls[token] = "data:font/woff2;base64," + base64.b64encode(font_path(name).read_bytes()).decode()
        return token

    fonts = {"sans": face("noto-sans-sc/NotoSansSC-variable.woff2"),
             "figures": [{"weight": weight, "url": face(f"ibm-plex-mono/IBMPlexMono-{style}.woff2")}
                         for weight, style in [(400, "Regular"), (600, "SemiBold"), (700, "Bold")]]}
    return fonts, urls


def _connect():
    global _driver, _browser
    from playwright.sync_api import sync_playwright

    if _driver is None:
        _driver = sync_playwright().start()
    if _browser is None or not _browser.is_connected():
        _browser = _driver.chromium.launch(
            executable_path=os.getenv("FOUNDRY_CHROMIUM_EXECUTABLE_PATH") or None,
            headless=True, args=["--disable-background-networking", "--disable-extensions",
                                 "--font-render-hinting=none", "--host-resolver-rules=MAP * ~NOTFOUND"],
        )
    return _browser


def _stop():
    global _driver, _browser
    if _driver is not None:
        try:
            if _browser is not None:
                _browser.close()
        finally:
            _driver.stop()
            _driver = _browser = None


def _generate(job: dict) -> bytes:
    from playwright.sync_api import Error
    from .dashboard_render import capture
    from .pdf import print_pdf

    kind = job["kind"]
    dashboard = kind in ("dashboard_pdf", "dashboard_png")
    if kind not in ("html", "pdf", "visual") and not dashboard:
        raise FoundryError("无效的渲染格式。")
    png = kind in ("dashboard_png", "visual")
    fonts, urls = _fonts()
    script = _layout()
    context = _connect().new_context(
        offline=True, java_script_enabled=False, service_workers="block", accept_downloads=False,
        viewport={"width": 1123, "height": 794} if dashboard else {"width": 1000, "height": 1400},
        device_scale_factor=2 if png else 1, color_scheme="light",
    )
    try:
        page = context.new_page()
        # The only executable code is our local, bundled layout. Content is a
        # separate serialized argument, never interpolated into this expression.
        html = page.evaluate("""({job, fonts}) => {
        """ + script + """
            if (job.kind.startsWith('dashboard_')) {
                return Layout.snapshotHtml(Layout.normalizeSnapshot(job.model, true), fonts, job.stamp);
            }
            const opts = {...job.options, fontDataUrl: fonts.sans, figureFonts: fonts.figures};
            if (job.kind === 'visual') {
                const shell = Layout.renderReportHtml({content: [], metadata: {}}, '', opts);
                return shell.split('<body>')[0] + '<body style="background:white">'
                    + Layout.renderReportVisualSvg(job.visual) + '</body></html>';
            }
            return Layout.renderReportHtml(job.document, job.title, opts);
        }""", {"job": job, "fonts": fonts})
        for key, url in urls.items():
            html = html.replace(key, url)
        if kind == "html":
            return html.encode("utf8")
        # Load one private generated file. Block even file: subresources,
        # redirects and new navigations. All fonts and images are inline.
        with tempfile.TemporaryDirectory() as scratch:
            entry = Path(scratch).resolve() / "page.html"
            entry.write_text(html, encoding="utf8")
            uri = entry.as_uri()
            context.route("**/*", lambda route: route.continue_() if (
                route.request.url == uri and route.request.resource_type == "document"
            ) else route.abort())
            page.goto(uri, timeout=30_000)
            page.evaluate("""async () => {
                await document.fonts.ready;
                await Promise.all(Array.from(document.images, image => image.decode()));
                if (!document.fonts.check('11pt "Noto Sans SC"', '财务报告'))
                    throw Error('中文字体未加载');
            }""")
            if dashboard:
                return capture(page, png)
            if kind == "visual":
                size = page.evaluate("""() => {
                    const svg = document.querySelector('body > svg');
                    const {width, height} = svg.viewBox.baseVal;
                    svg.style.width = width + 'px';
                    svg.style.height = height + 'px';
                    svg.style.display = 'block';
                    return [width, height];
                }""")
                if not (0 < size[0] <= 1920 and 0 < size[1] <= 6000):
                    raise FoundryError("图表尺寸无效。")
                page.set_viewport_size({"width": int(size[0]), "height": int(size[1])})
                return page.screenshot(timeout=15_000)
            return print_pdf(page, job["title"], job["options"].get("marker"))
    except Error as exc:
        raise FoundryError("无法渲染文稿，请检查图表、图片与字体。") from exc
    finally:
        context.close()


def _receive(conn: socket.socket) -> bytes:
    data = bytearray()
    while chunk := conn.recv(65536):
        data.extend(chunk)
        if len(data) > LIMIT:
            raise FoundryError("渲染内容超过容量，请按章节拆分。")
    return bytes(data)


def render(kind: str, **payload) -> bytes:
    job = {"kind": kind, **payload}
    request = json.dumps(job, ensure_ascii=False, allow_nan=False).encode()
    if len(request) > LIMIT:
        raise FoundryError("渲染内容超过容量，请按章节拆分。")
    address = os.getenv("FOUNDRY_RENDER_SOCKET")
    try:
        if not address:
            return _pool.submit(_generate, job).result(timeout=120)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(120)
            conn.connect(address)
            conn.sendall(request)
            conn.shutdown(socket.SHUT_WR)
            response = _receive(conn)
            if not response.startswith(b"+"):
                raise FoundryError("渲染未完成，请检查文稿或渲染服务。")
            return response[1:]
    except (OSError, TimeoutError, subprocess.SubprocessError) as exc:
        raise FoundryError("文稿渲染服务暂不可用。") from exc


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(120)
        try:
            data = _generate(json.loads(_receive(self.request)))
        except Exception:
            self.request.sendall(b"-")
        else:
            self.request.sendall(b"+" + data)


def serve():
    address = Path(os.environ["FOUNDRY_RENDER_SOCKET"])
    if address.is_socket():
        address.unlink()
    with socketserver.UnixStreamServer(str(address), _Handler) as server:
        address.chmod(0o660)
        try:
            server.serve_forever()
        finally:
            address.unlink(missing_ok=True)
            _stop()


if __name__ == "__main__":
    serve()
