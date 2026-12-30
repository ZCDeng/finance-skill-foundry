"""One landscape sheet, or the same sheet at 2× for an embedded slide."""
from datetime import datetime
from zoneinfo import ZoneInfo

from .worker import render


def render_snapshot(model: dict, fmt: str) -> bytes:
    stamp = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M")
    return render("dashboard_png" if fmt == "pptx" else "dashboard_pdf", model=model, stamp=stamp)


def capture(page, png: bool) -> bytes:
    page.evaluate("""() => {
        const el = document.querySelector('.page');
        let scale = 1;
        for (let i = 0; i < 6; i++) {
            el.style.width = (1123 / scale) + 'px';
            if (el.scrollHeight * scale <= 794) break;
            scale = Math.max(.5, Math.min(scale * .98, 794 / el.scrollHeight));
        }
        el.style.transform = 'scale(' + scale + ')';
        return el.getBoundingClientRect().height;
    }""")
    if png:
        return page.screenshot(type="png", full_page=False)
    return page.pdf(format="A4", landscape=True, prefer_css_page_size=True,
                    print_background=True, page_ranges="1")
