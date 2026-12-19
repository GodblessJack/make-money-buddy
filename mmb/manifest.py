"""Make Money Buddy 的包形态：桶、清单，以及哪些 skill 是已发布的。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 职能桶：其中的 skill 随包发布（Promoted）。
FUNCTION_BUCKETS: tuple[str, ...] = (
    "rukou",
    "xuanti",
    "duibiao",
    "chaijie",
    "xiegao",
    "zhizuo",
    "jianji",
    "fupan",
    "yunying",
)

# 生命周期桶：其中的 skill 不随包发布。
LIFECYCLE_BUCKETS: tuple[str, ...] = ("in-progress", "personal", "deprecated")

BUCKETS: tuple[str, ...] = FUNCTION_BUCKETS + LIFECYCLE_BUCKETS

SKILLS_DIR = Path("skills")

# Claude Code 的插件清单。它的 skills 数组列出随包发布的全部 skill——
# 必须与职能桶里的目录、根 README 说的是同一批（见 AGENTS.md）。
PLUGIN_JSON = Path(".claude-plugin") / "plugin.json"

# skill 的名字：mmb- 加中文拼音，小写字母与数字用连字符相连。安装命令只会碰这个名字样子的目录。
SKILL_NAME = re.compile(r"^mmb-[a-z0-9]+(?:-[a-z0-9]+)*$")

# 各家宿主对 skill 名字的上限。
SKILL_NAME_MAX_LENGTH = 64


@dataclass(frozen=True, order=True)
class Skill:
    """一个 skill：某个桶下的一个目录，里面有 SKILL.md。按（桶，名字）可排序。"""

    bucket: str
    name: str

    @property
    def promoted(self) -> bool:
        """职能桶里的 skill 随包发布，生命周期桶里的不发布。"""
        return self.bucket in FUNCTION_BUCKETS

    @property
    def relative(self) -> Path:
        """仓库里指向这个 skill 目录的相对路径。"""
        return SKILLS_DIR / self.bucket / self.name


class PackageError(Exception):
    """包的形态读不出来，或自身不一致。消息是给会员看的中文。"""


def parse_skill_ref(ref: str) -> Skill | None:
    """把「skills/<桶>/<名字>」这样的引用解析成 Skill（可以带 ./ 前缀）。

    格式不对、桶不是约定的桶、名字不符合命名规范时返回 None。
    安装命令与校验命令都走这里，两边对「怎么写才算数」是同一个规则。
    """
    text = ref.strip()
    if text.startswith("./"):
        text = text[2:]
    head, separator, rest = text.partition("/")
    bucket, separator, name = rest.partition("/")
    if (
        not separator
        or head != "skills"
        or bucket not in BUCKETS
        or SKILL_NAME.match(name) is None
    ):
        return None
    return Skill(bucket=bucket, name=name)


def read_manifest(repo: Path) -> dict[str, Any]:
    """读 Claude Code 的插件清单 .claude-plugin/plugin.json。"""
    path = repo / PLUGIN_JSON
    shown = PLUGIN_JSON.as_posix()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise PackageError(f"找不到清单文件 {shown}。") from error
    except (OSError, ValueError) as error:
        raise PackageError(f"清单文件 {shown} 读不出来：{error}") from error
    if not isinstance(data, dict):
        raise PackageError(f"清单文件 {shown} 的内容应该是一个对象。")
    return data


def read_version(repo: Path) -> str:
    """清单里的 MMB 版本号。清单坏了也说得出「读不出来」——诊断、回传、升级都不该因为清单坏了就跑不了。"""
    try:
        return str(read_manifest(repo).get("version", "清单里没写"))
    except PackageError as error:
        return f"读不出来（{error}）"


def read_manifest_skills(repo: Path) -> list[Skill]:
    """清单里列出的 skill，也就是随包发布的全部 skill，顺序与清单一致。"""
    refs = read_manifest(repo).get("skills", [])
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        raise PackageError("清单文件 .claude-plugin/plugin.json 里的 skills 应该是一个由路径组成的数组。")
    skills: list[Skill] = []
    for ref in refs:
        skill = parse_skill_ref(ref)
        if skill is None:
            raise PackageError(
                f"清单文件 .claude-plugin/plugin.json 里有一条看不懂的 skill 路径：{ref}。"
                "路径应该写成 ./skills/<桶>/mmb-<拼音>。"
            )
        skills.append(skill)
    return skills


def skill_title(repo: Path, skill: Skill) -> str:
    """SKILL.md 正文里的中文本名（第一个一级标题）；读不到返回空字符串。"""
    try:
        for line in (repo / skill.relative / "SKILL.md").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("# ") and line[2:].strip():
                return line[2:].strip()
    except OSError:
        pass
    return ""


def published(repo: Path) -> tuple[set[str], list[str]]:
    """现在这一版里已经发布的 skill：（名字集合，带中文名的清单）。清单坏了就当没有。"""
    try:
        skills = read_manifest_skills(repo)
    except PackageError:
        return set(), []
    names: list[str] = []
    for skill in skills:
        title = skill_title(repo, skill)
        names.append(f"{title}（/{skill.name}）" if title else f"/{skill.name}")
    return {skill.name for skill in skills}, names
