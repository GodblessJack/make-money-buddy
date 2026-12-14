"""问问：会员问「我接下来该干什么」时，把大脑里的处境摆出来，agent 照路由表指路。

读画像、账号档案、内容记录的阶段、近期日志；大脑还没建（或还没初始化完）时如实说
「还没初始化」，请会员先运行 /mmb-caifang。只读大脑，不改任何文件。

指路本身不是这个脚本做的——它只把处境与「现在真的能用的 skill」摆出来；agent 照
SKILL.md 与路由表（skill 目录里的 routes.md）去指。还没做出来的 skill 如实说还没上线，
绝不指过去——不做「说谎的路由器」（规格书 Testing Decisions）。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import brain
from .links import show
from .manifest import published

# 内容记录住的目录：大脑里除账号档案（单独摆）、工作日志（单独摆）与资料（从飞书读进来的原文件，
# 没有「阶段」，不是内容记录——见 CONTEXT.md）之外的各目录。以后大脑加了新的内容记录目录，自动算进来。
# 逐字稿目录的笔误旧名（zhuzigao，还没改名的时候）也读：改名是采访建目录、逐字稿保存或定稿时做的事，问问自己不动大脑。
RECORD_DOMAINS = tuple(
    domain
    for domain in (*brain.DOMAINS, brain.TYPO_DOMAIN)
    if domain not in ("zhanghao", "log", "ziliao", "xiangmu")
)

# 近期日志摆这么几条，新的在前。
LOG_LIMIT = 10

USAGE = (
    "用法：python3 wenwen.py    把会员现在的处境摆出来（画像、账号档案、内容记录的阶段、近期日志），\n"
    "                          好指出下一步该用哪个 skill。\n"
    "\n"
    "选项：\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """问问脚本的参数；写错参数时的提示也是中文的。"""
    from .usage import Parser

    parser = Parser(prog="python3 wenwen.py", usage_text=USAGE, entry="python3 wenwen.py")
    return parser.parse_args(argv)


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。不指路，也不替他建大脑。"""
    return (
        "MMB 问问：大脑还没初始化——还没有这位会员的画像和账号档案，没法按他的处境指路。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），"
        "做完再来问接下来该干什么。\n"
        "现在不要指路，也不要替他建大脑。"
    )


def records(root: Path) -> list[str]:
    """大脑里的内容记录：每个目录里有哪些页面，标了阶段或状态的就摆出来，没标的列个名。

    选题页另外把「参考对标」与「关联报告」两项也摆出来——那是选题跟拆解报告之间的关联，
    问问（以及将来的复盘）要靠它找到证据。别的目录的摆法不变。
    """
    lines: list[str] = []
    for domain in RECORD_DOMAINS:
        spot = root / domain
        if not spot.is_dir():
            continue
        for page in sorted(spot.glob("*.md")):
            if domain == "xuanti":
                title = brain.read_field(page, "标题")
                status = brain.read_field(page, "状态")
                where = f"xuanti/{page.name}" + (f"《{title}》" if title else "")
                line = f"  {where}：状态「{status or '没标'}」"
                if references := brain.read_field(page, "参考对标"):
                    line += f"；参考对标 {references}"
                if reports := brain.read_field(page, "关联报告"):
                    line += f"；关联报告 {reports}"
                lines.append(line)
                continue
            stage = brain.read_field(page, "阶段")
            where = f"{domain}/{page.name}"
            lines.append(f"  {where}：阶段「{stage}」" if stage else f"  {where}（没标阶段）")
    return lines


def situation(home: Path, repo: Path) -> str:
    """把会员现在的处境摆给 agent：画像、账号档案、内容记录的阶段、近期日志，和现在真的能用的 skill。"""
    root = brain.folder(home)
    _, names = published(repo)
    usable = "、".join(names) or "（清单读不出来，一个都指不了——照实跟会员说，并让他运行诊断）"
    pages = records(root)
    entries = brain.recent_log_entries(home, LOG_LIMIT)
    parts = [
        "MMB 问问：这位会员做过初始化。下面是他现在的处境——照它回答「我接下来该干什么」。",
        "",
        f"画像（{show(root / 'USER.md')}）：",
        "",
        brain.current_truth(root / "USER.md", 1500),
        "",
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）：",
        "",
        brain.current_truth(root / brain.ACCOUNT_PAGE, 1000),
        "",
        "内容记录的阶段：",
    ]
    parts += pages or ["  （大脑里还没有内容记录：选题、逐字稿、视频都还没有页面）"]
    parts += ["", f"近期日志（{show(root / 'log')}/，新的在前）："]
    parts += [f"  - {entry}" for entry in entries] or ["  （还没有工作日志）"]
    parts += [
        "",
        "现在真的能用的 skill——只准指这些，别的一律「还没上线」、绝不能指过去：",
        f"  {usable}",
        "",
        "接下来（照 SKILL.md 做）：",
        "- 指路之前，先读本 skill 目录里的 routes.md（路由表）：每个 skill 管什么、什么时候用。",
        "- 会员的想法还没定（不知道拍什么、要不要做）：不硬指路，交回采访——让他运行 /mmb-caifang。",
        "- 会员的需求还不清楚、或一句话里想同时做好几件事：先照本 skill 目录里 references/funnel.md 的"
        "「五问澄清漏斗」问清再指——五问是整件事的提问预算，不是问卷；上面摆出的大脑状态与素材里已有的答案"
        "绝不重问；一次只问一个，每题带推荐答案；最多五问；绝不向会员暴露内部引擎名（苍述、OpenFilm、HyperFrames）。",
        "- 会员问自己数据的事（「我赞藏比最高的是哪条」）：不用指给别人，翻大脑里上面这些页面照实回答；"
        "大脑里没有的，如实说还没有记录。",
    ]
    return "\n".join(parts)


def run(repo: Path, home: Path, argv: list[str]) -> int:
    """问问的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        parse_args(argv)
        said = situation(home, repo) if brain.initialized(home) else not_initialized()
    except (brain.BrainError, OSError) as error:
        print(f"问题：读大脑时出了问题（{error}）。看看家目录是不是有读取权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：问问出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
