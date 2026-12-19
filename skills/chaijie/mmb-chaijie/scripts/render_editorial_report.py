#!/usr/bin/env python3
"""Render paired HTML and PDF teardown reports from a JSON report model."""

from __future__ import annotations

import argparse
import base64
import copy
import json
import mimetypes
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Any, NoReturn

PDF_SUFFIX = "-内容拆解.pdf"
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
VISUAL_SYSTEM_ARRAY_KEYS = (
    "stats",
    "layers",
    "devices",
    "rhythm",
    "best_practices",
)
DEFAULT_TEMPLATE = Path(__file__).resolve().parent.parent / "assets" / "report-template-v1.html"

PDF_PRINT_CSS = """
@media print {
  @page { size: A4; margin: 13mm; }
  html, body { background: #fff !important; }
  .page { background: transparent !important; }
  .hero { padding: 7mm 0 4mm !important; }
  section { padding: 4mm 0 !important; break-inside: auto !important; }
  .section-head { margin-bottom: 16px !important; break-after: avoid-page !important; }
  h1, h2, h3 { break-after: avoid-page; }
  .pdf-keep-group, .verdict, .summary, .evidence-grid, .hook-layout,
  .signal-layout, .timeline, .formula, .storyboard, .compare,
  .scope { break-inside: avoid-page; }
  .timeline::before { top: 18px !important; bottom: 18px !important; }
  .beat {
    padding: 8px 0 !important;
    break-inside: avoid-page !important;
  }
  .beat-copy { padding-bottom: 10px !important; }
  .beat-copy h3 {
    margin-bottom: 2px !important;
    font-size: 18px !important;
  }
  .beat-copy p { font-size: 13px !important; }
  #structure .section-head { margin-bottom: 8px !important; }
  #structure .beat {
    padding: 5px 0 !important;
    break-inside: avoid-page !important;
  }
  #structure .beat-copy { padding-bottom: 6px !important; }
  #structure .beat-copy h3 {
    margin-bottom: 1px !important;
    font-size: 17px !important;
  }
  #structure .beat-copy p { font-size: 12px !important; }
  .mechanics { gap: 10px !important; }
  .mechanics { break-inside: auto !important; }
  .mechanic { padding: 18px !important; break-inside: avoid-page !important; }
  .mechanic-number { font-size: 32px !important; }
  .mechanic h3 { margin: 7px 0 4px !important; font-size: 19px !important; }
  .mechanic p { font-size: 12px !important; line-height: 1.5 !important; }
  #replicate { padding-top: 2mm !important; padding-bottom: 2mm !important; }
  #replicate .section-head { margin-bottom: 10px !important; }
  #replicate .compare-panel { padding: 18px !important; }
  #replicate .compare-panel h3 { margin-bottom: 8px !important; font-size: 20px !important; }
  #replicate ul.clean li { padding-top: 6px !important; padding-bottom: 6px !important; }
  .pdf-cost-group { break-inside: avoid-page !important; }
  #replicate .trace-intro { margin-top: 0 !important; margin-bottom: 10px !important; }
  #replicate .cost-grid { gap: 8px !important; margin-top: 10px !important; }
  #replicate .cost-card { padding: 14px !important; }
  #transcript { padding-top: 2mm !important; padding-bottom: 1mm !important; }
  #transcript .section-head { margin-bottom: 8px !important; }
  #transcript summary { padding: 10px 20px !important; }
  #transcript .transcript { padding: 0 20px 10px !important; }
  #transcript .transcript p {
    padding: 11px 0 !important;
    font-size: 20px !important;
    line-height: 1.85 !important;
    break-inside: avoid-page !important;
  }
  #transcript details {
    border: 0 !important;
    border-radius: 0 !important;
    background: transparent !important;
    break-inside: auto !important;
  }
  #transcript details summary {
    border-bottom: 1px solid rgba(32, 34, 30, .14) !important;
  }
  #scope { padding: 0 !important; }
  #scope .section-head { margin-bottom: 6px !important; }
  #scope h2 { font-size: 36px !important; }
  #scope .scope {
    padding: 14px 18px !important;
    font-size: 12px !important;
    line-height: 1.55 !important;
  }
  footer { padding: 3mm 0 0 !important; background: transparent !important; }
}
"""
PDF_LAYOUT_SCRIPT = """
() => {
  const atomic = [
    '.verdict', '.summary', '.evidence-grid', '.hook-layout',
    '.signal-layout', '.timeline', '.formula', '.storyboard',
    '.compare', '.visual-stats', 'details', '.scope'
  ].join(',');
  document.querySelectorAll('section').forEach(section => {
    if (section.id === 'transcript') return;
    const head = section.querySelector(':scope > .section-head');
    const first = head?.nextElementSibling;
    if (!head || !first || !first.matches(atomic)) return;
    const group = document.createElement('div');
    group.className = 'pdf-keep-group';
    section.insertBefore(group, head);
    group.append(head, first);
  });
  const replicate = document.querySelector('#replicate');
  const intro = replicate?.querySelector(':scope > .trace-intro');
  const costs = replicate?.querySelector(':scope > .cost-grid');
  if (intro && costs) {
    const group = document.createElement('div');
    group.className = 'pdf-cost-group';
    replicate.insertBefore(group, intro);
    group.append(intro, costs);
  }
}
"""


def fail(message: str) -> NoReturn:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(2)


def chrome_candidates(explicit: str | None = None) -> list[str]:
    """Return cross-platform Chrome/Edge/Chromium candidates across Linux, macOS, and Windows."""
    raw: list[str | None] = [
        explicit,
        os.environ.get("CHROME_BIN"),
        # macOS
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        # Linux
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/microsoft-edge",
        # Windows system-wide Chrome / Edge
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        raw.extend(
            [
                os.path.join(local_app, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(local_app, "Microsoft", "Edge", "Application", "msedge.exe"),
            ]
        )
    raw.extend(
        [
            shutil.which("google-chrome"),
            shutil.which("google-chrome-stable"),
            shutil.which("chromium"),
            shutil.which("chromium-browser"),
            shutil.which("chrome"),
            shutil.which("msedge"),
            shutil.which("microsoft-edge"),
        ]
    )
    return [candidate for candidate in raw if candidate]


def find_chrome(explicit: str | None = None) -> str | None:
    for candidate in chrome_candidates(explicit):
        if Path(candidate).is_file():
            return str(Path(candidate))
    return None


def _coerce_visual_item(key: str, item: Any, index: int) -> dict[str, Any]:
    if isinstance(item, dict):
        return dict(item)
    text = str(item or "").strip()
    if key == "stats":
        return {"value": text, "label": f"指标 {index}", "note": ""}
    if key == "layers":
        return {"index": f"L{index:02d}", "name": text, "role": ""}
    if key == "devices":
        return {"time": "", "name": text, "purpose": "", "structure": ""}
    if key == "rhythm":
        return {"time": "", "base": text, "change": "", "information": ""}
    return {"status": "good", "name": text, "verdict": "", "action": ""}


def _coerce_visual_array(key: str, raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if isinstance(raw, list):
        items: list[dict[str, Any]] = []
        for index, item in enumerate(raw, start=1):
            if isinstance(item, dict):
                items.append(dict(item))
            elif str(item or "").strip():
                items.append(_coerce_visual_item(key, item, index))
        return items
    if isinstance(raw, dict):
        return [dict(raw)]
    if isinstance(raw, str):
        text = raw.strip()
        return [_coerce_visual_item(key, text, 1)] if text else []
    return []


def normalize_visual_system(model: dict[str, Any]) -> dict[str, Any]:
    """Ensure visual_system's five subfields are always arrays so template JS never throws."""
    vs = model.get("visual_system")
    if vs is None:
        return model
    if isinstance(vs, str):
        text = vs.strip()
        if not text:
            model.pop("visual_system", None)
            return model
        normalized: dict[str, Any] = {"intro": text}
    elif isinstance(vs, dict):
        normalized = dict(vs)
    else:
        model.pop("visual_system", None)
        return model

    for key in VISUAL_SYSTEM_ARRAY_KEYS:
        normalized[key] = _coerce_visual_array(key, normalized.get(key))
    model["visual_system"] = normalized
    return model


def load_model(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"Report model does not exist: {path}")
    except json.JSONDecodeError as exc:
        fail(f"Report model is not valid JSON: {exc}")
    if not isinstance(payload, dict):
        fail("Report model must be a JSON object")
    for key in ("title", "deck", "verdict"):
        if not str(payload.get(key) or "").strip():
            fail(f"Report model is missing required field: {key}")
    return dict(payload)


def embed_image(image: str, base: Path) -> str:
    if image.startswith("data:"):
        return image
    path = Path(image)
    if not path.is_absolute():
        path = base / path
    path = path.resolve()
    if not path.is_file():
        fail(f"Report image does not exist: {path}")
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def embed_assets(model: dict[str, Any], base: Path) -> None:
    for item in model.get("evidence") or []:
        if isinstance(item, dict) and item.get("image"):
            item["image"] = embed_image(str(item["image"]), base)
    storyboard = model.get("storyboard")
    if isinstance(storyboard, dict) and storyboard.get("image"):
        storyboard["image"] = embed_image(str(storyboard["image"]), base)


def validate_model(model: dict[str, Any]) -> None:
    hook = model.get("hook")
    if not isinstance(hook, dict):
        fail("Report model must contain a hook object")
    dimensions = hook.get("dimensions")
    if not isinstance(dimensions, list) or not dimensions:
        fail("hook.dimensions must be a non-empty list")
    for index, item in enumerate(dimensions, start=1):
        if not isinstance(item, dict):
            fail(f"hook.dimensions[{index}] must be an object")
        raw_weight = item.get("weight")
        if raw_weight is None or isinstance(raw_weight, bool):
            fail(f"hook.dimensions[{index}].weight must be numeric")
        try:
            float(raw_weight)
        except (TypeError, ValueError):
            fail(f"hook.dimensions[{index}].weight must be numeric")
    for key in ("beats", "formula", "mechanics", "copyable", "avoid", "transcript"):
        value = model.get(key)
        if not isinstance(value, list) or not value:
            fail(f"{key} must be a non-empty list")


def safe_filename_component(value: str, fallback: str) -> str:
    """Keep Chinese title text while producing a cross-platform filename."""

    normalized = unicodedata.normalize("NFC", str(value or "")).strip()
    normalized = INVALID_FILENAME_CHARS.sub("-", normalized)
    normalized = re.sub(r"\s+", " ", normalized)
    normalized = re.sub(r"-{2,}", "-", normalized)
    normalized = normalized.strip(" .-")
    if len(normalized) > 96:
        normalized = normalized[:96].rstrip(" .-")
    if not normalized:
        normalized = fallback
    if normalized.upper() in WINDOWS_RESERVED_NAMES:
        normalized = f"_{normalized}"
    return normalized


def report_pdf_filename(model: dict[str, Any]) -> str:
    platform = str(model.get("platform_label") or model.get("platform") or "短视频")
    content_id = str(model.get("content_id") or "").strip()
    fallback = f"{platform}-{content_id}" if content_id else platform
    title = safe_filename_component(str(model.get("title") or ""), fallback)
    return f"{title}{PDF_SUFFIX}"


def default_pdf_output(html_output: Path, model: dict[str, Any]) -> Path:
    """Keep PDF artifacts under output/pdf/<video-key>/ for standard reports."""

    html_output = html_output.resolve()
    report_dir = html_output.parent
    if report_dir.parent.name == "reports":
        artifact_dir = report_dir.parent.parent / "pdf" / report_dir.name
    else:
        artifact_dir = report_dir
    return artifact_dir / report_pdf_filename(model)


def choose_pdf_scale(model: dict[str, Any]) -> float:
    """Use a denser print scale for reports with long narrative or transcript."""

    raw_beats = model.get("beats")
    beats: list[Any] = raw_beats if isinstance(raw_beats, list) else []
    raw_mechanics = model.get("mechanics")
    mechanics: list[Any] = raw_mechanics if isinstance(raw_mechanics, list) else []
    raw_transcript = model.get("transcript")
    transcript: list[Any] = raw_transcript if isinstance(raw_transcript, list) else []
    transcript_chars = sum(
        len(str(item.get("text") or ""))
        if isinstance(item, dict)
        else len(str(item))
        for item in transcript
    )
    dense = len(beats) >= 8 or len(mechanics) >= 6 or transcript_chars >= 600
    return 0.75 if dense else 0.85


def _launch_args_for_platform() -> list[str]:
    """Linux headless Chromium requires --no-sandbox in many environments to avoid 1KB broken PDFs."""
    if sys.platform.startswith("linux"):
        return ["--no-sandbox", "--disable-setuid-sandbox"]
    return []


def render_pdf(
    html_output: Path,
    pdf_output: Path,
    chrome: str | None,
    scale: float,
) -> tuple[bool, str]:
    """Render PDF using local Chromium/Chrome via Playwright.

    Returns (created, notice). If Playwright or a local browser is unavailable,
    returns (False, Chinese guidance) without failing so the self-contained HTML
    is still delivered cleanly.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return (
            False,
            "未安装 Playwright，已跳过 PDF 生成，完整自包含 HTML 已产出。"
            "如需生成成对 PDF，请安装：python3 -m pip install playwright && python3 -m playwright install chromium",
        )

    executable = find_chrome(chrome)
    launch_options: dict[str, Any] = {"headless": True}
    if executable:
        launch_options["executable_path"] = executable
    launch_args = _launch_args_for_platform()
    if launch_args:
        launch_options["args"] = launch_args

    pdf_output.parent.mkdir(parents=True, exist_ok=True)
    html_url = html_output.resolve().as_uri()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(**launch_options)
            try:
                page = browser.new_page(viewport={"width": 1200, "height": 900})
                page.goto(html_url, wait_until="load")
                page.wait_for_function(
                    "[...document.images].every(img => img.complete && img.naturalWidth > 0)",
                    timeout=30000,
                )
                page.add_style_tag(content=PDF_PRINT_CSS)
                page.evaluate(PDF_LAYOUT_SCRIPT)
                page.evaluate(
                    "document.querySelectorAll('details').forEach(d => d.open = true)"
                )
                page.emulate_media(media="print")
                page.pdf(
                    path=str(pdf_output),
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                    display_header_footer=False,
                    scale=scale,
                )
            finally:
                browser.close()
    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        lowered = msg.lower()
        if executable is None or "executable doesn't exist" in lowered or "browser" in lowered:
            return (
                False,
                f"未检测到可用的本机浏览器（{msg}），已跳过 PDF 生成，完整自包含 HTML 已产出。",
            )
        fail(f"Could not render PDF: {msg}")

    if not pdf_output.is_file() or pdf_output.stat().st_size < 16 * 1024:
        fail(f"PDF output was not created or is unexpectedly small: {pdf_output}")
    return True, ""


def _theme_assets() -> tuple[str, str]:
    """找共享设计系统：内联字体样式的主题 CSS 与 logo（找不到仓库时返回空串，模板仍可用）。"""
    for parent in Path(__file__).resolve().parents:
        if (parent / "mmb" / "theme.py").is_file():
            if str(parent) not in sys.path:
                sys.path.insert(0, str(parent))
            try:
                from mmb import theme

                return theme.css(True), theme.logo_data_uri()
            except Exception:  # noqa: BLE001
                return "", ""
    return "", ""


def render_html_from_model(
    model: dict[str, Any],
    *,
    base_dir: Path,
    template_path: Path = DEFAULT_TEMPLATE,
) -> tuple[str, dict[str, Any]]:
    """Validate, normalize, embed images, and produce self-contained editorial HTML."""
    prepared = copy.deepcopy(model)
    for key in ("title", "deck", "verdict"):
        if not str(prepared.get(key) or "").strip():
            fail(f"Report model is missing required field: {key}")
    normalize_visual_system(prepared)
    validate_model(prepared)
    embed_assets(prepared, base_dir)

    template = template_path.read_text(encoding="utf-8")
    if "__REPORT_DATA__" not in template:
        fail(f"Template does not contain __REPORT_DATA__: {template_path}")
    theme_css, logo = _theme_assets()
    template = template.replace("__THEME_CSS__", theme_css).replace("__LOGO__", logo)
    serialized = json.dumps(prepared, ensure_ascii=False, separators=(",", ":"))
    serialized = serialized.replace("</", "<\\/")
    return template.replace("__REPORT_DATA__", serialized), prepared


def render_report(
    model: dict[str, Any],
    *,
    base_dir: Path,
    html_output: Path,
    pdf_output: Path | None = None,
    template_path: Path = DEFAULT_TEMPLATE,
    chrome: str | None = None,
    skip_pdf: bool = False,
) -> dict[str, Any]:
    """Render paired HTML and (unless skipped/no browser) PDF from a report model dict."""
    html, prepared = render_html_from_model(
        model, base_dir=base_dir, template_path=template_path
    )
    output = html_output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")

    pdf_scale = choose_pdf_scale(prepared)
    target_pdf = (
        pdf_output.resolve()
        if pdf_output is not None
        else default_pdf_output(output, prepared)
    )
    if skip_pdf:
        return {
            "html": str(output),
            "pdf": None,
            "pdf_scale": pdf_scale,
            "pdf_skipped": True,
            "pdf_notice": "",
        }
    created, notice = render_pdf(output, target_pdf, chrome, pdf_scale)
    if not created and notice:
        print(f"提示：{notice}", file=sys.stderr)
    return {
        "html": str(output),
        "pdf": str(target_pdf) if created else None,
        "pdf_scale": pdf_scale,
        "pdf_skipped": not created,
        "pdf_notice": notice,
    }


def main() -> None:
    # Windows 的控制台/管道代码页是 GBK/cp1252，直接 print 中文会炸编码；统一按 UTF-8 出字，
    # 调用方（mmb/chaijie.py 与测试）也按 UTF-8 读。
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path, help="JSON report model")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--pdf-output",
        type=Path,
        help="Optional PDF path; defaults to output/pdf/<video-key>/<Chinese title>-内容拆解.pdf",
    )
    parser.add_argument(
        "--chrome",
        help="Chrome/Chromium executable used for PDF rendering",
    )
    parser.add_argument(
        "--skip-pdf",
        action="store_true",
        help="Render only self-contained HTML and skip PDF generation",
    )
    parser.add_argument(
        "--template",
        type=Path,
        default=DEFAULT_TEMPLATE,
    )
    args = parser.parse_args()

    model_path = args.model.resolve()
    model = load_model(model_path)
    result = render_report(
        model,
        base_dir=model_path.parent,
        html_output=args.output,
        pdf_output=args.pdf_output,
        template_path=args.template,
        chrome=args.chrome,
        skip_pdf=bool(args.skip_pdf),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
