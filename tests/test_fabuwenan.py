"""发布文案：为成片写小红书与抖音两版文案——标题/首句、正文、标签、置顶评论候选、唯一 CTA。

只测对外行为——运行启动脚本后看到什么、大脑里的内容记录变成什么样、交付物目录里出现了什么。
一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude。启动脚本开头会顺手查一次更新，测试里先把
「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, deliverable

SCRIPT = REPO_ROOT / "skills" / "jianji" / "mmb-fabuwenan" / "scripts" / "fabuwenan.py"
SKILL = "mmb-fabuwenan"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables" / SKILL

CTA = "想学的评论区扣 1"


@pytest.fixture
def fabu(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的发布文案启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def brain_root(home: Path) -> Path:
    return home / BRAIN


def initialize(home: Path, discipline: str = "- 必须带：AI、个人IP\n- 禁止：减肥\n- 常用：开店\n") -> None:
    """造一个已经初始化过的大脑：画像、账号档案（定位、标签纪律、专名表、禁用词）与一条内容记录。"""
    root = brain_root(home)
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-12\"\n---\n\n"
        "# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天；绝对不能说「稳赚」\n\n## 时间线\n\n- 2026-12-12 首次使用，初始化完成。\n",
        encoding="utf-8",
    )
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"讲 AI 怎么帮开小店的省力气\"\n更新: \"2026-12-12\"\n---\n\n"
        "# 账号档案\n\n## 档案\n\n- 平台：抖音\n- 品牌名：阿珍\n- 定位：讲 AI 怎么帮开小店的省力气\n\n"
        "## 专名表\n\n- WorkBuddy：别写成 Workbody、Work body\n\n"
        "## 禁用词\n\n- 稳赚不赔：承诺收益，平台会限流\n\n"
        f"## 标签纪律\n\n{discipline}\n"
        "## 时间线\n\n- 2026-12-12 首次使用，初始化时建立。\n",
        encoding="utf-8",
    )
    (root / "zhuizigao").mkdir(parents=True)
    (root / "zhuizigao" / "001-v1.md").write_text(
        "---\n页面: \"逐字稿\"\n稿号: \"001\"\n版本: \"1\"\n标题: \"小老板用AI省人力\"\n阶段: \"已定稿\"\n---\n\n"
        "# 逐字稿：小老板用AI省人力\n\n最后一句是：想学的评论区扣 1。\n\n## 时间线\n\n- 2026-12-12 写好了。\n",
        encoding="utf-8",
    )
    (root / "shipin").mkdir(parents=True)
    (root / "shipin" / "001.md").write_text(
        "---\n页面: \"内容记录\"\n标题: \"小老板用AI省人力\"\n平台: \"抖音\"\n发布链接: \"\"\n日期: \"2026-12-12\"\n"
        "更新: \"2026-12-12\"\n阶段: \"剪辑\"\n关联逐字稿: \"brain/zhuizigao/001-v1.md\"\n"
        "成片: \"deliverables/mmb-jianji-koubo/001-v1/成片.mp4\"\n封面: \"（还没有）\"\n文案: \"（还没有）\"\n---\n\n"
        "# 内容记录：小老板用AI省人力\n\n一条制作中的视频，走到「剪辑」这一格。\n\n## 时间线\n\n- 2026-12-12 剪口播出审查页时建立。\n",
        encoding="utf-8",
    )


def version(platform: str, **changes: object) -> dict[str, object]:
    data: dict[str, object] = {
        "平台": platform,
        "标题": "小老板AI省人力",
        "首句": "还在手工算账？",
        "正文": f"还在手工算账？三件小事交给 AI，一天省两小时。{CTA}",
        "标签": ["AI", "个人IP", "开店", "效率"],
        "置顶评论候选": ["你店里哪件事最费时间？"],
    }
    data.update(changes)
    return data


def write_copy(folder: Path, **changes: object) -> Path:
    """写一份文案文件（agent 照 SKILL.md 的格式写的 JSON），返回它的位置。"""
    data: dict[str, object] = {
        "标题": "小老板用AI省人力",
        "CTA": CTA,
        "内容记录": "001",
        "平台版本": [version("小红书"), version("抖音")],
    }
    data.update(changes)
    path = folder / "文案.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---- 不带参数：把写文案要用的东西摆出来 ----


def test_不带参数_摆出定位标签纪律专名表与内容记录(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)

    result = fabu()

    assert result.code == 0, result.output
    assert "讲 AI 怎么帮开小店的省力气" in result.output
    assert "必须带：AI、个人IP" in result.output
    assert "禁止：减肥" in result.output
    assert "WorkBuddy" in result.output and "Workbody" in result.output
    assert "稳赚不赔" in result.output
    assert "001《小老板用AI省人力》" in result.output
    assert "想学的评论区扣 1" in result.output  # 关联逐字稿摆出来，供 agent 对 CTA


def test_大脑没初始化_如实说先去采访(home: Path, fabu: Callable[..., RunResult]) -> None:
    result = fabu()

    assert result.code == 0, result.output
    assert "大脑还没初始化" in result.output
    assert "/mmb-caifang" in result.output
    assert "Traceback" not in result.output


# ---- 核对：结构错误拦下来，内容问题给提示 ----


def test_缺了抖音那一版_说清两版都要有(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home, 平台版本=[version("小红书")])

    result = fabu("--check", str(path))

    assert result.code == 1, result.output
    assert "缺了「抖音」" in result.output
    assert "小红书与抖音两版都要有" in result.output


def test_缺了_CTA_说清唯一那一条不能少(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home, CTA="")

    result = fabu("--check", str(path))

    assert result.code == 1, result.output
    assert "缺了「CTA」" in result.output


def test_核对通过_报出每版的口径并说不保存(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home)
    before = sorted(p.name for p in (home / DELIVERABLES).glob("*")) if (home / DELIVERABLES).is_dir() else []

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "只核对、没保存" in result.output
    assert "小红书：标题 8 字" in result.output
    assert "抖音：标题 8 字" in result.output
    assert "唯一 CTA：想学的评论区扣 1" in result.output
    assert "没有查到违禁词" in result.output, result.output
    after = sorted(p.name for p in (home / DELIVERABLES).glob("*")) if (home / DELIVERABLES).is_dir() else []
    assert after == before  # 只核对不落盘


def test_标签不合账号的标签纪律_逐条提示(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(
        home,
        平台版本=[
            version("小红书", 标签=["减肥", "开店"]),  # 少了必须带、还带了禁止的
            version("抖音", 标签=["AI", "个人IP", "开店", "效率"]),
        ],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "少了必须带的标签" in result.output and "「AI」" in result.output
    assert "用了禁止的标签" in result.output and "「减肥」" in result.output
    assert "标签太少" in result.output  # 小红书只剩 2 个，低于 3


def test_标签格式不对_提示不要空格或井号(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(
        home,
        平台版本=[
            version("小红书", 标签=["AI", "个人IP", "开 店"]),
            version("抖音", 标签=["AI", "个人IP", "开店"]),
        ],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "标签格式不对" in result.output


def test_违禁词与写错的专名_逐条提示(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    body = f"稳赚不赔的小生意，用 Workbody 排班。{CTA}"
    path = write_copy(
        home,
        平台版本=[version("小红书", 正文=body), version("抖音", 正文=body)],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "违禁词提示" in result.output and "稳赚不赔" in result.output
    assert "「Workbody」应为「WorkBuddy」" in result.output


def test_字数超了_按平台提示(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    long_title = "这是一个明显超过小红书标题二十字上限的标题"
    path = write_copy(
        home,
        平台版本=[version("小红书", 标题=long_title), version("抖音")],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "小红书标题太长" in result.output


def test_正文里没有这条_CTA_提示两版要一致(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    body = "还在手工算账？三件小事交给 AI，一天省两小时。"
    path = write_copy(
        home,
        平台版本=[version("小红书", 正文=body), version("抖音", 正文=body)],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "正文里没有这条 CTA" in result.output


def test_正文里冒出第二个号召_提示只留一条_CTA(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    body = f"还在手工算账？三件小事交给 AI。记得关注我，下条讲排班。{CTA}"
    path = write_copy(
        home,
        平台版本=[version("小红书", 正文=body), version("抖音", 正文=body)],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "还有别的号召" in result.output and "关注我" in result.output


def test_指定了不存在的内容记录_说清编号是哪个(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home, 内容记录="009")

    result = fabu("--check", str(path))

    assert result.code == 1, result.output
    assert "没有编号 009 的内容记录" in result.output


# ---- 保存：文案页、内容记录、工作日志 ----


def test_保存_出两版分块的文案页_更新内容记录与工作日志(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home)

    result = fabu("--save", str(path))

    assert result.code == 0, result.output
    placed = (home / DELIVERABLES) / "001-v1"
    assert (placed / "index.html").is_file()
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "文案页"
    assert manifest["编号"] == "001" and manifest["版本"] == 1
    assert manifest["大脑页面"] == ["brain/shipin/001.md"]
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert "小红书" in html and "抖音" in html
    assert html.count("复制全文") == 2
    assert html.count("复制行动号召") == 2
    assert "复制标题" in html and "复制正文" in html and "复制标签" in html
    assert deliverable.self_contained(html) == []

    record = (brain_root(home) / "shipin" / "001.md").read_text(encoding="utf-8")
    assert "阶段: \"剪辑\"" in record  # 阶段不倒退
    assert "deliverables/mmb-fabuwenan/001-v1" in record
    assert "发布文案" in record

    log = (brain_root(home) / "log" / "2026-12.md").read_text(encoding="utf-8")
    assert "发布文案" in log and "小老板用AI省人力" in log


def test_再存一次_版本加一_旧的一版不动_内容记录只留最新(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    first = write_copy(home)
    assert fabu("--save", str(first)).code == 0

    second = write_copy(home, 平台版本=[version("小红书", 标题="小老板别再手工算账"), version("抖音")])
    result = fabu("--save", str(second))

    assert result.code == 0, result.output
    assert ((home / DELIVERABLES) / "001-v1" / "index.html").is_file()
    assert ((home / DELIVERABLES) / "001-v2" / "index.html").is_file()
    record = brain.read_field(brain_root(home) / "shipin" / "001.md", "文案") or ""
    assert record.count("mmb-fabuwenan") == 1
    assert "001-v2" in record and "001-v1" not in record


def test_内容记录里别的条目原样留着_合并不倒退(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    page = brain_root(home) / "shipin" / "001.md"
    page.write_text(
        page.read_text(encoding="utf-8").replace('文案: "（还没有）"', '文案: "notes/手工稿.md"'),
        encoding="utf-8",
    )
    path = write_copy(home)

    result = fabu("--save", str(path))

    assert result.code == 0, result.output
    record = brain.read_field(page, "文案") or ""
    assert "notes/手工稿.md" in record
    assert "deliverables/mmb-fabuwenan/001-v1" in record


def test_命令行指定内容记录_也能关联(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home, 内容记录=None)

    result = fabu("--save", str(path), "--记录", "001")

    assert result.code == 0, result.output
    record = brain.read_field(brain_root(home) / "shipin" / "001.md", "文案") or ""
    assert "mmb-fabuwenan/001-v1" in record


def test_没有对得上的内容记录_文案照存_如实说没关联(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(home, 标题="另一条没有记录的片", 内容记录=None)

    result = fabu("--save", str(path))

    assert result.code == 0, result.output
    assert "这次没有关联" in result.output
    assert ((home / DELIVERABLES) / "001-v1" / "index.html").is_file()  # 没有记录就从 001 起编号


def test_没有内容记录时_再存一次_按标题接在同一个编号下(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    first = write_copy(home, 标题="另一条没有记录的片", 内容记录=None)
    assert fabu("--save", str(first)).code == 0

    second = write_copy(home, 标题="另一条没有记录的片", 内容记录=None, 平台版本=[version("小红书", 标题="改过的标题"), version("抖音")])
    result = fabu("--save", str(second))

    assert result.code == 0, result.output
    assert ((home / DELIVERABLES) / "001-v1" / "index.html").is_file()
    assert ((home / DELIVERABLES) / "001-v2" / "index.html").is_file()  # 同一份东西，版本加一
    assert not (home / DELIVERABLES / "002-v1").exists()


def test_首句不在正文里_提示对不上(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    path = write_copy(
        home,
        平台版本=[
            version("小红书", 首句="这是另一句话", 正文=f"还在手工算账？三件小事交给 AI。{CTA}"),
            version("抖音"),
        ],
    )

    result = fabu("--check", str(path))

    assert result.code == 0, result.output
    assert "首句不在正文里" in result.output


def test_文案里的网页字符被转义(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    dirty = "<script>alert(1)</script>"
    path = write_copy(
        home,
        平台版本=[version("小红书", 标题=dirty[:20] if len(dirty) <= 20 else "标题"), version("抖音")],
    )

    result = fabu("--save", str(path))

    assert result.code == 0, result.output
    html = ((home / DELIVERABLES) / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html or "标题" in html


def test_文案文件路径带波浪号也读得到(home: Path, fabu: Callable[..., RunResult]) -> None:
    """会员把提示里的 ~/… 原样贴上来，也要找得到文件。"""
    initialize(home)
    write_copy(home)

    result = fabu("--check", "~/文案.json")

    assert result.code == 0, result.output
    assert "只核对、没保存" in result.output, result.output


def test_文案页新视觉_共享设计系统自包含_可见文字通过文案守卫(home: Path, fabu: Callable[..., RunResult]) -> None:
    initialize(home)
    result = fabu("--save", str(write_copy(home)))

    assert result.code == 0, result.output
    html = ((home / DELIVERABLES) / "001-v1" / "index.html").read_text(encoding="utf-8")
    text = visible_text(html)
    assert_copy_clean(text, "文案页")
    assert "行动号召" in text and "CTA" not in text
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "Make Money Buddy"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html
    assert html.count("复制行动号召") == 2
    assert deliverable.self_contained(html) == []
