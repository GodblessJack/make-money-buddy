"""创作台（票 72）真实浏览器回归：关键词搜索、数值交集筛选、距今月数与点行进报告。"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean
from test_creation import seed_creation_home, serve

from mmb import fengmian


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


def launch(playwright: Any) -> tuple[Any, Any]:
    for executable in dict.fromkeys(("/usr/bin/google-chrome", fengmian.find_browser(), None)):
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


def expected_months(published: str) -> int:
    year, month, day = (int(part) for part in published.split("-"))
    today = dt.date.today()
    months = (today.year - year) * 12 + (today.month - month)
    if today.day < day:
        months -= 1
    return max(months, 0)


def visible_titles(page: Any) -> list[str]:
    titles: list[str] = page.locator("#rows .desk-item.desk-video:visible h3 a").all_inner_texts()
    return titles


def test_对标视频_搜索_互动筛选_距今月数与点进报告(home: Path, playwright: Any) -> None:
    seed_creation_home(home)
    report_dir = home / ".mmb" / "deliverables" / "mmb-baogao" / "001-v1"
    report_dir.mkdir(parents=True)
    (report_dir / "index.html").write_text(
        "<!DOCTYPE html><meta charset='utf-8'><title>报告</title><p>拆解报告</p>", encoding="utf-8"
    )
    server = serve(home)
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, server.port)
        page.goto(f"http://127.0.0.1:{server.port}/chuangzuotai/duibiao-shipin?embed=1", wait_until="networkidle")
        cards = page.locator("#rows .desk-item.desk-video")
        assert cards.count() == 3
        assert_copy_clean(page.locator("body").inner_text(), "创作台·对标视频浏览器")
        first_ago = page.locator(".desk-ago[data-date]").first.inner_text()
        assert first_ago == f"距今 {expected_months('2025-01-15')} 个月"
        assert "未获取" in page.locator("body").inner_text()

        page.fill("#desk-q", "咖啡")
        page.wait_for_timeout(120)
        assert visible_titles(page) == ["三分钟学会手冲"]
        page.fill("#desk-q", "找不到的词")
        page.wait_for_timeout(120)
        assert visible_titles(page) == []
        assert page.locator("#desk-empty").is_visible()
        page.fill("#desk-q", "")
        page.wait_for_timeout(120)
        assert visible_titles(page) == [
            "早餐店用 AI 理账",
            "还没有数据的视频",
            "三分钟学会手冲",
        ]

        page.locator(".desk-filter-details summary").click()
        page.fill('input[data-desk-metric][data-key="likes"][data-bound="min"]', "10000")
        page.wait_for_timeout(120)
        assert visible_titles(page) == ["早餐店用 AI 理账"]
        page.fill('input[data-desk-metric][data-key="plays"][data-bound="max"]', "100000")
        page.wait_for_timeout(120)
        assert visible_titles(page) == []
        assert page.locator("#desk-empty").is_visible()
        page.fill('input[data-desk-metric][data-key="likes"][data-bound="min"]', "")
        page.fill('input[data-desk-metric][data-key="plays"][data-bound="max"]', "")
        page.wait_for_timeout(120)
        assert page.locator("#rows .desk-item.desk-video:visible").count() == 3

        first = cards.first
        assert first.get_attribute("data-href") == "/d/mmb-baogao/001-v1/index.html"
        first.locator(".video-metrics").click()
        page.wait_for_url("**/d/mmb-baogao/001-v1/index.html", timeout=4000)
        frame = page.frame_locator("iframe")
        assert "拆解报告" in frame.locator("body").inner_text()
        assert errors == [] and external == []

        accounts = context.new_page()
        acc_errors, acc_external = watch(accounts, server.port)
        accounts.goto(f"http://127.0.0.1:{server.port}/chuangzuotai/duibiao-zhanghao?embed=1", wait_until="networkidle")
        assert_copy_clean(accounts.locator("body").inner_text(), "创作台·对标账号浏览器")
        link = accounts.locator('a[href*="/brain/page/duibiao/"]').first
        assert link.count() == 1
        href = link.get_attribute("href") or ""
        assert href
        accounts.goto(f"http://127.0.0.1:{server.port}{href}?embed=1", wait_until="networkidle")
        assert "小美" in accounts.locator("body").inner_text()
        assert acc_errors == [] and acc_external == []
    finally:
        browser.close()
        server.httpd.shutdown()
        server.httpd.server_close()
