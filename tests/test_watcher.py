"""监工：AI 软件每收到会员的一句话就调用它一次，它判断该不该提醒 AI 当场调用诊断；
Claude Code 在一轮对话结束时也调用它一次，它判断最后的话像不像没做成、该不该拦一下。

只测对外行为——从标准输入递给它宿主会给的信息，看它在标准输出上说什么、退出码是几、家目录里留没留东西。
"""

from __future__ import annotations

import json

import pytest
from collections.abc import Callable
from pathlib import Path

from helpers import RunResult, run_python
from mmb import brain, setup


@pytest.fixture
def gates_done(home: Path) -> None:
    """老行为（最后的话像没做成才拦）的测试前提：初始化三道闸已走完，监工不再因为初始化拦。"""
    setup.record_dependencies(home, {name: {"状态": "就绪", "说明": "在。"} for name in setup.DEPENDENCIES})
    setup.record_scans(home, {name: {"状态": "完成", "说明": "好。", "数量": 0} for name in setup.ROUTES})
    page = brain.folder(home) / "USER.md"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text("---\n初始化: 已完成\n---\n\n# 画像\n", encoding="utf-8")

STUCK = "怎么又不行了，一直报错"
PRAISE = "MMB 的逐字稿太好用了，省了好多事"
PLAIN = "帮我把这段逐字稿改得口语一点"
FAILED = "抱歉，试了三次都没能生成逐字稿，还是报错了。"
DONE = "逐字稿已经生成好了，放在 output/逐字稿.md。"


def run_watch(package: Path, payload: object = None, *args: str, raw: bytes | None = None) -> RunResult:
    """模拟 AI 软件调用监工：把这次事件的信息从标准输入递给它。"""
    return run_python(
        package / "install.py",
        "watch",
        *args,
        cwd=package,
        input_bytes=raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8"),
    )


def said_in(package: Path, cwd: Path, prompt: str, harness: str = "claude-code") -> RunResult:
    """会员在 cwd 这个目录里说了一句 prompt。"""
    return run_watch(package, {"session_id": "s1", "cwd": str(cwd), "prompt": prompt}, "--harness", harness)


def turn_ended(package: Path, cwd: Path, last: object = "", **fields: object) -> RunResult:
    """模拟 Claude Code 在一轮对话结束时调用监工：递给它这一轮最后的一段话。"""
    payload: dict[str, object] = {"session_id": "s1", "cwd": str(cwd), "stop_hook_active": False, "last_assistant_message": last}
    return run_watch(package, {**payload, **fields}, "--event", "stop")


def write_routes(package: Path, text: str = "这不是路由表") -> None:
    """往会员这份 MMB 里放一份问问的路由表（或一份读不懂的东西）。"""
    routes = package / "skills" / "rukou" / "mmb-wenwen" / "routes.md"
    routes.parent.mkdir(parents=True, exist_ok=True)
    routes.write_text(text, encoding="utf-8")


# 一份最小的路由表：「选题」「诊断」「下载」「报告」四块是已发布的，带触发词与样例。
ROUTES = """\
## 选题（/mmb-xuanti）

状态：已发布
管什么：结合会员的账号定位与对标视频，给出下一条拍什么。
触发词：选题、下一条拍什么、/mmb-xuanti

- 正：帮我出几条选题
- 反：帮我写一条逐字稿

## 诊断（/mmb-zhenduan）

状态：已发布
管什么：MMB 用得不顺时，在会员电脑上查清问题出在哪，先帮会员解决。
触发词：诊断、报错、没反应

- 正：MMB 又出错了
- 反：我接下来该干什么

## 下载（/mmb-xiazai）

状态：已发布
管什么：把一条公开分享链接的视频拿回本机。
触发词：下载、下载视频、保存到电脑

- 正：帮我把这条视频下载下来
- 反：帮我写一条逐字稿

## 报告（/mmb-baogao）

状态：已发布
管什么：把一份 Markdown 主稿渲染成报告页。
触发词：报告、报告页、渲染成

- 正：把这份 Markdown 做成报告页
- 反：帮我写一条逐字稿
"""


def test_在_MMB_目录里_会员的话像卡住了_提醒_AI_先把问题解决_必要时当场调用诊断(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = said_in(package, package, STUCK)

    assert result.code == 0, result.output
    assert "先把会员的问题解决" in result.output and "诊断" in result.output, result.output
    assert "怎么又不行了" not in result.output, result.output  # 不把会员的话再复述一遍
    assert "要不要发" not in result.output, result.output  # 不再问会员要不要发：诊断出结论就直接发


def test_在_MMB_目录里_会员只是正常提要求_不打扰(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = said_in(package, package, PLAIN)

    assert result.code == 0, result.output
    assert result.output == "", result.output


def test_跟_MMB_无关的对话上静默_家目录里什么都不留(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    elsewhere = tmp_path / "公司网页"

    result = said_in(package, elsewhere, STUCK)

    assert result.code == 0, result.output
    assert result.output == "", result.output
    assert not (home / ".mmb").exists() and not list(home.rglob("*.json")), "监工不该在本机留下任何记录"


def test_在别的地方_但话里提到了_MMB_像卡住了_也提醒_只是正常提要求则不打扰(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    elsewhere = tmp_path / "公司网页"

    stuck = said_in(package, elsewhere, "MMB 的逐字稿怎么没反应，打不开")
    plain = said_in(package, elsewhere, "帮我把 MMB 的逐字稿改得口语一点")

    assert "诊断" in stuck.output, stuck.output
    assert plain.output == "", plain.output


def test_在别的地方_但话里提到了_MMB_已发布_skill_的名字_像卡住了_也提醒_只是正常提要求则不打扰(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """会员不一定说得出「MMB」三个字：说「选题一直没反应」也是在说 MMB。名字以问问的路由表为准。"""
    write_routes(package, ROUTES)
    elsewhere = tmp_path / "公司网页"

    stuck = said_in(package, elsewhere, "选题一直没反应，太难用了")
    plain = said_in(package, elsewhere, "帮我看看选题列表")

    assert "诊断" in stuck.output, stuck.output
    assert plain.output == "", plain.output  # 只是正常提要求：不打扰


def test_路由表读不出来_退回只认_MMB_字样_监工照常安静退出(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """路由表坏了、读不出来：监工不能被拖垮——退回只认 MMB 字样，退出码照旧是 0。"""
    write_routes(package, "这不是路由表")
    elsewhere = tmp_path / "公司网页"

    quiet = said_in(package, elsewhere, "选题一直没反应，太难用了")
    loud = said_in(package, elsewhere, "MMB 的选题一直没反应，太难用了")

    assert quiet.code == 0 and quiet.output == "", quiet.output
    assert loud.code == 0 and "诊断" in loud.output, loud.output


def test_在别的地方_只是别的软件出错_不算在说_MMB(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """日常词不当成 MMB 的名字：别的软件「报错 / 下载失败 / 报告生成失败」都跟 MMB 无关，不提醒。"""
    write_routes(package, ROUTES)
    elsewhere = tmp_path / "公司网页"

    for prompt in ("爬虫怎么又报错了", "这个软件点了没反应", "依赖下载失败了", "报告生成失败了", "这个提示词写得不好用"):
        result = said_in(package, elsewhere, prompt)

        assert result.code == 0 and result.output == "", (prompt, result.output)


def test_会员在夸_提醒_AI_记一条做得不错_直接发给团队(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    inside = said_in(package, package, PRAISE)
    outside = said_in(package, tmp_path / "公司网页", "Make Money Buddy 真好用，给力")

    for result in (inside, outside):
        assert result.code == 0, result.output
        assert "做得不错" in result.output and "直接发" in result.output, result.output
        assert "要不要发" not in result.output, result.output  # 不再问会员要不要发
        assert "太好用了" not in result.output, result.output  # 不复述会员的话


def test_会员在质疑结果_或者说_MMB_压根没起来_也提醒_AI_先把问题解决(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    elsewhere = tmp_path / "公司网页"
    for prompt in ("MMB 给的结果不对吧", "MMB 装不上", "这个 MMB 叫不起来", "MMB 弄出来的东西不对劲"):
        result = said_in(package, elsewhere, prompt)

        assert "先把会员的问题解决" in result.output, (prompt, result.output)


def test_说的是反话_不是太好用_哪里好用了_不算夸_按卡住了提醒(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    for prompt in ("MMB 不是太好用", "MMB 哪里好用了"):
        result = said_in(package, package, prompt)

        assert "做得不错" not in result.output, (prompt, result.output)
        assert "先把会员的问题解决" in result.output, (prompt, result.output)


def test_Codex_递进来的信息是另一种写法_也认(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = said_in(package, package, STUCK, harness="codex")

    assert result.code == 0, result.output
    assert "先把会员的问题解决" in result.output, result.output


def test_读不到输入_输入不是_JSON_缺字段_监工都安静退出(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    """宿主哪天改了输入的写法，监工也不能妨碍会员正常对话——退出码必须是 0，一个字都不说。"""
    for raw in (b"", "这不是 JSON".encode("utf-8"), b"{}", b'{"prompt": 123, "cwd": null}'):
        result = run_watch(package, raw=raw, *["--harness", "claude-code"])

        assert result.code == 0, (raw, result.output)
        assert result.output == "", (raw, result.output)


def test_参数写得不对_监工也不出错_绝不拦下会员的话(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    """Claude Code 把退出码 2 当成「拦下这句话」。参数少了、写错了也不能走到那一步，也不能打印用法、甩 traceback。"""
    for args in ([], ["--harness", "不认识的"], ["--harness"]):
        result = run_watch(package, {"cwd": str(package), "prompt": STUCK}, *args)

        assert result.code == 0, (args, result.output)
        assert "用法" not in result.output and "Traceback" not in result.output, (args, result.output)


def test_在_MMB_目录里_一轮结束时最后的话像没做成_拦一下_让_AI_先诊断再收尾(
    package: Path, home: Path, install: Callable[..., RunResult], gates_done: None
) -> None:
    result = turn_ended(package, package, FAILED)

    assert result.code == 0, result.output  # 拦的法子是退出 0 加标准输出上一个 JSON；别的退出码拦不稳
    verdict = json.loads(result.output)  # Claude Code 只认标准输出上单独的一个 JSON 对象
    assert verdict["decision"] == "block", verdict
    assert "诊断" in verdict["reason"] and "解决" in verdict["reason"], verdict
    assert "没能生成逐字稿" not in result.output, result.output  # 不把 AI 的话再复述一遍


def test_在别的地方_只有话里提到了_MMB_才拦(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    elsewhere = tmp_path / "公司网页"

    quiet = turn_ended(package, elsewhere, "爬虫装了三次都失败了。")
    loud = turn_ended(package, elsewhere, "MMB 的安装失败了，还是报错。")

    assert quiet.code == 0 and quiet.output == "", quiet.output  # 跟 MMB 无关的对话：不拦
    assert json.loads(loud.output)["decision"] == "block", loud.output


def test_在别的地方_最后的话里提到了_MMB_已发布_skill_的名字_也拦(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], gates_done: None
) -> None:
    """收尾的判定跟会员那句话共用一套：提到已发布 skill 的名字（以路由表为准）也算跟 MMB 有关。"""
    write_routes(package, ROUTES)
    elsewhere = tmp_path / "公司网页"

    loud = turn_ended(package, elsewhere, "选题的稿子还是没做成，报错了。")
    quiet = turn_ended(package, elsewhere, "选题的稿子已经写好了，放在大脑里。")

    assert loud.code == 0 and json.loads(loud.output)["decision"] == "block", loud.output
    assert quiet.code == 0 and quiet.output == "", quiet.output


def test_一轮结束时_别处的下载或报告失败_不算在说_MMB(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    write_routes(package, ROUTES)
    elsewhere = tmp_path / "公司网页"

    for last in ("依赖下载失败了。", "报告生成失败了。"):
        result = turn_ended(package, elsewhere, last)

        assert result.code == 0 and result.output == "", (last, result.output)


def test_同一轮只拦一次_已经因为收尾提醒续跑过的_不再拦(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    result = turn_ended(package, package, FAILED, stop_hook_active=True)

    assert result.code == 0, result.output
    assert result.output == "", result.output  # 不然 AI 每次想收尾都被拦，来回拉锯


def test_做成了_或者只是提到了之前的报错_不拦(
    package: Path, home: Path, install: Callable[..., RunResult], gates_done: None
) -> None:
    """做成了的时候也会提到报错：说「假如」「之前」「以后不会」的那些不算，拦了就是让 AI 白折腾一轮、会员看着莫名其妙。"""
    for last in (
        DONE,
        "搞定了！之前报错是因为路径里有空格，现在能用了。",
        "我修好了安装脚本里的问题，现在重新运行就不会报错了。",
        "安装成功了。如果以后运行时出错了，运行 python3 install.py diagnose。",
        "安装失败的问题已经解决了，现在能正常用。",
        "还有一步没做完，等你确认后我再继续。",
        "测试结果：通过 20 条，失败 0 条。",
        # 会员让它跑一条会报错的命令、它照实汇报：事是做完了的（在真实会话里见过这一条被误拦）
        "退出码是 2，没有 traceback：先打印整页用法，最后一行才说明原因。",
        # 它把命令输出原样贴出来，里面有 MMB 自己的用法说明（「只说有变动的和没做成的」）：贴出来的不算它说的话
        "运行完了：退出码是 2，输出原文如下。\n\n```\n安装时还可以加 --quiet：少说话，只说有变动的和没做成的。\n```",
    ):
        result = turn_ended(package, package, last)

        assert result.code == 0 and result.output == "", (last, result.output)


def test_一轮结束时_它只是转述会员的原话_不算它自己说没做成(
    package: Path, home: Path, install: Callable[..., RunResult], gates_done: None
) -> None:
    """诊断 skill 要求它把会员的原话念给会员听；引号里的话里常有「还是不行」「没反应」，那不是 AI 没做成。"""
    for last in (
        "诊断完了。会员的原话是「这个选题功能还是不行」，问题出在账号资料还没初始化。",
        "会员说过『还是报错了』，所以我先查了安装。",
        "你说“怎么又不行了”，我已经把原因查清了。",
    ):
        result = turn_ended(package, package, last)

        assert result.code == 0 and result.output == "", (last, result.output)


def test_一轮结束时_卡在是在解释原因_不算没做成(
    package: Path, home: Path, install: Callable[..., RunResult], gates_done: None
) -> None:
    result = turn_ended(package, package, "卡在账号资料还没初始化，所以先没往下走。")

    assert result.code == 0 and result.output == "", result.output


def test_一轮结束时最后的话像没做成的各种说法_都拦得到(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    for last in (
        FAILED,
        "抱歉，这个环境里没有 ffmpeg，视频没能剪出来。",
        "下载完成。不过自动更新没成功，你可以手动处理。",
        "试过了，还是不行。",
        "抱歉，我无法完成这个任务。",
        "环境里没有 ffmpeg，因此无法运行。",
        "这个脚本在这台机器上运行不了。",
        "没有找到 mmb-nope 这个 skill。",
        "运行安装命令时直接崩了，Traceback (most recent call last): File …",
        "安装命令崩了，输出如下：\n```\nTraceback (most recent call last): File …\n```",
        "Sorry, I wasn't able to finish the export.",
    ):
        result = turn_ended(package, package, last)

        assert result.code == 0 and json.loads(result.output)["decision"] == "block", (last, result.output)


def test_一轮结束时_读不到输入_输入不认识_监工安静退出_本机什么都不留(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    for raw in (b"", "这不是 JSON".encode("utf-8"), b"{}", b'{"stop_hook_active": "yes", "last_assistant_message": 123}'):
        result = run_watch(package, raw=raw, *["--event", "stop"])

        assert result.code == 0 and result.output == "", (raw, result.output)
    assert not (home / ".mmb").exists()
