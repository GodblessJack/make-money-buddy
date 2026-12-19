"""装完自动跑初始化三道闸 + check 升级如实报三道闸状态：只测对外行为——命令输出、退出码、状态文件。

子进程环境由 helpers.run_python 统一设为离线（MMB_DEPS_OFFLINE=1）：依赖只探测不安装，
lark-cli/wx-cli 在假家目录里找不到就如实记「缺失」，绝不碰网络。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from helpers import RunResult


def setup_file(home: Path) -> Path:
    return home / ".mmb" / "setup.json"


def read_setup(home: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(setup_file(home).read_text(encoding="utf-8"))
    return data


def test_装完当场自动跑_状态文件盖了依赖与扫描两戳(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install()

    assert result.code == 0, result.output
    state = read_setup(home)
    gates = state["闸"]
    assert gates["依赖"]["状态"] == "完成", json.dumps(state, ensure_ascii=False)
    details = gates["依赖"]["明细"]
    for name in ("lark-cli", "wx-cli", "ffmpeg"):
        assert details[name]["状态"] in ("就绪", "缺失"), details
        assert details[name]["说明"], details
    assert gates["扫描"]["状态"] == "完成", json.dumps(state, ensure_ascii=False)
    scans = gates["扫描"]["明细"]
    for route in ("电脑文档", "飞书", "微信", "素材文件夹", "对话历史"):
        assert scans[route]["状态"] in ("完成", "不通"), scans
        assert scans[route]["说明"], scans
    assert "依赖" in result.output and "扫描" in result.output, result.output


def test_自检如实报三道闸_采访没做也给下一步_不影响退出码(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()

    result = install("check")

    assert result.code == 0, result.output
    assert "依赖" in result.output and "扫描" in result.output, result.output
    assert "采访" in result.output and "mmb-caifang" in result.output, result.output


def test_自检_没盖戳算问题_退出码非零_指向_setup(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    setup_file(home).unlink()  # 模拟装了一半：链接都在，三道闸没跑

    result = install("check")

    assert result.code == 1, result.output
    assert "install.py setup" in result.output, result.output


def test_setup_子命令_强制重跑并报告五路结论(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    install()
    setup_file(home).unlink()  # 戳没了：setup 子命令负责补回来

    result = install("setup")

    assert result.code == 0, result.output
    for route in ("电脑文档", "飞书", "微信", "素材文件夹", "对话历史"):
        assert route in result.output, result.output
    state = read_setup(home)
    assert state["闸"]["扫描"]["状态"] == "完成"
    check = install("check")
    assert check.code == 0, check.output
