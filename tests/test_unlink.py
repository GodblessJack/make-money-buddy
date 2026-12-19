"""卸载命令的对外行为：会员运行 python3 install.py unlink 之后，哪些东西没了、哪些不能动。"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from helpers import AGENTS_SKILLS, CAIFANG, CLAUDE_SKILLS, WORKBUDDY_SKILLS, RunResult

ALL_SKILLS_DIRS = (CLAUDE_SKILLS, AGENTS_SKILLS, WORKBUDDY_SKILLS)


def test_卸载后各宿主目录里的链接都没了_会员自己的东西和仓库都不动(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    mine = home / CLAUDE_SKILLS / "我自己的技能"
    mine.mkdir()
    (mine / "SKILL.md").write_text("会员自己写的\n", encoding="utf-8")

    result = install("unlink")

    assert result.code == 0, result.output
    for skills_dir in ALL_SKILLS_DIRS:
        assert not os.path.lexists(home / skills_dir / CAIFANG.name), skills_dir
    assert (mine / "SKILL.md").read_text(encoding="utf-8") == "会员自己写的\n"
    assert (package / CAIFANG.relative / "SKILL.md").is_file()


def test_卸载后自检会说还没链接(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    install()

    assert install("unlink").code == 0

    assert install("check").code == 1


def test_没装过也能卸载_不报错(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    assert install("unlink").code == 0


def test_卸载不动会员目录里同名的真实目录(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    real = home / CLAUDE_SKILLS / "mmb-my-own"
    real.mkdir(parents=True)
    (real / "SKILL.md").write_text("会员自己写的\n", encoding="utf-8")

    result = install("unlink")

    assert result.code == 0, result.output
    assert (real / "SKILL.md").read_text(encoding="utf-8") == "会员自己写的\n"