"""野蛮姐原版杂志风 HTML + PDF 渲染器测试（离线、纯本地 HTML→PDF 不联网）。"""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, run_python
from copy_guard import assert_copy_clean, visible_text
from mmb import deliverable

RENDER_SCRIPT = REPO_ROOT / "skills" / "chaijie" / "mmb-chaijie" / "scripts" / "render_editorial_report.py"
TEMPLATE_PATH = REPO_ROOT / "skills" / "chaijie" / "mmb-chaijie" / "assets" / "report-template-v1.html"

# 1x1 有效 PNG（本地测试用，零外部依赖）
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


def _load_renderer() -> Any:
    spec = importlib.util.spec_from_file_location("mmb_render_editorial_report", RENDER_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _has_playwright_and_chrome() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    mod = _load_renderer()
    return mod.find_chrome() is not None


def _sample_model(tmp_path: Path, *, visual_system: Any | None = None) -> dict[str, Any]:
    frame = tmp_path / "hook.png"
    frame.write_bytes(TINY_PNG)
    board = tmp_path / "contact-sheet.png"
    board.write_bytes(TINY_PNG)
    model: dict[str, Any] = {
        "title": "小店主用AI理账：三步把账本算明白",
        "platform": "douyin",
        "platform_label": "抖音",
        "content_id": "7674476723324547065",
        "source_url": "https://www.douyin.com/video/7674476723324547065",
        "eyebrow": "Content Teardown · 抖音",
        "deck": "一条固定机位口播视频，通过结论前置、三步演示与轻 CTA 完成转化。",
        "meta": [
            {"label": "作者", "value": "小美"},
            {"label": "时长", "value": "40.2 秒"},
            {"label": "画幅", "value": "720 × 1280"},
        ],
        "metrics": [
            {"label": "点赞", "value": "3,409", "note": "公开页面数据"},
            {"label": "收藏", "value": "3,315", "note": "接近点赞量"},
            {"label": "转发", "value": "9,077", "note": "约为点赞量 2.66 倍"},
            {"label": "评论", "value": "337", "note": "公开页面数据"},
        ],
        "highlight_metric": 2,
        "overview_intro": "这条视频靠口播判断与画面贴片双轮驱动。",
        "verdict": "先抛结论拦住动作，再给三个能当场照做的步骤，最后留一句轻 CTA。",
        "summary_cards": [
            {"label": "传播资产", "title": "结论前置判断句", "text": "前三秒直击痛点。"},
            {"label": "画面系统", "title": "中近景 + 步骤卡", "text": "手机端字号清晰可读。"},
            {"label": "转化机制", "title": "收藏驱动转发", "text": "步骤可执行性强。"},
        ],
        "evidence_intro": "开场、中段与收尾三帧完整支撑核心判断。",
        "evidence": [
            {"image": "hook.png", "alt": "开场 0-3 秒", "title": "0–3 秒开场帧", "caption": "真人直视镜头抛出结论。"},
            {"image": "hook.png", "alt": "中段步骤", "title": "中段演示", "caption": "叠加步骤贴片卡。"},
            {"image": "hook.png", "alt": "结尾收束", "title": "结尾收束", "caption": "轻 CTA 引导点赞关注。"},
        ],
        "visual_system": visual_system
        if visual_system is not None
        else {
            "intro": "真人中近景叠加高亮步骤卡，画面层级清晰。",
            "stats": [{"value": "4 处", "label": "镜头硬切", "note": "按段落节奏切换"}],
            "layers": [{"index": "L01", "name": "真人中近景", "role": "建立信任感"}],
            "devices": [{"time": "0:03–0:15", "name": "三步编号卡", "purpose": "拆解动作", "structure": "白底黑字大标题"}],
            "rhythm": [{"time": "0:00–0:03", "base": "固定中近景", "change": "高亮标题弹出", "information": "定调拦人"}],
            "best_practices": [
                {"status": "good", "name": "视觉层级", "verdict": "主次字号分明", "action": "保留两级字号"},
                {"status": "watch", "name": "底部安全区", "verdict": "字幕偏低", "action": "上移到画幅 22% 以上"},
            ],
        },
        "hook": {
            "intro": "四维钩子权重为分析判断。",
            "name": "结论前置 + 痛点钩",
            "insight": "口播抛结论，文字贴片同步放大关键词。",
            "badge": "Voice-led · Text-amplified",
            "dimensions": [
                {"name": "口播钩", "weight": 45, "note": "第一句定调"},
                {"name": "文字钩", "weight": 30, "note": "大字标题贴片"},
                {"name": "视觉钩", "weight": 20, "note": "真人眼神直视"},
                {"name": "剧情钩", "weight": 5, "note": "步骤递进"},
            ],
        },
        "structure_title": "40 秒结构",
        "structure_intro": "三个节拍直奔动作。",
        "beats": [
            {"time": "0:00–0:03", "title": "结论前置", "text": "直接拦住低效动作。"},
            {"time": "0:03–0:32", "title": "三步演示", "text": "一步步展示怎么用 AI 记账。"},
            {"time": "0:32–0:40", "title": "轻 CTA 收尾", "text": "引导点赞收藏。"},
        ],
        "evidence_trace": [
            {
                "claim": "开场直接拦住观众",
                "time": "0:00–0:03",
                "transcript": "先别急着做内容，先看这一步。",
                "visual": "人物居中直视镜头 + 顶部大字",
                "confidence": "高",
            }
        ],
        "formula_title": "可复用内容公式",
        "formula_intro": "三步骨架直接照抄结构。",
        "formula": ["结论前置", "痛点自查", "三步实操", "轻 CTA"],
        "quote": "先别急着做内容，先看这一步。",
        "mechanics_title": "为什么有效",
        "mechanics_intro": "句子短、动作实、无废话。",
        "mechanics": [
            {"title": "结论前置", "text": "前 3 秒把最大收益说透。"},
            {"title": "具体步骤", "text": "观众看完马上能照做，拉高收藏率。"},
        ],
        "storyboard": {
            "image": "contact-sheet.png",
            "alt": "全片关键帧联系单",
            "intro": "全片以固定中近景为主。",
            "notes": [{"label": "景别", "text": "固定中近景，构图居中。"}],
        },
        "replicate_intro": "学结构与贴片语法，换成自己的业务案例。",
        "copyable": ["第一句直接给结论", "中段用编号贴片拆步骤"],
        "avoid": ["照搬对方具体营业额数字"],
        "cost": [{"label": "拍摄", "value": "低：单人固定机位"}],
        "transcript_intro": "按转写时间戳分段整理。",
        "transcript": [
            {"time": "0:00", "text": "先别急着做内容，先看这一步。"},
            {"time": "0:32", "text": "觉得有用就点赞关注。"},
        ],
        "scope_intro": "单条内容拆解，不做账号诊断。",
        "scope": "公开互动量不等于播放量或商业表现。",
        "method": "由 Make Money Buddy（MMB）拆解引擎生成，采用杂志风视觉拆解模板。",
    }
    return model


# ---- 原版文件名与缩放比例单测（完整沿用野蛮姐测试）----


def test_pdf_文件名保留中文与符号() -> None:
    mod = _load_renderer()
    filename = mod.report_pdf_filename(
        {
            "title": "谢胜子‖觉醒之夜【01前夕】",
            "platform_label": "小红书",
            "content_id": "6ace43cd000000001801b980",
        }
    )
    assert filename == "谢胜子‖觉醒之夜【01前夕】-内容拆解.pdf"


def test_pdf_文件名替换跨平台非法字符() -> None:
    mod = _load_renderer()
    filename = mod.report_pdf_filename(
        {
            "title": " 一只猫:创业/选择? ",
            "platform_label": "抖音",
            "content_id": "123",
        }
    )
    assert filename == "一只猫-创业-选择-内容拆解.pdf"


def test_pdf_空标题退回平台与内容ID() -> None:
    mod = _load_renderer()
    filename = mod.report_pdf_filename(
        {"title": "", "platform_label": "视频号", "content_id": "AbC123"}
    )
    assert filename == "视频号-AbC123-内容拆解.pdf"


def test_pdf_默认路径规则() -> None:
    mod = _load_renderer()
    html = Path("/tmp/output/reports/xiaohongshu-note/teardown-v1.html")
    pdf = mod.default_pdf_output(
        html,
        {"title": "测试标题", "platform_label": "小红书", "content_id": "note"},
    )
    assert pdf.resolve() == Path("/tmp/output/pdf/xiaohongshu-note/测试标题-内容拆解.pdf").resolve()


def test_pdf_长报告自动用75缩放_短报告用85缩放() -> None:
    mod = _load_renderer()
    long_model = {
        "beats": [{"time": str(index)} for index in range(8)],
        "mechanics": [],
        "transcript": [],
    }
    assert mod.choose_pdf_scale(long_model) == 0.75

    short_model = {
        "beats": [{"time": "0-10s"}],
        "mechanics": [{"title": "一点"}],
        "transcript": [{"text": "短逐字稿"}],
    }
    assert mod.choose_pdf_scale(short_model) == 0.85


# ---- 三项加固单测：三系统浏览器查找、Linux --no-sandbox、visual_system 数组兜底 ----


def test_跨三系统查找_chrome_与_Linux_no_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _load_renderer()
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\demo\AppData\Local")
    joined = " ".join(mod.chrome_candidates())
    assert "/usr/bin/google-chrome" in joined
    assert "/Applications/Google Chrome.app" in joined
    assert "chrome.exe" in joined.lower()
    assert "msedge.exe" in joined.lower()

    monkeypatch.setattr(mod.sys, "platform", "linux")
    assert "--no-sandbox" in mod._launch_args_for_platform()


def test_visual_system_非数组字段自动兜底为数组(tmp_path: Path) -> None:
    mod = _load_renderer()
    broken_vs = {
        "intro": "固定中近景口播",
        "stats": "全片 4 次硬切",
        "layers": None,
        "devices": {"time": "0:03", "name": "痛点卡", "purpose": "定调", "structure": "大字"},
        "rhythm": "每 5 秒一换词",
        "best_practices": None,
    }
    model = _sample_model(tmp_path, visual_system=broken_vs)
    html, prepared = mod.render_html_from_model(
        model, base_dir=tmp_path, template_path=TEMPLATE_PATH
    )

    vs = prepared["visual_system"]
    for key in ("stats", "layers", "devices", "rhythm", "best_practices"):
        assert isinstance(vs[key], list), f"{key} 必须是数组"
    assert len(vs["stats"]) == 1
    assert vs["layers"] == []
    assert len(vs["devices"]) == 1
    assert len(vs["rhythm"]) == 1
    assert vs["best_practices"] == []
    assert deliverable.self_contained(html) == []


def test_skip_pdf_生成完整自包含杂志风_HTML_图片内嵌_data_URI(tmp_path: Path) -> None:
    model = _sample_model(tmp_path)
    model_path = tmp_path / "report-model-v1.json"
    model_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    html_out = tmp_path / "teardown-v1.html"

    result = run_python(RENDER_SCRIPT, str(model_path), "--output", str(html_out), "--skip-pdf")

    assert result.code == 0, result.output
    payload = json.loads(result.output)
    assert payload["pdf"] is None
    assert payload["pdf_skipped"] is True
    assert html_out.is_file()
    html = html_out.read_text(encoding="utf-8")
    assert "TEARDOWN" in html
    assert "画面系统与贴片语法" in html
    assert "data:image/png;base64," in html
    assert "小店主用AI理账：三步把账本算明白" in html
    assert deliverable.self_contained(html) == []


@pytest.mark.skipif(not _has_playwright_and_chrome(), reason="当前环境缺少 Playwright 或本机 Chrome")
def test_真无头_Chrome_本地HTML转真实PDF_无JS报错不空白且大于15KB(tmp_path: Path) -> None:
    # 故意把 visual_system 几个子字段写成字符串/None，验证兜底后在真 Chrome 里零 JS 报错、不空白、出真 PDF！
    broken_vs = {
        "intro": "固定中近景 + 顶部关键词卡",
        "stats": "全片 4 处硬切",
        "layers": None,
        "devices": "三步编号贴片卡",
        "rhythm": [{"time": "0:00–0:03", "base": "中近景", "change": "弹标题", "information": "定调"}],
        "best_practices": "保持两档字号层级",
    }
    model = _sample_model(tmp_path, visual_system=broken_vs)
    model_path = tmp_path / "report-model-v1.json"
    model_path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
    html_out = tmp_path / "teardown-v1.html"

    result = run_python(RENDER_SCRIPT, str(model_path), "--output", str(html_out))

    assert result.code == 0, result.output
    payload = json.loads(result.output)
    assert payload["pdf"] is not None
    pdf_path = Path(payload["pdf"])
    assert pdf_path.is_file()
    assert pdf_path.name == "小店主用AI理账：三步把账本算明白-内容拆解.pdf"
    pdf_bytes = pdf_path.read_bytes()
    assert pdf_bytes.startswith(b"%PDF-"), "输出不是合法 PDF 文件头"
    assert len(pdf_bytes) > 15 * 1024, f"PDF 体积过小：{len(pdf_bytes)} bytes"

    # 同时用真 Chrome 检查本地 HTML 渲染无 JS 报错且 DOM 非空白（纯本地 file://，零联网）
    from playwright.sync_api import sync_playwright

    mod = _load_renderer()
    page_errors: list[str] = []
    launch_args = ["--no-sandbox", "--disable-setuid-sandbox"] if sys.platform.startswith("linux") else []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=mod.find_chrome(), headless=True, args=launch_args)
        try:
            page = browser.new_page(viewport={"width": 1200, "height": 900})
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.goto(html_out.resolve().as_uri(), wait_until="load")
            rendered_h1 = page.locator("h1").inner_text()
            verdict_text = page.locator(".verdict").inner_text()
            vs_visible = page.locator("#visual-system").count()
        finally:
            browser.close()

    assert page_errors == [], f"渲染页面出现 JS 报错：{page_errors}"
    assert "小店主用AI理账" in rendered_h1
    assert "先抛结论" in verdict_text
    assert vs_visible == 1


def test_拆解报告新视觉_共享设计系统自包含_可见文字通过文案守卫(tmp_path: Path) -> None:
    model = {
        "title": "小店主用AI理账",
        "deck": "先抛结论再给步骤。",
        "verdict": "开场 3 秒结论前置。",
        "hook": {"name": "结论前置", "insight": "第一句抛判断。", "dimensions": [{"name": "口播钩", "weight": 60}]},
        "beats": [{"time": "0:00–0:04", "title": "全片", "text": "结论前置。"}],
        "formula": ["结论前置", "具体动作"],
        "mechanics": [{"title": "短句", "text": "一句记住。"}],
        "copyable": ["开头给结论"],
        "avoid": ["照抄经历"],
        "transcript": [{"time": "0:00", "text": "先看这一步。"}],
        "scope": "单条拆解。",
        "interaction_ratio": "1.2",
    }
    html, _ = _load_renderer().render_html_from_model(model, base_dir=tmp_path)

    assert 'class="dlv-bar topbar"' in html and "data:font/woff2;base64," in html
    for color in ("#17220F", "#4E6A1C", "#E8B02E", "#D45A2C", "#2B7A72", "#F4EFDF"):
        assert color in html
    for old in ("#cf4b35", "#315b4c", "#f4f0e7", "#20221e"):
        assert old not in html
    assert deliverable.self_contained(html) == []
    text = visible_text(html)
    assert "Make Money Buddy" in text and "短视频内容拆解" in text
    assert "公开互动数据之间的关系" in html
    assert_copy_clean(text, "拆解报告")
