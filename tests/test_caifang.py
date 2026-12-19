"""采访：首次使用的初始化（四问），以及之后的普通采访。只测对外行为——运行启动脚本后看到什么、目录里出现了什么。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude、~/.codex。启动脚本开头会顺手查一次更新，
测试里先把「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求。
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from helpers import (
    REPO_ROOT,
    RunResult,
    fake_lark,
    lark_ok,
    make_link,
    run_python,
    write_lark_replies,
)

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "scripts" / "caifang.py"
QUESTIONS = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "questions.md"

BRAIN = Path(".mmb") / "brain"
PROGRESS = Path(".mmb") / "caifang.json"

# 会员的素材内容不该出现在任何输出里：扫描只看文件夹名和文件类型。
SECRET = "绝不能外泄的素材内容"


@pytest.fixture
def caifang(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的采访启动脚本。"""
    # 封住 git 的网络传输：万一「顺手查更新」真去问 GitHub，在出门之前就失败。
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def brain(home: Path) -> Path:
    return home / BRAIN


def test_第一次运行_走初始化_一次只问一个_每题带推荐答案_并建好大脑(
    home: Path, caifang: Callable[..., RunResult]
) -> None:
    result = caifang()

    assert result.code == 0, result.output
    assert "第一次" in result.output and "初始化" in result.output, result.output
    assert "第 1 问" in result.output, result.output
    assert "第 2 问" not in result.output, result.output  # 一次只问一个
    assert "推荐答案" in result.output, result.output
    assert "--answer" in result.output, result.output  # 告诉 AI 怎么记下回答
    assert "跳过" in result.output, result.output
    assert "Traceback" not in result.output, result.output

    # 大脑按约定建好：常驻三页 + 业务知识库的目录
    assert (brain(home) / "SOUL.md").is_file(), "SOUL.md 没建"
    assert (brain(home) / "USER.md").is_file(), "USER.md 没建"
    assert (brain(home) / "MEMORY.md").is_file(), "MEMORY.md 没建"
    for folder in ("zhanghao", "duibiao", "xuanti", "zhuizigao", "shipin", "fankui", "ziliao", "shengyi", "pinwei", "sucai", "log"):
        assert (brain(home) / folder).is_dir(), f"{folder}/ 没建"


def test_大脑里留着笔误目录_zhuzigao_建目录时顺手改成_zhuizigao_里面的东西不动(home: Path, caifang: Callable[..., RunResult]) -> None:
    """逐字稿的目录按术语表叫 zhuizigao（逐 = zhui）；ticket 02 的清单里把它笔误成了 zhuzigao。
    已经按笔误建过的大脑：改个名字就好，里面的页面一个字不动。"""
    old = brain(home) / "zhuzigao"
    old.mkdir(parents=True)
    (old / "001-v1.md").write_text("# 我写的稿子\n\n一个字也不能动。\n", encoding="utf-8")

    result = caifang()

    assert result.code == 0, result.output
    assert not old.exists(), "笔误目录还在，没有改名"
    fixed = brain(home) / "zhuizigao" / "001-v1.md"
    assert fixed.read_text(encoding="utf-8") == "# 我写的稿子\n\n一个字也不能动。\n"  # 里面的东西原样跟过来


def test_大脑目录已经存在_会员自己写的东西原样不动(home: Path, caifang: Callable[..., RunResult]) -> None:
    soul = brain(home) / "SOUL.md"
    soul.parent.mkdir(parents=True)
    soul.write_text("# 我是谁\n\n口吻：会员自己写的，一个字也不能动。\n", encoding="utf-8")

    result = caifang()

    assert result.code == 0, result.output
    assert soul.read_text(encoding="utf-8") == "# 我是谁\n\n口吻：会员自己写的，一个字也不能动。\n"  # 会员写的不动
    assert (brain(home) / "zhanghao").is_dir() and (brain(home) / "log").is_dir()  # 缺的补齐


def test_记下回答_接着问下一题_中途停了再回来接着上次的地方(home: Path, caifang: Callable[..., RunResult]) -> None:
    caifang()

    first = caifang("--answer", "抖音")

    assert first.code == 0, first.output
    assert "记下了" in first.output, first.output
    assert "第 2 问" in first.output and "推荐答案" in first.output, first.output
    assert "第 1 问" not in first.output, first.output  # 不再问答过的

    again = caifang()  # 会员走了，回头再叫它

    assert again.code == 0, again.output
    assert "接着上次" in again.output and "已经答了 1 问" in again.output, again.output
    assert "第 2 问" in again.output and "第 1 问" not in again.output, again.output  # 接着上次问到的地方


def test_会员说就按推荐_替他记下推荐答案(home: Path, caifang: Callable[..., RunResult]) -> None:
    for said in ("就按推荐", "就按你说的。", "都行"):
        fresh = caifang()  # 每一种说法单独走一遍
        assert fresh.code == 0, fresh.output
        result = caifang("--answer", said)
        assert result.code == 0, (said, result.output)
        assert "替他记下了推荐答案" in result.output, (said, result.output)
        (home / PROGRESS).unlink()  # 清掉进度，试下一种说法


def test_答不上来可以跳过_接着问下一题(home: Path, caifang: Callable[..., RunResult]) -> None:
    caifang()

    result = caifang("--skip")

    assert result.code == 0, result.output
    assert "跳过了" in result.output and "第 2 问" in result.output, result.output


def answer_all(caifang: Callable[..., RunResult], answers: dict[int, str] | None = None) -> RunResult:
    """把初始化的四问从头答到尾：answers 里没写的题都跳过。返回最后一问记完后的那次输出。"""
    result = caifang()
    assert result.code == 0, result.output
    for number in range(1, 5):
        said = (answers or {}).get(number)
        result = caifang("--skip") if said is None else caifang("--answer", said)
        assert result.code == 0, (number, result.output)
    return result


def test_初始化问完_接着是收尾_不是从头问(home: Path, caifang: Callable[..., RunResult]) -> None:
    last = answer_all(caifang)

    assert "初始化问完了" in last.output, last.output
    assert "--scan" in last.output and "--finish" in last.output, last.output  # 摆给 AI 的两条路

    again = caifang()  # 会员走了再回来：不是从头问，是提醒收尾

    assert again.code == 0, again.output
    assert "还没收尾" in again.output, again.output
    assert "第 1 问" not in again.output, again.output


def test_收尾_画像与账号档案写进大脑_默认值标清楚_跳过的如实写没答_之后是普通采访(
    home: Path, caifang: Callable[..., RunResult]
) -> None:
    answer_all(
        caifang,
        {
            1: "抖音",
            3: "讲 AI 怎么帮开小店的省力气",
            4: "桌面的口播素材",
        },
    )
    soul_before = (brain(home) / "SOUL.md").read_text(encoding="utf-8")

    done = caifang("--finish")

    assert done.code == 0, done.output
    assert "USER.md" in done.output and "main.md" in done.output, done.output  # 告诉 AI 写到了哪里
    assert "没答" in done.output, done.output  # 跳过的那题如实说
    assert not (home / PROGRESS).exists(), "收尾之后进度文件就清了"
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "初始化" in profile and "已完成" in profile, profile
    assert "讲 AI 怎么帮开小店的省力气" in profile, profile  # 自我介绍进画像
    assert "桌面的口播素材" in profile, profile  # 素材放哪进画像
    assert "像跟朋友聊天" in profile and "默认" in profile, profile  # 没问的口吻按默认值记，并标明是默认
    assert "## 时间线" in profile, profile
    account = (brain(home) / "zhanghao" / "main.md").read_text(encoding="utf-8")
    assert "抖音" in account, account  # 平台从主页认出来
    assert "保持原速" in account and "1.1" not in account, account  # 倍速没问：默认原速，不替会员加快（ADR-0003）
    assert "讲 AI 怎么帮开小店的省力气" in account, account  # 定位从自我介绍里来
    assert "没答" in account, account  # 品牌名跳过了，如实写明
    assert "阿珍" not in account, account  # 没答的不会编一个
    assert (brain(home) / "SOUL.md").read_text(encoding="utf-8") == soul_before  # SOUL.md 一个字没动

    again = caifang()  # 之后再运行：普通采访，不再初始化

    assert again.code == 0, again.output
    assert "普通采访" in again.output, again.output
    assert "第 1 问" not in again.output, again.output
    assert "讲 AI 怎么帮开小店的省力气" in again.output, again.output  # 画像摆出来给 AI 看

    # 已经初始化过了：再让它记回答，如实拒绝
    refused = caifang("--answer", "小红书")

    assert refused.code == 1, refused.output
    assert "已经做过" in refused.output and "--learn" in refused.output, refused.output
    assert "Traceback" not in refused.output, refused.output


def test_收尾后工作日志里留了一条_按月一页(home: Path, caifang: Callable[..., RunResult]) -> None:
    """工作日志的约定（ticket 31）：采访做完一件实事要留痕——brain/log/ 下按月一页，
    沿用「frontmatter + 当前结论 + 只追加时间线」的页面约定。"""
    from datetime import datetime

    month = datetime.now().strftime("%Y-%m")
    answer_all(caifang)
    assert caifang("--finish").code == 0

    page = brain(home) / "log" / f"{month}.md"
    assert page.is_file(), "收尾后没有工作日志"
    said = page.read_text(encoding="utf-8")
    assert said.startswith("---"), said  # frontmatter 开头
    assert "页面" in said and "工作日志" in said and month in said, said  # frontmatter 标出这是一页工作日志
    assert "## 时间线" in said, said
    timeline = said.split("## 时间线")[-1]
    assert "采访" in timeline and "初始化" in timeline, said  # 时间线里留了一条：谁、做了什么


def test_工作日志里会员写过的东西_留痕时原样不动(home: Path, caifang: Callable[..., RunResult]) -> None:
    """会员在同一页写过的东西一个字不动：留痕只是在时间线末尾追加一条。"""
    from datetime import datetime

    month = datetime.now().strftime("%Y-%m")
    page = brain(home) / "log" / f"{month}.md"
    page.parent.mkdir(parents=True)
    page.write_text("# 工作日志\n\n这一行是会员自己写的，一个字也不能动。\n", encoding="utf-8")
    answer_all(caifang)
    assert caifang("--finish").code == 0

    said = page.read_text(encoding="utf-8")
    assert "这一行是会员自己写的" in said, said  # 会员写过的原样留住
    timeline = said.split("## 时间线")[-1]
    assert "采访" in timeline and "初始化" in timeline, said  # 时间线末尾追加了一条


def test_工作日志记不上_不挡住收尾_如实说一声(home: Path, caifang: Callable[..., RunResult]) -> None:
    """留痕是顺手的一步，不另起流程：日志写不进去，画像与账号档案照样写好、进度照样清掉。"""
    from datetime import datetime

    answer_all(caifang)
    (brain(home) / "log" / f"{datetime.now().strftime('%Y-%m')}.md").mkdir()  # 这一页的位置被占成了目录：写不进去

    result = caifang("--finish")

    assert result.code == 0, result.output
    assert "USER.md" in result.output and "main.md" in result.output, result.output  # 画像与账号档案照样写好
    assert "工作日志没记上" in result.output, result.output  # 如实说一声
    assert "Traceback" not in result.output, result.output
    assert not (home / PROGRESS).exists(), "收尾照样做完，进度文件清掉"
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "初始化" in profile and "已完成" in profile, profile


def test_普通采访里问出的事记进画像_正文加一条_时间线加一行(home: Path, caifang: Callable[..., RunResult]) -> None:
    answer_all(caifang)
    assert caifang("--finish").code == 0

    learned = caifang("--learn", "以后封面上别用红色")

    assert learned.code == 0, learned.output
    assert "USER.md" in learned.output, learned.output
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "- 以后封面上别用红色" in profile, profile  # 正文加一条（当前的结论）
    assert "采访" in profile and "别用红色" in profile.split("## 时间线")[-1], profile  # 时间线加一行

    again = caifang("--learn", "会员说以后永远不要在文案里用「震惊体」")

    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "- 以后封面上别用红色" in profile and "震惊体" in profile, profile  # 都在，不互相盖掉
    assert profile.count("## 采访沉淀") == 1, profile


def test_还没初始化就要记进画像_如实拒绝(home: Path, caifang: Callable[..., RunResult]) -> None:
    result = caifang("--learn", "别用红色")

    assert result.code == 1, result.output
    assert "还没做过初始化" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_回答写在一个文件里_也认得_压成一行(
    home: Path, tmp_path: Path, caifang: Callable[..., RunResult]
) -> None:
    """Windows 上命令行里塞带引号换行的中文回答容易坏：回答写在一个 UTF-8 文件里递进来。"""
    caifang()
    answer = tmp_path / "回答.txt"
    answer.write_text('主要在抖音发，\n偶尔也发"小红书"。\n', encoding="utf-8")

    result = caifang("--answer-file", str(answer))

    assert result.code == 0, result.output
    assert "记下了" in result.output and "第 2 问" in result.output, result.output
    progress = json.loads((home / PROGRESS).read_text(encoding="utf-8"))
    said = next(iter(progress["answers"].values()))
    assert said["text"] == '主要在抖音发， 偶尔也发"小红书"。'  # 换行压成空格，引号原样留住


def test_初始化第_4_问的回答里带着飞书链接_先把文档读进大脑的资料_再照常记下回答接着问(
    home: Path, tmp_path: Path, caifang: Callable[..., RunResult], monkeypatch: pytest.MonkeyPatch
) -> None:
    """会员的回答里出现飞书链接：AI 先运行 feishu 子命令把文档读进大脑的「资料」，再记下这一问的回答接着问。
    lark CLI 用 PATH 上一个假的（挡住这台电脑上真装着的那个），全程不联网。"""
    token = "Q4grwLw0BoxGzEdvlwkcXUb5nf"
    docx = f"https://mmbtest.feishu.cn/docx/{token}"
    folder = fake_lark(tmp_path / "假的lark-cli", monkeypatch)
    write_lark_replies(folder, {docx: lark_ok("<title>我的素材清单</title>\n\n- 桌面的口播素材\n", "d1")})
    first = caifang()
    assert first.code == 0, first.output
    for number, said in ((1, "抖音"), (2, None), (3, "讲 AI 怎么帮开小店的省力气")):
        answered = caifang("--answer", said) if said else caifang("--skip")
        assert answered.code == 0, (number, answered.output)
    reply = f"素材清单在这份飞书文档里：{docx}"

    read = caifang("feishu", reply)  # AI 看到飞书链接，先读进来
    noted = caifang("--answer", reply)  # 再照常记下这一问的回答

    assert read.code == 0, read.output
    assert "我的素材清单" in read.output and "接着原来那一问继续" in read.output, read.output
    page = brain(home) / "ziliao" / f"飞书-文档-{token}.md"
    page_text = page.read_text(encoding="utf-8")
    assert "我的素材清单" in page_text and "桌面的口播素材" in page_text, page_text  # 文档进了大脑的资料
    assert noted.code == 0 and "初始化问完了" in noted.output, noted.output  # 第 4 问照常问完
    assert caifang("--finish").code == 0
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "素材清单在这份飞书文档里" in profile, profile  # 回答照常进画像
    log = (brain(home) / "log" / f"{datetime.now().strftime('%Y-%m')}.md").read_text(encoding="utf-8")
    assert "读进来 1 份飞书资料" in log, log  # 读资料、初始化收尾各留一条


def test_回答文件的路径带波浪号也读得到(home: Path, caifang: Callable[..., RunResult]) -> None:
    """会员把提示里的 ~/… 原样贴上来，也要找得到文件。"""
    caifang()
    (home / "回答.txt").write_text("主要在抖音发。\n", encoding="utf-8")

    result = caifang("--answer-file", "~/回答.txt")

    assert result.code == 0, result.output
    assert "记下了" in result.output and "第 2 问" in result.output, result.output


def stock(home: Path) -> None:
    """在假的家目录里造些素材：像是做内容的项目、系统目录、藏起来的目录。文件内容都写着绝不能外泄的话。"""
    videos = home / "Desktop" / "口播素材"
    videos.mkdir(parents=True)
    for name in ("第一条.mp4", "第二条.mov", "第三条.mp4"):
        (videos / name).write_text(SECRET, encoding="utf-8")
    (videos / "第一条.srt").write_text(SECRET, encoding="utf-8")
    (videos / "已发布").mkdir()
    (videos / "已发布" / "老片子.mp4").write_text(SECRET, encoding="utf-8")
    sheets = home / "Downloads" / "对标拆解"
    sheets.mkdir(parents=True)
    (sheets / "数据.xlsx").write_text(SECRET, encoding="utf-8")
    (sheets / "笔记.md").write_text(SECRET, encoding="utf-8")
    hidden = home / ".secret"  # 藏起来的目录：不看
    hidden.mkdir()
    (hidden / "私藏.mp4").write_text(SECRET, encoding="utf-8")
    library = home / "Library"  # 系统目录：不看
    library.mkdir()
    (library / "Caches.mp4").write_text(SECRET, encoding="utf-8")


def test_看一眼素材_例子跟素材对得上_还没上线的如实说_不往外传(
    home: Path, caifang: Callable[..., RunResult]
) -> None:
    stock(home)
    answer_all(caifang, {1: "抖音"})

    result = caifang("--scan")

    assert result.code == 0, result.output
    assert "口播素材" in result.output and "对标拆解" in result.output, result.output
    assert "视频" in result.output and "字幕" in result.output and "文档" in result.output, result.output
    assert "剪口播" in result.output and "还没上线" in result.output, result.output  # 例子跟素材对得上，没上线的如实说
    assert "已发布" in result.output or "能用" in result.output, result.output  # 现在能用的也如实说
    assert "发出去" in result.output, result.output  # 跟会员说清不往外传
    # 常见文件夹概览不偷读未指定文件的内容：输出里没有，大脑里也没有
    assert SECRET not in result.output, result.output
    for page in (brain(home) / "USER.md", brain(home) / "zhanghao" / "main.md"):
        assert SECRET not in page.read_text(encoding="utf-8"), page
    # 藏起来与系统目录里的不算素材
    assert "私藏" not in result.output and "Caches" not in result.output, result.output
    # 素材概况写进画像，扫完也收了尾
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "电脑上已有的素材" in profile and "口播素材" in profile, profile
    assert "初始化" in profile and "已完成" in profile, profile
    assert not (home / PROGRESS).exists(), "扫完就收尾了，进度文件清掉"


def test_素材一处都没有时_例子照给_如实说没找到(home: Path, caifang: Callable[..., RunResult]) -> None:
    answer_all(caifang)

    result = caifang("--scan")

    assert result.code == 0, result.output
    assert "没找到" in result.output or "没有看到" in result.output, result.output
    assert "逐字稿" in result.output or "选题" in result.output, result.output  # 从内容的开头做起
    assert "还没上线" in result.output, result.output


def test_会员不愿意被看_不看也能收尾(home: Path, caifang: Callable[..., RunResult]) -> None:
    stock(home)
    answer_all(caifang)

    result = caifang("--finish")

    assert result.code == 0, result.output
    assert "口播素材" not in result.output, result.output  # 没看
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "口播素材" not in profile, profile
    assert SECRET not in profile, profile


def test_链接摆在那里的目录不跟着走(home: Path, tmp_path: Path, caifang: Callable[..., RunResult]) -> None:
    """素材目录里放着一个指向别处的链接：不跟过去，那边的东西不算。"""
    elsewhere = tmp_path / "别处"
    elsewhere.mkdir()
    (elsewhere / "外面的视频.mp4").write_text(SECRET, encoding="utf-8")
    videos = home / "Desktop"
    videos.mkdir(parents=True)
    try:
        (videos / "指向别处的链接").symlink_to(elsewhere, target_is_directory=True)
    except (OSError, NotImplementedError) as error:
        pytest.skip(f"这台机器建不了目录链接：{error}")
    answer_all(caifang)

    result = caifang("--scan")

    assert result.code == 0, result.output
    assert "外面的视频" not in result.output, result.output
    assert SECRET not in (brain(home) / "USER.md").read_text(encoding="utf-8")


def test_进度文件坏了_说清楚怎么办_不甩_traceback(home: Path, caifang: Callable[..., RunResult]) -> None:
    (home / PROGRESS).write_text("{这不是 JSON\n", encoding="utf-8")

    result = caifang()

    assert result.code == 1, result.output
    assert "进度" in result.output and "读不懂" in result.output and "从头" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_会员自己在画像页里写过东西_初始化不盖掉_原样留在页面下方(home: Path, caifang: Callable[..., RunResult]) -> None:
    """「已经有的不动会员写的东西」：画像页在初始化之前就存在（会员自己写的），收尾时原样保留。"""
    (brain(home) / "USER.md").parent.mkdir(parents=True, exist_ok=True)
    (brain(home) / "USER.md").write_text("# 我自己记的一些事\n\n我不吃辣。\n", encoding="utf-8")
    answer_all(caifang)

    result = caifang("--finish")

    assert result.code == 0, result.output
    profile = (brain(home) / "USER.md").read_text(encoding="utf-8")
    assert "我不吃辣" in profile and "我自己记的一些事" in profile, profile  # 会员写的一个字没丢
    assert "初始化" in profile and "已完成" in profile, profile  # 新的画像在上面


def test_初始化的题目文件坏了_说清是哪一题缺了什么(home: Path, tmp_path: Path) -> None:
    """把启动脚本和一份坏掉的题目文件摆在一个能认出是 MMB 的目录里，跑出来说给会员听的话。"""
    repo = tmp_path / "仓库"
    skill = repo / "skills" / "rukou" / "mmb-caifang"
    (skill / "scripts").mkdir(parents=True)
    shutil.copy2(SCRIPT, skill / "scripts" / "caifang.py")
    shutil.copy2(REPO_ROOT / "install.py", repo / "install.py")
    shutil.copytree(REPO_ROOT / "mmb", repo / "mmb", ignore=shutil.ignore_patterns("__pycache__"))
    (skill / "questions.md").write_text("# 初始化\n\n## 1. 你的账号主页是哪个？\n\n怎么问：主页在哪？\n", encoding="utf-8")

    result = run_python(skill / "scripts" / "caifang.py")

    assert result.code == 1, result.output
    assert "第 1 题" in result.output and "推荐答案" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_仓库不完整_找不到安装命令时_启动脚本说清怎么办(home: Path, tmp_path: Path) -> None:
    """会员那份 MMB 不完整（比如没下载完）：skill 目录里的启动脚本找不到 install.py。"""
    broken = tmp_path / "不完整的仓库" / "skills" / "rukou" / "mmb-caifang" / "scripts"
    broken.mkdir(parents=True)
    shutil.copy2(SCRIPT, broken / "caifang.py")

    result = run_python(broken / "caifang.py")

    assert result.code == 1, result.output
    assert "找不到安装命令" in result.output and "git pull" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_采访_链接进宿主之后_它的启动脚本找得到这份仓库(home: Path, caifang: Callable[..., RunResult]) -> None:
    """会员在宿主里用采访时，agent 运行的是链接过来的 skill 目录里的启动脚本；它要穿过链接找回这份仓库。"""
    entry = home / ".claude" / "skills" / "mmb-caifang"
    entry.parent.mkdir(parents=True)
    make_link(REPO_ROOT / "skills" / "rukou" / "mmb-caifang", entry)  # 和安装命令做的是同一件事

    result = run_python(entry / "scripts" / "caifang.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "第一次" in result.output, result.output  # 假的家目录里还没有画像


def test_启动脚本开头会先查一次更新(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AGENTS.md 的约定：skill 的启动脚本开头先运行一次 install.py watch --event start。
    它每次运行都会在家目录里留下「今天查过了」的记录——靠这个认出它跑过。这里不预先写这个记录。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住网络传输：问 GitHub 在出门之前就失败
    result = run_python(SCRIPT, cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert (home / ".mmb" / "update-check").exists(), "启动脚本没有先运行 install.py watch --event start"


def test_写出来的两页_frontmatter_是合法的_YAML_宿主读得出(home: Path, caifang: Callable[..., RunResult]) -> None:
    """回答里什么字符都有：引号、冒号、井号、网址。写进 frontmatter 之后还要是合法的 YAML。"""
    import yaml

    tricky = '讲 "AI: 怎么帮" 小老板 # 赚钱 \\ 也发 https://example.com/a?b=1'
    answer_all(caifang, {1: "抖音", 3: tricky})
    assert caifang("--finish").code == 0

    for page, wanted in (
        (brain(home) / "zhanghao" / "main.md", {"页面": "账号档案", "平台": "抖音", "定位": tricky}),
        (brain(home) / "USER.md", {"页面": "画像", "初始化": "已完成"}),
    ):
        lines = page.read_text(encoding="utf-8").splitlines()
        closing = lines.index("---", 1)
        fields = yaml.safe_load("\n".join(lines[1:closing]))
        for key, value in wanted.items():
            assert fields.get(key) == value, (page, key, fields)
        assert fields["更新"], page  # 每页都有更新时间


def test_采访不联网_代码里没有一处能发网络请求() -> None:
    """「不联网、不上传」是硬承诺：采访自己的代码里不许出现能发网络请求的模块。

    读飞书资料是经子进程调飞书官方的 lark CLI（它才去连飞书），mmb/feishu.py 自己也不许出现这些模块。
    """
    import ast

    banned = ("urllib", "http", "socket", "ssl", "ftplib", "smtplib", "xmlrpc", "asyncio", "requests", "httpx", "websocket")
    sources = (
        REPO_ROOT / "mmb" / "caifang.py",
        REPO_ROOT / "mmb" / "feishu.py",
        REPO_ROOT / "mmb" / "brain.py",
        REPO_ROOT / "mmb" / "scan.py",
        REPO_ROOT / "mmb" / "sucai.py",
        SCRIPT,
    )
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for name in names:
                root = name.split(".")[0]
                assert root not in banned, f"{source.name} 里出现了 {name}——采访不联网，这条不许进来"


def test_初始化的题目文件_正好四题_每题都带推荐答案_四题问得完(home: Path, caifang: Callable[..., RunResult]) -> None:
    """产品承诺是「初始化四问」：仓库里那份清单必须正好四题，每题都摆得出推荐答案，从头问到尾问得完。"""
    said = caifang()
    assert said.code == 0, said.output
    assert "共 4 问" in said.output, said.output
    for number in range(1, 5):
        assert f"第 {number} 问" in said.output, (number, said.output)
        assert "推荐答案：" in said.output, (number, said.output)  # 每题都摆得出推荐答案
        said = caifang("--skip")
        assert said.code == 0, (number, said.output)
    assert "初始化问完了" in said.output, said.output  # 四题之后是收尾，没有第五题
