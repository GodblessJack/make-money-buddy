"""监工拦初始化：三道闸没走完不许谎称「装好了」收尾；会员亲口说「先不弄了」放一轮，下一轮照拦。

只测对外行为——从标准输入递宿主会给的信息，看标准输出、退出码与家目录里的状态文件。
"""

from __future__ import annotations

import json
from pathlib import Path

from helpers import RunResult, run_python
from mmb import brain, setup


def run_watch(package: Path, payload: object = None, *args: str) -> RunResult:
    """模拟 AI 软件调用监工：把这次事件的信息从标准输入递给它。"""
    return run_python(
        package / "install.py",
        "watch",
        *args,
        cwd=package,
        input_bytes=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )


def turn_ended(package: Path, cwd: Path, last: str, **fields: object) -> RunResult:
    payload: dict[str, object] = {"session_id": "s1", "cwd": str(cwd), "stop_hook_active": False, "last_assistant_message": last}
    return run_watch(package, {**payload, **fields}, "--event", "stop")


def member_says(package: Path, cwd: Path, prompt: str) -> RunResult:
    return run_watch(package, {"session_id": "s1", "cwd": str(cwd), "prompt": prompt})


def finish_gates(home: Path) -> None:
    """把假家目录做成三道闸都走完：依赖、扫描盖戳，画像页写上初始化完成。"""
    setup.record_dependencies(home, {name: {"状态": "就绪", "说明": "在。"} for name in setup.DEPENDENCIES})
    setup.record_scans(home, {name: {"状态": "完成", "说明": "好。", "数量": 0} for name in setup.ROUTES})
    page = brain.folder(home) / "USER.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\n初始化: 已完成\n---\n\n# 画像\n", encoding="utf-8")


def blocked(result: RunResult) -> dict[str, object] | None:
    """监工拦了吗：拦了标准输出上是一个 decision=block 的 JSON 对象。"""
    try:
        verdict = json.loads(result.output)
    except ValueError:
        return None
    return verdict if isinstance(verdict, dict) and verdict.get("decision") == "block" else None


def test_三道闸没走完_拦下收尾_写清缺哪几道与下一步(package: Path, home: Path) -> None:
    result = turn_ended(package, package, "装好了，全部正常。")

    verdict = blocked(result)
    assert verdict, result.output
    reason = str(verdict.get("reason") or "")
    assert "依赖" in reason and "扫描" in reason and "采访" in reason, reason
    assert "install.py setup" in reason and "mmb-caifang" in reason, reason


def test_三道闸都走完_不拦(package: Path, home: Path) -> None:
    finish_gates(home)
    result = turn_ended(package, package, "装好了，全部正常。")
    assert blocked(result) is None, result.output


def test_会员亲口说先不弄了_放一轮_下一轮照拦(package: Path, home: Path) -> None:
    said = member_says(package, package, "先不弄了，等下再说")
    assert not blocked(said), said.output

    first = turn_ended(package, package, "好的，那先到这里。")
    assert blocked(first) is None, f"本人说过暂缓：这一轮放行。{first.output}"

    second = turn_ended(package, package, "好的，那先到这里。")
    assert blocked(second), f"只放一轮：下一轮照拦。{second.output}"


def test_跟_MMB_无关的对话_不拦(package: Path, home: Path, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    result = turn_ended(package, elsewhere, "今天的天气查询做好了吗？做完收工。")
    assert blocked(result) is None, result.output


def test_一轮只拦一次(package: Path, home: Path) -> None:
    result = turn_ended(package, package, "装好了。", stop_hook_active=True)
    assert blocked(result) is None, result.output


def test_新开对话_提醒初始化没走完(package: Path, home: Path) -> None:
    result = run_watch(package, {}, "--event", "start")
    assert "初始化" in result.output, result.output
    assert "install.py setup" in result.output or "mmb-caifang" in result.output, result.output


def test_新开对话_走完就不提(package: Path, home: Path) -> None:
    finish_gates(home)
    result = run_watch(package, {}, "--event", "start")
    assert "初始化" not in result.output, result.output
