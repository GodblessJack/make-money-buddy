"""发版命令：把后台仓库里的发布包同步到公开仓库。只测对外行为——命令的输出与退出码、冒充公开仓库的裸仓库里出现了什么。

不发真的网络请求：公开仓库用本地的裸仓库冒充。发版前的检查（假装会员装一遍）用的是临时家目录，
维护者自己的家目录里不该多出任何东西。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import CAIFANG, REPO_ROOT, XUANTI, RunResult, add_installer, run_git, run_python, write_package

# 后台仓库里有、但不该出门的东西：发版后公开仓库里不能出现这些开头（或这些文件）。
PRIVATE = ("docs/", "交接文档/", "tests/", "teleprompter/", ".scratch/", "skills/personal/", "skills/xuanti/mmb-wip/")

# 测试快照（ci 分支）比发布包多带 tests/ 这类东西，但私有的内容一样不能出门。
# 这里按「内容」写：skills/<桶>/README.md 是为校验命令带上的空桶说明，不算私有的 skill。
CI_PRIVATE = (
    "docs/",
    "交接文档/",
    "teleprompter/",
    ".scratch/",
    "site/",
    "skills/personal/mmb-",
    "skills/in-progress/mmb-",
    "skills/deprecated/mmb-",
    "skills/xuanti/mmb-wip/",
)
NOT_SHIPPED = (
    "verify.py",
    "AGENTS.md",
    "CLAUDE.md",
    "release.py",
    "mmb/release.json",
    "mmb/release.py",
    "mmb/verify.py",
    "skills/rukou/README.md",
)


@pytest.fixture
def public(tmp_path: Path) -> Path:
    """冒充公开仓库的裸仓库。"""
    bare = tmp_path / "public.git"
    run_git(tmp_path, "init", "--bare", "-b", "main", str(bare))
    return bare


def files_in(repo: Path, ref: str = "HEAD") -> list[str]:
    """裸仓库里某个提交带的所有文件（相对路径），按字典序。"""
    return sorted(run_git(repo, "ls-tree", "-r", "--name-only", ref).stdout.split())


def shown(repo: Path, path: str, ref: str = "HEAD") -> str:
    """裸仓库里某个提交里的一个文件的内容。"""
    return run_git(repo, "show", f"{ref}:{path}").stdout


def head(repo: Path) -> str:
    return run_git(repo, "rev-parse", "HEAD").stdout.strip()


def refs(repo: Path) -> set[str]:
    """裸仓库里现有的分支与标签的完整名字。"""
    return set(run_git(repo, "for-each-ref", "--format=%(refname)").stdout.split())


def make_studio(tmp_path: Path, public: Path, version: str = "0.1.0") -> Path:
    """后台仓库：有安装命令、清单里列的两个 skill、发版命令，也有一堆不该出门的东西。"""
    repo = tmp_path / "studio"
    repo.mkdir()
    write_package(repo, (CAIFANG, XUANTI))
    add_installer(repo)
    shutil.copy2(REPO_ROOT / "release.py", repo / "release.py")
    plugin = repo / ".claude-plugin" / "plugin.json"
    data = json.loads(plugin.read_text(encoding="utf-8"))
    data["version"] = version
    plugin.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (repo / "mmb" / "release.json").write_text(json.dumps({"repo": str(public)}) + "\n", encoding="utf-8")
    readme = "".join(
        [
            "# 测试包\n",
            "\n",
            "## 安装\n",
            "\n",
            "python3 install.py\n",
            "\n",
            "## 已发布 skill\n",
            "\n",
            f"- [mmb-caifang]({CAIFANG.relative}/SKILL.md) — 采访\n",
            f"- [mmb-xuanti]({XUANTI.relative}/SKILL.md) — 选题\n",
            "\n",
            "<!-- 后台仓库：从这一行起只留在后台，发版时不带出去 -->\n",
            "\n",
            "## 交接文档\n",
            "\n",
            "私有的。\n",
        ]
    )
    (repo / "README.md").write_text(readme, encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    for name in (
        "docs/设计.md",
        "交接文档/资料.md",
        "teleprompter/index.html",
        "site/index.html",
        ".scratch/mmb-v1/任务.md",
        "skills/personal/mmb-private/SKILL.md",
        "skills/in-progress/mmb-wip/SKILL.md",
        "skills/xuanti/mmb-wip/SKILL.md",
    ):
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("私有的。\n", encoding="utf-8")
    # 测试快照里要能跑 pytest：给一份能收集、能过的测试。
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_私有的测试() -> None:\n    assert True\n", encoding="utf-8")
    # 测试快照比发布包多带的东西：测试自己的依赖与配置、校验入口。
    (repo / "requirements-dev.txt").write_text("pytest>=7\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', encoding="utf-8")
    shutil.copy2(REPO_ROOT / "verify.py", repo / "verify.py")
    run_git(repo, "init", "-q", "-b", "main")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "第一次提交")
    return repo


@pytest.fixture
def studio(tmp_path: Path, public: Path) -> Path:
    return make_studio(tmp_path, public)


@pytest.fixture
def release(studio: Path) -> Callable[..., RunResult]:
    """在后台仓库里运行 `python3 release.py …`。"""

    def run(*args: str, repo: Path | None = None, input_text: str | None = None) -> RunResult:
        return run_python(
            (repo or studio) / "release.py", *args, cwd=repo or studio, input_bytes=None if input_text is None else input_text.encode("utf-8")
        )

    return run


def bump(studio: Path, version: str) -> None:
    """递增后台仓库清单里的版本号并提交。"""
    plugin = studio / ".claude-plugin" / "plugin.json"
    data = json.loads(plugin.read_text(encoding="utf-8"))
    data["version"] = version
    plugin.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", f"发 {version}")


def test_发版后_公开仓库里只有发布包_一条提交带版本号和来源(home: Path, public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    source = head(studio)

    result = release("--yes")

    assert result.code == 0, result.output
    assert "已发版 0.1.0" in result.output and "Traceback" not in result.output, result.output
    files = files_in(public)
    for wanted in (
        "install.py",
        "README.md",
        ".gitignore",
        ".claude-plugin/plugin.json",
        "mmb/installer.py",
        "mmb/brain_engine.py",
        "mmb/dependencies.py",
        "mmb/feedback.json",
        "mmb/routes.py",  # 监工在会员机器上读问问的路由表要用它
    ):
        assert wanted in files, files
    assert f"{CAIFANG.relative}/SKILL.md" in files and f"{XUANTI.relative}/SKILL.md" in files, files
    # 公开仓库的顶层只有发布包的这几样
    assert {name.split("/")[0] for name in files} == {".claude-plugin", ".gitignore", "README.md", "install.py", "mmb", "skills"}, files
    for name in files:
        assert not name.startswith(PRIVATE), name
        assert name not in NOT_SHIPPED, name
        assert "__pycache__" not in name, name
    # 一条提交：带版本号，注明来自后台仓库的哪一次
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"
    assert run_git(public, "log", "-1", "--format=%s").stdout.strip() == f"v0.1.0：发版（来自后台仓库提交 {source[:7]}）"
    assert run_git(public, "tag", "-l").stdout.split() == ["v0.1.0"]
    assert json.loads(shown(public, ".claude-plugin/plugin.json"))["version"] == "0.1.0"
    # 给会员看的说明：分界标记之前的部分，后面私有的不带
    readme = shown(public, "README.md")
    assert "## 安装" in readme and "交接文档" not in readme, readme
    # 发版不动后台仓库，也不动维护者自己的家目录
    assert head(studio) == source and not run_git(studio, "status", "--porcelain").stdout
    assert not (home / ".claude" / "skills").exists() and not (home / ".mmb").exists()


def no_commits(public: Path) -> bool:
    """公开仓库里一条提交都没有。"""
    return run_git(public, "rev-list", "--all", "--count").stdout.strip() == "0"


def test_只列不发_公开仓库一条提交都不多(public: Path, release: Callable[..., RunResult]) -> None:
    result = release("--dry-run")

    assert result.code == 0, result.output
    assert "只列不发" in result.output and "0.1.0" in result.output, result.output
    listed = result.output.split("测试快照")[0].splitlines()  # 只看发布包那一段；测试快照的清单另有一段
    assert "  install.py" in listed and f"  {CAIFANG.relative}/SKILL.md" in listed, result.output
    for line in listed:
        name = line.strip()
        assert not name.startswith(PRIVATE), line
        assert name not in NOT_SHIPPED, line
    assert no_commits(public)


def test_只检查不发(home: Path, public: Path, release: Callable[..., RunResult]) -> None:
    result = release("--check")

    assert result.code == 0, result.output
    assert "假装会员把这一版装一遍" in result.output and "安装、自检、卸载都正常" in result.output, result.output
    # 只检查也会把测试快照摊开、在本地跑一遍 pytest，但一条分支都不推
    assert "测试快照" in result.output and "  tests/test_x.py" in result.output.splitlines(), result.output
    assert "只检查不发" in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public) and "refs/heads/ci" not in refs(public)
    assert not (home / ".claude" / "skills").exists() and not (home / ".mmb").exists()


def test_发版后_公开仓库多一条_ci_分支_只放测试快照(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    """发布包推到 main 与标签之后，另有一份测试快照推到 ci 分支：三系统测试在那边跑。"""
    result = release("--yes")

    assert result.code == 0, result.output
    assert "测试快照" in result.output and "Actions" in result.output, result.output
    assert refs(public) == {"refs/heads/main", "refs/heads/ci", "refs/tags/v0.1.0"}, refs(public)
    assert run_git(public, "rev-list", "--count", "refs/heads/ci").stdout.strip() == "1"
    assert "测试快照" in run_git(public, "log", "-1", "--format=%s", "refs/heads/ci").stdout, result.output
    ci = files_in(public, "refs/heads/ci")
    for wanted in (
        "tests/test_x.py",
        "requirements-dev.txt",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        "install.py",
        "AGENTS.md",
        "CLAUDE.md",
        "release.py",
        "verify.py",
        "mmb/release.py",
        "mmb/verify.py",
        "mmb/routes.py",
        "skills/rukou/README.md",  # 校验命令要查桶是否齐全
    ):
        assert wanted in ci, ci
    for name in ci:
        assert not name.startswith(CI_PRIVATE), name
    # README 仍只带分界标记之前给会员看的部分
    readme = shown(public, "README.md", "refs/heads/ci")
    assert "## 安装" in readme and "交接文档" not in readme and "后台仓库：从这一行起" not in readme, readme
    # 生成的 ci 工作流：只由 ci 分支触发，三个系统都跑，安装步骤按系统分开，不带后台仓库的开关
    workflow = shown(public, ".github/workflows/ci.yml", "refs/heads/ci")
    assert "branches: [ci]" in workflow and "MMB_HOSTED_CI" not in workflow, workflow
    for system in ("ubuntu-latest", "macos-latest", "windows-latest"):
        assert system in workflow, workflow
    assert "attestations: read" not in workflow and "GH_TOKEN" not in workflow, workflow
    assert "py install.py" in workflow and "python3 install.py" in workflow, workflow
    # 发布包的 main 分支不受影响：还是只有发布包
    for name in files_in(public, "refs/heads/main"):
        assert not name.startswith(("tests/", ".github/")), name


def test_只列不发_测试快照的文件也单独列出来(public: Path, release: Callable[..., RunResult]) -> None:
    result = release("--dry-run")

    assert result.code == 0 and "测试快照" in result.output, result.output
    listed = result.output.splitlines()
    for wanted in (
        "  tests/test_x.py",
        "  requirements-dev.txt",
        "  pyproject.toml",
        "  .github/workflows/ci.yml",
        "  release.py",
        "  verify.py",
    ):
        assert wanted in listed, result.output
    assert no_commits(public)


def test_每次发版_ci_分支整体覆盖_只留这次的快照(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    assert release("--yes").code == 0
    first = run_git(public, "rev-parse", "refs/heads/ci").stdout.strip()
    bump(studio, "0.2.0")

    assert release("--yes").code == 0
    second = run_git(public, "rev-parse", "refs/heads/ci").stdout.strip()

    assert first != second
    assert run_git(public, "rev-list", "--count", "refs/heads/ci").stdout.strip() == "1"
    assert json.loads(shown(public, ".claude-plugin/plugin.json", "refs/heads/ci"))["version"] == "0.2.0"


@pytest.mark.skipif(sys.platform == "win32", reason="裸仓库的钩子脚本在 Windows 上不一定会跑")
def test_ci_推不上去时_发版照样成功_并如实说(
    public: Path, release: Callable[..., RunResult]
) -> None:
    """发布包已经发出去了：ci 分支推不上去不能让整次发版失败，也不能说成「测试跑了」。"""
    hooks = public / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "update").write_text(
        '#!/bin/sh\ncase "$1" in refs/heads/ci) echo "ci 分支被拒（演示）" >&2; exit 1 ;; esac\nexit 0\n', encoding="utf-8"
    )
    (hooks / "update").chmod(0o755)

    result = release("--yes")

    assert result.code == 0, result.output
    assert "已发版 0.1.0" in result.output, result.output
    assert "测试快照没推上去" in result.output and "没跑" in result.output, result.output
    assert "Traceback" not in result.output
    assert refs(public) == {"refs/heads/main", "refs/tags/v0.1.0"}, refs(public)


def test_快照里本地试跑不绿就不推_ci_发布包照常发(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    failing = studio / "tests" / "test_会失败.py"
    failing.write_text("def test_会失败() -> None:\n    assert False\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "加一条会失败的测试")

    result = release("--yes")

    assert result.code == 0, result.output
    assert "已发版 0.1.0" in result.output, result.output
    assert "测试快照没有推" in result.output and "没跑绿" in result.output, result.output
    assert "Traceback" not in result.output
    assert refs(public) == {"refs/heads/main", "refs/tags/v0.1.0"}, refs(public)


def test_快照里连收集都出错时_不把_pytest_的_traceback_甩出来(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    """收集/导入错误时 pytest 会打一大段堆栈；发版输出只留哪条出错与最后一行汇总。"""
    broken = studio / "tests" / "test_导入就崩.py"
    broken.write_text("import 这个模块不存在_演示用\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "加一条导入就崩的测试")

    result = release("--yes")

    assert result.code == 0 and "已发版 0.1.0" in result.output, result.output
    assert "测试快照没有推" in result.output and "test_导入就崩.py" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert refs(public) == {"refs/heads/main", "refs/tags/v0.1.0"}, refs(public)


def test_版本号不比公开仓库里的新就不发_递增之后再发_会员拉取一下就到新版(
    public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path
) -> None:
    assert release("--yes").code == 0
    member = tmp_path / "member"
    run_git(tmp_path, "clone", "-q", str(public), str(member))  # 一个已经装了的会员

    again = release("--yes")  # 版本号没动就想再发一次

    assert again.code == 1 and "不比公开仓库里的 0.1.0 新" in again.output, again.output
    assert "Traceback" not in again.output and run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"

    bump(studio, "0.2.0")
    (studio / "README.md").write_text("# 测试包\n\n## 安装\n\n新版的说明。\n\n<!-- 后台仓库：从这一行起只留在后台，发版时不带出去 -->\n\n## 交接文档\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "改说明")
    second = release("--yes")

    assert second.code == 0 and "已发版 0.2.0" in second.output, second.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "2"  # 上一版的记录留着
    assert sorted(run_git(public, "tag", "-l").stdout.split()) == ["v0.1.0", "v0.2.0"]
    assert "新版的说明" in shown(public, "README.md") and "交接文档" not in shown(public, "README.md")
    run_git(member, "pull", "-q")
    assert json.loads((member / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"] == "0.2.0"


def test_只列不发时_有没提交的改动也提醒一句_但不拦(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    """只列不发列的是已经提交的内容，不会被没提交的改动绊住；但不提醒的话，真发版时被拦会觉得莫名其妙。"""
    (studio / "README.md").write_text("改了还没提交\n", encoding="utf-8")

    result = release("--dry-run")

    assert result.code == 0 and "只列不发" in result.output, result.output
    assert "注意：后台仓库里还有没提交的改动" in result.output and "README.md" in result.output, result.output
    assert no_commits(public)


def test_后台仓库里还有没提交的改动就不发_说清是哪些文件(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    (studio / "README.md").write_text("改了还没提交\n", encoding="utf-8")

    result = release("--yes")

    assert result.code == 1 and "没提交的改动" in result.output and "README.md" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)


def test_发布包里的检查没走通就不推_把安装命令说的话原样给出(home: Path, public: Path, tmp_path: Path) -> None:
    repo = make_studio(tmp_path, public)
    # 跟真的安装命令一样，先把输出设成 UTF-8：Windows 英文系统上默认不是，直接 print 中文自己就先崩了
    (repo / "install.py").write_text(
        "import sys\nsys.stdout.reconfigure(encoding='utf-8')\nprint('装不上：演示用的坏包')\nsys.exit(3)\n", encoding="utf-8"
    )
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "弄坏安装命令")
    done = run_python(repo / "release.py", "--yes", cwd=repo)

    assert done.code == 1, done.output
    assert "安装这一步没走通" in done.output and "装不上：演示用的坏包" in done.output, done.output
    assert "Traceback" not in done.output and no_commits(public)
    assert not (home / ".claude" / "skills").exists() and not (home / ".mmb").exists()


def test_不带_yes_时先问一句_回答的不是发版两个字就不发(
    public: Path, release: Callable[..., RunResult], monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = release(input_text="再想想\n")

    assert refused.code == 1 and "确认发版请输入「发版」" in refused.output and "没有发版" in refused.output, refused.output
    assert no_commits(public)

    eof = release(input_text="")  # 没人回答（比如不是在终端里运行）

    assert eof.code == 1 and "没有发版" in eof.output, eof.output
    assert no_commits(public)

    # Windows 上从管道递进来的回答默认不按 UTF-8 解析（英文系统是 cp1252），「发版」会被读坏——这里照那个条件试
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    agreed = release(input_text=" 发版 \n")

    assert agreed.code == 0 and "已发版 0.1.0" in agreed.output, agreed.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"


def test_发版配置读不出来时_说清该怎么写(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    config = studio / "mmb" / "release.json"
    config.unlink()
    missing = release("--yes")
    config.write_text("{}\n", encoding="utf-8")
    blank = release("--yes")
    config.write_text("{这不是 JSON\n", encoding="utf-8")
    broken = release("--yes")

    assert missing.code == 1 and "找不到发版配置 mmb/release.json" in missing.output, missing.output
    assert blank.code == 1 and "要有一项 repo" in blank.output, blank.output
    assert broken.code == 1 and "读不出来" in broken.output, broken.output
    for result in (missing, blank, broken):
        assert '"repo"' in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public)


def test_连不上公开仓库时_说清怎么办(public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path) -> None:
    (studio / "mmb" / "release.json").write_text(json.dumps({"repo": str(tmp_path / "不存在的地址.git")}) + "\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "把地址写错")

    result = release("--yes")

    assert result.code == 1 and "连不上公开仓库" in result.output, result.output
    assert "要先建好一个空的公开仓库" in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public)


def test_公开仓库的地址跟后台仓库自己的是同一个时不发(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    # 冒充「还没改名就发版」：后台仓库自己的地址，跟配置里写的公开仓库地址是同一个仓库
    run_git(studio, "remote", "add", "origin", str(public).removesuffix(".git"))

    result = release("--yes")

    assert result.code == 1 and "跟后台仓库自己的是同一个" in result.output, result.output
    assert "先" in result.output and "改名" in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public)


def test_README_里没有分界标记就不发_免得把只留给后台的内容带出去(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    (studio / "README.md").write_text("# 测试包\n\n## 安装\n\npython3 install.py\n\n## 交接文档\n\n私有的。\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "拿掉分界标记")

    result = release("--check")

    assert result.code == 1 and "分界标记" in result.output and "只留在后台" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)


def test_写错参数时用中文说清_看的也是发版命令自己的用法(public: Path, release: Callable[..., RunResult]) -> None:
    wrong = release("--force")
    helped = release("-h")

    assert wrong.code == 2 and "不认识这个参数：--force" in wrong.output, wrong.output
    assert "python3 release.py -h" in wrong.output and "install.py -h" not in wrong.output, wrong.output
    assert "Traceback" not in wrong.output and no_commits(public)
    assert helped.code == 0 and "发版" in helped.output and "--dry-run" in helped.output, helped.output


def seed_public(public: Path, tmp_path: Path, manifest: str = "[]\n") -> None:
    """公开仓库里已经有一条别人放的提交（清单的内容由参数给）。"""
    seed = tmp_path / "seed"
    (seed / ".claude-plugin").mkdir(parents=True)
    (seed / ".claude-plugin" / "plugin.json").write_text(manifest, encoding="utf-8")
    run_git(seed, "init", "-q", "-b", "main")
    run_git(seed, "add", "-A")
    run_git(seed, "commit", "-q", "-m", "别人放的")
    run_git(seed, "remote", "add", "origin", str(public))
    run_git(seed, "push", "-q", "-u", "origin", "main")


def test_公开仓库里的提交没做成就不推_也不说已发版(
    public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """让 git 一提交就要签名、而签名用的程序不存在：公开仓库里那条提交做不成，不能照样往下推。

    先正常发一版，再发第二版——这时公开仓库里留着上一版的内容，装一遍是能装成功的，最容易被当成发成了。
    """
    assert release("--yes").code == 0
    bump(studio, "0.2.0")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "commit.gpgsign")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    monkeypatch.setenv("GIT_CONFIG_KEY_1", "gpg.program")
    monkeypatch.setenv("GIT_CONFIG_VALUE_1", str(tmp_path / "没有这个签名程序"))

    result = release("--yes")

    assert result.code == 1, result.output
    assert "提交" in result.output and "已发版 0.2.0" not in result.output, result.output
    assert "Traceback" not in result.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"  # 还是上一版
    assert run_git(public, "tag", "-l").stdout.split() == ["v0.1.0"]  # 没多出标签
    assert json.loads(shown(public, ".claude-plugin/plugin.json"))["version"] == "0.1.0"


# 同一个公开仓库的几种写法。配置里写的是第一行那种；后台仓库自己的远端写成下面任何一种，都该认出是同一个仓库。
SAME_PUBLIC = [
    "https://github.com/GodblessJack/public.git",
    "git@github.com:GodblessJack/public.git",  # ssh 的简写
    "git@github.com:/GodblessJack/public.git",  # 同上，路径开头多一个斜杠
    "github.com:GodblessJack/public.git",  # ssh 的简写，连用户名也省了
    "ssh://git@github.com/GodblessJack/public.git",
    "ssh://git@github.com:22/GodblessJack/public.git",
    "ssh://git@ssh.github.com:443/GodblessJack/public.git",  # 22 端口被挡住时走的路
    "HTTPS://GitHub.com/GodblessJack/public/",  # 大小写、结尾斜杠
    "https://github.com/GodblessJack/public.GIT/",  # .git 后面又带了斜杠
    "https://github.com:443/GodblessJack/public.git",  # 默认端口写出来了
    "https://me@github.com/GodblessJack/public",  # 带用户名、不带 .git
]


def no_way_out(monkeypatch: pytest.MonkeyPatch) -> None:
    """让这次运行里的所有 git（不管在哪个目录里跑）只许用本地文件这一种传输方式。

    防呆万一坏了，发版命令会照着配置里的地址去克隆——http、ssh 在出门之前就被拒，连不出去、马上失败。
    指代理的办法靠不住：克隆是在临时目录里跑的，读不到假仓库自己配置里的那一项；写成环境变量，又会被
    这台电脑对 GitHub 单独设的代理盖过去。
    """
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")


@pytest.mark.parametrize("own", SAME_PUBLIC)
def test_后台仓库和公开仓库是同一个_只是地址写法不同_也认得出来_就不发(
    own: str, public: Path, release: Callable[..., RunResult], studio: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """认不出来的话，发版会把只剩发布包的提交推上后台仓库的主线。"""
    no_way_out(monkeypatch)
    (studio / "mmb" / "release.json").write_text(json.dumps({"repo": SAME_PUBLIC[0]}) + "\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "填上公开仓库的地址")
    run_git(studio, "remote", "add", "origin", own)

    result = release("--yes")

    assert result.code == 1 and "跟后台仓库自己的是同一个" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)


def test_公开仓库的地址里带着口令时_输出里不露出来(
    public: Path, release: Callable[..., RunResult], studio: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """地址里带着账号口令不该写进配置；真有人这么写了，命令也不能把它打到屏幕上。"""
    no_way_out(monkeypatch)
    secret = "ghp_abcdefghijklmnop1234"
    (studio / "mmb" / "release.json").write_text(json.dumps({"repo": f"https://jack:{secret}@github.com/GodblessJack/public.git"}) + "\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "地址里带着口令")

    listed = release("--dry-run")

    assert listed.code == 0 and "github.com/GodblessJack/public.git" in listed.output, listed.output
    assert secret not in listed.output and "jack" not in listed.output, listed.output

    run_git(studio, "remote", "add", "origin", SAME_PUBLIC[0])  # 同一个仓库：那句提示里也不露

    refused = release("--yes")

    assert refused.code == 1 and "跟后台仓库自己的是同一个" in refused.output, refused.output
    assert secret not in refused.output and no_commits(public)


def test_公开仓库的地址写成_ssh_简写时_原样显示_不被抹成一团(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    """抹钥匙的规则会把 git@github.com 当成一个邮箱、把 github.com:账号 当成「有人报的账号」抹掉；这里要的是把地址原样给人看。"""
    (studio / "mmb" / "release.json").write_text(json.dumps({"repo": "git@github.com:GodblessJack/public.git"}) + "\n", encoding="utf-8")
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "地址写成 ssh 简写")

    listed = release("--dry-run")

    assert listed.code == 0, listed.output
    assert "github.com:GodblessJack/public.git" in listed.output and "<已隐去>" not in listed.output, listed.output


def test_后台仓库的远端不叫_origin_也认得出是同一个仓库(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    run_git(studio, "remote", "add", "github", f"file://{public}")

    result = release("--yes")

    assert result.code == 1 and "跟后台仓库自己的是同一个" in result.output, result.output
    assert no_commits(public)


@pytest.mark.parametrize("own", ["file://{path}", "file://{path}/", "{path}", "{path}/", "{folder}/"])
def test_后台仓库的地址写成_本地路径或_file_协议_也认得出是同一个仓库(
    own: str, public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    run_git(studio, "remote", "add", "origin", own.format(path=public, folder=str(public).removesuffix(".git")))

    result = release("--yes")

    assert result.code == 1 and "跟后台仓库自己的是同一个" in result.output, result.output
    assert no_commits(public)


def test_后台仓库的远端是别的仓库时不拦_照常发版(public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path) -> None:
    """防呆只拦「公开仓库就是后台仓库自己」这一种；名字差不多的别的仓库不拦。"""
    other = tmp_path / "other.git"
    run_git(tmp_path, "init", "--bare", "-q", "-b", "main", str(other))
    run_git(studio, "remote", "add", "origin", f"file://{other}/")

    result = release("--yes")

    assert result.code == 0 and "已发版 0.1.0" in result.output, result.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1" and no_commits(other)


def test_发布包的目录里有没有提交进仓库的文件_就不发_说清是哪些(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    """比如往 skill 里新加了一份参考资料却忘了 git add——悄悄落下它，会员拿到的 skill 就是缺的。"""
    extra = studio / CAIFANG.relative / "references" / "新写的说明.md"
    extra.parent.mkdir()
    extra.write_text("还没 git add\n", encoding="utf-8")

    result = release("--yes")

    assert result.code == 1 and "没提交进仓库" in result.output, result.output
    assert "references/新写的说明.md" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)


def test_清单里列了一个_skill_目录却整个没提交_就说清是哪些文件_只列不发也提醒(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    """新加一个 skill，清单提交了、skill 的目录忘了 git add。抽快照时 git 会直接报错——会员拿到的是清单里有一个、包里没有的 skill。"""
    plugin = studio / ".claude-plugin" / "plugin.json"
    data = json.loads(plugin.read_text(encoding="utf-8"))
    data["skills"].append("./skills/xuanti/mmb-xinjia")
    plugin.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    added = studio / "skills" / "xuanti" / "mmb-xinjia"
    added.mkdir()
    (added / "SKILL.md").write_text("---\nname: mmb-xinjia\ndescription: 新加的\n---\n\n# 新加\n", encoding="utf-8")
    run_git(studio, "add", ".claude-plugin/plugin.json")
    run_git(studio, "commit", "-q", "-m", "清单里加一个")

    listed = release("--dry-run")

    assert listed.code == 0 and "只列不发" in listed.output, listed.output
    assert "注意：发布包的目录里还有没提交进仓库的文件" in listed.output, listed.output
    assert "skills/xuanti/mmb-xinjia/SKILL.md" in listed.output, listed.output

    (studio / "README.md").write_text("改了还没提交\n", encoding="utf-8")  # 两种没提交同时有：两种都要说

    refused = release("--yes")

    assert refused.code == 1, refused.output
    assert "没提交的改动" in refused.output and "README.md" in refused.output, refused.output
    assert "没提交进仓库" in refused.output and "skills/xuanti/mmb-xinjia/SKILL.md" in refused.output, refused.output
    assert "fatal" not in refused.output and "Traceback" not in refused.output, refused.output
    assert no_commits(public)


def test_被忽略的缓存文件不算没提交_照常发版(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    junk = studio / "mmb" / "__pycache__"
    junk.mkdir()
    (junk / "installer.cpython-310.pyc").write_bytes(b"\x00")
    (studio / CAIFANG.relative / "__pycache__").mkdir()
    (studio / CAIFANG.relative / "__pycache__" / "x.pyc").write_bytes(b"\x00")

    result = release("--check")

    assert result.code == 0, result.output
    assert "没提交进仓库" not in result.output, result.output


def test_README_不是_UTF_8_就不发_也不甩_traceback(public: Path, release: Callable[..., RunResult], studio: Path) -> None:
    (studio / "README.md").write_bytes(
        "# 测试包\n\n## 安装\n\npython3 install.py\n\n<!-- 后台仓库：从这一行起只留在后台，发版时不带出去 -->\n\n## 交接文档\n".encode("gbk")
    )
    run_git(studio, "add", "-A")
    run_git(studio, "commit", "-q", "-m", "存成了 GBK")

    result = release("--check")

    assert result.code == 1 and "README.md" in result.output and "UTF-8" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)


def test_公开仓库里的清单坏了_说清怎么回事_不甩_traceback(
    public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path
) -> None:
    seed_public(public, tmp_path)  # 公开仓库里已经有一条提交，清单的内容却不是一个对象

    result = release("--yes")

    assert result.code == 1 and "公开仓库里的清单" in result.output, result.output
    assert "Traceback" not in result.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"  # 别人的那条还在，没多也没少


@pytest.mark.skipif(sys.platform == "win32", reason="裸仓库的钩子脚本在 Windows 上不一定会跑")
def test_推分支被拒时_标签也不落进公开仓库_要么全成要么全不成(
    public: Path, release: Callable[..., RunResult]
) -> None:
    hooks = public / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "update").write_text('#!/bin/sh\ncase "$1" in refs/heads/*) echo "分支被拒（演示）" >&2; exit 1 ;; esac\nexit 0\n', encoding="utf-8")
    (hooks / "update").chmod(0o755)

    result = release("--yes")

    assert result.code == 1 and "推不上去" in result.output, result.output
    assert "Traceback" not in result.output and no_commits(public)
    assert run_git(public, "tag", "-l").stdout.strip() == ""  # 标签也没落进去


@pytest.mark.skipif(sys.platform == "win32", reason="裸仓库的钩子脚本在 Windows 上不一定会跑")
def test_发版的这会儿公开仓库被别人改动过_推不上去_说清再运行一次就行(
    public: Path, release: Callable[..., RunResult]
) -> None:
    """从克隆公开仓库到推上去，中间有几十秒；这会儿别人推了一条提交，git 会拒（不是快进）。照 git 的原话演一遍。"""
    hooks = public / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "update").write_text(
        '#!/bin/sh\necho "! [rejected] main -> main (fetch first)" >&2\necho "error: failed to push some refs" >&2\nexit 1\n', encoding="utf-8"
    )
    (hooks / "update").chmod(0o755)

    result = release("--yes")

    assert result.code == 1 and "被别人改动过了" in result.output and "再运行一次" in result.output, result.output
    assert "推送权限" not in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public) and run_git(public, "tag", "-l").stdout.strip() == ""


def test_公开仓库里已经发过更高的版本_就算主线上的版本号更旧_也不发(
    public: Path, release: Callable[..., RunResult], studio: Path, tmp_path: Path
) -> None:
    seed_public(public, tmp_path, manifest='{"name": "x", "version": "0.1.0", "skills": []}\n')
    run_git(public, "tag", "v0.3.0", "main")  # 有人手工打过更高的标签
    bump(studio, "0.2.0")

    result = release("--yes")

    assert result.code == 1 and "v0.3.0" in result.output and "不比" in result.output, result.output
    assert "Traceback" not in result.output
    assert run_git(public, "rev-list", "--count", "HEAD").stdout.strip() == "1"


def test_发布包里的文件被_gitignore_挡住了_进不了公开仓库的提交_就不发_说清是哪个(
    public: Path, release: Callable[..., RunResult], studio: Path
) -> None:
    """后台仓库里被忽略、却又强制提交了的文件：摊进公开仓库之后 git add 不认它，发出去的包是缺的，命令却会说「已发版」。"""
    (studio / ".gitignore").write_text("__pycache__/\nmmb/feedback.json\n", encoding="utf-8")
    run_git(studio, "add", "-f", ".gitignore", "mmb/feedback.json")
    run_git(studio, "commit", "-q", "-m", "把随包的配置写进了忽略规则")

    result = release("--yes")

    assert result.code == 1 and "没有发版" in result.output and "mmb/feedback.json" in result.output, result.output
    assert "已发版" not in result.output and "Traceback" not in result.output, result.output
    assert no_commits(public)


def test_真实仓库自己能列出发布包_README_带着分界标记() -> None:
    """真身仓库随时都该是能发版的样子：列出来的只有发布包，分界标记后面才是只留给后台的内容。"""
    if os.environ.get("MMB_CI_SNAPSHOT") == "1":
        pytest.skip("这是发版时生成的测试快照（MMB_CI_SNAPSHOT=1），不是后台仓库本身")
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    marker = "<!-- 后台仓库：从这一行起只留在后台，发版时不带出去 -->"

    done = run_python(REPO_ROOT / "release.py", "--dry-run", cwd=REPO_ROOT)

    assert done.code == 0, done.output
    listed = done.output.splitlines()
    for wanted in (
        "  install.py",
        "  mmb/installer.py",
        "  mmb/brain.py",
        "  mmb/caifang.py",
        "  mmb/feishu.py",
        "  mmb/scan.py",
        "  mmb/deliverable.py",
        "  mmb/zhuizigao.py",
        "  mmb/xiazai.py",
        "  skills/chaijie/mmb-xiazai/SKILL.md",
        "  skills/chaijie/mmb-xiazai/NOTICE.md",  # 三个源码的出处与许可结论：发布包带着这份声明
        "  skills/chaijie/mmb-xiazai/references/metadata-contract.md",
        "  skills/chaijie/mmb-xiazai/references/platforms.md",
        "  skills/chaijie/mmb-xiazai/scripts/wxchannels_download.py",
        "  skills/chaijie/mmb-xiazai/scripts/xiazai.py",
        "  mmb/chaijie.py",
        "  skills/chaijie/mmb-chaijie/SKILL.md",
        "  skills/chaijie/mmb-chaijie/NOTICE.md",  # 收编 wxchannels-video-teardown 的出处与许可结论
        "  skills/chaijie/mmb-chaijie/assets/report-template-v1.html",
        "  skills/chaijie/mmb-chaijie/references/editorial-report-model.md",
        "  skills/chaijie/mmb-chaijie/references/hooks-and-structure.md",
        "  skills/chaijie/mmb-chaijie/references/json-fields.md",
        "  skills/chaijie/mmb-chaijie/references/report-blueprint.md",
        "  skills/chaijie/mmb-chaijie/scripts/chaijie.py",
        "  skills/chaijie/mmb-chaijie/scripts/render_editorial_report.py",
        "  mmb/xuanti.py",
        "  skills/xuanti/mmb-xuanti/SKILL.md",
        "  skills/xuanti/mmb-xuanti/NOTICE.md",  # social-account-doctor（MIT）的出处与许可结论
        "  skills/xuanti/mmb-xuanti/references/topic-rules.md",
        "  skills/xuanti/mmb-xuanti/scripts/xuanti.py",
        "  mmb/workbench.py",
        "  mmb/baogao.py",
        "  mmb/atomic.py",
        "  mmb/text.py",
        "  skills/rukou/mmb-zhenduan/SKILL.md",
        "  skills/rukou/mmb-caifang/SKILL.md",
        "  skills/rukou/mmb-caifang/questions.md",
        "  skills/rukou/mmb-caifang/scripts/caifang.py",
        "  skills/xiegao/mmb-zhuizigao/SKILL.md",
        "  skills/xiegao/mmb-zhuizigao/banned-words.md",
        "  skills/xiegao/mmb-zhuizigao/NOTICE.md",
        "  skills/xiegao/mmb-zhuizigao/references/gates.md",
        "  skills/xiegao/mmb-zhuizigao/references/humanizer.md",  # NOTICE 里说发布包带着这三份资料：清单上钉住
        "  skills/xiegao/mmb-zhuizigao/references/workflow.md",
        "  skills/xiegao/mmb-zhuizigao/scripts/zhuizigao.py",
        "  mmb/jianji.py",
        "  mmb/edl.py",
        "  mmb/ngscan.py",
        "  mmb/zhuanxie.py",
        "  skills/jianji/mmb-jianji-koubo/SKILL.md",
        "  skills/jianji/mmb-jianji-koubo/NOTICE.md",  # 出处与许可：发布包带着这份声明
        "  skills/jianji/mmb-jianji-koubo/references/cut-rules.md",
        "  skills/jianji/mmb-jianji-koubo/scripts/jianji.py",
        "  skills/fupan/mmb-baogao/SKILL.md",
        "  skills/fupan/mmb-baogao/NOTICE.md",
        "  skills/fupan/mmb-baogao/references/format.md",
        "  skills/fupan/mmb-baogao/scripts/baogao.py",
        "  mmb/fupan.py",
        "  skills/fupan/mmb-fupan/SKILL.md",
        "  skills/fupan/mmb-fupan/NOTICE.md",  # social-account-doctor（MIT）的出处与许可结论
        "  skills/fupan/mmb-fupan/references/review-rules.md",
        "  skills/fupan/mmb-fupan/references/diagnosis.md",
        "  skills/fupan/mmb-fupan/references/data-format.md",
        "  skills/fupan/mmb-fupan/scripts/fupan.py",
        "  mmb/fengmian.py",
        "  skills/jianji/mmb-fengmian/SKILL.md",
        "  skills/jianji/mmb-fengmian/references/ark-image-cover.md",
        "  skills/jianji/mmb-fengmian/references/cover-design.md",
        "  skills/jianji/mmb-fengmian/scripts/ark_ready.py",
        "  skills/jianji/mmb-fengmian/scripts/dongcha.py",
        "  skills/jianji/mmb-fengmian/scripts/fengmian.py",
        "  skills/jianji/mmb-fengmian/styles.json",
        "  mmb/fabuwenan.py",
        "  skills/jianji/mmb-fabuwenan/SKILL.md",
        "  skills/jianji/mmb-fabuwenan/NOTICE.md",  # 出处与许可：发布包带着这份声明（social-account-doctor，MIT）
        "  skills/jianji/mmb-fabuwenan/banned-words.md",
        "  skills/jianji/mmb-fabuwenan/references/copy-rules.md",
        "  skills/jianji/mmb-fabuwenan/references/douyin.md",
        "  skills/jianji/mmb-fabuwenan/references/xiaohongshu.md",
        "  skills/jianji/mmb-fabuwenan/scripts/fabuwenan.py",
        "  mmb/ticiqi.py",
        "  skills/zhizuo/mmb-ticiqi/SKILL.md",
        "  skills/zhizuo/mmb-ticiqi/NOTICE.md",
        "  skills/zhizuo/mmb-ticiqi/references/assets.md",
        "  skills/zhizuo/mmb-ticiqi/references/teleprompter.md",
        "  skills/zhizuo/mmb-ticiqi/scripts/ticiqi.py",
        "  skills/zhizuo/mmb-ticiqi/assets/page/index.html",
        "  skills/zhizuo/mmb-ticiqi/assets/page/styles.css",
        "  skills/zhizuo/mmb-ticiqi/assets/page/app.js",
        "  skills/zhizuo/mmb-ticiqi/assets/runtime/netguard.js",
        "  skills/zhizuo/mmb-ticiqi/assets/runtime/vosk.js",
        "  skills/zhizuo/mmb-ticiqi/assets/runtime/vosk-model.tar.gz",  # 约 44 MB：随发布包，离线自足
        "  mmb/tishici.py",
        "  skills/zhizuo/mmb-tishici/SKILL.md",
        "  skills/zhizuo/mmb-tishici/NOTICE.md",
        "  skills/zhizuo/mmb-tishici/references/index.json",
        "  skills/zhizuo/mmb-tishici/references/retrieval.md",
        "  skills/zhizuo/mmb-tishici/references/template-talking-head.md",
        "  skills/zhizuo/mmb-tishici/references/template-interview.md",
        "  skills/zhizuo/mmb-tishici/references/template-walking-vlog.md",
        "  skills/zhizuo/mmb-tishici/references/structure.md",
        "  skills/zhizuo/mmb-tishici/references/by-model.md",
        "  skills/zhizuo/mmb-tishici/references/failure-modes.md",
        "  skills/zhizuo/mmb-tishici/references/catalog.md",
        "  skills/zhizuo/mmb-tishici/references/sources.md",
        "  skills/zhizuo/mmb-tishici/references/library.md",
        "  skills/zhizuo/mmb-tishici/scripts/tishici.py",
        "  mmb/haibao.py",
        "  skills/yunying/mmb-haibao/SKILL.md",
        "  skills/yunying/mmb-haibao/NOTICE.md",  # 出处说明：交接资料与参考实现的来历
        "  skills/yunying/mmb-haibao/references/poster-spec.md",
        "  skills/yunying/mmb-haibao/references/copy-rules.md",
        "  skills/yunying/mmb-haibao/scripts/haibao.py",
    ):
        assert wanted in listed, done.output
    listing = done.output.split("测试快照")[0].split("注意：")[0]  # 只看发布包那一段；测试快照与提醒各是另一段
    for line in listing.splitlines():
        name = line.strip()
        assert not name.startswith(PRIVATE), line
        assert name not in NOT_SHIPPED, line
    # 测试快照那一段：测试与校验要用的文件都在，私有内容一样不在
    snapshot_listing = done.output.split("测试快照")[1].split("注意：")[0].splitlines()
    for wanted in (
        "  tests/test_release.py",
        "  requirements-dev.txt",
        "  pyproject.toml",
        "  release.py",
        "  verify.py",
        "  acceptance.py",
        "  .github/workflows/ci.yml",
        "  AGENTS.md",
        "  CLAUDE.md",
        "  skills/rukou/README.md",
        "  skills/in-progress/README.md",
    ):
        assert wanted in snapshot_listing, done.output
    for line in snapshot_listing:
        name = line.strip()
        assert not name.startswith(("docs/", ".scratch/", "site/", "teleprompter/", "交接文档/")), line
        assert not name.startswith(("skills/in-progress/mmb-", "skills/personal/mmb-", "skills/deprecated/mmb-")), line
    assert marker in readme and readme.index(marker) < readme.index("## 交接文档"), readme
    assert "## 安装" in readme[: readme.index(marker)]
    assert "<!--" not in readme[: readme.index(marker)], readme  # 标记上面没有只给维护者看的注释


def test_生成的_ci_工作流结构合法_github不判workflow_file_issue() -> None:
    """GitHub 对工作流的校验比 YAML 语法严：步骤里留一个空的 env:（删了最后一行留下的）整个文件被判
    「workflow file issue」，运行一个 job 都不起。这里对着模板本身做结构校验，防再犯。"""
    import yaml

    from mmb import release as release_module

    data = yaml.safe_load(release_module.CI_WORKFLOW)
    assert isinstance(data, dict)
    jobs = data.get("jobs")
    assert isinstance(jobs, dict) and jobs
    for job_name, job in jobs.items():
        assert job.get("runs-on"), job_name
        steps = job.get("steps")
        assert isinstance(steps, list) and steps, job_name
        for step in steps:
            assert isinstance(step, dict), (job_name, step)
            assert "uses" in step or "run" in step, (job_name, step)
            if "env" in step:
                assert isinstance(step["env"], dict) and step["env"], (job_name, step["name"], "env 不能是空的")
