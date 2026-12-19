"""会员用来运行 Make Money Buddy 的宿主，以及各自到哪里找 skill。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Harness:
    """一个宿主：它到哪里找 skill，这个位置有没有一手来源。

    verified 说的是「skill 目录位置有没有官方文档、源码或本机实测作依据」，不是「在这台机器上试过」——
    哪个是哪种依据写在 basis 里，详见 docs/research/2026-12-10-宿主skills目录与插件校验实测.md。

    home_subdir 是宿主自己存数据的目录（相对会员主目录），诊断靠它判断这个宿主装没装、去哪读会话记录；
    这个位置同样要讲依据（home_verified / home_basis），没核实的，诊断不凭它下结论。
    records_note 是诊断读不了它的会话记录的原因，如实告诉会员；读得了留空。
    """

    key: str  # --target 用的短名
    name: str  # 会员看到的名字
    skills_subdir: str  # 相对会员主目录
    verified: bool
    basis: str  # 已核实的依据，或者「未核实」的原因
    home_subdir: str
    home_verified: bool
    home_basis: str
    records_note: str


HARNESSES: tuple[Harness, ...] = (
    Harness(
        key="claude-code",
        name="Claude Code",
        skills_subdir=".claude/skills",
        verified=True,
        basis="官方文档：个人级 skill 放在 ~/.claude/skills/<名字>/SKILL.md，支持符号链接",
        home_subdir=".claude",
        home_verified=True,
        home_basis="官方文档与本机实测：设置、会话记录都放在 ~/.claude 下",
        records_note="",
    ),
    Harness(
        key="codex",
        name="Codex",
        skills_subdir=".agents/skills",
        verified=True,
        basis="官方文档与本机实测：用户级目录是 ~/.agents/skills，跟随符号链接",
        home_subdir=".codex",
        home_verified=True,
        home_basis="官方文档与源码：CODEX_HOME 默认是 ~/.codex，会话记录在其下的 sessions/",
        records_note="",
    ),
    Harness(
        key="deepseek-harness",
        name="DeepSeek Harness",
        skills_subdir=".agents/skills",
        verified=True,
        basis=(
            "官方文档与源码：默认读 ~/.agents/skills，发现 skill 时跟随符号链接；"
            "dsh 也读 ~/.dsh/skills（优先级更高），MMB 用 ~/.agents/skills 是为了和 Codex 共用一条链接"
        ),
        home_subdir=".dsh",
        home_verified=True,
        home_basis="官方源码（packages/util/home-paths）：$DSH_HOME 默认 ~/.dsh，sessions/、profiles/、skills/ 都在其下",
        records_note="它的会话记录是带版本号的专有格式，还没核实怎么读；会话日志是 Zstandard 压缩的专有格式，钩子脚本读不了",
    ),
    Harness(
        key="workbuddy",
        name="WorkBuddy",
        skills_subdir=".workbuddy/skills",
        verified=True,
        basis=(
            "官方 FAQ（迁移说明）：自定义技能放在 ~/.workbuddy/skills/，格式是 SKILL.md；"
            "项目级技能在项目内的 .workbuddy 目录；官方文档没写是否跟随符号链接"
        ),
        home_subdir=".workbuddy",
        home_verified=True,
        home_basis="官方 FAQ：用户配置目录是 ~/.workbuddy",
        records_note="它的会话记录存在哪里还没核实",
    ),
)


@dataclass(frozen=True)
class Target:
    """一个真实的落点：一个目录，以及共用它的宿主。"""

    path: Path  # 绝对路径
    label: str  # 给人看的落点名，由共用它的宿主短名拼成，例如 codex+deepseek-harness
    harnesses: tuple[Harness, ...]


def same_location(left: Path, right: Path) -> bool:
    """两个路径是不是同一个位置（Windows 不分大小写）。"""
    return os.path.normcase(str(left)) == os.path.normcase(str(right))


def targets(home: Path, overrides: Mapping[str, Path] | None = None) -> list[Target]:
    """全部落点，按宿主表的顺序；几个宿主共用一个目录时只出现一次。

    overrides 是会员用 --target 指定的替代目录，键是宿主的短名。
    """
    overrides = overrides or {}
    result: list[Target] = []
    for harness in HARNESSES:
        path = overrides.get(harness.key, home / harness.skills_subdir)
        path = Path(os.path.abspath(os.path.expanduser(path)))
        for index, existing in enumerate(result):
            if same_location(existing.path, path):
                harnesses = existing.harnesses + (harness,)
                result[index] = Target(existing.path, "+".join(h.key for h in harnesses), harnesses)
                break
        else:
            result.append(Target(path, harness.key, (harness,)))
    return result
