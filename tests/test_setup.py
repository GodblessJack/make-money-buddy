"""初始化三道闸的状态机：依赖装齐、五路扫描、采访完成，各盖各的戳，只认机器结论不认口头汇报。

状态文件在家目录的 ~/.mmb/setup.json；坏了当没走过流程，绝不让安装或监工崩掉。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mmb import brain, dependencies, growth, setup


def state_file(home: Path) -> Path:
    return home / ".mmb" / "setup.json"


def write_state(home: Path, data: object) -> None:
    state_file(home).parent.mkdir(parents=True, exist_ok=True)
    state_file(home).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def mark_interviewed(home: Path) -> None:
    """把假家目录做成「采访已完成」：画像页写着 初始化: 已完成（采访认的就是它）。"""
    page = brain.folder(home) / "USER.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\n初始化: 已完成\n---\n\n# 画像\n", encoding="utf-8")


def test_没走过流程时_三道闸都缺(home: Path) -> None:
    assert not setup.complete(home)
    pending = setup.pending(home)
    assert any("依赖" in item for item in pending), pending
    assert any("扫描" in item for item in pending), pending
    assert any("采访" in item for item in pending), pending


def test_状态文件坏了_当没走过流程_不抛错(home: Path) -> None:
    state_file(home).parent.mkdir(parents=True, exist_ok=True)
    state_file(home).write_text("这不是 JSON", encoding="utf-8")
    assert not setup.complete(home)
    assert setup.pending(home), "坏了也要如实列出全部缺项"
    write_state(home, {"闸": "不是字典"})
    assert not setup.complete(home)
    assert setup.pending(home)


def test_依赖盖戳后_只剩扫描与采访(home: Path) -> None:
    setup.record_dependencies(
        home,
        {
            "lark-cli": {"状态": "就绪", "说明": "已找到飞书官方命令行工具。"},
            "wx-cli": {"状态": "缺失", "说明": "连不上发布页。"},
            "ffmpeg": {"状态": "就绪", "说明": "ffmpeg 6.1"},
        },
    )
    pending = setup.pending(home)
    assert not any("依赖" in item for item in pending), pending
    assert any("扫描" in item for item in pending), pending
    assert any("采访" in item for item in pending), pending
    assert not setup.complete(home), "采访没做就不算走完"


def test_五路扫描盖戳_含一路不通也算有结论(home: Path) -> None:
    setup.record_dependencies(home, {"lark-cli": {"状态": "就绪", "说明": "在。"}})
    setup.record_scans(
        home,
        {
            "电脑文档": {"状态": "完成", "说明": "形成 2 个候选。", "数量": 2},
            "飞书": {"状态": "不通", "说明": "还没安装 lark-cli。", "数量": 0},
            "微信": {"状态": "完成", "说明": "找到 1 个候选。", "数量": 1},
            "素材文件夹": {"状态": "完成", "说明": "看到 3 份逐字稿。", "数量": 3},
            "对话历史": {"状态": "完成", "说明": "提取 5 条候选。", "数量": 5},
        },
    )
    pending = setup.pending(home)
    assert not any("依赖" in item or "扫描" in item for item in pending), pending
    assert any("采访" in item for item in pending), pending
    assert not setup.complete(home)


def test_采访完成由大脑现算(home: Path) -> None:
    setup.record_dependencies(home, {"lark-cli": {"状态": "就绪", "说明": "在。"}})
    setup.record_scans(home, {name: {"状态": "完成", "说明": "好。", "数量": 0} for name in setup.ROUTES})
    assert not setup.complete(home)
    mark_interviewed(home)
    assert setup.complete(home)
    assert setup.pending(home) == []


def test_暂缓只放一轮(home: Path) -> None:
    assert not setup.consume_postpone(home), "没记过暂缓就没有可消费的"
    setup.postpone(home, "先不弄了，等下再说")
    assert setup.consume_postpone(home), "记了暂缓：这一轮放行"
    assert not setup.consume_postpone(home), "只放一轮：下一轮照拦"
    saved = json.loads(state_file(home).read_text(encoding="utf-8"))
    assert "等下再说" in json.dumps(saved, ensure_ascii=False)


def test_依赖闸_逐项记录三种结论(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        dependencies, "ensure_lark", lambda home: dependencies.Dependency(True, Path("/x/lark-cli"), "已找到飞书官方命令行工具。")
    )
    monkeypatch.setattr(
        dependencies,
        "ensure_wx",
        lambda home: dependencies.Dependency(False, None, "连不上 wx-cli 的发布页，微信依赖还没装上。"),
    )
    monkeypatch.setattr(dependencies, "probe_ffmpeg", lambda: dependencies.Dependency(True, Path("/usr/bin/ffmpeg"), "ffmpeg 6.1"))
    details = setup.run_dependency_gate(home)
    assert details["lark-cli"]["状态"] == "就绪"
    assert details["wx-cli"]["状态"] == "缺失"
    assert "连不上" in details["wx-cli"]["说明"]
    assert details["ffmpeg"]["状态"] == "就绪"
    assert not any("依赖" in item for item in setup.pending(home))


def fake_report(steps: dict[str, tuple[str, str, int]]) -> growth.PassReport:
    return growth.PassReport(
        True,
        "install",
        "full",
        1,
        {name: growth.StepResult(status, summary, changed) for name, (status, summary, changed) in steps.items()},
        sum(changed for _, _, changed in steps.values()),
    )


def test_扫描闸_五路结论来自_growth_全量扫描(home: Path, package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        growth,
        "tick",
        lambda home, repo, **kw: fake_report(
            {
                "external": ("ok", "新增 2 个待确认候选。", 2),
                "scripts": ("ok", "看到 3 份逐字稿。", 3),
                "conversations": ("ok", "提取 5 条候选。", 5),
            }
        ),
    )
    state = growth.load_state(home)
    state["来源检查"] = {
        "电脑": {"状态": "ok", "说明": "检查了 32 份文本，形成 2 个候选。", "候选": 2},
        "飞书": {"状态": "dependency", "说明": "还没安装 lark-cli。", "候选": 0},
        "微信": {"状态": "ok", "说明": "找到 1 个候选。", "候选": 1},
    }
    growth.save_state(home, state)
    details = setup.run_scan_gate(home, package)
    assert details["电脑文档"]["状态"] == "完成" and details["电脑文档"]["数量"] == 2
    assert details["飞书"]["状态"] == "不通" and "lark-cli" in details["飞书"]["说明"]
    assert details["微信"]["状态"] == "完成" and details["微信"]["数量"] == 1
    assert details["素材文件夹"]["状态"] == "完成" and details["素材文件夹"]["数量"] == 3
    assert details["对话历史"]["状态"] == "完成" and details["对话历史"]["数量"] == 5
    assert not any("扫描" in item for item in setup.pending(home))


def test_扫描闸_某一路没跑成_记不通加原因(home: Path, package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(home: Path, repo: Path, **kw: object) -> growth.PassReport:
        raise OSError("磁盘满了")

    monkeypatch.setattr(growth, "tick", boom)
    details = setup.run_scan_gate(home, package)
    assert set(details) == set(setup.ROUTES)
    for name in setup.ROUTES:
        assert details[name]["状态"] == "不通", name
        assert details[name]["说明"], name
    assert not any("扫描" in item for item in setup.pending(home)), "有结论（含不通）就算这道闸走过"


def test_装完自动跑_盖了两道戳_已有结论时不重扫(home: Path, package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        dependencies, "ensure_lark", lambda home: dependencies.Dependency(True, Path("/x/lark-cli"), "在。")
    )
    monkeypatch.setattr(dependencies, "ensure_wx", lambda home: dependencies.Dependency(True, Path("/x/wx-cli"), "在。"))
    monkeypatch.setattr(dependencies, "probe_ffmpeg", lambda: dependencies.Dependency(True, Path("/x/ffmpeg"), "6.1"))

    def tick(home: Path, repo: Path, **kw: object) -> growth.PassReport:
        calls.append("tick")
        return fake_report({"external": ("ok", "好。", 0), "scripts": ("ok", "好。", 0), "conversations": ("ok", "好。", 0)})

    monkeypatch.setattr(growth, "tick", tick)
    report = setup.run(home, package)
    assert report.ok
    assert calls == ["tick"]
    again = setup.run(home, package)
    assert again.ok
    assert calls == ["tick"], "三道闸已有结论时不重扫（git pull 自动同步不反复扫）"
    forced = setup.run(home, package, force=True)
    assert forced.ok
    assert calls == ["tick", "tick"], "install.py setup 强制重跑"
