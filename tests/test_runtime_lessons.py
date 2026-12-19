"""把真实使用中反复纠正的工作要求钉在维护约定和对应 Skill 里，避免下次再犯。"""

from __future__ import annotations

import os

import pytest

from helpers import REPO_ROOT

# 测试快照（发布包 + 测试）里的 AGENTS.md 是发版生成的占位，不是后台仓库真身：跟它有关的断言在快照里跳过。
SNAPSHOT = os.environ.get("MMB_CI_SNAPSHOT") == "1"


def read(relative: str) -> str:
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


@pytest.mark.skipif(SNAPSHOT, reason="测试快照里的 AGENTS.md 是生成的占位，不是后台仓库真身")
def test_需要登录态时优先复用用户已有浏览器会话() -> None:
    files = (
        read("AGENTS.md"),
        read("skills/jianji/mmb-fabu/SKILL.md"),
        read("skills/fupan/mmb-fupan/SKILL.md"),
        read("skills/rukou/mmb-zhangnaozi/SKILL.md"),
    )
    for text in files:
        assert "默认浏览器" in text and "无头浏览器" in text and "登录" in text


@pytest.mark.skipif(SNAPSHOT, reason="测试快照里的 AGENTS.md 是生成的占位，不是后台仓库真身")
def test_微信对话只走既有读取入口() -> None:
    for relative in ("AGENTS.md", "skills/rukou/mmb-zhangnaozi/SKILL.md"):
        text = read(relative)
        assert "微信" in text and "不要直接操控微信客户端" in text.replace("不得直接操控微信客户端", "不要直接操控微信客户端")
        assert "既有" in text or "已经验证过的技能" in text


def test_视频成片要真画中画_强开屏_可读截图和不混入对标素材() -> None:
    text = read("skills/zhizuo/mmb-donghua-hyperframes/SKILL.md")
    for rule in (
        "画中画里必须是真视频",
        "至少在不同时间点看两帧",
        "开屏先抓人",
        "产品截图要看得见重点",
        "对标素材只用于学习",
        "看真片，不看占位图",
    ):
        assert rule in text, rule
