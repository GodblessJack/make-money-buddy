#!/usr/bin/env python3
"""素材库的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，再整理素材。

会员在 AI 软件里用「素材库」（/mmb-sucai）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/sucai.py 的素材库命令跑起来。扫描建档、抽帧、
转写与搜索都在本机完成，不联网、不上传；会员的原文件只读不改。
"""

from __future__ import annotations

import sys
from pathlib import Path

KIND_ORDER = ("视频", "图片", "音频", "文本", "文档")

USAGE = """用法：python3 <本 skill 的目录>/scripts/sucai.py import <素材或文件夹> [--first N] [--separate]
      python3 <本 skill 的目录>/scripts/sucai.py queue
      python3 <本 skill 的目录>/scripts/sucai.py list
      python3 <本 skill 的目录>/scripts/sucai.py describe <编号> --描述 "..." --标签 早餐,美食 [--摘要 "..."] [--正文 "..."]
      python3 <本 skill 的目录>/scripts/sucai.py search <词>

把会员的素材（视频/图片/音频/文本/文档：PDF 与 Word）资产化，存进大脑的素材库（~/.mmb/brain/sucai/）。
不带子命令时看一眼素材库里现在有什么。
  import    一条素材：直接资产化；一个文件夹：先处理最近 N 条（默认 3 条），其余的进队列。
  queue     把队列里排着的素材接着资产化。
  list      看看素材库里已经有哪些（按类型与格式汇总）。
  describe  把描述、标签（文档还可写摘要与正文）写进一条素材的资产页（agent 看完内容后用）。
  search    在标签、描述、摘要、转写文字（正文）里搜素材，返回编号与原文件路径。

选项：
  --first N       批量导入时先处理最近 N 条（默认 3 条；0 表示全部排队）
  --separate      做人声分离再转写（要装 demucs；没装会告诉你怎么装）
  --描述 文字     describe 用：一句话描述这条素材
  --标签 词,词    describe 用：标签，用逗号或顿号隔开
  --画面描述 文字 describe 用：画面描述（视频/图片）
  --摘要 文字     describe 用：摘要（文档）
  --正文 文字     describe 用：正文（文档，agent 从文档里读出来的文字）
  --home 目录     大脑的家（测试用；默认是会员的家目录）
"""


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    各 skill 的启动脚本里各有一段同样的：每个脚本各自独立，不靠同目录的别的文件。
    """
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def _split_home(argv: list[str]) -> tuple[Path, list[str]]:
    """把 --home 从任意位置摘出来；默认会员的家目录。"""
    args = list(argv)
    home = Path.home()
    if "--home" in args:
        index = args.index("--home")
        if index + 1 >= len(args):
            raise ValueError("--home 后面要跟一个目录。")
        home = Path(args[index + 1]).expanduser()
        del args[index : index + 2]
    return home, args


def _group_summary(materials: list[Path]) -> tuple[int, str]:
    """把一批素材按类型与格式汇总成一句中文，例如「视频 1 条（mp4）、文本 1 条（txt）」。"""
    from mmb import sucai

    counts: dict[str, int] = {}
    formats: dict[str, set[str]] = {}
    for material in materials:
        kind = sucai.kind_of(material) or "其他"
        counts[kind] = counts.get(kind, 0) + 1
        formats.setdefault(kind, set())
        extension = material.suffix.lower().lstrip(".")
        if extension:
            formats[kind].add(extension)
    ordered = [kind for kind in KIND_ORDER if kind in counts]
    ordered += sorted(kind for kind in counts if kind not in KIND_ORDER)
    parts: list[str] = []
    for kind in ordered:
        extensions = "、".join(sorted(formats.get(kind, set())))
        detail = f"（{extensions}）" if extensions else ""
        parts.append(f"{kind} {counts[kind]} 条{detail}")
    return len(materials), "、".join(parts)


def _library_overview(home: Path) -> str:
    """素材库里现在有什么：总数、各类条数与格式，再逐条列出。只读，不改任何文件。"""
    from mmb import brain, sucai

    listing = sucai.list_assets(home)
    if not listing:
        return (
            "素材库里还没有素材。\n"
            "问会员素材放在哪个文件夹，然后运行：\n"
            "  python3 <本 skill 的目录>/scripts/sucai.py import \"<文件夹路径>\"\n"
            "视频、图片、音频、文本、文档会逐条建档；建完再把每条的描述与标签补上。"
        )

    folder = sucai.root(home)
    counts: dict[str, int] = {}
    formats: dict[str, set[str]] = {}
    for page in sorted(folder.glob(f"*/{sucai.PAGE_NAME}")):
        kind = brain.read_field(page, "类型") or "素材"
        counts[kind] = counts.get(kind, 0) + 1
        formats.setdefault(kind, set())
        source = brain.read_field(page, "原文件") or brain.read_field(page, "来源") or ""
        extension = Path(source).suffix.lower().lstrip(".") if source else ""
        if extension:
            formats[kind].add(extension)
    ordered = [kind for kind in KIND_ORDER if kind in counts]
    ordered += sorted(kind for kind in counts if kind not in KIND_ORDER)
    parts: list[str] = []
    for kind in ordered:
        extensions = "、".join(sorted(formats.get(kind, set())))
        part = f"{kind} {counts[kind]} 条" + (f"（{extensions}）" if extensions else "")
        parts.append(part)
    detail = "、".join(parts)
    total = sum(counts.values())
    lines = [f"素材库里现在有 {total} 条素材" + (f"：{detail}" if detail else "") + "。"]
    lines += [f"  {line}" for line in listing]
    try:
        waiting = len(sucai.read_queue(home))
    except sucai.SucaiError:
        waiting = 0
    if waiting:
        lines.append(f"队列里还排着 {waiting} 条没建档：运行 python3 <本 skill 的目录>/scripts/sucai.py queue 接着处理。")
    return "\n".join(lines)


def _scan_summary(target: Path) -> str:
    """导入完成后汇报这次认出了多少条、哪类什么格式。"""
    from mmb import sucai

    if target.is_dir():
        materials = sucai.find_materials(target)
    elif target.is_file() and sucai.kind_of(target) is not None:
        materials = [target]
    else:
        return ""
    if not materials:
        return ""
    total, detail = _group_summary(materials)
    return f"扫描结果：共 {total} 条素材：{detail}。"


def _import_target(args: list[str]) -> Path | None:
    """从 import 的参数里找到那个素材或文件夹的路径（跳过选项）。"""
    rest = list(args[1:])
    cleaned: list[str] = []
    index = 0
    while index < len(rest):
        item = rest[index]
        if item in ("--first", "--home"):
            index += 2
            continue
        if item == "--separate":
            index += 1
            continue
        cleaned.append(item)
        index += 1
    if len(cleaned) != 1:
        return None
    return Path(cleaned[0]).expanduser()


def _run(home: Path, args: list[str]) -> int:
    from mmb import sucai

    if not args:
        print(_library_overview(home))
        return 0
    command = args[0]
    if command in ("-h", "--help"):
        print(USAGE)
        return 0
    if command == "list":
        print(_library_overview(home))
        return 0
    if command == "import":
        target = _import_target(args)
        code = sucai.main([*args, "--home", str(home)])
        if code == 0 and target is not None:
            summary = _scan_summary(target)
            if summary:
                print(summary)
        return code
    return sucai.main([*args, "--home", str(home)])


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    script = Path(__file__).resolve()
    repo = find_repo(script)
    if repo is None:
        print("MMB 素材库：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    said = startup.notice(repo)
    if said:
        print(said)
        print()
    try:
        home, args = _split_home(sys.argv[1:])
        return _run(home, args)
    except ValueError as error:
        print(f"问题：{error}")
        return 1
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：素材库出了没料到的错（{type(error).__name__}: {error}）。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
