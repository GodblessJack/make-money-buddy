"""校验命令：检查一个仓库守不守 Make Money Buddy 的包约定。给维护者和 CI 用，不是给会员的。

会员装包只跑 install.py。这里多查六件事：README、清单、桶目录三者说的是不是同一批已发布 skill；
问问的路由表是不是覆盖了全部已发布 skill（「路由器不说谎」）；每个 SKILL.md 合不合规；
已发布的 skill 写没写更新提醒怎么处理；仓库里有没有符号链接；
提到飞书的模块是不是只经 lark CLI（自己不发网络请求、不做浏览器自动化）。
claude plugin validate 不查这些——实测它只看清单文件。
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError as error:
    raise SystemExit(
        "校验命令要用 PyYAML 读 SKILL.md。先运行：python3 -m pip install -r requirements-dev.txt"
    ) from error

from .installer import configure_stdio
from .manifest import (
    BUCKETS,
    PLUGIN_JSON,
    SKILL_NAME,
    SKILL_NAME_MAX_LENGTH,
    SKILLS_DIR,
    PackageError,
    Skill,
    parse_skill_ref,
    read_manifest,
)
from .routes import ROUTES_FILE, RouteError, parse_routes

# 问问：它的路由表要覆盖全部已发布 skill（「路由器不说谎」，规格书 Testing Decisions）。
WENWEN = Skill("rukou", "mmb-wenwen")

# README 里的 skill 链接：[任意文字](skills/<桶>/<名字>/SKILL.md)，带不带开头的 ./ 都认
README_SKILL_LINK = re.compile(r"\]\(\s*(?:\./)?(skills/[^\s)#]+)")

# 中文名里的汉字
CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")

# 各家宿主对 description 的上限
DESCRIPTION_MAX_LENGTH = 1024

# 凡涉及飞书的访问与操作，一律通过 lark CLI（AGENTS.md「必须同时成立的约定」第 7 条，ADR-0013）。
# 管得了的一半是机械检查：包里提到飞书的模块，不许自己 import 能发网络请求或做浏览器自动化的模块——
# 读会员的飞书只能经子进程调 lark-cli。管不了的一半（有没有偷偷开网页、调没调别的接口）只靠那条约定。
FEISHU_WORDS = ("飞书", "feishu", "lark")
DIRECT_ACCESS = (
    "urllib",
    "http",
    "socket",
    "ssl",
    "ftplib",
    "smtplib",
    "xmlrpc",
    "requests",
    "httpx",
    "aiohttp",
    "websocket",
    "websockets",
    "playwright",
    "selenium",
    "pyppeteer",
)
# 写明的例外：诊断结论回传（ADR-0009）是往收件箱的投递地址投一份结论——不登录、不读写会员的飞书，不走 lark CLI。
# feedback.py 只向飞书多维表格的公开回传地址投递诊断；
# dependencies.py 只安装并调用 lark-cli，urllib 用于下载其他命令行工具；
# link_reader.py 的飞书分支只走 lark-cli，导入的网络能力用于会员明确给出的普通网页。
FEISHU_CLI_EXEMPT = {"feedback.py", "dependencies.py", "link_reader.py"}


@dataclass(frozen=True)
class Violation:
    """一处违反本仓库约定的地方：在哪里、违反了什么。

    校验命令只报告、不修复；安装命令里那个带「修复方法」的 Problem 是另一回事。
    """

    where: str  # 仓库里的位置，例如 skills/rukou/mmb-caifang/SKILL.md
    what: str  # 不符合什么，该怎么改

    def __str__(self) -> str:
        return f"{self.where}：{self.what}"


def inside(repo: Path, path: Path) -> str:
    """path 在仓库里的相对位置，给人看的。"""
    return path.relative_to(repo).as_posix()


def skill_at(bucket: str, name: str) -> str:
    """skill 在仓库里的相对位置。"""
    return (SKILLS_DIR / bucket / name).as_posix()


def scan_buckets(repo: Path) -> tuple[list[Skill], list[Violation]]:
    """看 skills/ 下的桶：11 个桶都要在、各有 README、桶里除了 skill 不能有别的。

    返回桶里的全部 skill（含不发布的桶）和发现的问题。
    """
    problems: list[Violation] = []
    skills: list[Skill] = []
    root = repo / SKILLS_DIR
    if not root.is_dir():
        return [], [Violation(SKILLS_DIR.as_posix(), f"缺少 skills/ 目录。约定有这 11 个桶：{'、'.join(BUCKETS)}")]
    for entry in sorted(root.iterdir()):
        if not entry.name.startswith(".") and entry.name not in BUCKETS:
            problems.append(
                Violation(
                    inside(repo, entry),
                    f"skills/ 下出现了约定之外的条目。约定的桶只有这 11 个：{'、'.join(BUCKETS)}",
                )
            )
    for bucket in BUCKETS:
        bucket_dir = root / bucket
        if not bucket_dir.is_dir():
            problems.append(
                Violation(SKILLS_DIR.as_posix(), f"缺少桶目录 {bucket}/。约定有这 11 个桶：{'、'.join(BUCKETS)}")
            )
            continue
        if not (bucket_dir / "README.md").is_file():
            problems.append(Violation(inside(repo, bucket_dir / "README.md"), "桶里缺少说明文件 README.md"))
        for entry in sorted(bucket_dir.iterdir()):
            if entry.name.startswith(".") or entry.name == "README.md":
                continue  # .DS_Store 这类系统文件不归我们管
            if entry.is_dir() and (entry / "SKILL.md").is_file():
                skills.append(Skill(bucket=bucket, name=entry.name))
            elif entry.is_dir():
                problems.append(Violation(inside(repo, entry), "桶里的目录没有 SKILL.md，不算一个 skill"))
            else:
                problems.append(
                    Violation(inside(repo, entry), "桶里出现了不是 skill 的文件；参考资料放进拥有它的 skill 目录里")
                )
    return skills, problems


def listed_in_readme(repo: Path) -> set[Skill]:
    """README 里链接到的 skill：只有指向 skills/<桶>/<名字>/SKILL.md 的链接才算列了。"""
    readme = repo / "README.md"
    if not readme.is_file():
        return set()
    skills: set[Skill] = set()
    for target in README_SKILL_LINK.findall(readme.read_text(encoding="utf-8", errors="replace")):
        if not target.endswith("/SKILL.md"):
            continue  # 约定是「skill 名字链到它的 SKILL.md」；链到目录不算列了
        skill = parse_skill_ref(target[: -len("/SKILL.md")])
        if skill is not None:
            skills.add(skill)
    return skills


def listed_in_manifest(repo: Path) -> tuple[set[Skill], list[Violation]]:
    """清单 plugin.json 的 skills 数组里列的 skill；每一条都必须写成 ./skills/<桶>/<名字>。"""
    try:
        refs = read_manifest(repo).get("skills", [])
    except PackageError as error:
        return set(), [Violation(PLUGIN_JSON.as_posix(), str(error))]
    if not isinstance(refs, list):
        return set(), [Violation(PLUGIN_JSON.as_posix(), "skills 应该是一个由路径组成的数组")]
    skills: set[Skill] = set()
    problems: list[Violation] = []
    for ref in refs:
        well_formed = isinstance(ref, str) and ref.startswith("./") and not ref.endswith("/SKILL.md")
        skill = parse_skill_ref(ref) if well_formed else None
        if skill is None:
            problems.append(
                Violation(PLUGIN_JSON.as_posix(), f"清单里的 skill 路径要写成 ./skills/<桶>/mmb-<拼音>，现在是：{ref!r}")
            )
        else:
            skills.add(skill)
    return skills, problems


def check_agreement(repo: Path, skills: list[Skill]) -> list[Violation]:
    """已发布 ⇔ 进 README ⇔ 进清单：三处说的必须是同一批 skill。"""
    tree = {skill for skill in skills if skill.promoted}
    anywhere = set(skills)
    readme = listed_in_readme(repo)
    listed, problems = listed_in_manifest(repo)

    for skill in sorted(tree):
        if skill not in readme:
            problems.append(
                Violation(
                    skill_at(skill.bucket, skill.name),
                    "目录里有这个已发布 skill，但 README.md 没有列出它（README 里要有一行链接指向它的 SKILL.md）",
                )
            )
        if skill not in listed:
            problems.append(
                Violation(
                    skill_at(skill.bucket, skill.name),
                    f"目录里有这个已发布 skill，但 {PLUGIN_JSON.as_posix()} 的 skills 里没有它",
                )
            )
    for where, refs in (("README.md", readme), (PLUGIN_JSON.as_posix(), listed)):
        for skill in sorted(refs):
            if skill not in anywhere:
                problems.append(
                    Violation(where, f"列出了 {skill_at(skill.bucket, skill.name)}，但目录里没有这个 skill")
                )
            elif skill not in tree:
                problems.append(
                    Violation(
                        where,
                        f"列出了 {skill_at(skill.bucket, skill.name)}，但它在「{skill.bucket}」桶里，不随包发布",
                    )
                )
    return problems


def check_convention_files(repo: Path) -> list[Violation]:
    """约定文件：真身是 AGENTS.md；CLAUDE.md 必须保留一行 @AGENTS.md，另外只放用户的最高法律。"""
    problems: list[Violation] = []
    agents = repo / "AGENTS.md"
    if not agents.is_file() or not agents.read_text(encoding="utf-8", errors="replace").strip():
        problems.append(Violation("AGENTS.md", "缺少真身约定文件，或者它是空的"))
    claude = repo / "CLAUDE.md"
    if not claude.is_file():
        problems.append(Violation("CLAUDE.md", "缺少；至少要有一行：@AGENTS.md"))
    else:
        lines = [line.strip() for line in claude.read_text(encoding="utf-8").splitlines() if line.strip()]
        if "@AGENTS.md" not in lines:
            problems.append(
                Violation("CLAUDE.md", "缺少一行「@AGENTS.md」——要引入 AGENTS.md，Claude Code 才会读到本仓库的约定")
            )
    return problems


def check_symlinks(repo: Path) -> list[Violation]:
    """仓库里不能有符号链接：Windows 上检出后它会变成一个普通文件，链接也就断了。

    是 git 仓库就只看 git 记录了什么（node_modules 之类没被跟踪的东西不算）；不是的话只好看磁盘上。
    """
    why = "仓库里不能放符号链接：Windows 上检出后它会变成一个普通文件，链接就断了。要共用的内容写进拥有它的 skill 里"
    tracked = tracked_symlinks(repo)
    if tracked is None:
        return [Violation(inside(repo, path), f"是符号链接。{why}") for path in disk_symlinks(repo)]
    return [Violation(path, f"是符号链接。{why}") for path in tracked]


def tracked_symlinks(repo: Path) -> list[str] | None:
    """git 记录为符号链接的文件路径；这里不是 git 仓库（或者没有 git）时返回 None。"""
    try:
        done = subprocess.run(
            ["git", "-C", os.fspath(repo), "ls-files", "-s", "-z"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    if done.returncode != 0:
        return None
    found: list[str] = []
    for entry in done.stdout.split("\0"):
        info, _, path = entry.partition("\t")
        if info.startswith("120000 "):
            found.append(path)
    return found


def disk_symlinks(repo: Path) -> list[Path]:
    """磁盘上的符号链接（不看 .git 目录）。"""
    found: list[Path] = []
    for root, dirs, files in os.walk(repo):
        if Path(root) == repo and ".git" in dirs:
            dirs.remove(".git")
        for name in dirs + files:
            path = Path(root) / name
            if path.is_symlink():
                found.append(path)
    return found


@dataclass(frozen=True)
class SkillMd:
    """一份 SKILL.md 读出来的东西。"""

    fields: dict[str, Any]
    error: str  # frontmatter 本身的毛病；没有则是空字符串
    first_line: str  # 正文里第一个非空行


def first_line(lines: list[str]) -> str:
    return next((line for line in lines if line.strip()), "")


def read_skill_md(path: Path) -> SkillMd:
    """读 SKILL.md。frontmatter 用真正的 YAML 解析器读——宿主就是这么读的。"""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    closing = next((i for i, line in enumerate(lines) if i > 0 and line.strip() in ("---", "...")), None)
    if not lines or lines[0].strip() != "---" or closing is None:
        return SkillMd(
            {},
            "开头缺了能力说明（frontmatter）：第一行要是「---」，里面写 name 与 description，最后再用一行「---」结束",
            first_line(lines),
        )
    body = first_line(lines[closing + 1 :])
    try:
        data = yaml.safe_load("\n".join(lines[1:closing]))
    except yaml.YAMLError as error:
        said = " ".join(str(error).split())
        return SkillMd({}, f"frontmatter 不是合法的 YAML，宿主会读不出这个 skill。解析器的说法：{said[:200]}", body)
    if not isinstance(data, dict):
        return SkillMd({}, "frontmatter 应该是「名字: 值」那样的键值对", body)
    return SkillMd(data, "", body)


def check_skill_md(repo: Path, skill: Skill) -> list[Violation]:
    """一个 SKILL.md 守不守命名规范：有 name 与 description，name 就是目录名且是 mmb-拼音，正文第一行是中文本名。"""
    where = inside(repo, repo / skill.relative / "SKILL.md")
    md = read_skill_md(repo / skill.relative / "SKILL.md")
    problems: list[Violation] = []
    if md.error:
        problems.append(Violation(where, md.error))
    name = md.fields.get("name")
    if not isinstance(name, str) or not name.strip():
        problems.append(Violation(where, "缺少 name（frontmatter 里要有「name: mmb-<拼音>」）"))
    elif name != skill.name:
        problems.append(
            Violation(
                where,
                f"name 写的是「{name}」，与目录名「{skill.name}」不一致——宿主按目录名找 skill，两边必须一样",
            )
        )
    elif not SKILL_NAME.match(name) or len(name) > SKILL_NAME_MAX_LENGTH:
        problems.append(
            Violation(
                where,
                f"name 要用 mmb- 加中文拼音：只能有小写字母、数字、连字符，不超过 {SKILL_NAME_MAX_LENGTH} 个字符，"
                "例如 mmb-zhuizigao",
            )
        )
    description = md.fields.get("description")
    if not isinstance(description, str) or not description.strip():
        problems.append(
            Violation(where, "缺少 description（用中文写清这个 skill 做什么、什么时候用它；拼音的同音词靠它分辨）")
        )
    elif len(description) > DESCRIPTION_MAX_LENGTH:
        problems.append(Violation(where, f"description 超过 {DESCRIPTION_MAX_LENGTH} 个字符，宿主会读不下，请精简"))
    elif not CJK.search(description):
        problems.append(
            Violation(where, "description 里要用中文——拼音的同音词（比如 mmb-ticiqi 与 mmb-tishici）靠它分辨")
        )
    # 中文本名用一级标题：一个 # 加一个空格。二级及以下标题是正文里的小节，不是本名。
    title = md.first_line[2:].strip() if md.first_line.startswith("# ") else ""
    if not CJK.search(title):
        problems.append(
            Violation(where, "正文第一行要写中文本名，用一级标题，形如「# 采访」——拼音看不出来是哪个词，靠这一行说明")
        )
    return problems


def check_routes(repo: Path, skills: list[Skill]) -> list[Violation]:
    """问问的路由表覆盖全部已发布 skill——「路由器不说谎」：少了它，问问就可能指一个不存在的 skill。

    问问自己还没发布时不查（那时还没有路由表）。查两个方向：已发布的必须在表里、标「已发布」；
    表里标「已发布」的必须真的随包发布。
    """
    promoted = {skill for skill in skills if skill.promoted}
    if WENWEN not in promoted:
        return []
    path = repo / WENWEN.relative / ROUTES_FILE
    where = (WENWEN.relative / ROUTES_FILE).as_posix()
    if not path.is_file():
        return [Violation(where, "缺少问问的路由表：每个已发布的 skill 都要列在表里，还没做出来的标「还没上线」")]
    try:
        table = parse_routes(path)
    except RouteError as error:
        return [Violation(where, str(error))]
    problems: list[Violation] = []
    by_name = {route.name: route for route in table}
    for skill in sorted(promoted):
        route = by_name.get(skill.name)
        if route is None:
            problems.append(
                Violation(
                    skill_at(skill.bucket, skill.name),
                    f"已发布的 skill 在问问的路由表（{where}）里没有——加一个 skill 要同步改路由表"
                    "（AGENTS.md「加一个 skill」第 4 条），否则问问不会指它",
                )
            )
        elif not route.published:
            problems.append(
                Violation(
                    where,
                    f"{skill.name} 明明已发布，路由表里却标了「还没上线」——问问会跟会员说它不存在，这是说谎的路由器",
                )
            )
    promoted_names = {skill.name for skill in promoted}
    for route in table:
        if route.published and route.name not in promoted_names:
            problems.append(
                Violation(
                    where,
                    f"{route.name} 在路由表里标了「已发布」，但它并不随包发布——问问会指一个不存在的 skill，这是说谎的路由器",
                )
            )
    return problems


# 已发布 skill 的 SKILL.md 必须写清启动脚本打印的更新提醒怎么处理：
# 没有监工的宿主里，更新提醒全靠启动脚本那一步，AI 看到一段没人解释的提醒多半会忽略。
UPDATE_NOTICE_WORDS = ("更新提醒", "收尾时再问一句要不要")


def check_update_notice(repo: Path, skills: list[Skill]) -> list[Violation]:
    """已发布 skill 的 SKILL.md 要告诉 AI：开头有更新提醒时，先干活、收尾再问会员要不要升级。"""
    problems: list[Violation] = []
    for skill in sorted(skill for skill in skills if skill.promoted):
        where = inside(repo, repo / skill.relative / "SKILL.md")
        text = (repo / skill.relative / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        if all(word in text for word in UPDATE_NOTICE_WORDS):
            continue
        problems.append(
            Violation(
                where,
                "没写清启动脚本开头打印的「MMB 更新提醒」怎么处理。补一段：「开头如果有一段「MMB 更新提醒」："
                "GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级……」——"
                "没有监工的宿主里，更新提醒全靠这一步",
            )
        )
    return problems


def check_unique_names(skills: list[Skill]) -> list[Violation]:
    """全仓库的 skill 不能重名：安装时每个 skill 在宿主目录里占的就是它的名字。"""
    by_name: dict[str, list[Skill]] = {}
    for skill in skills:
        by_name.setdefault(skill.name, []).append(skill)
    problems: list[Violation] = []
    for group in by_name.values():
        for skill in group:
            if len(group) > 1:
                others = "、".join(skill_at(other.bucket, other.name) for other in group if other != skill)
                problems.append(Violation(skill_at(skill.bucket, skill.name), f"与 {others} 重名：全仓库的 skill 名字不能重复"))
    return problems


def imported_roots(source: str) -> set[str]:
    """一段 Python 代码 import 了哪些顶层模块：import 与 from … import 语句，
    加上 importlib.import_module("…")、__import__("…") 这两种写到字符串里的写法。读不懂的代码返回空集合。"""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            roots.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            if isinstance(node.func, ast.Attribute):
                called = node.func.attr
            elif isinstance(node.func, ast.Name):
                called = node.func.id
            else:
                called = ""
            if called in ("import_module", "__import__"):
                roots.add(node.args[0].value.split(".")[0])
    return roots


def check_feishu_via_cli(repo: Path) -> list[Violation]:
    """凡涉及飞书的访问与操作，一律通过 lark CLI：提到飞书的模块不许自己发网络请求、做浏览器自动化。"""
    root = repo / "mmb"
    if not root.is_dir():
        return []
    problems: list[Violation] = []
    for path in sorted(root.glob("*.py")):
        if path.name in FEISHU_CLI_EXEMPT:
            continue
        try:
            source = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not any(word in f"{path.name}\n{source}".lower() for word in FEISHU_WORDS):
            continue  # 跟飞书无关的模块各走各的：这里只管涉及飞书的
        caught = sorted(imported_roots(source) & set(DIRECT_ACCESS))
        if caught:
            problems.append(
                Violation(
                    inside(repo, path),
                    f"这个模块提到飞书，又自己 import 了 {'、'.join(caught)}：凡涉及飞书的访问与操作一律通过 lark CLI"
                    "（子进程调 lark-cli），不开网页、不做浏览器自动化（AGENTS.md「必须同时成立的约定」第 7 条）。"
                    "如果这里不是在访问会员的飞书、只是文字里提到了它，或者它就是回传收件箱那条路（ADR-0009），"
                    "把文件名加进 mmb/verify.py 的 FEISHU_CLI_EXEMPT 并写明理由。",
                )
            )
    return problems


def verify(repo: Path) -> list[Violation]:
    """检查一个仓库，返回全部不符合约定的地方；空列表表示全部通过。"""
    skills, problems = scan_buckets(repo)
    problems += check_convention_files(repo)
    problems += check_agreement(repo, skills)
    problems += check_routes(repo, skills)
    problems += check_update_notice(repo, skills)
    problems += check_symlinks(repo)
    problems += check_feishu_via_cli(repo)
    for skill in skills:
        problems += check_skill_md(repo, skill)
    problems += check_unique_names(skills)
    return problems


def main(argv: list[str] | None = None) -> int:
    """校验命令的入口：解析参数，返回退出码。"""
    configure_stdio()
    parser = argparse.ArgumentParser(
        prog="python3 verify.py",
        description="检查一个仓库守不守 Make Money Buddy 的包约定。给维护者和 CI 用。",
    )
    parser.add_argument("repo", nargs="?", default=".", help="要检查的仓库目录，默认是本仓库")
    args = parser.parse_args(argv)
    problems = verify(Path(args.repo).resolve())
    if problems:
        print(f"发现 {len(problems)} 处不符合约定：")
        for problem in problems:
            print(f"  - {problem}")
        print("修复方法：按上面的说明逐条改；约定本身写在 AGENTS.md 里。")
        return 1
    print(
        "全部检查通过：约定文件完整，桶、清单与 README 说的是同一批已发布 skill，"
        "问问的路由表覆盖了它们，SKILL.md 合规、名字不重复，更新提醒写清了，"
        "没有提交符号链接，提到飞书的模块只经 lark CLI。"
    )
    return 0
