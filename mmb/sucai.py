"""素材库：把会员的素材资产化，存进 `~/.mmb/brain/sucai/`（票 39、57）。

支持五类素材：视频（mp4/mov/...）、图片（jpg/png/webp/heic/...）、音频（mp3/wav/m4a/flac/...）、
文本（txt/md/srt/...）、文档（pdf/doc/docx）。每条素材一个资产目录（`sucai/<编号>/`）：
- 视频：抽声音（`audio.wav`）、转写（`transcript.json`）、抽 3–5 帧（`frames/`）并拼联系单（`联系单.jpg`）；
- 图片：记 EXIF（拍摄时间、厂商/型号、GPS、宽×高），出一张缩略图（`thumbnail.jpg`）；
- 音频：抽声音、转写；
- 文本：读入正文（`text.txt`），记字数与摘要；
- 文档：识别 PDF / Word（doc、docx）并记原文件与基本属性；正文由 agent 读出来，经 describe 写进摘要、正文、描述与标签；
- 每条都写资产页（`main.md`，大脑页面约定：frontmatter + 当前结论 + 只追加时间线）。

agent 看完图/帧/转写/文档后，用 `describe <编号> --描述 ... --标签 早餐,美食`（文档还可带
`--摘要 ... --正文 ...`）写回描述、标签、摘要与正文；
`search <词>` 在标签、描述、摘要、转写文字（以及正文）里匹配，返回素材编号与原文件路径。
同一原文件重复扫描直接复用已有资产，不重复建档、不重复转写。
素材很多时：先处理最近 N 条（默认 3 条），其余写进队列 `sucai/queue.json` 排队待处理，`queue` 子命令接着处理。

默认只抽声音（ffmpeg）；听写质量差、或会员显式要求时才做人声分离（demucs），没装就清楚降级提示，不静默。
只用 Python 标准库；ffmpeg / ffprobe / demucs 通过本机外部命令调用。
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Literal, cast

from . import brain
from .links import show
from .tools import find_tool

# 转写器的形状：给它（抽出的声音、模型名、专名表），拿回转写结果（zhuanxie.transcribe 返回的那一种）。
Transcriber = Callable[[Path, str, list[str]], dict[str, Any]]

# 素材库在大脑里的目录。
SUCAI = "sucai"
# 队列文件：批量导入时还没轮到的素材排在这里。
QUEUE = "queue.json"
# 一个资产目录里固定的文件。
AUDIO_NAME = "audio.wav"
TRANSCRIPT_NAME = "transcript.json"
PAGE_NAME = "main.md"
THUMBNAIL_NAME = "thumbnail.jpg"
TEXT_NAME = "text.txt"
FRAMES_DIR = "frames"
SHEET_NAME = "联系单.jpg"

# 五类素材的中文类型名。
KIND_VIDEO = "视频"
KIND_IMAGE = "图片"
KIND_AUDIO = "音频"
KIND_TEXT = "文本"
KIND_DOCUMENT = "文档"

# 认得的扩展名（小写、不带点）。
VIDEO_EXTENSIONS = frozenset({"mp4", "mov", "mkv", "avi", "flv", "webm", "m4v", "wmv", "3gp", "mts", "m2ts"})
IMAGE_EXTENSIONS = frozenset({"jpg", "jpeg", "png", "webp", "heic", "heif", "bmp", "gif", "tif", "tiff"})
AUDIO_EXTENSIONS = frozenset({"mp3", "wav", "m4a", "flac", "aac", "ogg", "wma", "opus"})
TEXT_EXTENSIONS = frozenset({"txt", "md", "markdown", "srt", "vtt"})
DOCUMENT_EXTENSIONS = frozenset({"pdf", "doc", "docx"})
ALL_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS | AUDIO_EXTENSIONS | TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS

EXTENSION_KIND: dict[str, str] = {
    **{extension: KIND_VIDEO for extension in VIDEO_EXTENSIONS},
    **{extension: KIND_IMAGE for extension in IMAGE_EXTENSIONS},
    **{extension: KIND_AUDIO for extension in AUDIO_EXTENSIONS},
    **{extension: KIND_TEXT for extension in TEXT_EXTENSIONS},
    **{extension: KIND_DOCUMENT for extension in DOCUMENT_EXTENSIONS},
}

# 文档格式的中文名字（写进资产页，给会员和 agent 看）。
DOCUMENT_FORMAT_LABEL = {"pdf": "PDF", "docx": "Word（docx）", "doc": "Word（doc）"}
OLE_HEADER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# 一次批量导入，先处理最近这么几条；其余的进队列。
DEFAULT_FIRST = 3

# 转写里词的平均把握低于这条线，就算「听写质量差」：提示可以开人声分离再转一次。
LOW_CONFIDENCE = 0.6

# 视频抽帧：短、中、长各取 3、4、5 帧；取 3–5 之间，均匀撒在片子里。
FRAME_MIN = 3
FRAME_MAX = 5

# 图片元数据只读文件开头这么多字节（EXIF/尺寸都在开头；大图不整个读进内存）。
IMAGE_HEAD_BYTES = 8 * 1024 * 1024

# 文本摘要最多留这么多个字。
SUMMARY_CHARS = 100

_OUTPUT: list[str] = []  # main() 走这里攒要说的话；测试里经 last_output() 看


class SucaiError(Exception):
    """素材资产化做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Record:
    """一条已经资产化的素材：编号、原文件、抽出的声音、转写、资产页、时长、听写质量、是不是复用的。"""

    identifier: str
    source: Path
    audio: Path
    transcript: Path
    page: Path
    duration: float
    low_confidence: bool
    reused: bool
    kind: str = KIND_VIDEO
    title: str = ""
    thumbnail: Path | None = None
    sheet: Path | None = None
    frames: tuple[Path, ...] = ()
    text_content: Path | None = None


@dataclass(frozen=True)
class Report:
    """一趟批量导入或队列处理的结果：成了几条、哪几条、几条不见了、几条没做成。"""

    done: int
    imported: tuple[Path, ...] = ()
    missing: int = 0
    failed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Probe:
    """ffprobe 量出来的一条音视频：时长（秒）、有没有声音轨、画面尺寸、帧率。"""

    duration: float
    has_audio: bool
    width: int = 0
    height: int = 0
    fps: str = ""
    has_video: bool = False


@dataclass(frozen=True)
class Exif:
    """图片 EXIF 里能读到的拍摄属性：拍摄时间、厂商/型号、GPS 经纬度、像素尺寸。"""

    shot_time: str = ""
    make: str = ""
    model: str = ""
    latitude: float | None = None
    longitude: float | None = None
    width: int = 0
    height: int = 0

    @property
    def device(self) -> str:
        """厂商 + 型号；型号里已经带着厂商名时只写型号。"""
        if self.make and self.model:
            if self.make.casefold() in self.model.casefold():
                return self.model
            return f"{self.make} {self.model}"
        return self.make or self.model

    @property
    def location(self) -> str:
        """GPS 位置（纬度, 经度）；没有返回空字符串。"""
        if self.latitude is None or self.longitude is None:
            return ""
        return f"{self.latitude:.6f}, {self.longitude:.6f}"


@dataclass(frozen=True)
class Hit:
    """搜索命中的一条素材：编号、原文件路径、类型、标题、命中在哪几处（标签/描述/转写/正文）。"""

    identifier: str
    path: Path
    kind: str
    title: str
    matched: tuple[str, ...] = ()


def root(home: Path) -> Path:
    """素材库的目录。"""
    return brain.folder(home) / SUCAI


def queue_path(home: Path) -> Path:
    """队列文件的位置。"""
    return root(home) / QUEUE


def last_output() -> str:
    """main() 最近一次攒下的话（测试用）。"""
    return "\n".join(_OUTPUT)


def kind_of(path: Path) -> str | None:
    """按扩展名认这条素材是哪一类；认不得返回 None。"""
    return EXTENSION_KIND.get(path.suffix.lower().lstrip("."))


def identifier_of(source: Path) -> str:
    """一条素材的编号：按它的绝对路径取一段哈希，路径不动编号就不变。"""
    digest = hashlib.sha1(str(source.resolve()).encode("utf-8")).hexdigest()[:10]
    return f"sp-{digest}"


def asset_folder(home: Path, identifier: str) -> Path:
    """一个编号对应的资产目录。"""
    return root(home) / identifier


def find_asset(home: Path, source: Path) -> Path | None:
    """这条素材资产化过没有：返回它的资产目录，没有（或还没建完资产页）返回 None。"""
    folder = asset_folder(home, identifier_of(source))
    return folder if (folder / PAGE_NAME).is_file() else None


def _find_files(folder: Path, extensions: frozenset[str]) -> list[Path]:
    """一个文件夹里指定扩展名的全部文件（含嵌套），按修改时间新的在前。"""
    found: list[Path] = []
    try:
        walker = sorted(folder.rglob("*"))
    except OSError as error:
        raise SucaiError(f"素材文件夹 {show(folder)} 看不了（{error.strerror or error}）。") from error
    for path in walker:
        try:
            if path.is_file() and not path.is_symlink() and path.suffix.lower().lstrip(".") in extensions:
                found.append(path)
        except OSError:
            continue
    found.sort(key=lambda path: (_mtime(path), str(path)), reverse=True)
    return found


def find_videos(folder: Path) -> list[Path]:
    """一个文件夹里的全部视频（含嵌套），按修改时间新的在前。"""
    return _find_files(folder, VIDEO_EXTENSIONS)


def find_materials(folder: Path) -> list[Path]:
    """一个文件夹里的全部素材（视频/图片/音频/文本，含嵌套），按修改时间新的在前。"""
    return _find_files(folder, ALL_EXTENSIONS)


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


# ---- ffprobe：音视频属性 ----


def _format_fps(raw: str) -> str:
    """把 ffprobe 的 `25/1` 这类帧率写成人看的样子（25、29.97）。"""
    text = raw.strip()
    if not text or text in ("0/0", "0"):
        return ""
    try:
        if "/" in text:
            numerator, denominator = text.split("/", 1)
            rate = float(numerator) / float(denominator)
        else:
            rate = float(text)
    except (ValueError, ZeroDivisionError):
        return ""
    if rate <= 0:
        return ""
    rounded = round(rate, 2)
    return f"{rounded:g}"


def probe(source: Path) -> Probe:
    """用 ffprobe 量一条音视频：时长、有没有声音轨、画面尺寸与帧率。量不了说清楚原因。"""
    ffprobe = find_tool("ffprobe")
    if ffprobe is None:
        raise SucaiError(
            "这台机器上找不到 ffprobe（量素材信息的工具，跟 ffmpeg 一起装）。"
            "先装好 ffmpeg，再运行一次刚才的命令。"
        )
    done = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(source)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(f"这条素材读不出来（ffprobe 说：\n{tail}\n）。看看它是不是坏的。")
    try:
        parsed: Any = json.loads(done.stdout)
    except ValueError as error:
        raise SucaiError("这条素材读不出来（ffprobe 的输出看不懂）。") from error
    info = cast(dict[str, Any], parsed) if isinstance(parsed, dict) else {}
    streams = info.get("streams", [])
    if not isinstance(streams, list):
        streams = []
    picture = next(
        (stream for stream in streams if isinstance(stream, dict) and stream.get("codec_type") == "video"),
        None,
    )
    has_audio = any(isinstance(stream, dict) and stream.get("codec_type") == "audio" for stream in streams)
    duration = 0.0
    format_info = info.get("format", {})
    if isinstance(format_info, dict):
        try:
            duration = float(format_info.get("duration", 0.0) or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
    width = height = 0
    fps = ""
    if isinstance(picture, dict):
        try:
            raw_width = int(picture.get("width", 0) or 0)
            raw_height = int(picture.get("height", 0) or 0)
        except (TypeError, ValueError):
            raw_width = raw_height = 0
        rotation = 0
        side_data = picture.get("side_data_list", [])
        if isinstance(side_data, list):
            for side in side_data:
                if isinstance(side, dict) and "rotation" in side:
                    try:
                        rotation = int(float(side["rotation"]))
                    except (TypeError, ValueError):
                        rotation = 0
        tags = picture.get("tags", {})
        if not rotation and isinstance(tags, dict) and "rotate" in tags:
            try:
                rotation = int(float(tags["rotate"]))
            except (TypeError, ValueError):
                rotation = 0
        swapped = abs(rotation) in (90, 270)
        width, height = (raw_height, raw_width) if swapped else (raw_width, raw_height)
        raw_rate = picture.get("avg_frame_rate") or picture.get("r_frame_rate") or ""
        if isinstance(raw_rate, str):
            fps = _format_fps(raw_rate)
    return Probe(
        duration=round(duration, 3),
        has_audio=has_audio,
        width=width,
        height=height,
        fps=fps,
        has_video=picture is not None,
    )


# ---- 图片：尺寸、无依赖 EXIF 解析、缩略图 ----


_JPEG_SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_EXIF_HEADER = b"Exif\x00\x00"
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _jpeg_dimensions(data: bytes) -> tuple[int, int]:
    index = 2
    length = len(data)
    while index + 1 < length:
        if data[index] != 0xFF:
            index += 1
            continue
        while index < length and data[index] == 0xFF:
            index += 1
        if index >= length:
            break
        marker = data[index]
        index += 1
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if marker in (0xD9, 0xDA):
            break
        if index + 2 > length:
            break
        segment_length = int.from_bytes(data[index : index + 2], "big")
        if segment_length < 2:
            break
        payload = index + 2
        if marker in _JPEG_SOF_MARKERS and payload + 5 <= length:
            height = int.from_bytes(data[payload + 1 : payload + 3], "big")
            width = int.from_bytes(data[payload + 3 : payload + 5], "big")
            if width > 0 and height > 0:
                return width, height
        index += segment_length
    return 0, 0


def _webp_dimensions(data: bytes) -> tuple[int, int]:
    offset = 12
    length = len(data)
    while offset + 8 <= length:
        kind = data[offset : offset + 4]
        size = int.from_bytes(data[offset + 4 : offset + 8], "little")
        payload = offset + 8
        if payload + size > length:
            break
        if kind == b"VP8X" and size >= 10:
            width = int.from_bytes(data[payload + 4 : payload + 7], "little") + 1
            height = int.from_bytes(data[payload + 7 : payload + 10], "little") + 1
            return width, height
        if kind == b"VP8 " and size >= 10 and data[payload + 3 : payload + 6] == b"\x9d\x01\x2a":
            width = int.from_bytes(data[payload + 6 : payload + 8], "little") & 0x3FFF
            height = int.from_bytes(data[payload + 8 : payload + 10], "little") & 0x3FFF
            if width and height:
                return width, height
        if kind == b"VP8L" and size >= 5 and data[payload] == 0x2F:
            bits = int.from_bytes(data[payload + 1 : payload + 5], "little")
            width = (bits & 0x3FFF) + 1
            height = ((bits >> 14) & 0x3FFF) + 1
            return width, height
        offset = payload + size + (size & 1)
    return 0, 0


def _heic_dimensions(data: bytes) -> tuple[int, int]:
    start = 0
    while True:
        at = data.find(b"ispe", start)
        if at < 0:
            return 0, 0
        if at + 16 <= len(data):
            width = int.from_bytes(data[at + 8 : at + 12], "big")
            height = int.from_bytes(data[at + 12 : at + 16], "big")
            if 0 < width <= 20000 and 0 < height <= 20000:
                return width, height
        start = at + 4


def _image_dimensions(data: bytes) -> tuple[int, int]:
    if data[:2] == b"BM" and len(data) >= 26:
        width = int.from_bytes(data[18:22], "little", signed=True)
        height = int.from_bytes(data[22:26], "little", signed=True)
        return abs(width), abs(height)
    if data[:8] == _PNG_SIGNATURE and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:6] in (b"GIF87a", b"GIF89a") and len(data) >= 10:
        return int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return _webp_dimensions(data)
    if data[:2] == b"\xff\xd8":
        return _jpeg_dimensions(data)
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return _heic_dimensions(data)
    return 0, 0


def _png_exif_chunk(data: bytes) -> bytes | None:
    index = 8
    length = len(data)
    while index + 8 <= length:
        chunk_length = int.from_bytes(data[index : index + 4], "big")
        kind = data[index + 4 : index + 8]
        start = index + 8
        end = start + chunk_length
        if end > length:
            break
        if kind == b"eXIf":
            return data[start:end]
        if kind == b"IEND":
            break
        index = end + 4  # 跳过 CRC
    return None


def _jpeg_exif_tiff(data: bytes) -> bytes | None:
    index = 2
    length = len(data)
    while index + 1 < length:
        if data[index] != 0xFF:
            index += 1
            continue
        while index < length and data[index] == 0xFF:
            index += 1
        if index >= length:
            break
        marker = data[index]
        index += 1
        if marker in (0x01, 0xD8) or 0xD0 <= marker <= 0xD7:
            continue
        if marker in (0xD9, 0xDA):
            break
        if index + 2 > length:
            break
        segment_length = int.from_bytes(data[index : index + 2], "big")
        if segment_length < 2:
            break
        payload = data[index + 2 : index + segment_length]
        if marker == 0xE1 and payload.startswith(_EXIF_HEADER):
            return payload[len(_EXIF_HEADER) :]
        index += segment_length
    return None


def _exif_tiff(data: bytes) -> bytes | None:
    """从文件头里取出 TIFF 结构的 EXIF 数据（JPEG APP1 / PNG eXIf / 裸 TIFF）。"""
    if data[:2] in (b"II", b"MM"):
        return data
    if data.startswith(_EXIF_HEADER):
        return data[len(_EXIF_HEADER) :]
    if data[:8] == _PNG_SIGNATURE:
        return _png_exif_chunk(data)
    if data[:2] == b"\xff\xd8":
        return _jpeg_exif_tiff(data)
    return None


Endian = Literal["little", "big"]


_TYPE_SIZES: dict[int, int] = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


@dataclass(frozen=True)
class _IfdEntry:
    typ: int
    count: int
    at: int  # 4 字节值/偏移字段在 TIFF 里的位置


def _parse_ifd(tiff: bytes, endian: Endian, offset: int) -> dict[int, _IfdEntry]:
    if offset <= 0 or offset + 2 > len(tiff):
        return {}
    count = int.from_bytes(tiff[offset : offset + 2], endian)
    entries: dict[int, _IfdEntry] = {}
    position = offset + 2
    for _ in range(min(count, 512)):
        if position + 12 > len(tiff):
            break
        tag = int.from_bytes(tiff[position : position + 2], endian)
        typ = int.from_bytes(tiff[position + 2 : position + 4], endian)
        number = int.from_bytes(tiff[position + 4 : position + 8], endian)
        entries[tag] = _IfdEntry(typ=typ, count=number, at=position + 8)
        position += 12
    return entries


def _entry_raw(tiff: bytes, endian: Endian, entry: _IfdEntry) -> bytes | None:
    size = _TYPE_SIZES.get(entry.typ)
    if size is None or entry.count <= 0:
        return None
    total = size * entry.count
    if total <= 4:
        raw = tiff[entry.at : entry.at + total]
    else:
        offset = int.from_bytes(tiff[entry.at : entry.at + 4], endian)
        if offset < 0 or offset + total > len(tiff):
            return None
        raw = tiff[offset : offset + total]
    return raw if len(raw) == total else None


def _entry_text(tiff: bytes, endian: Endian, entry: _IfdEntry | None) -> str:
    if entry is None or entry.typ != 2:
        return ""
    raw = _entry_raw(tiff, endian, entry)
    if raw is None:
        return ""
    return raw.split(b"\x00", 1)[0].decode("ascii", "ignore").strip()


def _entry_numbers(tiff: bytes, endian: Endian, entry: _IfdEntry | None) -> list[float]:
    if entry is None or entry.typ not in (1, 3, 4, 5, 6, 7, 8, 9, 10):
        return []
    raw = _entry_raw(tiff, endian, entry)
    if raw is None:
        return []
    values: list[float] = []
    if entry.typ in (1, 6, 7):
        values = [float(byte) for byte in raw]
    elif entry.typ in (3, 8):
        signed = entry.typ == 8
        for index in range(entry.count):
            chunk = raw[index * 2 : index * 2 + 2]
            if len(chunk) < 2:
                break
            values.append(float(int.from_bytes(chunk, endian, signed=signed)))
    elif entry.typ in (4, 9):
        signed = entry.typ == 9
        for index in range(entry.count):
            chunk = raw[index * 4 : index * 4 + 4]
            if len(chunk) < 4:
                break
            values.append(float(int.from_bytes(chunk, endian, signed=signed)))
    elif entry.typ in (5, 10):
        signed = entry.typ == 10
        for index in range(entry.count):
            chunk = raw[index * 8 : index * 8 + 8]
            if len(chunk) < 8:
                break
            numerator = int.from_bytes(chunk[:4], endian, signed=signed)
            denominator = int.from_bytes(chunk[4:], endian, signed=signed)
            values.append(float(numerator) / float(denominator) if denominator else 0.0)
    return values


def _text_of(tiff: bytes, endian: Endian, entries: Mapping[int, _IfdEntry], tag: int) -> str:
    return _entry_text(tiff, endian, entries.get(tag))


def _numbers_of(tiff: bytes, endian: Endian, entries: Mapping[int, _IfdEntry], tag: int) -> list[float]:
    return _entry_numbers(tiff, endian, entries.get(tag))


def _offset_of(tiff: bytes, endian: Endian, entries: Mapping[int, _IfdEntry], tag: int) -> int:
    values = _numbers_of(tiff, endian, entries, tag)
    return int(values[0]) if values else 0


def _normalize_datetime(value: str) -> str:
    text = value.strip()
    if not text:
        return ""
    match = re.match(r"^(\d{4})[:/-](\d{2})[:/-](\d{2})[ T](\d{2}:\d{2}:\d{2})", text)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)} {match.group(4)}"
    return text


def _gps_coordinate(values: Sequence[float]) -> float | None:
    if len(values) < 3:
        return None
    return values[0] + values[1] / 60.0 + values[2] / 3600.0


def parse_exif(data: bytes) -> Exif:
    """从图片文件头里读 EXIF：拍摄时间、厂商/型号、GPS、像素尺寸。读不到就返回空 Exif，不报错。"""
    tiff = _exif_tiff(data)
    if tiff is None or len(tiff) < 8:
        return Exif()
    order = tiff[:2]
    endian: Endian
    if order == b"II":
        endian = "little"
    elif order == b"MM":
        endian = "big"
    else:
        return Exif()
    try:
        if int.from_bytes(tiff[2:4], endian) != 42:
            return Exif()
        ifd0_offset = int.from_bytes(tiff[4:8], endian)
        ifd0 = _parse_ifd(tiff, endian, ifd0_offset)
        exif_ifd = _parse_ifd(tiff, endian, _offset_of(tiff, endian, ifd0, 0x8769))
        gps_ifd = _parse_ifd(tiff, endian, _offset_of(tiff, endian, ifd0, 0x8825))
    except (IndexError, ValueError):
        return Exif()

    make = _text_of(tiff, endian, ifd0, 0x010F)
    model = _text_of(tiff, endian, ifd0, 0x0110)
    shot_raw = (
        _text_of(tiff, endian, exif_ifd, 0x9003)
        or _text_of(tiff, endian, exif_ifd, 0x9004)
        or _text_of(tiff, endian, ifd0, 0x0132)
    )
    width_values = _numbers_of(tiff, endian, exif_ifd, 0xA002) or _numbers_of(tiff, endian, ifd0, 0xA002)
    height_values = _numbers_of(tiff, endian, exif_ifd, 0xA003) or _numbers_of(tiff, endian, ifd0, 0xA003)
    width = int(width_values[0]) if width_values else 0
    height = int(height_values[0]) if height_values else 0

    latitude: float | None = None
    longitude: float | None = None
    if gps_ifd:
        lat_values = _numbers_of(tiff, endian, gps_ifd, 0x0002)
        lon_values = _numbers_of(tiff, endian, gps_ifd, 0x0004)
        raw_lat = _gps_coordinate(lat_values)
        raw_lon = _gps_coordinate(lon_values)
        if raw_lat is not None and raw_lon is not None:
            if _text_of(tiff, endian, gps_ifd, 0x0001).upper().startswith("S"):
                raw_lat = -raw_lat
            if _text_of(tiff, endian, gps_ifd, 0x0003).upper().startswith("W"):
                raw_lon = -raw_lon
            latitude, longitude = raw_lat, raw_lon
    return Exif(
        shot_time=_normalize_datetime(shot_raw),
        make=make,
        model=model,
        latitude=latitude,
        longitude=longitude,
        width=width,
        height=height,
    )


def read_image_metadata(image: Path) -> tuple[int, int, Exif]:
    """读一张图片的宽×高与 EXIF；读不出来或不认识的格式就当没有，不报错。"""
    try:
        with image.open("rb") as handle:
            data = handle.read(IMAGE_HEAD_BYTES)
    except OSError:
        return 0, 0, Exif()
    width, height = _image_dimensions(data)
    exif = parse_exif(data)
    if (width <= 0 or height <= 0) and exif.width > 0 and exif.height > 0:
        width, height = exif.width, exif.height
    return width, height, exif


def make_thumbnail(image: Path, target: Path) -> bool:
    """给图片出一张 480 宽以内的缩略图；没装 ffmpeg 或转不出来返回 False，不报错。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(image),
            "-vf",
            "scale=480:-2:force_original_aspect_ratio=decrease",
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(target),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not target.is_file():
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    return True


# ---- 抽声音、转写、人声分离 ----


def extract_audio(source: Path, wav: Path) -> None:
    """把音视频里的声音抽成 16k 单声道 wav（转写要的形状）。原始素材只读。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise SucaiError(
            "这台机器上找不到 ffmpeg（抽声音的工具）。"
            "先装好 ffmpeg（Windows 上装完把 AI 软件关了重开），再运行一次刚才的命令。"
        )
    done = subprocess.run(
        [ffmpeg, "-hide_banner", "-y", "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not wav.is_file():
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(f"抽声音没做成（ffmpeg 说：\n{tail}\n）。看看这条素材是不是坏的。")


def separate_vocals(wav: Path, out_wav: Path) -> Path:
    """人声分离（demucs）：把 wav 里的人声提出来。没装 demucs 就清楚降级提示，不静默。"""
    demucs = find_tool("demucs")
    if demucs is None:
        raise SucaiError(
            "你要求做人声分离（把背景音滤掉再转写），但这台机器上还没装 demucs。\n"
            "  安装办法：python3 -m pip install demucs（Windows 上把 python3 换成 py；要联网，会带几百 MB 的模型）\n"
            "  不想装就不加「人声分离」，直接用抽出来的声音转写。"
        )
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [demucs, "--two-stems", "vocals", "-o", str(out_wav.parent / "_demucs"), str(wav)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    candidates = sorted((out_wav.parent / "_demucs").rglob("vocals.wav")) if (out_wav.parent / "_demucs").is_dir() else []
    if done.returncode != 0 or not candidates:
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(
            f"人声分离没做成（demucs 说：\n{tail}\n）。"
            "不分离也能转写：去掉「人声分离」再运行一次。"
        )
    candidates[0].replace(out_wav)
    return out_wav


def transcribe_default(audio: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
    """默认的转写：走 mmb/zhuanxie.py（faster-whisper），抽到 16k 单声道 wav 直接喂给模型。"""
    from . import zhuanxie  # 用到才加载：CI 里没有 faster-whisper 也不影响导入本模块

    out = audio.parent / TRANSCRIPT_NAME
    try:
        return zhuanxie.transcribe(
            audio,
            out,
            model,
            proper_nouns,
            allow_download=True,
            home=Path.home(),
            already_16k_wav=True,
            source_label=str(audio),
        )
    except zhuanxie.TranscribeError as error:
        raise SucaiError(str(error)) from error


# ---- 视频抽帧与联系单 ----


def frame_times(duration: float, count: int | None = None) -> list[float]:
    """视频抽帧取在哪几秒：短、中、长分别 3、4、5 帧，均匀撒开，取每一段的中间。"""
    if count is None:
        if duration < 10:
            count = 3
        elif duration < 60:
            count = 4
        else:
            count = 5
    count = max(FRAME_MIN, min(FRAME_MAX, count))
    if duration <= 0:
        return [0.0 for _ in range(count)]
    upper = max(0.0, duration - 0.05)
    return [min(upper, max(0.0, round((index + 0.5) * duration / count, 3))) for index in range(count)]


def extract_frames(video: Path, folder: Path, duration: float) -> tuple[tuple[Path, float], ...]:
    """把视频抽 3–5 帧存进 `frames/`；返回（帧文件, 时间秒）的序列。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise SucaiError(
            "这台机器上找不到 ffmpeg（抽帧、拼联系单的工具）。"
            "先装好 ffmpeg（Windows 上装完把 AI 软件关了重开），再运行一次刚才的命令。"
        )
    frames_dir = folder / FRAMES_DIR
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        try:
            old.unlink()
        except OSError:
            pass
    extracted: list[tuple[Path, float]] = []
    for at in frame_times(duration):
        target = frames_dir / f"{len(extracted) + 1:03d}.jpg"
        done = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{at:.3f}",
                "-i",
                str(video),
                "-frames:v",
                "1",
                "-q:v",
                "2",
                str(target),
            ],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if done.returncode == 0 and target.is_file():
            extracted.append((target, at))
        else:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
    if not extracted:
        raise SucaiError(f"一帧都没抽出来（ffmpeg 取帧没做成）。看看 {show(video)} 是不是坏的。")
    return tuple(extracted)


def _ffmpeg_has_drawtext() -> bool:
    """这台机器的 ffmpeg 带不带 drawtext：复用封面的探测，不带字就拼不写字的联系单。"""
    try:
        from . import fengmian
    except Exception:  # noqa: BLE001 —— 探测不到就当没有，退回纯图片联系单
        return False
    return fengmian.ffmpeg_has_drawtext()


def _label_font() -> str | None:
    """联系单上标编号用的字体；没有合适的CJK/数字字体就不标。"""
    try:
        from . import fengmian
    except Exception:  # noqa: BLE001
        return None
    return fengmian.label_font()


def build_contact_sheet(folder: Path, count: int) -> Path:
    """把 `frames/` 里的帧拼成一张联系单（从左到右、从上到下编号）；没有 drawtext 就不写字。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise SucaiError(
            "这台机器上找不到 ffmpeg（拼联系单的工具）。"
            "先装好 ffmpeg（Windows 上装完把 AI 软件关了重开），再运行一次刚才的命令。"
        )
    columns = 3
    rows = max(1, math.ceil(count / columns))
    chain = ["scale=360:-2"]
    font = _label_font() if _ffmpeg_has_drawtext() else None
    if font:
        escaped = font.replace(":", "\\:")
        chain.append(
            "drawtext=fontfile='"
            + escaped
            + "':text='%{eif\\:n+1\\:d}':x=12:y=12:fontsize=48:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=12"
        )
    chain.append(f"tile={columns}x{rows}:padding=8:margin=8:color=white")
    target = folder / SHEET_NAME
    done = subprocess.run(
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
            str(folder / FRAMES_DIR / "%03d.jpg"),
            "-vf",
            ",".join(chain),
            "-frames:v",
            "1",
            "-q:v",
            "3",
            str(target),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not target.is_file():
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(
            f"联系单没拼成（ffmpeg 说：\n{tail}\n）。单张帧都在 {show(folder / FRAMES_DIR)} 里，可以一张一张看。"
        )
    return target


# ---- 文本 ----


def read_text_file(path: Path) -> str:
    """读一份文本素材：先按 UTF-8（带不带 BOM 都行），不行按 GB18030，再不行照错字读。"""
    try:
        data = path.read_bytes()
    except OSError as error:
        raise SucaiError(f"文本素材 {show(path)} 读不出来（{error.strerror or error}）。看看路径和权限。") from error
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def count_text_chars(text: str) -> int:
    """文本字数：不算空白字符。"""
    return len(re.sub(r"\s+", "", text))


def _open_document_error(source: Path, label: str) -> SucaiError:
    return SucaiError(
        f"这份 {label} 文件打不开或坏了：{show(source)}。"
        "先在电脑上确认它能正常打开，或者重新导出/另存一份后再试。"
    )


def inspect_document(source: Path) -> tuple[str, list[str]]:
    """认一份 PDF / Word 文档：只检查文件是否正常、读出格式名，不依赖第三方解析库。

    正文由 agent 读出来后经 describe 写入；老版 .doc 读不出正文，这里如实说清缺什么。
    文件坏了或不是正常文档时抛 SucaiError，给出会员看得懂的中文原因。
    """
    extension = source.suffix.lower().lstrip(".")
    label = DOCUMENT_FORMAT_LABEL.get(extension, "文档")
    notes: list[str] = []
    try:
        if extension == "pdf":
            with source.open("rb") as handle:
                head = handle.read(8)
            if not head.startswith(b"%PDF-"):
                raise _open_document_error(source, "PDF")
        elif extension == "docx":
            try:
                with zipfile.ZipFile(source) as archive:
                    archive.getinfo("word/document.xml")
                    archive.read("word/document.xml")[:1]
            except (zipfile.BadZipFile, KeyError, OSError):
                raise _open_document_error(source, "Word") from None
        elif extension == "doc":
            with source.open("rb") as handle:
                head = handle.read(len(OLE_HEADER))
            if head != OLE_HEADER:
                raise _open_document_error(source, "Word")
            notes.append("老版 Word（.doc）读不出正文；要按内容搜索，请会员另存为 .docx 或 PDF 后再导入一次。")
    except SucaiError:
        raise
    except OSError as error:
        raise SucaiError(
            f"这份 {label} 文件读不出来：{show(source)}（{error.strerror or error}）。看看路径和权限。"
        ) from error
    return label, notes


def summarize_text(text: str) -> str:
    """文本摘要：把空白压成一个空格，截到 SUMMARY_CHARS 个字。"""
    collapsed = " ".join(text.split())
    if len(collapsed) <= SUMMARY_CHARS:
        return collapsed
    return collapsed[:SUMMARY_CHARS].rstrip() + "…"


# ---- 转写结果 ----


def words_confidence(transcript: dict[str, Any]) -> float:
    """转写里全部词的平均把握（0–1）；一个词都没有返回 1.0（无从判断，不误报）。"""
    scores: list[float] = []
    for segment in transcript.get("segments", []):
        if not isinstance(segment, dict):
            continue
        for word in segment.get("words", []):
            if isinstance(word, dict) and isinstance(word.get("probability"), (int, float)):
                scores.append(float(word["probability"]))
    return sum(scores) / len(scores) if scores else 1.0


def transcript_text(transcript: dict[str, Any]) -> str:
    """转写结果的正文：一句一句连起来。"""
    lines: list[str] = []
    for segment in transcript.get("segments", []):
        if isinstance(segment, dict) and isinstance(segment.get("text"), str) and segment["text"].strip():
            lines.append(segment["text"].strip())
    return "\n".join(lines)


# ---- 队列 ----


def read_queue(home: Path) -> list[dict[str, str]]:
    """队列里还排着的素材；没有队列是空列表，队列坏了照实报错。"""
    path = queue_path(home)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SucaiError(f"素材队列（{show(path)}）读不懂：{error}。把它删掉，再重新导入一次素材。") from error
    if not isinstance(data, list):
        raise SucaiError(f"素材队列（{show(path)}）读不懂：里面应该是一份排队的清单。把它删掉，再重新导入一次素材。")
    return [item for item in data if isinstance(item, dict) and isinstance(item.get("path"), str)]


def write_queue(home: Path, items: list[dict[str, str]]) -> None:
    """把队列写回去；空了就把文件删掉。先写临时文件再换名。"""
    path = queue_path(home)
    if not items:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return
    try:
        brain.write(path, json.dumps(items, ensure_ascii=False, indent=2) + "\n")
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error


# ---- 资产页 ----


def _write_json(path: Path, data: Mapping[str, Any]) -> None:
    try:
        brain.write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error


def _write_text(path: Path, text: str) -> None:
    try:
        brain.write(path, text)
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error


def _page_label(kind: str) -> str:
    return {
        KIND_VIDEO: "视频资产",
        KIND_IMAGE: "图片资产",
        KIND_AUDIO: "音频资产",
        KIND_TEXT: "文本资产",
        KIND_DOCUMENT: "文档资产",
    }.get(kind, "素材资产")


def _asset_page(
    record: Record,
    *,
    size: int,
    modified: str,
    shot_time: str,
    device: str,
    location: str,
    dimensions: str,
    fps: str,
    transcript: Mapping[str, Any] | None,
    frames_info: Sequence[tuple[Path, float]] = (),
    notes: Sequence[str] = (),
    text_body: str = "",
    char_count: int = 0,
    summary: str = "",
    placeholder: bool = False,
    doc_format: str = "",
) -> str:
    """资产页的内容：frontmatter + 属性/描述/标签/画面描述/转写正文 + 只追加时间线。"""
    title = record.title or record.source.stem
    model = str(transcript.get("model", "")) if transcript else ""
    page_label = _page_label(record.kind)
    fields: dict[str, str] = {
        "页面": page_label,
        "编号": record.identifier,
        "标题": title,
        "类型": record.kind,
        "格式": doc_format if record.kind == KIND_DOCUMENT else "",
        "原文件": str(record.source),
        "来源": str(record.source),
        "大小": f"{size} 字节",
        "修改日期": modified,
        "拍摄时间": shot_time,
        "设备": device,
        "位置": location,
        "尺寸": dimensions,
        "时长": f"{record.duration:.1f} 秒" if record.duration > 0 else "",
        "时长秒": f"{record.duration:.3f}",
        "帧率": fps,
        "字数": str(char_count) if record.kind in (KIND_TEXT, KIND_DOCUMENT) and char_count > 0 else "",
        "摘要": summary if record.kind in (KIND_TEXT, KIND_DOCUMENT) else "",
        "声音": AUDIO_NAME if record.audio.is_file() else "",
        "转写": TRANSCRIPT_NAME if record.transcript.is_file() else "",
        "缩略图": THUMBNAIL_NAME if record.thumbnail is not None and record.thumbnail.is_file() else "",
        "联系单": SHEET_NAME if record.sheet is not None and record.sheet.is_file() else "",
        "标签": "",
        "描述": "",
        "模型": model,
        "更新": brain.today(),
    }
    if placeholder:
        fields["占位"] = "是"

    bullets = [
        f"类型：{record.kind}",
        f"原文件：{show(record.source)}",
        f"大小：{size} 字节；修改日期：{modified}",
    ]
    if doc_format:
        bullets.append(f"格式：{doc_format}")
    if shot_time:
        bullets.append(f"拍摄时间：{shot_time}")
    if device:
        bullets.append(f"设备：{device}")
    if location:
        bullets.append(f"位置：{location}")
    if dimensions:
        bullets.append(f"尺寸：{dimensions}")
    if record.duration > 0:
        bullets.append(f"时长：{record.duration:.1f} 秒")
    if fps:
        bullets.append(f"帧率：{fps} 帧/秒")
    if record.kind == KIND_TEXT:
        bullets.append(f"字数：{char_count}")
        bullets.append(f"摘要：{summary or '（空文件）'}")
    elif record.kind == KIND_DOCUMENT:
        if char_count > 0:
            bullets.append(f"字数：{char_count}")
        if summary:
            bullets.append(f"摘要：{summary}")
    if record.kind in (KIND_VIDEO, KIND_AUDIO):
        if record.audio.is_file():
            bullets.append(f"抽出的声音：{AUDIO_NAME}（采访、写稿、剪辑、复盘、贴片共用这一份，不重复转写）")
        if record.transcript.is_file():
            bullets.append(f"转写：{TRANSCRIPT_NAME}（模型 {model or '（未知）'}）")
    if record.thumbnail is not None and record.thumbnail.is_file():
        bullets.append(f"缩略图：{THUMBNAIL_NAME}")
    if record.sheet is not None and record.sheet.is_file():
        bullets.append(f"联系单：{SHEET_NAME}（抽了 {len(frames_info)} 帧，见「画面描述」）")
    if record.low_confidence:
        bullets.append(
            "听写质量：普遍没把握——这份转写错字可能偏多。要更准，重新导入时开「人声分离」"
            "（python3 -m mmb.sucai import <素材> --separate；没装 demucs 会告诉你怎么装）。"
        )
    bullets.extend(notes)

    scene_bullets: list[str] = []
    if record.kind == KIND_VIDEO and frames_info:
        scene_bullets = [
            f"第 {index} 帧（{at:.2f} 秒）：{FRAMES_DIR}/{frame.name}"
            for index, (frame, at) in enumerate(frames_info, start=1)
        ]
        scene_bullets.append(
            f"联系单：{SHEET_NAME}（从左到右、从上到下就是第 1 到第 {len(frames_info)} 帧）"
        )

    sections: list[tuple[str, list[str]]] = [
        ("资产", bullets),
        ("描述", []),
        ("标签", []),
        ("画面描述", scene_bullets),
    ]
    if record.kind == KIND_TEXT:
        sections.append(("正文", text_body.splitlines() if text_body.strip() else []))
    elif record.kind == KIND_DOCUMENT:
        sections.append(("摘要", [summary] if summary else []))
        sections.append(("正文", text_body.splitlines() if text_body.strip() else []))
    elif record.kind in (KIND_VIDEO, KIND_AUDIO):
        text_body_text = transcript_text(dict(transcript)) if transcript is not None else ""
        lines = text_body_text.splitlines()
        if not lines:
            lines = ["（这条素材没有转出文字：可能没有说话声。）"]
        sections.append(("转写正文", lines))

    parts: list[str] = []
    if record.kind == KIND_VIDEO:
        parts.append(f"抽了 {len(frames_info)} 帧并拼成联系单")
        if record.transcript.is_file() and transcript is not None and transcript_text(dict(transcript)):
            parts.append("转写完成")
        elif record.transcript.is_file():
            parts.append("没有声音轨，没转写")
    elif record.kind == KIND_AUDIO:
        parts.append("抽出声音、转写完成")
    elif record.kind == KIND_IMAGE:
        parts.append("记下图片属性")
        if record.thumbnail is not None and record.thumbnail.is_file():
            parts.append("生成缩略图")
    elif record.kind == KIND_DOCUMENT:
        parts.append(f"记下文档属性（{doc_format or '文档'}）")
        if text_body.strip():
            parts.append(f"读入正文（{char_count} 字）")
    else:
        parts.append(f"读入正文（{char_count} 字）")
    if record.low_confidence:
        parts.append("听写质量差，建议人声分离后重转")
    timeline = [f"{brain.today()} 资产化：{'；'.join(parts) or '建档'}。"]

    intros = {
        KIND_VIDEO: "这条视频素材资产化之后的档案。",
        KIND_IMAGE: "这张图片素材资产化之后的档案。",
        KIND_AUDIO: "这条音频素材资产化之后的档案。",
        KIND_TEXT: "这份文本素材资产化之后的档案。",
        KIND_DOCUMENT: "这份文档素材资产化之后的档案。",
    }
    return brain.page(
        fields,
        f"{page_label}《{title}》",
        intros.get(record.kind, "这条素材资产化之后的档案。"),
        sections,
        timeline,
    )


def _page_duration(page: Path) -> float:
    value = brain.read_field(page, "时长秒")
    try:
        if value:
            return float(value)
    except ValueError:
        pass
    loose = brain.read_field(page, "时长") or ""
    match = re.match(r"^([\d.]+)", loose)
    try:
        return float(match.group(1)) if match else 0.0
    except ValueError:
        return 0.0


def _page_low_confidence(page: Path) -> bool:
    try:
        return "听写质量：普遍没把握" in page.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False


def _record_from_existing(source: Path, folder: Path, kind: str, identifier: str) -> Record:
    """从已经建好的资产目录还原一条 Record（重复扫描时直接复用）。"""
    page = folder / PAGE_NAME
    frames_dir = folder / FRAMES_DIR
    frames = tuple(sorted(frames_dir.glob("*.jpg"))) if frames_dir.is_dir() else ()
    thumbnail = folder / THUMBNAIL_NAME
    sheet = folder / SHEET_NAME
    text_content = folder / TEXT_NAME
    return Record(
        identifier=identifier,
        source=source.resolve(),
        audio=folder / AUDIO_NAME,
        transcript=folder / TRANSCRIPT_NAME,
        page=page,
        duration=_page_duration(page),
        low_confidence=_page_low_confidence(page),
        reused=True,
        kind=brain.read_field(page, "类型") or kind,
        title=brain.read_field(page, "标题") or source.stem,
        thumbnail=thumbnail if thumbnail.is_file() else None,
        sheet=sheet if sheet.is_file() else None,
        frames=frames,
        text_content=text_content if text_content.is_file() else None,
    )


# ---- 资产化 ----


def ingest(
    home: Path,
    source: Path,
    *,
    separate: bool = False,
    model: str = "small",
    proper_nouns: list[str] | None = None,
    transcriber: Transcriber | None = None,
) -> Record:
    """把一条素材资产化（视频/图片/音频/文本）：建属性、做派生文件、写资产页。已建过档的直接复用。"""
    source = source.expanduser()
    if not source.is_file():
        raise SucaiError(f"找不到这条素材：{show(source)}。看看路径是不是写错了。")
    kind = kind_of(source)
    if kind is None:
        known = "、".join(sorted(ALL_EXTENSIONS))
        raise SucaiError(f"{show(source)} 不是认得的素材（认得的是：{known}）。")

    identifier = identifier_of(source)
    existing = find_asset(home, source)
    if existing is not None:
        return _record_from_existing(source, existing, kind, identifier)

    try:
        stat = source.stat()
    except OSError as error:
        raise SucaiError(f"读不到这条素材的信息：{show(source)}（{error.strerror or error}）。") from error
    size = stat.st_size
    modified = datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")

    brain.make_skeleton(home)
    folder = asset_folder(home, identifier)
    folder.mkdir(parents=True, exist_ok=True)

    width = height = 0
    exif = Exif()
    duration = 0.0
    fps = ""
    thumbnail: Path | None = None
    sheet: Path | None = None
    frames_info: tuple[tuple[Path, float], ...] = ()
    transcript: dict[str, Any] | None = None
    text_body = ""
    char_count = 0
    summary = ""
    doc_format = ""
    notes: list[str] = []
    low_confidence = False

    if kind == KIND_IMAGE:
        width, height, exif = read_image_metadata(source)
        target = folder / THUMBNAIL_NAME
        if make_thumbnail(source, target):
            thumbnail = target
        else:
            notes.append("没做缩略图（这台机器没有 ffmpeg，或这张图片读不出来）。")
    elif kind == KIND_TEXT:
        text_body = read_text_file(source)
        char_count = count_text_chars(text_body)
        summary = summarize_text(text_body)
        _write_text(folder / TEXT_NAME, text_body)
    elif kind == KIND_DOCUMENT:
        doc_format, doc_notes = inspect_document(source)
        notes.extend(doc_notes)
    else:
        info = probe(source)
        duration = info.duration
        width, height, fps = info.width, info.height, info.fps
        if kind == KIND_AUDIO and not info.has_audio:
            raise SucaiError(f"{show(source)} 里没有声音轨，没法转写。看看是不是给错了文件。")
        if kind == KIND_VIDEO:
            frames_info = extract_frames(source, folder, duration)
            sheet = build_contact_sheet(folder, len(frames_info))
        if info.has_audio:
            wav = folder / AUDIO_NAME
            extract_audio(source, wav)
            source_audio = wav
            if separate:
                source_audio = separate_vocals(wav, folder / "vocals.wav")
            transcribe = transcriber or transcribe_default
            transcript = transcribe(source_audio, model, list(proper_nouns or []))
            _write_json(folder / TRANSCRIPT_NAME, transcript)
            low_confidence = words_confidence(transcript) < LOW_CONFIDENCE
        else:
            # 没声音轨的视频（比如 b-roll 素材）照样建档，只是没有转写。
            transcript = {
                "source": str(source),
                "model": model,
                "language": "zh",
                "duration": round(duration, 3),
                "prompt": "",
                "segments": [],
            }
            _write_json(folder / TRANSCRIPT_NAME, transcript)
            notes.append("这条视频没有声音轨，没有转写。")

    record = Record(
        identifier=identifier,
        source=source.resolve(),
        audio=folder / AUDIO_NAME,
        transcript=folder / TRANSCRIPT_NAME,
        page=folder / PAGE_NAME,
        duration=duration,
        low_confidence=low_confidence,
        reused=False,
        kind=kind,
        title=source.stem,
        thumbnail=thumbnail,
        sheet=sheet,
        frames=tuple(frame for frame, _ in frames_info),
        text_content=folder / TEXT_NAME if (folder / TEXT_NAME).is_file() else None,
    )
    dimensions = f"{width}×{height}" if width > 0 and height > 0 else ""
    page_text = _asset_page(
        record,
        size=size,
        modified=modified,
        shot_time=exif.shot_time,
        device=exif.device,
        location=exif.location,
        dimensions=dimensions,
        fps=fps,
        transcript=transcript,
        frames_info=frames_info,
        notes=notes,
        text_body=text_body,
        char_count=char_count,
        summary=summary,
        doc_format=doc_format,
    )
    _write_text(record.page, page_text)
    try:
        brain.log(home, "素材", f"把《{record.title}》资产化（{kind}），存进素材库 {show(folder)}")
    except brain.BrainError:
        pass  # 留痕是顺手的一步：日志没记上不挡住资产化
    return record


def ingest_many(
    home: Path,
    folder: Path,
    *,
    first: int = DEFAULT_FIRST,
    separate: bool = False,
    model: str = "small",
    transcriber: Transcriber | None = None,
) -> Report:
    """批量导入一个文件夹里的素材（视频/图片/音频/文本）：先处理最近 first 条，其余的写进队列排队。"""
    folder = folder.expanduser()
    if not folder.is_dir():
        raise SucaiError(f"找不到这个素材文件夹：{show(folder)}。看看路径是不是写错了。")
    materials = find_materials(folder)
    if not materials:
        known = "、".join(sorted(ALL_EXTENSIONS))
        raise SucaiError(f"{show(folder)} 里没找到素材（认得的是：{known}）。")

    first = max(0, first)
    todo, waiting = materials[:first], materials[first:]
    imported: list[Path] = []
    failed: list[str] = []
    for material in todo:
        try:
            ingest(home, material, separate=separate, model=model, transcriber=transcriber)
            imported.append(material)
        except SucaiError as error:
            failed.append(f"{show(material)}：{error}")
    queue = read_queue(home)
    known_paths = {item["path"] for item in queue}
    for material in waiting:
        key = str(material.resolve())
        if key not in known_paths and find_asset(home, material) is None:
            queue.append({"path": key, "queued": brain.today()})
    write_queue(home, queue)
    return Report(done=len(imported), imported=tuple(imported), failed=tuple(failed))


def process_queue(
    home: Path,
    *,
    separate: bool = False,
    model: str = "small",
    transcriber: Transcriber | None = None,
) -> Report:
    """把队列里排着的素材接着资产化；源文件不见了的如实跳过，不报错。"""
    queue = read_queue(home)
    if not queue:
        return Report(done=0)
    imported: list[Path] = []
    failed: list[str] = []
    missing = 0
    remaining: list[dict[str, str]] = []
    for item in queue:
        material = Path(item["path"])
        if not material.is_file():
            missing += 1
            continue
        try:
            ingest(home, material, separate=separate, model=model, transcriber=transcriber)
            imported.append(material)
        except SucaiError as error:
            failed.append(f"{show(material)}：{error}")
            remaining.append(item)  # 没做成的留在队列里，下回再试
    write_queue(home, remaining)
    return Report(done=len(imported), imported=tuple(imported), missing=missing, failed=tuple(failed))


def list_assets(home: Path) -> list[str]:
    """素材库里已经资产化的素材，每条一行：编号、标题、类型、关键属性与文件位置。"""
    folder = root(home)
    if not folder.is_dir():
        return []
    lines: list[str] = []
    for page in sorted(folder.glob(f"*/{PAGE_NAME}")):
        identifier = page.parent.name
        title = brain.read_field(page, "标题") or identifier
        kind = brain.read_field(page, "类型") or KIND_VIDEO
        if kind in (KIND_VIDEO, KIND_AUDIO):
            duration = brain.read_field(page, "时长秒") or brain.read_field(page, "时长") or "?"
            model = brain.read_field(page, "模型") or "?"
            extras = []
            if (page.parent / AUDIO_NAME).is_file():
                extras.append(f"声音 {AUDIO_NAME}")
            if (page.parent / TRANSCRIPT_NAME).is_file():
                extras.append(f"转写 {TRANSCRIPT_NAME}（模型 {model}）")
            tail = "、".join(extras) or "没有声音与转写"
            lines.append(f"{identifier}：《{title}》（{kind}，{duration} 秒）{tail}")
        elif kind == KIND_IMAGE:
            dimensions = brain.read_field(page, "尺寸") or "尺寸未知"
            thumb = f"缩略图 {THUMBNAIL_NAME}" if (page.parent / THUMBNAIL_NAME).is_file() else "没缩略图"
            lines.append(f"{identifier}：《{title}》（{kind}，{dimensions}）{thumb}")
        elif kind == KIND_DOCUMENT:
            doc_format = brain.read_field(page, "格式") or "文档"
            summary = brain.read_field(page, "摘要") or ""
            suffix = f"：{summary}" if summary else ""
            lines.append(f"{identifier}：《{title}》（{kind}，{doc_format}）{suffix}".rstrip())
        else:
            chars = brain.read_field(page, "字数") or "?"
            summary = brain.read_field(page, "摘要") or ""
            suffix = f"：{summary}" if summary else ""
            lines.append(f"{identifier}：《{title}》（{kind}，{chars} 字）{suffix}".rstrip())
    return lines


def asset_transcripts(home: Path) -> list[str]:
    """素材库里全部资产转写正文（口吻统计用）；还没有资产是空列表。"""
    folder = root(home)
    if not folder.is_dir():
        return []
    texts: list[str] = []
    for page in sorted(folder.glob(f"*/{TRANSCRIPT_NAME}")):
        try:
            data: Any = json.loads(page.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            text = transcript_text(cast(dict[str, Any], data))
            if text:
                texts.append(text)
    return texts


# ---- 描述、标签与搜索 ----


_TAG_SPLIT = re.compile(r"[,，、;；\n]+")


def normalize_tags(tags: str | Sequence[str]) -> list[str]:
    """把标签规整成一个去重、去空白的列表：逗号/顿号/分号都算分隔。"""
    raw: list[str] = []
    if isinstance(tags, str):
        raw = _TAG_SPLIT.split(tags)
    else:
        for item in tags:
            raw.extend(_TAG_SPLIT.split(str(item)))
    cleaned: list[str] = []
    for tag in raw:
        value = " ".join(tag.split())
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


def _section_bullets(text: str, heading: str) -> list[str]:
    lines = text.splitlines()
    span = brain.section_span(lines, heading)
    if span is None:
        return []
    start, end = span
    bullets: list[str] = []
    for row in lines[start + 1 : end]:
        stripped = row.strip()
        if stripped.startswith("- "):
            bullets.append(stripped[2:].strip())
        elif stripped and stripped != "（还没有）":
            bullets.append(stripped)
    return bullets


def _replace_section(text: str, heading: str, bullets: Sequence[str]) -> str:
    """把某个小节的内容换成 bullets；小节不存在就补在时间线之前。别的小节不动。"""
    lines = text.splitlines()
    rendered = [f"- {bullet}" for bullet in bullets] if bullets else ["（还没有）"]
    block = [heading, "", *rendered, ""]
    span = brain.section_span(lines, heading)
    if span is None:
        timeline = brain.section_span(lines, brain.TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        merged = [*lines[:at], *block, *lines[at:]]
    else:
        start, end = span
        merged = [*lines[:start], *block, *lines[end:]]
    return "\n".join(merged).rstrip() + "\n"


def describe(
    home: Path,
    identifier: str,
    *,
    description: str | None = None,
    tags: str | Sequence[str] | None = None,
    scene_description: str | None = None,
    summary: str | None = None,
    text_body: str | None = None,
) -> Path:
    """agent 看完图/帧/转写/文档后，把描述、标签、摘要与正文写进资产页。返回资产页位置。"""
    key = identifier.strip()
    if not key:
        raise SucaiError("要改哪条素材？给一个素材编号（运行 python3 -m mmb.sucai list 能看到）。")
    folder = asset_folder(home, key)
    page = folder / PAGE_NAME
    if not page.is_file():
        raise SucaiError(f"素材库里没有编号「{key}」的素材。运行 python3 -m mmb.sucai list 看看有哪些编号。")
    try:
        text = page.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise SucaiError(f"资产页 {show(page)} 读不出来（{error.strerror or error}）。") from error
    original = text
    changed = False
    changed_parts: list[str] = []

    if text_body is not None:
        normalized_body = text_body.replace("\r\n", "\n")
        body_path = folder / TEXT_NAME
        old_body = body_path.read_text(encoding="utf-8-sig", errors="replace") if body_path.is_file() else ""
        if normalized_body != old_body:
            _write_text(body_path, normalized_body)
            text = brain.set_field(text, "字数", str(count_text_chars(normalized_body)) if normalized_body.strip() else "")
            text = _replace_section(text, "## 正文", normalized_body.splitlines() if normalized_body.strip() else [])
            changed = True
            changed_parts.append("正文")
        if summary is None and normalized_body.strip():
            old_summary = brain.read_field(page, "摘要") or ""
            if not old_summary:
                summary = summarize_text(normalized_body)

    if summary is not None:
        new_summary = " ".join(summary.split())
        old_summary = brain.read_field(page, "摘要") or ""
        if new_summary != old_summary:
            text = brain.set_field(text, "摘要", new_summary)
            text = _replace_section(text, "## 摘要", [new_summary] if new_summary else [])
            changed = True
            changed_parts.append("摘要")

    if description is not None:
        new_description = " ".join(description.split())
        old_description = brain.read_field(page, "描述") or ""
        if new_description != old_description:
            text = brain.set_field(text, "描述", new_description)
            text = _replace_section(text, "## 描述", [new_description] if new_description else [])
            changed = True
            changed_parts.append("描述")

    if tags is not None:
        new_tags = normalize_tags(tags)
        old_tags = normalize_tags(brain.read_field(page, "标签") or "")
        if new_tags != old_tags:
            text = brain.set_field(text, "标签", ",".join(new_tags))
            text = _replace_section(text, "## 标签", new_tags)
            changed = True
            changed_parts.append("标签")

    if scene_description is not None:
        new_scene = [line.strip() for line in scene_description.splitlines() if line.strip()]
        if _section_bullets(text, "## 画面描述") != new_scene:
            text = _replace_section(text, "## 画面描述", new_scene)
            changed = True
            changed_parts.append("画面描述")

    if changed:
        text = brain.set_field(text, "更新", brain.today())
        text = brain.append_timeline(text, f"{brain.today()} 写入{'、'.join(changed_parts)}。")
        if text != original:
            _write_text(page, text)
    return page


def _read_transcript_at(folder: Path) -> str:
    path = folder / TRANSCRIPT_NAME
    if not path.is_file():
        return ""
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return transcript_text(cast(dict[str, Any], data))


def _read_text_at(folder: Path) -> str:
    path = folder / TEXT_NAME
    if not path.is_file():
        return ""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def search(home: Path, query: str) -> list[Hit]:
    """在标签、描述、转写文字（以及文本正文）里搜素材；命中返回素材编号与原文件路径。"""
    needle = query.strip()
    if not needle:
        return []
    folder = root(home)
    if not folder.is_dir():
        return []
    needle_folded = needle.casefold()
    hits: list[Hit] = []
    for page in sorted(folder.glob(f"*/{PAGE_NAME}")):
        matched: list[str] = []
        description = brain.read_field(page, "描述") or ""
        if needle_folded in description.casefold():
            matched.append("描述")
        tags = normalize_tags(brain.read_field(page, "标签") or "")
        if any(needle_folded in tag.casefold() for tag in tags):
            matched.append("标签")
        summary = brain.read_field(page, "摘要") or ""
        if needle_folded in summary.casefold():
            matched.append("摘要")
        if needle_folded in _read_transcript_at(page.parent).casefold():
            matched.append("转写")
        if needle_folded in _read_text_at(page.parent).casefold():
            matched.append("正文")
        if not matched:
            continue
        source_text = brain.read_field(page, "原文件") or brain.read_field(page, "来源") or ""
        source = Path(source_text) if source_text else page.parent
        hits.append(
            Hit(
                identifier=page.parent.name,
                path=source,
                kind=brain.read_field(page, "类型") or "",
                title=brain.read_field(page, "标题") or source.stem,
                matched=tuple(matched),
            )
        )
    return hits


USAGE = """用法：python3 -m mmb.sucai import <素材或文件夹> [--first N] [--separate]
      python3 -m mmb.sucai queue
      python3 -m mmb.sucai list
      python3 -m mmb.sucai describe <编号> --描述 "..." --标签 早餐,美食 [--摘要 "..."] [--正文 "..."]
      python3 -m mmb.sucai search <词>

把会员的素材（视频/图片/音频/文本/文档：PDF 与 Word）资产化，存进大脑的素材库（~/.mmb/brain/sucai/）。
  import    一条素材：直接资产化；一个文件夹：先处理最近 N 条（默认 3 条），其余的进队列。
  queue     把队列里排着的素材接着资产化。
  list      看看素材库里已经有哪些。
  describe  把描述、标签（文档还可写摘要与正文）写进一条素材的资产页（agent 看完内容后用）。
  search    在标签、描述、摘要、转写文字（正文）里搜素材，返回编号与原文件路径。

选项：
  --first N       批量导入时先处理最近 N 条（默认 3 条；0 表示全部排队）
  --separate      做人声分离再转写（要装 demucs；没装会告诉你怎么装）
  --描述 文字     describe 用：一句话描述这条素材
  --标签 词,词    describe 用：标签，用逗号或顿号隔开
  --画面描述 文字 describe 用：画面描述（视频/图片）
  --摘要 文字     describe 用：摘要（文档）
  --正文 文字     describe 用：正文（文档，agent 从文档里读出来的文字）
  --home 目录     大脑的家（测试用；默认是会员的家目录）
"""


def _split_home(argv: list[str]) -> tuple[Path, list[str]]:
    """把 --home 从参数里摘出来；默认会员的家目录。"""
    args = list(argv)
    home = Path.home()
    if "--home" in args:
        index = args.index("--home")
        if index + 1 >= len(args):
            raise SucaiError("--home 后面要跟一个目录。")
        home = Path(args.pop(index + 1)).expanduser()
        args.pop(index)
    return home, args


def _pop_option(args: list[str], flag: str) -> str | None:
    """从参数里摘走 `flag 值`；没有这个选项返回 None，缺值报中文错。"""
    if flag not in args:
        return None
    index = args.index(flag)
    if index + 1 >= len(args):
        raise SucaiError(f"{flag} 后面要跟一段文字。")
    value = args[index + 1]
    del args[index : index + 2]
    return value


def main(argv: list[str] | None = None) -> int:
    """素材库的命令行入口。出了什么事都说中文，不甩 traceback。"""
    args = list(sys.argv[1:] if argv is None else argv)
    _OUTPUT.clear()
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        _OUTPUT.append(USAGE)
        return 0
    try:
        home, rest = _split_home(args[1:])
        separate = "--separate" in rest
        rest = [arg for arg in rest if arg != "--separate"]
        first = DEFAULT_FIRST
        if "--first" in rest:
            index = rest.index("--first")
            if index + 1 >= len(rest) or not rest[index + 1].isdigit():
                raise SucaiError("--first 后面要跟一个数字，例如 --first 5。")
            first = int(rest[index + 1])
            del rest[index : index + 2]
        description = _pop_option(rest, "--描述")
        tags_arg = _pop_option(rest, "--标签")
        scene_arg = _pop_option(rest, "--画面描述")
        summary_arg = _pop_option(rest, "--摘要")
        body_arg = _pop_option(rest, "--正文")

        command = args[0]
        if command == "import":
            if len(rest) != 1:
                raise SucaiError("import 后面要跟一个素材文件或一个素材文件夹，例如：import ~/Desktop/口播素材")
            target = Path(rest[0]).expanduser()
            if target.is_dir():
                report = ingest_many(home, target, first=first, separate=separate)
                lines = [f"素材库：先处理了 {report.done} 条（最新的），其余的在队列里排队。"]
                lines += [f"  已资产化：{show(path)}" for path in report.imported]
                lines += [f"  没做成：{note}" for note in report.failed]
                waiting = read_queue(home)
                if waiting:
                    lines.append(f"  队列里还排着 {len(waiting)} 条：运行 python3 -m mmb.sucai queue 接着处理。")
                said = "\n".join(lines)
            else:
                record = ingest(home, target, separate=separate)
                if record.reused:
                    said = f"这条素材已经资产化过了：{show(asset_folder(home, record.identifier))}（{record.kind}，直接复用，不重复建档）。"
                else:
                    if record.kind == KIND_VIDEO:
                        detail = f"（视频，{record.duration:.1f} 秒）\n  声音与转写：{show(asset_folder(home, record.identifier))}"
                    elif record.kind == KIND_AUDIO:
                        detail = f"（音频，{record.duration:.1f} 秒）\n  声音与转写：{show(asset_folder(home, record.identifier))}"
                    elif record.kind == KIND_IMAGE:
                        detail = f"（图片）\n  素材目录：{show(asset_folder(home, record.identifier))}"
                    elif record.kind == KIND_DOCUMENT:
                        detail = f"（文档）\n  素材目录：{show(asset_folder(home, record.identifier))}"
                    else:
                        detail = f"（文本）\n  素材目录：{show(asset_folder(home, record.identifier))}"
                    said = f"资产化完成：《{record.title or record.source.stem}》{detail}"
                    if record.low_confidence:
                        said += "\n  听写质量普遍没把握：要更准，加 --separate 重新导入（做人声分离再转）。"
        elif command == "queue":
            report = process_queue(home, separate=separate)
            said = f"队列处理完：成了 {report.done} 条"
            if report.missing:
                said += f"，{report.missing} 条源文件不见了（已跳过）"
            if report.failed:
                said += "\n没做成的：" + "\n".join(f"  {note}" for note in report.failed)
            if report.done == 0 and not report.missing and not report.failed:
                said = "队列里没有排队的素材。"
        elif command == "list":
            listing = list_assets(home)
            said = (
                "素材库里的素材：\n" + "\n".join(f"  {line}" for line in listing)
                if listing
                else "素材库里还没有素材。运行 python3 -m mmb.sucai import <文件夹> 把素材建档。"
            )
        elif command == "describe":
            if len(rest) != 1:
                raise SucaiError(
                    "describe 后面要跟一个素材编号，例如：describe sp-xxxxxxxx --描述 \"一句话描述\" --标签 早餐,美食"
                )
            if description is None and tags_arg is None and scene_arg is None and summary_arg is None and body_arg is None:
                raise SucaiError("describe 至少给一个 --描述、--标签、--摘要 或 --正文（也可以给 --画面描述）。")
            identifier = rest[0]
            page = describe(
                home,
                identifier,
                description=description,
                tags=tags_arg,
                scene_description=scene_arg,
                summary=summary_arg,
                text_body=body_arg,
            )
            changed_labels: list[str] = []
            if description is not None:
                changed_labels.append("描述")
            if tags_arg is not None:
                changed_labels.append("标签")
            if scene_arg is not None:
                changed_labels.append("画面描述")
            if summary_arg is not None:
                changed_labels.append("摘要")
            if body_arg is not None:
                changed_labels.append("正文")
            said = f"已更新素材 {identifier} 的{'、'.join(changed_labels)}。\n  资产页：{show(page)}"
        elif command == "search":
            query = " ".join(rest).strip()
            if not query:
                raise SucaiError("search 后面要跟要搜的词，例如：search 早餐")
            hits = search(home, query)
            if hits:
                lines = [f"找到 {len(hits)} 条和「{query}」匹配的素材："]
                for hit in hits:
                    kind = hit.kind or "素材"
                    matched = "、".join(hit.matched) if hit.matched else "—"
                    lines.append(f"  {hit.identifier}：{hit.path}（{kind}，命中 {matched}）")
                said = "\n".join(lines)
            else:
                said = f"素材库里没找到和「{query}」匹配的素材。可以先运行 python3 -m mmb.sucai list 看看库里有什么。"
        else:
            print(f"问题：不认识「{command}」。\n\n{USAGE}")
            _OUTPUT.append(USAGE)
            return 1
    except SucaiError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, OSError) as error:
        print(f"问题：读写素材库时出了问题（{error}）。看看家目录是不是有写入权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：素材库出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    _OUTPUT.append(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
