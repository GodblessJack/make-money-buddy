"""找本机的外部程序（ffmpeg、ffprobe、node 这类）。

先看 PATH；macOS 上从 Finder 启动的 AI 软件可能拿不到登录 shell 的 PATH，所以再补查 Homebrew 的目录。
只找、不装、不下载。
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

# macOS 上 Homebrew 把程序装在这两处。Apple 芯片在 /opt/homebrew，Intel 在 /usr/local。
MAC_BREW_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")

# 装完外部工具要重启 AI 软件，它才会看到新的 PATH。
RESTART = "装完把 AI 软件关了重开，它才会看到新装的工具"


def _prefer(folder: str) -> None:
    """把找到工具的那个目录放到 PATH 最前面：后面裸名字调 ffmpeg / ffprobe 的子进程也找得到。"""
    entries = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    if folder not in entries:
        os.environ["PATH"] = os.pathsep.join([folder, *entries]) if entries else folder


def find_tool(
    name: str,
    which: Callable[[str], str | None] = shutil.which,
    access: Callable[[Path, int], bool] = os.access,
) -> str | None:
    """找一个外部程序：先看 PATH；macOS 上再补查 Homebrew 的目录（存在且能执行就算找到）。

    在 Homebrew 目录里找到时，顺手把这个目录放到 PATH 最前面——检测说得「在」，别的子进程也得能按裸名字找到它。
    """
    found = which(name)
    if found:
        return found
    if sys.platform == "darwin":
        for folder in MAC_BREW_DIRS:
            candidate = Path(folder) / name
            if candidate.is_file() and access(candidate, os.X_OK):
                _prefer(folder)
                return str(candidate)
    return None
