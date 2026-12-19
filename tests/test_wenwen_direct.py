"""问问直接回答层（票 76）：启动时把大脑里已有的事摆全，带字数预算与出处，不编数。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude、~/.codex。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, run_python

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "scripts" / "wenwen.py"
BRAIN = Path(".mmb") / "brain"
PLUGIN_JSON = REPO_ROOT / ".claude-plugin" / "plugin.json"
ROUTES_MD = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "routes.md"
SKILL_MD = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "SKILL.md"


@pytest.fixture
def wenwen(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def root(home: Path) -> Path:
    return home / BRAIN


def write_page(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def initialize_user(home: Path, extra: str = "") -> None:
    body = (
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天；绝对不能说「稳赚」\n"
        f"{extra}"
        "## 时间线\n\n- 2026-12-14 初始化完成。\n"
    )
    write_page(root(home) / "USER.md", body)


def initialize_brain(home: Path) -> None:
    initialize_user(home)
    write_page(
        root(home) / "shengyi" / "main.md",
        "---\n页面: \"我的生意\"\n更新: \"2026-12-15\"\n---\n\n"
        "# 我的生意\n\n## 基本情况\n\n"
        "- 卖什么：给小店主做的账务训练营\n"
        "- 怎么交付：线上训练营与一对一陪跑\n"
        "- 卖给谁：刚开始做小生意的小店主\n"
        "- 一句话定位：帮小店主用 AI 三分钟理清进货账\n"
        "- 定位句：我帮刚开始做小生意的小店主，用 AI 三分钟理清进货账；为什么是我：做过 300 家门店的账\n"
        "- 赛道：AI 工具提效\n"
        "## 时间线\n\n- 2026-12-15 采访：完成定位规划第 2 版。\n",
    )
    write_page(
        root(home) / "pinwei" / "main.md",
        "---\n页面: \"我的品味\"\n更新: \"2026-12-15\"\n---\n\n"
        "# 我的品味\n\n## 口吻与红线\n\n"
        "- 语气：直接，像老朋友聊天\n"
        "- 口头禅：说白了，就这样\n"
        "- 题材禁区：不承诺稳赚\n"
        "## 口吻特征\n\n- （还没有）\n"
        "## 时间线\n\n- 2026-12-15 采访：记下口吻。\n",
    )
    write_page(
        root(home) / "zhanghao" / "main.md",
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"我帮小店主用 AI 三分钟理清进货账\"\n更新: \"2026-12-15\"\n---\n\n"
        "# 账号档案\n\n## 档案\n\n- 平台：抖音\n- 品牌名：阿珍\n- 定位：我帮小店主用 AI 三分钟理清进货账\n"
        "## 时间线\n\n- 2026-12-15 定位报告第 2 版回写。\n",
    )
    write_page(
        root(home) / "shipin" / "001.md",
        "---\n页面: \"内容记录\"\n标题: \"早餐店对账三条\"\n平台: \"抖音\"\n阶段: \"复盘\"\n"
        "播放量: \"12800\"\n点赞量: \"640\"\n收藏量: \"320\"\n转发量: \"90\"\n评论量: \"40\"\n"
        "点赞收藏比: \"2.00\"\n同类对比: \"点赞中位数 500（来源：拆解对标 2 条；取数日期 2026-12-14）\"\n"
        "标签: [\"AI\", \"早餐\"]\n发布日期: \"2026-12-01\"\n取数日期: \"2026-12-14\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 内容记录：早餐店对账三条\n\n## 时间线\n\n- 2026-12-14 复盘：保存台账。\n",
    )
    write_page(
        root(home) / "shipin" / "002.md",
        "---\n页面: \"内容记录\"\n标题: \"AI 写文案踩坑\"\n平台: \"抖音\"\n阶段: \"制作\"\n"
        "更新: \"2026-12-15\"\n---\n\n# 内容记录：AI 写文案踩坑\n\n## 时间线\n\n- 2026-12-15 制作：成片还没剪。\n",
    )
    write_page(
        root(home) / "shipin" / "003.md",
        "---\n页面: \"内容记录\"\n标题: \"开店的三个账\"\n平台: \"抖音\"\n阶段: \"复盘\"\n"
        "播放量: \"9000\"\n点赞量: \"300\"\n收藏量: \"400\"\n点赞收藏比: \"0.75\"\n"
        "标签: [\"记账\"]\n取数日期: \"2026-12-13\"\n更新: \"2026-12-13\"\n---\n\n# 内容记录：开店的三个账\n",
    )
    write_page(
        root(home) / "xuanti" / "001.md",
        "---\n页面: \"选题\"\n编号: \"001\"\n标题: \"小店主用 AI 对进货账\"\n状态: \"待定\"\n"
        "参考对标: \"brain/duibiao/视频-douyin-123.md\"\n关联报告: \"deliverables/mmb-baogao/001-v1/index.html\"\n"
        "更新: \"2026-12-14\"\n---\n\n# 选题\n",
    )
    write_page(
        root(home) / "duibiao" / "视频-douyin-123.md",
        "---\n页面: \"对标视频\"\n标题: \"早餐店老板对账\"\n平台: \"抖音\"\n平台名: \"抖音\"\n"
        "作者: \"阿珍对标\"\n赛道: \"小店经营\"\n播放量: \"32000\"\n点赞: \"1200\"\n收藏: \"600\"\n"
        "发布日期: \"2026-11-20\"\n标签: [\"早餐\", \"对账\"]\n"
        "报告: \"deliverables/mmb-baogao/001-v1/index.html\"\n更新: \"2026-12-14\"\n---\n\n# 对标视频：早餐店老板对账\n",
    )
    write_page(
        root(home) / "duibiao" / "账号-douyin-阿珍对标.md",
        "---\n页面: \"对标账号\"\n平台: \"抖音\"\n作者: \"阿珍对标\"\n拆解视频数: \"1\"\n"
        "最近拆解: \"早餐店老板对账（2026-12-14）\"\n定位: \"帮小店主理清进货账\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 对标账号：阿珍对标\n",
    )
    write_page(
        root(home) / "zhuizigao" / "001-v1.md",
        "---\n页面: \"逐字稿\"\n稿号: \"001\"\n版本: \"1\"\n标题: \"AI 对账三步\"\n阶段: \"已定稿\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 逐字稿：AI 对账三步\n",
    )
    write_page(
        root(home) / "sucai" / "sp-abc" / "main.md",
        "---\n页面: \"视频素材\"\n编号: \"sp-abc\"\n标题: \"早餐店实拍\"\n类型: \"视频\"\n"
        "时长秒: \"32.0\"\n描述: \"早上六点店门口排队\"\n标签: \"早餐,排队\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 早餐店实拍\n",
    )
    write_page(
        root(home) / "dongcha" / "001.md",
        "---\n页面: \"洞察\"\n编号: \"001\"\n标题: \"以后都用短句\"\n类别: \"偏好\"\n规则: \"长期规则\"\n"
        "日期: \"2026-12-14\"\n原话: \"以后都用短句，别写成一大段\"\n写回: \"我的品味 · 语气\"\n---\n\n"
        "# 洞察：以后都用短句\n",
    )
    write_page(
        root(home) / "log" / "2026-12.md",
        "---\n页面: \"工作日志\"\n月份: \"2026-12\"\n---\n\n# 工作日志（2026-12）\n\n## 时间线\n\n"
        "- 2026-12-14 复盘：写入账号台账。\n- 2026-12-15 采访：完成定位规划第 2 版。\n",
    )
    deliverables = home / ".mmb" / "deliverables" / "mmb-caifang"
    for version, date in ((1, "2026-12-14"), (2, "2026-12-15")):
        folder = deliverables / f"001-v{version}"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(
            f"<!DOCTYPE html><meta charset=\"utf-8\"><h1>小店主账号定位报告</h1><p>第 {version} 版</p>",
            encoding="utf-8",
        )
        (folder / "manifest.json").write_text(
            json.dumps(
                {
                    "标题": "小店主账号定位报告",
                    "类型": "定位报告",
                    "日期": date,
                    "入口文件": "index.html",
                    "skill": "mmb-caifang",
                    "版本": version,
                    "编号": "001",
                    "大脑页面": ["brain/shengyi/main.md", "brain/zhanghao/main.md"],
                    "摘要": "推荐赛道：AI 工具提效；帮小店主用 AI 三分钟理清进货账",
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )


def test_定位问题_我的生意账号档案与定位报告摘要都摆出来_带出处(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "shengyi/main.md" in result.output, result.output
    assert "一句话定位：帮小店主用 AI 三分钟理清进货账" in result.output, result.output
    assert "账号档案" in result.output and "zhanghao/main.md" in result.output, result.output
    assert "定位：我帮小店主用 AI 三分钟理清进货账" in result.output, result.output
    assert "定位报告（最新第 2 版，2026-12-15" in result.output, result.output
    assert "推荐赛道：AI 工具提效" in result.output, result.output
    assert "共 2 版" in result.output, result.output


def test_口吻问题_我的品味摆出来_带出处(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "pinwei/main.md" in result.output, result.output
    assert "语气：直接，像老朋友聊天" in result.output, result.output
    assert "口头禅：说白了，就这样" in result.output, result.output
    assert "题材禁区：不承诺稳赚" in result.output, result.output


def test_卖什么的问题_我的生意摆出来_带出处(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "卖什么：给小店主做的账务训练营" in result.output, result.output
    assert "怎么交付：线上训练营与一对一陪跑" in result.output, result.output
    assert "我的生意" in result.output and "shengyi/main.md" in result.output, result.output


def test_赞藏比最高的问题_每条视频的最新指标与出处都在(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "复盘台账摘要" in result.output and "新的在前" in result.output, result.output
    first = result.output.index("shipin/001.md")
    assert "《早餐店对账三条》" in result.output, result.output
    line_001 = result.output[first : result.output.find("\n", first)]
    for piece in ("播放量 12800", "点赞量 640", "收藏量 320", "转发量 90", "评论量 40", "点赞收藏比 2.00"):
        assert piece in line_001, line_001
    assert "同类对比 点赞中位数 500" in line_001, line_001
    assert "标签 AI、早餐" in line_001, line_001
    third = result.output.index("shipin/003.md")
    line_003 = result.output[third : result.output.find("\n", third)]
    assert "点赞收藏比 0.75" in line_003, line_003
    assert first < third, result.output  # 12-14 的排在 12-13 前面，赞藏比最高一眼可辨


def test_上一条卡在哪的问题_最近一条排在前面且带阶段与日志(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    latest = result.output.index("shipin/002.md")
    older = result.output.index("shipin/001.md")
    assert latest < older, result.output  # 更新时间最新的一条排在最前
    line_002 = result.output[latest : result.output.find("\n", latest)]
    assert "《AI 写文案踩坑》" in line_002 and "阶段「制作」" in line_002, line_002
    assert "还没有复盘数据" in line_002, line_002
    assert "2026-12-15 制作：成片还没剪" in result.output or "2026-12-15 采访：完成定位规划第 2 版" in result.output, result.output


def test_拆过什么的问题_对标视频与对标账号摆出来_带拆解报告(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "duibiao/视频-douyin-123.md" in result.output, result.output
    assert "《早餐店老板对账》" in result.output and "作者 @阿珍对标" in result.output, result.output
    assert "赛道 小店经营" in result.output and "点赞 1200" in result.output, result.output
    assert "deliverables/mmb-baogao/001-v1/index.html" in result.output, result.output
    assert "duibiao/账号-douyin-阿珍对标.md" in result.output, result.output
    assert "拆解视频数 1" in result.output, result.output


def test_选题逐字稿素材我的洞察都摆出来(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize_brain(home)

    result = wenwen()

    assert result.code == 0, result.output
    assert "xuanti/001.md《小店主用 AI 对进货账》" in result.output, result.output
    assert "状态「待定」" in result.output, result.output
    assert "zhuizigao/001-v1.md" in result.output and "已定稿" in result.output, result.output
    assert "素材库" in result.output and "共 1 条" in result.output, result.output
    assert "sp-abc" in result.output and "早餐店实拍" in result.output, result.output
    assert "dongcha/001.md" in result.output, result.output
    assert "以后都用短句，别写成一大段" in result.output, result.output
    assert "类别：偏好" in result.output and "规则：长期规则" in result.output, result.output


def test_未知记录_没有就如实说没有_规则写明不编数(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_user(home)

    result = wenwen()

    assert result.code == 0, result.output
    for empty in (
        "还没有记下我的生意",
        "还没有记下我的品味",
        "还没有定位报告",
        "大脑里还没有内容记录",
        "还没有选题",
        "还没有拆解过对标",
        "还没有逐字稿",
        "还没有记下你的洞察",
        "还没有素材",
        "还没有工作日志",
    ):
        assert empty in result.output, f"缺了空状态说明：{empty}\n{result.output}"
    assert "直接照实回答并标出来自哪一页" in result.output, result.output
    assert "大脑里还没有记下这个" in result.output, result.output
    assert "不编数" in result.output, result.output
    assert "routes.md" in result.output and "交回采访" in result.output, result.output
    assert "只准指这些" in result.output and "还没上线" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_字数预算_超长正文与过多记录都截短并指向原处(
    home: Path, wenwen: Callable[..., RunResult]
) -> None:
    initialize_brain(home)
    user = root(home) / "USER.md"
    user.write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-14\"\n---\n\n"
        "# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天\n\n"
        + "这是一段很长的画像。" * 600
        + "\n\n尾巴标记不该出现\n\n## 时间线\n\n- 2026-12-14 初始化完成。\n",
        encoding="utf-8",
    )
    for number in range(4, 39):
        write_page(
            root(home) / "shipin" / f"{number:03d}.md",
            f"---\n页面: \"内容记录\"\n标题: \"第 {number} 条\"\n阶段: \"制作\"\n更新: \"2026-12-01\"\n---\n\n"
            f"# 内容记录：第 {number} 条\n",
        )

    result = wenwen()

    assert result.code == 0, result.output
    assert "已截短，全文读" in result.output and "USER.md" in result.output, result.output
    assert "尾巴标记不该出现" not in result.output, result.output
    assert "还有" in result.output and "条，全文读" in result.output, result.output
    assert "brain/shipin" in result.output, result.output
    assert len(result.output) < 30000, len(result.output)


def test_问问只读大脑_运行前后一个字节都不变(home: Path, wenwen: Callable[..., RunResult]) -> None:
    initialize_brain(home)

    def snapshot() -> dict[str, str]:
        return {
            path.relative_to(home).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((home / ".mmb").rglob("*"))
            if path.is_file()
        }

    before = snapshot()
    result = wenwen()
    after = snapshot()

    assert result.code == 0, result.output
    assert after == before, "问问只读大脑，运行前后文件必须一模一样"


def test_不新建助理skill_会员可见不出现新名字() -> None:
    data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    names = {str(ref).rsplit("/", 1)[-1] for ref in data["skills"]}
    assert "mmb-zhuli" not in names
    routes_text = ROUTES_MD.read_text(encoding="utf-8")
    assert "mmb-zhuli" not in routes_text
    assert "助理" not in routes_text


def test_SKILL_md写清直接回答带出处与不编() -> None:
    text = SKILL_MD.read_text(encoding="utf-8")
    for word in (
        "直接照实回答",
        "哪一页",
        "不编",
        "如实说",
        "赞藏比",
        "定位",
        "口吻",
        "卖什么",
        "拆过",
        "卡在哪",
        "我的生意",
        "我的品味",
        "定位报告",
        "复盘台账",
    ):
        assert word in text, f"SKILL.md 缺了「{word}」"
    assert "mmb-zhuli" not in text
