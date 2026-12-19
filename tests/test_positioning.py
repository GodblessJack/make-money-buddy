"""定位规划与定位报告（票 75）：深度模式读本体与材料、一次一问、报告校验/版本/回写与本体定位页。"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, deliverable, positioning

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "scripts" / "caifang.py"
SKILL_DIR = REPO_ROOT / "skills" / "rukou" / "mmb-caifang"


@pytest.fixture
def caifang(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def seed_home(home: Path) -> None:
    brain.make_skeleton(home)
    root = brain.folder(home)
    user = root / "USER.md"
    brain.write(user, brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"))
    shengyi = root / "shengyi" / "main.md"
    brain.write(
        shengyi,
        brain.page(
            {"页面": "我的生意", "更新": "2026-12-14"},
            "我的生意",
            "会员的生意。",
            [
                (
                    "基本情况",
                    [
                        "卖什么：会员自己写的生意（已确认）",
                        "怎么交付：线上训练营",
                        "卖给谁：（待确认）",
                        "凭什么由你讲：做过 300 家门店的账",
                    ],
                ),
                ("会员补充", ["会员自己写的段落，一个字也不能动。"]),
            ],
            ["2026-12-14 会员自己写的记录。"],
        ),
    )
    pinwei = root / "pinwei" / "main.md"
    brain.write(
        pinwei,
        brain.page(
            {"页面": "我的品味", "更新": "2026-12-14"},
            "我的品味",
            "会员的口吻。",
            [
                ("口吻与红线", ["语气：直接，像老朋友聊天", "口头禅：（待确认）"]),
                ("口吻特征", ["（还没有）"]),
            ],
            ["2026-12-14 会员自己写的品味记录。"],
        ),
    )
    zhanghao = root / "zhanghao" / "main.md"
    brain.write(
        zhanghao,
        brain.page(
            {"页面": "账号档案", "平台": "抖音", "品牌名": "阿珍", "定位": "旧定位", "更新": "2026-12-14"},
            "账号档案",
            "账号档案。",
            [("档案", ["品牌名：阿珍", "定位：旧定位"])],
            ["2026-12-14 初始化建立。"],
        ),
    )


def draft_text(
    positioning_sentence: str = "我帮刚开始做小生意的小店主，在每天对账的场景里，用 AI 三分钟理清进货账；为什么是我：做过 300 家门店的账。",
    track_prefix: str = "优先：AI 工具提效——小店主最愿意为省时间付费。",
    research_line: str = "- 小店主使用 AI 工具的需求持续增长。来源：行业观察；日期：2026-12-15",
    with_section: str = "运营主理分析",
) -> str:
    lines = [
        "# 小店主账号定位报告",
        "",
        "## 优势分析",
        "",
        "- 做过 300 家门店的账，懂小店主每天对账的难点。",
        "- 已经持续更新 30 条口播，能稳定出镜。",
        "",
        "## 推荐赛道",
        "",
        f"- {track_prefix}",
        "- 备选：小店主记账——需求明确，内容容易上手。",
        "- 备选：咖啡入门教学——有稳定受众，适合长期做。",
        "",
        "## 赛道前景",
        "",
        research_line,
        "- 数据不足",
        "",
        "## 推荐对标产品",
        "",
        "- 小店主 AI 对账训练营：按年收费，先讲清对账流程。来源：公开售卖信息；日期：2026-12-15",
        "",
        "## 需补充能力",
        "",
        "- 补齐镜头前表达与脚本结构。",
        "",
    ]
    if with_section == "运营主理分析":
        lines += ["## 运营主理分析", "", "- 主理人亲自出镜讲案例，每周稳定更新 3 条。", ""]
    lines += [
        "## 一句话定位",
        "",
        "- 一句话定位：帮小店主用 AI 三分钟理清进货账。",
        "",
        "## 定位句",
        "",
        f"- 定位句：{positioning_sentence}",
        "- 目标人群：刚开始做小生意、每天手工对账的小店主。",
        "",
        "## 内容支柱",
        "",
        "- 晒过程：40%",
        "- 教知识：40%",
        "- 聊观点：20%",
        "",
        "## 90 天验证方案",
        "",
        "- 前 30 天发 10 条对账演示，观察收藏与私信。",
        "- 中间 30 天根据高频评论调整案例。",
        "- 最后 30 天把验证有效的选题做成系列。",
        "",
    ]
    return "\n".join(lines)


def test_定位深度模式_读本体与材料_一次只问一个_不改写已有内容(
    home: Path, caifang: Callable[..., RunResult], tmp_path: Path
) -> None:
    seed_home(home)
    material = tmp_path / "我的生意资料.md"
    material.write_text(
        "# 我的生意资料\n\n"
        "卖什么：材料里猜的新生意\n"
        "卖给谁：材料里的新客群\n"
        "口头禅：材料里的口头禅\n",
        encoding="utf-8",
    )
    shengyi_path = brain.folder(home) / "shengyi" / "main.md"
    before = shengyi_path.read_text(encoding="utf-8")

    result = caifang("--定位", "--材料", str(material))

    assert result.code == 0, result.output
    assert "定位规划" in result.output and "深度模式" in result.output, result.output
    assert "会员自己写的生意" in result.output, result.output
    assert "会员自己写的段落" in result.output, result.output
    assert "材料里的新客群" in result.output or "待确认" in result.output, result.output
    assert "一次只问" in result.output, result.output
    assert "对标账号" in result.output, result.output
    assert "--fill-gap" in result.output, result.output
    assert "数据不足" in result.output and "来源" in result.output, result.output
    assert "平台上的红线" not in result.output, "一次只摆当前要问的一个缺口，不把整张缺口表甩给会员\n" + result.output

    shengyi = shengyi_path.read_text(encoding="utf-8")
    assert "会员自己写的生意（已确认）" in shengyi
    assert "材料里猜的新生意" not in shengyi, "材料不能改写会员已经写好的内容"
    assert "会员自己写的段落，一个字也不能动。" in shengyi
    assert "会员自己写的记录。" in shengyi
    assert "材料里的新客群（待确认，来自材料）" in shengyi
    pinwei = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "语气：直接，像老朋友聊天" in pinwei
    assert "材料里的口头禅（待确认，来自材料）" in pinwei
    assert before != shengyi


def test_定位报告_生成新视觉交付物_校验十节_回写本体与账号档案并记日志(
    home: Path, caifang: Callable[..., RunResult], tmp_path: Path
) -> None:
    seed_home(home)
    draft = tmp_path / "定位主稿.md"
    draft.write_text(draft_text(), encoding="utf-8")

    result = caifang("--定位报告", str(draft))

    assert result.code == 0, result.output
    assert "定位报告" in result.output and "第 1 版" in result.output, result.output
    folder = deliverable.folder(home) / "mmb-caifang" / "001-v1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "定位报告"
    assert manifest["skill"] == "mmb-caifang"
    assert manifest["编号"] == "001" and manifest["版本"] == 1
    assert "brain/shengyi/main.md" in manifest["大脑页面"]
    assert "brain/zhanghao/main.md" in manifest["大脑页面"]
    html = (folder / "index.html").read_text(encoding="utf-8")
    assert deliverable.self_contained(html) == []
    assert_copy_clean(visible_text(html), "定位报告")
    for section in ("优势分析", "推荐赛道", "赛道前景", "推荐对标产品", "需补充能力", "运营主理分析", "一句话定位", "定位句", "内容支柱", "90 天验证方案"):
        assert section in html, section

    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "我帮刚开始做小生意的小店主" in shengyi
    assert "AI 工具提效" in shengyi
    assert "刚开始做小生意、每天手工对账的小店主" in shengyi
    assert "晒过程：40%" in shengyi and "教知识：40%" in shengyi
    assert "会员自己写的段落，一个字也不能动。" in shengyi
    assert "会员自己写的生意（已确认）" in shengyi
    account = brain.folder(home) / "zhanghao" / "main.md"
    account_text = account.read_text(encoding="utf-8")
    assert "我帮刚开始做小生意的小店主" in (brain.read_field(account, "定位") or "")
    assert "旧定位" not in (brain.read_field(account, "定位") or "")
    assert "- 定位：我帮刚开始做小生意的小店主" in account_text, "正文里的定位也要改成新值\n" + account_text
    assert "定位：旧定位" not in account_text, account_text
    head = account_text.split("\n---", 1)[0].splitlines()[1:]
    assert all(not row.strip().startswith("- ") for row in head), "frontmatter 不能被写成正文格式\n" + account_text
    assert "会员自己写的记录。" in shengyi
    assert any("定位" in entry and "AI 工具提效" in entry for entry in brain.recent_log_entries(home))


def test_定位报告_同编号版本递增_旧版不动_本体定位页可切换(
    home: Path, caifang: Callable[..., RunResult], tmp_path: Path
) -> None:
    seed_home(home)
    draft = tmp_path / "定位主稿.md"
    draft.write_text(draft_text(), encoding="utf-8")
    assert caifang("--定位报告", str(draft)).code == 0

    draft.write_text(draft_text("我帮刚开始做小生意的小店主，在每天对账的场景里，用 AI 三分钟理清进货账（第二版）；为什么是我：做过 300 家门店的账。"), encoding="utf-8")
    result = caifang("--定位报告", str(draft))

    assert result.code == 0, result.output
    assert "第 2 版" in result.output, result.output
    root = deliverable.folder(home) / "mmb-caifang"
    first = root / "001-v1" / "index.html"
    second = root / "001-v2" / "index.html"
    assert first.is_file() and second.is_file()
    assert "（第二版）" not in first.read_text(encoding="utf-8")
    assert "（第二版）" in second.read_text(encoding="utf-8")
    manifest_v2 = json.loads((root / "001-v2" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_v2["类型"] == "定位报告" and manifest_v2["版本"] == 2 and manifest_v2["编号"] == "001"
    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "（第二版）" in shengyi
    assert "会员自己写的段落，一个字也不能动。" in shengyi
    assert "第 1 版" in shengyi

    from test_creation import serve

    server = serve(home)
    try:
        status, headers, body = server.get("/about/dingwei?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        page = body.decode("utf-8")
        assert 'src="/d/mmb-caifang/001-v2/index.html"' in page
        assert 'href="/about/dingwei?v=1"' in page
        assert "第 2 版" in page and "当前" in page
        assert_copy_clean(visible_text(page), "/about/dingwei")
        assert deliverable.self_contained(page) == []

        status, _, body = server.get("/about/dingwei?v=1&embed=1")
        assert status == 200
        old = body.decode("utf-8")
        assert 'src="/d/mmb-caifang/001-v1/index.html"' in old
        assert 'href="/about/dingwei?v=2"' in old
        assert_copy_clean(visible_text(old), "/about/dingwei?v=1")

        status, _, body = server.get("/d/mmb-caifang/001-v2/index.html?embed=1")
        assert status == 200 and "定位句" in body.decode("utf-8")
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()


def test_定位报告_校验缺节与调研来源_不写任何东西(
    home: Path, caifang: Callable[..., RunResult], tmp_path: Path
) -> None:
    seed_home(home)
    before = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")

    missing = tmp_path / "缺节.md"
    missing.write_text(draft_text(with_section="无"), encoding="utf-8")
    result = caifang("--定位报告", str(missing))
    assert result.code == 1, result.output
    assert "运营主理分析" in result.output and ("缺" in result.output or "少" in result.output), result.output

    no_source = tmp_path / "无来源.md"
    no_source.write_text(draft_text(research_line="- 小店主使用 AI 工具的需求持续增长。"), encoding="utf-8")
    result = caifang("--定位报告", str(no_source))
    assert result.code == 1, result.output
    assert "赛道前景" in result.output and ("来源" in result.output or "日期" in result.output or "数据不足" in result.output), result.output

    two_tracks = tmp_path / "两条赛道.md"
    two_tracks.write_text(draft_text().replace("- 备选：咖啡入门教学——有稳定受众，适合长期做。\n", ""), encoding="utf-8")
    result = caifang("--定位报告", str(two_tracks))
    assert result.code == 1, result.output
    assert "3 条" in result.output or "三条" in result.output, result.output

    no_priority = tmp_path / "无优先.md"
    no_priority.write_text(draft_text(track_prefix="AI 工具提效——小店主最愿意为省时间付费。"), encoding="utf-8")
    result = caifang("--定位报告", str(no_priority))
    assert result.code == 1, result.output
    assert "优先" in result.output, result.output

    assert not (deliverable.folder(home) / "mmb-caifang").exists()
    assert (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8") == before


def test_定位报告校验器_数据不足可接受_解析结论字段() -> None:
    parsed = positioning.validate_draft(draft_text())
    assert parsed.track == "AI 工具提效"
    assert "我帮刚开始做小生意的小店主" in parsed.positioning
    assert parsed.audience == "刚开始做小生意、每天手工对账的小店主"
    assert parsed.one_line == "帮小店主用 AI 三分钟理清进货账"
    assert parsed.pillars == ("晒过程：40%", "教知识：40%", "聊观点：20%")


def test_采访深度模式文档_内部题库存在_无会员填表路径() -> None:
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for wanted in ("定位规划", "--定位", "--定位报告", "一次只问一个", "来源", "日期", "数据不足", "内部题库", "不"):
        assert wanted in skill, wanted
    guide = (SKILL_DIR / "references" / "positioning-guide.md").read_text(encoding="utf-8")
    assert "十节" in guide or "10 节" in guide or "定位报告" in guide
    assert "来源" in guide and "数据不足" in guide
    bank = (SKILL_DIR / "references" / "positioning-question-bank.md").read_text(encoding="utf-8")
    assert "Q20" in bank and "模块" in bank
    assert "访谈" in bank
    assert "不" in bank
    assert not (SKILL_DIR / "assets").exists()
