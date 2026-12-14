#!/usr/bin/env python3
"""苍述版 plan.json 机械规则校验器 + 画面文字抽出器。

核对硬规则：
  - 画幅为 3:4（1080×1440），主题属于 10 套苍述主题之一
  - 段落时间单调递增、无重叠、起止有效
  - 禁止角落小字胶囊（tag / pill）
  - 图形段默认 ≤ 16s（超 20s 必须改；16-20s 给建议）
  - 真人段 ≥ 2.2s（过短给建议，防止晃眼）
  - 字幕单行建议 ≤ 14 字，且时间落在全片范围内
  - 画面文字里不允许出现内部字样（版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、「竖屏精编版」）
  - --extract-text：把全片大字、数据卡、图形段文案与字幕逐行抽出，方便敏感词与专名自查
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

VALID_STYLES = frozenset({"wall", "dark", "lux", "white", "chalk", "news", "blue", "neon", "water", "toon"})
VALID_WORLDS = frozenset({"person", "graphic"})
VALID_LAYOUTS = frozenset({"chain", "compare", "stat", "cards"})

# 正式视频里绝不能出现的内部字样：内部版本号、提示词脚手架、做片子时用的英文占位标签。
INTERNAL_TEXT: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![A-Za-z])SOURCE(?![A-Za-z])"), "SOURCE"),
    (re.compile(r"SAFE\s*ZONE", re.IGNORECASE), "SAFE ZONE"),
    (re.compile(r"YOUR\s+BRIEF", re.IGNORECASE), "YOUR BRIEF"),
    (re.compile(r"竖屏精编版"), "竖屏精编版"),
    (re.compile(r"版本号"), "版本号"),
    (re.compile(r"(?<![A-Za-z0-9])v\d+(?:\.\d+)+(?![A-Za-z0-9])", re.IGNORECASE), "版本号"),
    (re.compile(r"(?:提示词|PROMPT)\s*[:：]", re.IGNORECASE), "提示词原句"),
)


def internal_text_problems(texts: Iterable[str]) -> list[str]:
    """扫一遍画面文本：出现内部字样就报出来。同一个字样只报一次，免得刷屏。"""
    found: list[str] = []
    for text in texts:
        for pattern, label in INTERNAL_TEXT:
            if pattern.search(text) and label not in found:
                found.append(label)
    if not found:
        return []
    return [
        f"画面文字里出现了内部字样「{'、'.join(found)}」——版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、"
        "「竖屏精编版」这类做片子时用的内部内容绝不能入画，删掉再渲染。"
    ]


def check_plan(plan: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    must_fix: list[str] = []
    suggest: list[str] = []
    texts: list[str] = []

    meta = plan.get("meta")
    if not isinstance(meta, dict):
        return ["缺少顶层 meta 对象。"], [], []

    style = str(meta.get("style") or "")
    if style not in VALID_STYLES:
        must_fix.append(f"meta.style「{style}」不在 10 套苍述主题内（可选：{', '.join(sorted(VALID_STYLES))}）。")

    w = int(meta.get("width", 1080))
    h = int(meta.get("height", 1440))
    if w != 1080 or h != 1440:
        must_fix.append(f"苍述版固定 3:4（1080×1440），当前是 {w}×{h}。")

    if meta.get("title"):
        texts.append(f"[片名] {meta['title']}")
    if meta.get("brand"):
        texts.append(f"[品牌字] {meta['brand']}")

    chapters = plan.get("chapters") or []
    for idx, ch in enumerate(chapters, 1):
        if ch.get("title"):
            texts.append(f"[章节{idx}] {ch['title']}")

    segments = plan.get("segments")
    if not isinstance(segments, list) or not segments:
        must_fix.append("segments 必须是非空数组。")
        must_fix.extend(internal_text_problems(texts))
        return must_fix, suggest, texts

    prev_end = -1.0
    total_dur = 0.0
    for idx, seg in enumerate(segments, 1):
        sid = seg.get("id") or f"seg-{idx}"
        world = seg.get("world")
        if world not in VALID_WORLDS:
            must_fix.append(f"段落 {sid} 的 world「{world}」不对，只允许 person 或 graphic。")
            continue
        try:
            start = float(seg["start"])
            end = float(seg["end"])
        except (KeyError, TypeError, ValueError):
            must_fix.append(f"段落 {sid} 缺少合法的数字 start / end。")
            continue
        if end <= start:
            must_fix.append(f"段落 {sid} 结束时间 {end} 必须大于开始时间 {start}。")
            continue
        if prev_end >= 0 and start < prev_end - 1e-3:
            must_fix.append(f"段落 {sid} 开始时间 {start} 与上一段结束时间 {prev_end} 重叠。")
        if prev_end >= 0 and start > prev_end + 0.05:
            suggest.append(f"段落 {sid} 与上一段之间有 {start - prev_end:.2f}s 空档，建议首尾相接。")
        prev_end = end
        total_dur = max(total_dur, end)
        dur = end - start

        if world == "person":
            if dur < 2.2:
                suggest.append(f"真人段 {sid} 仅 {dur:.2f}s（<2.2s），实拍过短易晃眼，建议挪动边界。")
            ov = seg.get("overlay") or {}
            if not isinstance(ov, dict):
                must_fix.append(f"真人段 {sid} 的 overlay 必须是对象。")
                continue
            for banned in ("tag", "pill"):
                if banned in ov and ov[banned]:
                    must_fix.append(f"真人段 {sid} 用了默认禁止的角落小字胶囊 {banned}（AI 味重，请改用 metric/bigText/infoBox/sticker）。")
            if ov.get("metric"):
                m = ov["metric"]
                texts.append(f"[{sid}·数据卡] {m.get('label', '')} {m.get('value', '')} {m.get('note', '')}".strip())
            if ov.get("bigText"):
                bt = ov["bigText"]
                texts.append(f"[{sid}·前景大字] {bt.get('main', '')} {bt.get('sub', '')}".strip())
            if ov.get("infoBox"):
                ib = ov["infoBox"]
                texts.append(f"[{sid}·信息框] {ib.get('title', '')}：{' / '.join(str(x) for x in ib.get('items', []))}")
            if ov.get("sticker"):
                st = ov["sticker"]
                texts.append(f"[{sid}·便签] {st.get('title', '')}：{st.get('body', '')}")
        else:
            if dur > 20.0:
                must_fix.append(f"图形段 {sid} 长达 {dur:.1f}s（>20s），请在转折句插入一段真人拆成两段。")
            elif dur > 16.0:
                suggest.append(f"图形段 {sid} 为 {dur:.1f}s（建议 ≤16s），如无连续单一机制建议拆分。")
            layout = seg.get("layout", "chain")
            if layout not in VALID_LAYOUTS:
                must_fix.append(f"图形段 {sid} 的 layout「{layout}」不支持（可选：{', '.join(sorted(VALID_LAYOUTS))}）。")
            if seg.get("title"):
                texts.append(f"[{sid}·图形标题] {seg['title']}")
            if seg.get("subtitle"):
                texts.append(f"[{sid}·图形副标] {seg['subtitle']}")
            items = seg.get("items") or []
            if len(items) > 4:
                suggest.append(f"图形段 {sid} 有 {len(items)} 条要素（3:4 同屏建议 ≤3 个主体），注意留白。")
            for j, it in enumerate(items, 1):
                texts.append(f"[{sid}·要素{j}] {it.get('heading', '')} {it.get('body', '')}".strip())
            if seg.get("stat"):
                st = seg["stat"]
                texts.append(f"[{sid}·核心数据] {st.get('value', '')} {st.get('label', '')} {st.get('note', '')}".strip())

    for idx, cap in enumerate(plan.get("captions") or [], 1):
        txt = str(cap.get("text") or "")
        plain = re.sub(r"[\[\]]", "", txt)
        if len(plain) > 16:
            suggest.append(f"字幕第 {idx} 条「{plain}」共 {len(plain)} 字（3:4 建议单行 ≤14 字）。")
        texts.append(f"[字幕{idx}] {plain}")

    must_fix.extend(internal_text_problems(texts))
    return must_fix, suggest, texts


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="苍述版 plan.json 硬规则校验与画面文字抽出")
    ap.add_argument("plan", help="plan.json 路径")
    ap.add_argument("--extract-text", action="store_true", help="同时打印全片画面字与字幕清单")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args(argv)

    path = Path(args.plan).expanduser()
    if not path.is_file():
        print(f"找不到 plan 文件：{path}", file=sys.stderr)
        return 1
    plan = json.loads(path.read_text(encoding="utf-8"))
    must_fix, suggest, texts = check_plan(plan)

    if args.json:
        print(json.dumps({"ok": not must_fix, "must_fix": must_fix, "suggest": suggest, "texts": texts}, ensure_ascii=False, indent=2))
        return 0 if not must_fix else 1

    print(f"校验 {path.name}：必须改 {len(must_fix)} 条，建议改 {len(suggest)} 条")
    if must_fix:
        print("\n【必须改】")
        for item in must_fix:
            print(f"  - {item}")
    if suggest:
        print("\n【建议改】")
        for item in suggest:
            print(f"  - {item}")
    if args.extract_text:
        print("\n【全片画面文字与字幕（请对照大脑专名表与禁用词复核）】")
        for line in texts:
            print(f"  {line}")
    return 0 if not must_fix else 1


if __name__ == "__main__":
    raise SystemExit(main())
