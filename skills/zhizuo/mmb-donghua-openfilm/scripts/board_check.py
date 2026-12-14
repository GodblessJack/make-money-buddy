#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）分镜稿（board.json）的机械规则校验 + 画面文字抽出。

核对硬规则（「必须改」清零才能组装工程）：
  - 风格属于随包 5 套；画幅、帧率在支持的范围内
  - 场次首尾相接、不留缝、不重叠，第一场从 0 秒开始；单场不超过上限
  - 版式属于随包 8 种；每一拍的图标在随包图标表里、时间落在本场之内、条数不超版式上限
  - 字幕不重叠、不落到片尾之外、单行不超过上限、都有配音盖着
  - 配音能铺到片尾，出点不超过素材长度
--extract-text 把全片画面字与字幕逐行抽出来，方便对照大脑里的专名表与禁用词自查。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import kit  # noqa: E402

SCENE_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
# 数字（可带小数）：统计大数字与条形数据用。
NUMBER = re.compile(r"(\d+(?:\.\d+)?)")
# 一条拍里必须有「小标题」的版式。
NEEDS_HEADING = frozenset({"points", "steps", "compare", "quote", "outro"})
# 一条拍里数值必须是数字的版式。
NEEDS_NUMBER = frozenset({"stat", "bars"})


def sec(value: float) -> str:
    """秒数写给人看：最多三位小数，去掉尾零（2.0 → 2，0.4 → 0.4）。片段表里也用它。"""
    text = f"{value:.3f}".rstrip("0").rstrip(".")
    return text or "0"


def quantize(value: float) -> float:
    """把时间收到毫秒：场次边界都先过一遍，相邻片段才真的首尾相接。"""
    return round(value * 1000.0) / 1000.0


def media_duration(path: Path) -> float | None:
    """一段配音或素材有多长（秒）。wav 自己读；别的格式问 ffprobe；都读不出返回 None。"""
    if not path.is_file():
        return None
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as audio:
                rate = audio.getframerate()
                return audio.getnframes() / float(rate) if rate else None
        except (wave.Error, OSError):
            pass  # 不是普通的 PCM wav：交给 ffprobe
    ffprobe = shutil.which("ffprobe")
    if ffprobe:
        try:
            done = subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode == 0:
            try:
                return float(done.stdout.strip())
            except ValueError:
                return None
    return None


def media_size(path: Path) -> tuple[int, int] | None:
    """一段视频的宽、高（像素）；读不出返回 None。"""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not path.is_file():
        return None
    try:
        done = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height",
                "-of",
                "csv=s=x:p=0",
                str(path),
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    match = re.match(r"\s*(\d+)x(\d+)", done.stdout)
    return (int(match.group(1)), int(match.group(2))) if match else None


def resolve(base: Path, src: str) -> Path:
    """分镜稿里写的素材路径：相对路径按分镜稿所在的目录算。"""
    cand = Path(src).expanduser()
    return cand if cand.is_absolute() else (base / cand).resolve()


def _once(hinted: set[str], key: str, names: list[str] | tuple[str, ...]) -> str:
    """「可选：…」的清单整份只在第一次报同类错时带一次，后面同类错误不再刷屏。"""
    if key in hinted:
        return ""
    hinted.add(key)
    return f"（可选：{', '.join(names)}）"


def check_board(board: dict[str, Any], base: Path) -> tuple[list[str], list[str], list[str]]:
    """返回（必须改、建议改、全片画面文字）。"""
    must: list[str] = []
    suggest: list[str] = []
    texts: list[str] = []
    hinted: set[str] = set()

    meta = board.get("meta")
    if not isinstance(meta, dict):
        return ["缺少 meta（片名、风格、画幅、帧率）。"], [], []
    style = str(meta.get("style") or "")
    if style not in kit.STYLES:
        must.append(f"meta.style「{style}」不在随包 5 套风格里{_once(hinted, 'style', list(kit.STYLES))}。")
    width, height = meta.get("width"), meta.get("height")
    try:
        size = (int(width), int(height))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        size = (0, 0)
    if size not in kit.FRAME_SIZES:
        shown = " / ".join(kit.frame_label(w, h) for w, h in kit.FRAME_SIZES)
        must.append(f"meta 的画幅 {kit.frame_label(*size)} 不在支持的画幅里（{shown}）；竖屏口播长片用 1080×1920。")
    fps = meta.get("fps", 30)
    if fps not in kit.FRAME_RATES:
        must.append(f"meta.fps「{fps}」不支持{_once(hinted, 'fps', [str(x) for x in kit.FRAME_RATES])}。")
    if meta.get("title"):
        texts.append(f"[片名] {meta['title']}")
    if meta.get("brand"):
        texts.append(f"[品牌] {meta['brand']}")
    if not str(meta.get("title") or "").strip():
        suggest.append("meta.title 空着：片名会出现在工作台与工作日志里，建议写一个。")

    # ---- 配音：先读出来，后面场次和字幕都要对着它核
    voice = board.get("voice")
    if not isinstance(voice, list) or not voice:
        must.append("voice 不能为空：OpenFilm 版是配音驱动的，至少给一条配音（整条或分段都行）。")
        voice = []
    covered: list[tuple[float, float]] = []
    for index, clip in enumerate(voice, 1):
        label = str(clip.get("id") or f"配音{index}")
        try:
            at = float(clip.get("at", 0.0))
        except (TypeError, ValueError):
            must.append(f"配音 {label} 的 at 不是数字。")
            continue
        src = resolve(base, str(clip.get("src") or ""))
        length = media_duration(src)
        if length is None:
            if not src.is_file():
                must.append(f"配音 {label} 找不到文件：{src}")
            else:
                suggest.append(f"配音 {label} 读不出时长（装上 FFmpeg 才能核对其长度）：{src.name}")
            covered.append((at, at))
            continue
        start = float(clip.get("start") or 0.0)
        end = float(clip["end"]) if clip.get("end") not in (None, "") else length
        if end <= start:
            must.append(f"配音 {label} 的出点 {sec(end)}s 必须晚于入点 {sec(start)}s。")
            continue
        if end > length + 0.02:
            must.append(f"配音 {label} 的出点 {sec(end)}s 超过了素材长度（{length:.2f}s）。")
        covered.append((at, at + (end - start)))

    # 配音片段都落在同一条声音轨上：互相重叠会打架，必须在分镜稿阶段就拦下
    by_time = sorted(covered)
    for (a1, b1), (a2, b2) in zip(by_time, by_time[1:]):
        if a2 < b1 - 0.001:
            must.append(f"配音片段重叠：{sec(a1)}–{sec(b1)}s 与 {sec(a2)}–{sec(b2)}s 叠在一起；同一条声音轨放不下，请排开。")

    # ---- 场次
    scenes = board.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        must.append("scenes 必须是非空数组。")
        must.extend(kit.internal_text_problems(texts))
        return must, suggest, texts

    prev_end = -1.0
    prev_id = ""
    total = 0.0
    seen_ids: set[str] = set()
    for order, scene in enumerate(scenes, 1):
        sid = str(scene.get("id") or f"场次{order}")
        if not SCENE_ID.match(sid):
            must.append(f"场次 {sid} 的 id 只能用小写字母、数字、连字符，且以字母或数字开头。")
        if sid in seen_ids:
            must.append(f"场次 id「{sid}」出现了两次。")
        seen_ids.add(sid)
        try:
            start = quantize(float(scene["start"]))
            end = quantize(float(scene["end"]))
        except (KeyError, TypeError, ValueError):
            must.append(f"场次 {sid} 缺少合法的数字 start / end。")
            continue
        if end <= start:
            must.append(f"场次 {sid} 的结束 {sec(end)}s 必须晚于开始 {sec(start)}s。")
            continue
        if order == 1 and abs(start) > 0.001:
            must.append(f"第一场 {sid} 必须从 0 秒开始，现在是 {sec(start)}s。")
        if prev_end >= 0:
            if start < prev_end - 0.001:
                must.append(f"场次 {sid} 与上一场 {prev_id} 重叠了 {sec(prev_end - start)}s。")
            elif start > prev_end + 0.001:
                must.append(
                    f"场次 {sid} 与上一场 {prev_id} 之间有 {sec(start - prev_end)}s 的缝——片段之间留缝就是黑一帧，把 start 收到 {sec(prev_end)}s。"
                )
        duration = end - start
        if duration > kit.SCENE_MAX_SECONDS:
            must.append(f"场次 {sid} 长达 {sec(duration)}s（单场上限 {sec(kit.SCENE_MAX_SECONDS)}s），请按内容拆成两场。")
        elif duration < 1.2:
            suggest.append(f"场次 {sid} 只有 {sec(duration)}s，观众还没看清就换了，建议并到相邻场次。")
        prev_end, prev_id, total = end, sid, max(total, end)

        layout = str(scene.get("layout") or "")
        if layout not in kit.LAYOUTS:
            must.append(f"场次 {sid} 的 layout「{layout}」不在随包 8 种版式里{_once(hinted, 'layout', list(kit.LAYOUTS))}。")
            continue
        rule = kit.LAYOUTS[layout]
        pip_pos = scene.get("pip_pos")
        if pip_pos is not None and pip_pos not in kit.PIP_POSITIONS:
            must.append(f"场次 {sid} 的 pip_pos「{pip_pos}」不对{_once(hinted, 'pip', list(kit.PIP_POSITIONS))}。")

        heading = str(scene.get("title") or "").strip()
        subtitle = str(scene.get("subtitle") or "").strip()
        if layout not in ("quote",) and not heading:
            must.append(f"场次 {sid}（{rule['name']}）缺 title。")
        if heading or subtitle:
            texts.append(f"[{sid}·{rule['name']}] " + " ｜ ".join(x for x in (heading, subtitle) if x))

        items = scene.get("items") or []
        limit = int(rule["max_items"])
        if limit == 0 and items:
            suggest.append(f"场次 {sid}（{rule['name']}）不使用 items，写了也不会显示。")
        if limit and not items:
            must.append(f"场次 {sid}（{rule['name']}）至少要有一条拍（items）。")
        if len(items) > limit > 0:
            must.append(f"场次 {sid}（{rule['name']}）有 {len(items)} 条拍，这一版式最多 {limit} 条。")
        times: list[float] = []
        for nth, item in enumerate(items[:limit], 1):
            try:
                at = quantize(float(item["at"]))
            except (KeyError, TypeError, ValueError):
                must.append(f"场次 {sid} 第 {nth} 拍缺少合法的数字 at。")
                continue
            if not (start <= at < end):
                must.append(f"场次 {sid} 第 {nth} 拍的时间 {sec(at)}s 不在场次（{sec(start)}–{sec(end)}s）内。")
            times.append(at)
            icon = item.get("icon")
            if icon is not None:
                if str(icon) not in kit.ICONS:
                    must.append(f"场次 {sid} 第 {nth} 拍的图标「{icon}」不在随包图标表里{_once(hinted, 'icon', sorted(kit.ICONS))}。")
            text_heading = str(item.get("heading") or "").strip()
            if layout in NEEDS_HEADING and not text_heading:
                must.append(f"场次 {sid} 第 {nth} 拍缺 heading（这一版式靠它显示文字）。")
            value = item.get("value")
            if layout in NEEDS_NUMBER:
                if value is None or not NUMBER.search(str(value)):
                    must.append(f"场次 {sid} 第 {nth} 拍的 value「{value}」里没有数字——{rule['name']}要靠数字滚动。")
            parts = [text_heading, str(item.get("body") or "").strip()]
            if value is not None:
                parts.insert(0, f"{value} {str(item.get('label') or '').strip()}".strip())
            texts.append(f"[{sid}·拍{nth}] " + " ｜ ".join(x for x in parts if x))
        gaps = [b - a for a, b in zip(times, times[1:])]
        if gaps and min(gaps) < 0.6:
            suggest.append(f"场次 {sid} 有两拍只隔 {sec(min(gaps))}s，观众来不及看清上一拍，建议拉开到 0.6s 以上。")

    # ---- 字幕
    previous: tuple[float, float] | None = None
    captions = board.get("captions") or []
    if not captions:
        suggest.append("没有字幕行：要字幕就把 captions 写上（OpenFilm 版的字幕走字幕轨，不画进页面）。")
    for nth, cap in enumerate(captions, 1):
        text = str(cap.get("text") or "").strip()
        try:
            c_start = quantize(float(cap["start"]))
            c_end = quantize(float(cap["end"]))
        except (KeyError, TypeError, ValueError):
            must.append(f"字幕第 {nth} 条缺少合法的数字 start / end。")
            continue
        if c_end <= c_start:
            must.append(f"字幕第 {nth} 条的结束必须晚于开始。")
            continue
        if previous is not None and c_start < previous[1] - 0.001:
            must.append(f"字幕第 {nth} 条（{sec(c_start)}–{sec(c_end)}s）与上一条重叠。")
        if c_end > total + 0.001:
            must.append(f"字幕第 {nth} 条结束在 {sec(c_end)}s，落在片尾之外（片长 {sec(total)}s）。")
        if not text:
            must.append(f"字幕第 {nth} 条没有文字。")
        elif kit.display_width(text) > kit.CAPTION_MAX_COLUMNS:
            must.append(
                f"字幕第 {nth} 条「{text[:10]}…」占了 {kit.display_width(text)} 列（汉字算 2 列），单行最多 {kit.CAPTION_MAX_COLUMNS} 列，请断成两条。"
            )
        if covered and not any(a <= c_start + 0.001 and c_end - 0.001 <= b for a, b in covered):
            must.append(f"字幕第 {nth} 条（{sec(c_start)}–{sec(c_end)}s）下面没有配音：字幕要跟着声音走，挪到配音的时间段里。")
        previous = (c_start, c_end)
        texts.append(f"[字幕{nth}] {text}")

    # ---- 配音要盖到片尾
    if covered:
        voice_end = max(b for _, b in covered)
        if voice_end < total - 0.5:
            must.append(f"配音没有铺到片尾：片长 {sec(total)}s，配音只到 {sec(voice_end)}s。换更长的配音，或把最后一场的 end 收到配音结束的地方。")

    pip = board.get("pip")
    if pip:
        if not str(pip.get("src") or "").strip():
            must.append("pip 缺 src：要真人小窗就给出视频素材的路径，不要就删掉 pip。")
        elif not resolve(base, str(pip["src"])).is_file():
            must.append(f"真人素材找不到：{resolve(base, str(pip['src']))}")
        if pip.get("pos") is not None and pip.get("pos") not in kit.PIP_POSITIONS:
            must.append(f"pip.pos「{pip.get('pos')}」不对（可选：{', '.join(kit.PIP_POSITIONS)}）。")
    bgm = board.get("bgm")
    if bgm and not resolve(base, str(bgm.get("src") or "")).is_file():
        must.append(f"垫乐找不到：{bgm.get('src')}")
    for nth, effect in enumerate(board.get("sfx") or [], 1):
        if not resolve(base, str(effect.get("src") or "")).is_file():
            must.append(f"音效第 {nth} 条找不到：{effect.get('src')}")

    # 内部字样（版本号 / 提示词 / SOURCE / SAFE ZONE / YOUR BRIEF / 竖屏精编版…）一律不入画。
    must.extend(kit.internal_text_problems(texts))

    return must, suggest, texts


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：分镜稿 board.json 的硬规则校验与画面文字抽出")
    ap.add_argument("board", help="board.json 路径")
    ap.add_argument("--extract-text", action="store_true", help="同时打印全片画面字与字幕清单")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args(argv)

    path = Path(args.board).expanduser()
    if not path.is_file():
        print(f"找不到分镜稿：{path}", file=sys.stderr)
        return 1
    try:
        board = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        print(f"分镜稿不是合法的 JSON：{error}", file=sys.stderr)
        return 1
    if not isinstance(board, dict):
        print("分镜稿最外层必须是一个对象（{ … }）。", file=sys.stderr)
        return 1

    must, suggest, texts = check_board(board, path.parent)
    if args.json:
        print(json.dumps({"ok": not must, "must_fix": must, "suggest": suggest, "texts": texts}, ensure_ascii=False, indent=2))
        return 0 if not must else 1

    print(f"校验 {path.name}：必须改 {len(must)} 条，建议改 {len(suggest)} 条")
    if must:
        print("\n【必须改】")
        for item in must:
            print(f"  - {item}")
    if suggest:
        print("\n【建议改】")
        for item in suggest:
            print(f"  - {item}")
    if args.extract_text:
        print("\n【全片画面文字与字幕（请对照大脑专名表与禁用词复核）】")
        for line in texts:
            print(f"  {line}")
    return 0 if not must else 1


if __name__ == "__main__":
    raise SystemExit(main())
