"""核心交付物 A（报告、逐字稿、选题页）的真实浏览器交互回归。

用本机 Chrome/Chromium 打开真实生成的交付物：报告打印、逐字稿编辑与复制、选题筛选排序搜索与导出指令。
没有浏览器或 Playwright 时跳过（渲染、自包含、清单与接口另有测试覆盖）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, run_python
from test_baogao import write_md
from test_xuanti import draft as xuanti_draft
from test_xuanti import initialized as xuanti_initialized
from test_xuanti import topic
from test_zhuizigao import initialize as zhuizigao_initialize
from test_zhuizigao import write_draft

REPORT_SCRIPT = REPO_ROOT / "skills" / "fupan" / "mmb-baogao" / "scripts" / "baogao.py"
SCRIPT_SCRIPT = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao" / "scripts" / "zhuizigao.py"
XUANTI_SCRIPT = REPO_ROOT / "skills" / "xuanti" / "mmb-xuanti" / "scripts" / "xuanti.py"


def _open_page(playwright: Any, url: str) -> tuple[Any, Any, list[str]]:
    browser_type = playwright.chromium
    errors: list[str] = []
    for executable in ("/usr/bin/google-chrome", None):
        try:
            browser = browser_type.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            break
        except Exception:  # noqa: BLE001 —— 这台机器没这个浏览器，试下一个
            continue
    else:
        raise RuntimeError("没有可用的 Chrome/Chromium")
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(
        "window.__copied = [];"
        "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {"
        "writeText: function (text) { window.__copied.push(text); return Promise.resolve(); }}});"
    )
    page.goto(url, wait_until="load")
    return browser, page, errors


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


def test_报告页_打印按钮真的调用打印_新主题与指标图表都在(home: Path, tmp_path: Path, playwright: Any) -> None:
    source = write_md(tmp_path)
    result = run_python(REPORT_SCRIPT, str(source), cwd=REPO_ROOT)
    assert result.code == 0, result.output
    html = home / ".mmb" / "deliverables" / "mmb-baogao" / "001-v1" / "index.html"
    browser, page, errors = _open_page(playwright, html.as_uri())
    try:
        assert page.locator("h1").inner_text() == "十一月复盘"
        assert page.locator(".dlv-brand").is_visible()
        assert page.locator(".metric").count() == 2
        assert page.locator("svg").count() >= 2
        page.evaluate("window.__printed = false; window.print = function () { window.__printed = true; };")
        page.locator("#mmb-print").click()
        assert page.evaluate("window.__printed") is True
        assert errors == []
    finally:
        browser.close()


def test_逐字稿页_在线改一节_提交后原文更新_复制修改后的稿子(home: Path, tmp_path: Path, playwright: Any) -> None:
    zhuizigao_initialize(home)
    (home / ".mmb" / "update-check").touch()
    draft_path = write_draft(tmp_path)
    result = run_python(SCRIPT_SCRIPT, "--save", str(draft_path), cwd=REPO_ROOT)
    assert result.code == 0, result.output
    html = home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1" / "index.html"
    browser, page, errors = _open_page(playwright, html.as_uri())
    try:
        assert page.locator(".dlv-brand").is_visible()
        first = page.locator(".beat").first
        first.locator("button[data-edit]").click()
        area = first.locator("textarea.editor")
        assert area.is_visible()
        area.fill("进货账还在手工记？试试这个办法。")
        first.locator("button[data-edit]").click()
        assert "试试这个办法" in first.locator(".beat-body").inner_text()
        assert "试试这个办法" in (first.get_attribute("data-raw") or "")

        page.locator("button[data-copy='beats']").click()
        page.wait_for_timeout(200)
        copied = page.evaluate("window.__copied")
        assert any("试试这个办法" in one for one in copied), copied

        page.locator("button[data-draft]").click()
        page.wait_for_timeout(200)
        copied = page.evaluate("window.__copied")
        draft_message = copied[-1]
        payload = json.loads(draft_message.split("\n\n", 1)[1])
        assert payload["稿号"] == "001"
        assert "试试这个办法" in payload["正文"]
        assert errors == []
    finally:
        browser.close()


def test_选题页_搜索筛选排序勾选导出指令与复制(tmp_path: Path, playwright: Any, home: Path) -> None:
    xuanti_initialized(home)
    (home / ".mmb" / "update-check").touch()
    source = xuanti_draft(
        tmp_path / "选题.json",
        [
            topic(title="小店主用 AI 对进货账", status="待定"),
            topic(title="教小店主用 AI 写朋友圈", status="采纳"),
        ],
    )
    result = run_python(XUANTI_SCRIPT, "--save", str(source), cwd=REPO_ROOT)
    assert result.code == 0, result.output
    html = home / ".mmb" / "deliverables" / "mmb-xuanti" / "001-v1" / "index.html"
    browser, page, errors = _open_page(playwright, html.as_uri())
    try:
        assert page.locator(".dlv-brand").is_visible()
        rows = page.locator("#topics tbody tr")
        assert rows.count() == 2

        page.locator("#search").fill("朋友圈")
        assert page.locator("#topics tbody tr:not([hidden])").count() == 1
        page.locator("#search").fill("")
        assert page.locator("#topics tbody tr:not([hidden])").count() == 2

        page.locator("#status-filter").select_option("采纳")
        assert page.locator("#topics tbody tr:not([hidden])").count() == 1
        page.locator("#status-filter").select_option("")
        assert page.locator("#topics tbody tr:not([hidden])").count() == 2

        page.locator("th[data-sort='title']").click()
        first_title = page.locator("#topics tbody tr").first.locator(".title").inner_text()
        page.locator("th[data-sort='title']").click()
        second_title = page.locator("#topics tbody tr").first.locator(".title").inner_text()
        assert first_title != second_title

        page.locator("tr[data-serial='001'] input.pick-one").check()
        page.locator("button[data-action='采纳']").click()
        assert page.locator("#instruction").input_value() == "把 001 设为采纳"
        assert page.locator("#out").is_visible()
        page.wait_for_timeout(200)
        copied = page.evaluate("window.__copied")
        assert "把 001 设为采纳" in copied, copied
        assert errors == []
    finally:
        browser.close()
