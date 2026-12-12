"""命令行参数：用法说明、解析，以及写错参数时的提示——全部用中文。

argparse 自带的那套是英文的，有没有中文翻译取决于会员机器上的 locale，靠不住，所以自己写。
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

from . import harnesses as harness_table


def parse_target(value: str) -> tuple[str, Path]:
    """解析 --target 的值：宿主=目录。"""
    key, separator, directory = value.partition("=")
    known = [harness.key for harness in harness_table.HARNESSES]
    if not separator or key not in known or not directory.strip():
        raise argparse.ArgumentTypeError(f"要写成「宿主=目录」，宿主可以写：{'、'.join(known)}。收到的是：{value}")
    return key, Path(directory.strip()).expanduser()


def add_target_option(parser: argparse.ArgumentParser, dest: str) -> None:
    """--target 写在子命令前后都认。"""
    parser.add_argument(
        "--target",
        action="append",
        default=[],
        type=parse_target,
        dest=dest,
        metavar="宿主=目录",
        help="让某个宿主到指定目录找 skill，可以重复写",
    )


TARGET_LINE = "  --target 宿主=目录    让某个宿主到指定目录找 skill，可以重复写；写一次就一直有效\n"
HELP_LINE = "  -h, --help            看这份用法说明\n"

USAGE = (
    "用法：python3 install.py                   安装或更新（不带子命令就是它）\n"
    "      python3 install.py check             自检：逐个宿主核对链接\n"
    "      python3 install.py unlink            卸载：移除 MMB 建立的链接与自动同步\n"
    "      python3 install.py diagnose          诊断：查清 MMB 为什么不顺（只读不改）\n"
    "      python3 install.py feedback          把诊断结论发给 MMB 团队（会员同意之后才用）\n"
    "      python3 install.py watch             监工的入口：AI 软件自动调用，不用自己运行\n"
    "      python3 install.py update [--check]  升级：从 GitHub 拉取新版本并重新链接\n"
    "      python3 install.py workbench         打开工作台：逐字稿与报告都在里面看\n"
    "      python3 install.py gbrain [--check]  装可选的大脑检索（gbrain）：先问你，装不上照常纯文件模式\n"
    "\n"
    "选项（写在子命令前后都行）：\n"
    f"{TARGET_LINE}"
    f"{HELP_LINE}"
    "\n"
    "安装时还可以加 --quiet：少说话，只说有变动的和没做成的（git pull 之后的自动同步用的就是它）。\n"
)
LINK_USAGE = (
    "用法：python3 install.py link [--quiet] [--target 宿主=目录]\n"
    "安装或更新（不带子命令就是它）。\n"
    "\n"
    "选项：\n"
    "  --quiet               少说话：只说有变动的和没做成的\n"
    f"{TARGET_LINE}"
    f"{HELP_LINE}"
)
CHECK_USAGE = (
    "用法：python3 install.py check [--target 宿主=目录]\n"
    "自检：逐个宿主核对链接。\n"
    "\n"
    "选项：\n"
    f"{TARGET_LINE}"
    f"{HELP_LINE}"
)
UNLINK_USAGE = (
    "用法：python3 install.py unlink [--target 宿主=目录]\n"
    "卸载：移除 MMB 建立的链接与自动同步。\n"
    "\n"
    "选项：\n"
    f"{TARGET_LINE}"
    f"{HELP_LINE}"
)
DIAGNOSE_USAGE = (
    "用法：python3 install.py diagnose        [--target 宿主=目录]\n"
    "诊断：列出这台机器的环境、安装自检，和最近跟 MMB 有关的对话摘要。只读，不改任何东西。\n"
    "在 AI 软件里说「诊断」就会走到这里，一般不用自己运行。\n"
    "\n"
    "选项：\n"
    f"{TARGET_LINE}"
    f"{HELP_LINE}"
)

FEEDBACK_USAGE = (
    "用法：python3 install.py feedback --file 结论文件\n"
    "      python3 install.py feedback --install\n"
    "      python3 install.py feedback\n"
    "把一份诊断结论发给 MMB 团队——会员看过、同意之后才用。不带参数时，把以前没发出去的补发。\n"
    "\n"
    "选项：\n"
    "  --file 结论文件       一份诊断结论（JSON）：kind、category、trigger、harness、feature、\n"
    "                        problem、cause、suggestion、quotes\n"
    "  --install             把最近一次安装没做成的问题发给团队（会员运行它就是同意）\n"
    f"{HELP_LINE}"
)

UPDATE_USAGE = (
    "用法：python3 install.py update           升级：从 GitHub 拉取新版本，并重新链接\n"
    "      python3 install.py update --check   只查不升：看 GitHub 上有没有新版本\n"
    "\n"
    "查的时候只问 GitHub 一个问题，不改动你的仓库，也不碰你没提交的文件。\n"
    "有本地改动、本地提交时升级不会进行，它们原样留着。\n"
    f"{HELP_LINE}"
)

WORKBENCH_USAGE = (
    "用法：python3 install.py workbench [--port 端口] [--no-open]\n"
    "打开工作台：在这台电脑上起一个只给自己看的本地服务，并把浏览器打开。\n"
    "逐字稿、报告都在左边的菜单里；关掉它：回到这个窗口按 Ctrl+C。\n"
    "\n"
    "选项：\n"
    "  --port 端口           用这个端口（默认 8765；被占了会挨着往后试）\n"
    "  --no-open             只起服务，不打开浏览器\n"
    f"{HELP_LINE}"
)

GBRAIN_USAGE = (
    "用法：python3 install.py gbrain            让大脑有检索：检测 gbrain，没有就问你一句要不要装\n"
    "      python3 install.py gbrain --check    只看状态：装没装、索引登没登记、自动回写关没关\n"
    "      python3 install.py gbrain --yes      你已经决定要装，不再问一句\n"
    "\n"
    "gbrain 是可选的外部索引层：不装也能用，大脑照常读写 Markdown（纯文件模式）。\n"
    "安装按 MMB 钉住的版本走，要联网；没网、装不上、超时都自动降级，不卡死。\n"
    "自动回写（ambient writeback）默认关闭，MMB 不会替你打开。\n"
    "\n"
    "选项：\n"
    "  --check               只看状态，不改任何东西\n"
    "  --yes                 同意安装，不再问一句\n"
    f"{HELP_LINE}"
)

# 这些参数后面该跟什么样的值：漏了值时顺手告诉会员该怎么写。
VALUE_EXAMPLES = {"--target": "宿主=目录", "--file": "结论文件"}


def missing_value(name: str) -> str:
    """参数后面漏了值时怎么说：知道它该跟什么就写出来，不知道就只说要跟一个值。"""
    example = VALUE_EXAMPLES.get(name)
    return f"参数 {name} 后面要跟一个值" + (f"，写成 {name} {example}" if example else "")


def listed(raw: str) -> str:
    """argparse 列出来的一串选项（'link', 'check'）换成中文的写法（link、check）。"""
    return "、".join(re.findall(r"[^'\s,]+", raw))


# argparse 自己的报错是英文的（3.10 到 3.14 都是这些写法）→ 换成会员看得懂的话
ARGPARSE_ERRORS: tuple[tuple[re.Pattern[str], Callable[..., str]], ...] = (
    (
        re.compile(r"invalid choice: '([^']*)' \(choose from (.*)\)"),
        lambda bad, choices: f"没有「{bad}」这个用法，可以写的是 {listed(choices)}",
    ),
    (re.compile(r"argument (\S+): expected one argument"), missing_value),
    (re.compile(r"unrecognized arguments: (.*)"), lambda extra: f"不认识这个参数：{extra}"),
    (re.compile(r"argument (\S+): (.+)"), lambda name, why: f"参数 {name} 写得不对：{why}"),
)
def ask_for_help(entry: str) -> str:
    """参数写错时，末尾提醒去看用法。entry 是那条命令的写法，例如 python3 install.py。"""
    return f"。不确定怎么写就运行 {entry} -h 看用法"


def explain(message: str, entry: str = "python3 install.py") -> str:
    """把 argparse 的英文报错换成会员看得懂的话；换不了的就说「参数写得不对」并留下原话。"""
    for pattern, chinese in ARGPARSE_ERRORS:
        found = pattern.search(message)
        if found:
            return chinese(*found.groups()) + ask_for_help(entry)
    return f"参数写得不对（系统的说法：{message}）{ask_for_help(entry)}"


class Parser(argparse.ArgumentParser):
    """参数解析器：用法说明和写错参数时的提示都自己写，全部用中文。"""

    def __init__(self, *args: Any, usage_text: str = "", entry: str = "python3 install.py", **kwargs: Any) -> None:
        kwargs["add_help"] = False  # -h 由这里加，它打出来的才是自己的用法说明
        super().__init__(*args, **kwargs)
        self.usage_text = usage_text
        self.entry = entry
        self.add_argument("-h", "--help", action="help", help="看这份用法说明")

    def format_usage(self) -> str:
        return self.usage_text

    def format_help(self) -> str:
        return self.usage_text

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, f"\n{self.prog}：{explain(message, self.entry)}\n")


def build_parser() -> Parser:
    """安装命令的参数。"""
    parser = Parser(prog="python3 install.py", usage_text=USAGE)
    add_target_option(parser, "target_before")
    # --quiet 跟 --target 一样，写在子命令前后都认
    parser.add_argument("--quiet", action="store_true", dest="quiet_before", help="少说话：只说有变动的和没做成的")
    subcommands = parser.add_subparsers(dest="command")
    link_command = subcommands.add_parser("link", usage_text=LINK_USAGE, help="安装或更新（不带子命令时就是它）")
    link_command.add_argument("--quiet", action="store_true", help="少说话：只说有变动的和没做成的")
    add_target_option(link_command, "target_after")
    check_command = subcommands.add_parser("check", usage_text=CHECK_USAGE, help="自检：逐个宿主核对链接")
    add_target_option(check_command, "target_after")
    unlink_command = subcommands.add_parser("unlink", usage_text=UNLINK_USAGE, help="卸载：移除 MMB 建立的链接与自动同步")
    add_target_option(unlink_command, "target_after")
    diagnose_command = subcommands.add_parser("diagnose", usage_text=DIAGNOSE_USAGE, help="诊断：查清 MMB 为什么不顺（只读不改）")
    add_target_option(diagnose_command, "target_after")
    feedback_command = subcommands.add_parser(
        "feedback", usage_text=FEEDBACK_USAGE, help="把诊断结论发给 MMB 团队（会员同意之后才用）"
    )
    feedback_command.add_argument("--file", metavar="结论文件", help="一份诊断结论（JSON）")
    feedback_command.add_argument("--install", action="store_true", help="把最近一次安装没做成的问题发给团队")
    update_command = subcommands.add_parser("update", usage_text=UPDATE_USAGE, help="升级：从 GitHub 拉取新版本并重新链接")
    update_command.add_argument("--check", action="store_true", help="只查不升：看 GitHub 上有没有新版本")
    workbench_command = subcommands.add_parser("workbench", usage_text=WORKBENCH_USAGE, help="打开工作台：逐字稿与报告都在里面看")
    workbench_command.add_argument("--port", type=int, default=None, metavar="端口", help="用这个端口（默认 8765）")
    workbench_command.add_argument("--no-open", action="store_true", help="只起服务，不打开浏览器")
    gbrain_command = subcommands.add_parser("gbrain", usage_text=GBRAIN_USAGE, help="让大脑有检索：可选安装 gbrain")
    gbrain_command.add_argument("--check", action="store_true", help="只看状态，不改任何东西")
    gbrain_command.add_argument("--yes", action="store_true", help="同意安装，不再问一句")
    return parser
