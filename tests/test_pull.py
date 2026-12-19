"""git pull 之后的自动同步：会员更新仓库时，新增或下架的 skill 不用重新安装。"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

from helpers import (
    AGENTS_SKILLS,
    CAIFANG,
    CLAUDE_SKILLS,
    SampleSkill,
    WORKBUDDY_SKILLS,
    XUANTI,
    add_installer,
    run_git,
    run_python,
    write_package,
)


@pytest.fixture
def remote(tmp_path: Path) -> Path:
    """会员仓库的「远端」：一个带 1 个已发布 skill 的 git 仓库。"""
    origin = tmp_path / "远端仓库"
    origin.mkdir()
    write_package(origin)
    add_installer(origin)
    run_git(origin, "init", "--quiet")
    run_git(origin, "add", "--all")
    run_git(origin, "commit", "--quiet", "--message=初始版本")
    return origin


@pytest.fixture
def member_clone(remote: Path, tmp_path: Path) -> Path:
    """会员 clone 下来的仓库。"""
    clone = tmp_path / "make-money-buddy"
    run_git(tmp_path, "clone", "--quiet", str(remote), str(clone))
    return clone


def publish(remote: Path, skills: Sequence[SampleSkill]) -> None:
    """远端发新版本：改清单与 README，提交。"""
    write_package(remote, skills)
    run_git(remote, "add", "--all")
    run_git(remote, "commit", "--quiet", "--message=新版本")


def test_git_pull_拿到新的_skill_后不用重装_链接自动出现(remote: Path, member_clone: Path, home: Path) -> None:
    assert run_python(member_clone / "install.py", cwd=member_clone).code == 0
    publish(remote, (CAIFANG, XUANTI))

    pulled = run_git(member_clone, "pull", "--quiet")

    for skills_dir in (CLAUDE_SKILLS, AGENTS_SKILLS, WORKBUDDY_SKILLS):
        assert os.path.samefile(home / skills_dir / XUANTI.name, member_clone / XUANTI.relative), pulled.stdout
    assert XUANTI.name in pulled.stdout + pulled.stderr


def test_git_pull_之后某个_skill_下架了_它的旧链接自动清掉(remote: Path, member_clone: Path, home: Path) -> None:
    assert run_python(member_clone / "install.py", cwd=member_clone).code == 0
    shutil.rmtree(remote / CAIFANG.relative)
    publish(remote, ())

    run_git(member_clone, "pull", "--quiet")

    for skills_dir in (CLAUDE_SKILLS, AGENTS_SKILLS, WORKBUDDY_SKILLS):
        assert not os.path.lexists(home / skills_dir / CAIFANG.name), skills_dir


FOREIGN_HOOK = "#!/bin/sh\necho 我自己的钩子\n"


def test_仓库里已经有别人写的钩子_不覆盖_并说明(member_clone: Path, home: Path) -> None:
    foreign = member_clone / ".git" / "hooks" / "post-merge"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_text(FOREIGN_HOOK, encoding="utf-8")

    result = run_python(member_clone / "install.py", cwd=member_clone)

    assert result.code == 0, result.output
    assert foreign.read_text(encoding="utf-8") == FOREIGN_HOOK
    assert "没有覆盖" in result.output, result.output
    assert os.path.samefile(home / CLAUDE_SKILLS / CAIFANG.name, member_clone / CAIFANG.relative)


def test_这台机器把钩子统一放在别处时_不往那个共用目录里写_并说明(
    member_clone: Path, tmp_path: Path, home: Path
) -> None:
    shared_hooks = tmp_path / "shared-hooks"
    run_git(member_clone, "config", "core.hooksPath", str(shared_hooks))

    result = run_python(member_clone / "install.py", cwd=member_clone)

    assert result.code == 0, result.output
    assert not shared_hooks.exists(), result.output
    assert "core.hooksPath" in result.output, result.output
    assert os.path.samefile(home / CLAUDE_SKILLS / CAIFANG.name, member_clone / CAIFANG.relative)


def test_用_target_安装后_git_pull_的自动同步也认这个目录(
    remote: Path, member_clone: Path, tmp_path: Path, home: Path
) -> None:
    custom = tmp_path / "custom-skills"
    installed = run_python(member_clone / "install.py", "--target", f"workbuddy={custom}", cwd=member_clone)
    assert installed.code == 0, installed.output
    publish(remote, (CAIFANG, XUANTI))

    run_git(member_clone, "pull", "--quiet")

    assert os.path.samefile(custom / XUANTI.name, member_clone / XUANTI.relative)
    assert not (home / WORKBUDDY_SKILLS / XUANTI.name).exists()


def test_卸载之后_git_pull_不再自动同步(member_clone: Path, remote: Path, home: Path) -> None:
    assert run_python(member_clone / "install.py", cwd=member_clone).code == 0
    assert run_python(member_clone / "install.py", "unlink", cwd=member_clone).code == 0
    publish(remote, (CAIFANG, XUANTI))

    run_git(member_clone, "pull", "--quiet")

    assert not (home / CLAUDE_SKILLS / XUANTI.name).exists()


def test_卸载不动别人的钩子(member_clone: Path, home: Path) -> None:
    foreign = member_clone / ".git" / "hooks" / "post-merge"
    foreign.parent.mkdir(parents=True, exist_ok=True)
    foreign.write_text(FOREIGN_HOOK, encoding="utf-8")
    assert run_python(member_clone / "install.py", cwd=member_clone).code == 0

    result = run_python(member_clone / "install.py", "unlink", cwd=member_clone)

    assert result.code == 0, result.output
    assert foreign.read_text(encoding="utf-8") == FOREIGN_HOOK


def test_自检里看得到自动同步开没开(member_clone: Path, home: Path) -> None:
    before = run_python(member_clone / "install.py", "check", cwd=member_clone)
    assert "自动同步" in before.output and "未开启" in before.output, before.output

    assert run_python(member_clone / "install.py", cwd=member_clone).code == 0

    after = run_python(member_clone / "install.py", "check", cwd=member_clone)
    assert "自动同步" in after.output and "已开启" in after.output, after.output


def test_自动同步没做成时的提示按平台写_Windows_上是_py(monkeypatch: pytest.MonkeyPatch) -> None:
    from mmb import hook

    monkeypatch.setattr(sys, "platform", "win32")
    text = hook.hook_text("run link --quiet")

    assert "py install.py" in text and "python3 install.py" not in text
