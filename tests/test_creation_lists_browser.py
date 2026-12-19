"""创作台（票 73）真实浏览器回归：选题状态筛选/搜索、逐字稿搜索、版本链接与空态。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean
from test_creation import serve
from test_creation_lists import seed_lists_home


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


def visible_topic_titles(page: Any) -> list[str]:
    titles: list[str] = page.locator("#rows .desk-item.desk-topic:visible h3 a").all_inner_texts()
    return titles


def visible_script_titles(page: Any) -> list[str]:
    titles: list[str] = page.locator("#rows .desk-item.desk-script:visible h3 a").all_inner_texts()
    return titles


def test_选题与逐字稿_筛选搜索_版本链接与真实打开(home: Path, playwright: Any) -> None:
    seed_lists_home(home)
    server = serve(home)
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, server.port)
        page.goto(f"http://127.0.0.1:{server.port}/chuangzuotai/xuanti?embed=1", wait_until="networkidle")
        topics = page.locator("#rows .desk-item.desk-topic")
        assert topics.count() == 3
        assert_copy_clean(page.locator("body").inner_text(), "创作台·选题浏览器")
        page.fill("#desk-q", "咖啡")
        page.wait_for_timeout(120)
        assert visible_topic_titles(page) == ["手冲咖啡入门"]
        page.fill("#desk-q", "")
        page.select_option('select[data-desk-select][data-key="status"]', "采纳")
        page.wait_for_timeout(120)
        assert visible_topic_titles(page) == ["早餐店对账"]
        page.select_option('select[data-desk-select][data-key="status"]', "待定")
        page.wait_for_timeout(120)
        assert visible_topic_titles(page) == ["手冲咖啡入门"]
        page.select_option('select[data-desk-select][data-key="status"]', "")
        page.fill("#desk-q", "找不到的词")
        page.wait_for_timeout(120)
        assert visible_topic_titles(page) == []
        assert page.locator("#desk-empty").is_visible()
        page.fill("#desk-q", "")
        page.wait_for_timeout(120)
        assert page.locator("#rows .desk-item.desk-topic:visible").count() == 3
        first_row = topics.first
        assert first_row.locator("h3 a").get_attribute("href") == "/projects/p001"
        assert first_row.locator("a", has_text="打开选题清单").get_attribute("href") == "/d/mmb-xuanti/001-v2/index.html"
        first_row.locator("h3 a").click()
        page.wait_for_url("**/projects/p001", timeout=4000)
        frame = page.frame_locator("iframe")
        assert "早餐店的一天" in frame.locator("body").inner_text()
        page.go_back(wait_until="networkidle")
        page.locator("#rows .desk-item.desk-topic").first.locator("a", has_text="打开选题清单").click()
        page.wait_for_url("**/d/mmb-xuanti/001-v2/index.html", timeout=4000)
        list_frame = page.frame_locator("iframe")
        assert "内容" in list_frame.locator("body").inner_text()
        assert errors == [] and external == []

        scripts = context.new_page()
        script_errors, script_external = watch(scripts, server.port)
        scripts.goto(f"http://127.0.0.1:{server.port}/chuangzuotai/zhuizigao?embed=1", wait_until="networkidle")
        assert scripts.locator("#rows .desk-item.desk-script").count() == 2
        assert_copy_clean(scripts.locator("body").inner_text(), "创作台·逐字稿浏览器")
        scripts.fill("#desk-q", "手冲")
        scripts.wait_for_timeout(120)
        assert visible_script_titles(scripts) == ["手冲咖啡入门稿"]
        scripts.fill("#desk-q", "")
        scripts.wait_for_timeout(120)
        row = scripts.locator("#rows .desk-item.desk-script").filter(has_text="早餐店对账脚本（改）")
        versions = row.locator(".desk-version")
        assert versions.count() == 2
        assert versions.first.inner_text() == "第 1 版"
        assert versions.last.inner_text() == "第 2 版"
        versions.last.click()
        scripts.wait_for_url("**/d/mmb-zhuizigao/001-v2/index.html", timeout=4000)
        script_frame = scripts.frame_locator("iframe")
        assert "内容" in script_frame.locator("body").inner_text()
        assert script_errors == [] and script_external == []
    finally:
        browser.close()
        server.httpd.shutdown()
        server.httpd.server_close()
