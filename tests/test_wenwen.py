"""问问：会员问「我接下来该干什么」时，读大脑里的处境摆给 agent 去指路。只测对外行为。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude、~/.codex。启动脚本开头会顺手查一次更新，
测试里先把「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, make_link, run_python

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "scripts" / "wenwen.py"

BRAIN = Path(".mmb") / "brain"


@pytest.fixture
def wenwen(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的问问启动脚本。"""
    # 封住 git 的网络传输：万一「顺手查更新」真去问 GitHub，在出门之前就失败。
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def brain(home: Path) -> Path:
    return home / BRAIN


def initialize(home: Path) -> None:
    """造一个已经初始化过的大脑：画像（初始化： 已完成）与账号档案，里面有些真内容。"""
    root = brain(home)
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-11\"\n---\n\n"
        "# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天；绝对不能说「稳赚」\n\n"
        "## 时间线\n\n- 2026-12-11 首次使用，初始化完成。\n",
        encoding="utf-8",
    )
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n更新: \"2026-12-11\"\n---\n\n"
        "# 账号档案\n\n## 档案\n\n- 平台：抖音\n\n## 时间线\n\n- 2026-12-11 首次使用，初始化时建立。\n",
        encoding="utf-8",
    )


def test_大脑还没建_如实说还没初始化_请会员先运行采访(home: Path, wenwen: Callable[..., RunResult]) -> None:
    result = wenwen()

    assert result.code == 0, result.output
    assert "还没初始化" in result.output, result.output
    assert "/mmb-caifang" in result.output, result.output  # 请会员先运行采访
    assert "Traceback" not in result.output, result.output
    assert not brain(home).exists(), "问问不替会员建大脑——初始化是采访的事"


def test_大脑建了但画像没写完_也算还没初始化(home: Path, wenwen: Callable[..., RunResult]) -> None:
    brain(home).mkdir(parents=True)
    (brain(home) / "USER.md").write_text("# 画像\n\n（还没有）\n", encoding="utf-8")

    result = wenwen()

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output


def test_已初始化_摆出画像账号档案_现在能用的skill_与路由表的提示(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "像跟朋友聊天" in result.output, result.output  # 画像摆出来了
    assert "抖音" in result.output, result.output  # 账号档案摆出来了
    # 现在真的能用的 skill：四个都点了名，别的一律还没上线
    assert "/mmb-caifang" in result.output and "/mmb-wenwen" in result.output and "/mmb-zhenduan" in result.output, result.output
    assert "/mmb-zhuizigao" in result.output, result.output
    assert "还没上线" in result.output, result.output
    assert "routes.md" in result.output, result.output  # 指路之前先读路由表
    assert "交回采访" in result.output and "/mmb-caifang" in result.output, result.output  # 想法没定时交回采访


def test_内容记录的阶段摆出来_没有阶段字段的也列个名(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize(home)
    shipin = brain(home) / "shipin"
    shipin.mkdir()
    (shipin / "第一条视频.md").write_text(
        "---\n页面: \"视频\"\n阶段: \"已发出\"\n更新: \"2026-12-10\"\n---\n\n# 第一条视频\n", encoding="utf-8"
    )
    duibiao = brain(home) / "duibiao"
    duibiao.mkdir()
    (duibiao / "对标账号甲.md").write_text("# 对标账号甲\n", encoding="utf-8")

    result = wenwen()

    assert result.code == 0, result.output
    assert "shipin/第一条视频.md" in result.output and "已发出" in result.output, result.output  # 阶段摆出来了
    assert "duibiao/对标账号甲" in result.output, result.output  # 没标阶段的也列个名


def test_老大脑里笔误的目录名_zhuzigao_里面的页面也列得出来(home: Path, wenwen: Callable[..., RunResult]) -> None:
    """逐字稿目录的笔误名（ticket 02 的清单）在大脑里还留着时，问问也看得到里面的页面；跑过一次逐字稿的保存或定稿它就改名了。"""
    initialize(home)
    old = brain(home) / "zhuzigao"
    old.mkdir()
    (old / "001-v1.md").write_text('---\n页面: "逐字稿"\n阶段: "草稿"\n---\n\n# 逐字稿\n', encoding="utf-8")

    result = wenwen()

    assert result.code == 0 and "zhuzigao/001-v1.md" in result.output and "草稿" in result.output, result.output


def test_大脑里一条内容记录也没有_如实说(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "还没有内容记录" in result.output, result.output


def test_近期日志摆出来_新的在前(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize(home)
    log_dir = brain(home) / "log"
    log_dir.mkdir()
    (log_dir / "2026-11.md").write_text("# 工作日志\n\n## 时间线\n\n- 2026-11-20 采访：旧的那条。\n", encoding="utf-8")
    (log_dir / "2026-12.md").write_text(
        "# 工作日志\n\n## 时间线\n\n- 2026-12-01 采访：较早的那条。\n- 2026-12-11 采访：最新的那条。\n", encoding="utf-8"
    )

    result = wenwen()

    assert result.code == 0, result.output
    assert "最新的那条" in result.output and "旧的那条" in result.output, result.output
    assert result.output.index("最新的那条") < result.output.index("较早的那条") < result.output.index("旧的那条"), result.output


def test_一条日志也没有_如实说(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "日志" in result.output and ("还没有" in result.output or "没有" in result.output), result.output


def test_写错参数_提示是中文的_不甩_traceback(home: Path, wenwen: Callable[..., RunResult]) -> None:
    result = wenwen("--乱来")

    assert result.code == 2, result.output
    assert "不认识" in result.output or "参数" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_链接进宿主之后_它的启动脚本找得到这份仓库(home: Path, wenwen: Callable[..., RunResult]) -> None:
    """会员在宿主里用问问时，agent 运行的是链接过来的 skill 目录里的启动脚本；它要穿过链接找回这份仓库。"""
    initialize(home)
    entry = home / ".claude" / "skills" / "mmb-wenwen"
    entry.parent.mkdir(parents=True)
    make_link(REPO_ROOT / "skills" / "rukou" / "mmb-wenwen", entry)  # 和安装命令做的是同一件事

    result = run_python(entry / "scripts" / "wenwen.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "像跟朋友聊天" in result.output, result.output  # 大脑摆出来了


def test_仓库不完整_找不到安装命令时_启动脚本说清怎么办(home: Path, tmp_path: Path) -> None:
    broken = tmp_path / "不完整的仓库" / "skills" / "rukou" / "mmb-wenwen" / "scripts"
    broken.mkdir(parents=True)
    shutil.copy2(SCRIPT, broken / "wenwen.py")

    result = run_python(broken / "wenwen.py")

    assert result.code == 1, result.output
    assert "找不到安装命令" in result.output and "git pull" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_启动脚本开头会先查一次更新(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AGENTS.md 的约定：skill 的启动脚本开头先运行一次 install.py watch --event start。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住网络传输：问 GitHub 在出门之前就失败
    result = run_python(SCRIPT, cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert (home / ".mmb" / "update-check").exists(), "启动脚本没有先运行 install.py watch --event start"


def test_更新提醒有输出时_原样打印在最前面_然后照常干活(home: Path, tmp_path: Path) -> None:
    """ticket 的验收：「有输出就原样打印」。用一个只会说一句话的安装命令冒充，看那句话是不是一字不差地摆在最前面。"""
    repo = tmp_path / "仓库"
    skill = repo / "skills" / "rukou" / "mmb-wenwen"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, skill / "scripts" / "wenwen.py")
    shutil.copytree(REPO_ROOT / "mmb", repo / "mmb", ignore=shutil.ignore_patterns("__pycache__"))
    greeting = "MMB 更新提醒：GitHub 上有了新版本。"
    # 真的 install.py watch 是直接往 sys.stdout.buffer 写 UTF-8 字节的；冒充的这一个也照做，
    # 这样测的就是父子之间的编码约定，而不是 Windows 本地代码页的脸色。
    (repo / "install.py").write_text(
        "import sys\n"
        f"sys.stdout.buffer.write({greeting!r}.encode('utf-8'))\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    initialize(home)

    result = run_python(skill / "scripts" / "wenwen.py", cwd=repo)

    assert result.code == 0, result.output
    assert result.output.startswith(greeting), result.output  # 原样打印，在最前面
    assert "像跟朋友聊天" in result.output, result.output  # 提醒之后照常把处境摆出来


def test_更新提醒的父子编码约定_子进程中文按_utf8_说话(home: Path, tmp_path: Path) -> None:
    """Windows 上子进程默认按本地代码页（cp1252）输出中文会 UnicodeEncodeError，提醒就丢了。

    这里在本机模拟那个环境：父进程的环境里钉死非 UTF-8 的 PYTHONIOENCODING，冒充的 install.py
    只用最普通的 print 说一句中文。启动脚本必须给子进程换成 UTF-8，那句话才出得来。
    """
    repo = tmp_path / "仓库"
    skill = repo / "skills" / "rukou" / "mmb-wenwen"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, skill / "scripts" / "wenwen.py")
    shutil.copytree(REPO_ROOT / "mmb", repo / "mmb", ignore=shutil.ignore_patterns("__pycache__"))
    greeting = "MMB 更新提醒：中文要走 UTF-8。"
    (repo / "install.py").write_text(f'print("{greeting}")\n', encoding="utf-8")
    initialize(home)

    env = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    done = subprocess.run(
        [sys.executable, str(skill / "scripts" / "wenwen.py")],
        cwd=repo,
        capture_output=True,
        env=env,
    )
    output = done.stdout.decode("utf-8", errors="replace") + done.stderr.decode("utf-8", errors="replace")

    assert done.returncode == 0, output
    assert output.startswith(greeting), output


def test_问问不联网_代码里没有一处能发网络请求() -> None:
    """「不联网、不上传」是硬承诺：问问自己的代码里不许出现能发网络请求的模块。"""
    import ast

    banned = ("urllib", "http", "socket", "ssl", "ftplib", "smtplib", "xmlrpc", "asyncio", "requests", "httpx", "websocket")
    sources = (REPO_ROOT / "mmb" / "wenwen.py", REPO_ROOT / "mmb" / "brain.py", SCRIPT)
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                root = name.split(".")[0]
                assert root not in banned, f"{source.name} 里出现了 {name}——问问不联网，这条不许进来"


def test_资料页不算内容记录_问问不把它列进内容记录的阶段(home: Path, wenwen: Callable[..., RunResult]) -> None:
    """资料是从飞书读进来的原文件，没有「阶段」——它不是内容记录（CONTEXT.md：内容记录是 brain/shipin/ 的页面）。"""
    initialize(home)
    ziliao = brain(home) / "ziliao"
    ziliao.mkdir()
    (ziliao / "飞书-文档-abc.md").write_text('---\n页面: "资料"\n来源: "飞书"\n---\n\n# 资料\n', encoding="utf-8")

    result = wenwen()

    assert result.code == 0, result.output
    assert "ziliao/" not in result.output, result.output


def test_想法不清楚或一次想做多件事时_摆出五问澄清漏斗的指引(home: Path, wenwen: Callable[..., RunResult]) -> None:
    """需求模糊或一句话想同时做多件事时，先照「五问澄清漏斗」问清再指路（票 44）。"""
    initialize(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "五问澄清漏斗" in result.output, result.output
    assert "funnel.md" in result.output, result.output  # 指给 agent 看的参考资料位置
    assert "最多" in result.output and "推荐" in result.output, result.output  # 预算与推荐答案两条纪律


def test_五问澄清漏斗的参考资料随包带着_且说明文档指到它() -> None:
    ref = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "references" / "funnel.md"
    assert ref.is_file(), "references/funnel.md 要随包发布"
    text = ref.read_text(encoding="utf-8")
    for word in ("最多", "推荐", "一次只问", "不问"):
        assert word in text, f"funnel.md 缺了「{word}」这条纪律"
    for engine in ("苍述", "OpenFilm", "HyperFrames"):
        assert engine in text, f"funnel.md 要写明绝不向会员暴露内部引擎名（{engine}）"

    skill_md = (REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "SKILL.md").read_text(encoding="utf-8")
    assert "references/funnel.md" in skill_md, "SKILL.md 要指到五问澄清漏斗的参考资料"


def test_大脑页面与工作日志带_BOM_照样读得出来(home: Path, wenwen: Callable[..., RunResult]) -> None:
    """会员用记事本存过的页面可能带 UTF-8 BOM：不能因此报「这一页被改坏了」。"""
    from mmb import brain as pages

    initialize(home)
    pages.log(home, "逐字稿", "写了一版稿")
    for page in (brain(home) / "USER.md", brain(home) / "zhanghao" / "main.md", *sorted((brain(home) / "log").glob("*.md"))):
        page.write_bytes(b"\xef\xbb\xbf" + page.read_bytes())

    result = wenwen()

    assert result.code == 0, result.output
    assert "像跟朋友聊天" in result.output and "抖音" in result.output, result.output
    assert "写了一版稿" in result.output, result.output
