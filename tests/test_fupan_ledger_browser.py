"""创作台复盘台账（票 74）真实浏览器：搜索、指标筛选、标签只读展示与点行进报告。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean
from test_creation import serve
from test_fupan_ledger import seed_ledger_for_page


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


def launch(playwright: Any) -> tuple[Any, Any]:
    for executable in ("/usr/bin/google-chrome", None):
        try:
            browser = playwright.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        raise RuntimeError("没有可用的 Chrome/Chromium")
    context = browser.new_context(viewport={"width": 1440, "height": 980})
    return browser, context


def watch(page: Any, port: int) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    external: list[str] = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "request",
        lambda request: external.append(request.url)
        if not request.url.startswith(f"http://127.0.0.1:{port}/")
        else None,
    )
    return errors, external


def visible_titles(page: Any) -> list[str]:
    titles: list[str] = page.locator("#rows .desk-item.desk-ledger:visible h3 a").all_inner_texts()
    return titles


def test_复盘台账_搜索_指标筛选_标签只读与点进报告(home: Path, playwright: Any) -> None:
    seed_ledger_for_page(home)
    server = serve(home)
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, server.port)
        page.goto(f"http://127.0.0.1:{server.port}/chuangzuotai/fupan?embed=1", wait_until="networkidle")
        cards = page.locator("#rows .desk-item.desk-ledger")
        assert cards.count() == 3
        assert_copy_clean(page.locator("body").inner_text(), "复盘台账浏览器")

        # 工作台只读：台账只展示标签，没有编辑入口
        assert page.locator(".tag-edit").count() == 0
        assert page.locator(".tag-form").count() == 0
        first_tags = cards.first.locator(".tag-chip").all_inner_texts()
        assert first_tags == ["AI 工具", "早餐"]

        page.fill("#desk-q", "手冲")
        page.wait_for_timeout(120)
        assert visible_titles(page) == ["三分钟学会手冲"]
        page.fill("#desk-q", "")
        page.wait_for_timeout(120)

        page.locator(".desk-filter-details summary").click()
        page.fill('input[data-desk-metric][data-key="plays"][data-bound="min"]', "10000")
        page.fill('input[data-desk-metric][data-key="likes"][data-bound="max"]', "500")
        page.wait_for_timeout(120)
        assert visible_titles(page) == ["职场转行先算三笔账"]
        assert page.locator("#rows .desk-item.desk-ledger:visible").count() == 1
        page.fill('input[data-desk-metric][data-key="plays"][data-bound="min"]', "")
        page.fill('input[data-desk-metric][data-key="likes"][data-bound="max"]', "")
        page.wait_for_timeout(120)
        assert page.locator("#rows .desk-item.desk-ledger:visible").count() == 3

        row = cards.filter(has_text="小店主用 AI 对进货账")
        assert row.get_attribute("data-href") == "/d/mmb-baogao/001-v1/index.html"
        row.locator(".ledger-metrics").click()
        page.wait_for_url("**/d/mmb-baogao/001-v1/index.html", timeout=4000)
        frame = page.frame_locator("iframe")
        assert "复盘" in frame.locator("body").inner_text()
        assert errors == [] and external == []
    finally:
        browser.close()
        server.httpd.shutdown()
        server.httpd.server_close()
