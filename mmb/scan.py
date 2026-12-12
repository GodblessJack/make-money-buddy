"""看一眼会员电脑上已有的素材：只看文件夹名和文件类型，不读任何文件的内容。

采访初始化收尾时用它告诉会员「这个包能帮你做什么」。不联网、不上传；藏起来的（点开头的）、
系统与应用的目录不看；链接不跟着走；看不了的地方记一声，不报错。

只用 Python 标准库。
"""

from __future__ import annotations

import itertools
import os
import re
import stat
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

    def add(self, kind: str, amount: int = 1) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + amount


def kind_of(name: str) -> str | None:
    """一个文件名属于哪一类素材（看扩展名）；不算素材的返回 None。"""
    suffix = name.rpartition(".")[2].lower()
    return next((kind for kind, suffixes in KINDS.items() if suffix in suffixes), None)


def media_of(counts: dict[str, int]) -> int:
    """视频、音频加起来有多少。"""
    return counts.get("视频", 0) + counts.get("音频", 0)


def link_like(entry: os.DirEntry[str]) -> bool:
    """这个目录条目是不是一个链接（符号链接，或 Windows 的目录联接）：不跟着走。"""
    if entry.is_symlink():
        return True
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    return bool(attributes & reparse)


def measure(folder: Path, depth: int, budget: list[int], scan: Scan) -> dict[str, int]:
    """一个文件夹里各类素材的数量：往下最多 depth 层，只数不看内容。看不了的地方记一声，不报错。"""
    counts: dict[str, int] = {}
    if budget[0] <= 0:
        return counts
    budget[0] -= 1
    try:
        entries = os.scandir(folder)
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
                    inner = measure(Path(entry.path), depth - 1, budget, scan)
                    for kind, amount in inner.items():
                        counts[kind] = counts.get(kind, 0) + amount
                    if MATERIAL_WORDS.search(entry.name) or media_of(inner) >= 3 or inner.get("剪辑工程", 0):
                        scan.notable.append((show(Path(entry.path)), inner))
            except OSError:
                scan.blind.append(show(Path(entry.path)))
    return counts


def count_text(counts: dict[str, int]) -> str:
    """「视频 4 个、字幕 1 个」这样的说法；一处都没有返回空字符串。"""
    return "、".join(f"{kind} {counts[kind]} 个" for kind in KINDS if counts.get(kind))


def look(home: Path, cwd: Path, repo: Path) -> Scan:
    """看一眼常见的地方，把看到的收进 Scan。cwd 是会员当前所在的文件夹（这份 MMB 自己不算）。"""
    found = Scan()
    spots: list[tuple[str, Path]] = []
    for label, names in PLACES:
        for name in names:
            spot = home / name
            if spot.is_dir():
                spots.append((label, spot))
                break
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
        counts = measure(spot, DEPTH, [DIR_BUDGET], found)
        for kind, amount in counts.items():
            found.add(kind, amount)
        found.places.append(label)  # 看过就是看过，哪怕里面没有素材
    found.notable.sort(key=lambda item: media_of(item[1]), reverse=True)
    del found.notable[NOTABLE_MAX:]
    return found
