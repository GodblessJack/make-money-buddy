"""安装命令：把全部已发布 skill 链接进各宿主的 skills 目录，并开启 git pull 后的自动同步。

只用 Python 标准库，提示全部是中文——会员 clone 仓库后要能直接运行。
"""

from __future__ import annotations

import json
import os
import platform
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from . import REPO, feedback as feedback_command, growth as growth_command, harnesses as harness_table, hosthooks
from . import setup as setup_command
from . import update as update_command
from .diagnose import collect, render
from .hook import hook_command, hook_spot, read_hook_status, set_up_hook
from .links import (
    BACKUP_ROOT,
    current_target,
    is_link,
    links_in,
    make_dir_link,
    move_to_backup,
    reason,
    remove_link,
    resolves_to,
    show,
)
from .manifest import PackageError, Skill, read_manifest_skills, read_version
from .report import Problem, Report
from .usage import build_parser, entry_command

# 会员用 --target 指定的宿主目录记在家目录下的这里：下次安装、自检、卸载就不用再写一遍。
TARGETS_FILE = Path(".mmb") / "targets.json"


def configure_stdio() -> None:
    """输出统一用 UTF-8，遇到写不出来的字符也不让命令崩掉。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def places(overrides: Mapping[str, Path] | None = None) -> list[harness_table.Target]:
    """全部落点：各宿主在这台会员机器上的 skills 目录。"""
    return harness_table.targets(Path.home(), overrides)


def link_problem(destination: Path, source: Path) -> str:
    """destination 这个位置上的 skill 链接有什么问题；没问题返回空字符串。"""
    if resolves_to(destination, source):
        return ""
    if not os.path.lexists(destination):
        return "还没链接"
    if is_link(destination):
        pointing = current_target(destination)
        if pointing and not destination.exists():
            return f"链接已失效（它指向 {show(Path(pointing))}）。仓库目录是不是挪过位置？"
        return f"链接指向别处（{show(Path(pointing)) if pointing else '未知位置'}），不是当前这个仓库"
    return "放的是一个真实目录，不是链接——它的内容不会跟着仓库更新"


def make_way(destination: Path, backup_dir: Path, names: str, report: Report) -> bool:
    """destination 这个位置上已有的东西让开，好放新的链接；让不开时记下问题并返回 False。"""
    if not is_link(destination):
        # 真实目录是会员的东西：挪到备份处，绝不删
        try:
            backup = move_to_backup(destination, backup_dir)
        except OSError as error:
            # 会员的东西一样没少，只是这次没法给它让位
            report.problems.append(
                Problem(
                    f"{names}：{destination.name} 的位置上已有一个真实目录，挪不进备份处"
                    f" {show(backup_dir.parent)}（{reason(error)}）——没有动它，这个 skill 先没链接",
                    "看看家目录是不是没有写入权限，或者 ~/.mmb-backup 被别的文件占着；处理之后重新运行一次安装命令。",
                )
            )
            return False
        report.changes.append(f"{names}：已有一个同名的真实目录，没有删，挪到了 {show(backup)}")
        return True
    # 链接不是会员的数据（比如指向搬家前的仓库），原地换掉即可
    try:
        remove_link(destination)
    except OSError as error:
        report.problems.append(
            Problem(
                f"{names}：{destination.name} 的旧链接换不掉（{reason(error)}）",
                "看看这个位置是不是没有写入权限；处理之后重新运行一次安装命令。",
            )
        )
        return False
    return True


def remembered_targets() -> tuple[dict[str, Path], str]:
    """会员以前用 --target 指定的宿主目录。

    返回（目录表，需要会员知道的一句话）。没有记录时目录表为空；记录读不懂时目录表也为空，
    那句话说明这次只按命令行上写的来。
    """
    path = Path.home() / TARGETS_FILE
    if not path.is_file():
        return {}, ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in data.items()
        ):
            raise ValueError("内容应该是由宿主短名到目录组成的键值对")
        return {key: Path(value) for key, value in data.items()}, ""
    except (OSError, ValueError) as error:
        return {}, f"你以前用 --target 指定的目录记在 {show(path)}，但这个文件读不懂，这次只按命令行上写的来"


def forget_targets(report: Report) -> None:
    """卸载之后，会员用 --target 指过的目录也就不用再记了。"""
    path = Path.home() / TARGETS_FILE
    if not path.is_file():
        return
    try:
        path.unlink()
    except OSError as error:
        report.notes.append(f"你用 --target 指过的目录记在 {show(path)}，没删掉（{reason(error)}）——可以手工删掉它")
        return
    try:
        path.parent.rmdir()  # 目录空了就一并收走；里面还有别的东西就留着
    except OSError:
        pass


def remember_targets(overrides: Mapping[str, Path], report: Report) -> None:
    """把会员用 --target 指定的宿主目录记下来，下次不用再写；记不住就只说一声，不影响这次安装。"""
    if not overrides:
        # 这次一个都没指定：留着的那份记录要么读不懂、要么已经作废
        forget_targets(report)
        return
    path = Path.home() / TARGETS_FILE
    wanted = json.dumps({key: os.fspath(value) for key, value in overrides.items()}, ensure_ascii=False) + "\n"
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == wanted:
            return  # 已经记着了（git pull 之后的自动同步每次都会走到这里）
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(wanted, encoding="utf-8")
    except OSError as error:
        report.notes.append(
            f"你用 --target 指定的目录没记住（{reason(error)}）：下次安装、自检、卸载时要再写一遍 --target"
        )


def retire_previous(previous: Mapping[str, Path], overrides: Mapping[str, Path], report: Report) -> None:
    """会员把某个宿主指到新位置之后，老位置里由本仓库链接过去的旧链接清掉。"""
    still_used = {os.path.normcase(os.fspath(target.path)) for target in places(overrides)}
    for key, old in previous.items():
        new = overrides.get(key)
        old_dir = Path(os.path.abspath(os.path.expanduser(old)))
        if new is None or harness_table.same_location(old_dir, new) or os.path.normcase(os.fspath(old_dir)) in still_used:
            continue
        harness = next(harness for harness in harness_table.HARNESSES if harness.key == key)
        for entry in links_in(old_dir):
            # 只清本仓库链接过去的；指向别处的、会员自己的东西都不碰
            if not Path(os.path.realpath(entry)).is_relative_to(REPO):
                continue
            said = f"{harness.name}：skill 目录改到了 {show(new)}，老位置 {show(old_dir)} 里的旧链接 {entry.name}"
            try:
                remove_link(entry)
            except OSError as error:
                report.problems.append(
                    Problem(
                        f"{said} 没清掉（{reason(error)}）",
                        "可以手工删掉这个链接；它只指向仓库里的 skill 目录，删了不影响别的。",
                    )
                )
                continue
            report.changes.append(f"{said} 已清掉")


def sync(target: harness_table.Target, skills: list[Skill], stamp: str, report: Report) -> None:
    """让 target 这个目录里的链接与已发布 skill 一致。"""
    names = "、".join(harness.name for harness in target.harnesses)
    try:
        target.path.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        report.problems.append(
            Problem(
                f"{names}：用不了目录 {show(target.path)}（{reason(error)}），这个宿主先跳过",
                "看看这个位置是不是被别的文件占着、或者没有写入权限；处理之后重新运行一次安装命令。",
            )
        )
        return
    keep = {skill.name for skill in skills}
    try:
        for entry in links_in(target.path):
            # 新版本里下架、改名或挪出职能桶的 skill：清掉它留下的旧链接。只碰链接，不碰会员的真实目录。
            if entry.name not in keep:
                remove_link(entry)
                report.changes.append(f"{names}：已清掉下架 skill 的旧链接 {entry.name}")
    except OSError as error:
        report.problems.append(
            Problem(
                f"{names}：清不掉下架 skill 的旧链接（{reason(error)}）",
                "看看这个位置是不是没有写入权限；处理之后重新运行一次安装命令。",
            )
        )
    for skill in skills:
        source = REPO / skill.relative
        destination = target.path / skill.name
        if resolves_to(destination, source):
            continue  # 已经指向仓库，git pull 之后内容自然是新的
        if os.path.lexists(destination):
            backup_dir = Path.home() / BACKUP_ROOT / stamp / target.label
            if not make_way(destination, backup_dir, names, report):
                continue
        try:
            make_dir_link(source, destination)
        except OSError as error:
            report.problems.append(
                Problem(
                    f"{names}：{skill.name} 没链接上（{reason(error)}）",
                    "看看这个位置是不是被别的文件占着、或者没有写入权限；处理之后重新运行一次安装命令。",
                )
            )
            continue
        report.changes.append(f"{names}：已链接 {skill.name}")


def link(
    skills: list[Skill], overrides: Mapping[str, Path] | None = None, previous: Mapping[str, Path] | None = None
) -> Report:
    """把 skill 链接进每个宿主的 skills 目录，并开启 git pull 后的自动同步。

    previous 是会员上次安装时用 --target 指过的目录：这次换了地方的，老位置里的旧链接要清掉。
    """
    overrides = overrides or {}
    previous = previous or {}
    report = Report()
    # 监工只装进会员已经在用的 AI 软件：得赶在链接替它们建目录之前看一眼哪些在用
    in_use = {harness.key for harness in harness_table.HARNESSES if (Path.home() / harness.home_subdir).is_dir()}
    present: list[Skill] = []
    for skill in skills:
        if (REPO / skill.relative / "SKILL.md").is_file():
            present.append(skill)
        else:
            report.problems.append(
                Problem(
                    f"清单里有 {skill.name}，但仓库里找不到它（{skill.relative.as_posix()}/SKILL.md 不存在）",
                    "仓库可能没下载完整。在仓库目录里运行 git pull；还不行就重新 clone 仓库，再运行一次安装命令。",
                )
            )
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    for target in places(overrides):
        sync(target, present, stamp, report)
    retire_previous(previous, overrides, report)
    set_up_hook(hook_command(dict(overrides)), report)
    hosthooks.set_up(REPO, in_use, report)
    remember_targets(overrides, report)
    return report


def unverified_notice(overrides: Mapping[str, Path] | None = None) -> str:
    """给「目录位置没核实过」的宿主的一句话说明；都核实过则返回空字符串。"""
    unverified: list[str] = []
    for target in places(overrides):
        names = [harness.name for harness in target.harnesses if not harness.verified]
        if names:
            unverified.append(f"{'、'.join(names)}（现在放在 {show(target.path)}）")
    if not unverified:
        return ""
    return (
        f"注意：{'、'.join(unverified)}的 skill 目录位置未核实——我们没能从官方文档确认，"
        "目前是按社区资料放的。如果在这些宿主里看不到 MMB 的 skill，请把这个情况反馈给我们。"
    )


def tell(problem: Problem) -> None:
    """把一件没做成的事连同修复方法说给会员听。"""
    print(f"问题：{problem.text}")
    print(f"修复方法：{problem.fix}")


def send_install_problem() -> str:
    """安装没做成时，告诉会员怎么把这次的问题发给团队（按这台电脑的系统写命令）。"""
    return f"想把这次安装的问题告诉 MMB 团队？运行 {entry_command('feedback --install')}（你运行它就是同意）"


def print_report(report: Report, skills: list[Skill], overrides: Mapping[str, Path] | None = None, quiet: bool = False) -> None:
    """把这次运行里发生的事说给会员听。quiet 时只说有变动的、要留意的、没做成的。"""
    if quiet:
        for line in report.changes + report.notes:
            print(line)
        for problem in report.problems:
            print(f"问题：{problem.text}。修复方法：{problem.fix}")
        if report.problems:
            print(send_install_problem())
        return
    if skills:
        count = len(harness_table.HARNESSES)
        print(f"Make Money Buddy：{len(skills)} 个已发布 skill，{count} 个宿主。")
    else:
        print("Make Money Buddy：当前版本还没有已发布的 skill，没有东西需要链接。")
    if report.changes:
        print("本次变动：")
        for line in report.changes:
            print(f"  {line}")
    for line in report.notes:
        print(line)
    for problem in report.problems:
        tell(problem)
    notice = unverified_notice(overrides)
    if notice:
        print(notice)
    if report.problems:
        print(f"有 {len(report.problems)} 处没做成，见上面的修复方法。")
        print(send_install_problem())
    else:
        print("装好了。")


def remember_install(report: Report, overrides: Mapping[str, Path] | None) -> None:
    """装完之后：有没做成的事就把它记下来，会员可以用 `feedback --install` 发给团队；都做成了就把上次的记录清掉。

    只是留个底：记不住、清不掉都不影响这次安装。
    """
    path = Path.home() / feedback_command.LAST_INSTALL_FILE
    if not report.problems:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return
    wanted = (
        json.dumps(
            {
                "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "version": read_version(REPO),
                "python": platform.python_version(),
                "harnesses": [harness.name for target in places(overrides) for harness in target.harnesses],
                "problems": [{"text": problem.text, "fix": problem.fix} for problem in report.problems],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(wanted, encoding="utf-8")
    except OSError:
        pass


@dataclass(frozen=True)
class HarnessStatus:
    """自检时一个宿主的情况。"""

    harness: harness_table.Harness
    skills_dir: Path
    failures: tuple[tuple[Skill, str], ...]  # 出问题的 skill，以及它的问题


def remove_our_links(target: harness_table.Target, report: Report) -> None:
    """移除 target 这个目录里由 MMB 建立的链接：名字是 MMB skill 的样子、并且本身是链接。"""
    names = "、".join(harness.name for harness in target.harnesses)
    for entry in links_in(target.path):
        try:
            remove_link(entry)
        except OSError as error:
            report.problems.append(
                Problem(
                    f"{names}：{entry.name} 没移除掉（{reason(error)}）",
                    "看看这个位置是不是没有写入权限；处理之后重新运行一次卸载命令。",
                )
            )
            continue
        report.changes.append(f"{names}：已移除 {entry.name}")


def unlink(overrides: Mapping[str, Path] | None = None) -> Report:
    """卸载：移除 MMB 建立的全部链接与自动同步钩子。不读清单，清单坏了也能卸载。"""
    report = Report()
    for target in places(overrides):
        remove_our_links(target, report)
    spot = hook_spot()
    if spot.path is not None and read_hook_status(spot).on:
        try:
            spot.path.unlink()
        except OSError as error:
            report.problems.append(
                Problem(
                    f"自动同步钩子 {show(spot.path)} 没移除掉（{reason(error)}）",
                    "可以手工删掉这个文件；它只负责 git pull 之后自动同步 skill 链接。",
                )
            )
        else:
            report.changes.append("已移除自动同步钩子")
    hosthooks.take_down(report)
    forget_targets(report)
    return report


def print_unlink(report: Report) -> None:
    """把卸载的结果说给会员听。"""
    print("Make Money Buddy：卸载。")
    for line in report.changes:
        print(f"  {line}")
    for line in report.notes:
        print(line)
    for problem in report.problems:
        tell(problem)
    if report.problems:
        print(f"有 {len(report.problems)} 处没卸载干净，见上面的修复方法。")
    else:
        print("卸载好了。仓库本身没有动，不想要了可以直接删掉仓库目录。")


def inspect(skills: list[Skill], overrides: Mapping[str, Path] | None = None) -> list[HarnessStatus]:
    """逐个宿主看每个已发布 skill 的链接。"""
    statuses: list[HarnessStatus] = []
    for target in places(overrides):
        failures: list[tuple[Skill, str]] = []
        for skill in skills:
            problem = link_problem(target.path / skill.name, REPO / skill.relative)
            if problem:
                failures.append((skill, problem))
        for harness in target.harnesses:
            statuses.append(HarnessStatus(harness, target.path, tuple(failures)))
    return statuses


def check(skills: list[Skill], overrides: Mapping[str, Path] | None = None) -> int:
    """自检：把每个宿主的情况、三道闸的真实状态列出来，返回退出码。"""
    statuses = inspect(skills, overrides)
    if skills:
        print(f"Make Money Buddy 自检：{len(skills)} 个已发布 skill，{len(statuses)} 个宿主。")
    else:
        print("Make Money Buddy 自检：当前版本还没有已发布的 skill，没有东西需要自检。")
    for status in statuses:
        mark = "已核实" if status.harness.verified else "未核实"
        if not skills:
            state = "无需链接"
        else:
            good = len(skills) - len(status.failures)
            state = f"{good}/{len(skills)} 正常" if not status.failures else f"{good}/{len(skills)} 有问题"
        print(f"  {status.harness.name:<18}{show(status.skills_dir):<24}{mark}  {state}")
        for skill, problem in status.failures:
            print(f"      {skill.name} {problem}")
    hook = read_hook_status(hook_spot())
    if hook.on:
        print("自动同步（git pull 之后）：已开启")
    else:
        print(f"自动同步（git pull 之后）：未开启——{hook.detail}")
    print(growth_command.status_line(Path.home()))
    # 监工在不在只是告知，不算安装问题
    for line in hosthooks.status_lines(REPO):
        print(line)
    gate_lines, gates_missing = setup_command.check_lines(Path.home())
    for line in gate_lines:
        print(line)
    total = sum(len(status.failures) for status in statuses)
    if gates_missing:
        print("初始化三道闸没走过：依赖没装、全量扫描没做，skill 用起来会缺东西。")
        print(f"修复方法：运行 {entry_command('setup')}，它会把缺的依赖装上、把五路来源都扫一遍。")
        total += 1
    if total:
        print(f"发现 {total} 处问题。")
        if total != gates_missing:
            print(f"修复方法：在仓库目录里重新运行 {entry_command()}。")
        return 1
    print("全部正常。")
    return 0


def selfcheck_lines(skills: list[Skill], overrides: Mapping[str, Path] | None = None, broken: str = "") -> list[str]:
    """自检的摘要，给诊断用：一行一条，有问题就写明是哪个宿主、哪个 skill、什么问题。

    broken 是清单读不出来的原因：那时没法自检，就只说一句——不能说成「没有已发布的 skill」。
    """
    lines: list[str] = []
    if broken:
        lines.append(f"清单读不出来（{broken}）：没法自检")
    for status in ([] if broken else inspect(skills, overrides)):
        if not skills:
            lines.append(f"{status.harness.name}：当前版本没有已发布的 skill")
        elif not status.failures:
            lines.append(f"{status.harness.name}：{len(skills)} 个 skill 都正常")
        else:
            lines += [f"{status.harness.name}：{skill.name} {problem}" for skill, problem in status.failures]
    lines += hosthooks.status_lines(REPO)
    hook = read_hook_status(hook_spot())
    lines.append("自动同步（git pull 之后）：已开启" if hook.on else f"自动同步（git pull 之后）：未开启——{hook.detail}")
    lines.append(growth_command.status_line(Path.home()))
    lines.append(setup_command.status_line(Path.home()))
    return lines


def diagnose(overrides: Mapping[str, Path] | None = None) -> int:
    """诊断的第一步：列出这台机器的环境、安装自检，和最近跟 MMB 有关的对话摘要。只读，不改任何东西。

    清单坏了也要能诊断——那本身就是值得诊断的问题。
    """
    broken = ""
    try:
        skills = read_manifest_skills(REPO)
    except PackageError as error:
        broken = str(error)
        skills = []
    digest = collect(Path.home(), REPO)
    print(render(digest, read_version(REPO), selfcheck_lines(skills, overrides, broken)))
    return 0


def main(argv: list[str] | None = None) -> int:
    """安装命令的入口：解析参数，返回退出码。

    监工的入口（watch）不在这里：它每收到会员的一句话就跑一次，install.py 赶在加载这一套之前就把它转走了。
    """
    configure_stdio()
    given = sys.argv[1:] if argv is None else argv
    parser = build_parser()
    args = parser.parse_args(given)
    if args.command is None:
        args = parser.parse_args([*given, "link"])
    # 命令行上写的 --target 优先；没写的，用会员以前用 --target 指过的目录
    saved, notice = remembered_targets()
    overrides: dict[str, Path] = {**saved, **dict([*args.target_before, *getattr(args, "target_after", [])])}
    if args.command == "unlink":
        # 卸载不依赖清单：清单坏了也要能把链接清掉
        report = unlink(overrides)
        if notice:
            report.notes.append(notice)
        print_unlink(report)
        return 1 if report.problems else 0
    if args.command == "feedback":
        return feedback_command.run(REPO, Path.home(), args.file, args.install)
    if args.command == "diagnose":
        if notice:
            print(notice)
        return diagnose(overrides)
    if args.command == "workbench":
        # 工作台不依赖清单，也不动链接：起服务、打开浏览器，直到会员按 Ctrl+C
        from . import workbench as workbench_command

        return workbench_command.run(REPO, Path.home(), args.port, bool(args.no_open), notice=None)
    try:
        skills = read_manifest_skills(REPO)
    except PackageError as error:
        return broken_manifest(error, overrides)
    if args.command == "check":
        if notice:
            print(notice)
        return check(skills, overrides)
    if args.command == "setup":
        if notice:
            print(notice)
        return run_setup()
    if args.command == "update":
        # 升级的最后一步就是再安装一遍：新版本拉下来之后重新链接
        return update_command.run(REPO, bool(args.check), lambda: install_again(overrides, saved, notice))
    # --quiet 写在 link 前后都算：子命令解析时会用自己的默认值盖掉前面那一个，所以两个都看
    return install_again(overrides, saved, notice, quiet=bool(getattr(args, "quiet_before", False) or getattr(args, "quiet", False)))


def broken_manifest(error: PackageError, overrides: Mapping[str, Path]) -> int:
    """清单读不出来：说清怎么回事、该怎么办，退出码 1。卸载与诊断不走这里——清单坏了它们也要能跑。"""
    print(f"Make Money Buddy：{error}")
    fix = "确认你是在完整的 Make Money Buddy 仓库目录里运行；必要时重新 clone 仓库。"
    print(f"修复方法：{fix}")
    report = Report()
    report.problems.append(Problem(str(error), fix))
    remember_install(report, overrides)
    print(send_install_problem())
    return 1


def run_setup() -> int:
    """`install.py setup`：强制重跑三道闸的前两道（装齐依赖、五路扫描），把每一路结论说给会员听。"""
    print("Make Money Buddy：初始化——装齐依赖并做全量扫描。")
    report = setup_command.run(Path.home(), REPO, force=True)
    for line in report.lines:
        print(f"  {line}")
    if setup_command.pending(Path.home()):
        print("还有没走完的，见上面。「采访」要在你的 AI 软件里运行 /mmb-caifang 完成。")
    else:
        print("初始化三道闸都走完了。")
    return 0


def install_again(overrides: Mapping[str, Path], saved: Mapping[str, Path], notice: str, quiet: bool = False) -> int:
    """安装或更新：链接 skill、开自动同步、装监工，再把这次运行里发生的事说给会员听。

    每次都重新读清单：升级之后要以新版本的清单为准——新增的 skill 链上，下架的拆掉。
    装完当场自动跑初始化的前两道闸：装齐依赖（真跑探针）、五路来源全量扫描，结果盖在 ~/.mmb/setup.json。
    """
    try:
        skills = read_manifest_skills(REPO)
    except PackageError as error:
        return broken_manifest(error, overrides)
    report = link(skills, overrides, previous=saved)
    if notice:
        report.notes.append(notice)
    print_report(report, skills, overrides, quiet=quiet)
    remember_install(report, overrides)
    if quiet:
        # git pull 之后的自动同步：安静把三道闸补齐（已有结论就不重扫），不多说话
        setup_command.run(Path.home(), REPO)
    else:
        print("初始化三道闸：装齐依赖并做全量扫描……")
        outcome = setup_command.run(Path.home(), REPO)
        for line in outcome.lines:
            print(f"  {line}")
    return 1 if report.problems else 0
