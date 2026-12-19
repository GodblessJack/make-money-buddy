"""逐字稿：给一个选题，写出能照着念的稿。只测对外行为——运行启动脚本后看到什么、目录里出现了什么。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude、~/.codex。启动脚本开头会顺手查一次更新，
测试里先把「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求。
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text

from helpers import REPO_ROOT, RunResult, make_link, run_python
from mmb import deliverable

SCRIPT = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao" / "scripts" / "zhuizigao.py"
BRAIN = Path(".mmb") / "brain"
PAGES = BRAIN / "zhuizigao"
DELIVERABLES = Path(".mmb") / "deliverables" / "mmb-zhuizigao"


@pytest.fixture
def zhuizigao(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的逐字稿启动脚本。"""
    # 封住 git 的网络传输：万一「顺手查更新」真去问 GitHub，在出门之前就失败。
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def brain(home: Path) -> Path:
    return home / BRAIN


def initialize(home: Path, speed: str = "默认 1.1 倍速", rate: str | None = None) -> None:
    """造一个已经初始化过的大脑：画像里有口吻与禁忌，账号档案里有定位、品牌名、对标、专名表和禁用词。"""
    root = brain(home)
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-11\"\n---\n\n"
        "# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天；绝对不能说「稳赚」\n\n"
        "## 时间线\n\n- 2026-12-11 首次使用，初始化完成。\n",
        encoding="utf-8",
    )
    pace = f'语速: "{rate}"\n' if rate else ""
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"讲 AI 怎么帮开小店的省力气\"\n"
        f'对标: \"开店老王\"\n默认倍速: "{speed}"\n{pace}更新: \"2026-12-11"\n---\n\n'
        "# 账号档案\n\n## 档案\n\n- 平台：抖音\n- 品牌名：阿珍\n- 定位：讲 AI 怎么帮开小店的省力气\n- 对标：开店老王\n\n"
        "## 专名表\n\n- WorkBuddy：别写成 Workbody、Work body\n\n"
        "## 禁用词\n\n- 稳赚不赔：承诺收益，平台会限流\n\n"
        "## 时间线\n\n- 2026-12-11 首次使用，初始化时建立。\n",
        encoding="utf-8",
    )


def write_draft(folder: Path, **changes: object) -> Path:
    """写一份稿子文件（agent 照 SKILL.md 的格式写的 JSON），返回它的位置。"""
    data: dict[str, object] = {
        "选题": "用 AI 帮小店主把进货账理清楚",
        "标题": "小店主用 AI 理账",
        "正文": "## 钩子\n进货账还在手工记？\n\n## 办法\n拍一张进货单，让 AI 念给你听。",
        "标题候选": ["小店主别再手记账了", "进货账交给 AI", "一张进货单，账自己理好"],
        "标签": ["AI", "小生意", "开店"],
    }
    data.update(changes)
    path = folder / "稿子.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def page(home: Path, name: str) -> Path:
    return home / PAGES / name


def test_大脑还没初始化_如实说_请会员先运行采访_不替他写(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    result = zhuizigao()

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not brain(home).exists(), "逐字稿不替会员建大脑——初始化是采访的事"


def test_开始写稿_把大脑里跟这条稿有关的东西摆出来(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)
    (brain(home) / "duibiao").mkdir()
    (brain(home) / "duibiao" / "开店老王.md").write_text(
        "---\n页面: \"对标账号\"\n更新: \"2026-12-11\"\n---\n\n# 开店老王\n\n开头总是先报结果，再讲怎么做的。\n", encoding="utf-8"
    )

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "像跟朋友聊天" in result.output, result.output  # 画像里的口吻
    assert "讲 AI 怎么帮开小店的省力气" in result.output, result.output  # 定位
    assert "阿珍" in result.output, result.output  # 品牌名：写错它是最低级的错误
    assert "开头总是先报结果" in result.output, result.output  # 对标档案
    assert "WorkBuddy" in result.output and "Workbody" in result.output, result.output  # 专名表
    assert "稳赚不赔" in result.output, result.output  # 禁用词
    assert "每分钟 240 字" in result.output, result.output  # 账号档案没写语速：按默认的算，并且说清
    assert "1.1" in result.output, result.output  # 账号档案里的默认倍速
    assert "还没有逐字稿" in result.output, result.output
    assert "交回采访" in result.output and "/mmb-caifang" in result.output, result.output  # 选题没定时交回采访
    assert "gates.md" in result.output and "humanizer.md" in result.output, result.output  # 先读哪几份资料
    assert "--check" in result.output and "--save" in result.output, result.output  # 告诉 AI 怎么核对与保存
    assert "Traceback" not in result.output, result.output
    assert not (home / PAGES).exists(), "只是摆出来看看，不写任何东西"
    assert not deliverable.folder(home).exists()
    assert not (brain(home) / "log").exists(), "只是摆出来看看，不该记工作日志"


def test_账号档案里写了语速_按它算_不按默认值(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home, rate="300 字/分钟")

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "每分钟 300 字" in result.output, result.output
    assert "每分钟 240 字" not in result.output, result.output


def test_人设页_会员自己写过的才摆出来_模板不算(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)
    from mmb import brain as pages

    soul = brain(home) / "SOUL.md"
    soul.write_text(pages.SOUL_TEMPLATE, encoding="utf-8")  # 初始化建的模板，会员还没写过

    assert "这一页由会员自己写" not in zhuizigao().output, "还是模板，不该占篇幅"

    soul.write_text("# 我是谁\n\n我是阿珍，开了十年店。说话直，不绕弯子。\n", encoding="utf-8")

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "开了十年店" in result.output and "不绕弯子" in result.output, result.output
    assert "只读" in result.output, result.output  # 提醒 AI：人设页是会员写的，MMB 不改


def test_已经写过的逐字稿_列出来_看得出哪一稿到第几版(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)
    for name, title, stage, version in (
        ("001-v1.md", "进货账交给 AI", "草稿", "1"),
        ("001-v2.md", "进货账交给 AI", "已定稿", "2"),
        ("002-v1.md", "周日晚上怎么补货", "草稿", "1"),
    ):
        page(home, name).parent.mkdir(parents=True, exist_ok=True)
        page(home, name).write_text(
            f'---\n页面: "逐字稿"\n标题: "{title}"\n阶段: "{stage}"\n版本: "{version}"\n---\n\n# 逐字稿\n', encoding="utf-8"
        )

    result = zhuizigao()

    assert result.code == 0, result.output
    listed = result.output.split("已经写过的逐字稿")[-1]
    first = listed.split("002")[0]  # 001 那一行
    assert "001" in first and "进货账交给 AI" in first and "第 2 版" in first and "已定稿" in first, listed
    assert "第 1 版" not in first, listed  # 同一稿只列最新的一版
    assert "002" in listed and "周日晚上怎么补货" in listed and "第 1 版" in listed and "草稿" in listed, listed


def test_账号档案很长_被截短了_专名表和禁用词照样摆出来(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    """账号档案一长，整页摆出来时会被截短；可专名表和禁用词在页末，写稿时非看到不可——所以单摆。"""
    initialize(home)
    account = brain(home) / "zhanghao" / "main.md"
    filler = "".join(f"- 第{number}条：这是一条很长的经营心得，讲的是开店十年攒下来的细碎经验。\n" for number in range(40))
    account.write_text(account.read_text(encoding="utf-8").replace("## 档案\n\n", "## 档案\n\n" + filler), encoding="utf-8")

    result = zhuizigao()

    assert result.code == 0, result.output
    shown = result.output.split("账号档案（")[-1].split("时长怎么算")[0]
    assert "已截短" in shown, "档案不够长，这个测试没测到截短的情况"
    assert "WorkBuddy" not in shown, "这一段里本来摆不出来——要看下面单摆的那两张表"
    assert "专名「WorkBuddy」：别写成 Workbody、Work body" in result.output, result.output
    assert "禁用「稳赚不赔」" in result.output, result.output


def test_语速写成每秒几个字也认_该写多少字的换算对得上(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home, speed="保持原速", rate="5 字/秒")

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "每分钟 300 字" in result.output, result.output  # 5 字/秒 × 60
    assert "30 秒的成片，正文大约 150 个字" in result.output, result.output  # 30 × 5 = 150
    assert "看不懂" not in result.output and "不合理" not in result.output, result.output


def test_老大脑里留着笔误的目录名_只读的用法看得到旧稿_但不动它(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """初始化是按工单上笔误的目录名建的（zhuzigao）：不带参数运行、--check 都不改大脑，可旧稿要列得出来、编号要接着排。"""
    initialize(home)
    old = brain(home) / "zhuzigao"
    old.mkdir()
    (old / "001-v1.md").write_text('---\n页面: "逐字稿"\n标题: "进货账交给 AI"\n阶段: "草稿"\n---\n\n# 逐字稿\n', encoding="utf-8")

    shown = zhuizigao()
    checked = zhuizigao("--check", str(write_draft(tmp_path)))

    assert shown.code == 0 and checked.code == 0, shown.output + checked.output
    assert "001《进货账交给 AI》" in shown.output, shown.output  # 旧稿看得到
    assert "保存出来会是 002 的第 1 版" in checked.output, checked.output  # 编号接着旧稿往下排
    assert old.is_dir() and not (brain(home) / "zhuizigao").exists(), "只读的用法，却动了大脑"


def test_保存时_把笔误的目录名改过来_里面的页面跟着走(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    old = brain(home) / "zhuzigao"
    old.mkdir()
    (old / "001-v1.md").write_text('---\n页面: "逐字稿"\n标题: "进货账交给 AI"\n阶段: "草稿"\n---\n\n# 逐字稿\n', encoding="utf-8")

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 0, result.output
    assert not old.exists() and page(home, "001-v1.md").is_file(), "保存时没把笔误的目录改过来"
    assert page(home, "002-v1.md").is_file() and "002-v2" not in result.output, result.output


def test_定稿时_也把笔误的目录名改过来(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)
    old = brain(home) / "zhuzigao"
    old.mkdir()
    (old / "001-v1.md").write_text(
        '---\n页面: "逐字稿"\n标题: "进货账交给 AI"\n阶段: "草稿"\n---\n\n# 逐字稿\n\n第 1 版 · 草稿 ·\n', encoding="utf-8"
    )

    result = zhuizigao("--approve", "001")

    assert result.code == 0 and "已定稿" in result.output, result.output
    assert not old.exists() and frontmatter_of(page(home, "001-v1.md"))["阶段"] == "已定稿"


# ---- 只核对不保存：预计总时长 ----


def test_只核对不保存_按口播字数和语速算预计总时长_公式摆在输出里(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 正文="字" * 240)  # 240 个口播字

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    assert "只核对" in result.output and "没保存" in result.output, result.output
    assert "240" in result.output and "每分钟 240 字" in result.output, result.output  # 账号档案没写语速：默认值
    assert "原速" in result.output and "1 分钟" in result.output, result.output  # 240 ÷（240 ÷ 60）= 60 秒
    assert "成片" in result.output and "55 秒" in result.output, result.output  # 60 ÷ 1.1 倍速
    assert "Traceback" not in result.output, result.output
    assert not (home / PAGES).exists(), "只核对，却写了大脑"
    assert not deliverable.folder(home).exists(), "只核对，却写了交付物"
    assert not (brain(home) / "log").exists(), "只核对，却记了工作日志"


def test_账号档案里写了语速和原速_按它们算(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home, speed="保持原速", rate="300 字/分钟")
    draft = write_draft(tmp_path, 正文="字" * 240)

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    assert "每分钟 300 字" in result.output, result.output
    assert "48 秒" in result.output, result.output  # 240 ÷（300 ÷ 60）= 48 秒；原速，成片一样长


def test_不到一秒的稿子_直说不到_不叠一个约(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 正文="## 钩子\n改短了。")  # 才 3 个口播字：原速、成片都不到 1 秒

    result = zhuizigao("--save", str(draft))

    assert result.code == 0, result.output
    assert "钩子 3 字，不到 1 秒" in result.output and "约 不到" not in result.output, result.output
    assert "一共不到 1 秒" in result.output, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "原速不到 1 秒；成片不到 1 秒" in html and "约 不到" not in html, html
    stored = page(home, "001-v1.md").read_text(encoding="utf-8")
    assert "约 不到" not in stored and "原速不到 1 秒，成片不到 1 秒" in stored, stored


@pytest.mark.parametrize(
    ("rate", "speed", "said"),
    [
        ("很快", "默认 1.1 倍速", "「语速」看不懂"),
        ("9999 字/分钟", "默认 1.1 倍速", "「语速」不合理"),
        (None, "-1", "「默认倍速」不合理"),  # 负数不能只读出个 1 就当 1 倍速
        (None, "0.4 倍速", "「默认倍速」不合理"),
    ],
)
def test_账号档案里的语速和倍速写得不对_说清是看不懂还是不合理_都退回默认值(
    home: Path, zhuizigao: Callable[..., RunResult], rate: str | None, speed: str, said: str
) -> None:
    initialize(home, speed=speed, rate=rate)

    result = zhuizigao()

    assert result.code == 0, result.output
    assert said in result.output, result.output
    assert "每分钟 240 字" in result.output, result.output  # 语速退回默认值
    if rate is None:
        assert "按原速算" in result.output and "成片 1 倍速" in result.output, result.output


def test_分了小节的稿_每一节各算各的_小节名不算字(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path)  # 钩子 8 个字，办法 12 个字

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    timing = result.output.split("预计总时长")[-1]
    assert "20" in timing, timing  # 一共 20 个口播字
    assert "钩子" in timing and "8 字" in timing, timing
    assert "办法" in timing and "12 字" in timing, timing


def test_英文词算一个字_数字一个算一个(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 正文="用 WorkBuddy 记账，2026 年省心。")  # 用 记 账 年 省 心 = 6 个汉字，WorkBuddy 1 个，2026 算 4 个

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    timing = result.output.split("预计总时长")[-1]
    assert "11" in timing, timing  # 6 + 1 + 4 = 11 个口播字


def test_会员要目标时长_稿子长了短了都说一声(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    (tmp_path / "短").mkdir()
    (tmp_path / "长").mkdir()
    short = zhuizigao("--check", str(write_draft(tmp_path / "短", 目标时长=60)))  # 才 20 个字
    long = zhuizigao("--check", str(write_draft(tmp_path / "长", 目标时长=30, 正文="字" * 240)))  # 成片 55 秒

    assert short.code == 0 and long.code == 0, short.output + long.output
    assert "比目标短" in short.output and "60 秒" in short.output, short.output
    assert short.output.count("264") or "大约" in short.output, short.output  # 告诉 AI 该写多少字
    assert "比目标长" in long.output and "30 秒" in long.output, long.output


def test_稿子长短正合适_不多说(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 目标时长=60, 正文="字" * 264)  # 成片 60 秒上下

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    assert "比目标" not in result.output, result.output


# ---- 核对：违禁词、专名与几道能机械查的闸门 ----


def hints_of(result: RunResult, heading: str) -> str:
    """核对输出里某一节提示的话（从这一节的标题到下一节的标题）。"""
    assert result.code == 0, result.output
    assert heading in result.output, result.output
    return result.output.split(heading)[-1].split("\n\n")[0]


def test_违禁词提示_通用风险词表和会员自己的禁用词都查_例外的说法不报(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    body = "## 钩子\n这是全抖音最好的记账办法，最好先把进货单留好。\n\n## 办法\n跟着做，稳赚不赔。"

    result = zhuizigao("--check", str(write_draft(tmp_path, 正文=body)))

    said = hints_of(result, "违禁词提示")
    assert "「最好」" in said and "「钩子」那一节" in said, said  # 通用风险词表里的极限词，说清在哪一节
    assert "出现 1 次" in said, said  # 「最好先……」写在表的「除外」里，只报另一处
    assert "「稳赚不赔」" in said and "「办法」那一节" in said and "禁用词" in said, said  # 会员自己在账号档案里禁的
    assert "最好先" not in said, said  # 表里写着「除外」的说法不报
    assert "不是平台审核结论" in said, said  # 说清这只是提示


def test_违禁词出现好几次_报次数(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    body = "## 办法\n跟着做，稳赚不赔。\n\n真的稳赚不赔。\n\n总之稳赚不赔。"

    said = hints_of(zhuizigao("--check", str(write_draft(tmp_path, 正文=body))), "违禁词提示")

    assert "出现 3 次" in said, said


def test_专名写错了_指出正确写法(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    body = "## 钩子\n用 Workbody 记账。\n\n## 办法\n打开 Work body，拍一张照。"

    said = hints_of(zhuizigao("--check", str(write_draft(tmp_path, 正文=body))), "专名提示")

    assert "「Workbody」应为「WorkBuddy」" in said and "「Work body」应为「WorkBuddy」" in said, said
    assert "专名表" in said, said


@pytest.mark.parametrize(
    ("body", "code", "offending"),
    [
        ("说实话，这招很管用。", "G5", "说实话"),
        ("这不是技巧，而是习惯。", "G5", "不是"),
        ("你还在为每个月的进货账发愁吗，其实只要用对工具，" + "账就能理得清清楚楚明明白白" * 2, "G4", "开头"),
        ("你省下的是时间、金钱、人力。", "G11", "时间、金钱、人力"),
        ("详情看 https://example.com/jizhang", "G13", "https://example.com/jizhang"),
        ("拍一张照（笑）就行了。", "G14", "（笑）"),
        ("账——自己就理好了。", "G25", "——"),
        ("记账省心😀。", "G25", "😀"),
        ("其实很简单。其实很快。其实不贵。其实谁都会。其实就一步。", "23", "其实"),
    ],
)
def test_几道能机械查的闸门_查出来就说清是哪一道_原文在哪(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path, body: str, code: str, offending: str
) -> None:
    initialize(home)

    said = hints_of(zhuizigao("--check", str(write_draft(tmp_path, 正文=body))), "闸门的机械提示")

    assert code in said, said
    assert offending in said, said
    assert "其余的要你照参考资料逐道过" in said or "脚本只查得了" in said, said  # 说清它查不了全部


def test_开头太长_说清第一句在哪一节(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    body = "## 钩子\n\n## 正片\n" + "字" * 45 + "。"  # 钩子那一节是空的，第一句在「正片」

    said = hints_of(zhuizigao("--check", str(write_draft(tmp_path, 正文=body))), "闸门的机械提示")

    assert "G4" in said and "「正片」那一节" in said, said
    assert "「钩子」那一节" not in said, said


def test_推荐标题和推荐标签里的违禁词与写错的专名也查_说清是第几个(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """极限词最爱出现在标题里；只查正文等于没查。"""
    initialize(home)
    draft = write_draft(
        tmp_path,
        正文="## 钩子\n进货账还在手工记？",
        标题候选=["全抖音最好的记账办法", "进货账交给 Workbody", "进货账交给 AI"],
        标签=["AI", "稳赚不赔", "开店"],
    )

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    said = hints_of(result, "违禁词提示")
    assert "「最好」在推荐标题第 1 个" in said and "「稳赚不赔」在推荐标签第 2 个" in said, said
    names = hints_of(result, "专名提示")
    assert "「Workbody」应为「WorkBuddy」" in names and "推荐标题第 2 个" in names, names


def test_账号档案的专名表和禁用词_半角冒号_不带冒号_名字里自己带着冒号_都读得对(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """agent 替会员往账号档案里记东西时，全角、半角、不带冒号都可能写出来；名字自己带着冒号的（9:30、7:11）也不能读错。"""
    initialize(home)
    account = brain(home) / "zhanghao" / "main.md"
    account.write_text(
        "---\n页面: \"账号档案\"\n更新: \"2026-12-11\"\n---\n\n# 账号档案\n\n## 专名表\n\n"
        "- WorkBuddy: 别写成 Workbody、Work body\n"  # 半角冒号
        "- 阿珍小店 别写成 阿真小店\n"  # 不带冒号
        "- 阿珍小店（营业 9:30-21:00）：别写成 阿珍小店\n"  # 全角冒号；括号里还有一个半角的
        "- 7:11 便利店：别写成 7-11便利店\n"  # 名字自己带着冒号
        "\n## 禁用词\n\n- 稳赚不赔: 承诺收益\n- 包过\n- 私下转账（加微信 9:30 后）：导流\n\n## 时间线\n\n- 2026-12-11 建档。\n",
        encoding="utf-8",
    )
    body = (
        "## 钩子\n用 Workbody 记账，去阿真小店、阿珍小店、7-11便利店，都说包过。\n\n"
        "## 办法\n跟着做，稳赚不赔，私下转账（加微信 9:30 后）。"
    )

    shown = zhuizigao()
    result = zhuizigao("--check", str(write_draft(tmp_path, 正文=body)))

    assert shown.code == 0 and result.code == 0, shown.output + result.output
    assert "专名「WorkBuddy」：别写成 Workbody、Work body" in shown.output, shown.output
    assert "专名「7:11 便利店」：别写成 7-11便利店" in shown.output, shown.output
    assert "禁用「稳赚不赔」：承诺收益" in shown.output and "禁用「私下转账」" in shown.output, shown.output
    said = hints_of(result, "违禁词提示")
    for word in ("「稳赚不赔」", "「包过」", "「私下转账」"):
        assert word in said, said
    names = hints_of(result, "专名提示")
    for wanted in ("「Workbody」应为「WorkBuddy」", "「阿真小店」应为「阿珍小店」", "「7-11便利店」应为「7:11 便利店」"):
        assert wanted in names, names


def test_只有表里写着除外的说法_不报(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--check", str(write_draft(tmp_path, 正文="## 钩子\n最好先把进货单留好，这本书很治愈。")))

    assert result.code == 0 and "没有查到违禁词" in result.output, result.output


def test_干干净净的稿子_如实说没查到_但不说没问题(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)

    result = zhuizigao("--check", str(write_draft(tmp_path)))

    assert "没有查到违禁词、专名和机械问题" in result.output, result.output
    assert "要你照参考资料逐道过" in result.output, result.output  # 机械检查过了不等于稿子没问题


def test_自己记下的自查_摆在核对里_提醒没过的要记(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    clean = zhuizigao("--check", str(write_draft(tmp_path)))
    assert "没过闸门" in clean.output, clean.output  # 一项自查都没记：提醒他记

    reviewed = tmp_path / "有自查"
    reviewed.mkdir()
    draft = write_draft(reviewed, 自查=[{"编号": "G21", "结论": "证据不够", "说明": "大脑里还没有对标视频的数据"}])

    result = zhuizigao("--check", str(draft))

    said = hints_of(result, "写稿自查")
    assert "G21" in said and "证据不够" in said and "对标视频的数据" in said, said
    assert "一项都没记" not in result.output, result.output


def test_稿子文件里的小毛病_说一声(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    draft = write_draft(
        tmp_path,
        大纲=[
            {"部分": "钩子", "要点": "先报结果"},
            {"部分": "收尾", "要点": "一句行动号召"},
            {"部分": "结尾", "要点": "写错了名字"},
        ],
        正文="## 钩子\n进货账还在手工记？\n\n## 收尾",
        标题候選=["写错了项的名字"],
    )

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    said = hints_of(result, "稿子里的小毛病")
    assert "结尾" in said and "在正文里找不到同名的小节" in said, said  # 大纲里说有「结尾」，正文里没有这个小节
    assert "小节「收尾」是空的" in said, said  # 正文里有这个小节，可里面没有要念的话
    assert "标题候選" in said and "没有用上" in said, said  # 写错了项的名字


def test_标题候选和标签给多了_只留前几个_并且说一声(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 标题候选=[f"候选{number}" for number in range(12)], 标签=[f"标签{number}" for number in range(23)])

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    said = hints_of(result, "稿子里的小毛病")
    assert "推荐标题给了 12 个，只采用前 10 个" in said and "推荐标签给了 23 个，只采用前 20 个" in said, said


@pytest.mark.parametrize(
    "ref",
    ["C:\\Users\\阿珍\\选题.md", "/Users/azhen/xuanti/a.md", "xuanti/../USER.md"],
)
def test_关联选题写得不像大脑里的页面路径_提醒一声(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path, ref: str
) -> None:
    initialize(home)
    (tmp_path / "甲").mkdir()
    (tmp_path / "乙").mkdir()

    odd = zhuizigao("--check", str(write_draft(tmp_path / "甲", 关联选题=ref)))
    fine = zhuizigao("--check", str(write_draft(tmp_path / "乙", 关联选题="xuanti/2026-12-11-进货账.md")))

    assert odd.code == 0 and fine.code == 0, odd.output + fine.output
    said = hints_of(odd, "稿子里的小毛病")
    assert "关联选题" in said and "相对 ~/.mmb/brain/" in said, said
    assert "关联选题" not in hints_of(fine, "稿子里的小毛病"), fine.output


def test_大脑里有选题页面_这一稿却没关联_提醒一声(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    topics = brain(home) / "xuanti"
    topics.mkdir()
    (topics / "2026-12-11-进货账.md").write_text('---\n页面: "选题"\n---\n\n# 进货账\n', encoding="utf-8")
    (tmp_path / "甲").mkdir()

    loose = zhuizigao("--check", str(write_draft(tmp_path)))
    linked = zhuizigao("--check", str(write_draft(tmp_path / "甲", 关联选题="xuanti/2026-12-11-进货账.md")))

    assert loose.code == 0 and linked.code == 0, loose.output + linked.output
    assert "关联选题没写" in hints_of(loose, "稿子里的小毛病"), loose.output
    assert "关联选题" not in hints_of(linked, "稿子里的小毛病"), linked.output


# ---- 稿子文件写坏了 ----


def test_稿子文件读不出来_说清怎么办_不甩_traceback(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    missing = zhuizigao("--check", str(tmp_path / "没有这个文件.json"))
    assert missing.code == 1 and "找不到稿子文件" in missing.output, missing.output

    broken = tmp_path / "坏.json"
    broken.write_text("{这不是 JSON\n", encoding="utf-8")
    result = zhuizigao("--save", str(broken))
    assert result.code == 1 and "不是合法的 JSON" in result.output, result.output

    wrongly_coded = tmp_path / "编码.json"
    wrongly_coded.write_bytes('{"选题": "开店"}'.encode("gbk"))
    result = zhuizigao("--check", str(wrongly_coded))
    assert result.code == 1 and "UTF-8" in result.output, result.output

    for said in (missing.output, result.output):
        assert "Traceback" not in said, said
    assert not (home / PAGES).exists() and not deliverable.folder(home).exists()


def test_稿子文件开头带_BOM_照样读得出来(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """Windows 上的记事本、PowerShell 存 UTF-8 时常在文件开头带一个 BOM；稿子本身没写错。"""
    initialize(home)
    draft = write_draft(tmp_path)
    draft.write_bytes(b"\xef\xbb\xbf" + draft.read_bytes())

    result = zhuizigao("--check", str(draft))

    assert result.code == 0 and "只核对" in result.output, result.output


def test_正文写成了数组_是空的_干脆没写_说清到底哪里不对(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    for name in ("甲", "乙"):
        (tmp_path / name).mkdir()

    listed = zhuizigao("--check", str(write_draft(tmp_path / "甲", 正文=[{"小节": "钩子", "文字": "你好"}])))
    empty = zhuizigao("--check", str(write_draft(tmp_path / "乙", 正文=" \n")))
    absent = zhuizigao("--check", str(write_draft(tmp_path, 正文=None)))

    assert listed.code == 1 and "「正文」应该是一段文字" in listed.output, listed.output  # 不是「缺了」：写了，写成了别的样子
    assert empty.code == 1 and "「正文」是空的" in empty.output, empty.output
    assert absent.code == 1 and "缺了「正文」" in absent.output, absent.output


def test_稿号写成数字也认(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0

    result = zhuizigao("--save", str(write_draft(tmp_path, 稿号=1, 正文="## 钩子\n改短了。")))  # agent 写成了数字 1，不是 "001"

    assert result.code == 0, result.output
    assert "第 2 版" in result.output and page(home, "001-v2.md").is_file(), result.output


@pytest.mark.parametrize(
    ("changes", "complaint"),
    [
        ({"选题": "  "}, "选题"),
        ({"正文": "　\n"}, "正文"),
        ({"标题候选": []}, "标题候选"),
        ({"标签": "AI 小生意"}, "标签"),
        ({"目标时长": "六十"}, "目标时长"),
        ({"目标时长": 4000}, "离谱"),
        ({"目标时长": 0}, "离谱"),
        ({"稿号": "第一稿"}, "稿号"),
        ({"大纲": [{"要点": "没写这一节叫什么"}]}, "大纲"),
        ({"自查": [{"编号": "G1", "结论": "通过", "说明": "过了的不用列"}]}, "自查"),
    ],
)
def test_稿子文件里缺了什么写错了什么_说清是哪一项_什么都不写(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path, changes: dict[str, object], complaint: str
) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path, **changes)))

    assert result.code == 1, result.output
    assert complaint in result.output and "Traceback" not in result.output, result.output
    assert not (home / PAGES).exists() and not deliverable.folder(home).exists(), "稿子文件不合格，却写了东西"


def test_要改的稿号_大脑里没有_如实说(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path, 稿号="007")))

    assert result.code == 1 and "没有稿号 007 的逐字稿" in result.output, result.output
    assert not (home / PAGES).exists()


# ---- 保存：写进大脑、生成交付物、留工作日志 ----


def today() -> str:
    from datetime import datetime

    return datetime.now().strftime("%Y-%m-%d")


def frontmatter_of(path: Path) -> dict[str, object]:
    """读一页大脑页面的 frontmatter（跟宿主一样用真正的 YAML 解析器读）。"""
    import yaml

    lines = path.read_text(encoding="utf-8").splitlines()
    closing = lines.index("---", 1)
    data = yaml.safe_load("\n".join(lines[1:closing]))
    assert isinstance(data, dict)
    return data


def test_保存第一稿_写进大脑_带版本与关联选题_留一条工作日志(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(
        tmp_path,
        关联选题="xuanti/2026-12-11-进货账.md",
        备注="先按 60 秒写的",
        大纲=[{"部分": "钩子", "要点": "先戳痛处：账还在手工记"}],
        自查=[{"编号": "G21", "结论": "证据不够", "说明": "大脑里还没有对标视频的数据"}],
    )

    result = zhuizigao("--save", str(draft))

    assert result.code == 0, result.output
    assert "已保存" in result.output and "第 1 版" in result.output, result.output
    assert "zhuizigao/001-v1.md" in result.output, result.output  # 说清写到了哪里
    assert "index.html" in result.output and "--approve 001" in result.output, result.output

    saved = page(home, "001-v1.md")
    assert saved.is_file(), "大脑里没有这一稿"
    fields = frontmatter_of(saved)
    assert fields["页面"] == "逐字稿" and fields["稿号"] == "001" and fields["版本"] == "1", fields
    assert fields["标题"] == "小店主用 AI 理账" and fields["选题"] == "用 AI 帮小店主把进货账理清楚", fields
    assert fields["关联选题"] == "xuanti/2026-12-11-进货账.md", fields  # 带着关联选题
    assert fields["阶段"] == "草稿" and fields["日期"] == today() and fields["字数"] == "20", fields
    assert fields["预计时长"], fields
    text = saved.read_text(encoding="utf-8")
    assert "## 结构大纲" in text and "先戳痛处" in text, text  # 结构大纲
    assert "## 正文" in text and "### 钩子" in text and "进货账还在手工记？" in text, text  # 逐字稿正文
    assert "小店主别再手记账了" and "一张进货单，账自己理好" in text, text  # 推荐标题
    assert "小生意" in text and "开店" in text, text  # 推荐标签
    assert "证据不够" in text and "对标视频的数据" in text, text  # 写稿自查
    timeline = text.split("## 时间线")[-1]
    assert "逐字稿" in timeline and "第 1 版" in timeline, text  # 只追加的时间线里留了一条

    log = brain(home) / "log" / f"{today()[:7]}.md"
    said = log.read_text(encoding="utf-8")
    assert "逐字稿" in said.split("## 时间线")[-1] and "小店主用 AI 理账" in said, said  # 做完一趟完整的工序，工作日志留一条


def test_保存时生成的页面_自包含_会员要的六样都在(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    body = "## 钩子\n说实话，进货账还在手工记？\n\n## 办法\n拍一张进货单，Workbody 念给你听，稳赚不赔。"

    result = zhuizigao("--save", str(write_draft(tmp_path, 正文=body, 目标时长=60)))

    assert result.code == 0, result.output
    placed = home / DELIVERABLES / "001-v1"
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        "标题": "小店主用 AI 理账",
        "类型": "逐字稿",
        "日期": today(),
        "入口文件": "index.html",
        "skill": "mmb-zhuizigao",
        "版本": 1,
        "编号": "001",
        "大脑页面": ["brain/zhuizigao/001-v1.md"],
        "本地接口": [],
        "项目": "p001",
    }, manifest
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert deliverable.self_contained(html) == []
    assert "草稿" not in html, html  # 页面不记阶段：定稿是大脑里的事，这一页写成什么样就一直是什么样
    for wanted in (  # 会员要的六样：结构大纲、预计总时长、逐字稿、违禁词提示、推荐标题、推荐标签
        "结构大纲",
        "预计总时长",
        "进货账还在手工记？",
        "违禁词提示",
        "小店主别再手记账了",
        "小生意",
        "稳赚不赔",  # 提示里点出了命中的词
        "第 1 版",
    ):
        assert wanted in html, wanted


def test_逐字稿页新视觉_共享设计系统自包含_可见文字通过文案守卫(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert_copy_clean(visible_text(html), "逐字稿")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "复制修改后的稿子", "复制全文"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html
    assert deliverable.self_contained(html) == []


def test_页面里的字都转义_稿子里藏着的网页代码不会被执行(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path, 正文='## 钩子\n<script>alert("x")</script> & <b>别加粗</b>', 标题="a<b>c")))

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert '<script>alert("x")</script>' not in html and "&lt;script&gt;" in html, "稿子里的尖括号原样进了页面"
    assert "a<b>c" not in html and "a&lt;b&gt;c" in html, html
    assert deliverable.self_contained(html, local_apis=["/api/zhuizigao/save"]) == []


def test_页面上能直接改稿_改完导出一段能粘回对话的稿子文件(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """在线编辑的闭环：页面不存任何东西——改完导出一份稿子文件（JSON），粘回对话，由 AI 存成下一版。"""
    initialize(home)

    result = zhuizigao(
        "--save",
        str(
            write_draft(
                tmp_path,
                关联选题="xuanti/2026-12-11-进货账.md",
                目标时长=60,
                备注="先按 60 秒写的",
                大纲=[{"部分": "钩子", "要点": "先戳痛处"}, {"部分": "办法", "要点": "拍一张进货单"}],
            )
        ),
    )

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert 'data-serial="001"' in html, html  # 导出时稿号带上：存出来是这一稿的下一版
    assert 'data-topic="用 AI 帮小店主把进货账理清楚"' in html, html
    assert 'data-title="小店主用 AI 理账"' in html, html
    assert 'data-topic-ref="xuanti/2026-12-11-进货账.md"' in html, html
    assert 'data-target="60"' in html, html
    assert 'data-note="先按 60 秒写的"' in html, html  # 备注跟着走：下一版不把它弄丢
    assert "data-outline=" in html and "&quot;先戳痛处&quot;" in html, html  # 大纲也跟着走（JSON 放在属性里）
    assert html.count('<button type="button" data-edit>改这一节</button>') == 2, html  # 两节各一个在线编辑的入口
    assert 'data-raw="进货账还在手工记？"' in html, html  # 每一节带着自己的原文，改的时候从这里来
    assert 'data-raw="拍一张进货单，让 AI 念给你听。"' in html, html
    assert "复制修改后的稿子" in html, html  # 导出按钮：把现在各节的文字拼成一份稿子文件
    assert "--check" in html and "--save" in html, html  # 导出的话里带着怎么存成下一版
    assert "自查别照抄上一版的" in html, html  # 导出的话里说清：自查要重新过、重新记
    assert "XMLHttpRequest" not in html and "fetch(" not in html, html
    assert "/api/zhuizigao/save" not in html
    assert deliverable.self_contained(html) == []


def test_正文里写了网址_页面照样存得上_照样自包含(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """稿子里带着网址（脚本会提示、但不拦着存）：页面里不许因此写进一个外部地址。"""
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path, 正文="## 钩子\n去 https://example.com 看看。")))

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "https://example.com" in html  # 稿子的内容原样在
    assert deliverable.self_contained(html, local_apis=["/api/zhuizigao/save"]) == []


def test_页面带着原文的那几处属性_转义一样不含糊(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path, 正文='## 钩子\n他说"你好" <tag> & 一切')))

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert 'data-raw="他说&quot;你好&quot; &lt;tag&gt; &amp; 一切"' in html, html
    assert deliverable.self_contained(html, local_apis=["/api/zhuizigao/save"]) == []


def test_改稿_写成下一版_旧的一版原样不动(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    before = page(home, "001-v1.md").read_text(encoding="utf-8")

    result = zhuizigao("--save", str(write_draft(tmp_path, 稿号="001", 正文="## 钩子\n改短了。")))

    assert result.code == 0, result.output
    assert "第 2 版" in result.output and "zhuizigao/001-v2.md" in result.output, result.output
    assert page(home, "001-v1.md").read_text(encoding="utf-8") == before  # 旧的一版一个字没动
    assert "改短了" in page(home, "001-v2.md").read_text(encoding="utf-8")
    assert frontmatter_of(page(home, "001-v2.md"))["版本"] == "2"
    assert (home / DELIVERABLES / "001-v2" / "index.html").is_file()  # 每一版有自己的一页
    assert (home / DELIVERABLES / "001-v1" / "index.html").is_file()  # 旧的页面也还在：这就是历史


def test_新写的稿_接着编号往下排(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    first = zhuizigao("--save", str(write_draft(tmp_path)))
    second = zhuizigao("--save", str(write_draft(tmp_path)))

    assert first.code == 0 and second.code == 0, first.output + second.output
    assert page(home, "001-v1.md").is_file() and page(home, "002-v1.md").is_file()


def test_工作日志记不上_不挡住保存_如实说一声(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (brain(home) / "log" / f"{today()[:7]}.md").mkdir(parents=True)  # 这一页的位置被占成了目录：写不进去

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 0, result.output
    assert "工作日志没记上" in result.output and "Traceback" not in result.output, result.output
    assert page(home, "001-v1.md").is_file(), "日志记不上，稿子却该照常存好"


def test_给工作台看的页面没生成出来_这一版就不算存过_重跑还是这一版(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """大脑页面写好了、交付物没写成：不能留下一版只有页面、没有网页的稿子（重跑会变成凭空多一版）。"""
    initialize(home)
    block = home / ".mmb" / "deliverables" / "mmb-zhuizigao"
    block.parent.mkdir()
    block.write_text("占着位置的文件", encoding="utf-8")

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 1 and "没生成出来" in result.output and "Traceback" not in result.output, result.output
    assert not page(home, "001-v1.md").exists(), "交付物没写成，大脑里却留下了这一版"
    assert not (brain(home) / "log").exists(), "这一版没存成，工作日志不该记"

    block.unlink()  # 障碍排除，再存一次
    again = zhuizigao("--save", str(write_draft(tmp_path)))

    assert again.code == 0, again.output
    assert "第 1 版" in again.output, again.output  # 还是 001 的第 1 版，不是第 2 版
    assert page(home, "001-v1.md").is_file() and (home / DELIVERABLES / "001-v1" / "index.html").is_file()


def test_大脑里写不进这一版_如实说_交付物和工作日志都不写(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (brain(home) / "zhuizigao").write_text("占着位置的文件", encoding="utf-8")  # 逐字稿目录的位置被占成了文件

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 1 and "写不进" in result.output and "Traceback" not in result.output, result.output
    assert not deliverable.folder(home).exists() and not (brain(home) / "log").exists()


def test_刚写的页面收不回来时_如实说_话不自相矛盾(
    home: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """磁盘出了毛病、刚写的页面删不掉：这种情形在测试里造不出来，只能在函数里把「收回」这一步换成失败的。"""
    from mmb import zhuizigao as module

    initialize(home)
    block = home / ".mmb" / "deliverables" / "mmb-zhuizigao"
    block.parent.mkdir()
    block.write_text("占着位置的文件", encoding="utf-8")
    monkeypatch.setattr(module, "take_back", lambda path: False)
    skill = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao"

    with pytest.raises(module.ScriptError) as caught:
        module.save(home, skill, module.read_draft(str(write_draft(tmp_path))))

    said = str(caught.value)
    assert "没生成出来" in said and "没收回来" in said, said
    assert "就当没存过" not in said and "还是 001 的第 1 版" not in said, "收不回来，就别再说「当没存过」「还是这一版」"


# ---- 定稿 ----


def test_会员认可了_最新的一版标成已定稿_旧的不动_再标一次如实说(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    zhuizigao("--save", str(write_draft(tmp_path)))
    zhuizigao("--save", str(write_draft(tmp_path, 稿号="001")))
    before = page(home, "001-v1.md").read_text(encoding="utf-8")

    result = zhuizigao("--approve", "001")

    assert result.code == 0, result.output
    assert "已定稿" in result.output and "第 2 版" in result.output and "Traceback" not in result.output, result.output
    assert frontmatter_of(page(home, "001-v2.md"))["阶段"] == "已定稿"
    body = page(home, "001-v2.md").read_text(encoding="utf-8")
    assert "第 2 版 · 已定稿" in body.split("## 时间线")[0], body  # 正文里的说法跟着改成当前的结论
    assert "会员认可" in body.split("## 时间线")[-1]
    assert page(home, "001-v1.md").read_text(encoding="utf-8") == before  # 旧的那版还是草稿，一个字没动
    said = (brain(home) / "log" / f"{today()[:7]}.md").read_text(encoding="utf-8")
    assert "定稿" in said.split("## 时间线")[-1], said

    again = zhuizigao("--approve", "001")

    assert again.code == 0 and "已经是定稿" in again.output, again.output


def test_要定稿的稿号_大脑里没有_如实说(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)

    result = zhuizigao("--approve", "003")

    assert result.code == 1 and "没有稿号 003 的逐字稿" in result.output and "Traceback" not in result.output, result.output


def test_稿号不是数字_说清该怎么写(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    initialize(home)

    result = zhuizigao("--approve", "第一稿")

    assert result.code == 1 and "稿号应该是数字" in result.output and "Traceback" not in result.output, result.output


def test_页面被手改坏了_没有开头的字段区_定不了稿_如实说_这一页不动(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    broken = page(home, "001-v1.md")
    broken.write_text("# 小店主用 AI 理账\n\n会员自己改过的一页，没有字段区。\n", encoding="utf-8")
    before = broken.read_text(encoding="utf-8")

    result = zhuizigao("--approve", "001")

    assert result.code == 1 and "字段区" in result.output and "Traceback" not in result.output, result.output
    assert broken.read_text(encoding="utf-8") == before  # 不替会员修页面，也不假装标上了


def test_这一稿已经走到别的阶段_不往回标成定稿(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """后面的 skill 会把阶段往前推（ADR-0006）；已经往前走了的，定稿这一步不许把它改回去。"""
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    moved = page(home, "001-v1.md")
    moved.write_text(moved.read_text(encoding="utf-8").replace('阶段: "草稿"', '阶段: "已录制"'), encoding="utf-8")
    before = moved.read_text(encoding="utf-8")

    result = zhuizigao("--approve", "001")

    assert result.code == 1 and "已录制" in result.output and "不是草稿" in result.output, result.output
    assert moved.read_text(encoding="utf-8") == before


def test_定稿之后_问问读得到这一稿的阶段(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """逐字稿定稿时把阶段回写大脑（ADR-0006）：同一个大脑里，问问要能照实摆出来。"""
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    assert zhuizigao("--approve", "001").code == 0

    result = run_python(REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "scripts" / "wenwen.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "zhuizigao/001-v1.md" in result.output and "已定稿" in result.output, result.output


def test_页面不是_UTF_8_编码_定不了稿_如实说_这一页不动(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    target = page(home, "001-v1.md")
    target.write_bytes("这一页被会员用别的编码存过。\n".encode("gbk"))
    before_bytes = target.read_bytes()

    result = zhuizigao("--approve", "001")

    assert result.code == 1 and "UTF-8" in result.output and "Traceback" not in result.output, result.output
    assert target.read_bytes() == before_bytes  # 不替会员转码，也不假装标上了


def test_页面里没写阶段_会员认可了_照样标成已定稿(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    target = page(home, "001-v1.md")
    target.write_text(target.read_text(encoding="utf-8").replace('阶段: "草稿"\n', ""), encoding="utf-8")

    result = zhuizigao("--approve", "001")

    assert result.code == 0 and "已定稿" in result.output, result.output
    assert frontmatter_of(target)["阶段"] == "已定稿"


def test_定稿时工作日志记不上_不挡住定稿_如实说一声(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    log = brain(home) / "log" / f"{today()[:7]}.md"
    log.unlink()
    log.mkdir()  # 这一页的位置被占成了目录：写不进去

    result = zhuizigao("--approve", "001")

    assert result.code == 0 and "已定稿" in result.output and "工作日志没记上" in result.output, result.output
    assert frontmatter_of(page(home, "001-v1.md"))["阶段"] == "已定稿"


# ---- 启动脚本自己：穿过链接找回仓库、顺手查更新、出错了说清楚 ----


def test_写错参数_提示是中文的_不甩_traceback(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    result = zhuizigao("--乱来")

    assert result.code == 2, result.output
    assert "不认识" in result.output or "参数" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_一次给了两件事_说清一次只能做一件_什么都不做(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--save", str(write_draft(tmp_path)), "--approve", "001")

    assert result.code == 2 and "一次只能给一个" in result.output, result.output
    assert not (home / PAGES).exists() and not deliverable.folder(home).exists(), "说了不认识，却做了其中一件"


def test_三份参考资料是齐的_编号照原样_一个不少() -> None:
    """收编 scriptwriting-gates 的验收：闸门 30 道、开头四项、观众席七问、去 AI 腔 33 项。谁改资料时删了一道，这里会叫。"""
    references = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao" / "references"
    gates = (references / "gates.md").read_text(encoding="utf-8")
    humanizer = (references / "humanizer.md").read_text(encoding="utf-8")

    table = gates.split("## G1–G30")[-1]  # 前面「哪几道脚本能机械地查」那张表也带着几个编号，不算
    assert re.findall(r"^\| G(\d+) \|", table, flags=re.MULTILINE) == [str(number) for number in range(1, 31)]
    opening = table.split("## 开头四项")[-1].split("## 观众席七问")[0]
    assert re.findall(r"^\| H(\d+) \|", opening, flags=re.MULTILINE) == ["1", "2", "3", "4"]
    seats = table.split("## 观众席七问")[-1]
    assert re.findall(r"^\| D(\d+) \|", seats, flags=re.MULTILINE) == [str(number) for number in range(1, 8)]
    items = [int(found) for found in re.findall(r"^### (\d+)\. ", humanizer, flags=re.MULTILINE)]
    assert items == list(range(1, 39)), f"去 AI 腔不是连号的 38 项：{items}"
    assert (references / "workflow.md").read_text(encoding="utf-8").strip()


def test_链接进宿主之后_它的启动脚本找得到这份仓库(home: Path) -> None:
    """会员在宿主里用逐字稿时，agent 运行的是链接过来的 skill 目录里的启动脚本；它要穿过链接找回这份仓库。"""
    initialize(home)
    entry = home / ".claude" / "skills" / "mmb-zhuizigao"
    entry.parent.mkdir(parents=True)
    make_link(REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao", entry)  # 和安装命令做的是同一件事

    result = run_python(entry / "scripts" / "zhuizigao.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "讲 AI 怎么帮开小店的省力气" in result.output, result.output  # 大脑摆出来了


def test_仓库不完整_找不到安装命令时_启动脚本说清怎么办(home: Path, tmp_path: Path) -> None:
    broken = tmp_path / "不完整的仓库" / "skills" / "xiegao" / "mmb-zhuizigao" / "scripts"
    broken.mkdir(parents=True)
    shutil.copy2(SCRIPT, broken / "zhuizigao.py")

    result = run_python(broken / "zhuizigao.py")

    assert result.code == 1, result.output
    assert "找不到安装命令" in result.output and "git pull" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_违禁词提示表坏了_说清是哪一行_不甩_traceback(home: Path, tmp_path: Path) -> None:
    """会员那份 MMB 不完整（比如文件下载坏了）：提示表读不懂时说清哪一行，不带着半张表往下核对。"""
    initialize(home)
    repo = tmp_path / "仓库"
    skill = repo / "skills" / "xiegao" / "mmb-zhuizigao"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, skill / "scripts" / "zhuizigao.py")
    shutil.copy2(REPO_ROOT / "install.py", repo / "install.py")
    shutil.copytree(REPO_ROOT / "mmb", repo / "mmb", ignore=shutil.ignore_patterns("__pycache__"))
    (skill / "banned-words.md").write_text("# 违禁词提示表\n\n- 最好\n", encoding="utf-8")

    result = run_python(skill / "scripts" / "zhuizigao.py", "--check", str(write_draft(tmp_path)))

    assert result.code == 1, result.output
    assert "违禁词提示表" in result.output and "第 3 行" in result.output, result.output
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
    skill = repo / "skills" / "xiegao" / "mmb-zhuizigao"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, skill / "scripts" / "zhuizigao.py")
    shutil.copytree(REPO_ROOT / "mmb", repo / "mmb", ignore=shutil.ignore_patterns("__pycache__"))
    greeting = "MMB 更新提醒：GitHub 上有了新版本。"
    (repo / "install.py").write_text(f'print("{greeting}")\n', encoding="utf-8")  # 冒充安装命令：只会说这一句
    initialize(home)

    result = run_python(skill / "scripts" / "zhuizigao.py", cwd=repo)

    assert result.code == 0, result.output
    assert result.output.startswith(greeting), result.output  # 原样打印，在最前面
    assert "讲 AI 怎么帮开小店的省力气" in result.output, result.output  # 提醒之后照常把大脑摆出来


def test_逐字稿不联网_它这条链路上的代码里没有一处能发网络请求() -> None:
    """「不联网、不上传」是硬承诺：从启动脚本出发、沿着 import 走得到的模块，一个都不许出现能发网络请求的模块。"""
    import ast

    banned = ("urllib", "http", "socket", "ssl", "ftplib", "smtplib", "xmlrpc", "asyncio", "requests", "httpx", "websocket")
    package = REPO_ROOT / "mmb"
    pending = [SCRIPT]
    seen: set[Path] = set()
    while pending:
        source = pending.pop()
        if source in seen:
            continue
        seen.add(source)
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
                pending += [package / (name.split(".", 1)[1].replace(".", "/") + ".py") for name in names if name.startswith("mmb.")]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            else:
                names = []
            for name in names:
                assert name.split(".")[0] not in banned, f"{source.name} 里出现了 {name}——逐字稿不联网，这条不许进来"
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level == 1:  # mmb 包里的兄弟模块：from . import x / from .x import y
                inside = node.module.split(".") if node.module else []
                pending += (
                    [package / "/".join([*inside, f"{alias.name}.py"]) for alias in node.names] if inside == [] else [package / ("/".join(inside) + ".py")]
                )
            elif node.module and node.module.split(".")[0] == "mmb":  # 启动脚本：from mmb import zhuizigao / from mmb.x import y
                inside = node.module.split(".")[1:]
                pending += [package / ("/".join(inside) + ".py")] if inside else [package / f"{alias.name}.py" for alias in node.names]
    reached = {source.name for source in seen}
    assert {"zhuizigao.py", "deliverable.py", "brain.py", "atomic.py", "text.py"} <= reached, f"扫描没走到逐字稿自己的模块：{sorted(reached)}"


def test_稿子文件路径带波浪号也读得到(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    """会员把提示里的 ~/… 原样贴上来，也要找得到文件。"""
    initialize(home)
    write_draft(home)

    result = zhuizigao("--check", "~/稿子.json")

    assert result.code == 0, result.output
    assert "只核对、没保存" in result.output, result.output


BOM = b"\xef\xbb\xbf"


def test_大脑页面带_BOM_照样读得出来_存回去不带_BOM(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """会员用记事本存过的大脑页面可能带 UTF-8 BOM：不能因此报「这一页被改坏了」。"""
    initialize(home)
    for page in (brain(home) / "USER.md", brain(home) / "zhanghao" / "main.md"):
        page.write_bytes(BOM + page.read_bytes())

    result = zhuizigao("--save", str(write_draft(tmp_path)))

    assert result.code == 0, result.output
    assert "已保存" in result.output and "还没初始化" not in result.output, result.output
    saved = next((home / PAGES).glob("001-v1.md"))
    assert not saved.read_bytes().startswith(BOM), "MMB 写出来的页面不带 BOM"


def test_正文带未完成占位_只核对报错_保存拒绝落盘(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """正稿硬门禁：正文里留了待补或占位，--check 与 --save 都拒绝放行。"""
    initialize(home)
    draft = write_draft(tmp_path, 正文="## 钩子\n这里待补充画面，回头再填。")

    checked = zhuizigao("--check", str(draft))
    saved = zhuizigao("--save", str(draft))

    assert checked.code == 1 and "待补充画面" in checked.output and "正稿" in checked.output, checked.output
    assert saved.code == 1 and "待补充画面" in saved.output and "正稿" in saved.output, saved.output
    assert not (home / PAGES).exists() and not deliverable.folder(home).exists()
