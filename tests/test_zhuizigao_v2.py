"""票 40：新版逐字稿 skill 全套升级（一勾文案课 + GitHub 精华 + 页面一键保存成新版）。

新行为的测试，一律在假的家目录里跑、不联网；与 test_zhuizigao.py 同样的纪律。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult
from mmb import deliverable
from mmb import zhuizigao as module

from test_zhuizigao import brain, frontmatter_of, initialize, page, today, write_draft

SCRIPT = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao" / "scripts" / "zhuizigao.py"
DELIVERABLES = Path(".mmb") / "deliverables" / "mmb-zhuizigao"
SKILL_DIR = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao"


@pytest.fixture
def zhuizigao(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    from helpers import run_python

    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def save_one(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path, **changes: object) -> None:
    initialize(home)
    result = zhuizigao("--save", str(write_draft(tmp_path, **changes)))
    assert result.code == 0, result.output


# ---- 稿子 JSON 的新可选字段：完全向后兼容 ----


def test_旧格式的稿子照样核照样存_新字段一个都不写(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """向后兼容：没有 开头候选/屏上字/钩子类型/引文 的老 JSON 一切照旧。"""
    initialize(home)

    checked = zhuizigao("--check", str(write_draft(tmp_path)))
    saved = zhuizigao("--save", str(write_draft(tmp_path)))

    assert checked.code == 0 and saved.code == 0, checked.output + saved.output
    assert "待补清单" not in checked.output, checked.output  # 机制已删：干净的稿子不该再出现这个名字
    assert "换气" not in checked.output, checked.output  # 没有长句就不提
    fields = frontmatter_of(page(home, "001-v1.md"))
    assert "钩子类型" not in fields, fields  # 没写就不记


def test_开头候选_写进大脑页面与交付页_首推与兑现段都在(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    candidates = [
        {"机制": "人设钩子", "文案": "我客户里十个有八个，是被断崖分手的那个。", "兑现段落": "办法", "推荐": True, "理由": "会员真实经历，离观众最近"},
        {"机制": "噱头钩子", "文案": "谈了三年，我倒贴了二十万。", "兑现段落": "是什么"},
        {"机制": "数据反常识", "文案": "挽回成功的，七成是先断联的。", "兑现段落": "办法"},
    ]
    draft = write_draft(tmp_path, 开头候选=candidates, 钩子类型="人设钩子")

    result = zhuizigao("--save", str(draft))

    assert result.code == 0, result.output
    fields = frontmatter_of(page(home, "001-v1.md"))
    assert fields["钩子类型"] == "人设钩子", fields  # 记进大脑 frontmatter：下次写稿防连用
    stored = page(home, "001-v1.md").read_text(encoding="utf-8")
    assert "开头候选" in stored and "人设钩子" in stored and "首推" in stored, stored
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "开头 3 秒卡" in html, html
    assert "我客户里十个有八个" in html and "首推" in html, html
    assert "兑现" in html, html  # 标明正文第几段兑现
    assert deliverable.self_contained(html, ["index.html", "manifest.json"], local_apis=["/api/zhuizigao/save"]) == []


def test_开头候选写错了样子_说清是哪一项(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 开头候选=[{"机制": "人设钩子"}])  # 缺文案

    result = zhuizigao("--check", str(draft))

    assert result.code == 1 and "开头候选" in result.output and "文案" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not page(home, "001-v1.md").exists()


def test_屏上字_写进页面_超过十二个字提示(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    draft = write_draft(tmp_path, 屏上字=["三年倒贴二十万", "这一句话实在是太长了根本放不下屏幕"])

    result = zhuizigao("--save", str(draft))

    assert result.code == 0, result.output
    assert "屏上字" in result.output and "12" in result.output, result.output  # 过长提示
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "屏上字" in html and "三年倒贴二十万" in html, html


def test_屏上字不长_不多说(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)

    result = zhuizigao("--check", str(write_draft(tmp_path, 屏上字=["三年倒贴二十万"])))

    assert result.code == 0, result.output
    assert "屏上字" not in result.output, result.output


def test_自查带引文_引文不在正文里就提醒(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """防走过场：自查里引用的话要真的在正文里（scriptwriting-gates 的 packet-contract 做法）。"""
    initialize(home)
    draft = write_draft(
        tmp_path,
        自查=[
            {"编号": "G21", "结论": "证据不够", "说明": "大脑里没有对标数据", "引文": "进货账还在手工记？"},
            {"编号": "G28", "结论": "要改", "说明": "开头路数没有依据", "引文": "这一句正文里根本没有"},
        ],
    )

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    assert "引文" in result.output and "不在正文里" in result.output, result.output
    assert "这一句正文里根本没有" in result.output, result.output
    assert "进货账还在手工记" not in result.output.split("写稿自查")[-1].split("引文")[-1].split("\n\n")[0], result.output


# ---- 正稿硬门禁：不留「待补/占位」，save 拒绝保存 ----


@pytest.mark.parametrize(
    ("field", "value", "marked"),
    [
        ("正文", "## 钩子\n我结婚只用了【待补：多少天】。", "【待补：多少天】"),
        ("正文", "## 钩子\n先说[待补充: 客户城市]，再讲怎么做的。", "[待补充: 客户城市]"),
        ("正文", "## 钩子\n这段待补充画面，先空着。", "待补充画面"),
        ("正文", "## 钩子\n这段数字待填写，录前补。", "待填写"),
        ("正文", "## 钩子\n先看{{占位}}再说。", "{{占位}}"),
        ("正文", "## 钩子\n这里放[占位：客户故事]。", "[占位：客户故事]"),
        ("大纲", [{"部分": "钩子", "要点": "这里 TBD"}], "TBD"),
        ("标题", "进货账待补充", "待补充"),
        ("标题候选", ["进货账交给 AI", "这里 TODO", "账自己理好"], "TODO"),
        ("开头候选", [{"机制": "人设钩子", "文案": "我开店【待补：多少年】。"}], "【待补：多少年】"),
        ("屏上字", ["待补充画面"], "待补充画面"),
    ],
)
def test_正文大纲标题开头屏上字里有待补或占位_check报错_save拒绝保存(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path, field: str, value: object, marked: str
) -> None:
    """交出去的必须是正稿：任何一处留了「待补/占位」，--check 报错，--save 与页面的一键保存都不落盘。"""
    initialize(home)
    (tmp_path / "甲").mkdir()
    draft_check = write_draft(tmp_path / "甲", **{field: value})
    draft_save = write_draft(tmp_path, **{field: value})

    checked = zhuizigao("--check", str(draft_check))
    saved = zhuizigao("--save", str(draft_save))

    assert checked.code == 1 and "正稿" in checked.output and marked in checked.output, checked.output
    assert "待补清单" not in checked.output, checked.output  # 旧机制的汇总区删干净了
    assert saved.code == 1 and "正稿" in saved.output and marked in saved.output, saved.output
    assert not (home / ".mmb" / "brain" / "zhuizigao").exists(), "留了占位却写进了大脑"
    assert not deliverable.folder(home).exists(), "留了占位却生成了交付物"

    payload: dict[str, object] = {
        "选题": "用 AI 帮小店主把进货账理清楚",
        "标题": value if field == "标题" else "小店主用 AI 理账",
        "正文": value if field == "正文" else "## 钩子\n进货账还在手工记？",
        "标题候选": value if field == "标题候选" else ["小店主别再手记账了"],
        "标签": ["AI"],
    }
    if field in ("大纲", "开头候选", "屏上字"):
        payload[field] = value
    result = module.save_from_workbench(payload, home)

    assert result["ok"] is False, result
    assert "正稿" in str(result["消息"]) and marked in str(result["消息"]), result
    assert not (home / ".mmb" / "brain" / "zhuizigao").exists(), "工作台保存留了占位却落了盘"


def test_正常业务词如待补货不被误拦_干净正稿照常保存且无待补清单区块(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    body = "## 钩子\n周日晚上怎么清点待补货的清单？\n\n## 办法\n拍一张进货单，让 AI 念给你听。"

    checked = zhuizigao("--check", str(write_draft(tmp_path, 正文=body)))
    saved = zhuizigao("--save", str(write_draft(tmp_path, 正文=body)))

    assert checked.code == 0 and saved.code == 0, checked.output + saved.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "待补清单" not in html, html  # 不再渲染这个区块
    stored = page(home, "001-v1.md").read_text(encoding="utf-8")
    assert "待补清单" not in stored, stored


def test_一句超过三十八个字且没有停顿_换气检查给拆分建议(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    long_sentence = "我" * 40  # 40 个字没有一个标点：一口气念不完
    body = f"## 钩子\n进货账还在手工记？\n\n## 办法\n{long_sentence}。"

    result = zhuizigao("--check", str(write_draft(tmp_path, 正文=body)))

    assert result.code == 0, result.output
    assert "换气" in result.output, result.output
    assert "办法" in result.output.split("换气")[-1], result.output  # 说清在哪一节


def test_长句中间有停顿标点_不算一口气念不完(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    body = "## 办法\n" + "我" * 25 + "，" + "他" * 25 + "。"  # 50 个字但中间有逗号：两口气，念得完

    result = zhuizigao("--check", str(write_draft(tmp_path, 正文=body)))

    assert result.code == 0 and "换气" not in result.output, result.output


def test_标题候选带着正文里兑现不了的承诺_提醒一声(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    """承诺审计：标题里承诺的（三步/清单/模板……）正文里没有对应的东西，提醒，不拦。"""
    initialize(home)
    draft = write_draft(tmp_path, 标题候选=["三个步骤把进货账理清楚", "进货账交给 AI", "一张进货单，账自己理好"])

    result = zhuizigao("--check", str(draft))

    assert result.code == 0, result.output
    assert "承诺" in result.output and "三个步骤" in result.output, result.output


# ---- 不带参数：摆出 我的生意 / 我的品味 / 防重复 ----


def test_摆大脑时_我的生意与我的品味有就摆_没有就跳过(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    root = brain(home)
    (root / "shengyi.md").write_text("# 我的生意\n\n开连锁药房，做美业，客户多是回头客。\n", encoding="utf-8")
    (root / "pinwei.md").write_text("# 我的品味\n\n爱看大白话，讨厌端着。\n", encoding="utf-8")

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "我的生意" in result.output and "连锁药房" in result.output, result.output
    assert "我的品味" in result.output and "大白话" in result.output, result.output

    (root / "shengyi.md").unlink()
    (root / "pinwei.md").unlink()
    lean = zhuizigao()

    assert lean.code == 0, lean.output
    assert "连锁药房" not in lean.output, lean.output  # 没有就不摆，也不报错


def test_摆大脑时_用过的钩子类型与近四周选题_提示防重复(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    """同一个钩子路数不连用两次、4 周内不重复选题：把已用过的摆给 agent 看。"""
    initialize(home)
    root = brain(home)
    folder = root / "zhuizigao"
    folder.mkdir(parents=True)
    (folder / "001-v1.md").write_text(
        f'---\n页面: "逐字稿"\n稿号: "001"\n版本: "1"\n标题: "被小三那三年"\n选题: "谈了三年发现被小三"\n'
        f'钩子类型: "噱头钩子"\n阶段: "草稿"\n日期: "{today()}"\n更新: "{today()}"\n---\n\n# 逐字稿\n',
        encoding="utf-8",
    )

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "防重复" in result.output, result.output
    assert "噱头钩子" in result.output, result.output  # 上一稿用过的钩子类型摆出来
    assert "谈了三年发现被小三" in result.output, result.output  # 近 4 周的选题摆出来
    assert "不连用两次" in result.output or "连用" in result.output, result.output
    assert "4 周" in result.output, result.output


def test_摆大脑时_自己账号表现最好的几条摆出来_优先照它的结构写(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    """复盘的数据点追加在内容记录（brain/shipin/）的时间线里（current_truth 会把时间线去掉，所以得读整页）：
    有数据的按播放数从高到低摆出来，自己账号出过的爆款结构优先级高于任何模板。"""
    from mmb import fupan, shipin

    initialize(home)
    for serial, title in (("001", "周日晚上怎么补货"), ("002", "被小三那三年"), ("003", "进货账交给 AI")):
        shipin.create(home, serial=serial, title=title, platform="抖音", stage="复盘", video="", timeline=f"{today()} 剪辑：出了《{title}》。")
    fupan.append(
        fupan.resolve_record(home, "001"),
        [shipin.DataPoint("2026-12-10", "首日截图.png", "播放量", "3 万", "发布后 3 天"), shipin.DataPoint("2026-12-10", "首日截图.png", "点赞", "120", "发布后 3 天")],
        [],
    )
    fupan.append(
        fupan.resolve_record(home, "002"),
        [shipin.DataPoint("2026-12-12", "首日截图.png", "播放", "21 万", "首日"), shipin.DataPoint("2026-12-12", "首日截图.png", "点赞", "8000", "首日")],
        [],
    )

    result = zhuizigao()

    assert result.code == 0, result.output
    listed = result.output.split("表现最好")[-1].split("对标档案")[0]
    assert "被小三那三年" in listed and "周日晚上怎么补货" in listed, listed
    assert "shipin/002.md" in listed and "shipin/001.md" in listed, listed
    assert listed.index("被小三那三年") < listed.index("周日晚上怎么补货"), "播放多的该排前面"
    assert "进货账交给 AI" not in listed, "没有复盘数据的，不算表现最好"
    assert "播放" in listed and "点赞" in listed, listed  # 指标与数值照复盘记下的原样摆出来
    assert "高于任何模板" in result.output and "优先" in result.output, result.output


def test_摆大脑时_没有复盘数据_不摆自己爆款_也不报错(home: Path, zhuizigao: Callable[..., RunResult]) -> None:
    from mmb import shipin

    initialize(home)
    shipin.create(home, serial="001", title="进货账交给 AI", platform="抖音", stage="剪辑", video="", timeline="剪辑：出了成片。")

    result = zhuizigao()

    assert result.code == 0, result.output
    assert "表现最好" not in result.output, result.output


# ---- --record-actual：录后对照回流 ----


def test_录后对照_原样存进大脑_附统计_留工作日志(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    actual = tmp_path / "实际念的.txt"
    actual.write_text("进货账还在手工记吗，其实我跟你讲，我原来就是这么记的，后来才发现不用这么累。", encoding="utf-8")

    result = zhuizigao("--record-actual", "001", str(actual))

    assert result.code == 0, result.output
    stored = brain(home) / "zhuizigao" / "001-actual.md"
    assert stored.is_file(), "实际念的稿子没存进大脑"
    text = stored.read_text(encoding="utf-8")
    assert "进货账还在手工记吗" in text, text  # 原样保存
    assert "前 3 句" in text, text  # 统计：前 3 句总字数
    assert "平均句长" in text, text
    assert "其实" in text.split("统计")[-1] if "统计" in text else "其实" in text, text  # 高频连接词
    log = brain(home) / "log" / f"{today()[:7]}.md"
    assert "录后对照" in log.read_text(encoding="utf-8"), "工作日志没留"


def test_录后对照_稿号不存在_如实说(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    actual = tmp_path / "实际念的.txt"
    actual.write_text("念了一堆。", encoding="utf-8")

    result = zhuizigao("--record-actual", "007", str(actual))

    assert result.code == 1 and "没有稿号 007" in result.output and "Traceback" not in result.output, result.output


def test_录后对照_文件不存在_如实说(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0

    result = zhuizigao("--record-actual", "001", str(tmp_path / "没有.txt"))

    assert result.code == 1 and "找不到" in result.output and "Traceback" not in result.output, result.output


def test_录后对照_不影响旧版_第二次存成下一份(home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0
    first = tmp_path / "一.txt"
    first.write_text("第一遍念的。", encoding="utf-8")
    assert zhuizigao("--record-actual", "001", str(first)).code == 0
    second = tmp_path / "二.txt"
    second.write_text("第二遍念的，改了。", encoding="utf-8")

    result = zhuizigao("--record-actual", "001", str(second))

    assert result.code == 0, result.output
    assert "001-actual.md" in [path.name for path in (brain(home) / "zhuizigao").glob("001-actual*")], result.output
    names = sorted(path.name for path in (brain(home) / "zhuizigao").glob("001-actual*"))
    assert len(names) == 2, names  # 两份都在，旧的不覆盖


# ---- 工作台同源保存：save_from_workbench ----


def test_工作台保存_生成下一版_返回路径与入口地址(home: Path, tmp_path: Path) -> None:
    initialize(home)
    skill = SKILL_DIR
    assert module.save(home, skill, module.read_draft(str(write_draft(tmp_path))))

    payload: dict[str, object] = {
        "稿号": "001",
        "选题": "用 AI 帮小店主把进货账理清楚",
        "标题": "小店主用 AI 理账",
        "正文": "## 钩子\n进货账还在手工记？\n\n## 办法\n拍一张进货单，让 AI 念给你听，念完你对一遍。",
        "标题候选": ["小店主别再手记账了", "进货账交给 AI"],
        "标签": ["AI", "小生意"],
    }
    result = module.save_from_workbench(payload, home)

    assert result["ok"] is True, result
    assert result["稿号"] == "001" and result["版本"] == 2, result
    placed = Path(str(result["交付物路径"]))
    assert (placed / "index.html").is_file(), result
    assert result["入口地址"], result
    assert page(home, "001-v2.md").is_file()
    assert "拍一张进货单，让 AI 念给你听，念完你对一遍。" in page(home, "001-v2.md").read_text(encoding="utf-8")


def test_工作台保存_出错返回_ok_False_绝不抛异常(home: Path) -> None:
    initialize(home)
    for payload in (
        {"稿号": "007", "选题": "x", "正文": "y", "标题候选": ["t"], "标签": ["a"]},  # 稿号不存在
        {"选题": "x"},  # 缺正文
        "不是字典",  # 干脆不是 JSON 对象
    ):
        result = module.save_from_workbench(payload, home)  # type: ignore[arg-type]

        assert result["ok"] is False and result["消息"], result
        assert not deliverable.folder(home).exists() or not (deliverable.folder(home) / "mmb-zhuizigao").exists(), result


def test_工作台保存_家目录参数默认取会员家目录(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """home 不传时用 Path.home()——工作台进程的家就是会员的家。"""
    initialize(home)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    assert module.save(
        home, SKILL_DIR, module.parse_draft({"选题": "测试", "正文": "## 钩子\n你好。", "标题候选": ["测试"], "标签": ["测试"]}, "payload")
    )

    result = module.save_from_workbench(
        {"稿号": "001", "选题": "测试", "正文": "## 钩子\n改了。", "标题候选": ["测试"], "标签": ["测试"]}
    )

    assert result["ok"] is True and result["版本"] == 2, result


# ---- 页面一键保存：HTML 里的「保存为新一版」 ----


def test_页面只复制改稿_不再声明本地写回接口(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0

    placed = home / DELIVERABLES / "001-v1"
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["本地接口"] == [], manifest
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert "保存为新一版" not in html, html
    assert "fetch(" not in html and "/api/zhuizigao/save" not in html, html
    assert "复制修改后的稿子" in html, html
    assert deliverable.self_contained(html, ["index.html", "manifest.json"]) == []


def test_页面上的临时编辑只给复制指令_不直接提交(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    assert zhuizigao("--save", str(write_draft(tmp_path))).code == 0

    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "data-save" not in html, html
    assert "data-draft" in html, html
    assert "复制修改后的稿子" in html and "--check" in html and "--save" in html, html


# ---- 参考资料与 SKILL.md ----


def test_参考资料新增了钩子与结构库_编号与内容抽查() -> None:
    references = SKILL_DIR / "references"
    hooks = (references / "hooks.md").read_text(encoding="utf-8")
    structures = (references / "structures.md").read_text(encoding="utf-8")

    for wanted in ("人设钩子", "噱头钩子", "效果钩子"):  # 一勾文案课的三种核心钩子
        assert wanted in hooks, wanted
    for wanted in ("数据反常识", "形状", "失效", "兑现"):  # viral-hooks + lead-media-script 收编的要素
        assert wanted in hooks, wanted
    assert "3 个" in hooks and "候选" in hooks, "工序要求：每次写稿出 3 个不同机制的开头候选"
    for wanted in ("横向结构", "纵向结构", "故事型", "单点"):  # 一勾文案课四大结构
        assert wanted in structures, wanted
    for wanted in ("洗稿", "对标", "爆款", "占比"):  # 洗稿工作流与占比模板
        assert wanted in structures, wanted
    assert "自己账号出过的爆款" in structures or "自己出过的爆款" in structures


def test_去AI腔续编到三十八项_仲裁顺序在开头() -> None:
    import re

    humanizer = (SKILL_DIR / "references" / "humanizer.md").read_text(encoding="utf-8")
    items = [int(found) for found in re.findall(r"^### (\d+)\. ", humanizer, flags=re.MULTILINE)]
    assert items == list(range(1, 39)), f"去 AI 腔应该是连号的 38 项：{items}"
    assert "仲裁顺序" in humanizer.split("## ")[0] or "仲裁顺序" in humanizer, humanizer[:800]
    head = humanizer.split("### 34")[0]
    assert "事实" in head and "口吻" in head, "仲裁顺序没写在前面"
    for wanted in ("层叠", "欧化", "进行", "时代背景", "替观众重复"):
        assert wanted in humanizer, wanted
    tail = humanizer.split("## 不算毛病的情形")[-1]
    assert "说实话" in tail or "所以" in tail, "活人感的例子没补进「不算毛病的情形」"


def test_NOTICE_更新了公开上游与新来源() -> None:
    notice = (SKILL_DIR / "NOTICE.md").read_text(encoding="utf-8")
    assert "Liamrjohnston/scriptwriting-gates" in notice, notice
    assert "没有找到" not in notice.split("## 还没定的事")[0] if "## 还没定的事" in notice else True
    for wanted in ("viral-hooks-skill", "leaderai-media-toolkit", "humanizer-zh-next", "一勾"):
        assert wanted in notice, wanted


def test_SKILL_写进了六步流水线与新字段() -> None:
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for wanted in ("hooks.md", "structures.md"):
        assert wanted in skill, wanted
    for wanted in ("开头候选", "屏上字", "钩子类型", "record-actual", "保存为新一版"):
        assert wanted in skill, wanted
    assert "换个人念" in skill or "换个人" in skill, "体检没加「换个人念还成立吗」"
    assert "100%" in skill or "包成" in skill, "没写「不说 100% 包成」"


def test_开头三秒卡支持切换查看_无内联事件_保存保留候选与屏上字(
    home: Path, zhuizigao: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    candidates: list[dict[str, object]] = [
        {"机制": "人设钩子", "文案": "我开店十年。", "兑现段落": "办法", "推荐": True, "理由": "会员真实经历"},
        {"机制": "数据反常识", "文案": "八成店主算错过账。", "兑现段落": "办法"},
    ]
    draft = write_draft(tmp_path, 开头候选=candidates, 屏上字=["别手记了"], 钩子类型="人设钩子")
    assert zhuizigao("--save", str(draft)).code == 0

    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert 'data-hook-tab="0"' in html and 'data-hook-tab="1"' in html and 'data-hook-tab="all"' in html, html
    assert 'data-hook-panel="0"' in html and 'data-hook-panel="1"' in html, html
    assert "onclick" not in html.lower(), html
    assert "data-hooks=" in html and "data-onscreen=" in html and 'data-hook-type="人设钩子"' in html, html
    assert deliverable.self_contained(html, ["index.html", "manifest.json"], local_apis=["/api/zhuizigao/save"]) == []

    payload: dict[str, object] = {
        "稿号": "001",
        "选题": "用 AI 帮小店主把进货账理清楚",
        "正文": "## 钩子\n改过的一版。\n\n## 办法\n拍一张进货单。",
        "标题候选": ["小店主别再手记账了"],
        "标签": ["AI"],
        "钩子类型": "人设钩子",
        "开头候选": candidates,
        "屏上字": ["别手记了"],
    }
    saved = module.save_from_workbench(payload, home)
    assert saved["ok"] is True and saved["版本"] == 2, saved
    v2_fields = frontmatter_of(page(home, "001-v2.md"))
    assert v2_fields["钩子类型"] == "人设钩子", v2_fields
    v2_html = (home / DELIVERABLES / "001-v2" / "index.html").read_text(encoding="utf-8")
    assert "开头 3 秒卡" in v2_html and "别手记了" in v2_html, v2_html


def test_工作流写进新流水线与体检() -> None:
    workflow = (SKILL_DIR / "references" / "workflow.md").read_text(encoding="utf-8")
    for wanted in ("正稿", "换个人念", "第一人称经历", "承诺", "空骨架"):
        assert wanted in workflow, wanted
    for forbidden in ("待补清单", "【待补", "留明显的空", "不拦保存"):
        assert forbidden not in workflow, f"工作流里不该再出现「{forbidden}」"
    gates = (SKILL_DIR / "references" / "gates.md").read_text(encoding="utf-8")
    assert "换个人念" in gates, "G2 的通用性自检没写进去"
    for forbidden in ("待补清单", "【待补", "留明显的空"):
        assert forbidden not in gates, f"闸门里不该再出现「{forbidden}」"


def test_SKILL与参考资料_写进只交正稿与不做真假版权道德评判() -> None:
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    for wanted in ("正稿", "真假", "版权", "道德"):
        assert wanted in skill, f"SKILL.md 没写清「{wanted}」"
    for forbidden in ("待补清单", "【待补", "不拦保存"):
        assert forbidden not in skill, f"SKILL.md 里不该再出现「{forbidden}」"
    for name in ("workflow.md", "gates.md", "structures.md", "hooks.md"):
        text = (SKILL_DIR / "references" / name).read_text(encoding="utf-8")
        for forbidden in ("待补清单", "【待补", "留明显的空"):
            assert forbidden not in text, f"{name} 里不该再出现「{forbidden}」"
    notice = (SKILL_DIR / "NOTICE.md").read_text(encoding="utf-8")
    assert "待补清单" not in notice, "NOTICE.md 里不该再出现待补清单"


def test_其他创作类skill与定位指南_统一正稿纪律且去掉真假道德资质裁判() -> None:
    tishici = (REPO_ROOT / "skills" / "zhizuo" / "mmb-tishici" / "SKILL.md").read_text(encoding="utf-8")
    assert "占位符" in tishici and "成品" in tishici, "提示词 SKILL.md 没写清交成品不留占位符"

    guide = (REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "positioning-guide.md").read_text(encoding="utf-8")
    for forbidden in ("编造身份", "无资质碰强监管"):
        assert forbidden not in guide, f"positioning-guide.md 还留着「{forbidden}」"

    for rel in (
        "skills/jianji/mmb-fabuwenan/SKILL.md",
        "skills/xuanti/mmb-xuanti/SKILL.md",
        "skills/chaijie/mmb-chaijie/SKILL.md",
        "skills/fupan/mmb-fupan/SKILL.md",
        "skills/zhizuo/mmb-donghua/SKILL.md",
    ):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for wanted in ("正稿", "待补充画面", "真假", "版权", "道德"):
            assert wanted in text, f"{rel} 缺少统一交付纪律「{wanted}」"
