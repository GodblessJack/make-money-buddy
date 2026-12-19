"""看一眼会员电脑上已有的素材，并按需读取会员显式交来的文本/文档材料。

- `look(...)`：扫描桌面/文稿/下载等常见文件夹，统计素材分布，告诉会员「这个包能帮你做什么」（向后兼容的纯路径扫描）。
- `read_text_material(...)`：会员显式给了文件或文件夹，直接读取其中的文本/Markdown/字幕/表格内容（给了路径就等于同意读，不再额外拦一次）。

藏起来的（点开头的）、系统与应用的目录不看；符号链接不跟着走；看不了的地方记一声，不报错。
只用 Python 标准库。
"""

from __future__ import annotations

import itertools
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

from .links import show

# 看一眼的地方：会员家目录下常见放素材的文件夹（中文、英文名字都算上），外加会员当前所在的文件夹。
PLACES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("桌面", ("Desktop", "桌面")),
    ("文稿", ("Documents", "文档")),
    ("下载", ("Downloads", "下载")),
    ("图片", ("Pictures", "图片")),
    ("视频", ("Movies", "Videos", "视频")),
    ("音乐", ("Music", "音乐")),
)

# Windows 上开着 OneDrive 备份时，桌面/文稿/图片/视频可能挪到了 ~/OneDrive 下：家目录里找不到就去那里候补。
ONEDRIVE_DIR = "OneDrive"
ONEDRIVE_LABELS = frozenset({"桌面", "文稿", "图片", "视频"})

# Windows 的重解析点：符号链接、目录联接（以及认不出的）要当链接跳过，不跟着走出会员的家目录；
# OneDrive「按需文件」的云占位符也是重解析点，但它不是链接——跳过它就看不到会员的素材了。
REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
CLOUD_TAG = 0x9000001A  # IO_REPARSE_TAG_CLOUD
CLOUD_TAG_MASK = 0xFFFF0FFF  # CLOUD、CLOUD_1…CLOUD_9、CLOUD_A…CLOUD_F 都归这一族

# macOS 第一次访问桌面/文稿/下载时系统会弹授权；没授权就看不到。如实说一句，不弹自己的窗。
MACOS_HINT = "macOS 第一次会让你授权访问桌面/文稿/下载，允许之后再看一次"

# 不看的地方：系统与应用的目录（里面不是会员的素材）、工程缓存。点开头的藏起来的也不看。
SKIP_DIRS = frozenset(
    {
        "Library",
        "AppData",
        "Application Support",
        "Program Files",
        "Program Files (x86)",
        "ProgramData",
        "Windows",
        "node_modules",
        "__pycache__",
        "venv",
        ".venv",
        "site-packages",
        "$Recycle.Bin",
        "System Volume Information",
    }
)

# 文件按扩展名分成这几类；别的不算素材，数都不数。
KINDS: dict[str, frozenset[str]] = {
    "视频": frozenset({"mp4", "mov", "mkv", "avi", "flv", "webm", "m4v", "wmv", "3gp", "mts", "m2ts"}),
    "音频": frozenset({"mp3", "wav", "m4a", "aac", "flac", "ogg", "wma"}),
    "图片": frozenset({"jpg", "jpeg", "png", "gif", "webp", "heic", "bmp", "tiff", "psd", "ai"}),
    "字幕": frozenset({"srt", "ass", "vtt"}),
    "文档": frozenset({"doc", "docx", "ppt", "pptx", "xls", "xlsx", "csv", "pdf", "md", "txt", "pages", "key", "numbers"}),
    "剪辑工程": frozenset({"prproj", "fcpxml", "veg", "aep", "dra", "draft"}),
}

# 文件夹名里带着这些词，像是做内容的项目或素材库。
MATERIAL_WORDS = re.compile(r"视频|口播|素材|剪辑|成片|封面|逐字稿|文案|选题|对标|账号|抖音|小红书|视频号|vlog|短视频|直播|课程|录像", re.IGNORECASE)

DEPTH = 2  # 每个地方往下只看两层
PER_DIR = 2000  # 一个文件夹最多看这么多条
DIR_BUDGET = 300  # 一个地方最多看这么多个文件夹
NOTABLE_MAX = 12  # 像是项目或素材的文件夹，最多列这么多个


@dataclass
class Scan:
    """看一眼素材的结果：看过哪些地方、各类文件有多少、哪些文件夹像是项目或素材、哪里看不了。"""

    places: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    notable: list[tuple[str, dict[str, int]]] = field(default_factory=list)  # （给人看的位置，各类数量）
    blind: list[str] = field(default_factory=list)  # 看不了的地方（没权限等）
    hinted: bool = False  # macOS 的授权提示整个扫描只提一次

    def add(self, kind: str, amount: int = 1) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + amount


def kind_of(name: str) -> str | None:
    """一个文件名属于哪一类素材（看扩展名）；不算素材的返回 None。"""
    suffix = name.rpartition(".")[2].lower()
    return next((kind for kind, suffixes in KINDS.items() if suffix in suffixes), None)


def media_of(counts: dict[str, int]) -> int:
    """视频、音频加起来有多少。"""
    return counts.get("视频", 0) + counts.get("音频", 0)


def reparse_is_link(is_symlink: bool, attributes: int, reparse_tag: int) -> bool:
    """一个 Windows 目录条目要不要当链接跳过：符号链接、目录联接、认不出的重解析点都跳；云占位符不跳。"""
    if is_symlink:
        return True
    if not attributes & REPARSE_POINT:
        return False
    return reparse_tag & CLOUD_TAG_MASK != CLOUD_TAG


def link_like(entry: os.DirEntry[str]) -> bool:
    """这个目录条目是不是一个链接（符号链接，或 Windows 的目录联接）：不跟着走。OneDrive 的按需文件不算链接。"""
    info = entry.stat(follow_symlinks=False)
    return reparse_is_link(entry.is_symlink(), getattr(info, "st_file_attributes", 0), getattr(info, "st_reparse_tag", 0))


def home_places(home: Path, platform: str) -> list[tuple[str, Path]]:
    """家目录下常见放素材的文件夹。Windows 上家目录里没有的，再去 ~/OneDrive 下候补。"""
    spots: list[tuple[str, Path]] = []
    for label, names in PLACES:
        spot = next((home / name for name in names if (home / name).is_dir()), None)
        if spot is None and platform == "win32" and label in ONEDRIVE_LABELS:
            onedrive = home / ONEDRIVE_DIR
            spot = next((onedrive / name for name in names if (onedrive / name).is_dir()), None)
        if spot is not None:
            spots.append((label, spot))
    return spots


def blind_note(folder: Path, error: OSError, platform: str, show_hint: bool) -> str:
    """看不了的一个地方怎么记。macOS 上多半是系统还没授权访问桌面/文稿/下载：如实说一句（整个扫描只说一次）。"""
    where = show(folder)
    if show_hint and platform == "darwin" and isinstance(error, PermissionError):
        return f"{where}（{MACOS_HINT}）"
    return where


def measure(folder: Path, depth: int, budget: list[int], scan: Scan, platform: str) -> dict[str, int]:
    """一个文件夹里各类素材的数量：往下最多 depth 层，只数不看内容。看不了的地方记一声，不报错。"""
    counts: dict[str, int] = {}
    if budget[0] <= 0:
        return counts
    budget[0] -= 1
    try:
        entries = os.scandir(folder)
    except PermissionError as error:
        scan.blind.append(blind_note(folder, error, platform, not scan.hinted))
        scan.hinted = True
        return counts
    except OSError:
        scan.blind.append(show(folder))
        return counts
    with entries:
        for entry in itertools.islice(entries, PER_DIR):
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_file(follow_symlinks=False):
                    kind = kind_of(entry.name)
                    if kind is not None:
                        counts[kind] = counts.get(kind, 0) + 1
                elif depth > 0 and entry.is_dir(follow_symlinks=False) and entry.name not in SKIP_DIRS and not link_like(entry):
                    inner = measure(Path(entry.path), depth - 1, budget, scan, platform)
                    for kind, amount in inner.items():
                        counts[kind] = counts.get(kind, 0) + amount
                    if MATERIAL_WORDS.search(entry.name) or media_of(inner) >= 3 or inner.get("剪辑工程", 0):
                        scan.notable.append((show(Path(entry.path)), inner))
            except PermissionError as error:
                scan.blind.append(blind_note(Path(entry.path), error, platform, not scan.hinted))
                scan.hinted = True
            except OSError:
                scan.blind.append(show(Path(entry.path)))
    return counts


def count_text(counts: dict[str, int]) -> str:
    """「视频 4 个、字幕 1 个」这样的说法；一处都没有返回空字符串。"""
    return "、".join(f"{kind} {counts[kind]} 个" for kind in KINDS if counts.get(kind))


def look(home: Path, cwd: Path, repo: Path, platform: str | None = None) -> Scan:
    """看一眼常见的地方，把看到的收进 Scan。cwd 是会员当前所在的文件夹（这份 MMB 自己不算）。

    platform 默认是当前系统；测试里可以指定成 win32 / darwin 来核对 Windows 的 OneDrive 候补与 macOS 的授权提示。
    """
    system = sys.platform if platform is None else platform
    found = Scan()
    spots: list[tuple[str, Path]] = list(home_places(home, system))
    try:
        real_repo = os.path.realpath(repo)
        real_cwd = os.path.realpath(cwd)
        overlap = any(
            real_cwd == real or real_cwd.startswith(real + os.sep) or real.startswith(real_cwd + os.sep)
            for _, spot in spots
            for real in [os.path.realpath(spot)]
        )
        if os.path.isdir(cwd) and not overlap and real_cwd != real_repo and not real_cwd.startswith(real_repo + os.sep):
            spots.append((f"当前所在的文件夹（{show(cwd)}）", cwd))
    except OSError:
        pass
    for label, spot in spots:
        counts = measure(spot, DEPTH, [DIR_BUDGET], found, system)
        for kind, amount in counts.items():
            found.add(kind, amount)
        found.places.append(label)  # 看过就是看过，哪怕里面没有素材
    found.notable.sort(key=lambda item: media_of(item[1]), reverse=True)
    del found.notable[NOTABLE_MAX:]
    return found


# 会员显式交来的材料里，能用纯文本直接读出来的扩展名。
TEXT_SUFFIXES = frozenset({"md", "markdown", "txt", "csv", "tsv", "srt", "vtt", "ass", "json"})


def read_text_material(target: Path, *, max_files: int = 20, max_chars: int = 8000) -> list[tuple[Path, str]]:
    """读取会员显式提供的文件或文件夹里的文本材料。

    单文件直接读；文件夹按两层以内找认得的文本/Markdown/字幕文件，不跟符号链接，跳过隐藏与系统目录。
    读不出来的文件静默跳过，不甩 traceback。
    """
    target = target.expanduser()
    if target.is_file():
        content = _read_text_file(target, max_chars)
        return [(target, content)] if content else []
    if not target.is_dir():
        return []
    found: list[tuple[Path, str]] = []
    _collect_text_files(target, DEPTH, max_files, max_chars, found)
    return found


def _read_text_file(path: Path, max_chars: int) -> str:
    try:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""
    text = raw.strip()
    if len(text) > max_chars:
        return text[:max_chars].rstrip()
    return text


def _collect_text_files(
    folder: Path,
    depth: int,
    max_files: int,
    max_chars: int,
    out: list[tuple[Path, str]],
) -> None:
    if len(out) >= max_files:
        return
    try:
        entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
    except OSError:
        return
    for entry in entries:
        if len(out) >= max_files:
            break
        if entry.name.startswith("."):
            continue
        try:
            if entry.is_file(follow_symlinks=False):
                suffix = entry.name.rpartition(".")[2].lower()
                if suffix in TEXT_SUFFIXES:
                    content = _read_text_file(Path(entry.path), max_chars)
                    if content:
                        out.append((Path(entry.path), content))
            elif depth > 0 and entry.is_dir(follow_symlinks=False) and entry.name not in SKIP_DIRS and not link_like(entry):
                _collect_text_files(Path(entry.path), depth - 1, max_files, max_chars, out)
        except OSError:
            continue

