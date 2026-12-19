"""验收闸门的对外行为：仓库里票据/验收清单不满足完成标准时，acceptance.py 要报错并返回非 0。"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, run_python

CHECKLIST = Path("docs/design/2026-12-15-验收标准清单.md")
ISSUES = Path(".scratch/mmb-v1/issues")
NUMBERS = tuple(range(62, 78))

CHECKLIST_TEXT = """# 测试验收标准清单

## 总则（最高优先）

1. **完成 = 会员手上拿到、装得上、真的用得起来的正式产品。** 原型、模拟数据、静态样张、演示页、文档一律不能当交付物。
2. **目标锁定，不可随意修改或降级。**
3. 验收在会员装好的环境里跑：只在开发目录跑通、只跑脚本、只看测试报告都无效。
4. **每张票逐条勾；没勾满就是没完成任务。**

## 一、每张票的完成标准（缺一不算完成）

""" + "\n".join(f"- [ ] 标准 {index}" for index in range(1, 12)) + """

## 二、最终整品验收清单（票 77 逐条勾）

""" + "\n".join(f"- [ ] 验收 {index}" for index in range(1, 11)) + "\n"


def ticket_text(number: int, *, status: str = "ready-for-agent", checked: bool = True, evidence: str = "", blocked: str = "None") -> str:
    """一张合规格式的票；按参数控制是否勾满、是否有验证记录、前置票。"""
    box = "- [x]" if checked else "- [ ]"
    tail = f"\n\n**验证记录：**\n{evidence}\n" if evidence else "\n"
    return (
        f"# {number} — 测试票\n\n"
        f"**What to build:** 测试用途。\n\n"
        f"**Blocked by:** {blocked}\n\n"
        f"**Status:** {status}\n\n"
        f"{box} 完成标准见 `docs/design/2026-12-15-验收标准清单.md`\n"
        + tail
    )


def make_repo(tmp_path: Path) -> Path:
    """一份合规的最小验收仓库：清单 + 62–77 票都齐全。"""
    repo = tmp_path / "repo"
    (repo / CHECKLIST.parent).mkdir(parents=True)
    (repo / CHECKLIST).write_text(CHECKLIST_TEXT, encoding="utf-8")
    (repo / ISSUES).mkdir(parents=True)
    for number in NUMBERS:
        (repo / ISSUES / f"{number}-测试票.md").write_text(ticket_text(number), encoding="utf-8")
    return repo


@pytest.fixture
def gate() -> Callable[..., RunResult]:
    """对某个仓库运行验收闸门。"""

    def run(repo: Path) -> RunResult:
        return run_python(REPO_ROOT / "acceptance.py", repo.as_posix(), cwd=REPO_ROOT)

    return run


def test_合规的仓库通过(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    result = gate(make_repo(tmp_path))
    assert result.code == 0, result.output
    assert "验收闸门通过" in result.output


def test_缺验收清单要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / CHECKLIST).unlink()
    result = gate(repo)
    assert result.code == 1
    assert "验收标准清单" in result.output


def test_清单总则被删改要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    path = repo / CHECKLIST
    path.write_text(path.read_text(encoding="utf-8").replace("目标锁定，不可随意修改或降级", "可以调整"), encoding="utf-8")
    result = gate(repo)
    assert result.code == 1
    assert "目标锁定" in result.output


def test_缺票据要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / ISSUES / "77-测试票.md").unlink()
    result = gate(repo)
    assert result.code == 1
    assert "77" in result.output


def test_标done但验收框没勾满要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / ISSUES / "62-测试票.md").write_text(
        ticket_text(62, status="done（测试）", checked=False, evidence="命令与测试通过，截图留证。"),
        encoding="utf-8",
    )
    result = gate(repo)
    assert result.code == 1
    assert "没勾满" in result.output


def test_标done但没有验证记录要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / ISSUES / "62-测试票.md").write_text(ticket_text(62, status="done（测试）"), encoding="utf-8")
    result = gate(repo)
    assert result.code == 1
    assert "验证记录" in result.output


def test_标done且勾满有记录但前置票没完成要报错(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    (repo / ISSUES / "65-测试票.md").write_text(
        ticket_text(65, status="done（测试）", blocked="64", evidence="命令与测试输出留证，浏览器检查通过。"),
        encoding="utf-8",
    )
    result = gate(repo)
    assert result.code == 1
    assert "前置票 64" in result.output


def test_标done且勾满有记录前置也done则通过(gate: Callable[..., RunResult], tmp_path: Path) -> None:
    repo = make_repo(tmp_path)
    evidence = "命令与测试输出留证，浏览器截图通过。"
    (repo / ISSUES / "64-测试票.md").write_text(
        ticket_text(64, status="done（测试）", evidence=evidence), encoding="utf-8"
    )
    (repo / ISSUES / "65-测试票.md").write_text(
        ticket_text(65, status="done（测试）", blocked="64", evidence=evidence), encoding="utf-8"
    )
    result = gate(repo)
    assert result.code == 0, result.output


def test_真实仓库当前通过验收闸门() -> None:
    if os.environ.get("MMB_CI_SNAPSHOT") == "1":
        pytest.skip("这是发版时生成的测试快照（MMB_CI_SNAPSHOT=1），不是后台仓库本身")
    result = run_python(REPO_ROOT / "acceptance.py", cwd=REPO_ROOT)
    assert result.code == 0, result.output


def test_控制台编码不是_UTF8_时也能正常打印中文(
    gate: Callable[..., RunResult], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")
    result = gate(make_repo(tmp_path))
    assert result.code == 0, result.output
    assert "验收闸门通过" in result.output
