"""会员把参数写错、或者求帮助时看到的提示，也全部是中文。

argparse 自带的那套是英文的（有没有中文翻译取决于会员机器上的 locale，靠不住），所以要自己写。
"""

from __future__ import annotations

import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import CLAUDE_SKILLS, RunResult
from mmb import usage

ARGPARSE_ENGLISH = ("usage:", "options:", "positional arguments", "show this help message")


def test_帮助_是中文的_说得出三条命令和_target(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("-h")

    assert result.code == 0, result.output
    assert "用法" in result.output and "选项" in result.output, result.output
    for english in ARGPARSE_ENGLISH:
        assert english not in result.output, result.output
    for word in ("link", "check", "unlink", "--target", "自检", "卸载"):
        assert word in result.output, result.output


def test_每个子命令的帮助_也是中文的(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    for command in ("link", "check", "unlink"):
        result = install(command, "-h")

        assert result.code == 0, result.output
        assert "用法" in result.output and command in result.output, result.output
        for english in ARGPARSE_ENGLISH:
            assert english not in result.output, result.output


def test_子命令写错了_说清有哪些可以写(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("chekc")

    assert result.code == 2
    assert "chekc" in result.output, result.output
    for word in ("link", "check", "unlink"):
        assert word in result.output, result.output
    assert "invalid choice" not in result.output, result.output


def test_子命令写错了_列出来的写法用顿号隔开_不带英文引号(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("chekc")

    assert "可以写的是 link、check、setup、unlink" in result.output, result.output
    assert "'check'" not in result.output, result.output


def where_description_starts(line: str) -> int:
    """这一行里说明从终端上的第几列开始（汉字占两格）：命令后面那串空格之后的第一个字。"""
    spot = len(line) - len(line.lstrip())
    while line[spot : spot + 2] != "  " or line[spot + 2 : spot + 3] == " ":
        spot += 1
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in line[:spot])


def test_用法列表里_每条命令的说明从同一列开始(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    rows = [line for line in install("-h").output.splitlines() if "install.py" in line]

    assert len(rows) >= 5, rows
    assert len({where_description_starts(row) for row in rows}) == 1, rows


def test_平台命令_Windows_上写_py_其它系统写_python3(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    assert usage.entry_command() == "py install.py"
    assert usage.entry_command("check") == "py install.py check"

    monkeypatch.setattr(sys, "platform", "linux")
    assert usage.entry_command() == "python3 install.py"
    assert usage.entry_command("update --check") == "python3 install.py update --check"


def test_Windows_上的用法帮助也写_py_说明照样对齐(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")

    rows = [line for line in usage.build_parser().format_usage().splitlines() if "py install.py" in line]

    assert len(rows) >= 5, rows
    assert all("python3" not in row for row in rows), rows
    assert len({where_description_starts(row) for row in rows}) == 1, rows


def test_target_后面漏了值_说清该怎么写(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("--target")

    assert result.code == 2
    assert "--target" in result.output and "宿主=目录" in result.output, result.output
    assert "expected one argument" not in result.output, result.output


def test_别的参数后面漏了值_说的是那个参数_不张冠李戴(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("feedback", "--file")

    assert result.code == 2
    assert "参数 --file 后面要跟一个值，写成 --file 结论文件" in result.output, result.output
    assert "--target" not in result.output, result.output


def test_不认识的参数_直接说出来(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = install("--foo")

    assert result.code == 2
    assert "--foo" in result.output, result.output
    assert "unrecognized arguments" not in result.output, result.output


def test_用法里说安装时可以加_quiet_那就得认_而且是真的少说话(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    """用法说明里写着「安装时还可以加 --quiet」。发版前的检查一开始就是照这句写的，结果被拒了。"""
    result = install("--quiet")

    assert result.code == 0, result.output
    assert "不认识这个参数" not in result.output and (home / CLAUDE_SKILLS / "mmb-caifang").is_dir(), result.output

    loud = install()  # 第二次运行没什么变动，但不加 --quiet 还是把概况说一遍
    quiet = install("--quiet")

    assert loud.code == 0 and "Make Money Buddy：" in loud.output, loud.output  # 话多的那种
    assert quiet.code == 0 and "Make Money Buddy：" not in quiet.output and "装好了" not in quiet.output, quiet.output
    assert quiet.output == install("link", "--quiet").output  # 写在 link 前后是一回事
