"""其余交付物（配音、贴片、海报、提词器、三个动画选单、拆解杂志风模板）的真实浏览器交互回归。

没有浏览器或 Playwright 时跳过；渲染、自包含、清单与文案守卫另有测试覆盖。
"""

from __future__ import annotations

import base64
import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean
from helpers import REPO_ROOT, run_python
from test_ticiqi import initialize as ticiqi_initialize
from test_ticiqi import write_script

from mmb import deliverable, haibao, peiyin, ticiqi, tiepian, workbench

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

CANGSHU_SCRIPT = REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-cangshu" / "scripts" / "cangshu_build_picker.py"
OPENFILM_SCRIPT = REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-openfilm" / "scripts" / "build_picker_openfilm.py"
HF_SCRIPT = REPO_ROOT / "skills" / "zhizuo" / "mmb-donghua-hyperframes" / "scripts" / "build_picker_hyperframes.py"
RENDER_SCRIPT = REPO_ROOT / "skills" / "chaijie" / "mmb-chaijie" / "scripts" / "render_editorial_report.py"


@pytest.fixture
def playwright() -> Any:
    try:
        from playwright.sync_api import sync_playwright
    except Exception as error:  # noqa: BLE001
        pytest.skip(f"没装 Playwright：{error}")
    with sync_playwright() as runner:
        yield runner


def launch(playwright: Any, init_script: str = "") -> tuple[Any, Any, list[str]]:
    for executable in ("/usr/bin/google-chrome", None):
        try:
            browser = playwright.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            break
        except Exception:  # noqa: BLE001
            continue
    else:
        raise RuntimeError("没有可用的 Chrome/Chromium")
    errors: list[str] = []
    context = browser.new_context(viewport={"width": 1360, "height": 920})
    context.add_init_script(
        "window.__copied = [];"
        "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {"
        "writeText: function (text) { window.__copied.push(text); return Promise.resolve(); }}});"
        "window.__printed = false; window.print = function () { window.__printed = true; };"
        + init_script
    )
    return browser, context, errors


def test_配音页与贴片页_离线浏览器打开正常(tmp_path: Path, playwright: Any) -> None:
    folder = tmp_path / "peiyin"
    folder.mkdir()
    data = {
        "分段": [
            {
                "段号": "B01",
                "实际秒数": 30.0,
                "情绪": "自然陈述",
                "重音": "关键词稍重",
                "停顿": "逗号处短停",
                "换气": "句间自然换气",
                "文本": "进货账还在手工记？",
            }
        ],
        "实际总时长": 30.0,
    }
    html = peiyin.render_page("小店主用 AI 理账", "配音.wav", data)
    (folder / "index.html").write_text(html, encoding="utf-8")
    (folder / "配音.wav").write_bytes(b"RIFF")
    browser, context, errors = launch(playwright)
    try:
        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((folder / "index.html").as_uri(), wait_until="load")
        assert page.locator(".dlv-brand").is_visible()
        assert page.locator("audio").get_attribute("src") == "配音.wav"
        assert page.locator("tbody tr").count() == 1
        assert "共 1 段" in page.locator("body").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "配音页")
        assert deliverable.self_contained(html, ["配音.wav"]) == []
        assert errors == []
    finally:
        browser.close()

    folder2 = tmp_path / "tiepian"
    folder2.mkdir()
    shot = tiepian.Shot(
        start=0.5,
        end=2.0,
        identifier="sp-img",
        placement="画中画",
        text="说明文字",
        source=tmp_path / "图.png",
        title="街景过渡",
        kind="图片",
    )
    html2 = tiepian.render_page("早餐视频", "成片-贴片.mp4", {"宽": 1080, "高": 1920, "时长": 4.0}, [shot])
    (folder2 / "index.html").write_text(html2, encoding="utf-8")
    (folder2 / "成片-贴片.mp4").write_bytes(b"fake")
    browser, context, errors = launch(playwright)
    try:
        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((folder2 / "index.html").as_uri(), wait_until="load")
        assert page.locator(".dlv-brand").is_visible()
        assert page.locator("video").get_attribute("src") == "成片-贴片.mp4"
        assert page.locator("tbody tr").count() == 1
        assert "街景过渡" in page.locator("body").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "贴片页")
        assert deliverable.self_contained(html2, ["成片-贴片.mp4"]) == []
        assert errors == []
    finally:
        browser.close()


def test_海报页_离线浏览器图片加载与源稿入口(tmp_path: Path, playwright: Any) -> None:
    folder = tmp_path / "poster"
    folder.mkdir()
    (folder / "海报.png").write_bytes(PNG)
    copy = haibao.Copy(kind=haibao.GUEST, name="王杰老师", role="主理人", facts=("年入百万",), point="一句话观点。")
    html = haibao.page_html("王杰老师 海报", "001", 1, copy, ["王杰老师"], haibao.PHOTO_LAYOUT, {"取帧时间": 1.5, "取帧源": "照片.jpg"})
    (folder / "index.html").write_text(html, encoding="utf-8")
    browser, context, errors = launch(playwright)
    try:
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((folder / "index.html").as_uri(), wait_until="load")
        assert page.locator(".dlv-brand").is_visible()
        image = page.locator(".one img").first
        assert image.evaluate("img => img.complete && img.naturalWidth > 0")
        assert page.locator("a[href='源.html']").is_visible()
        assert "第 1 版" in page.locator("body").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "海报页")
        assert errors == []
    finally:
        browser.close()


def test_提词器页_工作台同源资产与编辑保存(tmp_path: Path, playwright: Any) -> None:
    home = tmp_path / "home"
    home.mkdir()
    ticiqi_initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="进货账还在手工记？\n\n让 AI 念给你听。", stage="已定稿")
    ticiqi.import_script(home, REPO_ROOT / "skills" / "zhizuo" / "mmb-ticiqi", "")
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    browser, context, errors = launch(playwright)
    try:
        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 900})
        asset_status: dict[str, int] = {}
        page.on("response", lambda res: asset_status.__setitem__(res.url.split(f"127.0.0.1:{port}")[-1], res.status) if "/assets/mmb-ticiqi/" in res.url else None)
        page.goto(f"http://127.0.0.1:{port}/d/mmb-ticiqi/001-v1/index.html?embed=1", wait_until="networkidle")
        assert page.locator(".dlv-brand").is_visible()
        assert "Make Money Buddy" in page.locator(".dlv-brand").inner_text()
        assert "进货账还在手工记" in page.locator("#scriptReader").inner_text()
        assert asset_status.get("/assets/mmb-ticiqi/netguard.js") == 200
        assert asset_status.get("/assets/mmb-ticiqi/vosk.js") == 200
        before = page.locator("#manualSpeedValue").inner_text()
        page.locator("#fasterButton").click()
        assert int(page.locator("#manualSpeedValue").inner_text()) > int(before)
        page.locator("#editButton").click()
        assert page.locator("#editorDrawer").get_attribute("aria-hidden") == "false"
        page.locator("#scriptInput").fill("新稿第一段。\n\n新稿第二段。")
        page.locator("#saveScriptButton").click()
        page.wait_for_timeout(200)
        assert "新稿第一段" in page.locator("#scriptReader").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "提词器页")
        assert errors == []
    finally:
        browser.close()
        httpd.shutdown()
        httpd.server_close()


def _run_picker(script: Path, args: list[str], home: Path) -> Path:
    out = home / f"{script.stem}.html"
    result = run_python(script, *args, "--home", str(home), "--deliverable", "--out", str(out), cwd=REPO_ROOT)
    assert result.code == 0, result.output
    return out


def test_三个动画选单页_离线浏览器选择并复制指令(tmp_path: Path, playwright: Any) -> None:
    if not (CANGSHU_SCRIPT.exists() and OPENFILM_SCRIPT.exists()):
        pytest.skip("苍述版与 OpenFilm 版已下架，不随包发布；测试快照里没有它们")
    home = tmp_path / "home"
    home.mkdir()
    ctx = home / "ctx.json"
    ctx.write_text(json.dumps({"request": "3:4 知识口播穿插图形段", "brand": "MMB 知识局", "recommended": "dark"}, ensure_ascii=False), encoding="utf-8")
    out1 = _run_picker(CANGSHU_SCRIPT, ["--context", str(ctx)], home)

    ctx2 = home / "ctx2.json"
    ctx2.write_text(json.dumps({"request": "把逐字稿做成带配音字幕的口播动效长片", "brand": "MMB 知识局", "recommended": "paper"}, ensure_ascii=False), encoding="utf-8")
    out2 = _run_picker(OPENFILM_SCRIPT, ["--context", str(ctx2)], home)

    ctx3 = home / "ctx3.json"
    ctx3.write_text(json.dumps({"request": "做一条竖屏产品宣传动画", "content": "三步上手 Make Money Buddy", "brand": "MMB"}, ensure_ascii=False), encoding="utf-8")
    out3 = _run_picker(
        HF_SCRIPT,
        ["--candidates", "hyperframes/ai-chat-reveal,awesome/app-promo,awesome/short-reel,awesome/kpi-dashboard", "--context", str(ctx3)],
        home,
    )

    browser, context, errors = launch(playwright)
    try:
        for path, marker in ((out1, "[MMB-动画·画风]"), (out2, "[MMB-动画·长片]"), (out3, "[MMB-动画·选择]")):
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(path.as_uri(), wait_until="load")
            assert page.locator(".dlv-brand").is_visible()
            cards = page.locator(".card")
            assert cards.count() >= 1
            cards.first.click()
            assert "show" in (page.locator("#sheet").get_attribute("class") or "")
            page.locator("#btn-use").click()
            page.wait_for_timeout(150)
            copied = page.evaluate("window.__copied")
            assert any(marker in one for one in copied), copied
            text = page.locator("body").inner_text()
            assert "苍述" not in text and "OpenFilm" not in text and "HyperFrames" not in text
            assert_copy_clean(text, path.name)
            page.close()
        assert errors == []
    finally:
        browser.close()


def test_拆解杂志风报告_离线浏览器渲染_导航与打印(tmp_path: Path, playwright: Any) -> None:
    spec = importlib.util.spec_from_file_location("mmb_render_editorial_report", RENDER_SCRIPT)
    assert spec is not None and spec.loader is not None
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    model: dict[str, Any] = {
        "title": "小店主用AI理账",
        "deck": "先抛结论再给步骤。",
        "verdict": "开场 3 秒结论前置。",
        "meta": [{"label": "作者", "value": "小美"}],
        "hook": {"name": "结论前置", "insight": "第一句抛判断。", "dimensions": [{"name": "口播钩", "weight": 60}]},
        "beats": [{"time": "0:00–0:04", "title": "全片", "text": "结论前置。"}],
        "formula": ["结论前置", "具体动作"],
        "mechanics": [{"title": "短句", "text": "一句记住。"}],
        "copyable": ["开头给结论"],
        "avoid": ["照抄经历"],
        "transcript": [{"time": "0:00", "text": "先看这一步。"}],
        "interaction_ratio": "1.2",
        "interaction_bars": [{"label": "转发", "value": "9,077", "percent": 80}],
        "scope": "单条拆解。",
    }
    html, _ = renderer.render_html_from_model(model, base_dir=tmp_path)
    folder = tmp_path / "report"
    folder.mkdir()
    target = folder / "index.html"
    target.write_text(html, encoding="utf-8")
    browser, context, errors = launch(playwright)
    try:
        page = context.new_page()
        page.set_viewport_size({"width": 1280, "height": 900})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(target.as_uri(), wait_until="load")
        assert page.locator(".dlv-brand").is_visible()
        assert "小店主用AI理账" in page.locator("h1").inner_text()
        assert page.locator("h2", has_text="先给结论").count() == 1
        assert "公开互动数据之间的关系" in page.locator("body").inner_text()
        page.locator(".print").click()
        assert page.evaluate("window.__printed") is True
        page.locator("a[href='#hook']").click()
        page.locator("#hook").wait_for(state="visible")
        page.locator("details summary").click()
        assert "先看这一步" in page.locator("body").inner_text()
        assert_copy_clean(page.locator("body").inner_text(), "拆解报告")
        assert errors == []
    finally:
        browser.close()
