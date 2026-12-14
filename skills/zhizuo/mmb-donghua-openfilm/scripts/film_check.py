#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）的工程检查器：渲染之前，不靠浏览器，把 OpenFilm 工程核一遍。

对着 OpenFilm 的规范与交接文档踩过的坑，量这些（「必须改」清零才能渲染）：
  - film.html 的舞台尺寸写了、片段都在轨道里、没有空轨、id 不重复
  - 场景轨从 0 秒起首尾相接（留缝就是黑一帧，片头没画面就是黑场）
  - 同一条轨上片段不重叠；声音不比画面长（片尾会黑）
  - 片段引用的文件都在；#t= 的出点不超过素材（或页面）的时长
  - 片段的 style 只用它该用的（position / transform / margin 是规范里的错误）；淡入淡出不超过片段长度
  - 页面是 t 的纯函数：window.film 在、没有 CSS 动画 / 定时器 / 随机数 / 走墙钟、不带声音、不引外部资源
  - 页面脚本真跑一遍（要 Node.js，--no-smoke 跳过）：静态查不出的脚本错——引用了数据里没有的键、调了不存在的
    方法、frame(t) 抛异常、页面自己起了播放循环——在这里就报出来，不用等看帧
  - 字幕轨：时间是影片的秒、不重叠、不落到片尾之外、单行不超上限
  - 真人小窗不出声
--selftest：给每个检查器喂一个坏样例，确认它真的会变红——检查工具的「通过」要先证伪才可信。
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import board_check  # noqa: E402
import kit  # noqa: E402

# 页面冒烟脚本（随包）：不开浏览器，在最小的 DOM 桩里把一页的脚本真跑一遍。
PAGE_SMOKE = SCRIPT_DIR / "page_smoke.mjs"
VOID_TAGS = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})

CLIP_TAGS = frozenset({"iframe", "video", "audio", "img"})
# 片段的 style 里规范不许出现的：位置只由 left / top / width / height / rotate 决定，动只由 animation。
STYLE_BANNED = ("position", "transform", "margin", "inset", "transition")
# 页面里不许出现的：画面只能是 t 的函数（自播放那一块除外，见 SELFPLAY）。
PAGE_BANNED = (
    "@keyframes",
    "animation:",
    "transition:",
    "setTimeout",
    "setInterval",
    "requestAnimationFrame",
    "Math.random",
    "performance.now",
    "Date.now",
    "new Date",
    "<video",
    "<audio",
    "autoplay",
)
SELFPLAY = re.compile(r"/\* selfplay:start \*/.*?/\* selfplay:end \*/", re.S)
TIME_FRAG = re.compile(r"#t=([\d.]+)?(?:,([\d.]+))?")
VIEWPORT = re.compile(r"width\s*=\s*(\d+)\s*,\s*height\s*=\s*(\d+)", re.I)
KEYFRAMES = re.compile(r"@keyframes\s+([\w-]+)")
ANIMATION = re.compile(r"(?:^|;)\s*animation\s*:\s*([\w-]+)")
OVERRIDES_FADE = re.compile(r'"fade"\s*:\s*\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]')
PAGE_DURATION = re.compile(r"duration\s*:\s*([\d.]+)")
CUE_TIME = re.compile(r"^(\d{2,}):(\d{2}):(\d{2})\.(\d{3})\s+-->\s+(\d{2,}):(\d{2}):(\d{2})\.(\d{3})(?:\s.*)?$")
# 组装器生成的页面把这一页的数据写成一行 `var D = {…};`，脚本按 D.键 取。键名对不上，浏览器里才是 undefined——
# 静态语法查不出来，只有真跑才暴露；所以在这里把「脚本引用的键」和「数据里真有的键」对一遍。
PAGE_DATA = re.compile(r"var D = (\{[^\n]*\});", re.M)
DATA_KEY = re.compile(r"\bD\.([A-Za-z_]\w*)")


@dataclass
class Clip:
    tag: str  # iframe / video / audio / img / track
    attrs: dict[str, str | None]
    line: int  # 在 film.html 的第几行（报错时指给人看）

    @property
    def name(self) -> str:
        return str(self.attrs.get("id") or self.attrs.get("src") or self.tag)


@dataclass
class Film:
    width: int = 0
    height: int = 0
    tracks: list[list[Clip]] = field(default_factory=list)
    keyframes: set[str] = field(default_factory=set)
    parse_problems: list[str] = field(default_factory=list)


class _FilmParser(HTMLParser):
    """把 film.html 读成轨道与片段。只认它该有的结构，别的记成解析问题。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.film = Film()
        self._track: list[Clip] | None = None
        self._nested = 0
        self._in_style = False
        self._css: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        where = f"film.html 第 {self.getpos()[0]} 行"
        data = {name: value for name, value in attrs}
        if tag == "meta" and str(data.get("name") or "").lower() == "viewport":
            found = VIEWPORT.search(str(data.get("content") or ""))
            if found:
                self.film.width, self.film.height = int(found.group(1)), int(found.group(2))
        elif tag == "style":
            self._in_style = True
        elif tag == "section":
            if self._track is None:
                self._track = []
                self.film.tracks.append(self._track)
            else:
                self._nested += 1
                self.film.parse_problems.append(f"{where}：轨道（<section>）里又套了一层 <section>——每条轨道都是 body 的直接子元素。")
        elif tag == "track":
            if self._track is None:
                self.film.parse_problems.append(f"{where}：字幕轨（<track>）要放在一条 <section> 里。")
            elif str(data.get("kind") or "") in ("captions", "subtitles"):
                self._track.append(Clip("track", data, self.getpos()[0]))
        elif tag in CLIP_TAGS:
            if self._track is None:
                self.film.parse_problems.append(f"{where}：<{tag}> 片段不在任何 <section> 轨道里。")
            else:
                self._track.append(Clip(tag, data, self.getpos()[0]))

    def handle_endtag(self, tag: str) -> None:
        if tag == "style":
            self._in_style = False
            self.film.keyframes.update(KEYFRAMES.findall("".join(self._css)))
            self._css = []
        elif tag == "section":
            if self._nested:
                self._nested -= 1
            else:
                self._track = None

    def handle_data(self, data: str) -> None:
        if self._in_style:
            self._css.append(data)


def read_film(text: str) -> Film:
    parser = _FilmParser()
    parser.feed(text)
    parser.close()
    return parser.film


def parse_style(style: str | None) -> dict[str, str]:
    """片段 style 里的「属性: 值」（属性名小写）。"""
    out: dict[str, str] = {}
    for part in (style or "").split(";"):
        if ":" in part:
            name, value = part.split(":", 1)
            out[name.strip().lower()] = value.strip()
    return out


def clip_at(clip: Clip) -> float:
    try:
        return float(str(clip.attrs.get("at") or "0"))
    except ValueError:
        return 0.0


def source_of(root: Path, clip: Clip) -> Path | None:
    """片段引用的文件（去掉 #t= 之后），相对 film.html。"""
    raw = str(clip.attrs.get("src") or "").split("#", 1)[0]
    return (root / raw) if raw else None


def page_duration(page: str) -> float | None:
    found = PAGE_DURATION.search(page)
    return float(found.group(1)) if found else None


def clip_length(clip: Clip, root: Path) -> float:
    """片段在影片上有多长；读不出来是 -1。页面没写 #t= 时按它自己声明的 duration。"""
    found = TIME_FRAG.search(str(clip.attrs.get("src") or ""))
    start = float(found.group(1)) if found and found.group(1) else 0.0
    end = float(found.group(2)) if found and found.group(2) else -1.0
    if end < 0 and clip.tag == "iframe":
        source = source_of(root, clip)
        if source is not None and source.is_file():
            end = page_duration(source.read_text(encoding="utf-8", errors="replace")) or -1.0
    if end < 0:
        return -1.0
    try:
        speed = float(str(clip.attrs.get("speed") or "1"))
    except ValueError:
        speed = 1.0
    return (end - start) / speed if speed > 0 else -1.0


# ---------------------------------------------------------------- 各项检查


def check_frame(film: Film) -> list[str]:
    if film.width <= 0 or film.height <= 0:
        return ['film.html 没写舞台尺寸：补上 <meta name="viewport" content="宽, 高">，不写会按 1920×1080 渲染。']
    return []


def check_structure(film: Film) -> list[str]:
    out = list(film.parse_problems)
    for index, track in enumerate(film.tracks, 1):
        if not track:
            out.append(f"第 {index} 条轨是空的——时间线上会留一条空轨，删掉这个 <section>。")
    seen: dict[str, int] = {}
    for track in film.tracks:
        for clip in track:
            name = clip.attrs.get("id")
            if not name:
                continue
            if name in seen:
                out.append(f"film.html 第 {clip.line} 行：id「{name}」重复了（第一次出现在第 {seen[name]} 行）——全片的 id 不能重名。")
            seen.setdefault(name, clip.line)
    return out


def check_files(film: Film, root: Path) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            source = source_of(root, clip)
            if source is None or not source.is_file():
                out.append(f"film.html 第 {clip.line} 行：片段引用的文件不在工程里：{clip.attrs.get('src')}")
    return out


def check_times(film: Film, root: Path) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            where = f"film.html 第 {clip.line} 行"
            found = TIME_FRAG.search(str(clip.attrs.get("src") or ""))
            start = float(found.group(1)) if found and found.group(1) else 0.0
            end = float(found.group(2)) if found and found.group(2) else -1.0
            if clip_at(clip) < 0:
                out.append(f"{where}：片段的 at 不能是负数。")
            if 0 <= end <= start:
                out.append(f"{where}：#t= 的出点 {end}s 必须晚于入点 {start}s（写的是素材自己的秒，不是「入点 + 时长」）。")
            source = source_of(root, clip)
            if clip.tag == "iframe":
                length = page_duration(source.read_text(encoding="utf-8", errors="replace")) if source is not None and source.is_file() else None
                if end < 0 and length is None:
                    out.append(f"{where}：这一页没写 duration，片段就得写 #t=0,长度——不然不知道它停多久。")
                if end >= 0 and length is not None and end > length + 0.001:
                    out.append(f"{where}：片段取到页面的 {end}s，可这一页只有 {length}s——页面会停在最后一帧。")
            elif clip.tag == "img" and end < 0:
                out.append(f"{where}：图片片段必须写 #t=0,长度——图片自己没有时长。")
            elif source is not None and source.is_file() and clip.tag in ("audio", "video"):
                length = board_check.media_duration(source)
                if length is not None and end > length + 0.02:
                    out.append(f"{where}：#t= 的出点 {end}s 超过了素材的长度（{length:.2f}s）。")
    return out


def check_tracks(film: Film, root: Path) -> tuple[list[str], float]:
    """同轨不重叠；场景轨从 0 起首尾相接；声音不比画面长。返回（问题、片长）。"""
    out: list[str] = []
    for index, track in enumerate(film.tracks, 1):
        spans = sorted(((clip_at(clip), clip_at(clip) + clip_length(clip, root), clip) for clip in track), key=lambda item: item[0])
        for (_, end, clip), (next_at, _, next_clip) in zip(spans, spans[1:]):
            if end >= 0 and next_at < end - 0.001:
                out.append(
                    f"第 {index} 条轨：片段 {clip.name} 到 {end:.3f}s 才结束，{next_clip.name} 在 {next_at:.3f}s 就开始了"
                    "——同一条轨上的片段不能重叠，要叠放的画面放到另一条轨。"
                )
    scene_tracks = [track for track in film.tracks if any(clip.tag == "iframe" for clip in track)]
    if not scene_tracks:
        return out + ["找不到场景轨：没有一条轨上放着页面片段（<iframe>）——画面从哪来？"], 0.0
    scenes = sorted(((clip_at(clip), clip_at(clip) + clip_length(clip, root), clip) for clip in scene_tracks[0] if clip.tag == "iframe"), key=lambda item: item[0])
    unreadable = [clip for _, end, clip in scenes if end < 0]
    if unreadable:
        return out + [f"film.html 第 {unreadable[0].line} 行：场景片段读不出长度，没法核对接缝。"], 0.0
    if scenes[0][0] > 0.001:
        out.append(f"场景轨从 {scenes[0][0]:.3f}s 才开始：片头这 {scenes[0][0]:.3f}s 没有画面，是黑场。第一场要从 0 秒起。")
    for (_, end, _), (next_at, _, _) in zip(scenes, scenes[1:]):
        gap = next_at - end
        if gap > 0.001:
            out.append(f"场景轨在 {end:.3f}s–{next_at:.3f}s 之间有一条 {gap:.3f}s 的空隙——片段之间留空隙就是黑一帧，把下一场的 at 收到 {end:.3f}s。")
    picture_end = max(end for _, end, _ in scenes)
    sound_end = max(
        (clip_at(clip) + clip_length(clip, root) for track in film.tracks for clip in track if clip.tag in ("audio", "video")),
        default=0.0,
    )
    if sound_end > picture_end + 0.05:
        out.append(f"声音比画面长 {sound_end - picture_end:.3f}s（画面到 {picture_end:.3f}s，声音到 {sound_end:.3f}s）——片尾会是黑场，把最后一场延到声音结束处。")
    return out, max(picture_end, sound_end)


def check_clip_style(film: Film) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            where = f"film.html 第 {clip.line} 行"
            raw = str(clip.attrs.get("style") or "")
            for name in parse_style(raw):
                if name in STYLE_BANNED:
                    out.append(f"{where}：片段的 style 里写了 {name}——片段的位置只认 left / top / width / height，动只认 animation。")
            found = ANIMATION.search(raw)
            if found and found.group(1) not in film.keyframes:
                out.append(f"{where}：片段的 animation「{found.group(1)}」在 film.html 的 <style> 里没有对应的 @keyframes。")
    return out


def check_fades(film: Film, root: Path) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            span = clip_length(clip, root)
            for fade_in, fade_out in OVERRIDES_FADE.findall(str(clip.attrs.get("overrides") or "")):
                if float(fade_in) + float(fade_out) > span + 0.001:
                    out.append(
                        f"film.html 第 {clip.line} 行：淡入 {fade_in}s + 淡出 {fade_out}s 超过了片段长度（{span:.3f}s）。"
                    )
    return out


def check_pip_quiet(film: Film) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            if clip.tag == "video" and "pip" in str(clip.attrs.get("class") or "").split():
                # muted 是不带值的属性：在不在看键，不看值
                quiet = "muted" in clip.attrs or str(clip.attrs.get("volume") or "1") in ("0", "0.0")
                if not quiet:
                    out.append(f"film.html 第 {clip.line} 行：真人小窗要静音（加 muted）——声音只从配音轨来，不然会和人声打架。")
    return out


def check_pages(film: Film, root: Path, smoke: bool = True) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            if clip.tag != "iframe":
                continue
            source = source_of(root, clip)
            if source is None or not source.is_file():
                continue
            name = source.name
            try:
                page = source.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                out.append(f"页面 {name} 不是 UTF-8 文本——中文会乱码。")
                continue
            where = f"页面 {name}"
            if "window.film" not in page or "frame" not in page:
                out.append(f"{where} 没有 window.film 的 frame(t)——OpenFilm 认不出它是一页影片。")
            body = SELFPLAY.sub("", page)
            for banned in PAGE_BANNED:
                if banned in body:
                    out.append(f"{where} 里出现了「{banned}」——画面只能是时间 t 的函数，动画都写进 frame(t)。")
            for outside in ("<link", "@import", 'src="http', "src='http"):
                if outside in page:
                    out.append(f"{where} 引用了外部资源（{outside}）——页面要自包含，渲染时不联网。")
            if not page.lstrip().lower().startswith("<!doctype html>"):
                out.append(f"{where} 的第一行不是 <!doctype html>。")
            text, media, empty_sections = visible_text(page)
            out.extend(kit.internal_text_problems([text]))
            if not text.strip() and not media:
                out.append(f"{where} 的 body 是空白的：没有文字，也没有图片/视频——第一帧就是空画面，开场没有主体。")
            if empty_sections:
                out.append(f"{where} 有 {empty_sections} 个空 <section>——空容器在时间线上就是一段空白，删掉或补上内容。")
            found = PAGE_DATA.search(page)
            if found:
                try:
                    keys = set(json.loads(found.group(1)))
                except json.JSONDecodeError:
                    keys = set()
                    out.append(f"{where} 的数据行不是合法的 JSON。")
                missing = sorted(set(DATA_KEY.findall(page)) - keys)
                if missing:
                    out.append(f"{where} 的脚本引用了数据里没有的键：{', '.join(missing)}——到浏览器里才是 undefined，看帧时整页报错。")
            if smoke:
                out.extend(smoke_page(page, name))
    return out


class _VisibleText(HTMLParser):
    """抽一页 body 里观众真会看到的文字，并看有没有图片/视频这类主体；顺带数空 <section>。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.media = False
        self.empty_sections = 0
        self._in_body = False
        self._skip = 0
        self._sections: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "body":
            self._in_body = True
            return
        if not self._in_body:
            return
        if tag in ("script", "style"):
            self._skip += 1
            return
        if tag == "section":
            self._sections.append(False)
        if tag in ("img", "video", "audio", "svg", "canvas"):
            self.media = True
            self._mark()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._in_body and tag.lower() in ("img", "video", "audio", "svg", "canvas"):
            self.media = True
            self._mark()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
            return
        if tag == "body":
            self._in_body = False
            return
        if tag == "section" and self._sections:
            if not self._sections.pop():
                self.empty_sections += 1

    def handle_data(self, data: str) -> None:
        if self._in_body and not self._skip and data.strip():
            self.text.append(data.strip())
            self._mark()

    def _mark(self) -> None:
        """这一段/这个主体在哪个 section 里：把外面每一层 section 都记成「有内容」。"""
        for index in range(len(self._sections)):
            self._sections[index] = True


def visible_text(page: str) -> tuple[str, bool, int]:
    """（观众能看到的文字、有没有图片/视频/图标、有几个空 section）。"""
    parser = _VisibleText()
    parser.feed(page)
    parser.close()
    return "\n".join(parser.text), parser.media, parser.empty_sections


class _PageParser(HTMLParser):
    """把一页读成「脚本源码 + body 的元素树」，交给 page_smoke.mjs 在 DOM 桩里真跑。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root: dict[str, Any] = {"tag": "body", "attrs": {}, "children": []}
        self.stack: list[dict[str, Any]] = []
        self.script: list[str] = []
        self._in_body = False
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "body":
            self._in_body = True
            self.stack = [self.root]
            return
        if not self._in_body:
            return
        if tag == "script":
            self._in_script = True
            return
        node = {"tag": tag, "attrs": {name: value or "" for name, value in attrs}, "children": []}
        self.stack[-1]["children"].append(node)
        if tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._in_body or tag == "script":
            return
        self.stack[-1]["children"].append({"tag": tag, "attrs": {name: value or "" for name, value in attrs}, "children": []})

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False
            return
        if tag == "body":
            self._in_body = False
            self.stack = []
            return
        if not self._in_body:
            return
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index]["tag"] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.script.append(data)
        elif self._in_body and self.stack and data:
            self.stack[-1]["children"].append(data)


def smoke_page(page: str, name: str) -> list[str]:
    """真跑一遍页面脚本（要 Node.js；没有就什么都不说，由 check_project 的建议项提醒）。"""
    node = shutil.which("node")
    if node is None:
        return []
    parser = _PageParser()
    parser.feed(page)
    parser.close()
    if not parser.script:
        return []  # 页面里没有脚本：不是组装器生成的，静态那几项已经管着
    payload = json.dumps({"script": "".join(parser.script), "tree": parser.root}, ensure_ascii=False)
    try:
        # 页面脚本里有中文：显式按 UTF-8 喂给 node，Windows 上才不会按本地代码页写坏。
        done = subprocess.run([node, str(PAGE_SMOKE)], input=payload.encode("utf-8"), capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        return [f"页面 {name} 的脚本冒烟没跑起来：{error}"]
    stdout = done.stdout.decode("utf-8", errors="replace")
    stderr = done.stderr.decode("utf-8", errors="replace")
    try:
        result = json.loads(stdout or "{}")
    except json.JSONDecodeError:
        return [f"页面 {name} 的脚本冒烟没给出结果：{(stderr or stdout).strip()[-200:]}"]
    if not result.get("ok"):
        return [f"页面 {name} 在浏览器语义下跑不起来：{result.get('error', '未知错误')}——这是静态检查看不出的脚本错，先修它再看帧。"]
    return []


def read_cues(text: str) -> tuple[list[tuple[float, float, str]], list[str]]:
    """字幕轨里的（开始、结束、文字）。只认时间行 + 下一行文字；STYLE、NOTE、空行原样跳过。"""
    cues: list[tuple[float, float, str]] = []
    problems: list[str] = []
    if not text.lstrip("﻿").startswith("WEBVTT"):
        problems.append("字幕文件的第一行必须是 WEBVTT。")
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        found = CUE_TIME.match(lines[index].strip())
        if found:
            values = [int(found.group(n)) for n in range(1, 9)]
            start = values[0] * 3600 + values[1] * 60 + values[2] + values[3] / 1000
            end = values[4] * 3600 + values[5] * 60 + values[6] + values[7] / 1000
            spoken = lines[index + 1].strip() if index + 1 < len(lines) else ""
            cues.append((start, end, spoken))
            index += 2
        else:
            index += 1
    return cues, problems


def caption_problems(cues: list[tuple[float, float, str]], total: float) -> list[str]:
    out = []
    previous: tuple[float, float] | None = None
    for nth, (start, end, text) in enumerate(cues, 1):
        if end <= start:
            out.append(f"字幕第 {nth} 条的结束必须晚于开始。")
        if previous is not None and start < previous[1] - 0.001:
            out.append(f"字幕第 {nth} 条与上一条重叠（上一条到 {previous[1]:.3f}s，这一条从 {start:.3f}s 起）。")
        if end > total + 0.001:
            out.append(f"字幕第 {nth} 条结束在 {end:.3f}s，落在片尾之外（片长 {total:.3f}s）。")
        if not text:
            out.append(f"字幕第 {nth} 条没有文字。")
        elif kit.display_width(text) > kit.CAPTION_MAX_COLUMNS:
            out.append(f"字幕第 {nth} 条「{text[:10]}…」占了 {kit.display_width(text)} 列，单行最多 {kit.CAPTION_MAX_COLUMNS} 列。")
        previous = (start, end)
    return out


def check_captions(film: Film, root: Path, total: float) -> list[str]:
    out = []
    for track in film.tracks:
        for clip in track:
            if clip.tag != "track":
                continue
            source = source_of(root, clip)
            if source is None or not source.is_file():
                continue  # 文件不在：check_files 已经报了
            try:
                text = source.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                out.append(f"字幕文件 {source.name} 不是 UTF-8 文本——中文会乱码。")
                continue
            cues, problems = read_cues(text)
            out.extend(problems)
            out.extend(caption_problems(cues, total))
    return out


def check_project(root: Path, smoke: bool = True) -> tuple[list[str], list[str]]:
    """渲染前检查一个工程目录。返回（必须改、建议改）。smoke：有 Node.js 时把每个页面的脚本真跑一遍。"""
    path = root / "film.html"
    if not path.is_file():
        return [f"{root} 里没有 film.html——这不是一个 OpenFilm 工程。"], []
    try:
        film = read_film(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return ["film.html 不是 UTF-8 文本——中文会乱码。"], []
    problems = check_frame(film)
    problems += check_structure(film)
    problems += check_files(film, root)
    problems += check_times(film, root)
    track_problems, total = check_tracks(film, root)
    problems += track_problems
    problems += check_clip_style(film)
    problems += check_fades(film, root)
    problems += check_pip_quiet(film)
    problems += check_pages(film, root, smoke)
    problems += check_captions(film, root, total)
    suggestions: list[str] = []
    if (film.width, film.height) not in kit.FRAME_SIZES:
        suggestions.append(f"舞台是 {film.width}×{film.height}：竖屏口播长片常用 1080×1920。")
    if smoke and shutil.which("node") is None:
        suggestions.append("本机没有 Node.js，页面脚本没法真跑一遍冒烟——装好 Node.js 再看帧，能少走弯路。")
    unique: list[str] = []
    for item in problems:
        if item not in unique:
            unique.append(item)
    return unique, suggestions


# ---------------------------------------------------------------- 自测：先证伪


@dataclass
class Bad:
    """一个坏样例：工程长这样时，检查器必须报出含 keyword 的问题。"""

    name: str
    body: str  # film.html 的 body
    keyword: str
    page: str | None = None  # 换掉 pages/s1.html
    captions: str | None = None
    sound: float | None = None  # 造一条这么长的 assets/vo/a.wav
    viewport: bool = True


def _track(*clips: str) -> str:
    """一条轨：同一条轨上的片段不能重叠、要叠放的画面得换轨——样例里要分清。"""
    return "<section>" + "".join(clips) + "</section>"


def _iframe(clip_id: str, at: str, length: str, page: str = "pages/s1.html", extra: str = "", style: str = "left: 0px; top: 0px; width: 1080px; height: 1920px") -> str:
    return f'<iframe id="{clip_id}" src="{page}#t=0,{length}" at="{at}" style="{style}{extra}"></iframe>'


def _sound(length: str = "2", at: str = "0", extra: str = "") -> str:
    return f'<audio id="a" src="assets/vo/a.wav#t=0,{length}" at="{at}"{extra}></audio>'


def _caption_track() -> str:
    return '<section><track kind="captions" src="captions/captions.vtt" srclang="zh"></section>'


def _two_scenes(second_at: str = "2") -> str:
    return _track(_iframe("s1", "0", "2"), _iframe("s2", second_at, "2"))


def _silent_wav(seconds: float) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * int(seconds * 8000))
    return buffer.getvalue()


PAGE = (
    '<!doctype html><html><head><meta charset="utf-8"><style>.a{opacity:var(--on)}</style></head>'
    '<body><div class="a">字</div><script>window.film = { duration: 2, frame(t) { return t; } };</script></body></html>'
)
VIEWPORT_TAG = '<meta name="viewport" content="width=1080, height=1920">'


def _film(body: str, viewport: bool = True) -> str:
    return f'<!doctype html><html><head><meta charset="utf-8">{VIEWPORT_TAG if viewport else ""}<style></style></head><body>{body}</body></html>'


def bad_cases() -> list[Bad]:
    return [
        Bad("舞台尺寸", _two_scenes(), "舞台尺寸", viewport=False),
        Bad("空轨", _two_scenes() + "<section></section>", "空的"),
        Bad("轨道嵌套", _two_scenes() + "<section><section></section></section>", "又套了一层"),
        Bad("片段不在轨道里", _two_scenes() + _iframe("x", "4", "2"), "不在任何"),
        Bad("id 重复", _track(_iframe("s1", "0", "2"), _iframe("s1", "2", "2")), "重复了"),
        Bad("文件不在", _two_scenes().replace('id="s2" src="pages/s1.html', 'id="s2" src="pages/nope.html'), "不在工程里"),
        Bad("出点超过素材", _two_scenes() + _track(_sound(length="9")), "超过了素材的长度", sound=2.0),
        Bad("图片没有长度", _two_scenes() + _track('<img id="i" src="assets/a.png" at="0">'), "图片片段必须写"),
        Bad("出点超过页面", _track(_iframe("s1", "0", "5")), "这一页只有"),
        Bad(
            "页面没有时长又没写长度",
            _track(_iframe("s1", "0", "").replace("#t=0,", "")),
            "就得写 #t=0,长度",
            page=PAGE.replace(" duration: 2,", ""),
        ),
        Bad("片头黑场", _track(_iframe("s1", "1", "2"), _iframe("s2", "3", "2")), "黑场"),
        Bad("场景空隙", _two_scenes("2.2"), "空隙"),
        Bad("同轨重叠", _track(_iframe("s1", "0", "2"), _iframe("s2", "1", "2")), "不能重叠"),
        Bad("声音比画面长", _two_scenes() + _track(_sound(length="9")), "声音比画面长", sound=10.0),
        Bad("片段样式", _track(_iframe("s1", "0", "2", extra="; transform: none"), _iframe("s2", "2", "2")), "transform"),
        Bad("动画没定义", _track(_iframe("s1", "0", "2", extra="; animation: nope 1s linear both"), _iframe("s2", "2", "2")), "没有对应的 @keyframes"),
        Bad("淡出超过长度", _two_scenes() + _track(_sound(extra=' overrides=\'[{"fade":[0,5]}]\'')), "超过了片段长度", sound=2.0),
        Bad(
            "真人小窗出声",
            _two_scenes() + _track('<video id="p" class="pip" src="assets/vo/a.wav#t=0,2" at="0" style="left: 8px; top: 8px; width: 8px; height: 8px"></video>'),
            "静音",
            sound=2.0,
        ),
        Bad("页面 CSS 动画", _two_scenes(), "@keyframes", page=PAGE.replace("</style>", "@keyframes x{to{opacity:0}}</style>")),
        Bad("页面定时器", _two_scenes(), "setTimeout", page=PAGE.replace("return t;", "setTimeout(function () {}, 1); return t;")),
        Bad("页面走墙钟", _two_scenes(), "performance.now", page=PAGE.replace("return t;", "return performance.now();")),
        Bad("页面没有 film", _two_scenes(), "window.film", page="<!doctype html><html><body>字</body></html>"),
        Bad("页面引外链", _two_scenes(), "外部资源", page=PAGE.replace("<head>", '<head><link rel="stylesheet" href="x.css">')),
        Bad("页面有内部字样", _two_scenes(), "内部字样", page=PAGE.replace("字", "SOURCE · v1.2")),
        Bad(
            "页面 body 空白",
            _two_scenes(),
            "空白的",
            page='<!doctype html><html><head><meta charset="utf-8"></head><body><script>window.film = { duration: 2, frame(t) { return t; } };</script></body></html>',
        ),
        Bad("页面有空 section", _two_scenes(), "空 <section>", page=PAGE.replace('<div class="a">字</div>', '<div class="a">字</div><section></section>')),
        Bad(
            "脚本引用了数据里没有的键",
            _two_scenes(),
            "数据里没有的键",
            page='<!doctype html><html><head><meta charset="utf-8"></head><body><script>var D = {"spots": []};\n'
            'window.film = { duration: 2, frame(t) { return D.counts.length; } };</script></body></html>',
        ),
        Bad("字幕重叠", _two_scenes() + _caption_track(), "重叠", captions="WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n甲\n\n00:00:01.000 --> 00:00:03.000\n乙\n"),
        Bad("字幕落片外", _two_scenes() + _caption_track(), "片尾之外", captions="WEBVTT\n\n00:00:00.000 --> 00:00:09.000\n甲\n"),
        Bad("字幕太长", _two_scenes() + _caption_track(), "单行最多", captions="WEBVTT\n\n00:00:00.000 --> 00:00:03.000\n" + "字" * 25 + "\n"),
        Bad("字幕不是 VTT", _two_scenes() + _caption_track(), "第一行必须是 WEBVTT", captions="1\n00:00:00.000 --> 00:00:01.000\n甲\n"),
        Bad("没有场景轨", _track(_sound()), "找不到场景轨", sound=2.0),
    ]


def runtime_cases() -> list[Bad]:
    """只有真跑才暴露的脚本错（要 Node.js 才查得了）。"""
    head = '<!doctype html><html><head><meta charset="utf-8"></head><body><script>'
    return [
        Bad("脚本引用不存在的键", _two_scenes(), "跑不起来", page=head + 'var D = {"spots": []};\nwindow.film = { duration: 2, frame(t) { return D.counts.length; } };</script></body></html>'),
        Bad("frame 里抛错", _two_scenes(), "frame(", page=head + 'window.film = { duration: 2, frame(t) { if (t > 1) { throw new Error("画到一半炸了"); } } };</script></body></html>'),
        Bad("页面自己起循环", _two_scenes(), "播放循环", page=head + 'window.film = { duration: 2, frame(t) { return t; } }; window.requestAnimationFrame(function () {});</script></body></html>'),
    ]


GOOD_VTT = "WEBVTT\n\nSTYLE\n::cue { color: #fff }\n\n00:00:00.300 --> 00:00:02.000 line:89% position:50% align:center size:86%\n甲<br>\n\n00:00:02.200 --> 00:00:03.900 line:89%\n乙\n"


def _pip(clip_id: str, at: str, length: str) -> str:
    """一个静音的真人小窗片段。"""
    return (
        f'<video id="{clip_id}" class="pip" src="assets/vo/b.wav#t=0,{length}" at="{at}" muted '
        'style="left: 8px; top: 8px; width: 80px; height: 80px"></video>'
    )


def good_case() -> Bad:
    """一个对的工程：检查器对它必须一声不吭——只会变红、见谁都红的检查器同样不可信。"""
    body = (
        _track(_iframe("s1", "0", "2"), _iframe("s2", "2", "4", page="pages/s2.html"))
        + _track(_pip("p1", "0", "1.5"), _pip("p2", "1.5", "1.5"))
        + _track(_sound(length="6"))
        + _caption_track()
    )
    return Bad("（好样例）", body, "", captions=GOOD_VTT, sound=6.0)


def selftest() -> int:
    """坏样例必须变红、好样例必须通过，两样都成立检查器才可信。有 Node.js 时连「脚本真跑」的冒烟一起自测。"""
    cases = bad_cases()
    if shutil.which("node"):
        cases += runtime_cases()

    def build(root: Path, case: Bad, page: str) -> None:
        (root / "pages").mkdir(parents=True)
        (root / "pages" / "s1.html").write_text(page, encoding="utf-8")
        if case.captions is not None:
            (root / "captions").mkdir()
            (root / "captions" / "captions.vtt").write_text(case.captions, encoding="utf-8")
        if case.sound is not None:
            (root / "assets" / "vo").mkdir(parents=True)
            (root / "assets" / "vo" / "a.wav").write_bytes(_silent_wav(case.sound))
            (root / "assets" / "vo" / "b.wav").write_bytes(_silent_wav(2.0))
        (root / "film.html").write_text(_film(case.body, case.viewport), encoding="utf-8")

    failed = 0
    with tempfile.TemporaryDirectory(prefix="mmb-openfilm-selftest-") as temp:
        for case in cases:
            root = Path(temp) / re.sub(r"\W+", "-", case.name)
            build(root, case, case.page or PAGE)
            problems, _ = check_project(root)
            if not any(case.keyword in item for item in problems):
                failed += 1
                print(f"  ✗ 「{case.name}」没报出含「{case.keyword}」的问题——检查器漏了。它报的是：{problems or '（什么都没报）'}")
        good = good_case()
        root = Path(temp) / "good"
        build(root, good, PAGE)
        (root / "pages" / "s2.html").write_text(PAGE.replace(" duration: 2,", " duration: 4,"), encoding="utf-8")
        problems, _ = check_project(root)
        if problems:
            failed += 1
            print(f"  ✗ 「{good.name}」是对的工程，检查器却报了：{problems}")
    if failed:
        print(f"自测没过：{failed} 项不对。")
        return 1
    print(f"自测：{len(cases)} 个坏样例全部变红、1 个好样例通过" + ("（含页面脚本真跑的冒烟）" if shutil.which("node") else "（本机没有 Node.js，没测脚本冒烟）") + "，检查器可信。")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：渲染前检查 OpenFilm 工程")
    ap.add_argument("project", nargs="?", help="工程目录（含 film.html）")
    ap.add_argument("--selftest", action="store_true", help="拿坏样例检验检查器自己")
    ap.add_argument("--no-smoke", action="store_true", help="跳过「把页面脚本真跑一遍」的冒烟（要 Node.js）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()
    if not args.project:
        ap.print_usage(sys.stderr)
        return 2
    must, suggest = check_project(Path(args.project).expanduser().resolve(), smoke=not args.no_smoke)
    if args.json:
        print(json.dumps({"ok": not must, "must_fix": must, "suggest": suggest}, ensure_ascii=False, indent=2))
        return 0 if not must else 1
    print(f"渲染前检查：{Path(args.project).expanduser().resolve()}")
    if must:
        print(f"【必须改】{len(must)} 条")
        for item in must:
            print(f"  - {item}")
    else:
        print("  通过：片段表、文件、页面、字幕都核过了，可以看帧。")
    if suggest:
        print("【建议改】")
        for item in suggest:
            print(f"  - {item}")
    return 0 if not must else 1


if __name__ == "__main__":
    raise SystemExit(main())
