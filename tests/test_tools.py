"""找本机的外部程序：PATH 里没有时，macOS 上再问一遍 Homebrew 的目录；缺工具的提示要说清重启 AI 软件。

平台分支用 monkeypatch 换掉 sys.platform 与文件系统；提示文案直接看会员会读到的那几句。不发网络请求。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from mmb import chaijie, fengmian, jianji, tools, xiazai


def test_先看_PATH_上有就用它(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")

    assert tools.find_tool("ffmpeg", which=lambda name: "/usr/bin/ffmpeg") == "/usr/bin/ffmpeg"


def test_macOS_上_PATH_里没有_Homebrew_目录里有_就算找到(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(tools, "MAC_BREW_DIRS", (str(tmp_path),))
    monkeypatch.setenv("PATH", "/usr/bin")  # 找到后会把 tmp 目录放进 PATH：本用例结束时还原
    tool = tmp_path / "ffmpeg"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(0o755)

    assert tools.find_tool("ffmpeg", which=lambda name: None) == str(tool)


def test_macOS_上_Homebrew_命中后_子进程也能按裸名字找到它(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """检测说「在」，后面 subprocess.run(["ffmpeg", …]) 也得真能跑起来——把那个目录放进 PATH。"""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(tools, "MAC_BREW_DIRS", (str(tmp_path),))
    monkeypatch.setenv("PATH", "/usr/bin")
    tool = tmp_path / "ffmpeg"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    tool.chmod(0o755)

    assert tools.find_tool("ffmpeg", which=lambda name: None) == str(tool)
    assert os.environ["PATH"].split(os.pathsep)[0] == str(tmp_path)


def test_macOS_上_Homebrew_目录里也没有_就是没有(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(tools, "MAC_BREW_DIRS", (str(tmp_path),))

    assert tools.find_tool("ffmpeg", which=lambda name: None) is None


def test_Homebrew_目录里有_但不可执行_不算找到(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(tools, "MAC_BREW_DIRS", (str(tmp_path),))
    (tmp_path / "ffmpeg").write_text("", encoding="utf-8")

    assert tools.find_tool("ffmpeg", which=lambda name: None, access=lambda path, mode: False) is None


def test_别的系统_不去看_Homebrew_的目录(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(tools, "MAC_BREW_DIRS", (str(tmp_path),))
    tool = tmp_path / "ffmpeg"
    tool.write_text("", encoding="utf-8")
    tool.chmod(0o755)

    assert tools.find_tool("ffmpeg", which=lambda name: None) is None


def test_缺工具的提示里说_装完要把_AI_软件关了重开() -> None:
    for said in (jianji.ffmpeg_advice(["ffmpeg"]), fengmian.ffmpeg_advice(["ffprobe"])):
        assert "关了重开" in said, said


def test_下载_首条工具清单缺工具时也说关了重开() -> None:
    lines = xiazai.tool_report(which=lambda name: None)

    assert any("关了重开" in line for line in lines), lines


def test_剪口播_缺_ffmpeg_时抛出的话里也有关了重开(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jianji, "find_tool", lambda name: None)

    with pytest.raises(jianji.EditError) as error:
        jianji.require_ffmpeg("ffmpeg")

    assert "关了重开" in str(error.value), error.value


def test_封面_缺_ffmpeg_时抛出的话里也有关了重开(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fengmian, "find_tool", lambda name: None)

    with pytest.raises(fengmian.CoverError) as error:
        fengmian.require_ffmpeg()

    assert "关了重开" in str(error.value), error.value


def test_拆解_抽帧时缺_ffmpeg_抛出的话里也有关了重开(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(chaijie, "find_tool", lambda name: None)

    with pytest.raises(chaijie.ChaijieError) as error:
        chaijie.extract_frames(tmp_path / "视频.mp4", tmp_path, 10.0)

    assert "关了重开" in str(error.value), error.value


def test_下载_量视频时缺_ffprobe_抛出的话里也有关了重开(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    video = tmp_path / "视频.mp4"
    video.write_bytes(b"")
    monkeypatch.setattr(xiazai, "find_tool", lambda name: None)

    with pytest.raises(xiazai.XiazaiError) as error:
        xiazai.probe_file(video)

    assert "关了重开" in str(error.value), error.value
