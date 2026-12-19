"""pytest 夹具：假的主目录、会员手里的仓库、运行安装命令的入口。"""

from __future__ import annotations

import os
import shutil
import site
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from helpers import RunResult, add_installer, run_python, write_package
@pytest.fixture(autouse=True)
def hermetic_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """让测试里与安装器运行的 git 都看不到本机的全局与系统配置。"""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """假的主目录：安装命令眼里「会员的家」，绝不碰真实的家目录。"""
    real_user_base = site.getuserbase()  # 换 HOME 之前记住：Python 的 user site 原本在哪
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("USERPROFILE", str(fake_home))  # Windows 上 Path.home() 看的是它
    # 换掉 HOME 后，Python 的 user site 也会跟着指向假家目录，会员在真实家目录里装的
    # opencv 这类可选依赖就找不着了（光流融合测试会误判成「没装」）。把 user base 钉回真位置：
    # 只指路径，不读会员别的东西。
    monkeypatch.setenv("PYTHONUSERBASE", real_user_base)
    return fake_home


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """会员手里的仓库：一个带 1 个已发布 skill（采访 mmb-caifang）的最小 clone。"""
    repo = tmp_path / "make-money-buddy"
    repo.mkdir()
    write_package(repo)
    add_installer(repo)
    return repo


@pytest.fixture
def ascii_tmp() -> Iterator[Path]:
    """一个全 ASCII 的临时目录：模拟非 UTF-8 环境时，命令行上的路径本身不能带中文，否则测的就不是那件事。"""
    path = Path(tempfile.mkdtemp(prefix="mmb-ascii-"))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def install(package: Path) -> Callable[..., RunResult]:
    """在会员的仓库里运行 `python3 install.py …`。"""

    def run(*args: str, repo: Path | None = None) -> RunResult:
        return run_python((repo or package) / "install.py", *args, cwd=repo or package)

    return run


@pytest.fixture
def gates_done(home: Path) -> None:
    """把假家目录做成初始化三道闸都走完：测试「与初始化无关的行为」时用它，免得监工的初始化提醒掺进输出。"""
    from mmb import brain, setup

    setup.record_dependencies(home, {name: {"状态": "就绪", "说明": "在。"} for name in setup.DEPENDENCIES})
    setup.record_scans(home, {name: {"状态": "完成", "说明": "好。", "数量": 0} for name in setup.ROUTES})
    page = brain.folder(home) / "USER.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\n初始化: 已完成\n---\n\n# 画像\n", encoding="utf-8")
