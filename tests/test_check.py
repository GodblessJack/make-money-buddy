"""自检命令的对外行为：会员运行 python3 install.py check 时看到什么。"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

from helpers import AGENTS_SKILLS, CAIFANG, CLAUDE_SKILLS, RunResult, make_link, remove_link


def test_还没安装时自检_逐个宿主说还没链接_退出码非零_并给修复方法(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install("check")

    assert result.code == 1, result.output
    for name in ("Claude Code", "Codex", "DeepSeek Harness", "WorkBuddy"):
        assert name in result.output, result.output
    assert "mmb-caifang" in result.output, result.output
    assert "修复方法" in result.output, result.output


def test_安装之后自检_全部正常_退出码为零(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    install()

    result = install("check")

    assert result.code == 0, result.output
    assert "修复方法" not in result.output, result.output
    workbuddy = next(line for line in result.output.splitlines() if "WorkBuddy" in line and "skills" in line)
    assert "已核实" in workbuddy and "未核实" not in workbuddy, workbuddy  # 官方 FAQ 给出了路径，不再标未核实


def test_链接被删掉后自检_指得出是哪个宿主的哪个_skill(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    remove_link(home / CLAUDE_SKILLS / CAIFANG.name)

    result = install("check")

    assert result.code == 1, result.output
    claude_line = next(line for line in result.output.splitlines() if "Claude Code" in line)
    assert "0/1" in claude_line, result.output
    assert f"{CAIFANG.name} 还没链接" in result.output, result.output


def test_链接指向别处时自检_说清它现在指向哪里(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    elsewhere = tmp_path / "别的地方"
    elsewhere.mkdir()
    link = home / AGENTS_SKILLS / CAIFANG.name
    remove_link(link)
    make_link(elsewhere, link)

    result = install("check")

    assert result.code == 1, result.output
    assert str(elsewhere) in result.output, result.output


def test_链接指向别处时自检里显示的是普通路径_不带盘符前缀(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    r"""Windows 的目录联接读出来带着 \\?\ 前缀。那是系统的内部写法，不该拿给会员看。"""
    install()
    elsewhere = tmp_path / "别的地方"
    elsewhere.mkdir()
    link = home / AGENTS_SKILLS / CAIFANG.name
    remove_link(link)
    if sys.platform == "win32":
        make_link(elsewhere, link)  # 目录联接：读出来天然带着前缀
    else:
        os.symlink("\\\\?\\" + str(elsewhere), link)  # 照着 Windows 目录联接读出来的样子造一个

    result = install("check")

    assert result.code == 1, result.output
    assert str(elsewhere) in result.output, result.output
    assert "\\\\?\\" not in result.output, result.output


def test_装好的其实是真实目录时自检_说明它不会跟着仓库更新(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    link = home / CLAUDE_SKILLS / CAIFANG.name
    link.parent.mkdir(parents=True)
    link.mkdir()
    (link / "SKILL.md").write_text("会员手工拷进来的旧版本\n", encoding="utf-8")

    result = install("check")

    assert result.code == 1, result.output
    assert "真实目录" in result.output, result.output
