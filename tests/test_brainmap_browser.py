"""大脑星图（票 71）的真实浏览器回归：3D、无 WebGL 的 2D 降级、筛选、详情、交互与壳内同步。

没有浏览器或 Playwright 时跳过；服务端图数据、页面文案与路由另有 tests/test_brainmap.py 覆盖。
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Iterator

import pytest
from copy_guard import assert_copy_clean
from helpers import REPO_ROOT
from test_brainmap import seed_graph_home, write_page

from mmb import fengmian, workbench

NO_WEBGL = """
Object.defineProperty(window, 'WebGLRenderingContext', { configurable: true, value: undefined });
const __origGetContext = HTMLCanvasElement.prototype.getContext;
HTMLCanvasElement.prototype.getContext = function(type) {
  if (String(type).toLowerCase().indexOf('webgl') >= 0) { return null; }
  return __origGetContext.apply(this, arguments);
};
"""


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


@pytest.fixture
def server(home: Path) -> Iterator[tuple[int, workbench.WorkbenchServer]]:
    seed_graph_home(home)
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield httpd.server_address[1], httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def launch(playwright: Any, no_webgl: bool = False) -> tuple[Any, Any]:
    local_chrome = fengmian.find_browser()
    for executable in dict.fromkeys(("/usr/bin/google-chrome", local_chrome, None)):
        try:
            browser = playwright.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        raise RuntimeError("没有可用的 Chrome/Chromium")
    context = browser.new_context(viewport={"width": 1440, "height": 980})
    if no_webgl:
        context.add_init_script(NO_WEBGL)
    return browser, context


def watch(page: Any, port: int) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    external: list[str] = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda request: external.append(request.url) if not request.url.startswith(f"http://127.0.0.1:{port}/") else None)
    return errors, external


def painted_2d(page: Any) -> int:
    return int(
        page.evaluate(
            """() => {
              const c = document.querySelector('.graph-2d-canvas');
              if (!c) { return 0; }
              const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
              let n = 0;
              for (let i = 3; i < d.length; i += 4) { if (d[i] > 0) { n++; } }
              return n;
            }"""
        )
    )


def test_星图_3D_筛选_面板_缩放与文案守卫(server: tuple[int, workbench.WorkbenchServer], playwright: Any) -> None:
    port, _ = server
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, port)
        page.emulate_media(reduced_motion="no-preference")
        page.goto(f"http://127.0.0.1:{port}/brain?embed=1", wait_until="networkidle")
        page.wait_for_function("document.body.getAttribute('data-mode') === '3d'", timeout=8000)
        page.wait_for_timeout(600)
        page.wait_for_function("document.querySelector('#graph').getAttribute('data-auto-rotate') === '1'")
        assert "星图缓缓转动" in page.locator(".graph-hint").inner_text()
        body = page.locator("body").inner_text()
        assert page.locator("body").get_attribute("data-mode") == "3d"
        assert page.locator("#graph canvas").count() == 1
        assert page.locator(".nlabel").count() >= 2
        assert page.locator(".media-chip").count() == 4
        assert "大脑星图 · 全部" in body and "早餐店的一天" in body
        assert_copy_clean(body, "3D 大脑星图")

        page.locator('.filter-row .chip[data-type="sucai"]').click()
        page.wait_for_function("document.body.getAttribute('data-filter') === 'sucai'", timeout=4000)
        assert "大脑星图 · 素材库" in page.locator("#page-title").inner_text()
        assert page.locator(".media-chip").count() == 4
        assert "type=sucai" in page.url
        assert_copy_clean(page.locator("body").inner_text(), "3D 素材库筛选")

        page.locator(".media-chip[data-id]").first.click()
        page.wait_for_selector("#panel.open", timeout=4000)
        assert page.locator("#graph").get_attribute("data-auto-rotate") == "0"
        panel = page.locator("#panel").inner_text()
        assert page.locator("#p-title").inner_text() == "早餐制作"
        assert page.locator("#p-open").get_attribute("href") == "/brain/sucai/sp-0000000001"
        assert page.locator("#p-preview img").count() == 1
        assert "画面 / 口播文字" in panel
        assert_copy_clean(panel, "3D 素材详情")
        page.locator("#p-close").click()
        page.wait_for_timeout(5500)
        assert page.locator("#graph").get_attribute("data-auto-rotate") == "1"

        page.locator('.filter-row .chip[data-type="all"]').click()
        page.wait_for_function("document.body.getAttribute('data-filter') === 'all'", timeout=4000)
        page.locator("#core-halo").click()
        page.wait_for_selector("#panel.open", timeout=4000)
        assert page.locator("#p-title").inner_text() == "我的大脑"
        assert page.locator("#p-open").inner_text().strip() == "回到全图"
        assert_copy_clean(page.locator("#panel").inner_text(), "3D 中心详情")
        page.locator("#p-close").click()

        before = page.locator("#graph canvas").screenshot()
        page.locator("#zoom-in").click()
        page.wait_for_timeout(400)
        page.mouse.move(720, 500)
        page.mouse.down()
        page.mouse.move(820, 500, steps=6)
        page.mouse.up()
        page.wait_for_timeout(300)
        after = page.locator("#graph canvas").screenshot()
        assert before != after
        assert errors == [] and external == []
    finally:
        browser.close()


def test_星图_无WebGL自动2D_点击项目与素材筛选(server: tuple[int, workbench.WorkbenchServer], playwright: Any) -> None:
    port, _ = server
    browser, context = launch(playwright, no_webgl=True)
    try:
        page = context.new_page()
        errors, external = watch(page, port)
        page.goto(f"http://127.0.0.1:{port}/brain?embed=1", wait_until="networkidle")
        page.wait_for_function("document.body.getAttribute('data-mode') === '2d'", timeout=8000)
        page.wait_for_timeout(900)
        assert page.locator(".graph-2d-canvas").count() == 1
        assert painted_2d(page) > 1000
        assert page.locator(".nlabel").count() >= 2
        assert page.locator(".media-chip").count() == 4
        assert "大脑星图 · 全部" in page.locator("#page-title").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "2D 大脑星图")

        hub = page.locator(".nlabel.hub").first
        box = hub.bounding_box()
        assert box is not None
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2 + 16)
        page.wait_for_selector("#panel.open", timeout=4000)
        assert page.locator("#p-title").inner_text() == "早餐店的一天"
        assert page.locator("#p-open").get_attribute("href") == "/projects/p001"
        assert_copy_clean(page.locator("#panel").inner_text(), "2D 项目详情")
        page.locator("#p-close").click()

        page.locator('.filter-row .chip[data-type="sucai"]').click()
        page.wait_for_function("document.body.getAttribute('data-filter') === 'sucai'", timeout=4000)
        page.wait_for_timeout(300)
        assert "大脑星图 · 素材库" in page.locator("#page-title").inner_text()
        assert page.locator(".media-chip").count() == 4
        assert painted_2d(page) > 1000

        page.locator(".media-chip[data-id]").first.click()
        page.wait_for_selector("#panel.open", timeout=4000)
        assert page.locator("#p-title").inner_text() == "早餐制作"
        assert page.locator("#p-preview img").count() == 1
        assert page.locator("#p-open").get_attribute("href") == "/brain/sucai/sp-0000000001"
        assert_copy_clean(page.locator("#panel").inner_text(), "2D 素材详情")
        page.locator("#p-close").click()

        before = page.locator(".graph-2d-canvas").screenshot()
        canvas_box = page.locator(".graph-2d-canvas").bounding_box()
        assert canvas_box is not None
        page.mouse.move(canvas_box["x"] + canvas_box["width"] / 2, canvas_box["y"] + canvas_box["height"] / 2)
        page.mouse.wheel(0, -500)
        page.wait_for_timeout(300)
        page.mouse.down()
        page.mouse.move(canvas_box["x"] + canvas_box["width"] / 2 + 70, canvas_box["y"] + canvas_box["height"] / 2, steps=5)
        page.mouse.up()
        page.wait_for_timeout(300)
        after = page.locator(".graph-2d-canvas").screenshot()
        assert before != after
        assert errors == [] and external == []
    finally:
        browser.close()


def test_工作台壳_大脑筛选同步顶部面包屑(
    server: tuple[int, workbench.WorkbenchServer], playwright: Any
) -> None:
    port, _ = server
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, port)
        page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
        page.locator(".nav-main", has_text="大脑").first.click()
        page.wait_for_timeout(1600)
        frame = page.frame_locator("iframe")
        frame.locator('.filter-row .chip[data-type="sucai"]').click()
        page.wait_for_function("document.getElementById('where').textContent === '大脑 · 素材库'", timeout=4000)
        assert page.locator("iframe").get_attribute("src") == "/brain?embed=1"
        assert_copy_clean(page.locator("#where").inner_text(), "壳面包屑")
        assert errors == [] and external == []
    finally:
        browser.close()


def test_空大脑星图_正式空态不加载图库(home: Path, playwright: Any) -> None:
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    browser, context = launch(playwright)
    try:
        page = context.new_page()
        errors, external = watch(page, port)
        page.goto(f"http://127.0.0.1:{port}/brain?embed=1", wait_until="networkidle")
        body = page.locator("body").inner_text()
        assert "大脑里还没有内容" in body
        assert page.locator('script[src*="3d-force-graph"]').count() == 0
        assert page.locator("canvas").count() == 0
        assert_copy_clean(body, "空大脑星图")
        assert errors == [] and external == []
    finally:
        browser.close()
        httpd.shutdown()
        httpd.server_close()


def test_百条级星图_2D加载与筛选交互(home: Path, playwright: Any) -> None:
    seed_graph_home(home)
    for index in range(110):
        write_page(home, f"ziliao/批量记录{index:03d}.md", {"标题": f"资料记录 {index:03d}", "更新": "2026-12-12"})
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    browser, context = launch(playwright, no_webgl=True)
    try:
        page = context.new_page()
        errors, external = watch(page, port)
        page.goto(f"http://127.0.0.1:{port}/brain?embed=1", wait_until="networkidle")
        page.wait_for_function("document.body.getAttribute('data-mode') === '2d'", timeout=15000)
        page.wait_for_timeout(900)
        stats = page.evaluate(
            """() => {
              const d = JSON.parse(document.getElementById('graph-data').textContent);
              return {total: d.stats.total, classes: d.stats.classes, projects: d.stats.projects,
                      nodes: d.nodes.length, links: d.links.length};
            }"""
        )
        assert stats == {"total": 123, "classes": 8, "projects": 1, "nodes": 124, "links": 12}
        assert painted_2d(page) > 5000
        assert_copy_clean(page.locator("body").inner_text(), "百条级 2D 星图")

        page.locator('.filter-row .chip[data-type="ziliao"]').click()
        page.wait_for_function("document.body.getAttribute('data-filter') === 'ziliao'", timeout=4000)
        page.wait_for_timeout(300)
        assert "大脑星图 · 知道的事" in page.locator("#page-title").inner_text()
        assert painted_2d(page) > 5000

        page.locator('.filter-row .chip[data-type="sucai"]').click()
        page.wait_for_function("document.body.getAttribute('data-filter') === 'sucai'", timeout=4000)
        assert "大脑星图 · 素材库" in page.locator("#page-title").inner_text()
        assert page.locator(".media-chip").count() == 4
        assert errors == [] and external == []
    finally:
        browser.close()
        httpd.shutdown()
        httpd.server_close()
