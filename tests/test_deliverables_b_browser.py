"""核心交付物 B（审查页、封面页、文案页）的真实浏览器交互回归。

没有浏览器或 Playwright 时跳过（渲染、自包含、清单与接口另有测试覆盖）。
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, run_python
from test_fabuwenan import initialize as fabu_initialize
from test_fabuwenan import write_copy
from test_shencha import SEGMENTS, KEEPS, REMOVED
from mmb import fengmian, shencha

FABU_SCRIPT = REPO_ROOT / "skills" / "jianji" / "mmb-fabuwenan" / "scripts" / "fabuwenan.py"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


def open_file(playwright: Any, path: Path) -> tuple[Any, Any, list[str]]:
    errors: list[str] = []
    browser_type = playwright.chromium
    for executable in ("/usr/bin/google-chrome", None):
        try:
            browser = browser_type.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        raise RuntimeError("没有可用的 Chrome/Chromium")
    page = browser.new_page(viewport={"width": 1360, "height": 920})
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script(
        "window.__copied = [];"
        "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {"
        "writeText: function (text) { window.__copied.push(text); return Promise.resolve(); }}});"
        "HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };"
    )
    page.goto(path.as_uri(), wait_until="load")
    return browser, page, errors


def test_审查页_筛选_标记_复制回改指令_离线提交展开指令(tmp_path: Path, playwright: Any) -> None:
    page_rows = shencha.rows(SEGMENTS, KEEPS, REMOVED, 1.0)
    html = shencha.render(
        title="《进货账》剪口播审查",
        serial="001",
        version=1,
        source_name=str(tmp_path / "口播.mp4"),
        source_duration=10.0,
        cut_duration=7.5,
        removed_summary=["重复 1 段共 0.5 秒"],
        page_rows=page_rows,
        project=tmp_path / "口播_剪辑",
        script=tmp_path / "scripts" / "jianji.py",
        media_mode="audio",
        source_audio_name="原片音频.m4a",
    )
    folder = tmp_path / "review"
    folder.mkdir()
    target = folder / "index.html"
    target.write_text(html, encoding="utf-8")
    (folder / "剪后音频.m4a").write_bytes(b"fake audio")
    (folder / "原片音频.m4a").write_bytes(b"fake audio")
    browser, page, errors = open_file(playwright, target)
    try:
        assert page.locator(".dlv-brand").is_visible()
        page.locator("button.flt[data-filter='cut']").click()
        assert page.locator("#lines").get_attribute("data-filter") == "cut"
        assert page.locator(".row.cut:visible").count() >= 1
        page.locator("button.flt[data-filter='all']").click()

        first = page.locator(".row.kept").first
        first.locator("button.mark").click(force=True)
        assert "marked" in (first.get_attribute("class") or "")
        assert page.locator("#make").is_enabled()
        page.locator("#make").click()
        assert "amend" in page.locator("#out").inner_text()

        # 已剪行试听原片：原片试听框和播放状态出现
        cut_row = page.locator(".row.cut").first
        cut_row.hover()
        cur = cut_row.locator("button.listen")
        assert cur.is_visible()
        cur.click()
        assert "playing" in (cut_row.get_attribute("class") or "")
        assert "正在试听原片" in page.locator("#orig-label").inner_text()

        # 工作台只读：页面没有提交按钮，标完只能复制回改指令交回对话
        assert page.locator("#submit").count() == 0
        page.locator("#make").click()
        assert page.locator("#outbox").is_visible()
        assert "amend" in page.locator("#out").inner_text()
        assert errors == []
    finally:
        browser.close()


def test_文案页_两版分块_复制标题与全文_行动号召文案(home: Path, tmp_path: Path, playwright: Any) -> None:
    fabu_initialize(home)
    (home / ".mmb" / "update-check").touch()
    source = write_copy(home)
    result = run_python(FABU_SCRIPT, "--save", str(source), cwd=REPO_ROOT)
    assert result.code == 0, result.output
    target = home / ".mmb" / "deliverables" / "mmb-fabuwenan" / "001-v1" / "index.html"
    browser, page, errors = open_file(playwright, target)
    try:
        assert page.locator(".dlv-brand").is_visible()
        assert page.locator(".platform").count() == 2
        body_text = page.locator("body").inner_text()
        assert "行动号召" in body_text and "CTA" not in body_text
        page.get_by_role("button", name="复制标题").first.click()
        page.wait_for_timeout(150)
        copied = page.evaluate("window.__copied")
        assert "小老板AI省人力" in copied, copied
        page.get_by_role("button", name="复制全文").first.click()
        page.wait_for_timeout(150)
        copied = page.evaluate("window.__copied")
        assert any("想学的评论区扣 1" in one for one in copied), copied
        page.get_by_role("button", name="复制行动号召").first.click()
        page.wait_for_timeout(150)
        assert "想学的评论区扣 1" in page.evaluate("window.__copied")[-1]
        assert errors == []
    finally:
        browser.close()


def test_封面页_画廊显示封面图_生图版复制提示词(tmp_path: Path, playwright: Any) -> None:
    platform = fengmian.PLATFORMS["douyin"]
    entry = {
        "方向": "竖",
        "路径": "竖版.png",
        "尺寸": "1080×1440",
        "比例": "3:4",
        "候选": "主标题",
        "标题行": ["小老板也能", "用AI省人力"],
        "标题": "小老板也能用AI省人力",
        "副标题": "三条讲明白",
        "取帧时间": 1.5,
        "版式": "底部",
        "蒙版": 30,
        "三层": True,
    }
    gallery = tmp_path / "gallery"
    gallery.mkdir()
    (gallery / "竖版.png").write_bytes(PNG)
    gallery_html = fengmian.page_html(platform, "《成片》抖音封面", "001", 1, "成片.mp4", [entry], "没检索：试一下")
    (gallery / "index.html").write_text(gallery_html, encoding="utf-8")
    browser, page, errors = open_file(playwright, gallery / "index.html")
    try:
        assert page.locator(".dlv-brand").is_visible()
        image = page.locator(".one img").first
        assert image.evaluate("img => img.complete && img.naturalWidth > 0")
        assert "小老板也能用AI省人力" in page.locator("body").inner_text()
        assert errors == []
    finally:
        browser.close()

    gen_dir = tmp_path / "gen"
    gen_dir.mkdir()
    (gen_dir / "生图.png").write_bytes(PNG)
    prompt = "一张 3:4 的封面，标题是「小老板也能用AI省人力」。"
    generated = fengmian.generated_page("小老板也能用AI省人力", "大字压顶", prompt, "生图.png")
    (gen_dir / "index.html").write_text(generated, encoding="utf-8")
    browser, page, errors = open_file(playwright, gen_dir / "index.html")
    try:
        assert page.locator(".dlv-brand").is_visible()
        assert page.locator("img").first.evaluate("img => img.complete && img.naturalWidth > 0")
        page.locator("#copy").click()
        page.wait_for_timeout(150)
        assert page.evaluate("window.__copied")[-1] == prompt
        assert errors == []
    finally:
        browser.close()

