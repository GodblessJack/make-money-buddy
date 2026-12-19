"""拆解：一条对标视频 → 转写、关键帧、结构拆解、钩子分析 → 大脑与报告。

拆解是「拿别人的视频当教材」：先由**下载**（`mmb-xiazai`）把公开分享链接变成会员本机的视频与统一元数据，
再由这个模块做确定性的部分——校验媒体、抽关键帧与联系单、转写（复用 `mmb/zhuanxie.py`）、
按转写算语速/长停顿/CTA 命中这类可核对的指标；结构拆解与钩子分析由 agent 看着联系单、读着转写来做，
规则写在 skill 的 `references/` 里。最后把结论写进大脑的对标档案（`brain/duibiao/` 的**对标账号**与
**对标视频**两页），主稿交给 `mmb-baogao` 渲染成工作台里的报告。

说明：

- 下载由 `mmb-xiazai` 负责，本模块处理拿到的本地视频与元数据。
- 原始视频只读；转写、关键帧、联系单这些过程文件放在会员家目录的 `~/.mmb/work/chaijie/`，
  不进大脑；随报告复制进交付物的是挑出来的帧，原图留在工作目录。
- 元数据落盘前经 `mmb.redact.py` 脱敏。
- 转写复用 `mmb/zhuanxie.py`，缺失模型时默认直接下载到本机缓存目录。

只用 Python 标准库（ffmpeg 是会员机器上的外部程序），提示全部是中文。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import atomic, baogao, brain, deliverable, platform_metrics, xiazai, zhuanxie
from .links import show
from .tools import RESTART, find_tool
from .usage import Parser

# 拆解 skill 的名字：工作目录、交付物分菜单都按它认。
SKILL = "mmb-chaijie"

# 工作日志里的「谁」。
LOG_ACTOR = "拆解"

# 过程文件放在会员家目录下的这里；不进大脑，也不进交付物。
WORK_IN_MMB = Path("work") / "chaijie"
WORK_ROOT = Path(".mmb") / WORK_IN_MMB

# 开头 3 秒是钩子分析固定的窗口。
OPENING_SECONDS = 3.0

# 关键帧：均匀抽 9 张拼联系单；场景切换最多留 18 张；缩略图宽度。
UNIFORM_FRAMES = 9
SCENE_THRESHOLD = 0.3
MAX_SCENE_FRAMES = 18
FRAME_WIDTH = 480
THUMB_WIDTH = 240

# 关键帧的三种来源；文件名、清单与报告都照这几个词认。
FRAME_OPENING = "开头"
FRAME_UNIFORM = "均匀"
FRAME_SCENE = "场景"

# 联系单每行放几张缩略图；总数要能被它整除。
CONTACT_COLUMNS = 3

# 词与词之间超过这么久，算一个长停顿。
PAUSE_SECONDS = 1.5

# 转写里出现这些词，算一次 CTA 命中（只作证据，判断仍由 agent 做）。
CTA_WORDS = (
    "关注",
    "点赞",
    "评论",
    "收藏",
    "转发",
    "分享",
    "私信",
    "主页",
    "链接",
    "下单",
    "购买",
    "报名",
    "加微信",
    "扫码",
    "评论区",
    "橱窗",
    "小黄车",
)

# 随报告进交付物目录的图片：一张最大 6 MB，超过就拒绝，别把交付物撑成几十兆。
MAX_IMAGE_SIZE = 6 * 1024 * 1024

# 文件名的安全字符：作者名可能带斜杠、冒号、空白，落到大脑页面上要换掉。
UNSAFE_NAME = re.compile(r"[\\/:*?\"<>|\s]+")

# ffmpeg 的 showinfo 行：pts_time:12.345。
PTS_TIME = re.compile(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)")


class ChaijieError(Exception):
    """这一趟拆解做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Frame:
    """一张关键帧：在工程目录里的相对路径、时间点、种类（开头 / 场景 / 均匀）。"""

    path: str
    time: float
    kind: str


@dataclass(frozen=True)
class Work:
    """一趟拆解工程：原视频、统一元数据、关键帧与联系单、可选的转写。"""

    directory: Path
    key: str
    video: Path
    metadata: Mapping[str, object]
    duration: float
    width: int
    height: int
    codec: str
    frames: tuple[Frame, ...]
    contact: str
    transcript: Path | None

    @property
    def platform(self) -> str:
        value = self.metadata.get("platform")
        return value if isinstance(value, str) else "other"

    @property
    def label(self) -> str:
        value = self.metadata.get("platform_label")
        return value if isinstance(value, str) else "其他平台"

    @property
    def content_id(self) -> str:
        value = self.metadata.get("content_id")
        return value if isinstance(value, str) else ""

    @property
    def author(self) -> str:
        value = self.metadata.get("author")
        return value if isinstance(value, str) else ""

    @property
    def title(self) -> str:
        value = self.metadata.get("title")
        if isinstance(value, str) and value.strip():
            return value.strip()
        return f"作品 {self.content_id}"

    @property
    def source_url(self) -> str:
        value = self.metadata.get("source_url")
        return value if isinstance(value, str) else ""


@dataclass(frozen=True)
class WordTime:
    """转写里的一个词：起、止、原文。"""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Line:
    """转写里的一句：起、止、原文，以及（可能有的）词级时间戳。"""

    start: float
    end: float
    text: str
    words: tuple[WordTime, ...]


@dataclass(frozen=True)
class Transcript:
    """一份固定形状的转写：一句一句，带时间戳。"""

    duration: float
    lines: tuple[Line, ...]

    def words(self) -> tuple[WordTime, ...]:
        found = [word for line in self.lines for word in line.words]
        return tuple(sorted(found, key=lambda word: (word.start, word.end)))


@dataclass(frozen=True)
class Pause:
    """一处长停顿：前一串词结束到后一串词开始之间。"""

    start: float
    end: float


@dataclass(frozen=True)
class CtaHit:
    """自动扫到的一处 CTA 词（只作证据）。"""

    word: str
    time: float
    quote: str


@dataclass(frozen=True)
class Metrics:
    """从转写与关键帧算出来的、可核对的指标。"""

    duration: float
    chars: int
    wpm: float
    opening_text: str
    opening_chars: int
    opening_wpm: float
    pauses: tuple[Pause, ...]
    cta_hits: tuple[CtaHit, ...]
    scene_count: int


@dataclass(frozen=True)
class HookDimension:
    """四维钩子的一维：名字、权重（分析判断，不是平台数据）、理由。"""

    name: str
    weight: int
    reason: str


@dataclass(frozen=True)
class Hook:
    """开头钩子的分析结论。"""

    kind: str
    opening: str
    analysis: str
    dimensions: tuple[HookDimension, ...]


@dataclass(frozen=True)
class Segment:
    """结构分段：时间区间、段落功能、关键动作、对应原句。"""

    start: float
    end: float
    function: str
    action: str
    quote: str

    @property
    def seconds(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(frozen=True)
class Cta:
    """CTA 的结论：在哪儿、原句是什么、起什么作用。"""

    position: str
    quote: str
    analysis: str


@dataclass(frozen=True)
class Structure:
    """结构拆解的结论。"""

    skeleton: str
    segments: tuple[Segment, ...]
    rhythm: str
    density: str
    cta: Cta


@dataclass(frozen=True)
class Keyframe:
    """agent 挑出来要进报告的一张关键帧。"""

    file: str
    caption: str
    path: Path


@dataclass(frozen=True)
class Account:
    """对标账号的当前结论；agent 没单独总结时从这条视频的结论里退而求其次。"""

    positioning: str
    mainline: str
    hooks: str
    structure: str
    rhythm_cta: str
    worth: str
    avoid: str


@dataclass(frozen=True)
class VideoFacts:
    """飞书对标视频表要的结构化信息；agent 没写的留空，存盘时缺的写「未获取」。"""

    published: str = ""
    plays: str = ""
    likes: str = ""
    collects: str = ""
    shares: str = ""
    comments: str = ""
    track: str = ""
    viewpoint: str = ""
    quotes: tuple[str, ...] = ()
    cases: tuple[str, ...] = ()
    famous: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    source_url: str = ""


@dataclass(frozen=True)
class Analysis:
    """agent 写的一份拆解结论（`分析模板.json` 填好之后的样子）。"""

    title: str
    author: str
    verdict: str
    hook: Hook
    structure: Structure
    replicable: tuple[str, ...]
    avoid: tuple[str, ...]
    boundary: str
    keyframes: tuple[Keyframe, ...]
    account: Account
    facts: VideoFacts


@dataclass(frozen=True)
class Saved:
    """一趟保存的结果：报告在哪、第几版，大脑里的两页在哪，以及成对 PDF（若本机生成）。"""

    report: Path
    title: str
    version: int
    serial: str
    video_page: Path | None
    account_page: Path | None
    pdf: Path | None = None
    work_pdf: Path | None = None
    pdf_notice: str = ""


# ---- 工程：校验媒体、抽关键帧、拼联系单、存工程文件 ----


def work_root(home: Path) -> Path:
    """拆解工程住的目录：~/.mmb/work/chaijie/。"""
    return home / WORK_ROOT


def project_path(directory: Path) -> Path:
    """一个工程的说明文件。"""
    return directory / "工程.json"


def prepare(
    home: Path,
    video: Path,
    *,
    link: str = "",
    metadata_file: Path | None = None,
    transcript_file: Path | None = None,
) -> Work:
    """校验本地视频、整理统一元数据、抽关键帧与联系单，建出一份拆解工程。

    `link` 是会员贴来的公开分享链接；`metadata_file` 是一份已经整理好的统一元数据；
    两者都没有时，凭本地文件本身建工程（平台记作「其他」，作品 ID 用文件路径的短指纹）。
    `transcript_file` 是一份已经有的转写 JSON（固定 fixture 或别处拿来的），复制进工程。
    """
    video = video.expanduser().resolve()
    if not video.is_file():
        raise ChaijieError(f"找不到视频文件：{show(video)}。先确认下载工具把它存到了哪里。")
    try:
        probe = xiazai.probe_file(video)
    except xiazai.XiazaiError as error:
        raise ChaijieError(str(error)) from error
    normalized = _metadata_for(video, probe, link, metadata_file)
    normalized = platform_metrics.enrich_metadata(normalized, home=home)
    media = normalized.get("media")
    if not isinstance(media, Mapping):
        raise ChaijieError("统一元数据里的 media 读不出来。重新整理一份元数据再试。")
    duration = _number(media.get("duration"), "media.duration")
    width = _whole(media.get("width"), "media.width")
    height = _whole(media.get("height"), "media.height")
    codec = _text_value(media.get("codec"), "media.codec")
    key = _text_value(normalized.get("video_key"), "video_key")
    directory = work_root(home) / key
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ChaijieError(f"拆解工程建不出来（{show(directory)}）：{error.strerror or error}。看看家目录是不是没有写入权限。") from error

    frames = extract_frames(video, directory, duration)
    contact = build_contact_sheet(directory, frames)

    transcript: Path | None = None
    if transcript_file is not None:
        transcript = _copy_transcript(transcript_file, directory)
    else:
        existing = directory / "转写.json"
        if existing.is_file():
            transcript = existing

    work = Work(
        directory=directory,
        key=key,
        video=video,
        metadata=normalized,
        duration=duration,
        width=width,
        height=height,
        codec=codec,
        frames=frames,
        contact=contact,
        transcript=transcript,
    )
    _write_project(work)
    _write_template(work)
    return work


def _metadata_for(
    video: Path, probe: xiazai.MediaProbe, link: str, metadata_file: Path | None
) -> dict[str, object]:
    """整理一份统一元数据：优先用给的那份，其次照分享链接建，都没有就凭本地文件建。"""
    media = _media_of(probe, video)
    if metadata_file is not None:
        raw = _read_json_object(metadata_file, "元数据文件")
        try:
            xiazai.check_media(probe)
        except xiazai.XiazaiError as error:
            raise ChaijieError(str(error)) from error
        data = dict(raw)
        data["media"] = media
        try:
            normalized = xiazai.normalize_metadata(data)
        except xiazai.XiazaiError as error:
            raise ChaijieError(str(error)) from error
        if link:
            target = _parse_link(link)
            if normalized.get("platform") != target.platform or normalized.get("content_id") != target.content_id:
                raise ChaijieError(
                    "元数据文件里的平台或作品 ID，跟分享链接里认出来的对不上。"
                    f"链接里是 {target.label} 作品 {target.content_id}；元数据文件里是 "
                    f"{normalized.get('platform')} 作品 {normalized.get('content_id')}。确认是不是同一份文件。"
                )
        return normalized

    if link:
        target = _parse_link(link)
        sidecar = None
        try:
            sidecar = xiazai.read_sidecar(video)
        except xiazai.XiazaiError as error:
            raise ChaijieError(str(error)) from error
        claimed = xiazai.sidecar_content_id(sidecar) if sidecar is not None else ""
        if claimed:
            probe = replace(probe, content_id=claimed)
        try:
            xiazai.check_media(probe, target.content_id)
            return xiazai.normalize_metadata(xiazai.metadata_for_probe(target, probe, video, sidecar))
        except xiazai.XiazaiError as error:
            raise ChaijieError(str(error)) from error

    try:
        xiazai.check_media(probe)
    except xiazai.XiazaiError as error:
        raise ChaijieError(str(error)) from error
    local_id = "local-" + hashlib.sha1(str(video).encode("utf-8")).hexdigest()[:12]
    local_data: dict[str, object] = {
        "platform": "other",
        "content_id": local_id,
        "author": "",
        "metrics": {},
        "media": media,
        "title": video.stem,
    }
    try:
        return xiazai.normalize_metadata(local_data)
    except xiazai.XiazaiError as error:
        raise ChaijieError(str(error)) from error


def _parse_link(link: str) -> xiazai.Target:
    try:
        return xiazai.parse_share(link)
    except xiazai.XiazaiError as error:
        raise ChaijieError(str(error)) from error


def _media_of(probe: xiazai.MediaProbe, video: Path) -> dict[str, object]:
    media: dict[str, object] = {
        "path": str(video),
        "duration": probe.duration,
        "width": probe.width,
        "height": probe.height,
        "codec": probe.codec,
        "size": probe.size,
        "has_audio": probe.has_audio,
    }
    if probe.container:
        media["container"] = probe.container
    return media


def extract_frames(video: Path, directory: Path, duration: float) -> tuple[Frame, ...]:
    """按场景切换抽帧 + 开头 3 帧 + 均匀采样；返回写好的一串关键帧。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise ChaijieError(
            f"本机没有 ffmpeg，抽不了关键帧。先装 ffmpeg（来源 https://ffmpeg.org/download.html）。{RESTART}；再运行一次刚才的命令。"
        )
    frames_dir = directory / "frames"
    try:
        if frames_dir.is_dir():
            shutil.rmtree(frames_dir)
        frames_dir.mkdir(parents=True)
    except OSError as error:
        raise ChaijieError(f"关键帧目录建不出来（{show(frames_dir)}）：{error.strerror or error}。") from error

    opening_times = _unique_times([0.0, min(1.0, max(0.0, duration - 0.1)), min(2.0, max(0.0, duration - 0.1))], duration)
    uniform_times = _unique_times(
        [duration * (index + 0.5) / UNIFORM_FRAMES for index in range(UNIFORM_FRAMES)], duration
    )
    scene_times = _unique_times(detect_scenes(video), duration)[:MAX_SCENE_FRAMES]

    found: list[Frame] = []
    for index, moment in enumerate(opening_times, start=1):
        name = f"{FRAME_OPENING}-{index:02d}.jpg"
        _grab_frame(ffmpeg, video, moment, frames_dir / name, FRAME_WIDTH)
        found.append(Frame(path=f"frames/{name}", time=moment, kind=FRAME_OPENING))
    for index, moment in enumerate(uniform_times, start=1):
        name = f"{FRAME_UNIFORM}-{index:02d}.jpg"
        _grab_frame(ffmpeg, video, moment, frames_dir / name, THUMB_WIDTH)
        found.append(Frame(path=f"frames/{name}", time=moment, kind=FRAME_UNIFORM))
    for index, moment in enumerate(scene_times, start=1):
        name = f"{FRAME_SCENE}-{index:02d}.jpg"
        _grab_frame(ffmpeg, video, moment, frames_dir / name, FRAME_WIDTH)
        found.append(Frame(path=f"frames/{name}", time=moment, kind=FRAME_SCENE))
    return tuple(found)


def _unique_times(times: Sequence[float], duration: float) -> list[float]:
    """时间点去重、按从小到大排，并且都落在 (0, 时长) 里。"""
    limit = max(duration - 0.05, 0.0)
    seen: set[int] = set()
    found: list[float] = []
    for raw in times:
        moment = round(min(max(raw, 0.0), limit), 2)
        tag = int(moment * 100)
        if tag in seen:
            continue
        seen.add(tag)
        found.append(moment)
    return sorted(found)


def _grab_frame(ffmpeg: str, video: Path, moment: float, target: Path, width: int) -> None:
    """在某个时间点抽一张 JPEG。`-ss` 放在输入前面，长视频也不用从头解码。"""
    done = _run_ffmpeg(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{moment:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:-2",
            "-q:v",
            "3",
            str(target),
        ],
        "抽关键帧",
    )
    del done
    if not target.is_file():
        raise ChaijieError(f"关键帧没抽出来：{show(target)}。看看视频是不是坏的，或者时间点超出了片长。")


def detect_scenes(video: Path) -> list[float]:
    """用 ffmpeg 的场景切换检测找出画面变化的时间点；没有变化就返回空列表。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise ChaijieError(
            f"本机没有 ffmpeg，做不了场景切换检测。先装 ffmpeg（来源 https://ffmpeg.org/download.html）。{RESTART}；再运行一次刚才的命令。"
        )
    done = _run_ffmpeg(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(video),
            "-vf",
            f"select='gt(scene,{SCENE_THRESHOLD})',showinfo",
            "-an",
            "-f",
            "null",
            "-",
        ],
        "场景切换检测",
    )
    return [float(value) for value in PTS_TIME.findall(done.stderr)]


def _run_ffmpeg(args: Sequence[str], what: str) -> subprocess.CompletedProcess[str]:
    try:
        done = subprocess.run(
            list(args),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ChaijieError(f"{what}没跑起来：{error}。确认 ffmpeg 装好了、文件没被别的程序占着。") from error
    if done.returncode != 0:
        tail = " ".join((done.stderr or "").split())[-240:]
        raise ChaijieError(f"{what}没做成（ffmpeg 说：{tail or '未知错误'}）。看看视频是不是坏的。")
    return done


def build_contact_sheet(directory: Path, frames: Sequence[Frame]) -> str:
    """把均匀采样的缩略图拼成一页联系单；给 agent 亲眼看，不是给会员的交付物。"""
    uniform = [frame for frame in frames if frame.kind == FRAME_UNIFORM]
    if not uniform:
        return ""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise ChaijieError(f"本机没有 ffmpeg，拼不了联系单。{RESTART}；再运行一次刚才的命令。")
    frames_dir = directory / "frames"
    target = directory / "联系单.jpg"
    done = _run_ffmpeg(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            "1",
            "-start_number",
            "1",
            "-i",
            str(frames_dir / f"{FRAME_UNIFORM}-%02d.jpg"),
            "-vf",
            f"tile={CONTACT_COLUMNS}x{UNIFORM_FRAMES // CONTACT_COLUMNS}:padding=4:margin=4",
            "-frames:v",
            "1",
            "-q:v",
            "4",
            str(target),
        ],
        "拼联系单",
    )
    del done
    if not target.is_file():
        raise ChaijieError(f"联系单没拼出来：{show(target)}。")
    return "联系单.jpg"


def _copy_transcript(source: Path, directory: Path) -> Path:
    """把一份已有的转写 JSON 复制进工程；先读一遍，确认形状对。"""
    source = source.expanduser().resolve()
    load_transcript(source)
    target = directory / "转写.json"
    try:
        atomic.copy(source, target)
    except OSError as error:
        raise ChaijieError(f"转写文件复制不进工程（{error.strerror or error}）。") from error
    return target


def _write_project(work: Work) -> None:
    """把工程的上下文写进 `工程.json`。"""
    transcript = work.transcript.name if work.transcript is not None and work.transcript.is_file() else None
    data: dict[str, object] = {
        "版本": 1,
        "目录键": work.key,
        "视频": str(work.video),
        "元数据": dict(work.metadata),
        "时长秒": work.duration,
        "宽": work.width,
        "高": work.height,
        "编码": work.codec,
        "关键帧": [{"文件": frame.path, "时间": frame.time, "类型": frame.kind} for frame in work.frames],
        "联系单": work.contact,
        "转写": transcript,
    }
    try:
        atomic.write(project_path(work.directory), (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError as error:
        raise ChaijieError(f"工程文件写不进去（{show(project_path(work.directory))}）：{error.strerror or error}。") from error


def enrich_work_metadata(
    home: Path,
    work: Work,
    *,
    chrome: str | None = None,
    best_effort: bool = True,
) -> Work:
    """补采公开互动与发布日期；有变化就同步回工程元数据。"""
    try:
        enriched = platform_metrics.enrich_metadata(
            work.metadata,
            home=home,
            chrome=chrome,
            best_effort=best_effort,
        )
    except platform_metrics.EnrichmentError as error:
        raise ChaijieError(f"公开数据补采没成功：《{work.title}》——{error}") from error
    if dict(enriched) == dict(work.metadata):
        return work
    updated = replace(work, metadata=enriched)
    _write_project(updated)
    return updated


def load_work(directory: Path) -> Work:
    """读回一个拆解工程；工程文件缺了、坏了都中文说清。"""
    directory = directory.expanduser().resolve()
    path = project_path(directory)
    data = _read_json_object(path, "拆解工程")
    key = _text_value(data.get("目录键"), "目录键")
    video = Path(_text_value(data.get("视频"), "视频")).expanduser()
    if not video.is_file():
        raise ChaijieError(f"工程里的原视频不见了：{show(video)}。把视频放回原处，或者重新运行 --prepare。")
    metadata = data.get("元数据")
    if not isinstance(metadata, Mapping):
        raise ChaijieError("工程文件里的元数据读不出来。重新运行 --prepare 建一份。")
    frames_raw = data.get("关键帧")
    if not isinstance(frames_raw, list):
        raise ChaijieError("工程文件里的关键帧读不出来。重新运行 --prepare 建一份。")
    frames: list[Frame] = []
    for item in frames_raw:
        if not isinstance(item, Mapping):
            raise ChaijieError("工程文件里的关键帧有一条看不懂。重新运行 --prepare。")
        relative = _text_value(item.get("文件"), "关键帧.文件")
        moment = _number(item.get("时间"), "关键帧.时间")
        kind = _text_value(item.get("类型"), "关键帧.类型")
        if not (directory / relative).is_file():
            raise ChaijieError(f"工程里的关键帧不见了：{show(directory / relative)}。重新运行 --prepare 抽一遍。")
        frames.append(Frame(path=relative, time=moment, kind=kind))
    transcript_value = data.get("转写")
    transcript: Path | None = None
    if isinstance(transcript_value, str) and transcript_value.strip():
        transcript = directory / transcript_value
        if not transcript.is_file():
            raise ChaijieError(f"工程里的转写不见了：{show(transcript)}。重新运行 --transcribe 或 --prepare。")
    return Work(
        directory=directory,
        key=key,
        video=video,
        metadata=metadata,
        duration=_number(data.get("时长秒"), "时长秒"),
        width=_whole(data.get("宽"), "宽"),
        height=_whole(data.get("高"), "高"),
        codec=_text_value(data.get("编码"), "编码"),
        frames=tuple(frames),
        contact=_text_value(data.get("联系单"), "联系单") if data.get("联系单") else "",
        transcript=transcript,
    )


def _write_template(work: Work) -> Path:
    """写一份分析模板（已有就不覆盖，免得把 agent 正在填的那份冲掉）。"""
    path = work.directory / "分析模板.json"
    if path.is_file():
        return path
    data: dict[str, object] = {
        "标题": work.title,
        "作者": work.author,
        "一句话结论": "",
        "钩子": {
            "类型": "",
            "开头": "",
            "分析": "",
            "四维": [
                {"维度": "口播钩", "权重": 0, "理由": ""},
                {"维度": "视觉钩", "权重": 0, "理由": ""},
                {"维度": "文字钩", "权重": 0, "理由": ""},
                {"维度": "剧情钩", "权重": 0, "理由": ""},
            ],
        },
        "结构": {
            "骨架": "",
            "分段": [{"起": 0.0, "止": round(work.duration, 2), "功能": "", "关键动作": "", "原句": ""}],
            "节奏": "",
            "信息密度": "",
            "CTA": {"位置": "", "原句": "", "分析": ""},
        },
        "可复刻": [],
        "不要照抄": [],
        "关键帧": [],
        "账号": {
            "定位": "",
            "内容主线": "",
            "钩子习惯": "",
            "结构习惯": "",
            "节奏与CTA": "",
            "值得学": "",
            "不要照抄": "",
        },
        "分析边界": "",
        "发布日期": "",
        "互动数据": {"播放量": "", "点赞": "", "收藏": "", "转发": "", "评论": ""},
        "赛道": "",
        "核心观点": "",
        "金句": [],
        "使用案例": [],
        "名人名言": [],
        "标签": [],
    }
    try:
        atomic.write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError as error:
        raise ChaijieError(f"分析模板写不进去（{show(path)}）：{error.strerror or error}。") from error
    return path


# ---- 转写 ----


def transcribe_work(home: Path, work: Work, model: str, allow_download: bool = True) -> Path:
    """用 faster-whisper 转写工程里的视频；缺失模型时默认直接下载到缓存目录。"""
    target = work.directory / "转写.json"
    try:
        zhuanxie.transcribe(work.video, target, model, [], allow_download, home)
    except zhuanxie.TranscribeError as error:
        raise ChaijieError(str(error)) from error
    load_transcript(target)
    _write_project(replace(work, transcript=target))
    return target


def load_transcript(path: Path) -> Transcript:
    """读一份转写 JSON；形状不对时中文说清是哪一句。"""
    data = _read_json_object(path, "转写文件")
    raw_lines = data.get("segments")
    if not isinstance(raw_lines, list) or not raw_lines:
        raise ChaijieError("转写文件里没有 segments（一句一句的转写）。重新转写一次。")
    lines: list[Line] = []
    for index, item in enumerate(raw_lines, start=1):
        if not isinstance(item, Mapping):
            raise ChaijieError(f"转写文件的第 {index} 句读不出来。重新转写一次。")
        start = _number(item.get("start"), f"第 {index} 句的 start")
        end = _number(item.get("end"), f"第 {index} 句的 end")
        text = _text_value(item.get("text"), f"第 {index} 句的 text")
        if end < start:
            raise ChaijieError(f"转写文件的第 {index} 句结束时间早于开始时间。重新转写一次。")
        words: list[WordTime] = []
        raw_words = item.get("words")
        if isinstance(raw_words, list):
            for word in raw_words:
                if not isinstance(word, Mapping):
                    continue
                word_start = _number(word.get("start"), f"第 {index} 句里的一个词")
                word_end = _number(word.get("end"), f"第 {index} 句里的一个词")
                if word_end < word_start:
                    raise ChaijieError(f"转写文件第 {index} 句里有一个词的结束时间早于开始时间。重新转写一次。")
                words.append(
                    WordTime(
                        start=word_start,
                        end=word_end,
                        text=_text_value(word.get("word"), f"第 {index} 句里的一个词"),
                    )
                )
        lines.append(Line(start=start, end=end, text=text, words=tuple(words)))
    lines.sort(key=lambda line: (line.start, line.end))
    duration = _number(data.get("duration", lines[-1].end), "转写文件的 duration")
    return Transcript(duration=duration, lines=tuple(lines))


def analyse(transcript: Transcript, duration: float, frames: Sequence[Frame]) -> Metrics:
    """从转写与关键帧算可核对的指标：语速、开头 3 秒、长停顿、CTA 命中、场景数。"""
    words = transcript.words()
    text = "".join(line.text for line in transcript.lines)
    chars = spoken_chars(text)
    minutes = duration / 60 if duration > 0 else 0.0
    opening_text = _opening_text(transcript)
    opening_chars = spoken_chars(opening_text)
    window = min(OPENING_SECONDS, duration)
    opening_wpm = opening_chars / (window / 60) if window > 0 else 0.0

    intervals: list[tuple[float, float]] = (
        [(word.start, word.end) for word in words] if words else [(line.start, line.end) for line in transcript.lines]
    )
    intervals.sort()
    pauses: list[Pause] = []
    previous_end = intervals[0][1] if intervals else 0.0
    for start, end in intervals[1:]:
        if start - previous_end >= PAUSE_SECONDS:
            pauses.append(Pause(start=previous_end, end=start))
        previous_end = max(previous_end, end)

    hits: list[CtaHit] = []
    seen: set[tuple[str, int]] = set()
    for line in transcript.lines:
        for word in CTA_WORDS:
            if word in line.text:
                tag = (word, int(line.start * 10))
                if tag in seen:
                    continue
                seen.add(tag)
                hits.append(CtaHit(word=word, time=line.start, quote=line.text.strip()))
    hits.sort(key=lambda hit: hit.time)
    return Metrics(
        duration=duration,
        chars=chars,
        wpm=chars / minutes if minutes > 0 else 0.0,
        opening_text=opening_text,
        opening_chars=opening_chars,
        opening_wpm=opening_wpm,
        pauses=tuple(pauses),
        cta_hits=tuple(hits),
        scene_count=sum(1 for frame in frames if frame.kind == FRAME_SCENE),
    )


def spoken_chars(text: str) -> int:
    """口播字数：只数汉字、字母与数字，标点和空白不算。"""
    return sum(1 for char in text if char.isalnum())


def _opening_text(transcript: Transcript) -> str:
    """开头 0–3 秒真正说出来的话：有词级时间戳就按词截，没有就按句子的时间比例截。"""
    words = transcript.words()
    if words:
        return "".join(word.text for word in words if word.start < OPENING_SECONDS).strip()
    pieces: list[str] = []
    for line in transcript.lines:
        if line.start >= OPENING_SECONDS:
            continue
        text = " ".join(line.text.split())
        if line.end <= OPENING_SECONDS or line.end <= line.start:
            pieces.append(text)
            continue
        share = (OPENING_SECONDS - line.start) / (line.end - line.start)
        cut = max(0, min(len(text), round(len(text) * share)))
        pieces.append(text[:cut])
    return "".join(pieces).strip()


def clock(seconds: float) -> str:
    """把秒写成 0:07 / 1:03 的样子。"""
    whole = max(0, int(round(seconds)))
    return f"{whole // 60}:{whole % 60:02d}"


# ---- 读 agent 写的拆解结论 ----


def load_analysis(path: Path, work: Work) -> Analysis:
    """读并校验一份拆解结论；不合格时中文说清是哪一项、该怎么补。"""
    data = _read_json_object(path, "拆解结论")
    title = _optional_text(data.get("标题")) or work.title
    if not title.strip():
        raise ChaijieError("拆解结论里要有标题：写这条视频的标题，或从下载元数据里补上。")
    author = _optional_text(data.get("作者")) or work.author
    if not author.strip():
        raise ChaijieError(
            "拆解结论里要有作者：对标账号页按「平台 + 作者」归并，作者认不出时先看一眼前面的画面或元数据，补上再保存。"
        )
    verdict = _required_text(data, "一句话结论", "拆解结论")

    hook_raw = _required_object(data, "钩子", "拆解结论")
    hook = Hook(
        kind=_required_text(hook_raw, "类型", "钩子"),
        opening=_optional_text(hook_raw.get("开头")),
        analysis=_required_text(hook_raw, "分析", "钩子"),
        dimensions=_dimensions(hook_raw.get("四维")),
    )

    structure_raw = _required_object(data, "结构", "拆解结论")
    segments = _segments(structure_raw.get("分段"), work.duration)
    cta_raw = _required_object(structure_raw, "CTA", "结构")
    structure = Structure(
        skeleton=_required_text(structure_raw, "骨架", "结构"),
        segments=segments,
        rhythm=_required_text(structure_raw, "节奏", "结构"),
        density=_required_text(structure_raw, "信息密度", "结构"),
        cta=Cta(
            position=_required_text(cta_raw, "位置", "结构.CTA"),
            quote=_optional_text(cta_raw.get("原句")),
            analysis=_required_text(cta_raw, "分析", "结构.CTA"),
        ),
    )

    replicable = _text_list(data.get("可复刻"), "可复刻")
    if not replicable:
        raise ChaijieError("拆解结论里的「可复刻」至少写一条：这条片子里哪一点你能学、怎么学。")
    avoid = _text_list(data.get("不要照抄"), "不要照抄")
    boundary = _required_text(data, "分析边界", "拆解结论")
    keyframes = _keyframes(data.get("关键帧"), work)
    account_raw = data.get("账号")
    account = _account(account_raw if isinstance(account_raw, Mapping) else {}, hook, structure, replicable, avoid)
    facts = _video_facts(data)
    return Analysis(
        title=title.strip(),
        author=author.strip(),
        verdict=verdict,
        hook=hook,
        structure=structure,
        replicable=replicable,
        avoid=avoid,
        boundary=boundary,
        keyframes=keyframes,
        account=account,
        facts=facts,
    )


def _dimensions(raw: object) -> tuple[HookDimension, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ChaijieError("钩子的「四维」要是一个数组；每一维写维度、权重、理由。")
    found: list[HookDimension] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise ChaijieError(f"钩子四维的第 {index} 条读不出来。")
        name = _required_text(item, "维度", f"钩子四维第 {index} 条")
        weight = _whole(item.get("权重", 0), f"钩子四维第 {index} 条的权重")
        if weight < 0 or weight > 100:
            raise ChaijieError(f"钩子四维第 {index} 条的权重要在 0–100 之间，现在是 {weight}。")
        found.append(HookDimension(name=name, weight=weight, reason=_optional_text(item.get("理由"))))
    return tuple(found)


def _segments(raw: object, duration: float) -> tuple[Segment, ...]:
    if not isinstance(raw, list) or not raw:
        raise ChaijieError("结构的「分段」至少写一段；每段写起、止、功能、关键动作、原句。")
    found: list[Segment] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise ChaijieError(f"结构分段的第 {index} 段读不出来。")
        start = _number(item.get("起"), f"第 {index} 段的起")
        end = _number(item.get("止"), f"第 {index} 段的止")
        if start < 0:
            raise ChaijieError(f"第 {index} 段的「起」不能是负数。")
        if start >= duration:
            raise ChaijieError(f"第 {index} 段从 {start} 秒开始，已经到片尾（{duration:.1f} 秒）了。")
        if end <= start:
            raise ChaijieError(f"第 {index} 段的「止」要晚于「起」（现在是 {start} 到 {end}）。")
        if end > duration + 1.0:
            raise ChaijieError(
                f"第 {index} 段写到 {end} 秒，超过了视频时长 {duration:.1f} 秒。按转写里的时间戳改一下。"
            )
        found.append(
            Segment(
                start=start,
                end=min(end, duration),
                function=_required_text(item, "功能", f"第 {index} 段"),
                action=_optional_text(item.get("关键动作")),
                quote=_optional_text(item.get("原句")),
            )
        )
    found.sort(key=lambda segment: segment.start)
    for before, after in zip(found, found[1:]):
        if after.start < before.end - 0.1:
            raise ChaijieError(
                f"结构分段有重叠：{clock(before.start)}–{clock(before.end)} 与 {clock(after.start)}–{clock(after.end)}。"
                "改成分开的时间段。"
            )
    return tuple(found)


def _keyframes(raw: object, work: Work) -> tuple[Keyframe, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ChaijieError("「关键帧」要是一个数组；每一项写文件、说明。")
    found: list[Keyframe] = []
    root = work.directory.resolve()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, Mapping):
            raise ChaijieError(f"关键帧的第 {index} 条读不出来。")
        name = _required_text(item, "文件", f"关键帧第 {index} 条")
        candidate = Path(name)
        if not candidate.is_absolute():
            candidate = work.directory / candidate
        if not candidate.is_file() and not name.startswith("frames/"):
            candidate = work.directory / "frames" / name
        candidate = candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as error:
            raise ChaijieError(f"关键帧「{name}」不在这个工程目录里。只引用工程里抽出来的帧。") from error
        if not candidate.is_file():
            raise ChaijieError(f"关键帧「{name}」找不到。看看 frames/ 里有没有这张，写对文件名。")
        if candidate.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            raise ChaijieError(f"关键帧「{name}」要是 JPEG 或 PNG。")
        if candidate.stat().st_size > MAX_IMAGE_SIZE:
            raise ChaijieError(f"关键帧「{name}」超过 6 MB，随报告进交付物太大了。换一张小一点的。")
        found.append(Keyframe(file=name, caption=_optional_text(item.get("说明")), path=candidate))
    return tuple(found)


def _account(
    raw: Mapping[str, object],
    hook: Hook,
    structure: Structure,
    replicable: tuple[str, ...],
    avoid: tuple[str, ...],
) -> Account:
    """读账号总结；没写的项从这条视频的结论里退一步补上，不编。"""
    return Account(
        positioning=_optional_text(raw.get("定位")),
        mainline=_optional_text(raw.get("内容主线")) or structure.skeleton,
        hooks=_optional_text(raw.get("钩子习惯")) or hook.kind,
        structure=_optional_text(raw.get("结构习惯")) or structure.skeleton,
        rhythm_cta=_optional_text(raw.get("节奏与CTA")) or f"{structure.rhythm}；CTA 在{structure.cta.position}",
        worth=_optional_text(raw.get("值得学")) or "；".join(replicable),
        avoid=_optional_text(raw.get("不要照抄")) or ("；".join(avoid) if avoid else "（还没总结）"),
    )


# 互动数据的键名：中英文都认；存盘时统一成这五个名字。
_METRIC_NAMES: dict[str, tuple[str, ...]] = {
    "plays": ("播放量", "播放", "播放数", "浏览量", "播放次数", "plays", "play", "play_count", "views", "view", "view_count"),
    "likes": ("点赞", "赞", "点赞数", "likes", "like", "like_count", "digg_count", "liked_count", "likedcount"),
    "collects": ("收藏", "收藏数", "collects", "collect", "collect_count", "favorite_count", "favorites", "collected_count"),
    "shares": ("转发", "转发数", "分享", "shares", "share", "share_count", "repost_count", "sharecount"),
    "comments": ("评论", "评论数", "comments", "comment", "comment_count", "commentcount"),
}


def _metric_normal_key(raw: object) -> str:
    return re.sub(r"[\s_\-]+", "", str(raw).strip().lower())


_METRIC_LOOKUP: dict[str, str] = {
    _metric_normal_key(name): canonical
    for canonical, aliases in _METRIC_NAMES.items()
    for name in aliases
}


def _metric_text(value: object) -> str:
    """把一个互动指标的原始值整理成文字；空、布尔、认不得的算没拿到。"""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return str(int(value)) if float(value).is_integer() else str(value)
    if isinstance(value, str):
        text = " ".join(value.split())
        if not text or text in ("未获取", "未知", "-", "—", "暂无"):
            return ""
        return text
    return ""


def _metric_map(raw: object) -> dict[str, str]:
    """从一份元数据或分析 JSON 里认出五个互动指标；键名中英文都认。"""
    if not isinstance(raw, Mapping):
        return {}
    found: dict[str, str] = {}
    for key, value in raw.items():
        canonical = _METRIC_LOOKUP.get(_metric_normal_key(key))
        if canonical is None:
            continue
        text = _metric_text(value)
        if text:
            found[canonical] = text
    return found


def _date_text(value: object) -> str:
    """发布日期整理成 2026-10-15；认不得的保留原文，空返回空。"""
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    if not text:
        return ""
    match = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    compact = re.match(r"^(\d{4})(\d{2})(\d{2})$", text)
    if compact:
        return f"{compact.group(1)}-{compact.group(2)}-{compact.group(3)}"
    return text


def _facts_list(value: object, where: str) -> tuple[str, ...]:
    """金句、案例、名言、标签这类列表：数组一行一条；也可以写一段概括。"""
    if value is None:
        return ()
    if isinstance(value, str):
        text = " ".join(value.split())
        return (text,) if text and text != "未获取" else ()
    return _text_list(value, where)


def _video_facts(data: Mapping[str, object]) -> VideoFacts:
    """从拆解分析 JSON 读结构化信息；没写的留空，存盘时缺的写「未获取」。"""
    metrics = _metric_map(data.get("互动数据"))
    for key, value in _metric_map(data).items():
        metrics.setdefault(key, value)
    return VideoFacts(
        published=_date_text(data.get("发布日期")),
        plays=metrics.get("plays", ""),
        likes=metrics.get("likes", ""),
        collects=metrics.get("collects", ""),
        shares=metrics.get("shares", ""),
        comments=metrics.get("comments", ""),
        track=_optional_text(data.get("赛道")),
        viewpoint=_optional_text(data.get("核心观点")),
        quotes=_facts_list(data.get("金句"), "金句"),
        cases=_facts_list(data.get("使用案例"), "使用案例"),
        famous=_facts_list(data.get("名人名言"), "名人名言"),
        tags=_facts_list(data.get("标签"), "标签"),
        source_url=_optional_text(data.get("原视频链接")),
    )


def _resolved_facts(work: Work, metrics: Metrics, analysis: Analysis) -> dict[str, str | Sequence[str]]:
    """存盘用的最终结构化信息：下载元数据优先，分析 JSON 补缺，还没拿到的一律写「未获取」。"""
    metadata_metrics = _metric_map(work.metadata.get("metrics"))
    analysis_metrics = {
        "plays": analysis.facts.plays,
        "likes": analysis.facts.likes,
        "collects": analysis.facts.collects,
        "shares": analysis.facts.shares,
        "comments": analysis.facts.comments,
    }
    chosen: dict[str, str] = {}
    for key in ("plays", "likes", "collects", "shares", "comments"):
        chosen[key] = metadata_metrics.get(key) or analysis_metrics.get(key) or "未获取"
    published = _date_text(work.metadata.get("published_at")) or analysis.facts.published or "未获取"
    source_url = work.source_url.strip() or analysis.facts.source_url or "未获取"
    opening = analysis.hook.opening or metrics.opening_text or "未获取"
    return {
        "source_url": source_url,
        "published": published,
        "plays": chosen["plays"],
        "likes": chosen["likes"],
        "collects": chosen["collects"],
        "shares": chosen["shares"],
        "comments": chosen["comments"],
        "track": analysis.facts.track or "未获取",
        "viewpoint": analysis.facts.viewpoint or "未获取",
        "opening": opening,
        "quotes": analysis.facts.quotes,
        "cases": analysis.facts.cases,
        "famous": analysis.facts.famous,
        "tags": analysis.facts.tags,
    }


def _fact_lines(facts: Mapping[str, object]) -> list[str]:
    def joined(key: str, separator: str) -> str:
        raw = facts.get(key)
        items = [str(item).strip() for item in raw if str(item).strip()] if isinstance(raw, tuple) else []
        return separator.join(items) if items else "未获取"

    return [
        f"原视频链接：{facts['source_url']}",
        f"发布日期：{facts['published']}",
        f"播放量：{facts['plays']}",
        f"点赞：{facts['likes']}",
        f"收藏：{facts['collects']}",
        f"转发：{facts['shares']}",
        f"评论：{facts['comments']}",
        f"赛道：{facts['track']}",
        f"核心观点：{facts['viewpoint']}",
        f"开头第一句话：{facts['opening']}",
        f"金句：{joined('quotes', '；')}",
        f"使用案例：{joined('cases', '；')}",
        f"名人名言：{joined('famous', '；')}",
        f"标签：{joined('tags', '、')}",
    ]


# ---- 报告主稿：Markdown，交给 mmb-baogao 渲染 ----


def report_markdown(work: Work, transcript: Transcript, metrics: Metrics, analysis: Analysis) -> tuple[str, dict[str, Path]]:
    """把工程、转写、指标与 agent 的结论拼成一份 Markdown 主稿，以及随页带进交付物的图片。

    图片在页面里用不带路径的文件名引用；`save` 把 files 交给 `mmb-baogao` 的 `write(…, files=…)`，
    由交付物写入时复制进同一个目录——报告仍然只依赖自己的目录，离线也能看。
    """
    lines: list[str] = [
        f"# 《{analysis.title}》内容拆解",
        "",
        "> [!IMPORTANT]",
        f"> **一句话结论：** {analysis.verdict}",
        "",
        "## 视频与数据快照",
        "",
        "<!-- report:metrics -->",
        "| 指标 | 数值 | 说明 |",
        "| --- | --- | --- |",
        f"| 平台 | {_cell(work.label)} | {_cell(work.platform)} |",
        f"| 作者 | {_cell(analysis.author)} | 对标账号页按它归并 |",
        f"| 时长 | {work.duration:.1f} 秒 | {work.width}×{work.height}，编码 {_cell(work.codec)} |",
        f"| 公开互动 | {_cell(_metrics_text(work.metadata))} | 没有拿到就如实写，不估算播放量 |",
        f"| 开头钩子 | {_cell(analysis.hook.kind)} | 开头 3 秒的判断见下一节 |",
        f"| 结构骨架 | {_cell(analysis.structure.skeleton)} | 分段见「结构拆解」 |",
        f"| 全片语速 | {metrics.wpm:.0f} 字/分钟 | 按转写字数算，不含标点 |",
        f"| 场景切换 | {metrics.scene_count} 处 | 联系单在「关键帧」一节 |",
        "",
        "## 开头 3 秒钩子",
        "",
        f"**钩子类型：** {analysis.hook.kind or '（没有写）'}",
        "",
        f"**开头 0–3 秒原话：** {_optional_text(analysis.hook.opening or metrics.opening_text or '（转写里没有识别到开头口播）')}",
        "",
        analysis.hook.analysis,
        "",
    ]
    if analysis.hook.dimensions:
        lines += [
            "<!-- report:table hook-weights -->",
            "| 维度 | 权重 | 判断依据 |",
            "| --- | ---: | --- |",
        ]
        for dimension in analysis.hook.dimensions:
            lines.append(f"| {_cell(dimension.name)} | {dimension.weight} | {_cell(dimension.reason)} |")
        lines.append("")
        if any(dimension.weight > 0 for dimension in analysis.hook.dimensions):
            chart = {
                "type": "bar",
                "title": "四维钩子权重（分析判断，非平台数据）",
                "table": "hook-weights",
                "label": "维度",
                "values": ["权重"],
            }
            lines += ["```report-chart", json.dumps(chart, ensure_ascii=False), "```", ""]

    lines += ["## 关键帧", ""]
    frame_lines, files = _frame_images(work, analysis)
    lines += frame_lines
    if not analysis.keyframes:
        lines += ["（报告里的开场帧与联系单由脚本自动抽；agent 另外挑的关键帧可以在拆解结论的「关键帧」里补。）", ""]

    lines += ["## 结构拆解", "", analysis.structure.skeleton, ""]
    lines += [
        "<!-- report:table beats -->",
        "| 时间 | 段落功能 | 关键动作 | 对应原句 |",
        "| --- | --- | --- | --- |",
    ]
    for segment in analysis.structure.segments:
        lines.append(
            f"| {clock(segment.start)}–{clock(segment.end)} | {_cell(segment.function)} | "
            f"{_cell(segment.action)} | {_cell(segment.quote)} |"
        )
    lines += ["", "各段时长（秒）：", "", "<!-- report:table beat-lengths -->", "| 段落 | 时长（秒） |", "| --- | ---: |"]
    for segment in analysis.structure.segments:
        lines.append(f"| {_cell(segment.function)} | {segment.seconds:.1f} |")
    lines.append("")
    if analysis.structure.segments:
        chart = {
            "type": "bar",
            "title": "各段落时长（按转写时间戳划分）",
            "table": "beat-lengths",
            "label": "段落",
            "values": ["时长（秒）"],
            "unit": "秒",
        }
        lines += ["```report-chart", json.dumps(chart, ensure_ascii=False), "```", ""]

    lines += [
        "## 节奏与信息密度",
        "",
        analysis.structure.rhythm,
        "",
        analysis.structure.density,
        "",
        "<!-- report:table rhythm -->",
        "| 项 | 数值 | 说明 |",
        "| --- | --- | --- |",
        f"| 全片字数 | {metrics.chars} 字 | 按转写算，不含标点 |",
        f"| 全片语速 | {metrics.wpm:.0f} 字/分钟 | 时长 {metrics.duration:.1f} 秒 |",
        f"| 开头 3 秒字数 | {metrics.opening_chars} 字 | 开头语速 {metrics.opening_wpm:.0f} 字/分钟 |",
        f"| 长停顿（≥{PAUSE_SECONDS:.1f} 秒） | {len(metrics.pauses)} 处 | 只数转写里能对上时间戳的 |",
        f"| 场景切换 | {metrics.scene_count} 处 | 画面变化点，不是剪辑点总数 |",
        "",
        "## CTA",
        "",
        f"**位置：** {analysis.structure.cta.position}",
        "",
    ]
    if analysis.structure.cta.quote:
        lines += [f"**原句：** {_optional_text(analysis.structure.cta.quote)}", ""]
    lines += [analysis.structure.cta.analysis, ""]
    lines += _cta_evidence(metrics)

    lines += ["## 可复刻", ""]
    lines += [f"- {item}" for item in analysis.replicable]
    lines.append("")
    lines += ["## 不要照抄", ""]
    lines += [f"- {item}" for item in analysis.avoid] if analysis.avoid else ["- （没有特别要避开的；身份、数据与观点仍要换成自己的。）"]
    lines += ["", "## 完整转写", ""]
    lines.append("按转写时间戳合并成段；标点与听错的地方以画面字幕为准，可以回去核对。")
    lines.append("")
    lines += [f"> **[ {clock(start)} ]** {text}" for start, text in paragraphs(transcript)]
    lines += ["", "## 证据与分析边界", ""]
    opening_count = sum(1 for frame in work.frames if frame.kind == FRAME_OPENING)
    uniform_count = sum(1 for frame in work.frames if frame.kind == FRAME_UNIFORM)
    lines += [
        f"- 原视频：{show(work.video)}（只读，没有复制进交付物）",
        f"- 工程与转写：{show(work.directory)}",
        f"- 关键帧：{show(work.directory / 'frames')}（开头 {opening_count} 张、均匀 {uniform_count} 张、场景 {metrics.scene_count} 张）",
        f"- 联系单：{show(work.directory / work.contact) if work.contact else '（没有）'}",
        f"- 分析边界：{analysis.boundary}",
        "",
    ]
    return "\n".join(lines), files


def _frame_images(work: Work, analysis: Analysis) -> tuple[list[str], dict[str, Path]]:
    """报告里的关键帧：开头 3 张 + agent 挑的 + 联系单；随页复制进交付物目录，用文件名引用。"""
    lines: list[str] = []
    files: dict[str, Path] = {}
    opening = [frame for frame in work.frames if frame.kind == FRAME_OPENING]
    for index, frame in enumerate(opening, start=1):
        path = work.directory / frame.path
        if not path.is_file():
            continue
        name = f"开场-{index:02d}{path.suffix.lower() or '.jpg'}"
        files[name] = path
        lines += [f"![开场 {frame.time:.1f} 秒]({name})", ""]
    for index, keyframe in enumerate(analysis.keyframes, start=1):
        name = f"关键帧-{index:02d}{keyframe.path.suffix.lower() or '.jpg'}"
        files[name] = keyframe.path
        lines += [f"![{_alt(keyframe.caption or f'关键帧 {index}')}]({name})", ""]
    if work.contact:
        contact = work.directory / work.contact
        if contact.is_file():
            name = f"联系单{contact.suffix.lower() or '.jpg'}"
            files[name] = contact
            lines += [f"![全片联系单]({name})", ""]
    return lines, files


def _cta_evidence(metrics: Metrics) -> list[str]:
    if not metrics.cta_hits:
        return ["转写里没有扫到常见的 CTA 词；CTA 位置与作用以上面的判断为准。", ""]
    lines = [
        "自动扫到的 CTA 词（只作证据，判断以上面的分析为准）：",
        "",
        "| 时间 | 说法 | 原句 |",
        "| --- | --- | --- |",
    ]
    for hit in metrics.cta_hits:
        lines.append(f"| {clock(hit.time)} | {_cell(hit.word)} | {_cell(hit.quote)} |")
    lines.append("")
    return lines


def _metrics_text(metadata: Mapping[str, object]) -> str:
    raw = metadata.get("metrics")
    if not isinstance(raw, Mapping) or not raw:
        return "未获取"
    parts: list[str] = []
    for key, value in raw.items():
        parts.append(f"{key} {value}")
    return "、".join(parts)


def paragraphs(transcript: Transcript, max_chars: int = 220) -> list[tuple[float, str]]:
    """把转写合并成适合阅读的段落：遇到长停顿或段落太长就换一段。"""
    found: list[tuple[float, str]] = []
    start = 0.0
    pieces: list[str] = []
    chars = 0
    previous_end = 0.0
    for line in transcript.lines:
        text = " ".join(line.text.split())
        if not text:
            continue
        if pieces and (line.start - previous_end >= 1.2 or chars + len(text) > max_chars):
            found.append((start, "".join(pieces)))
            pieces = []
            chars = 0
        if not pieces:
            start = line.start
        pieces.append(text)
        chars += len(text)
        previous_end = line.end
    if pieces:
        found.append((start, "".join(pieces)))
    return found


# ---- 杂志风拆解模板（report-template-v1 + render_editorial_report.py）----


def _editorial_skill_root() -> Path:
    return Path(__file__).resolve().parent.parent / "skills" / "chaijie" / "mmb-chaijie"


def _editorial_script() -> Path:
    return _editorial_skill_root() / "scripts" / "render_editorial_report.py"


def _editorial_template() -> Path:
    return _editorial_skill_root() / "assets" / "report-template-v1.html"


def _deliverable_filename(name: str) -> str:
    """把 PDF 文件名规整成 deliverable._inside 放行的安全名字（去掉空白与路径字符）。"""
    cleaned = re.sub(r"[/\\:\s]+", "-", name.strip()).lstrip(".")
    return cleaned or "teardown-内容拆解.pdf"


def is_editorial_model(data: Mapping[str, object]) -> bool:
    """判断一份 JSON 是野蛮姐原版杂志风 report-model-v1，还是 MMB 中文分析模板。"""
    if any(key in data for key in ("一句话结论", "结构", "钩子")):
        return False
    return (
        isinstance(data.get("title"), str)
        and isinstance(data.get("verdict"), str)
        and ("beats" in data or "hook" in data)
    )


def _formula_steps(skeleton: str, segments: Sequence[Segment]) -> list[str]:
    parts = [part.strip() for part in re.split(r"\s*(?:→|->|=>|>|/|｜|\|)\s*", skeleton) if part.strip()]
    if len(parts) >= 2:
        return parts[:6]
    from_segments = [segment.function for segment in segments if segment.function.strip()]
    return from_segments[:6] or [skeleton.strip() or "核心内容结构"]


def _editorial_evidence(work: Work, analysis: Analysis) -> list[dict[str, str]]:
    """挑出最多 3 张画面证据（优先 agent 选的关键帧，补上开场 0–3 秒帧），路径相对工程目录。"""
    chosen: list[dict[str, str]] = []
    seen: set[str] = set()
    root = work.directory.resolve()

    def add_frame(path: Path, title: str, caption: str) -> None:
        if len(chosen) >= 3 or not path.is_file():
            return
        try:
            rel = path.resolve().relative_to(root).as_posix()
        except ValueError:
            rel = str(path.resolve())
        if rel in seen:
            return
        seen.add(rel)
        chosen.append({"image": rel, "alt": title, "title": title, "caption": caption})

    for index, kf in enumerate(analysis.keyframes, start=1):
        add_frame(kf.path, f"关键画面 {index}", kf.caption or f"关键帧 {index}")

    opening_frames = [frame for frame in work.frames if frame.kind == FRAME_OPENING]
    for index, frame in enumerate(opening_frames, start=1):
        add_frame(
            work.directory / frame.path,
            f"开场 {frame.time:.1f}s",
            f"0–3 秒开场帧（{frame.time:.1f}s）：承接「{analysis.hook.kind}」钩子。",
        )

    uniform_frames = [frame for frame in work.frames if frame.kind == FRAME_UNIFORM]
    if len(chosen) < 3 and uniform_frames:
        for pick_label, frame in (("中段画面", uniform_frames[len(uniform_frames) // 2]), ("结尾画面", uniform_frames[-1])):
            add_frame(
                work.directory / frame.path,
                f"{pick_label}（{clock(frame.time)}）",
                f"{clock(frame.time)} 画面证据。",
            )
    return chosen


def analysis_to_editorial_model(
    work: Work,
    transcript: Transcript,
    metrics: Metrics,
    analysis: Analysis,
    *,
    extra_visual_system: Mapping[str, object] | None = None,
) -> dict[str, Any]:
    """把 MMB 中文分析结论转换成合法的野蛮姐杂志风 report-model-v1.json。"""
    meta_chips: list[dict[str, str]] = [
        {"label": "作者", "value": analysis.author},
        {"label": "平台", "value": work.label},
        {"label": "时长", "value": f"{work.duration:.1f} 秒"},
        {"label": "画幅", "value": f"{work.width} × {work.height}"},
        {"label": "编码", "value": work.codec},
    ]

    metric_cards: list[dict[str, str]] = []
    raw_metrics = work.metadata.get("metrics")
    if isinstance(raw_metrics, Mapping):
        for key, value in list(raw_metrics.items())[:4]:
            metric_cards.append({"label": str(key), "value": str(value), "note": "公开页面数据"})
    if len(metric_cards) < 4:
        defaults = [
            {"label": "全片语速", "value": f"{metrics.wpm:.0f} 字/分", "note": f"共 {metrics.chars} 字（不含标点）"},
            {"label": "场景切换", "value": f"{metrics.scene_count} 处", "note": "画面硬切与场景变化"},
            {"label": "长停顿", "value": f"{len(metrics.pauses)} 处", "note": f"≥ {PAUSE_SECONDS:.1f} 秒气口停顿"},
            {"label": "开场 3 秒", "value": f"{metrics.opening_chars} 字", "note": f"开头语速 {metrics.opening_wpm:.0f} 字/分"},
        ]
        for card in defaults:
            if len(metric_cards) >= 4:
                break
            metric_cards.append(card)

    dimensions = [
        {"name": item.name, "weight": item.weight, "note": item.reason}
        for item in analysis.hook.dimensions
    ] or [
        {"name": "口播钩", "weight": 40, "note": analysis.hook.kind},
        {"name": "视觉钩", "weight": 25, "note": "开场人物与构图"},
        {"name": "文字钩", "weight": 20, "note": "字幕与标题强调"},
        {"name": "剧情钩", "weight": 15, "note": "结构悬念推进"},
    ]

    beats = [
        {
            "time": f"{clock(seg.start)}–{clock(seg.end)}",
            "title": seg.function,
            "text": (
                f"{seg.action}（原句：「{seg.quote}」）"
                if seg.action and seg.quote
                else seg.action or seg.quote or seg.function
            ),
        }
        for seg in analysis.structure.segments
    ]

    evidence_trace = [
        {
            "claim": f"{seg.function}：{seg.action or seg.function}",
            "time": f"{clock(seg.start)}–{clock(seg.end)}",
            "transcript": seg.quote or "（以整段转写为准）",
            "visual": f"对应 {clock(seg.start)} 附近关键帧与联系单",
            "confidence": "高" if seg.quote else "中",
        }
        for seg in analysis.structure.segments[:6]
    ]

    opening_count = sum(1 for frame in work.frames if frame.kind == FRAME_OPENING)
    visual_system: dict[str, Any] = {
        "intro": f"全片 {work.width}×{work.height}，检测到 {metrics.scene_count} 处场景切换，开头截取 {opening_count} 张 0–3 秒开场帧。",
        "stats": [
            {"value": f"{work.duration:.1f}s", "label": "总时长", "note": f"编码 {work.codec}"},
            {"value": f"{metrics.scene_count} 处", "label": "场景切换", "note": "画面镜头切换点"},
            {"value": f"{metrics.wpm:.0f}", "label": "字/分钟", "note": f"全片口播 {metrics.chars} 字"},
            {"value": f"{len(metrics.pauses)} 处", "label": "长停顿", "note": f"≥ {PAUSE_SECONDS:.1f} 秒"},
        ],
        "layers": [
            {"index": "L01", "name": "主体画面层", "role": f"画幅 {work.width}×{work.height}，承接人物出镜与场景叙事"},
            {"index": "L02", "name": "口播与字幕层", "role": f"开头 0–3 秒 {metrics.opening_chars} 字，驱动「{analysis.hook.kind}」钩子"},
            {"index": "L03", "name": "节奏与行动层", "role": f"{analysis.structure.rhythm} CTA 位于{analysis.structure.cta.position}"},
        ],
        "devices": [
            {
                "time": "0:00–0:03",
                "name": f"开场钩子（{analysis.hook.kind}）",
                "purpose": analysis.hook.analysis,
                "structure": analysis.hook.opening or metrics.opening_text or "开场 0–3 秒画面定调",
            },
            {
                "time": analysis.structure.cta.position,
                "name": "行动引导 / CTA",
                "purpose": analysis.structure.cta.analysis,
                "structure": analysis.structure.cta.quote or "结合结尾画面与口播完成收束",
            },
        ],
        "rhythm": [
            {
                "time": f"{clock(seg.start)}–{clock(seg.end)}",
                "base": seg.function,
                "change": seg.action or "段落推进",
                "information": seg.quote or f"时长 {seg.seconds:.1f} 秒",
            }
            for seg in analysis.structure.segments
        ],
        "best_practices": [
            {
                "status": "good",
                "name": f"可复刻 #{idx}",
                "verdict": item,
                "action": "下一条拍摄/写稿直接套用该动作",
            }
            for idx, item in enumerate(analysis.replicable[:3], start=1)
        ]
        + [
            {
                "status": "watch",
                "name": f"避坑 #{idx}",
                "verdict": item,
                "action": "替换为自己的案例、数据与表达",
            }
            for idx, item in enumerate(analysis.avoid[:2], start=1)
        ],
    }
    if extra_visual_system:
        visual_system.update(dict(extra_visual_system))

    mechanics: list[dict[str, str]] = [
        {"title": f"钩子机制 · {analysis.hook.kind}", "text": analysis.hook.analysis},
        {"title": "节奏推进", "text": analysis.structure.rhythm},
        {"title": "信息密度", "text": analysis.structure.density},
        {
            "title": f"行动引导 · {analysis.structure.cta.position}",
            "text": (
                f"{analysis.structure.cta.analysis}（原句：「{analysis.structure.cta.quote}」）"
                if analysis.structure.cta.quote
                else analysis.structure.cta.analysis
            ),
        },
    ]

    transcript_items = [
        {"time": clock(start), "text": text} for start, text in paragraphs(transcript)
    ] or [{"time": "0:00", "text": "（本条视频无识别口播）"}]

    avoid_items = list(analysis.avoid) or ["照搬对方个人经历、具体数据与原话"]

    model: dict[str, Any] = {
        "title": analysis.title,
        "platform": work.platform,
        "platform_label": work.label,
        "content_id": work.content_id,
        "source_url": work.source_url,
        "eyebrow": f"Content Teardown · {work.label}",
        "deck": f"{analysis.verdict} 结构骨架：{analysis.structure.skeleton}；开头采用「{analysis.hook.kind}」。",
        "meta": meta_chips,
        "metrics": metric_cards,
        "highlight_metric": 0,
        "overview_intro": f"全片 {work.duration:.1f} 秒，平均语速 {metrics.wpm:.0f} 字/分钟，场景切换 {metrics.scene_count} 处。",
        "verdict": analysis.verdict,
        "summary_cards": [
            {"label": "开头 3 秒钩子", "title": analysis.hook.kind, "text": analysis.hook.analysis},
            {"label": "结构骨架", "title": analysis.structure.skeleton, "text": f"{analysis.structure.rhythm} {analysis.structure.density}"},
            {"label": "CTA 位置", "title": analysis.structure.cta.position, "text": analysis.structure.cta.analysis},
        ],
        "evidence_intro": "关键画面取自工程 0–3 秒开场帧与代表画面，内嵌为自包含图像。",
        "evidence": _editorial_evidence(work, analysis),
        "visual_system": visual_system,
        "hook": {
            "intro": "四维钩子权重属于分析判断，不伪装为平台内部数据。",
            "name": analysis.hook.kind,
            "insight": analysis.hook.analysis,
            "badge": f"Opening 0–3s · {metrics.opening_chars} 字",
            "dimensions": dimensions,
        },
        "structure_title": f"{work.duration:.0f} 秒结构 · {analysis.structure.skeleton}",
        "structure_intro": f"{analysis.structure.rhythm} {analysis.structure.density}",
        "beats": beats,
        "evidence_trace": evidence_trace,
        "formula_title": "可复用内容公式",
        "formula_intro": analysis.structure.skeleton,
        "formula": _formula_steps(analysis.structure.skeleton, analysis.structure.segments),
        "quote": analysis.hook.opening or metrics.opening_text or analysis.verdict,
        "mechanics_title": "传播机制与节奏",
        "mechanics_intro": analysis.structure.rhythm,
        "mechanics": mechanics,
        "replicate_intro": "复刻结构、钩子与画面系统，换成自己的定位与案例。",
        "copyable": list(analysis.replicable),
        "avoid": avoid_items,
        "cost": [
            {"label": "拍摄与画面", "value": f"画幅 {work.width}×{work.height}，场景切换 {metrics.scene_count} 处"},
            {"label": "文案与节奏", "value": f"{analysis.structure.rhythm}"},
            {"label": "信息密度", "value": f"{analysis.structure.density}"},
        ],
        "transcript_intro": "按转写时间戳合并成段，保留原观点与语序。",
        "transcript": transcript_items,
        "scope_intro": "单条内容拆解，公开互动数据不等于播放量或商业表现。",
        "scope": analysis.boundary,
        "method": "由 Make Money Buddy（MMB）拆解引擎生成，采用杂志风视觉拆解模板。",
    }
    if work.contact and (work.directory / work.contact).is_file():
        model["storyboard"] = {
            "image": work.contact,
            "alt": "全片关键帧联系表",
            "intro": f"全片均匀抽帧联系单，共检测到 {metrics.scene_count} 处场景切换。",
            "notes": [
                {"label": "画幅", "text": f"{work.width}×{work.height}（{work.codec}）"},
                {"label": "节奏", "text": analysis.structure.rhythm},
                {"label": "信息密度", "text": analysis.structure.density},
            ],
        }
    return model


def _author_from_model(model: Mapping[str, object], work: Work) -> str:
    meta = model.get("meta")
    if isinstance(meta, list):
        for item in meta:
            if isinstance(item, Mapping) and str(item.get("label") or "").strip() in ("作者", "博主", "账号"):
                val = str(item.get("value") or "").strip()
                if val:
                    return val
    return work.author or "未识别作者"


def editorial_model_to_analysis(model: Mapping[str, object], work: Work) -> Analysis:
    """从一份 report-model-v1.json 抽出摘要 Analysis，用于同步写入大脑对标视频与对标账号页。"""
    title = _optional_text(model.get("title")) or work.title
    author = _author_from_model(model, work)
    verdict = _optional_text(model.get("verdict")) or title

    raw_hook = model.get("hook")
    hook_raw: Mapping[str, object] = raw_hook if isinstance(raw_hook, Mapping) else {}
    raw_dims = hook_raw.get("dimensions")
    dims_raw: list[object] = raw_dims if isinstance(raw_dims, list) else []
    dimensions: list[HookDimension] = []
    for item in dims_raw:
        if not isinstance(item, Mapping):
            continue
        name = _optional_text(item.get("name")) or "维度"
        raw_weight = item.get("weight", 0)
        try:
            weight = (
                max(0, min(100, int(round(float(raw_weight)))))
                if isinstance(raw_weight, (int, float, str)) and not isinstance(raw_weight, bool)
                else 0
            )
        except (TypeError, ValueError):
            weight = 0
        dimensions.append(HookDimension(name=name, weight=weight, reason=_optional_text(item.get("note"))))

    stated_opening = _optional_text(model.get("开头第一句话")) or _optional_text(model.get("opening"))
    hook = Hook(
        kind=_optional_text(hook_raw.get("name")) or "综合钩子",
        opening=stated_opening,
        analysis=_optional_text(hook_raw.get("insight")) or verdict,
        dimensions=tuple(dimensions),
    )

    formula_raw = model.get("formula")
    formula_list = [str(item).strip() for item in formula_raw if str(item).strip()] if isinstance(formula_raw, list) else []
    skeleton = " → ".join(formula_list) if formula_list else (_optional_text(model.get("structure_title")) or "内容结构")

    raw_beats = model.get("beats")
    beats_raw: list[object] = raw_beats if isinstance(raw_beats, list) else []
    segments: list[Segment] = []
    step_span = work.duration / max(len(beats_raw), 1) if work.duration > 0 else 1.0
    for idx, beat in enumerate(beats_raw):
        if not isinstance(beat, Mapping):
            continue
        start = round(idx * step_span, 2)
        end = round(min(work.duration, (idx + 1) * step_span), 2) if work.duration > 0 else round((idx + 1) * step_span, 2)
        segments.append(
            Segment(
                start=start,
                end=max(end, start + 0.1),
                function=_optional_text(beat.get("title")) or f"第 {idx + 1} 段",
                action=_optional_text(beat.get("text")),
                quote="",
            )
        )
    if not segments:
        segments.append(Segment(start=0.0, end=max(work.duration, 1.0), function="全片", action=verdict, quote=""))

    structure = Structure(
        skeleton=skeleton,
        segments=tuple(segments),
        rhythm=_optional_text(model.get("structure_intro")) or _optional_text(model.get("mechanics_intro")) or "见杂志风拆解报告",
        density=_optional_text(model.get("overview_intro")) or "见杂志风拆解报告",
        cta=Cta(position="见报告时间轴", quote="", analysis="详见杂志风拆解报告"),
    )

    copyable = _text_list(model.get("copyable"), "copyable") or (verdict,)
    avoid = _text_list(model.get("avoid"), "avoid")
    boundary = _optional_text(model.get("scope")) or "单条内容拆解，公开互动量不等同于播放量或商业表现。"
    account = _account({}, hook, structure, copyable, avoid)
    return Analysis(
        title=title,
        author=author,
        verdict=verdict,
        hook=hook,
        structure=structure,
        replicable=copyable,
        avoid=avoid,
        boundary=boundary,
        keyframes=(),
        account=account,
        facts=_video_facts(model),
    )


def _run_editorial_renderer(
    model_path: Path,
    html_output: Path,
    *,
    skip_pdf: bool = False,
    chrome: str | None = None,
) -> dict[str, Any]:
    """调用原版 skills/chaijie/mmb-chaijie/scripts/render_editorial_report.py 渲染杂志风 HTML + 成对 PDF。"""
    script = _editorial_script()
    template = _editorial_template()
    if not script.is_file():
        raise ChaijieError(f"找不到杂志风渲染脚本：{show(script)}。请确认 MMB 包完整。")
    if not template.is_file():
        raise ChaijieError(f"找不到杂志风模板：{show(template)}。请确认 MMB 包完整。")

    cmd = [
        sys.executable,
        str(script),
        str(model_path),
        "--output",
        str(html_output),
        "--template",
        str(template),
    ]
    if skip_pdf:
        cmd.append("--skip-pdf")
    if chrome:
        cmd += ["--chrome", chrome]

    try:
        done = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ChaijieError(f"杂志风报告渲染没跑起来：{error}") from error

    if done.returncode != 0:
        detail = " ".join((done.stderr or done.stdout or "").split())[-300:]
        raise ChaijieError(f"杂志风报告渲染失败（{detail or '未知错误'}）。检查模型 JSON 字段与图片路径。")

    try:
        payload = json.loads(done.stdout)
    except ValueError as error:
        raise ChaijieError(f"杂志风渲染器的输出看不懂：{error}") from error
    if not isinstance(payload, Mapping):
        raise ChaijieError("杂志风渲染器的输出不是合法对象。")
    return dict(payload)


def _write_editorial_deliverable(
    home: Path,
    source_key: Path,
    title: str,
    html: str,
    pages: list[str],
    *,
    extra_files: Mapping[str, Path] | None = None,
    pdf_path: Path | None = None,
) -> tuple[Path, str, int, Path | None]:
    """把杂志风 HTML 与可选成对 PDF 经 deliverable.write 写入工作台（类型：报告，skill：mmb-baogao）。"""
    serial, version = baogao.next_version(home, source_key)
    carried: dict[str, Path] = dict(extra_files or {})
    pdf_deliverable_name = ""
    if pdf_path is not None and pdf_path.is_file():
        pdf_deliverable_name = _deliverable_filename(pdf_path.name)
        carried[pdf_deliverable_name] = pdf_path

    manifest: dict[str, object] = {
        "标题": title,
        "类型": baogao.TYPE,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": baogao.SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": list(pages),
        "来源": str(source_key),
        "模板": "report-template-v1",
    }
    if pdf_deliverable_name:
        manifest["PDF文件"] = pdf_deliverable_name

    placed = deliverable.write(
        home,
        baogao.SKILL,
        f"{serial}-v{version}",
        manifest,
        html,
        files=carried or None,
    )
    delivered_pdf = (placed / pdf_deliverable_name) if pdf_deliverable_name else None
    return placed, title, version, delivered_pdf


def render_editorial_for_work(
    home: Path,
    work: Work,
    model_file: Path,
    *,
    skip_pdf: bool = False,
    chrome: str | None = None,
    require_brain: bool = False,
) -> Saved:
    """用一份野蛮姐原版 report-model-v1.json 渲染杂志风 HTML + 成对 PDF，交付进工作台并同步大脑对标库。"""
    if require_brain and not brain.initialized(home):
        raise ChaijieError(not_initialized())
    work = enrich_work_metadata(home, work, chrome=chrome)
    model_path = model_file.expanduser().resolve()
    raw_model = _read_json_object(model_path, "杂志风报告模型")
    merged_model = platform_metrics.merge_report_model(raw_model, work.metadata)
    if merged_model != raw_model:
        try:
            atomic.write(
                model_path,
                (json.dumps(merged_model, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            )
        except OSError as error:
            raise ChaijieError(
                f"补采到的平台数据写不进报告模型（{show(model_path)}）：{error.strerror or error}。"
            ) from error
        raw_model = merged_model

    html_out = work.directory / "teardown-v1.html"
    rendered = _run_editorial_renderer(model_path, html_out, skip_pdf=skip_pdf, chrome=chrome)
    html_text = html_out.read_text(encoding="utf-8")
    pdf_raw = rendered.get("pdf")
    work_pdf = Path(str(pdf_raw)) if isinstance(pdf_raw, str) and pdf_raw.strip() else None
    if work_pdf is not None and work_pdf.is_file():
        work_copy = work.directory / work_pdf.name
        if work_pdf.resolve() != work_copy.resolve():
            atomic.copy(work_pdf, work_copy)
            work_pdf = work_copy
    else:
        work_pdf = None

    title = _optional_text(raw_model.get("title")) or work.title
    source_key = work.directory / "拆解报告.md"
    report_link = _next_report_link(home, source_key)

    video_page: Path | None = None
    account_page: Path | None = None
    linked_pages: list[str] = []
    if brain.initialized(home):
        analysis = editorial_model_to_analysis(raw_model, work)
        if work.transcript is not None and work.transcript.is_file():
            transcript = load_transcript(work.transcript)
            metrics = analyse(transcript, work.duration, work.frames)
        else:
            metrics = Metrics(
                duration=work.duration,
                chars=0,
                wpm=0.0,
                opening_text="",
                opening_chars=0,
                opening_wpm=0.0,
                pauses=(),
                cta_hits=(),
                scene_count=sum(1 for frame in work.frames if frame.kind == FRAME_SCENE),
            )
        video_page, account_page = _save_brain(home, work, metrics, analysis, report_link)
        linked_pages = [f"brain/duibiao/{video_page.name}", f"brain/duibiao/{account_page.name}"]

    placed, delivered_title, version, delivered_pdf = _write_editorial_deliverable(
        home,
        source_key,
        title,
        html_text,
        linked_pages,
        pdf_path=work_pdf,
    )
    actual_link = _relative_mmb(home, placed / "index.html")
    if video_page is not None and actual_link != report_link:
        _set_video_report(video_page, actual_link)
    if brain.initialized(home):
        try:
            brain.log(home, LOG_ACTOR, f"拆了{work.label}作品《{title}》（{work.duration:.1f} 秒，杂志风报告）")
        except brain.BrainError:
            pass
    return Saved(
        report=placed / "index.html",
        title=delivered_title,
        version=version,
        serial=placed.name.split("-v", 1)[0],
        video_page=video_page,
        account_page=account_page,
        pdf=delivered_pdf,
        work_pdf=work_pdf,
        pdf_notice=str(rendered.get("pdf_notice") or ""),
    )


# ---- 写大脑：对标视频 + 对标账号 ----


def save(
    home: Path,
    work: Work,
    analysis_file: Path,
    *,
    skip_pdf: bool = False,
    chrome: str | None = None,
) -> Saved:
    """把拆解结论写进大脑的两类页面，并用野蛮姐杂志风模板渲染成对 HTML + PDF 交付进工作台。

    支持两种输入 JSON：
    - MMB 中文 `分析.json`：校验并自动转换为 `report-model-v1.json`，走杂志风模板渲染；
    - 野蛮姐原版 `report-model-v1.json`：直接按原版模型走杂志风模板渲染并同步大脑对标库。
    """
    if not brain.initialized(home):
        raise ChaijieError(not_initialized())
    work = enrich_work_metadata(home, work, chrome=chrome)
    raw_input = _read_json_object(analysis_file, "拆解结论")
    if is_editorial_model(raw_input):
        return render_editorial_for_work(
            home,
            work,
            analysis_file,
            skip_pdf=skip_pdf,
            chrome=chrome,
            require_brain=True,
        )

    if work.transcript is None or not work.transcript.is_file():
        raise ChaijieError(
            f"工程里还没有转写：先运行 --transcribe {show(work.directory)}，"
            "或者在 --prepare 时用 --transcript 给一份转写 JSON。"
        )
    transcript = load_transcript(work.transcript)
    metrics = analyse(transcript, work.duration, work.frames)
    analysis = load_analysis(analysis_file, work)

    markdown, files = report_markdown(work, transcript, metrics, analysis)
    source = work.directory / "拆解报告.md"
    try:
        atomic.write(source, markdown.encode("utf-8"))
    except OSError as error:
        raise ChaijieError(f"拆解报告的主稿写不进去（{show(source)}）：{error.strerror or error}。") from error

    extra_vs = raw_input.get("visual_system") or raw_input.get("画面系统")
    editorial_model = analysis_to_editorial_model(
        work,
        transcript,
        metrics,
        analysis,
        extra_visual_system=extra_vs if isinstance(extra_vs, Mapping) else None,
    )
    model_path = work.directory / "report-model-v1.json"
    try:
        atomic.write(
            model_path,
            (json.dumps(editorial_model, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
    except OSError as error:
        raise ChaijieError(f"杂志风报告模型写不进去（{show(model_path)}）：{error.strerror or error}。") from error

    html_out = work.directory / "teardown-v1.html"
    rendered = _run_editorial_renderer(model_path, html_out, skip_pdf=skip_pdf, chrome=chrome)
    html_text = html_out.read_text(encoding="utf-8")
    pdf_raw = rendered.get("pdf")
    work_pdf = Path(str(pdf_raw)) if isinstance(pdf_raw, str) and pdf_raw.strip() else None
    if work_pdf is not None and work_pdf.is_file():
        work_copy = work.directory / work_pdf.name
        if work_pdf.resolve() != work_copy.resolve():
            atomic.copy(work_pdf, work_copy)
            work_pdf = work_copy
    else:
        work_pdf = None

    report_link = _next_report_link(home, source)
    video_page, account_page = _save_brain(home, work, metrics, analysis, report_link)
    try:
        placed, title, version, delivered_pdf = _write_editorial_deliverable(
            home,
            source,
            f"《{analysis.title}》内容拆解",
            html_text,
            [f"brain/duibiao/{video_page.name}", f"brain/duibiao/{account_page.name}"],
            extra_files=files,
            pdf_path=work_pdf,
        )
    except (deliverable.DeliverableError, OSError) as error:
        raise ChaijieError(
            f"大脑里的拆解结论已经写好了，但报告没写入工作台：{error}\n"
            f"排除以后重新运行 --save {show(work.directory)} --analysis {show(analysis_file)}，报告会出下一版。"
        ) from error

    actual_link = _relative_mmb(home, placed / "index.html")
    if actual_link != report_link:
        _set_video_report(video_page, actual_link)
    try:
        brain.log(home, LOG_ACTOR, f"拆了{work.label}作品《{analysis.title}》（{work.duration:.1f} 秒）")
    except brain.BrainError:
        pass  # 留痕是顺手的一步，记不上不挡正事
    return Saved(
        report=placed / "index.html",
        title=title,
        version=version,
        serial=f"{placed.name.split('-v', 1)[0]}",
        video_page=video_page,
        account_page=account_page,
        pdf=delivered_pdf,
        work_pdf=work_pdf,
        pdf_notice=str(rendered.get("pdf_notice") or ""),
    )


def refresh_public_metadata(home: Path, directory: Path, *, chrome: str | None = None) -> Work:
    """给旧工程补一次公开数据，并同步工程、报告模型和已有大脑页。"""
    work = enrich_work_metadata(home, load_work(directory), chrome=chrome, best_effort=False)
    model_path = work.directory / "report-model-v1.json"
    if model_path.is_file():
        model = _read_json_object(model_path, "杂志风报告模型")
        merged = platform_metrics.merge_report_model(model, work.metadata)
        if merged != model:
            try:
                atomic.write(
                    model_path,
                    (json.dumps(merged, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
            except OSError as error:
                raise ChaijieError(f"报告模型写不进去（{show(model_path)}）：{error.strerror or error}。") from error

    page = brain.folder(home) / "duibiao" / f"视频-{work.platform}-{work.content_id}.md"
    if page.is_file():
        values = _metric_map(work.metadata.get("metrics"))
        published = _date_text(work.metadata.get("published_at")) or "未获取"
        fields = {
            "发布日期": published,
            "点赞": values.get("likes") or "未获取",
            "收藏": values.get("collects") or "未获取",
            "转发": values.get("shares") or "未获取",
            "评论": values.get("comments") or "未获取",
        }
        try:
            text = page.read_text(encoding="utf-8")
            for label, value in fields.items():
                text = brain.set_field(text, label, value)
                text = re.sub(rf"(?m)^- {re.escape(label)}：.*$", f"- {label}：{value}", text, count=1)
            text = brain.set_field(text, "更新", brain.today())
            brain.write(page, text)
        except (OSError, brain.BrainError) as error:
            raise ChaijieError(f"大脑对标页没更新成功（{show(page)}）：{error}。") from error
    return work


def _next_report_link(home: Path, source: Path) -> str:
    """按 baogao 的编号规则，先算出这一次报告会落在哪（好写进大脑页面）。"""
    serial, version = baogao.next_version(home, source)
    return f"deliverables/mmb-baogao/{serial}-v{version}/index.html"


def _save_brain(
    home: Path,
    work: Work,
    metrics: Metrics,
    analysis: Analysis,
    report_link: str,
    *,
    when: str | None = None,
) -> tuple[Path, Path]:
    """写对标视频页与对标账号页：新视频建页，重复拆解更新同一页并追加时间线。"""
    day = when or brain.today()
    root = brain.folder(home) / "duibiao"
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ChaijieError(f"对标档案目录建不出来（{show(root)}）：{error.strerror or error}。") from error
    account_name = _account_name(work.platform, analysis.author)
    account_page = root / account_name
    video_page = root / f"视频-{work.platform}-{work.content_id}.md"
    new_video = not video_page.exists()
    facts = _resolved_facts(work, metrics, analysis)

    video_fields: dict[str, str | Sequence[str]] = {
        "页面": "对标视频",
        "平台": work.platform,
        "平台名": work.label,
        "作者": analysis.author,
        "标题": analysis.title,
        "作品ID": work.content_id,
        "来源链接": work.source_url,
        "原视频链接": facts["source_url"],
        "发布日期": facts["published"],
        "播放量": facts["plays"],
        "点赞": facts["likes"],
        "收藏": facts["collects"],
        "转发": facts["shares"],
        "评论": facts["comments"],
        "赛道": facts["track"],
        "核心观点": facts["viewpoint"],
        "开头第一句话": facts["opening"],
        "金句": facts["quotes"],
        "使用案例": facts["cases"],
        "名人名言": facts["famous"],
        "标签": facts["tags"],
        "时长秒": f"{work.duration:.1f}",
        "钩子类型": analysis.hook.kind,
        "结构骨架": analysis.structure.skeleton,
        "CTA位置": analysis.structure.cta.position,
        "拆解日期": day,
        "更新": day,
        "对标账号": account_name,
        "报告": report_link,
        "工程": (
            f"{WORK_IN_MMB.as_posix()}/{work.key}"
            if when is None
            else show(work.directory)
        ),
        "转写": (
            f"{WORK_IN_MMB.as_posix()}/{work.key}/转写.json"
            if when is None
            else (show(work.transcript) if work.transcript is not None and work.transcript.is_file() else "未获取")
        ),
    }
    video_sections = _video_sections(work, metrics, analysis, facts)
    video_timeline = (
        f"{day} {LOG_ACTOR}：拆了《{analysis.title}》（{work.label}，{work.duration:.1f} 秒），"
        f"报告在 {report_link}。"
    )
    _write_brain_page(video_page, video_fields, f"对标视频：{analysis.title}", video_sections, video_timeline, new_video)

    videos = _videos_of(root, work.platform, analysis.author)
    account_fields = {
        "页面": "对标账号",
        "平台": work.platform,
        "平台名": work.label,
        "作者": analysis.author,
        "拆解视频数": str(len(videos)),
        "最近拆解": f"{analysis.title}（{day}）",
        "定位": analysis.account.positioning or "未获取",
        "内容主线": analysis.account.mainline or "未获取",
        "钩子习惯": analysis.account.hooks or "未获取",
        "结构习惯": analysis.account.structure or "未获取",
        "更新": day,
    }
    account_sections = [
        (
            "当前结论",
            [
                f"定位：{analysis.account.positioning or '未获取'}",
                f"内容主线：{analysis.account.mainline}",
                f"钩子习惯：{analysis.account.hooks}",
                f"结构习惯：{analysis.account.structure}",
                f"节奏与 CTA：{analysis.account.rhythm_cta}",
                f"值得学：{analysis.account.worth}",
                f"不要照抄：{analysis.account.avoid}",
            ],
        ),
        ("已拆解的视频", [f"[{_alt(item['标题'])}]({item['页面']})（{item['拆解日期']}）" for item in videos] or ["（还没有）"]),
    ]
    account_timeline = (
        f"{day} {LOG_ACTOR}：拆了《{analysis.title}》，"
        f"{'新收录一条对标视频' if new_video else '重拆并更新了同一页'}。"
    )
    _write_brain_page(
        account_page, account_fields, f"对标账号：{analysis.author}", account_sections, account_timeline, not account_page.exists()
    )
    return video_page, account_page


def import_editorial_snapshot(
    home: Path,
    work: Work,
    model: Mapping[str, object],
    html_text: str,
    source_key: Path,
    fingerprint: str,
    *,
    when: str | None = None,
) -> Saved:
    """把一份已经做完的杂志风拆解接进 MMB：报告、对标视频和它的作者账号一起入库。

    HTML 与模型都来自会员电脑上原来的拆解产物，不重新推演、不补写结论。
    """
    if not brain.initialized(home):
        raise ChaijieError(not_initialized())
    problems = deliverable.self_contained(html_text)
    if problems:
        raise ChaijieError("原先的拆解报告不能直接放进工作台：" + "；".join(problems))

    title = _optional_text(model.get("title")) or work.title
    report_link = _next_report_link(home, source_key)
    if work.transcript is not None and work.transcript.is_file():
        transcript = load_transcript(work.transcript)
        metrics = analyse(transcript, work.duration, work.frames)
    else:
        metrics = Metrics(
            duration=work.duration,
            chars=0,
            wpm=0.0,
            opening_text="",
            opening_chars=0,
            opening_wpm=0.0,
            pauses=(),
            cta_hits=(),
            scene_count=sum(1 for frame in work.frames if frame.kind == FRAME_SCENE),
        )
    analysis = editorial_model_to_analysis(model, work)
    video_page, account_page = _save_brain(home, work, metrics, analysis, report_link, when=when)
    for key, value in (
        ("来源文件", str(source_key)),
        ("来源指纹", fingerprint),
        ("导入日期", brain.today()),
    ):
        try:
            current = video_page.read_text(encoding="utf-8-sig")
            brain.write(video_page, brain.set_field(current, key, value))
        except (OSError, brain.BrainError) as error:
            raise ChaijieError(f"对标视频的{key}没写进大脑：{error}") from error

    linked_pages = [f"brain/duibiao/{video_page.name}", f"brain/duibiao/{account_page.name}"]
    placed, delivered_title, version, delivered_pdf = _write_editorial_deliverable(
        home,
        source_key,
        title,
        html_text,
        linked_pages,
    )
    actual_link = _relative_mmb(home, placed / "index.html")
    if actual_link != report_link:
        _set_video_report(video_page, actual_link)
    try:
        brain.log(home, LOG_ACTOR, f"导入已有拆解《{title}》，同时归入对标账号「{analysis.author}」")
    except brain.BrainError:
        pass
    return Saved(
        report=placed / "index.html",
        title=delivered_title,
        version=version,
        serial=placed.name.split("-v", 1)[0],
        video_page=video_page,
        account_page=account_page,
        pdf=delivered_pdf,
    )


def _video_sections(
    work: Work, metrics: Metrics, analysis: Analysis, facts: Mapping[str, object] | None = None
) -> list[tuple[str, list[str]]]:
    hook_lines = [
        f"类型：{analysis.hook.kind}",
        f"开头 0–3 秒：{analysis.hook.opening or metrics.opening_text or '（转写里没有识别到）'}",
        f"分析：{analysis.hook.analysis}",
    ]
    if analysis.hook.dimensions:
        hook_lines.append(
            "四维：" + "；".join(f"{item.name} {item.weight}（{item.reason or '没写理由'}）" for item in analysis.hook.dimensions)
        )
    structure_lines = [f"骨架：{analysis.structure.skeleton}"]
    structure_lines += [
        f"{clock(segment.start)}–{clock(segment.end)} {segment.function}"
        + (f"：{segment.action}" if segment.action else "")
        + (f"（原句「{segment.quote}」）" if segment.quote else "")
        for segment in analysis.structure.segments
    ]
    rhythm_lines = [
        f"节奏：{analysis.structure.rhythm}",
        f"信息密度：{analysis.structure.density}",
        f"全片语速：{metrics.wpm:.0f} 字/分钟；开头 3 秒 {metrics.opening_chars} 字（{metrics.opening_wpm:.0f} 字/分钟）。",
        f"长停顿（≥{PAUSE_SECONDS:.1f} 秒）：{len(metrics.pauses)} 处；场景切换：{metrics.scene_count} 处。",
    ]
    cta_lines = [f"位置：{analysis.structure.cta.position}"]
    if analysis.structure.cta.quote:
        cta_lines.append(f"原句：{analysis.structure.cta.quote}")
    cta_lines.append(f"分析：{analysis.structure.cta.analysis}")
    if metrics.cta_hits:
        cta_lines.append("自动扫到的 CTA 词：" + "、".join(f"{clock(hit.time)}「{hit.word}」" for hit in metrics.cta_hits))
    evidence = [
        f"原视频：{show(work.video)}（只读）",
        f"工程与转写：{show(work.directory)}",
        f"关键帧：{show(work.directory / 'frames')}",
        f"联系单：{show(work.directory / work.contact) if work.contact else '（没有）'}",
    ]
    sections: list[tuple[str, list[str]]] = [
        ("一句话结论", [analysis.verdict]),
    ]
    if facts is not None:
        sections.append(("拆解信息", _fact_lines(facts)))
    sections += [
        ("钩子", hook_lines),
        ("结构", structure_lines),
        ("节奏与信息密度", rhythm_lines),
        ("CTA", cta_lines),
        ("可复刻", list(analysis.replicable)),
        ("不要照抄", list(analysis.avoid) or ["（没有特别要避开的；身份、数据与观点仍要换成自己的。）"]),
        ("证据", evidence),
        ("分析边界", [analysis.boundary]),
    ]
    return sections


def _write_brain_page(
    path: Path,
    fields: Mapping[str, str | Sequence[str]],
    title: str,
    sections: Sequence[tuple[str, Sequence[str]]],
    timeline: str,
    new: bool,
) -> None:
    """新建或更新一页：frontmatter 与当前结论更新，时间线只追加，别的行不动。"""
    if new:
        text = brain.page(fields, title, "这里写的是拆解出来的当前结论，底部的时间线只追加、不改旧的。", sections, [timeline])
    else:
        try:
            old = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as error:
            raise ChaijieError(f"大脑页面 {show(path)} 读不出来（{error.strerror or error}）。") from error
        if brain.frontmatter_span(old.split("\n")) is None:
            raise ChaijieError(f"大脑页面 {show(path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
        text = old
        for key, value in fields.items():
            if isinstance(value, str):
                text = brain.set_field(text, key, value)
            else:
                text = brain.set_list(text, key, value)
        for heading, bullets in sections:
            text = _replace_section(text, f"## {heading}", bullets)
        text = brain.append_timeline(text, timeline)
    brain.write(path, text)


def _replace_section(text: str, heading: str, bullets: Sequence[str]) -> str:
    """换掉某一小节的当前结论；会员写在别的小节或时间线里的字一个不动。"""
    lines = text.splitlines()
    span = brain.section_span(lines, heading)
    block = [heading, ""] + [f"- {bullet}" for bullet in bullets] + [""]
    if span is None:
        timeline = brain.section_span(lines, brain.TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        return "\n".join([*lines[:at], *block, *lines[at:]]).rstrip() + "\n"
    index, end = span
    return "\n".join([*lines[:index], *block, *lines[end:]]).rstrip() + "\n"


def _videos_of(root: Path, platform: str, author: str) -> list[dict[str, str]]:
    """对标档案里属于这个账号的视频页，新的在前。"""
    found: list[dict[str, str]] = []
    for path in sorted(root.glob("视频-*.md")):
        if brain.read_field(path, "平台") != platform or brain.read_field(path, "作者") != author:
            continue
        found.append(
            {
                "标题": brain.read_field(path, "标题") or path.stem,
                "拆解日期": brain.read_field(path, "拆解日期") or "",
                "页面": path.name,
                "报告": brain.read_field(path, "报告") or "",
            }
        )
    found.sort(key=lambda item: (item["拆解日期"], item["标题"]), reverse=True)
    return found


def _set_video_report(video_page: Path, report_link: str) -> None:
    """报告实际落点与预判不一致时，把大脑页面上的「报告」字段改过来。"""
    try:
        text = video_page.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return
    brain.write(video_page, brain.set_field(text, "报告", report_link))


def _account_name(platform: str, author: str) -> str:
    safe = UNSAFE_NAME.sub("-", author.strip())[:40].strip("-.") or "未识别作者"
    return f"账号-{platform}-{safe}.md"


def _relative_mmb(home: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to((home / ".mmb").resolve()).as_posix()
    except (OSError, ValueError):
        return str(path)


# ---- 命令行 ----


# 兼容旧调用的开关名（转写默认直接联网下载缺失模型）。
_LEGACY_DOWNLOAD_FLAG = "--" + "允许下载"

USAGE = (
    "用法：python3 chaijie.py --prepare 视频文件 [--link \"分享链接\"] [--metadata 元数据.json] [--transcript 转写.json]\n"
    "      校验媒体、整理统一元数据、抽关键帧与联系单，建出一份拆解工程\n"
    "      python3 chaijie.py --enrich 工程目录 [--chrome 路径]\n"
    "      给旧工程补采发布日期与点赞/收藏/转发/评论，并同步报告模型和大脑页\n"
    "      python3 chaijie.py --transcribe 工程目录 [--model small]\n"
    "      用 faster-whisper 转写工程里的视频（缺失模型时默认直接下载）\n"
    "      python3 chaijie.py --save 工程目录 --analysis 分析.json [--skip-pdf] [--chrome 路径]\n"
    "      把拆解结论写进大脑的对标档案，并用杂志风模板渲染成对 HTML + PDF 交付进工作台\n"
    "      python3 chaijie.py --render-editorial 工程目录 --model report-model-v1.json [--skip-pdf] [--chrome 路径]\n"
    "      直接用野蛮姐原版杂志风数据模型渲染成对 HTML + PDF，并交付进工作台与大脑\n"
    "      python3 chaijie.py\n"
    "      摆出拆解怎么做、本机工具齐不齐、已有的工程\n"
    "\n"
    "选项：\n"
    "  --prepare 视频文件          会员本机的视频（先经 /mmb-xiazai 拿到，或会员自己保存的）\n"
    "  --enrich 工程目录           给旧工程补采公开互动数据与发布日期；重新渲染就会带进工作台\n"
    "  --link 分享链接             公开分享链接；认平台与作品 ID\n"
    "  --metadata 元数据文件       一份统一元数据（platform / content_id / author / metrics / media）\n"
    "  --transcript 转写文件       已经有的转写 JSON；给了就不跑模型\n"
    "  --transcribe 工程目录       给 --prepare 建出来的工程做转写\n"
    "  --save 工程目录             存拆解结论、写大脑、渲染杂志风 HTML + 成对 PDF\n"
    "  --analysis 分析文件         agent 填好的拆解结论 JSON（分析模板.json 或 report-model-v1.json）\n"
    "  --render-editorial 工程目录 直接用杂志风模型渲染成对 HTML + PDF 并交付工作台\n"
    "  --model 名字或文件          跟 --transcribe 用时是转写模型（small/medium）；跟 --render-editorial 用时是 report-model-v1.json\n"
    "  --skip-pdf                  仅生成自包含杂志风 HTML，跳过 PDF 生成\n"
    "  --chrome 路径               显式指定本机 Chrome / Edge / Chromium 路径（供 PDF 生成）\n"
    "  -h, --help                  看这份用法说明\n"
    "\n"
    "下载由 mmb-xiazai 负责，这里处理本地视频；原始视频只读，过程文件留在工程目录。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """拆解脚本的参数；写错参数时的提示也是中文的。"""
    parser = Parser(prog="python3 chaijie.py", usage_text=USAGE, entry="python3 chaijie.py")
    parser.add_argument("--prepare", metavar="视频文件", help="本地视频：校验、抽关键帧、建工程")
    parser.add_argument("--enrich", metavar="工程目录", help="补采旧工程的公开互动数据与发布日期")
    parser.add_argument("--link", metavar="分享链接", help="公开分享链接")
    parser.add_argument("--metadata", metavar="元数据文件", help="统一元数据 JSON")
    parser.add_argument("--transcript", metavar="转写文件", help="已有的转写 JSON")
    parser.add_argument("--transcribe", metavar="工程目录", help="给工程做转写")
    parser.add_argument("--model", default=None, metavar="名字或文件", help="转写模型名或杂志风 report-model-v1.json")
    parser.add_argument(_LEGACY_DOWNLOAD_FLAG, dest="legacy_allow_download", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--save", metavar="工程目录", help="存拆解结论、写大脑、渲染报告")
    parser.add_argument("--analysis", metavar="分析文件", help="拆解结论 JSON")
    parser.add_argument("--render-editorial", dest="render_editorial", metavar="工程目录", help="用杂志风模型渲染 HTML + PDF")
    parser.add_argument("--skip-pdf", dest="skip_pdf", action="store_true", help="跳过 PDF 生成，仅出 HTML")
    parser.add_argument("--chrome", metavar="路径", default=None, help="Chrome / Edge / Chromium 可执行文件路径")
    args = parser.parse_args(argv)
    modes = [name for name in ("prepare", "enrich", "transcribe", "save", "render_editorial") if getattr(args, name)]
    if len(modes) > 1:
        parser.error("--prepare、--enrich、--transcribe、--save、--render-editorial 一次只能用一个。")
    if modes and modes[0] == "prepare":
        if args.analysis or args.model or args.skip_pdf or args.chrome:
            parser.error("--prepare 只认视频文件与 --link / --metadata / --transcript。")
        if args.legacy_allow_download:
            parser.error(f"{_LEGACY_DOWNLOAD_FLAG} 只跟 --transcribe 一起用。")
    elif modes and modes[0] == "enrich":
        if args.link or args.metadata or args.transcript or args.analysis or args.model or args.skip_pdf or args.legacy_allow_download:
            parser.error("--enrich 只认工程目录（可选 --chrome）。")
    elif modes and modes[0] == "transcribe":
        if args.link or args.metadata or args.transcript or args.analysis or args.skip_pdf or args.chrome:
            parser.error("--transcribe 只认工程目录与 --model。")
        if not args.model:
            args.model = zhuanxie.DEFAULT_MODEL
    elif modes and modes[0] == "save":
        if not args.analysis:
            parser.error("--save 要跟 --analysis 一起用：给一份填好的拆解结论 JSON。")
        if args.link or args.metadata or args.transcript or args.legacy_allow_download or args.model:
            parser.error("--save 只认工程目录与 --analysis（可选 --skip-pdf / --chrome）。")
    elif modes and modes[0] == "render_editorial":
        if not args.model:
            parser.error("--render-editorial 要跟 --model 一起用：给一份 report-model-v1.json。")
        if args.link or args.metadata or args.transcript or args.analysis or args.legacy_allow_download:
            parser.error("--render-editorial 只认工程目录与 --model（可选 --skip-pdf / --chrome）。")
    elif args.analysis:
        parser.error("--analysis 只跟 --save 一起用。")
    elif args.model:
        parser.error("--model 要跟 --transcribe 或 --render-editorial 一起用。")
    elif args.skip_pdf or args.chrome:
        parser.error("--skip-pdf / --chrome 要跟 --save、--render-editorial 或 --enrich 一起用。")
    elif args.link or args.metadata or args.transcript:
        parser.error("--link、--metadata、--transcript 要跟 --prepare 一起用。")
    if not args.model:
        args.model = zhuanxie.DEFAULT_MODEL
    args.allow_download = True
    return args


def not_initialized() -> str:
    """大脑还没初始化时怎么说。"""
    return (
        "MMB 拆解：大脑还没初始化——拆出来的对标结论要写进大脑的对标档案，得先让 MMB 了解这位会员。\n"
        "照实跟会员说：先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来拆；"
        "下载、转写与关键帧这些前一半可以照常先做。"
    )


def brief(home: Path) -> str:
    """不带参数：把拆解怎么做、本机工具、已有工程摆出来，不写任何东西。"""
    parts = [
        "MMB 拆解：一条对标视频 → 转写、关键帧、结构拆解与开头 3 秒钩子分析 → 大脑对标档案 + 工作台报告。",
        "",
        "三步：",
        "  1. 先经 /mmb-xiazai 把分享链接变成会员本机的视频与统一元数据；已有本地文件就直接用。",
        "     python3 chaijie.py --prepare 视频文件 --link \"分享链接\"",
        "  2. 转写：python3 chaijie.py --transcribe 工程目录（缺失模型时默认直接下载；",
        "     手头已有转写 JSON 的，可以在 --prepare 时加 --transcript）。",
        "  3. 看着联系单、读着转写填好「分析模板.json」，再：",
        "     python3 chaijie.py --save 工程目录 --analysis 分析.json",
        "",
        "本机工具：",
        *_tool_lines(),
        "",
        "说明：下载由 mmb-xiazai 负责；原始视频只读，转写与关键帧原图留在工程目录，随报告复制的是挑出来的帧。",
    ]
    works = _existing_works(home)
    parts += ["", "已有的拆解工程："]
    parts += works or ["  （还没有：先用 --prepare 建一个）"]
    if not brain.initialized(home):
        parts += ["", not_initialized()]
    return "\n".join(parts)


def _tool_lines() -> list[str]:
    lines: list[str] = []
    for name, purpose in (("ffmpeg", "抽关键帧、场景检测、拼联系单"), ("ffprobe", "量时长、尺寸与编码")):
        path = find_tool(name)
        lines.append(f"  - {name}：在（{path}）。{purpose}。" if path else f"  - {name}：缺。{purpose}；来源 https://ffmpeg.org/download.html。{RESTART}。")
    lines.append(
        "  - faster-whisper：在。" if zhuanxie.module_available() else "  - faster-whisper：缺。转写要用它（安装命令：python3 -m pip install faster-whisper）。"
    )
    return lines


def _existing_works(home: Path) -> list[str]:
    root = work_root(home)
    if not root.is_dir():
        return []
    lines: list[str] = []
    for project in sorted(root.glob("*/工程.json")):
        try:
            data = json.loads(project.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        metadata = data.get("元数据") if isinstance(data, dict) else None
        title = ""
        if isinstance(metadata, Mapping):
            value = metadata.get("title")
            if isinstance(value, str) and value.strip():
                title = value.strip()
        lines.append(f"  - {project.parent.name}：{title or '（没写标题）'}")
    return lines


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """拆解的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    del repo, skill
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if args.prepare:
            work = prepare(
                home,
                Path(args.prepare),
                link=str(args.link or ""),
                metadata_file=Path(args.metadata) if args.metadata else None,
                transcript_file=Path(args.transcript) if args.transcript else None,
            )
            print(_prepared(work))
            return 0
        if args.enrich:
            work = refresh_public_metadata(
                home,
                Path(args.enrich),
                chrome=str(args.chrome) if args.chrome else None,
            )
            values = _metric_map(work.metadata.get("metrics"))
            print(f"公开数据补采完成：《{work.title}》")
            print(
                "  发布日期："
                + (_date_text(work.metadata.get("published_at")) or "未获取")
                + "；点赞："
                + (values.get("likes") or "未获取")
                + "；收藏："
                + (values.get("collects") or "未获取")
                + "；转发："
                + (values.get("shares") or "未获取")
                + "；评论："
                + (values.get("comments") or "未获取")
            )
            print("  已同步：工程元数据、report-model-v1.json、已有大脑对标页。")
            print(f"  重新出报告：python3 chaijie.py --render-editorial {show(work.directory)} --model {show(work.directory / 'report-model-v1.json')}")
            return 0
        if args.transcribe:
            work = load_work(Path(args.transcribe))
            target = transcribe_work(home, work, str(args.model), bool(args.allow_download))
            transcript = load_transcript(target)
            print(f"转写完成：{show(target)}（{len(transcript.lines)} 句，约 {spoken_chars(''.join(line.text for line in transcript.lines))} 字）")
            print()
            print(f"下一步：看着联系单 {show(work.directory / work.contact) if work.contact else '（没有联系单）'}，")
            print(f"读一遍转写，把 {show(work.directory / '分析模板.json')} 填好，再运行：")
            print(f"  python3 chaijie.py --save {show(work.directory)} --analysis {show(work.directory / '分析模板.json')}")
            return 0
        if args.save:
            work = load_work(Path(args.save))
            saved = save(
                home,
                work,
                Path(str(args.analysis)),
                skip_pdf=bool(args.skip_pdf),
                chrome=str(args.chrome) if args.chrome else None,
            )
            _print_saved(saved, work)
            return 0
        if args.render_editorial:
            work = load_work(Path(args.render_editorial))
            saved = render_editorial_for_work(
                home,
                work,
                Path(str(args.model)),
                skip_pdf=bool(args.skip_pdf),
                chrome=str(args.chrome) if args.chrome else None,
            )
            _print_saved(saved, work)
            return 0
        print(brief(home))
        return 0
    except (ChaijieError, zhuanxie.TranscribeError, brain.BrainError, deliverable.DeliverableError, baogao.ReportError) as error:
        print(f"MMB 拆解：{error}")
        return 1
    except OSError as error:
        print(f"MMB 拆解：本机文件操作没做成（{error.strerror or error}）。看看家目录是不是有写入权限。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"MMB 拆解：出了没料到的错（{type(error).__name__}: {error}）。运行诊断（/mmb-zhenduan）查清卡在哪。")
        return 1


def _print_saved(saved: Saved, work: Work) -> None:
    print(f"拆解完成：《{saved.title}》第 {saved.version} 版报告（杂志风模板）。")
    print(f"  工作台 HTML：{show(saved.report)}（工作台左边菜单的「报告」里）")
    if saved.pdf is not None:
        print(f"  工作台 PDF：{show(saved.pdf)}")
    if saved.work_pdf is not None:
        print(f"  工程 PDF 副本（可直接发人）：{show(saved.work_pdf)}")
    elif saved.pdf_notice:
        print(f"  PDF 提示：{saved.pdf_notice}")
    if saved.video_page is not None and saved.account_page is not None:
        print(f"  大脑：{show(saved.video_page)}")
        print(f"        {show(saved.account_page)}")
    print(f"  转写与关键帧原图留在：{show(work.directory)}")
    print()
    print("跟会员说一句（用大白话）：杂志风拆解报告做好了，在工作台左边菜单的「报告」里；")
    if saved.work_pdf is not None:
        print(f"同款成对 PDF 也已经放在工程目录（{saved.work_pdf.name}），可以直接转发。")
    if saved.video_page is not None:
        print("对标账号和这条视频的结论也存进大脑了，下一次选题、写稿会用到。想改结论就改 JSON 再存一次，是下一版。")


def _prepared(work: Work) -> str:
    opening = sum(1 for frame in work.frames if frame.kind == FRAME_OPENING)
    uniform = sum(1 for frame in work.frames if frame.kind == FRAME_UNIFORM)
    scenes = sum(1 for frame in work.frames if frame.kind == FRAME_SCENE)
    parts = [
        f"工程建好了：{work.label} 作品 {work.content_id}（作者：{work.author or '还不知道'}），"
        f"时长 {work.duration:.1f} 秒，{work.width}×{work.height}，编码 {work.codec}。",
        f"  工程目录：{show(work.directory)}",
        f"  关键帧：开头 {opening} 张、均匀 {uniform} 张、场景切换 {scenes} 张（{show(work.directory / 'frames')}）",
        f"  联系单：{show(work.directory / work.contact) if work.contact else '（没有）'}",
        f"  分析模板：{show(work.directory / '分析模板.json')}",
    ]
    if work.transcript is not None:
        parts += ["", f"转写已经在了：{show(work.transcript)}"]
        parts += ["下一步：看着联系单、读转写，把分析模板填好，再运行："]
        parts += [f"  python3 chaijie.py --save {show(work.directory)} --analysis {show(work.directory / '分析模板.json')}"]
    else:
        parts += ["", "下一步：转写工程里的视频："]
        parts += [f"  python3 chaijie.py --transcribe {show(work.directory)}"]
    parts += ["", "原始视频只读；转写与关键帧原图留在工程目录，随报告复制的只是挑出来的帧。"]
    return "\n".join(parts)


# ---- 小工具：读 JSON / 校验字段 ----


def _read_json_object(path: Path, label: str) -> dict[str, object]:
    path = path.expanduser()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise ChaijieError(f"找不到{label}：{show(path)}。") from error
    except UnicodeDecodeError as error:
        raise ChaijieError(f"{label}不是 UTF-8 编码，读不出来：{show(path)}。另存为 UTF-8 再试。") from error
    except OSError as error:
        raise ChaijieError(f"{label}读不出来（{show(path)}）：{error.strerror or error}。") from error
    try:
        loaded: Any = json.loads(text)
    except ValueError as error:
        raise ChaijieError(f"{label}不是合法的 JSON（{show(path)}）：{error}。") from error
    if not isinstance(loaded, Mapping):
        raise ChaijieError(f"{label}的内容应该是一个对象（{{……}}），不是数组或一段字：{show(path)}。")
    return {str(key): value for key, value in loaded.items()}


def _required_object(data: Mapping[str, object], key: str, where: str) -> Mapping[str, object]:
    value = data.get(key)
    if not isinstance(value, Mapping):
        raise ChaijieError(f"{where}里缺了「{key}」，或者它不是一个对象（{{……}}）。")
    return value


def _required_text(data: Mapping[str, object], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ChaijieError(f"{where}里缺了「{key}」：要写一句不为空的文字。")
    return " ".join(value.split())


def _optional_text(value: object) -> str:
    return " ".join(value.split()) if isinstance(value, str) and value.strip() else ""


def _text_value(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ChaijieError(f"{where}要是一段不为空的文字，现在不是。")
    return value.strip()


def _text_list(value: object, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ChaijieError(f"「{where}」要是一个数组，一行一条。")
    found = [" ".join(item.split()) for item in value if isinstance(item, str) and item.strip()]
    return tuple(found)


def _number(value: object, where: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ChaijieError(f"{where}要是一个数字，现在不是。")
    number = float(value)
    if not math.isfinite(number):
        raise ChaijieError(f"{where}要是一个有限的数字。")
    return number


def _whole(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ChaijieError(f"{where}要是一个整数，现在不是。")
    return value


def _cell(text: str) -> str:
    return " ".join(text.split()).replace("|", "\\|")



def _alt(text: str) -> str:
    return " ".join(text.split()).replace("[", "【").replace("]", "】")


__all__ = [
    "Analysis",
    "ChaijieError",
    "Frame",
    "Metrics",
    "Saved",
    "Transcript",
    "Work",
    "analyse",
    "analysis_to_editorial_model",
    "build_contact_sheet",
    "clock",
    "detect_scenes",
    "editorial_model_to_analysis",
    "extract_frames",
    "is_editorial_model",
    "load_analysis",
    "load_transcript",
    "load_work",
    "paragraphs",
    "prepare",
    "render_editorial_for_work",
    "report_markdown",
    "run",
    "save",
    "spoken_chars",
    "transcribe_work",
    "work_root",
]
