"""校验命令的对外行为：给一个仓库，它报出哪些不变量被破坏了。

全部走真实入口——用子进程运行仓库里的 verify.py，只看它报了什么、退出码是几。
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import CAIFANG, REPO_ROOT, RunResult, SampleSkill, run_git, run_python, write_package

MANIFEST = Path(".claude-plugin") / "plugin.json"
GONE = SampleSkill("xuanti", "mmb-xuanti", "选题")  # 夹具里并不存在的 skill
WENWEN = SampleSkill("rukou", "mmb-wenwen", "问问")

# 一份合规的路由表：两个已发布的 skill 各占一块，都标「已发布」。
GOOD_ROUTES = """# 路由表

## 采访（/mmb-caifang）

状态：已发布
管什么：把模糊的想法一次一个问题问清楚。
触发词：采访、想清楚

- 正：帮我想清楚
- 反：我接下来该干什么

## 问问（/mmb-wenwen）

状态：已发布
管什么：指出下一步该用哪个 skill。
触发词：接下来、下一步

- 正：我接下来该干什么
- 反：帮我想清楚
"""


def write_routes(repo: Path, text: str = GOOD_ROUTES) -> None:
    """把一份路由表写进问问的 skill 目录。"""
    (repo / WENWEN.relative / "routes.md").write_text(text, encoding="utf-8")


@pytest.fixture
def verify() -> Callable[..., RunResult]:
    """对一个仓库运行仓库里的校验命令 verify.py。"""

    def run(repo: Path) -> RunResult:
        return run_python(REPO_ROOT / "verify.py", repo.as_posix(), cwd=REPO_ROOT)

    return run


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """一个合规的最小仓库：11 个桶齐全，1 个已发布 skill，README 与清单都列着它。"""
    good = tmp_path / "repo"
    good.mkdir()
    write_package(good)
    return good


def manifest_of(repo: Path) -> dict[str, object]:
    data = json.loads((repo / MANIFEST).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def write_manifest(repo: Path, skills: list[str]) -> None:
    data = manifest_of(repo)
    data["skills"] = skills
    (repo / MANIFEST).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def test_合规的仓库什么都不报(repo: Path, verify: Callable[..., RunResult]) -> None:
    result = verify(repo)

    assert result.code == 0, result.output
    assert "通过" in result.output, result.output


def test_目录里有这个已发布_skill_但_README_没列(repo: Path, verify: Callable[..., RunResult]) -> None:
    readme = repo / "README.md"
    listed = f"- [{CAIFANG.name}]({CAIFANG.relative}/SKILL.md) — 采访\n"
    readme.write_text(readme.read_text(encoding="utf-8").replace(listed, ""), encoding="utf-8")

    result = verify(repo)

    assert result.code == 1
    assert "README" in result.output, result.output
    assert CAIFANG.name in result.output, result.output


def test_README_列了目录里没有的_skill(repo: Path, verify: Callable[..., RunResult]) -> None:
    readme = repo / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + f"- [选题]({GONE.relative}/SKILL.md)\n",
        encoding="utf-8",
    )

    result = verify(repo)

    assert result.code == 1
    assert "README" in result.output, result.output
    assert GONE.name in result.output, result.output


def test_目录里有这个已发布_skill_但清单没列(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_manifest(repo, [])

    result = verify(repo)

    assert result.code == 1
    assert "plugin.json" in result.output, result.output
    assert CAIFANG.name in result.output, result.output


def test_清单列了目录里没有的_skill(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_manifest(repo, [f"./{CAIFANG.relative}", f"./{GONE.relative}"])

    result = verify(repo)

    assert result.code == 1
    assert "plugin.json" in result.output, result.output
    assert GONE.name in result.output, result.output


def test_清单里的路径不是约定的写法_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    """安装命令与校验命令对「怎么写才算数」是同一个规则：只认 ./skills/<桶>/<名字>。"""
    write_manifest(repo, [f"./{CAIFANG.relative}/SKILL.md"])

    result = verify(repo)

    assert result.code == 1
    assert "plugin.json" in result.output and "SKILL.md" in result.output, result.output


def test_不发布的桶里的_skill_不该出现在_README_和清单里(repo: Path, verify: Callable[..., RunResult]) -> None:
    draft = SampleSkill("in-progress", "mmb-tishici", "提示词")
    write_package(repo, (CAIFANG, draft))
    readme = repo / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8") + f"- [{draft.name}]({draft.relative}/SKILL.md)\n",
        encoding="utf-8",
    )
    write_manifest(repo, [f"./{CAIFANG.relative}", f"./{draft.relative}"])

    result = verify(repo)

    assert result.code == 1
    assert "README" in result.output, result.output
    assert "plugin.json" in result.output, result.output
    assert draft.name in result.output, result.output


def test_skill_挪了桶之后_README_和清单还指着老位置_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    shutil.move(repo / CAIFANG.relative, repo / "skills" / "xuanti" / CAIFANG.name)

    result = verify(repo)

    assert result.code == 1
    assert "README" in result.output, result.output
    assert "plugin.json" in result.output, result.output
    assert CAIFANG.name in result.output, result.output


def test_README_里的链接没指到_SKILL_md_不算列了(repo: Path, verify: Callable[..., RunResult]) -> None:
    readme = repo / "README.md"
    readme.write_text(
        readme.read_text(encoding="utf-8").replace(f"{CAIFANG.relative}/SKILL.md", CAIFANG.relative),
        encoding="utf-8",
    )

    result = verify(repo)

    assert result.code == 1
    assert "README" in result.output, result.output


def test_桶目录不齐全_要报缺了哪个(repo: Path, verify: Callable[..., RunResult]) -> None:
    shutil.rmtree(repo / "skills" / "fupan")

    result = verify(repo)

    assert result.code == 1
    assert "fupan" in result.output, result.output


def test_skills_下出现约定之外的桶_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "skills" / "misc").mkdir()

    result = verify(repo)

    assert result.code == 1
    assert "misc" in result.output, result.output
    assert "yunying" in result.output  # 顺带告诉会员约定的桶有哪些


def test_桶里没有_README_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "skills" / "jianji" / "README.md").unlink()

    result = verify(repo)

    assert result.code == 1
    assert "jianji/README.md" in result.output, result.output


def test_桶里出现不是_skill_的目录或文件_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "skills" / "zhizuo" / "半成品").mkdir()
    (repo / "skills" / "zhizuo" / "杂项.txt").write_text("不知道是什么\n", encoding="utf-8")

    result = verify(repo)

    assert result.code == 1
    assert "半成品" in result.output, result.output
    assert "杂项.txt" in result.output, result.output


def test_系统自动生成的隐藏文件不算杂项(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "skills" / "zhizuo" / ".DS_Store").write_bytes(b"\x00")

    result = verify(repo)

    assert result.code == 0, result.output


# ---- SKILL.md 的命名与 frontmatter ----


def skill_file(repo: Path, skill: SampleSkill = CAIFANG) -> Path:
    return repo / skill.relative / "SKILL.md"


def write_skill_md(repo: Path, text: str, skill: SampleSkill = CAIFANG) -> None:
    skill_file(repo, skill).write_text(text, encoding="utf-8")


def test_SKILL_md_没有_description_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\nname: mmb-caifang\n---\n\n# 采访\n")

    result = verify(repo)

    assert result.code == 1
    assert "description" in result.output, result.output
    assert "skills/rukou/mmb-caifang/SKILL.md" in result.output, result.output


def test_SKILL_md_没有_name_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\ndescription: 采访：示例说明。\n---\n\n# 采访\n")

    result = verify(repo)

    assert result.code == 1
    assert "name" in result.output, result.output


def test_frontmatter_不是合法的_YAML_要报出来_因为宿主会读不出这个_skill(
    repo: Path, verify: Callable[..., RunResult]
) -> None:
    write_skill_md(repo, "---\nname: mmb-caifang\ndescription: 采访: 半角冒号加空格\n---\n\n# 采访\n")

    result = verify(repo)

    assert result.code == 1
    assert "YAML" in result.output, result.output


def test_连_frontmatter_都没有_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "# 采访\n\n没有能力说明。\n")

    result = verify(repo)

    assert result.code == 1
    assert "frontmatter" in result.output, result.output


def test_name_与目录名不一致_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\nname: mmb-other\ndescription: 采访：示例说明。\n---\n\n# 采访\n")

    result = verify(repo)

    assert result.code == 1
    assert "mmb-other" in result.output, result.output


def test_name_不是_mmb_加拼音_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    odd = SampleSkill("rukou", "mmb_Caifang", "采访")
    (repo / odd.relative).mkdir()
    write_skill_md(repo, f"---\nname: {odd.name}\ndescription: 采访：示例说明。\n---\n\n# 采访\n", odd)

    result = verify(repo)

    assert result.code == 1
    assert odd.name in result.output, result.output
    assert "拼音" in result.output, result.output


def test_name_超过_64_个字符_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    long_name = "mmb-" + "a" * 70
    odd = SampleSkill("rukou", long_name, "采访")
    (repo / odd.relative).mkdir()
    write_skill_md(repo, f"---\nname: {odd.name}\ndescription: 采访：示例说明。\n---\n\n# 采访\n", odd)

    result = verify(repo)

    assert result.code == 1
    assert "64" in result.output, result.output


def test_description_超过_1024_个字符_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, f"---\nname: mmb-caifang\ndescription: {'说明' * 600}\n---\n\n# 采访\n")

    result = verify(repo)

    assert result.code == 1
    assert "1024" in result.output, result.output


def test_正文第一行不是中文本名_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\nname: mmb-caifang\ndescription: 采访：示例说明。\n---\n\n先说清楚这个 skill 是干什么的。\n")

    result = verify(repo)

    assert result.code == 1
    assert "第一行" in result.output, result.output


def test_正文第一行是英文标题也算没写中文本名(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\nname: mmb-caifang\ndescription: 采访：示例说明。\n---\n\n# Caifang\n")

    result = verify(repo)

    assert result.code == 1
    assert "第一行" in result.output, result.output


def test_正文第一行用了二级标题_不算中文本名(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(repo, "---\nname: mmb-caifang\ndescription: 采访：示例说明。\n---\n\n## 下面讲怎么用这个 skill\n")

    result = verify(repo)

    assert result.code == 1
    assert "第一行" in result.output, result.output


def test_description_里一个汉字都没有_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    """拼音的同音词（mmb-ticiqi 与 mmb-tishici）靠 description 里的中文分辨。"""
    write_skill_md(
        repo, "---\nname: mmb-caifang\ndescription: Sharpen a vague idea by asking one question at a time.\n---\n\n# 采访\n"
    )

    result = verify(repo)

    assert result.code == 1
    assert "description" in result.output and "中文" in result.output, result.output


def test_frontmatter_里还有列表式的其它字段_照样合规(repo: Path, verify: Callable[..., RunResult]) -> None:
    write_skill_md(
        repo,
        "---\nname: mmb-caifang\ndescription: 采访：示例说明。\nallowed-tools:\n  - Read\n  - Bash(git:*)\n---\n\n# 采访\n\n"
        "开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。收尾时再问一句要不要现在升级。\n",
    )

    result = verify(repo)

    assert result.code == 0, result.output


def test_两个桶里有同名的_skill_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    twin = SampleSkill("in-progress", CAIFANG.name, "采访")
    (repo / twin.relative).mkdir()
    write_skill_md(repo, f"---\nname: {twin.name}\ndescription: 采访：示例说明。\n---\n\n# 采访\n", twin)

    result = verify(repo)

    assert result.code == 1
    assert CAIFANG.name in result.output, result.output
    assert "重名" in result.output, result.output


def test_不发布的桶里的_skill_同样要守命名规范(repo: Path, verify: Callable[..., RunResult]) -> None:
    draft = SampleSkill("in-progress", "mmb-tishici", "提示词")
    (repo / draft.relative).mkdir()
    write_skill_md(repo, "---\ndescription: 忘了写 name。\n---\n\n# 提示词\n", draft)

    result = verify(repo)

    assert result.code == 1
    assert "in-progress/mmb-tishici/SKILL.md" in result.output, result.output


# ---- 约定文件与符号链接 ----


def test_CLAUDE_md_可以写最高法律(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "CLAUDE.md").write_text("# 最高法律\n\n@AGENTS.md\n", encoding="utf-8")

    result = verify(repo)

    assert result.code == 0, result.output


def test_CLAUDE_md_没有引入_AGENTS_md_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "CLAUDE.md").write_text("# 最高法律\n\n不要改动任务目标。\n", encoding="utf-8")

    result = verify(repo)

    assert result.code == 1
    assert "CLAUDE.md" in result.output, result.output


def test_CLAUDE_md_缺失或_AGENTS_md_是空的_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "CLAUDE.md").unlink()
    (repo / "AGENTS.md").write_text("", encoding="utf-8")

    result = verify(repo)

    assert result.code == 1
    assert "CLAUDE.md" in result.output, result.output
    assert "AGENTS.md" in result.output, result.output


def test_仓库里提交了符号链接_要报出来(tmp_path: Path, verify: Callable[..., RunResult]) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    write_package(repo)
    (repo / "docs").mkdir()
    shortcut = repo / "docs" / "shortcut.md"
    try:
        shortcut.symlink_to(repo / "README.md")
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"这台机器建不了符号链接：{error}")
    run_git(repo, "init", "--quiet")
    run_git(repo, "add", "--all")
    run_git(repo, "commit", "--quiet", "--message=带符号链接")

    result = verify(repo)

    assert result.code == 1, result.output
    assert "符号链接" in result.output, result.output
    assert "docs/shortcut.md" in result.output, result.output


def test_不是_git_仓库时_磁盘上的符号链接也要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "docs").mkdir()
    try:
        (repo / "docs" / "shortcut.md").symlink_to(repo / "README.md")
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"这台机器建不了符号链接：{error}")

    result = verify(repo)

    assert result.code == 1, result.output
    assert "符号链接" in result.output, result.output


# ---- 问问的路由表：覆盖全部已发布 skill（「路由器不说谎」，规格书 Testing Decisions）----


@pytest.fixture
def routed_repo(tmp_path: Path) -> Path:
    """一个带问问的合规仓库：采访与问问都发布，路由表两个都列了。"""
    repo = tmp_path / "routed"
    repo.mkdir()
    write_package(repo, (CAIFANG, WENWEN))
    write_routes(repo)
    return repo


def test_问问发布了_路由表覆盖全部已发布skill_通过(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    result = verify(routed_repo)

    assert result.code == 0, result.output


def test_问问还没发布时_不查路由表(repo: Path, verify: Callable[..., RunResult]) -> None:
    """问问自己还没进包的仓库（比如它做出来之前）：没有路由表可查，这一条跳过。"""
    result = verify(repo)

    assert result.code == 0, result.output


def test_路由表文件不见了_要报出来(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    (routed_repo / WENWEN.relative / "routes.md").unlink()

    result = verify(routed_repo)

    assert result.code == 1, result.output
    assert "routes.md" in result.output, result.output


def test_已发布的skill_路由表里没有它_要报出来(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    only_wenwen = GOOD_ROUTES[GOOD_ROUTES.index("## 问问"):]
    write_routes(routed_repo, "# 路由表\n\n" + only_wenwen)

    result = verify(routed_repo)

    assert result.code == 1, result.output
    assert "mmb-caifang" in result.output and "路由表" in result.output, result.output


def test_已发布的skill_标成了还没上线_要报出来(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    demoted = GOOD_ROUTES.replace("状态：已发布", "状态：还没上线", 1).replace(
        "触发词：采访、想清楚\n\n- 正：帮我想清楚\n- 反：我接下来该干什么\n", ""
    )
    write_routes(routed_repo, demoted)

    result = verify(routed_repo)

    assert result.code == 1, result.output
    assert "mmb-caifang" in result.output, result.output
    assert "还没上线" in result.output, result.output


def test_路由表把没随包发布的标成已发布_要报出来(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    lying = GOOD_ROUTES + (
        "\n## 选题（/mmb-xuanti）\n\n状态：已发布\n管什么：出选题。\n触发词：选题\n\n- 正：帮我出个选题\n- 反：我接下来该干什么\n"
    )
    write_routes(routed_repo, lying)

    result = verify(routed_repo)

    assert result.code == 1, result.output
    assert "mmb-xuanti" in result.output, result.output
    assert "说谎" in result.output or "并不随包发布" in result.output, result.output


def test_路由表读不懂_要报出来(routed_repo: Path, verify: Callable[..., RunResult]) -> None:
    write_routes(routed_repo, "# 路由表\n\n## 采访（/mmb-caifang）\n\n状态：拿不准\n")

    result = verify(routed_repo)

    assert result.code == 1, result.output
    assert "路由表" in result.output, result.output


# ---- 凡涉及飞书的访问与操作，一律通过 lark CLI（AGENTS.md「必须同时成立的约定」第 7 条） ----


def test_提到飞书的模块自己发网络请求或做浏览器自动化_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    """管得了的一半是机械检查：包里提到飞书的模块，不许自己 import 能发网络请求或做浏览器自动化的模块。"""
    (repo / "mmb").mkdir()
    (repo / "mmb" / "feishu_drive.py").write_text(
        '"""飞书云盘。"""\nimport urllib.request\nimport playwright\n', encoding="utf-8"
    )

    result = verify(repo)

    assert result.code == 1, result.output
    assert "mmb/feishu_drive.py" in result.output and "lark CLI" in result.output, result.output
    assert "urllib" in result.output and "playwright" in result.output, result.output


def test_提到飞书的模块偷偷动态_import_浏览器自动化_也要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "mmb").mkdir()
    (repo / "mmb" / "lark_docs.py").write_text(
        '"""读飞书文档。"""\nimport importlib\nbrowser = importlib.import_module("playwright.sync_api")\n', encoding="utf-8"
    )

    result = verify(repo)

    assert result.code == 1, result.output
    assert "mmb/lark_docs.py" in result.output and "playwright" in result.output, result.output


def test_提到飞书的模块只经子进程调_lark_cli_不报_回传收件箱那一个是写明的例外(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "mmb").mkdir()
    (repo / "mmb" / "feishu.py").write_text('"""飞书资料：经 lark CLI。"""\nimport subprocess\n', encoding="utf-8")
    (repo / "mmb" / "feedback.py").write_text(
        '"""诊断结论回传：往收件箱的投递地址投一份结论（ADR-0009）。"""\nimport urllib.request\n', encoding="utf-8"
    )

    result = verify(repo)

    assert result.code == 0, result.output


def test_跟飞书无关的模块_各走各的_不报(repo: Path, verify: Callable[..., RunResult]) -> None:
    (repo / "mmb").mkdir()
    (repo / "mmb" / "shouquan.py").write_text(
        '"""授权读取：抖音官方 CLI 与小红书 / 视频号的浏览器只读。"""\nimport urllib.parse\nfrom playwright.sync_api import sync_playwright\n',
        encoding="utf-8",
    )
    (repo / "mmb" / "update.py").write_text('"""更新提醒：问 GitHub。"""\nimport urllib.request\n', encoding="utf-8")


def test_已发布_skill_没写更新提醒怎么处理_要报出来(repo: Path, verify: Callable[..., RunResult]) -> None:
    """没有监工的宿主里，更新提醒全靠启动脚本那一步；SKILL.md 得告诉 AI 收尾时问一句。"""
    (repo / CAIFANG.relative / "SKILL.md").write_text(
        "---\nname: mmb-caifang\ndescription: 采访：示例说明，写在这里是为了通过命名规范检查。\n---\n\n# 采访\n\n正文。\n",
        encoding="utf-8",
    )

    result = verify(repo)

    assert result.code == 1, result.output
    assert "更新提醒" in result.output and CAIFANG.name in result.output, result.output


def test_不发布的_skill_不用写更新提醒(repo: Path, verify: Callable[..., RunResult]) -> None:
    """生命周期桶里的 skill 不随包发布，不会在会员的对话里启动，不要求这一段。"""
    draft = SampleSkill("in-progress", "mmb-draft", "草稿")
    write_package(repo, (CAIFANG, draft))
    (repo / draft.relative / "SKILL.md").write_text(
        "---\nname: mmb-draft\ndescription: 草稿：示例说明，写在这里是为了通过命名规范检查。\n---\n\n# 草稿\n\n正文。\n",
        encoding="utf-8",
    )

    result = verify(repo)

    assert result.code == 0, result.output
