"""看一眼素材（mmb/scan.py）在 Windows 的 OneDrive 与 macOS 的系统授权上的行为。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from mmb import scan

CLOUD = 0x9000101A  # OneDrive「按需文件」的云占位符（IO_REPARSE_TAG_CLOUD_1 一族）
JUNCTION = 0xA0000003  # Windows 的目录联接
SYMLINK = 0xA000000C
REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT


def onedrive_home(home: Path) -> None:
    for name in ("Desktop", "Documents", "Pictures", "Videos"):
        (home / "OneDrive" / name).mkdir(parents=True)


def test_Windows上桌面文稿图片视频候补OneDrive重定向后的位置(tmp_path: Path) -> None:
    home = tmp_path / "home"
    onedrive_home(home)

    spots = dict(scan.home_places(home, "win32"))

    assert spots["桌面"] == home / "OneDrive" / "Desktop"
    assert spots["文稿"] == home / "OneDrive" / "Documents"
    assert spots["图片"] == home / "OneDrive" / "Pictures"
    assert spots["视频"] == home / "OneDrive" / "Videos"


def test_家目录里本来就有桌面时优先用它_OneDrive的不重复算(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / "Desktop").mkdir(parents=True)
    onedrive_home(home)

    spots = scan.home_places(home, "win32")

    assert [spot for label, spot in spots if label == "桌面"] == [home / "Desktop"]


def test_非Windows系统不加OneDrive候选(tmp_path: Path) -> None:
    home = tmp_path / "home"
    onedrive_home(home)

    spots = scan.home_places(home, "linux")

    assert spots == []


def test_Windows上看得见OneDrive里的素材(tmp_path: Path) -> None:
    home = tmp_path / "home"
    onedrive_home(home)
    project = home / "OneDrive" / "Desktop" / "口播 素材"
    project.mkdir(parents=True)
    (project / "第一段.mp4").write_bytes(b"mp4")

    found = scan.look(home, tmp_path / "cwd", tmp_path / "repo", platform="win32")

    assert found.counts.get("视频") == 1, found
    assert any("OneDrive" in where for where, _ in found.notable), found.notable


def test_云占位符不算链接_符号链接与目录联接算_认不出的也算() -> None:
    assert scan.reparse_is_link(True, REPARSE, SYMLINK)  # 符号链接
    assert scan.reparse_is_link(False, REPARSE, JUNCTION)  # 目录联接
    assert scan.reparse_is_link(False, REPARSE, 0x12345678)  # 认不出的重解析点：保守起见不跟着走
    assert not scan.reparse_is_link(False, REPARSE, CLOUD)  # OneDrive 的按需文件：不是链接，要照常看
    assert not scan.reparse_is_link(False, 0, 0)  # 普通目录


def test_macOS上没权限时如实说系统授权_整个扫描只提一次(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    desktop = home / "Desktop"
    desktop.mkdir(parents=True)
    (desktop / "口播.mp4").write_bytes(b"mp4")
    documents = home / "Documents"
    documents.mkdir()
    (documents / "稿子.docx").write_bytes(b"docx")
    real_scandir = os.scandir

    def scandir(path: str) -> Any:
        if Path(path) in (desktop, documents):
            raise PermissionError("Operation not permitted")
        return real_scandir(path)

    monkeypatch.setattr(os, "scandir", scandir)

    found = scan.look(home, tmp_path / "cwd", tmp_path / "repo", platform="darwin")

    hints = [item for item in found.blind if "macOS 第一次会让你授权" in item]
    assert len(hints) == 1, found.blind  # 桌面、文稿都读不到，授权提示也只说一遍
    # 同一件事在别的系统上只记一声看不了，不提授权提示
    elsewhere = scan.look(home, tmp_path / "cwd", tmp_path / "repo", platform="linux")
    assert not any("第一次会让你授权" in item for item in elsewhere.blind), elsewhere.blind


def test_会员显式给的文件和文件夹_直接读取文本内容_跳过隐藏与无关文件(tmp_path: Path) -> None:
    folder = tmp_path / "会员材料"
    folder.mkdir()
    note = folder / "生意说明.md"
    note.write_text("卖什么：口播剪辑代做\n", encoding="utf-8")
    (folder / "封面.png").write_bytes(b"\x89PNG\r\n")
    (folder / ".hidden.md").write_text("藏起来的", encoding="utf-8")

    # 单文件直接读
    single = scan.read_text_material(note)
    assert len(single) == 1 and "口播剪辑代做" in single[0][1]

    # 文件夹只读认得的非隐藏文本，不把图片和隐藏文件混进来
    many = scan.read_text_material(folder)
    assert [path.name for path, _ in many] == ["生意说明.md"]
    assert "口播剪辑代做" in many[0][1]

