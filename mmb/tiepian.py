"""贴片：成片剪好之后，按台词在素材库里找素材，给成片加贴片（b-roll / 信息图 / 画中画）。

这个模块管确定性的那几步：

- 读词级时间戳：剪口播工程的 ``raw_transcript.json``、素材库的 ``transcript.json``、通用的转写 JSON，
  或没有转写时调用本机转写（``zhuanxie``）自动转一份；
- ``search_assets`` 复用素材库（``sucai.search``）在标签、描述、转写与正文里找素材；
- 贴片清单 JSON 校验：``[{起秒, 止秒, 素材编号, 贴法, 文字}]``——起止不越界、素材存在且是视频/图片、贴法合法；
- 确认门禁：``plan`` 写出工作目录与清单（状态「等会员确认」），``confirm`` 标「已确认」，没确认不渲染；
- ``render`` 用 ffmpeg overlay 按清单渲染，保持原视频比例与分辨率、输出新成片、不覆盖原片；
  画中画与角落按比例缩放（画中画在右下、角落右上），全屏铺满原画幅；
- 交付物「贴片页」：清单 + 成片文件（mp4 随交付物大件），并在工作日志留一条。

剪口播保持纯剪、不自动贴片；贴片是成片之后的独立一步。只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from typing import Any, cast

from . import atomic, brain, deliverable, sucai, theme, tools, xiangmu, zhuanxie
from .links import show

# 这个 skill 的名字与交付物类型。
SKILL = "mmb-tiepian"
KIND = "贴片页"

# 工作目录：~/.mmb/work/tiepian/<标题>/。
WORK = Path(".mmb") / "work" / "tiepian"

# 工作目录里的文件。
PLAN_FILE = "plan.json"
TRANSCRIPT_FILE = "transcript.json"
OUTPUT_NAME = "成片-贴片.mp4"
ENTRY = "index.html"

# 清单状态。
STATE_WAIT = "等会员确认"
STATE_CONFIRMED = "已确认"

# 允许的贴法。
PLACEMENTS: tuple[str, ...] = ("画中画", "全屏", "角落")

# 交付物目录名：<编号>-v<版本>。
PAGE_NAME = re.compile(r"^(\d+)-v(\d+)$")

# 文件名里不能有的字符。
UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

# 清单里每条允许的字段。
ENTRY_FIELDS: tuple[str, ...] = ("起秒", "止秒", "素材编号", "贴法", "文字")

# 画中画与角落按原画幅比例缩放；全屏铺满。
PIP_WIDTH = 0.40
PIP_HEIGHT = 0.50
CORNER_WIDTH = 0.24
CORNER_HEIGHT = 0.28
MARGIN_RATIO = 0.03

# 词级转写切行：停顿超过这么多秒、或遇到句末标点、或一行字太长就换行。
LINE_GAP = 0.8
LINE_CHARS = 22
SENTENCE_END = ("。", "！", "？", "!", "?", "；", ";")

# 找转写时的续期文件名。
TRANSCRIPT_NAMES = ("raw_transcript.json", "transcript.json")


class TiepianError(Exception):
    """这一趟贴片做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Word:
    """词级时间戳里的一个词：（起秒，止秒，原文）。"""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Line:
    """把词按停顿与标点拼成的一行台词。"""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Shot:
    """清单里校验通过的一条贴片：时间段、素材（编号/原文件/类型/标题）与贴法。"""

    start: float
    end: float
    identifier: str
    placement: str
    text: str
    source: Path
    title: str
    kind: str


# ---- 路径与小工具 ----


def safe_title(title: str) -> str:
    """标题当目录/文件名用：去掉不能进文件名的字符，空白换成下划线。"""
    cleaned = UNSAFE.sub("", title).strip()
    cleaned = "_".join(cleaned.split())
    return cleaned or "未命名"


def clock(seconds: float) -> str:
    """秒数写成 00:03.60。"""
    total = max(0.0, float(seconds))
    minutes = int(total // 60)
    rest = total - minutes * 60
    return f"{minutes:02d}:{rest:05.2f}"


def work_root(home: Path) -> Path:
    """贴片工作目录的根。"""
    return home / WORK


def work_path(home: Path, title: str) -> Path:
    """一份贴片的工作目录：~/.mmb/work/tiepian/<标题>/。"""
    return work_root(home) / safe_title(title)


def _today() -> str:
    return date.today().isoformat()


# ---- 读词级时间戳 ----


def _read_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise TiepianError(f"{what} {show(path)} 读不出来（{error.strerror or error}）。") from error
    except ValueError as error:
        raise TiepianError(f"{what} {show(path)} 不是合法的 JSON（{error}）。") from error


def _words_from_data(data: Any) -> list[Word]:
    """从转写 JSON 里取词级时间戳；支持 segments[].words[] 与顶层 words[] 两种形状。"""
    if not isinstance(data, dict):
        return []
    found: list[Word] = []
    segments = data.get("segments")
    groups: list[Any] = []
    if isinstance(segments, list):
        groups = [segment.get("words") for segment in segments if isinstance(segment, dict)]
    elif isinstance(data.get("words"), list):
        groups = [data.get("words")]
    for group in groups:
        if not isinstance(group, list):
            continue
        for item in group:
            if not isinstance(item, dict):
                continue
            try:
                start = float(item["start"])
                end = float(item["end"])
            except (KeyError, TypeError, ValueError):
                continue
            text = item.get("word", item.get("text", ""))
            if isinstance(text, str) and text.strip():
                found.append(Word(start=start, end=end, text=text))
    found.sort(key=lambda word: (word.start, word.end))
    return found


def read_words(source: Path) -> list[Word]:
    """读词级时间戳：转写 JSON、剪口播工程目录（raw_transcript.json）或素材资产目录（transcript.json）。"""
    path = source.expanduser()
    if path.is_dir():
        for name in TRANSCRIPT_NAMES:
            candidate = path / name
            if candidate.is_file():
                path = candidate
                break
        else:
            raise TiepianError(
                f"这个目录里没有词级时间戳转写（要 raw_transcript.json 或 transcript.json）：{show(source)}。"
                "剪口播工程先运行 transcribe，或直接把转写 JSON 的路径给过来。"
            )
    if not path.is_file():
        raise TiepianError(
            f"找不到转写文件：{show(path)}。给剪口播工程目录、素材资产目录，或带词级时间戳的转写 JSON。"
        )
    if path.suffix.lower() != ".json":
        raise TiepianError(
            f"转写要带词级时间戳（JSON，里面有 segments[].words[]）；{show(path)} 不是这样的文件。"
            "逐字稿本身没有时间戳，请给转写文件或剪口播工程。"
        )
    words = _words_from_data(_read_json(path, "转写"))
    if not words:
        raise TiepianError(
            f"转写里没有词级时间戳（segments[].words[] 是空的）：{show(path)}。"
            "剪口播工程先运行 transcribe 拿到词级时间戳，或换一份带词级时间戳的转写。"
        )
    return words


def transcript_lines(words: Sequence[Word], *, max_gap: float = LINE_GAP, max_chars: int = LINE_CHARS) -> list[Line]:
    """把词级时间戳按停顿、句末标点与行长拼成带起止秒的台词行。"""
    lines: list[Line] = []
    current: list[Word] = []

    def flush() -> None:
        if not current:
            return
        text = "".join(word.text for word in current).strip()
        if text:
            lines.append(Line(start=current[0].start, end=current[-1].end, text=text))
        current.clear()

    for word in words:
        if current:
            gap = word.start - current[-1].end
            length = sum(len(item.text) for item in current) + len(word.text)
            if gap > max_gap or current[-1].text.rstrip().endswith(SENTENCE_END) or length > max_chars:
                flush()
        current.append(word)
    flush()
    return lines


def load_words(
    home: Path,
    video: Path,
    *,
    transcript: Path | str | None = None,
    workdir: Path | None = None,
    model: str = "small",
) -> tuple[Path, list[Word]]:
    """找到或转出一份词级时间戳：给了转写就用；否则找旁边的剪口播工程/同名转写；都没有就本机转写。"""
    if transcript is not None:
        path = Path(transcript).expanduser()
        return path, read_words(path)

    video = video.expanduser()
    project = video.parent / f"{video.stem}_剪辑"
    candidates = [
        project / "raw_transcript.json",
        video.with_suffix(".transcript.json"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate, read_words(candidate)

    folder = workdir if workdir is not None else work_path(home, video.stem)
    target = folder / TRANSCRIPT_FILE
    if target.is_file():
        try:
            words = read_words(target)
            if words:
                return target, words
        except TiepianError:
            pass  # 旧的自动转写坏了就重新转一份
    try:
        folder.mkdir(parents=True, exist_ok=True)
        zhuanxie.transcribe(video, target, model, [], allow_download=True, home=home)
    except zhuanxie.TranscribeError as error:
        raise TiepianError(f"没有找到词级时间戳转写，自动转写也没做成：{error}") from error
    except OSError as error:
        raise TiepianError(f"转写结果写不进 {show(target)}（{error.strerror or error}）。") from error
    return target, read_words(target)


# ---- 搜素材 ----


def search_assets(home: Path, query: str) -> list[sucai.Hit]:
    """在素材库里搜素材：复用 sucai.search（标签、描述、转写文字、正文）。"""
    return sucai.search(home, query)


def search_text(home: Path, query: str) -> str:
    """search 命令的输出：命中列出编号、原文件路径与命中位置；没找到如实说。"""
    needle = query.strip()
    if not needle:
        raise TiepianError("search 后面要跟要搜的词，例如：search 早餐")
    hits = search_assets(home, needle)
    if not hits:
        return (
            f"素材库里没找到和「{needle}」匹配的素材。换个词再搜，或先去 /mmb-sucai 补素材；"
            "找不到合适素材就如实告诉会员缺什么。"
        )
    lines = [f"素材库里找到 {len(hits)} 条和「{needle}」匹配的素材："]
    for hit in hits:
        matched = "、".join(hit.matched) if hit.matched else "—"
        lines.append(f"  {hit.identifier}：{show(hit.path)}（{hit.kind or '素材'}，命中 {matched}）")
    return "\n".join(lines)


# ---- 贴片清单校验 ----


def _number(value: object) -> float | None:
    """数字（排除 bool、NaN、无穷）；不是数字返回 None。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    converted = float(value)
    if not math.isfinite(converted):
        return None
    return converted


def validate_plan(home: Path, entries: object, duration: float) -> list[Shot]:
    """校验贴片清单：起止不越界、素材存在且是视频/图片、贴法合法。返回按起秒排好的条目。"""
    if not isinstance(entries, list):
        raise TiepianError("贴片清单要是一个数组，每一项有 起秒、止秒、素材编号、贴法（可选 文字）。")
    if not entries:
        raise TiepianError("贴片清单是空的：一条贴片都没有。先找值得贴的点和素材，写好清单再 plan。")

    problems: list[str] = []
    shots: list[Shot] = []
    for index, raw in enumerate(entries, start=1):
        where = f"第 {index} 条"
        if not isinstance(raw, Mapping):
            problems.append(f"{where} 应该是一个对象（起秒、止秒、素材编号、贴法、文字）。")
            continue
        item = cast(Mapping[str, object], raw)

        start_raw = item.get("起秒")
        end_raw = item.get("止秒")
        start = _number(start_raw)
        end = _number(end_raw)
        time_ok = True
        if "起秒" not in item:
            problems.append(f"{where} 缺了「起秒」。")
            time_ok = False
        elif start is None:
            problems.append(f"{where} 的「起秒」要是一个数字（秒），现在是：{start_raw!r}。")
            time_ok = False
        elif start < 0:
            problems.append(f"{where} 的「起秒」不能是负数，现在是：{start:g} 秒。")
            time_ok = False
        if "止秒" not in item:
            problems.append(f"{where} 缺了「止秒」。")
            time_ok = False
        elif end is None:
            problems.append(f"{where} 的「止秒」要是一个数字（秒），现在是：{end_raw!r}。")
            time_ok = False
        if time_ok and start is not None and end is not None:
            if end <= start:
                problems.append(f"{where} 的「起秒」要小于「止秒」，现在是：{start:g}–{end:g} 秒。")
                time_ok = False
            elif end > duration + 0.001:
                problems.append(
                    f"{where} 的「止秒」越界了：成片只有 {duration:.1f} 秒，清单写到 {end:g} 秒。"
                )
                time_ok = False

        identifier_raw = item.get("素材编号")
        identifier = identifier_raw.strip() if isinstance(identifier_raw, str) else ""
        source: Path | None = None
        title = ""
        kind = ""
        asset_ok = False
        if "素材编号" not in item or not identifier:
            problems.append(f"{where} 缺了「素材编号」（要在素材库里先有这条素材）。")
        else:
            page = sucai.asset_folder(home, identifier) / sucai.PAGE_NAME
            if not page.is_file():
                problems.append(
                    f"{where} 的素材编号「{identifier}」素材库里没有编号「{identifier}」的素材。先运行 /mmb-sucai 搜集素材，或换一条。"
                )
            else:
                source_text = brain.read_field(page, "原文件") or brain.read_field(page, "来源") or ""
                if not source_text:
                    problems.append(f"{where} 的素材「{identifier}」资产页里没写原文件路径。重新扫一遍素材库。")
                else:
                    candidate = Path(source_text).expanduser()
                    if not candidate.is_file():
                        problems.append(f"{where} 的素材「{identifier}」原文件找不到：{show(candidate)}。")
                    else:
                        kind = brain.read_field(page, "类型") or sucai.kind_of(candidate) or ""
                        title = brain.read_field(page, "标题") or candidate.stem
                        if kind not in (sucai.KIND_VIDEO, sucai.KIND_IMAGE):
                            problems.append(
                                f"{where} 的素材「{identifier}」是「{kind or '未知'}」——贴片只能用视频或图片素材。"
                            )
                        else:
                            source = candidate
                            asset_ok = True

        placement_raw = item.get("贴法")
        placement = placement_raw.strip() if isinstance(placement_raw, str) else ""
        placement_ok = False
        if "贴法" not in item or not placement:
            problems.append(f"{where} 缺了「贴法」（画中画 / 全屏 / 角落）。")
        elif placement not in PLACEMENTS:
            problems.append(
                f"{where} 的「贴法」只认「画中画」「全屏」「角落」，收到的是：{placement_raw!r}。"
            )
        else:
            placement_ok = True

        text_raw = item.get("文字", "")
        if text_raw is None:
            text_raw = ""
        if not isinstance(text_raw, str):
            problems.append(f"{where} 的「文字」要是一段文字（可以留空）。")
            text_ok = False
            text = ""
        else:
            text_ok = True
            text = text_raw.strip()

        if time_ok and asset_ok and placement_ok and text_ok and start is not None and end is not None and source is not None:
            shots.append(
                Shot(
                    start=start,
                    end=end,
                    identifier=identifier,
                    placement=placement,
                    text=text,
                    source=source,
                    title=title,
                    kind=kind,
                )
            )

    if problems:
        listed = "\n".join(f"  - {problem}" for problem in problems)
        raise TiepianError(f"贴片清单有这些不对：\n{listed}")

    shots.sort(key=lambda shot: (shot.start, shot.end, shot.identifier))
    return shots


def _entry_dict(shot: Shot) -> dict[str, object]:
    """Shot 写回 JSON 的形状（与清单字段一致）。"""
    return {
        "起秒": round(shot.start, 3),
        "止秒": round(shot.end, 3),
        "素材编号": shot.identifier,
        "贴法": shot.placement,
        "文字": shot.text,
    }


# ---- 工作目录、清单状态与确认门禁 ----


def read_plan(workdir: Path) -> dict[str, Any]:
    """读一份贴片计划（plan.json）。"""
    path = workdir / PLAN_FILE
    if not path.is_file():
        raise TiepianError(f"这个目录里没有贴片计划（{PLAN_FILE}）：{show(workdir)}。先运行 plan 出清单。")
    data = _read_json(path, "贴片计划")
    if not isinstance(data, dict):
        raise TiepianError(f"贴片计划 {show(path)} 的内容应该是一个对象。")
    return {str(key): value for key, value in data.items()}


def save_plan(workdir: Path, data: Mapping[str, object]) -> Path:
    """把贴片计划写回工作目录（先写临时文件再换名）。"""
    path = workdir / PLAN_FILE
    body = json.dumps(dict(data), ensure_ascii=False, indent=2) + "\n"
    try:
        workdir.mkdir(parents=True, exist_ok=True)
        atomic.write(path, body.encode("utf-8"))
    except OSError as error:
        raise TiepianError(f"贴片计划写不进 {show(path)}（{error.strerror or error}）。看看家目录是不是有写入权限。") from error
    return path


def _workdir_candidate(home: Path, given: str) -> Path:
    """按「目录路径」或「标题」找一份贴片工作目录。"""
    raw = Path(given).expanduser()
    if raw.is_dir():
        return raw
    named = work_path(home, given)
    if named.is_dir():
        return named
    return raw


def require_workdir(home: Path, given: str) -> Path:
    """确认到一个存在的贴片工作目录（里面有 plan.json）。"""
    folder = _workdir_candidate(home, given)
    if not (folder / PLAN_FILE).is_file():
        raise TiepianError(
            f"找不到贴片工作目录：{show(Path(given).expanduser())}（里面没有 {PLAN_FILE}）。"
            "先运行 plan 出一份贴片清单，再来 confirm / render。"
        )
    return folder


def plan(
    home: Path,
    video: Path | str,
    listing: Path | str | object,
    *,
    transcript: Path | str | None = None,
    title: str | None = None,
    workdir: Path | str | None = None,
    model: str = "small",
) -> str:
    """校验清单并写出贴片计划，状态「等会员确认」；把清单摆给会员看。"""
    source = Path(video).expanduser()
    if not source.is_file():
        raise TiepianError(f"找不到成片：{show(source)}。先把成片剪好导出来，再给它做贴片。")

    if isinstance(listing, (str, Path)):
        list_path = Path(listing).expanduser()
        if not list_path.is_file():
            raise TiepianError(f"找不到贴片清单文件：{show(list_path)}。")
        entries = _read_json(list_path, "贴片清单")
    else:
        entries = listing

    try:
        info = sucai.probe(source)
    except sucai.SucaiError as error:
        raise TiepianError(str(error)) from error
    if not info.has_video:
        raise TiepianError(f"{show(source)} 里没有画面，不是成片视频。")
    if info.duration <= 0:
        raise TiepianError(f"读不出成片时长：{show(source)}。看看它是不是坏的。")

    chosen_title = (title or source.stem).strip() or "未命名"
    folder = Path(workdir).expanduser() if workdir is not None else work_path(home, chosen_title)
    transcript_path, _words = load_words(home, source, transcript=transcript, workdir=folder, model=model)

    shots = validate_plan(home, entries, info.duration)

    created = _today()
    if (folder / PLAN_FILE).is_file():
        try:
            old = read_plan(folder)
            if isinstance(old.get("创建"), str) and old["创建"]:
                created = str(old["创建"])
        except TiepianError:
            pass
    data: dict[str, object] = {
        "标题": chosen_title,
        "成片": str(source.resolve()),
        "转写": str(transcript_path.resolve()),
        "时长": info.duration,
        "宽": info.width,
        "高": info.height,
        "清单": [_entry_dict(shot) for shot in shots],
        "状态": STATE_WAIT,
        "创建": created,
        "更新": _today(),
    }
    save_plan(folder, data)

    lines = [
        f"贴片清单《{chosen_title}》",
        f"成片：{show(source)}（{clock(info.duration)}，{info.width}×{info.height}）",
        f"转写：{show(transcript_path)}",
        f"共 {len(shots)} 处贴片：",
    ]
    for index, shot in enumerate(shots, start=1):
        label = f"文字：{shot.text}" if shot.text else "文字：（无）"
        lines.append(
            f"  {index}. {clock(shot.start)}–{clock(shot.end)}（{shot.start:.1f} 秒–{shot.end:.1f} 秒）"
            f"  {shot.placement}  {shot.identifier}《{shot.title}》（{shot.kind}）  {label}"
        )
    lines += [
        "",
        f"工作目录：{show(folder)}",
        f"状态：{STATE_WAIT}——先把这份清单给会员看，哪里不对就改清单重新 plan。",
        "会员明确点头后运行：",
        f"  python3 <本 skill 的目录>/scripts/tiepian.py confirm {show(folder)}",
        f"  python3 <本 skill 的目录>/scripts/tiepian.py render {show(folder)}",
    ]
    return "\n".join(lines)


def confirm(home: Path, given: str) -> str:
    """会员看过清单、明确点头：把状态标成已确认；未确认不许渲染。"""
    folder = require_workdir(home, given)
    data = read_plan(folder)
    data["状态"] = STATE_CONFIRMED
    data["更新"] = _today()
    save_plan(folder, data)
    return (
        f"贴片清单已确认：{show(folder)}。\n"
        f"现在可以运行 render {show(folder)} 渲染新成片（默认保持原尺寸，原片不动）。"
    )


# ---- ffmpeg 渲染 ----


def _ffmpeg_advice(missing: Sequence[str]) -> str:
    return (
        f"这台机器上找不到 {' 和 '.join(missing)}（贴片渲染要用它）。先装上 ffmpeg，装完把 AI 软件关了重开：\n"
        "  Ubuntu / Debian：sudo apt update && sudo apt install ffmpeg\n"
        "  macOS：先装 Homebrew（https://brew.sh），再 brew install ffmpeg\n"
        "  Windows：winget install ffmpeg"
    )


def require_tools() -> tuple[str, str]:
    """找 ffmpeg 与 ffprobe；缺了说清怎么装。"""
    ffmpeg = tools.find_tool("ffmpeg")
    ffprobe = tools.find_tool("ffprobe")
    missing = [name for name, found in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not found]
    if missing or ffmpeg is None or ffprobe is None:
        raise TiepianError(_ffmpeg_advice(missing))
    return ffmpeg, ffprobe


def pick_encoder() -> str:
    """优先 libx264（画质好），没有就用 ffmpeg 自带的 mpeg4。"""
    ffmpeg = tools.find_tool("ffmpeg")
    if ffmpeg is None:
        raise TiepianError(_ffmpeg_advice(["ffmpeg"]))
    done = subprocess.run(
        [ffmpeg, "-hide_banner", "-encoders"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    listed = done.stdout or ""
    if "libx264" in listed:
        return "libx264"
    if "mpeg4" in listed:
        return "mpeg4"
    raise TiepianError("这台机器的 ffmpeg 没有一个能用的视频编码器（libx264、mpeg4 都没有）。换个完整的 ffmpeg（见装法）。")


def _even(value: float) -> int:
    """取正偶数（滤镜盒子的宽高用）。"""
    rounded = max(2, int(round(value)))
    return rounded - (rounded % 2)


def build_overlay_command(
    source: Path,
    shots: Sequence[Shot],
    output: Path,
    width: int,
    height: int,
    *,
    fps: str = "",
    encoder: str = "libx264",
) -> list[str]:
    """拼出 ffmpeg overlay 命令：主画面保持原宽高，贴片按贴法缩放后叠上去，原声保留。"""
    args: list[str] = ["ffmpeg", "-hide_banner", "-y", "-i", str(source)]
    filters: list[str] = []
    current = "[0:v]"
    margin = max(2, int(round(min(width, height) * MARGIN_RATIO)))
    fps_value = fps or "25"

    for index, shot in enumerate(shots):
        if shot.kind == sucai.KIND_IMAGE:
            args += ["-loop", "1", "-framerate", fps_value, "-i", str(shot.source)]
        else:
            args += ["-stream_loop", "-1", "-i", str(shot.source)]
        label = f"ov{index}"
        out_label = f"v{index}"
        duration = max(0.05, shot.end - shot.start)
        if shot.placement == "全屏":
            geometry = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
            position = "x=0:y=0"
        elif shot.placement == "画中画":
            box_w = _even(width * PIP_WIDTH)
            box_h = _even(height * PIP_HEIGHT)
            geometry = (
                f"scale={box_w}:{box_h}:force_original_aspect_ratio=decrease:force_divisible_by=2"
            )
            position = f"x=main_w-overlay_w-{margin}:y=main_h-overlay_h-{margin}"
        else:  # 角落
            box_w = _even(width * CORNER_WIDTH)
            box_h = _even(height * CORNER_HEIGHT)
            geometry = (
                f"scale={box_w}:{box_h}:force_original_aspect_ratio=decrease:force_divisible_by=2"
            )
            position = f"x=main_w-overlay_w-{margin}:y={margin}"
        filters.append(
            f"[{index + 1}:v]{geometry},format=rgba,"
            f"trim=duration={duration:.3f},setpts=PTS-STARTPTS+{shot.start:.3f}/TB[{label}]"
        )
        filters.append(
            f"{current}[{label}]overlay={position}:"
            f"enable='between(t,{shot.start:.3f},{shot.end:.3f})':eof_action=pass[{out_label}]"
        )
        current = f"[{out_label}]"

    if not shots:
        filters.append("[0:v]null[vout]")
        current = "[vout]"

    args += ["-filter_complex", ";".join(filters), "-map", current, "-map", "0:a?"]
    if encoder == "libx264":
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
    else:
        args += ["-c:v", encoder, "-q:v", "3"]
    args += [
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output),
    ]
    return args


# ---- 交付物：贴片页 ----


def _page_history(home: Path) -> list[dict[str, Any]]:
    """这个 skill 已经出过哪些贴片页交付物（读各目录的清单）。读不出的目录跳过。"""
    folder = deliverable.folder(home) / SKILL
    found: list[dict[str, Any]] = []
    if not folder.is_dir():
        return found
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or PAGE_NAME.match(child.name) is None:
            continue
        try:
            data = json.loads((child / deliverable.MANIFEST).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            found.append(cast(dict[str, Any], data))
    return found


def next_page(home: Path, title: str) -> tuple[str, int]:
    """同一标题沿用同一个编号、版本加一；新标题取下一个编号。"""
    history = _page_history(home)
    same = [item for item in history if str(item.get("标题", "")) == title]
    if same:
        serial = str(same[0].get("编号", "001"))
        version = max(int(item.get("版本", 0) or 0) for item in same) + 1
        return serial, version
    numbers: list[int] = []
    for item in history:
        raw = str(item.get("编号", ""))
        if raw.isdigit():
            numbers.append(int(raw))
    return f"{max(numbers, default=0) + 1:03d}", 1


def render_page(
    title: str,
    video_name: str,
    plan: Mapping[str, object],
    shots: Sequence[Shot],
    *,
    version: int = 1,
    date_text: str = "",
) -> str:
    """贴片页入口：成片预览 + 贴片清单表。自包含，不引用外部资源、不持有状态。"""
    rows: list[str] = []
    for index, shot in enumerate(shots, start=1):
        rows.append(
            "<tr>"
            f"<td>{index}</td>"
            f"<td>{escape(clock(shot.start))}–{escape(clock(shot.end))}</td>"
            f"<td>{escape(shot.placement)}</td>"
            f"<td>{escape(shot.identifier)}</td>"
            f"<td>{escape(shot.title)}<br><span class=\"sub\">{escape(Path(shot.source).name)}</span></td>"
            f"<td>{escape(shot.text) if shot.text else '—'}</td>"
            "</tr>"
        )
    width = plan.get("宽", 0)
    height = plan.get("高", 0)
    raw_duration = plan.get("时长", 0)
    duration = float(raw_duration) if isinstance(raw_duration, (int, float)) and not isinstance(raw_duration, bool) else 0.0
    shown_date = date_text or brain.today()
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)} · 贴片</title>
<style>{theme.css(True)}{CARD_CSS}</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">
<b>Make Money Buddy</b><em>贴片</em></div><div class="spacer"></div>
<span class="meta">第 {version} 版 · {shown_date}</span></header>
<main class="sheet">
<p class="eyebrow">贴片</p>
<h1>{escape(title)}</h1>
<p class="meta-line">共 {len(shots)} 处 · 保持原尺寸 {escape(str(width))}×{escape(str(height))} · 时长 {escape(clock(duration))} · 原片未覆盖</p>
<div class="stage-window window-corners player"><video controls preload="metadata" src="{escape(video_name)}"></video></div>
<h2>贴片清单</h2>
<div class="table-wrap"><table>
<thead><tr><th>#</th><th>时间</th><th>贴法</th><th>素材编号</th><th>素材</th><th>文字</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody>
</table></div>
<p class="note">这份贴片不持有状态：要改贴片清单，回到对话里说，改完重新确认、渲染，会生成新一版。</p>
</main>
</body>
</html>
"""


CARD_CSS = """
main.sheet{max-width:1060px;margin:30px auto 64px;padding:38px 42px 34px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
main.sheet::before{content:"";position:absolute;left:42px;right:42px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.eyebrow{margin:0 0 8px}
h1{margin:0 0 6px;font-size:clamp(29px,4vw,38px);line-height:1.18}
.meta-line{color:var(--muted);margin:0 0 18px;font-size:13.5px}
.player{padding:10px;margin:0 0 22px}
video{width:100%;max-height:70vh;display:block;background:#0B1207;border-radius:12px}
h2{margin:0 0 12px;font-size:23px;line-height:1.25}
.table-wrap{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard);overflow:auto}
table{width:100%;border-collapse:collapse;font-size:14px;min-width:660px}
th{font-family:var(--mono);font-size:11px;letter-spacing:.06em;color:var(--muted);text-align:left;padding:11px 13px;border-bottom:1.5px solid var(--line-strong);white-space:nowrap}
td{text-align:left;vertical-align:top;padding:11px 13px;border-bottom:1px solid var(--line)}
tbody tr:last-child td{border-bottom:0}
tbody tr:nth-child(odd){background:rgba(232,176,46,.06)}
.sub{color:var(--muted);font-size:12px;word-break:break-all}
.note{color:var(--muted);font-size:13px;margin:22px 0 0;line-height:1.7}
@media (max-width:720px){main.sheet{margin:0;padding:22px 16px 28px;border:0;border-radius:0;box-shadow:none}main.sheet::before{display:none}h1{font-size:27px}h2{font-size:20px}}
"""


def publish(
    home: Path,
    title: str,
    video: Path,
    plan: Mapping[str, object],
    shots: Sequence[Shot],
    *,
    project: str = "",
) -> Path:
    """把贴片页写成交付物：成片随交付物大件（不内联），清单带上贴片表与所属项目。"""
    serial, version = next_page(home, title)
    name = f"{serial}-v{version}"
    video_name = OUTPUT_NAME
    chosen = project.strip() or str(plan.get("项目") or "").strip()
    account = brain.folder(home) / brain.ACCOUNT_PAGE
    platform = (brain.read_field(account, "平台") or "") if account.is_file() else ""
    try:
        claimed = xiangmu.claim(home, project=chosen, title=title, platform=platform)
    except xiangmu.XiangmuError as error:
        raise TiepianError(str(error)) from error
    project_serial = claimed.serial if claimed is not None else ""
    width = plan.get("宽", 0)
    height = plan.get("高", 0)
    raw_duration = plan.get("时长", 0)
    duration = float(raw_duration) if isinstance(raw_duration, (int, float)) and not isinstance(raw_duration, bool) else 0.0
    manifest: dict[str, object] = {
        "标题": title,
        "类型": KIND,
        "日期": brain.today(),
        "入口文件": ENTRY,
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": [],
        "摘要": f"{len(shots)} 处贴片，保持原尺寸 {width}×{height}",
        "成片文件": video_name,
        "源视频": str(plan.get("成片") or ""),
        "时长": round(duration, 2),
        "宽": width,
        "高": height,
        "清单": [_entry_dict(shot) for shot in shots],
    }
    if project_serial:
        manifest["项目"] = project_serial
    html = render_page(title, video_name, plan, shots, version=version, date_text=brain.today())
    placed = deliverable.write(
        home,
        SKILL,
        name,
        manifest,
        html,
        files={video_name: video},
    )
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, manifest=placed / deliverable.MANIFEST)
        except xiangmu.XiangmuError as error:
            raise TiepianError(f"贴片页做好了，但项目页没挂上：{error}") from error
    return placed


# ---- 渲染 ----


def render(home: Path, given: str, *, project: str = "") -> str:
    """按已确认的清单用 ffmpeg overlay 渲染新成片（保持原宽高、不覆盖原片），并出贴片页。"""
    folder = require_workdir(home, given)
    data = read_plan(folder)
    state = str(data.get("状态") or "")
    if state != STATE_CONFIRMED:
        raise TiepianError(
            f"贴片清单还没确认（现在状态：{state or STATE_WAIT}）。先把清单给会员看，他明确点头后运行：\n"
            f"  python3 <本 skill 的目录>/scripts/tiepian.py confirm {show(folder)}\n"
            "再运行 render。"
        )
    ffmpeg, _ffprobe = require_tools()
    source_text = str(data.get("成片") or "").strip()
    source = Path(source_text).expanduser() if source_text else Path()
    if not source_text or not source.is_file():
        raise TiepianError(f"成片文件找不到：{source_text or '（计划里没写）'}。把成片放回原处，或重新 plan。")
    try:
        info = sucai.probe(source)
    except sucai.SucaiError as error:
        raise TiepianError(str(error)) from error
    if not info.has_video:
        raise TiepianError(f"{show(source)} 里没有画面，不是成片视频。")
    shots = validate_plan(home, data.get("清单"), info.duration)

    output = folder / OUTPUT_NAME
    if output.resolve() == source.resolve():
        raise TiepianError("输出新成片的位置跟原片是同一个文件，会覆盖原片。换一个工作目录再渲染。")
    encoder = pick_encoder()
    command = build_overlay_command(source, shots, output, info.width, info.height, fps=info.fps, encoder=encoder)
    command[0] = ffmpeg
    try:
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError as error:
        raise TiepianError(f"ffmpeg 跑不起来（{error.strerror or error}）。装上完整的 ffmpeg，装完把 AI 软件关了重开。") from error
    if done.returncode != 0 or not output.is_file():
        output.unlink(missing_ok=True)
        tail = "\n".join((done.stderr or "").strip().splitlines()[-6:])
        raise TiepianError(f"贴片渲染没做成（ffmpeg 说：\n{tail}\n）。看看素材和成片是不是坏的，把这段给诊断（/mmb-zhenduan）看。")

    try:
        rendered_info = sucai.probe(output)
    except sucai.SucaiError as error:
        raise TiepianError(f"成片渲染出来了，但量不出尺寸：{error}") from error
    if (rendered_info.width, rendered_info.height) != (info.width, info.height):
        raise TiepianError(
            f"渲染出来的尺寸是 {rendered_info.width}×{rendered_info.height}，跟原片 {info.width}×{info.height} 对不上；"
            "这一版不能交，把这段给诊断（/mmb-zhenduan）看。"
        )

    title = str(data.get("标题") or source.stem).strip() or source.stem
    placed = publish(home, title, output, data, shots, project=project)
    said = [
        f"贴片做完了：《{title}》共 {len(shots)} 处贴片，保持原尺寸 {info.width}×{info.height}，原片没动。",
        f"新成片：{show(output)}",
        f"也放进工作台了：{show(placed)}（类型「{KIND}」）。",
    ]
    try:
        brain.log(home, "贴片", f"给《{title}》做了 {len(shots)} 处贴片，成片 {show(output)}，放进工作台「{KIND}」")
    except brain.BrainError as error:
        said.append(f"工作日志没记上（{error}），不影响这份贴片；跟会员说一声。")
    return "\n".join(said)


# ---- 读台词、状态与命令行 ----


def lines(
    home: Path,
    video: Path | str,
    *,
    transcript: Path | str | None = None,
    title: str | None = None,
    workdir: Path | str | None = None,
    model: str = "small",
) -> str:
    """把成片的词级转写按时间摆出来，给 agent 读台词找值得贴的点。"""
    source = Path(video).expanduser()
    if not source.is_file():
        raise TiepianError(f"找不到成片：{show(source)}。先把成片剪好导出来，再读台词。")
    try:
        info = sucai.probe(source)
    except sucai.SucaiError as error:
        raise TiepianError(str(error)) from error
    if not info.has_video:
        raise TiepianError(f"{show(source)} 里没有画面，不是成片视频。")
    chosen_title = (title or source.stem).strip() or "未命名"
    folder = Path(workdir).expanduser() if workdir is not None else work_path(home, chosen_title)
    transcript_path, words = load_words(home, source, transcript=transcript, workdir=folder, model=model)
    rows = transcript_lines(words)
    said = [
        f"《{chosen_title}》的台词（{show(source)}，{clock(info.duration)}，{info.width}×{info.height}）",
        f"转写：{show(transcript_path)}（{len(words)} 个词，{len(rows)} 行）",
        "",
    ]
    for index, row in enumerate(rows, start=1):
        said.append(f"{index:03d}. {clock(row.start)}–{clock(row.end)}（{row.start:.1f}s–{row.end:.1f}s） {row.text}")
    said += [
        "",
        "照台词找值得贴的点（产品名、数字、例子、人名、概念），运行 search 搜素材库，写好贴片清单后再 plan。",
    ]
    return "\n".join(said)


def status(home: Path) -> str:
    """看一眼环境、素材库与已有的贴片工作目录。只读，不改任何东西。"""
    said = [
        "MMB 贴片：成片剪好之后，按台词在素材库里找素材给成片加贴片（画中画 / 全屏 / 角落）：",
        "读台词找贴片点 → 搜素材 → 出清单给会员确认 → 确认后渲染新成片（保持原比例与分辨率、不覆盖原片）并放进工作台「贴片页」。",
        "",
        "环境：",
    ]
    ffmpeg, ffprobe = tools.find_tool("ffmpeg"), tools.find_tool("ffprobe")
    if ffmpeg and ffprobe:
        said.append("  - ffmpeg / ffprobe：在。")
    else:
        missing = [name for name, found in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not found]
        said.append(f"  - {' 和 '.join(missing)}：没有。")
        said.append("    " + _ffmpeg_advice(missing).split("\n", 1)[1].strip())
    try:
        assets = sucai.list_assets(home)
    except sucai.SucaiError as error:
        assets = []
        said.append(f"  - 素材库读不出来：{error}")
    said.append(f"  - 素材库：{len(assets)} 条素材。" + ("先运行 /mmb-sucai 整理素材。" if not assets else "用 search <词> 搜。"))

    workdirs: list[Path] = []
    root = work_root(home)
    if root.is_dir():
        workdirs = sorted(child for child in root.iterdir() if child.is_dir() and (child / PLAN_FILE).is_file())
    if workdirs:
        said.append("")
        said.append("已有的贴片工作目录：")
        for folder in workdirs:
            try:
                data = read_plan(folder)
                label = str(data.get("标题") or folder.name)
                state = str(data.get("状态") or STATE_WAIT)
                workdirs_count = len(data.get("清单", [])) if isinstance(data.get("清单"), list) else 0
                said.append(f"  - {show(folder)}：《{label}》{workdirs_count} 处，状态：{state}")
            except TiepianError:
                said.append(f"  - {show(folder)}：（计划读不出来）")
    else:
        said.append("")
        said.append("还没有贴片工作目录。先拿成片和转写运行 lines 读台词。")
    return "\n".join(said)


USAGE = """用法：python3 scripts/tiepian.py lines <成片> [--转写 转写.json或工程目录] [--标题 标题] [--模型 small]
      python3 scripts/tiepian.py search <词>
      python3 scripts/tiepian.py plan <成片> --清单 清单.json [--转写 ...] [--标题 标题] [--工作目录 目录] [--模型 small]
      python3 scripts/tiepian.py confirm <工作目录或标题>
      python3 scripts/tiepian.py render <工作目录或标题> [--项目 项目编号]
      python3 scripts/tiepian.py status

成片剪好之后，按台词在素材库里找素材给成片加贴片（b-roll / 信息图 / 画中画）：
  读台词找贴片点 → 搜素材 → 出一张贴片清单 → 会员确认 → 渲染新成片（保持原比例与分辨率、不覆盖原片）并放进工作台。
不带子命令时看一眼环境、素材库与已有的贴片工作目录。
  lines    读词级时间戳（剪口播工程的 raw_transcript.json、素材资产目录的 transcript.json、转写 JSON，或自动转写），按行摆出带起止秒的台词。
  search   复用素材库的搜索（标签、描述、转写、正文），返回素材编号与原文件路径。
  plan     校验清单（起止不越界、素材存在且是视频/图片、贴法合法），写 plan.json，状态「等会员确认」。
  confirm  会员看过清单、明确点头后标成已确认；未确认不许渲染。
  render   按已确认的清单用 ffmpeg overlay 渲染新成片到工作目录，并出工作台「贴片页」交付物。
  status   看环境、素材库条数与已有的贴片工作目录。

清单 JSON 的形状：[{"起秒": 1.0, "止秒": 3.0, "素材编号": "sp-xxxxxxxx", "贴法": "画中画", "文字": "说明"}]
  贴法只认：画中画（右下）、全屏、角落（右上）；文字可留空。

选项：
  --转写 路径       词级时间戳的转写 JSON、剪口播工程目录或素材资产目录；不写就找旁边的工程或自动转写
  --标题 标题       这份贴片的名字（默认用成片的文件名）；工作目录默认在 ~/.mmb/work/tiepian/<标题>/
  --工作目录 目录   指定工作目录（默认 ~/.mmb/work/tiepian/<标题>/）
  --清单 清单.json  贴片清单 JSON 文件（plan 必填）
  --模型 模型       自动转写用的模型：small（默认）或 medium
  --项目 项目编号   显式挂到哪个项目（例如 p001）；不写就按标题认领
"""


def _take_option(args: list[str], flag: str) -> str | None:
    """从参数里摘走 `flag 值`；没有这个选项返回 None，缺值报中文错。"""
    if flag not in args:
        return None
    index = args.index(flag)
    if index + 1 >= len(args):
        raise TiepianError(f"{flag} 后面要跟一个值。")
    value = args[index + 1]
    del args[index : index + 2]
    return value


def _positional(args: list[str], command: str, what: str) -> str:
    if len(args) != 1:
        raise TiepianError(f"{command} 后面要跟一个{what}，例如：{command} <{what}>。")
    return args[0]


def run(home: Path, argv: Sequence[str]) -> int:
    """贴片的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    args = list(argv)
    try:
        if not args or args[0] in ("status",):
            said = status(home)
        elif args[0] in ("-h", "--help"):
            print(USAGE)
            return 0
        else:
            command, rest = args[0], args[1:]
            if command == "search":
                query = " ".join(arg for arg in rest if arg.strip())
                said = search_text(home, query)
            elif command == "lines":
                transcript = _take_option(rest, "--转写")
                title = _take_option(rest, "--标题")
                workdir = _take_option(rest, "--工作目录")
                model = _take_option(rest, "--模型") or zhuanxie.DEFAULT_MODEL
                video = _positional(rest, "lines", "成片")
                said = lines(
                    home,
                    video,
                    transcript=transcript,
                    title=title,
                    workdir=workdir,
                    model=model,
                )
            elif command == "plan":
                transcript = _take_option(rest, "--转写")
                title = _take_option(rest, "--标题")
                workdir = _take_option(rest, "--工作目录")
                model = _take_option(rest, "--模型") or zhuanxie.DEFAULT_MODEL
                listing = _take_option(rest, "--清单")
                if not listing:
                    raise TiepianError("plan 要带上 --清单 <清单.json>：先写好贴片清单 JSON。")
                video = _positional(rest, "plan", "成片")
                said = plan(
                    home,
                    video,
                    listing,
                    transcript=transcript,
                    title=title,
                    workdir=workdir,
                    model=model,
                )
            elif command == "confirm":
                target = _positional(rest, "confirm", "工作目录或标题")
                said = confirm(home, target)
            elif command == "render":
                project = _take_option(rest, "--项目") or ""
                target = _positional(rest, "render", "工作目录或标题")
                said = render(home, target, project=project)
            else:
                print(f"问题：不认识「{command}」。\n\n{USAGE}")
                return 1
    except TiepianError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, sucai.SucaiError, OSError) as error:
        print(f"问题：读写大脑、素材库或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：贴片出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """python3 -m mmb.tiepian 的入口（测试/维护用；会员走 skill 的启动脚本）。"""
    return run(Path.home(), sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    raise SystemExit(main())
