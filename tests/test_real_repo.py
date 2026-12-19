"""真实仓库自己：本仓库必须守自己定的约定，并且过得了 claude plugin validate --strict。"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from helpers import REPO_ROOT, make_link, run_python


def test_真实仓库通过全部不变量与命名规范检查() -> None:
    result = run_python(REPO_ROOT / "verify.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output


def test_对真实仓库运行自检_在没装过的机器上如实说还没链接(home: Path) -> None:
    """只跑 check：它不写任何东西。在 worktree 里跑 link 会把钩子写进主仓库共用的钩子目录。"""
    result = run_python(REPO_ROOT / "install.py", "check", cwd=REPO_ROOT)

    assert result.code == 1, result.output  # 这台机器上还没装，自检如实报告
    assert "mmb-zhenduan 还没链接" in result.output, result.output
    assert "mmb-caifang 还没链接" in result.output, result.output
    assert "mmb-zhuizigao 还没链接" in result.output, result.output
    assert "mmb-xuanti 还没链接" in result.output, result.output
    assert "mmb-xiazai 还没链接" in result.output, result.output
    assert "mmb-chaijie 还没链接" in result.output, result.output
    assert "mmb-baogao 还没链接" in result.output, result.output
    assert "mmb-fupan 还没链接" in result.output, result.output
    assert "mmb-jianji-koubo 还没链接" in result.output, result.output
    assert "mmb-fengmian 还没链接" in result.output, result.output
    assert "mmb-fabuwenan 还没链接" in result.output, result.output
    assert "mmb-ticiqi 还没链接" in result.output, result.output
    assert "mmb-tishici 还没链接" in result.output, result.output
    assert "mmb-haibao 还没链接" in result.output, result.output


def test_真实仓库里没有等着发送的结论时_回传命令如实说(home: Path) -> None:
    """不带 --file、家目录里也没有攒着的结论：不会联网，只核对随包的回传配置读得出来。"""
    result = run_python(REPO_ROOT / "install.py", "feedback", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "没有等着发送的结论" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_诊断_skill_链接进宿主之后_它的启动脚本找得到这份仓库的安装命令(home: Path) -> None:
    """会员在宿主里用诊断时，agent 运行的是 skill 目录里的启动脚本；它要穿过链接找回这份仓库。"""
    skill = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan"
    assert (skill / "SKILL.md").is_file()
    entry = home / ".claude" / "skills" / "mmb-zhenduan"
    entry.parent.mkdir(parents=True)
    make_link(skill, entry)  # 和安装命令做的是同一件事

    result = run_python(entry / "scripts" / "diagnose.py")

    assert result.code == 0, result.output
    assert "MMB 诊断用的本机记录" in result.output, result.output
    assert "没找到跟 MMB 有关的对话记录" in result.output, result.output  # 假的家目录里没有记录


def test_回传的启动脚本_链接进宿主之后_也找得到这份仓库的安装命令(home: Path) -> None:
    """不带参数、家目录里也没有攒着的结论：不会联网。"""
    skill = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan"
    entry = home / ".claude" / "skills" / "mmb-zhenduan"
    entry.parent.mkdir(parents=True)
    make_link(skill, entry)

    result = run_python(entry / "scripts" / "feedback.py")

    assert result.code == 0, result.output
    assert "没有等着发送的结论" in result.output, result.output


@pytest.mark.skipif(shutil.which("claude") is None, reason="这台机器没有装 claude 命令")
def test_真实仓库通过_claude_plugin_validate_strict() -> None:
    """校验 marketplace 清单：它会顺着清单去查 plugin.json（缺 author、skill 路径不对都会报错）。

    不以仓库根为目标。Claude Code 2.1.337 起，根目录的 CLAUDE.md（给在本仓库里工作的维护者看的）
    会被当成「插件根目录的上下文」报一条警告，--strict 下致败。SKILL.md 两种目标都不查，由 verify.py 把关。
    """
    done = subprocess.run(
        ["claude", "plugin", "validate", ".claude-plugin/marketplace.json", "--strict"],
        cwd=REPO_ROOT,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )

    assert done.returncode == 0, done.stdout + done.stderr
