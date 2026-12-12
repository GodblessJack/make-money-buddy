"""本机文件系统上的小工具：链接怎么认、怎么建、怎么删，路径怎么显示给人看。

Windows 的目录联接、符号链接要权限这些平台差异都收在这里，别处不用再判断系统。
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
from pathlib import Path

from .manifest import SKILL_NAME

# 会员已有的真实目录、要改的设置文件，原样留一份到家目录下的这里。
BACKUP_ROOT = Path(".mmb-backup")


def show(path: Path) -> str:
    """给人看的路径：家目录显示成 ~。"""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def reason(error: OSError) -> str:
    """系统报错里给人看的那一句。"""
    return error.strerror or str(error)


def make_dir_link(source: Path, target: Path) -> None:
    """让 target 指向 source 这个目录。

    macOS 与 Ubuntu 用符号链接。Windows 上没开开发者模式时无权建符号链接，改用目录联接。
    """
    try:
        os.symlink(source, target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            raise
        import _winapi

        _winapi.CreateJunction(str(source), str(target))


def resolves_to(path: Path, source: Path) -> bool:
    """path 这个位置现在是不是就是 source（经由链接指过去也算）。"""
    try:
        return os.path.samefile(path, source)
    except OSError:
        return False


def is_link(path: Path) -> bool:
    """path 是不是一个链接（符号链接，或 Windows 的目录联接）。真实的目录与文件不算。"""
    if os.path.islink(path):
        return True
    if sys.platform == "win32":
        attributes = getattr(os.lstat(path), "st_file_attributes", 0)
        return bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return False


def is_our_link(entry: Path) -> bool:
    """entry 是不是一个 MMB 的 skill 链接：名字像 MMB 的 skill，并且本身是链接。

    只看名字和「是不是链接」，不看它指向哪里——指向搬家前的仓库的旧链接也算，换了位置照样认得出来。
    """
    return SKILL_NAME.match(entry.name) is not None and is_link(entry)


def remove_link(path: Path) -> None:
    """只移除链接本身，绝不碰它指向的内容。"""
    if not is_link(path):
        raise OSError(f"不是链接，拒绝移除：{path}")
    if sys.platform == "win32":
        # Windows 上目录型的链接（目录符号链接、目录联接）要用 rmdir 移除，目标里的内容不受影响。
        # 看链接自己是不是目录，而不是看目标还在不在——悬空的链接也要能移除。
        if os.lstat(path).st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY:
            os.rmdir(path)
        else:
            os.unlink(path)
    else:
        os.unlink(path)


def links_in(directory: Path) -> list[Path]:
    """directory 里由 MMB 建立的 skill 链接，按名字排好。目录不存在就当没有。"""
    if not directory.is_dir():
        return []
    return [entry for entry in sorted(directory.glob("mmb-*")) if is_our_link(entry)]


def current_target(path: Path) -> str:
    """一个链接现在指向哪里；读不出来时返回空字符串。

    Windows 的目录联接读出来带着盘符前缀（\\\\?\\）——那是系统的内部写法，去掉它再给会员看。
    """
    try:
        pointing = os.readlink(path)
    except OSError:
        return ""
    if pointing.startswith("\\\\?\\"):
        pointing = pointing[4:]
    return pointing


def move_to_backup(path: Path, backup_dir: Path) -> Path:
    """把会员已有的真实目录或文件原样挪到备份处。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / path.name
    shutil.move(os.fspath(path), os.fspath(backup))
    return backup


def copy_to_backup(path: Path, backup_dir: Path) -> Path:
    """改会员的一个文件之前，先把它原样复制一份到备份处。文件名前面带上它原来所在的目录名。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{path.parent.name}-{path.name}"
    shutil.copy2(os.fspath(path), os.fspath(backup))
    return backup
