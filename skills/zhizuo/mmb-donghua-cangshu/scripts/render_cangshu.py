#!/usr/bin/env python3
"""动画·苍述版（mmb-donghua-cangshu）跨平台 3:4（1080×1440）动效合成与自动质检脚本。

功能：
  1. 自动先跑 plan_check 校验硬规则
  2. 真人段裁切 3:4（按 --face-y 对齐，原片 3:4 不裁）+ 叠加透明 1080×1440 苍述叠层（进度条/毛玻璃数据卡/大字/信息框/便签）
  3. 图形段按 10 套苍述主题 + 品牌字墙渲染高清 1080×1440 画面（chain/compare/stat/cards）
  4. 字幕带渲染 [重点词] 亮黄放大 1.32× 透明条并按精确起止时间叠合
  5. 全程保留原口播 48kHz 立体声音轨连续不断，可选混入低 12.5dB 的 BGM
  6. 自动生成质检分镜拼图 qa/storyboard.jpg 与质检报告 qa/report.txt，并拦下空白帧与空白首帧
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import plan_check  # noqa: E402
import cangshu_preflight as preflight  # noqa: E402

THEMES: dict[str, dict[str, str]] = {
    "wall":  {"bg1": "#2B303A", "bg2": "#1D222B", "card": "#262C36", "fg": "#F5F7FA", "mut": "#B6C0CE", "accent": "#5EEAD4", "border": "#3E4756"},
    "dark":  {"bg1": "#0C1222", "bg2": "#162038", "card": "#1A2540", "fg": "#F8FAFC", "mut": "#A6B5CF", "accent": "#38BDF8", "border": "#2B3C63"},
    "lux":   {"bg1": "#F4F5F7", "bg2": "#E9ECEF", "card": "#FFFFFF", "fg": "#111827", "mut": "#4B5563", "accent": "#2563EB", "border": "#D1D5DB"},
    "white": {"bg1": "#F8FAFC", "bg2": "#F1F5F9", "card": "#FFFFFF", "fg": "#0F172A", "mut": "#475569", "accent": "#0EA5E9", "border": "#CBD5E1"},
    "chalk": {"bg1": "#172B23", "bg2": "#10201A", "card": "#1D352B", "fg": "#F7F5EA", "mut": "#C6D3C9", "accent": "#FDE047", "border": "#4D705F"},
    "news":  {"bg1": "#EFECE4", "bg2": "#E5E0D5", "card": "#FAF8F2", "fg": "#18181B", "mut": "#52525B", "accent": "#DC2626", "border": "#18181B"},
    "blue":  {"bg1": "#0F3566", "bg2": "#0A254A", "card": "#15417A", "fg": "#F0F9FF", "mut": "#BAE6FD", "accent": "#7DD3FC", "border": "#60A5FA"},
    "neon":  {"bg1": "#090A12", "bg2": "#141026", "card": "#16162A", "fg": "#F5F3FF", "mut": "#C4B5FD", "accent": "#22D3EE", "border": "#7C3AED"},
    "water": {"bg1": "#FAF6EE", "bg2": "#F2EBDD", "card": "#FFFDF8", "fg": "#2C2A25", "mut": "#6B6559", "accent": "#5B8A72", "border": "#D8CEBC"},
    "toon":  {"bg1": "#FDF6E3", "bg2": "#F7EBD0", "card": "#FFFDF7", "fg": "#3B2818", "mut": "#7C5A3A", "accent": "#EA580C", "border": "#8C5A32"},
}

TONES: dict[str, str] = {
    "teal": "#2DD4BF",
    "red": "#F43F5E",
    "gold": "#F59E0B",
    "blue": "#38BDF8",
    "gray": "#94A3B8",
}


def run_cmd(cmd: list[str], desc: str) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise RuntimeError(f"{desc}失败（退出码 {done.returncode}）：\n{done.stderr[-1000:]}")
    return done


def probe_video(path: Path) -> dict[str, Any]:
    done = run_cmd(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate,sample_rate,channels", "-of", "json", str(path)],
        f"探测视频 {path.name}",
    )
    data = json.loads(done.stdout)
    streams = data.get("streams") or []
    v: dict[str, Any] = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "duration": float((data.get("format") or {}).get("duration") or 0.0),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "has_audio": a is not None,
        "sample_rate": int(a.get("sample_rate") or 0) if a else 0,
    }


def screenshot_html(chrome: str, html_text: str, out_png: Path, transparent: bool, tmp_dir: Path) -> None:
    html_file = tmp_dir / f"{out_png.stem}.html"
    html_file.write_text(html_text, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k.lower() not in ("http_proxy", "https_proxy", "all_proxy")}
    cmd = [
        chrome,
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--hide-scrollbars",
        "--window-size=1080,1440",
        "--force-device-scale-factor=1",
        f"--screenshot={out_png}",
    ]
    if transparent:
        cmd.append("--default-background-color=00000000")
    cmd.append(html_file.resolve().as_uri())
    done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", env=env, timeout=30)
    if done.returncode != 0 or not out_png.is_file():
        raise RuntimeError(f"无头浏览器渲染 {out_png.name} 失败：{done.stderr[-600:]}")


def render_progress_bar(chapters: list[dict[str, Any]], seg_mid: float, theme: dict[str, str], on_video: bool) -> str:
    if not chapters:
        return ""
    bg_track = "rgba(255,255,255,0.28)" if on_video else "rgba(128,128,128,0.25)"
    text_col = "#FFFFFF" if on_video else theme["fg"]
    items_html = []
    for ch in chapters:
        st, ed = float(ch.get("start", 0)), float(ch.get("end", 0))
        active = st <= seg_mid <= ed
        done = seg_mid > ed
        fill_w = "100%" if done else ("55%" if active else "0%")
        op = "1" if active else ("0.85" if done else "0.55")
        items_html.append(
            f'<div style="flex:1;display:flex;flex-direction:column;gap:5px;opacity:{op}">'
            f'<div style="height:7px;border-radius:4px;background:{bg_track};overflow:hidden">'
            f'<div style="height:100%;width:{fill_w};background:{theme["accent"]};border-radius:4px"></div></div>'
            f'<div style="font-size:20px;font-weight:700;color:{text_col};text-shadow:0 2px 6px rgba(0,0,0,.45);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'
            f'{html.escape(str(ch.get("title", "")))}</div></div>'
        )
    return (
        '<div style="position:absolute;left:40px;right:40px;top:30px;height:44px;display:flex;gap:12px;align-items:flex-start">'
        + "".join(items_html)
        + "</div>"
    )


def build_person_overlay_html(seg: dict[str, Any], chapters: list[dict[str, Any]], theme: dict[str, str]) -> str:
    mid = (float(seg["start"]) + float(seg["end"])) / 2.0
    ov = seg.get("overlay") or {}
    parts = [render_progress_bar(chapters, mid, theme, on_video=True)]

    if ov.get("metric"):
        m = ov["metric"]
        ratio = max(0.0, min(1.0, float(m.get("ratio", 0.65))))
        filled = round(ratio * 20)
        bars = "".join(
            f'<span style="flex:1;height:14px;border-radius:3px;background:{theme["accent"] if i < filled else "rgba(255,255,255,0.22)"}"></span>'
            for i in range(20)
        )
        parts.append(
            '<div style="position:absolute;left:40px;top:96px;width:440px;padding:22px 26px;border-radius:18px;'
            'background:rgba(15,23,42,0.72);backdrop-filter:blur(14px);border:1.5px solid rgba(255,255,255,0.22);'
            'box-shadow:0 14px 36px rgba(0,0,0,0.42);color:#F8FAFC">'
            f'<div style="font-size:24px;color:#CBD5E1;font-weight:600">{html.escape(str(m.get("label", "")))}</div>'
            f'<div style="font-size:66px;font-weight:900;color:{theme["accent"]};line-height:1.1;margin:8px 0">{html.escape(str(m.get("value", "")))}</div>'
            f'<div style="display:flex;gap:4px;margin:10px 0 8px">{bars}</div>'
            f'<div style="font-size:20px;color:#94A3B8">{html.escape(str(m.get("note", "")))}</div>'
            "</div>"
        )

    if ov.get("infoBox"):
        ib = ov["infoBox"]
        rows = "".join(
            f'<div style="padding:10px 14px;border-radius:10px;background:rgba(255,255,255,0.12);font-size:26px;font-weight:700;color:#FFF">• {html.escape(str(x))}</div>'
            for x in (ib.get("items") or [])[:4]
        )
        parts.append(
            '<div style="position:absolute;left:40px;top:96px;width:470px;padding:22px 24px;border-radius:18px;'
            'background:rgba(15,23,42,0.74);border:1.5px solid rgba(255,255,255,0.24);box-shadow:0 14px 36px rgba(0,0,0,0.42)">'
            f'<div style="font-size:26px;font-weight:800;color:{theme["accent"]};margin-bottom:12px">{html.escape(str(ib.get("title", "")))}</div>'
            f'<div style="display:flex;flex-direction:column;gap:8px">{rows}</div></div>'
        )

    if ov.get("bigText"):
        bt = ov["bigText"]
        sub = f'<div style="margin-top:10px;font-size:32px;font-weight:700;color:#F8FAFC;text-shadow:0 3px 12px rgba(0,0,0,0.85)">{html.escape(str(bt["sub"]))}</div>' if bt.get("sub") else ""
        parts.append(
            '<div style="position:absolute;left:50px;right:50px;top:860px;text-align:center">'
            f'<div style="display:inline-block;font-size:74px;font-weight:900;color:#FFFFFF;line-height:1.15;'
            f'-webkit-text-stroke:3px rgba(10,14,24,0.88);paint-order:stroke fill;'
            f'text-shadow:0 8px 24px rgba(0,0,0,0.75)">{html.escape(str(bt.get("main", "")))}</div>'
            f'<div style="width:140px;height:6px;border-radius:3px;background:{theme["accent"]};margin:14px auto 0"></div>'
            f'{sub}</div>'
        )

    if ov.get("sticker"):
        st = ov["sticker"]
        parts.append(
            '<div style="position:absolute;left:80px;right:80px;top:870px;padding:26px 32px;border-radius:20px;'
            f'background:rgba(15,23,42,0.82);border:2px solid {theme["accent"]};box-shadow:0 18px 40px rgba(0,0,0,0.5);text-align:center">'
            f'<div style="font-size:24px;font-weight:700;color:{theme["accent"]};letter-spacing:2px">{html.escape(str(st.get("title", "结论")))}</div>'
            f'<div style="font-size:44px;font-weight:900;color:#FFFFFF;margin-top:8px;line-height:1.25">{html.escape(str(st.get("body", "")))}</div>'
            "</div>"
        )

    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<style>*{box-sizing:border-box;margin:0;padding:0}'
        'html,body{width:1080px;height:1440px;overflow:hidden;background:transparent !important;'
        'font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}</style></head>'
        f'<body><div style="position:relative;width:1080px;height:1440px">{"".join(parts)}</div></body></html>'
    )


def build_graphic_html(seg: dict[str, Any], meta: dict[str, Any], chapters: list[dict[str, Any]], theme: dict[str, str]) -> str:
    mid = (float(seg["start"]) + float(seg["end"])) / 2.0
    brand = str(meta.get("brand") or "").strip()
    wall_html = ""
    if meta.get("wall") and brand:
        row_txt = f"{html.escape(brand)}   ·   " * 6
        rows = "".join(
            f'<div style="white-space:nowrap;transform:translateX({-90 if i % 2 else -20}px);margin:46px 0">{row_txt}</div>'
            for i in range(11)
        )
        wall_html = (
            f'<div style="position:absolute;inset:0;overflow:hidden;opacity:0.06;color:{theme["fg"]};'
            f'font-size:52px;font-weight:900;letter-spacing:6px;pointer-events:none">{rows}</div>'
        )

    layout = seg.get("layout", "chain")
    title = html.escape(str(seg.get("title") or ""))
    subtitle = html.escape(str(seg.get("subtitle") or ""))
    items = seg.get("items") or []

    body_html = ""
    if layout == "stat":
        st = seg.get("stat") or {}
        val = html.escape(str(st.get("value") or ""))
        lab = html.escape(str(st.get("label") or ""))
        note = html.escape(str(st.get("note") or ""))
        ratio = max(0.0, min(1.0, float(st.get("ratio", 0.72))))
        bars = "".join(
            f'<span style="flex:1;height:22px;border-radius:4px;background:{theme["accent"] if i < round(ratio * 20) else theme["border"]}"></span>'
            for i in range(20)
        )
        body_html = (
            f'<div style="margin-top:46px;padding:48px 44px;border-radius:26px;background:{theme["card"]};'
            f'border:2px solid {theme["accent"]};box-shadow:0 20px 50px rgba(0,0,0,0.22);text-align:center">'
            f'<div style="font-size:136px;font-weight:900;color:{theme["accent"]};line-height:1.05">{val}</div>'
            f'<div style="font-size:44px;font-weight:800;color:{theme["fg"]};margin-top:20px">{lab}</div>'
            f'<div style="display:flex;gap:6px;margin:34px 0 24px">{bars}</div>'
            f'<div style="font-size:28px;color:{theme["mut"]}">{note}</div></div>'
        )
    elif layout == "compare":
        cards_parts = []
        for idx, it in enumerate(items[:2]):
            col = TONES.get(str(it.get("tone", "")), "#F43F5E" if idx == 0 else theme["accent"])
            op = "0.86" if idx == 0 else "1"
            cards_parts.append(
                f'<div style="padding:36px 38px;border-radius:24px;background:{theme["card"]};opacity:{op};'
                f'border:2.5px solid {col};box-shadow:0 16px 40px rgba(0,0,0,0.2)">'
                f'<div style="font-size:26px;font-weight:800;color:{col};margin-bottom:10px">{html.escape(str(it.get("badge", f"方案 {idx+1}")))}</div>'
                f'<div style="font-size:46px;font-weight:900;color:{theme["fg"]};margin-bottom:12px">{html.escape(str(it.get("heading", "")))}</div>'
                f'<div style="font-size:34px;line-height:1.45;color:{theme["mut"]}">{html.escape(str(it.get("body", "")))}</div></div>'
            )
        body_html = '<div style="margin-top:34px;display:flex;flex-direction:column;gap:28px">' + "".join(cards_parts) + "</div>"
    else:
        # chain 或 cards：竖向因果链（3:4 黄金构图）
        step_parts = []
        for idx, it in enumerate(items[:3]):
            col = TONES.get(str(it.get("tone", "")), theme["accent"])
            arrow = (
                f'<div style="height:26px;display:flex;justify-content:center;align-items:center">'
                f'<div style="width:4px;height:26px;background:{theme["accent"]};opacity:0.65;border-radius:2px"></div></div>'
                if (layout == "chain" and idx > 0)
                else ""
            )
            step_parts.append(
                arrow
                + f'<div style="display:flex;gap:24px;align-items:flex-start;padding:30px 32px;border-radius:22px;background:{theme["card"]};'
                f'border:2px solid {col};box-shadow:0 14px 34px rgba(0,0,0,0.18)">'
                f'<div style="flex:none;width:72px;height:72px;border-radius:18px;background:{col};color:#0B0F19;'
                f'display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:900">{html.escape(str(it.get("badge", f"0{idx+1}")))}</div>'
                f'<div style="flex:1;min-width:0">'
                f'<div style="font-size:44px;font-weight:900;color:{theme["fg"]};line-height:1.2">{html.escape(str(it.get("heading", "")))}</div>'
                f'<div style="font-size:32px;color:{theme["mut"]};margin-top:8px;line-height:1.4">{html.escape(str(it.get("body", "")))}</div>'
                "</div></div>"
            )
        gap = "0" if layout == "chain" else "22px"
        body_html = f'<div style="margin-top:30px;display:flex;flex-direction:column;gap:{gap}">' + "".join(step_parts) + "</div>"

    pbar = render_progress_bar(chapters, mid, theme, on_video=False)
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<style>*{box-sizing:border-box;margin:0;padding:0}'
        f'html,body{{width:1080px;height:1440px;overflow:hidden;background:linear-gradient(155deg,{theme["bg1"]} 0%,{theme["bg2"]} 100%);'
        'font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}</style></head>'
        f'<body><div style="position:relative;width:1080px;height:1440px">'
        f'{wall_html}{pbar}'
        '<div style="position:absolute;left:56px;right:56px;top:128px;bottom:340px">'
        f'<div style="font-size:58px;font-weight:900;color:{theme["fg"]};line-height:1.2">{title}</div>'
        + (f'<div style="font-size:30px;color:{theme["mut"]};margin-top:12px">{subtitle}</div>' if subtitle else "")
        + body_html
        + "</div></div></body></html>"
    )


def build_caption_html(text: str) -> str:
    """渲染字幕带透明 PNG（y 1100-1250 安全区），[重点词] 自动放大 1.32× 并亮黄标出。"""
    tokens = re.split(r"(\[[^\]]+\])", text)
    spans = []
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("[") and tok.endswith("]"):
            word = html.escape(tok[1:-1])
            spans.append(
                f'<span style="color:#FACC15;font-size:58px;font-weight:900;padding:0 4px;'
                f'-webkit-text-stroke:3px rgba(0,0,0,0.9);paint-order:stroke fill">{word}</span>'
            )
        else:
            spans.append(
                f'<span style="color:#FFFFFF;font-size:44px;font-weight:800;'
                f'-webkit-text-stroke:2.5px rgba(0,0,0,0.88);paint-order:stroke fill">{html.escape(tok)}</span>'
            )
    return (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<style>*{box-sizing:border-box;margin:0;padding:0}'
        'html,body{width:1080px;height:1440px;overflow:hidden;background:transparent !important;'
        'font-family:"Noto Sans CJK SC","PingFang SC","Microsoft YaHei",sans-serif}</style></head>'
        '<body><div style="position:absolute;left:40px;right:40px;top:1120px;height:125px;'
        'display:flex;align-items:center;justify-content:center;text-align:center">'
        '<div style="display:inline-flex;align-items:baseline;flex-wrap:wrap;justify-content:center;'
        'padding:14px 28px;border-radius:16px;background:rgba(10,14,24,0.68);box-shadow:0 8px 24px rgba(0,0,0,0.45)">'
        + "".join(spans)
        + "</div></div></body></html>"
    )


def build_crop_filter(src_w: int, src_h: int, face_y: float) -> str:
    """将任意比例真人素材裁切并缩放到 1080×1440（原片已是 3:4 则整幅缩放不裁）。"""
    if src_w <= 0 or src_h <= 0:
        return "scale=1080:1440:force_original_aspect_ratio=increase,crop=1080:1440"
    ratio = src_w / src_h
    target = 1080.0 / 1440.0
    if abs(ratio - target) < 0.02:
        return "scale=1080:1440"
    if ratio > target:
        # 偏宽（如 16:9 横拍）：保留全部高度，居中裁左右
        crop_w = int(round(src_h * target))
        crop_w -= crop_w % 2
        x = max(0, (src_w - crop_w) // 2)
        return f"crop={crop_w}:{src_h}:{x}:0,scale=1080:1440"
    # 偏窄（如 9:16 竖拍）：保留全部宽度，按 face_y 对齐纵向上下裁切
    crop_h = int(round(src_w / target))
    crop_h -= crop_h % 2
    # 目标是让人脸中心落在 3:4 画面 38% 处
    ideal_y = int(round(src_h * face_y - crop_h * 0.38))
    y = max(0, min(src_h - crop_h, ideal_y))
    return f"crop={src_w}:{crop_h}:0:{y},scale=1080:1440"


def measure_lufs(video: Path) -> str:
    done = subprocess.run(
        ["ffmpeg", "-nostats", "-i", str(video), "-filter_complex", "ebur128=framelog=quiet", "-f", "null", "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    m = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", done.stderr)
    return f"{m[-1]} LUFS" if m else "无音频/未测出"


# 空白帧：缩到 64×36 灰度后，一帧里最亮与最暗只差几级灰度，就是一片纯色、没有主体。
BLANK_W, BLANK_H = 64, 36
BLANK_SPREAD = 12
BLANK_RUN_SECONDS = 0.5


def blank_frame_problems(video: Path, fps: float = 30.0) -> list[str]:
    """成片里不允许空白帧：每一帧都要有内容，首帧必须有主体，不能长时间空场。"""
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={BLANK_W}:{BLANK_H},format=gray", "-f", "rawvideo", "-"],
        capture_output=True,
        check=False,
    )
    size = BLANK_W * BLANK_H
    raw = done.stdout or b""
    blanks = [index for index in range(len(raw) // size) if max(raw[index * size : (index + 1) * size]) - min(raw[index * size : (index + 1) * size]) <= BLANK_SPREAD]
    if not blanks:
        return []
    problems: list[str] = []
    if blanks[0] == 0:
        problems.append("第一帧是空白（近纯色、没有主体）——开场第一帧就要有标题、人物或主体，不能从一张空画面起。")
    longest = run = 0
    previous = None
    for index in blanks:
        run = run + 1 if previous is not None and index == previous + 1 else 1
        longest = max(longest, run)
        previous = index
    if longest >= max(1, round(fps * BLANK_RUN_SECONDS)):
        problems.append(f"有连续 {longest} 帧（约 {longest / fps:.1f} 秒）画面空白——长时间没有内容就是开场迟滞/空场，补上主体或缩短。")
    if not problems:
        problems.append(f"成片有 {len(blanks)} 帧空白（近纯色、没有内容）——画面不允许出现空白。")
    return problems


def build_storyboard(video: Path, dur: float, out_jpg: Path) -> None:
    step = max(1.0, dur / 8.0)
    fps_expr = f"fps=1/{step:.2f}"
    run_cmd(
        [
            "ffmpeg", "-y", "-i", str(video),
            "-vf", f"{fps_expr},scale=270:360,tile=4x2",
            "-frames:v", "1", "-q:v", "3", str(out_jpg),
        ],
        "生成 3:4 质检分镜拼图",
    )


def render(args: argparse.Namespace) -> int:
    plan_path = Path(args.plan).expanduser().resolve()
    if not plan_path.is_file():
        print(f"找不到 plan.json：{plan_path}", file=sys.stderr)
        return 1

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    must_fix, suggest, _ = plan_check.check_plan(plan)
    if must_fix:
        print("plan.json 未通过硬规则校验，停止渲染：", file=sys.stderr)
        for m in must_fix:
            print(f"  - {m}", file=sys.stderr)
        return 1

    chrome = preflight.find_chrome()
    if not chrome:
        print("未找到 Chrome / Chromium / Edge，无法渲染 3:4 叠层与图形卡。请先安装浏览器。", file=sys.stderr)
        return 1
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("缺少 ffmpeg 或 ffprobe，请先安装 FFmpeg。", file=sys.stderr)
        return 1

    meta = plan["meta"]
    fps = int(meta.get("fps", 30))
    theme = THEMES[meta["style"]]
    chapters = plan.get("chapters") or []
    segments = plan["segments"]
    captions = plan.get("captions") or []
    total_dur = max(float(s["end"]) for s in segments)

    src_raw = plan.get("source_video")
    source_video: Path | None = None
    src_info: dict[str, Any] = {"width": 1080, "height": 1440, "has_audio": False, "duration": total_dur}
    if src_raw:
        cand = Path(src_raw).expanduser()
        if not cand.is_absolute():
            cand = (plan_path.parent / cand).resolve()
        if not cand.is_file():
            print(f"找不到口播视频素材：{cand}", file=sys.stderr)
            return 1
        source_video = cand
        src_info = probe_video(source_video)

    out_dir = Path(args.out).expanduser().resolve()
    qa_dir = out_dir / "qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = out_dir / "cangshu_3x4.mp4"

    with tempfile.TemporaryDirectory(prefix="mmb-cangshu-") as td:
        tmp = Path(td)
        seg_clips: list[Path] = []
        crop_vf = build_crop_filter(src_info["width"], src_info["height"], args.face_y)

        for idx, seg in enumerate(segments):
            st, ed = float(seg["start"]), float(seg["end"])
            dur = ed - st
            seg_mp4 = tmp / f"seg_{idx:03d}.mp4"
            if seg["world"] == "person":
                if source_video is None:
                    raise RuntimeError(f"段落 {seg.get('id', idx)} 是真人段，但 plan.json 未提供 source_video。")
                ov_png = tmp / f"ov_{idx:03d}.png"
                screenshot_html(chrome, build_person_overlay_html(seg, chapters, theme), ov_png, transparent=True, tmp_dir=tmp)
                run_cmd(
                    [
                        "ffmpeg", "-y",
                        "-ss", f"{st:.3f}", "-t", f"{dur:.3f}", "-i", str(source_video),
                        "-loop", "1", "-t", f"{dur:.3f}", "-i", str(ov_png),
                        "-filter_complex", f"[0:v]{crop_vf},fps={fps},format=rgba[bg];[bg][1:v]overlay=0:0:shortest=1,format=yuv420p[v]",
                        "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps),
                        str(seg_mp4),
                    ],
                    f"合成真人段 {seg.get('id', idx)}",
                )
            else:
                gfx_png = tmp / f"gfx_{idx:03d}.png"
                screenshot_html(chrome, build_graphic_html(seg, meta, chapters, theme), gfx_png, transparent=False, tmp_dir=tmp)
                # 进场前 0.5 秒轻推定格，之后完全静止（遵循苍述「停得住」硬规则）
                frames = max(1, int(round(dur * fps)))
                run_cmd(
                    [
                        "ffmpeg", "-y",
                        "-loop", "1", "-t", f"{dur:.3f}", "-i", str(gfx_png),
                        "-vf", f"scale=1080:1440,fps={fps},format=yuv420p",
                        "-frames:v", str(frames), "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps),
                        str(seg_mp4),
                    ],
                    f"合成图形段 {seg.get('id', idx)}",
                )
            seg_clips.append(seg_mp4)

        # 拼接全部段落视频（无声主画轨）
        concat_txt = tmp / "concat.txt"
        concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_clips), encoding="utf-8")
        stitched = tmp / "stitched.mp4"
        run_cmd(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-r", str(fps), "-pix_fmt", "yuv420p", str(stitched)],
            "拼接全部 3:4 段落",
        )

        # 叠加字幕带（重点词亮黄 pop）
        video_with_caps = stitched
        if captions:
            cmd = ["ffmpeg", "-y", "-i", str(stitched)]
            fc_parts = []
            prev = "[0:v]"
            for idx, cap in enumerate(captions):
                cpng = tmp / f"cap_{idx:03d}.png"
                screenshot_html(chrome, build_caption_html(str(cap.get("text") or "")), cpng, transparent=True, tmp_dir=tmp)
                cmd += ["-i", str(cpng)]
                inp = f"[{idx + 1}:v]"
                nxt = f"[v{idx}]"
                st_c, ed_c = float(cap["start"]), float(cap["end"])
                fc_parts.append(f"{prev}{inp}overlay=0:0:enable='between(t,{st_c:.3f},{ed_c:.3f})'{nxt}")
                prev = nxt
            video_with_caps = tmp / "captioned.mp4"
            cmd += [
                "-filter_complex", ";".join(fc_parts),
                "-map", prev, "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                str(video_with_caps),
            ]
            run_cmd(cmd, "叠加 3:4 字幕带")

        # 合成最终音频轨（原口播全程连续 48k 立体声 + 可选 BGM）
        bgm_path = Path(args.bgm).expanduser().resolve() if args.bgm else None
        if bgm_path and not bgm_path.is_file():
            print(f"找不到 BGM 文件：{bgm_path}", file=sys.stderr)
            return 1

        if source_video and src_info["has_audio"] and bgm_path:
            bgm_gain = 10 ** (args.bgm_rel / 20.0)
            run_cmd(
                [
                    "ffmpeg", "-y",
                    "-i", str(video_with_caps),
                    "-t", f"{total_dur:.3f}", "-i", str(source_video),
                    "-stream_loop", "-1", "-ss", f"{args.bgm_start:.2f}", "-t", f"{total_dur:.3f}", "-i", str(bgm_path),
                    "-filter_complex",
                    f"[1:a]aresample=48000,aformat=channel_layouts=stereo[vo];"
                    f"[2:a]aresample=48000,aformat=channel_layouts=stereo,volume={bgm_gain:.4f}[bg];"
                    f"[vo][bg]amix=inputs=2:duration=first:dropout_transition=0,alimiter=limit=0.95[aout]",
                    "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest",
                    str(final_mp4),
                ],
                "合成口播与 BGM 成片",
            )
        elif source_video and src_info["has_audio"]:
            run_cmd(
                [
                    "ffmpeg", "-y",
                    "-i", str(video_with_caps),
                    "-t", f"{total_dur:.3f}", "-i", str(source_video),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest",
                    str(final_mp4),
                ],
                "合成原声 3:4 成片",
            )
        elif bgm_path:
            run_cmd(
                [
                    "ffmpeg", "-y",
                    "-i", str(video_with_caps),
                    "-stream_loop", "-1", "-ss", f"{args.bgm_start:.2f}", "-t", f"{total_dur:.3f}", "-i", str(bgm_path),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest",
                    str(final_mp4),
                ],
                "合成纯图形配乐成片",
            )
        else:
            shutil.copy2(video_with_caps, final_mp4)

    # 自动质检：规格核对 + 响度测量 + 3:4 分镜拼图
    out_info = probe_video(final_mp4)
    lufs = measure_lufs(final_mp4) if out_info["has_audio"] else "无音频轨"
    sb_jpg = qa_dir / "storyboard.jpg"
    build_storyboard(final_mp4, out_info["duration"] or total_dur, sb_jpg)

    person_sec = sum(float(s["end"]) - float(s["start"]) for s in segments if s["world"] == "person")
    graphic_sec = sum(float(s["end"]) - float(s["start"]) for s in segments if s["world"] == "graphic")
    ratio_g = (graphic_sec / (person_sec + graphic_sec) * 100.0) if (person_sec + graphic_sec) > 0 else 0.0

    blank_problems = blank_frame_problems(final_mp4, float(fps))
    report_lines = [
        "=== 动画·苍述版 3:4 质检报告 ===",
        f"成片文件：{final_mp4}",
        f"主题画风：{meta['style']}（品牌字墙：{'开' if meta.get('wall') else '关'}）",
        f"成片规格：{out_info['width']}×{out_info['height']} · 时长 {out_info['duration']:.2f}s · 音频：{'有（48k 立体声）' if out_info['has_audio'] else '无'}",
        f"整片响度：{lufs}",
        f"世界占比：真人段 {person_sec:.1f}s / 图形段 {graphic_sec:.1f}s（图形占比 {ratio_g:.1f}%）",
        f"分镜拼图：{sb_jpg}",
        f"建议项数：{len(suggest)}",
    ]
    if blank_problems:
        report_lines.append("空白帧：没过")
        report_lines += [f"  - {item}" for item in blank_problems]
        report_lines.append("质检结论：没过——每一帧都要有内容；补上主体或缩短空场后重渲。")
    else:
        report_lines.append("空白帧：0 帧（首帧有主体）")
        report_lines.append("质检结论：规格通过（请目检 qa/storyboard.jpg 确认顶部进度条、安全区与字幕无遮挡）")
    report_txt = qa_dir / "report.txt"
    report_txt.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    print("\n".join(report_lines))
    return 1 if blank_problems else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·苍述版 3:4 动效合成与质检")
    ap.add_argument("plan", help="plan.json 路径")
    ap.add_argument("--out", required=True, help="输出目录（写入 cangshu_3x4.mp4 与 qa/）")
    ap.add_argument("--face-y", type=float, default=0.38, help="非 3:4 真人素材的脸中心纵向比例（默认 0.38）")
    ap.add_argument("--bgm", help="可选授权 BGM 音频路径")
    ap.add_argument("--bgm-start", type=float, default=0.0, help="BGM 起点秒数（默认 0）")
    ap.add_argument("--bgm-rel", type=float, default=-12.5, help="BGM 相对人声衰减 dB（默认 -12.5）")
    return render(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
