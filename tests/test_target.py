"""--target：会员把某个宿主指到别的目录之后，这个位置要一直记得。

会员不会记得每次都重复写 --target。装的时候写了，以后的自检、重新安装、卸载都应该认它。
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from helpers import CAIFANG, WORKBUDDY_SKILLS, RunResult


def custom_dir(home: Path) -> Path:
    """会员用自己的 --target 指过去的 WorkBuddy 目录。"""
    return home / "我自己的位置" / "skills"


def test_带_target_安装后_不带它自检也全部正常(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    assert install("--target", f"workbuddy={custom_dir(home)}").code == 0

    result = install("check")

    assert result.code == 0, result.output
    assert "还没链接" not in result.output, result.output


def test_带_target_安装后_重新安装不用再写_默认目录也不会多出一个链接(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    custom = custom_dir(home)
    assert install("--target", f"workbuddy={custom}").code == 0

    result = install()

    assert result.code == 0, result.output
    assert os.path.samefile(custom / CAIFANG.name, package / CAIFANG.relative)
    assert not (home / WORKBUDDY_SKILLS / CAIFANG.name).exists()


def test_target_写在子命令后面也认(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    custom = custom_dir(home)

    result = install("link", "--target", f"workbuddy={custom}")

    assert result.code == 0, result.output
    assert os.path.samefile(custom / CAIFANG.name, package / CAIFANG.relative)
    assert not (home / WORKBUDDY_SKILLS / CAIFANG.name).exists()


def test_卸载_连自定义目录里的链接一起清掉_之后再装回到默认位置(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    custom = custom_dir(home)
    assert install("--target", f"workbuddy={custom}").code == 0

    assert install("unlink").code == 0
    assert not os.path.lexists(custom / CAIFANG.name)
    assert not (home / WORKBUDDY_SKILLS / CAIFANG.name).exists()  # 卸载不会往默认目录里放东西

    assert install().code == 0  # 记录随卸载一起清掉：这次回到默认目录
    assert os.path.samefile(home / WORKBUDDY_SKILLS / CAIFANG.name, package / CAIFANG.relative)
    assert not os.path.lexists(custom / CAIFANG.name)


def test_把宿主指到新位置后_老位置里的旧链接会被清掉_卸载也就干净了(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    first = home / "第一个位置" / "skills"
    second = home / "第二个位置" / "skills"
    assert install("--target", f"workbuddy={first}").code == 0
    assert os.path.samefile(first / CAIFANG.name, package / CAIFANG.relative)

    result = install("--target", f"workbuddy={second}")

    assert result.code == 0, result.output
    assert os.path.samefile(second / CAIFANG.name, package / CAIFANG.relative)
    assert not os.path.lexists(first / CAIFANG.name)
    assert install("unlink").code == 0
    assert not os.path.lexists(second / CAIFANG.name)


def test_记录文件读不懂时_不耽误安装_说一声_下一次不再提(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    (home / ".mmb").mkdir()
    (home / ".mmb" / "targets.json").write_text("{不是合法的 JSON", encoding="utf-8")

    result = install()

    assert result.code == 0, result.output
    assert "读不懂" in result.output, result.output
    assert os.path.samefile(home / WORKBUDDY_SKILLS / CAIFANG.name, package / CAIFANG.relative)
    again = install()
    assert "读不懂" not in again.output, again.output
